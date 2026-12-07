#!/usr/bin/env python3
"""Local, same-user socket for a single official Doubao keyboard engine."""
from contextlib import suppress
import json, os, re, selectors, signal, socket, struct, subprocess, time
from pathlib import Path

from runtime import ROOT, STATE, KEYBOARD_PREFIX, wine, keyboard_socket, config_path

COMMAND_RE = re.compile(
    r'(?:F|R|P|I|K [0-9]{1,5} [01]|[SMD] [0-9]{1,3}'
    r'|C (?:(?:[0-9a-fA-F]{2}){1,1024}|-) (?:(?:[0-9a-fA-F]{2}){1,1024}|-) [A-Za-z0-9_.-]{1,48}'
    r'|U (?:[0-9a-fA-F]{2}){1,1950})'
)
MAX_LOG_BYTES = 20 * 1024 * 1024
CUSTOM_PHRASE_PATH = Path.home() / '.config/doubao-ime/custom_phrase.txt'
LEARNING_PATH = Path.home() / '.config/doubao-ime/user_learning.json'
DEFAULT_PHRASES = {'tuoyaruou': '脱亚入欧', 'tyro': '脱亚入欧', 'tuyarugou': '涂鸦入钩'}
_PUNC_CHARS = frozenset('，。！？：；、,.!?:;()（）[]【】""\'\' ')


def _is_learnable_word(text: str) -> bool:
    return (bool(text)
            and not any(c in _PUNC_CHARS for c in text)
            and any('\u4e00' <= c <= '\u9fff' or c.isalnum() for c in text))


def enforce_headless_config(cfg_file: Path) -> bool:
    if not cfg_file.is_file():
        return False
    cfg = json.loads(cfg_file.read_text(encoding='utf-8'))
    kb, app, bar = cfg.setdefault('keyboard', {}), cfg.setdefault('appearance', {}), cfg.setdefault('status_bar', {})
    changed = False
    for box, key, val in (
        (kb, 'defaultChinese', True), (kb, 'useShift', False), (kb, 'useCtrl', False),
        (kb, 'enableEnglishMode', False), (app, 'showStatus', False), (bar, 'enabled', False),
    ):
        if box.get(key) is not val:
            box[key], changed = val, True
    if changed:
        cfg_file.write_text(json.dumps(cfg, ensure_ascii=False, indent=3) + '\n', encoding='utf-8')
    return changed


def prune_doubao_logs(log_dir: Path, max_bytes: int = MAX_LOG_BYTES) -> int:
    if not log_dir.is_dir(): return 0
    entries = []
    for path in log_dir.rglob('*'):
        if path.is_file() and any(s.lower() in ('.dmp', '.alog') for s in path.suffixes):
            with suppress(OSError):
                st = path.stat(); entries.append((st.st_mtime, st.st_size, path))
    total, removed = sum(e[1] for e in entries), 0
    for _, size, path in sorted(entries, key=lambda x: x[0]):
        if total <= max_bytes: break
        with suppress(OSError): path.unlink(); total -= size; removed += 1
    return removed


class UserLearner:
    """Context-aware candidate re-ranker, correction learner, and custom-phrase injector."""

    def __init__(self, learning_path: Path = LEARNING_PATH, phrase_path: Path = CUSTOM_PHRASE_PATH):
        self.learning_path, self.phrase_path = learning_path, phrase_path
        self._phrases, self._phrase_mtime = dict(DEFAULT_PHRASES), 0
        self.data = {'boost': {}, 'demote': {}}
        with suppress(Exception):
            loaded = json.loads(learning_path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                self.data = {'boost': dict(loaded.get('boost') or {}), 'demote': dict(loaded.get('demote') or {})}
        self.last_ctx_tail = self.prev_ctx_tail = self.last_preedit = self.last_commit = self.cur_preedit = ''
        self.last_commit_time, self.pending_fix = 0.0, None
        self.display_to_engine, self.cur_cands, self.last_raw = [], [], None

    def save(self):
        with suppress(OSError):
            self.learning_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.learning_path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            os.replace(tmp, self.learning_path)

    def load_phrases(self):
        with suppress(Exception):
            mtime = self.phrase_path.stat().st_mtime
            if mtime != self._phrase_mtime:
                phrases = dict(DEFAULT_PHRASES)
                for line in self.phrase_path.read_text(encoding='utf-8').splitlines():
                    line = line.strip()
                    if line and not line.startswith('#') and len(parts := line.split(maxsplit=1)) == 2:
                        phrases[parts[0].replace("'", '').replace(' ', '').lower()] = parts[1].strip()
                self._phrases, self._phrase_mtime = phrases, mtime
        return self._phrases

    def _ctx_keys(self, ctx_tail: str, preedit: str):
        return [f'{ctx_tail[-n:]}|{preedit}' for n in (4, 3, 2) if len(ctx_tail) >= n] or [f'|{preedit}']

    def score(self, ctx_tail: str, preedit: str, word: str) -> int:
        b, d = self.data['boost'], self.data['demote']
        s = sum(3 * (b.get(f'{ctx_tail[-n:]}|{preedit}', {}).get(word, 0) - d.get(f'{ctx_tail[-n:]}|{preedit}', {}).get(word, 0))
                for n in (4, 3, 2) if len(ctx_tail) >= n)
        gk = f'|{preedit}'
        return s + b.get(gk, {}).get(word, 0) - d.get(gk, {}).get(word, 0)

    def _adjust(self, ctx_tail: str, preedit: str, word: str, kind: str, delta: int):
        other = 'demote' if kind == 'boost' else 'boost'
        for k in self._ctx_keys(ctx_tail, preedit):
            bucket = self.data[kind].setdefault(k, {})
            bucket[word] = bucket.get(word, 0) + delta
            self.data[other].get(k, {}).pop(word, None)

    def clear_active(self):
        self.cur_preedit, self.display_to_engine, self.cur_cands, self.last_raw = '', [], [], None

    def rank(self, payload, lock_prefix: int = 0):
        raw_cands = [c for c in payload.get('candidates', '').split('\n') if c]
        preedit = payload.get('preedit', '').replace("'", '').replace(' ', '').lower()
        if not raw_cands:
            self.clear_active()
            return payload
        self.cur_preedit, self.last_raw = preedit, dict(payload)
        if lock_prefix > 0 and len(self.cur_cands) >= lock_prefix:
            pinned_disp = list(self.cur_cands[:lock_prefix])
            pinned_eng = list(self.display_to_engine[:lock_prefix])
            seen_eng = {e for e in pinned_eng if e >= 0}
            seen_words = set(pinned_disp)
            tail = [(ei, w) for ei, w in enumerate(raw_cands) if ei not in seen_eng and w not in seen_words]
            if preedit:
                tail.sort(key=lambda item: -self.score(self.last_ctx_tail, preedit, item[1]))
            self.display_to_engine = pinned_eng + [ei for ei, _ in tail]
            self.cur_cands = pinned_disp + [w for _, w in tail]
            return {**payload, 'candidates': '\n'.join(self.cur_cands) + '\n'}
        entries, pinned, cp = list(enumerate(raw_cands)), [], self.load_phrases().get(preedit)
        if cp:
            idx = next((i for i, (_, w) in enumerate(entries) if w == cp), None)
            pinned.append(entries.pop(idx) if idx is not None else (-1, cp))
        if preedit:
            entries.sort(key=lambda item: -self.score(self.last_ctx_tail, preedit, item[1]))
        ranked = pinned + entries
        self.display_to_engine, self.cur_cands = [ei for ei, _ in ranked], [w for _, w in ranked]
        return {**payload, 'candidates': '\n'.join(self.cur_cands) + '\n'}

    def _on_commit(self, commit: str, preedit_used: str, transact_fn):
        if not commit:
            self.pending_fix = None
            return
        now = time.monotonic()
        if self.pending_fix and (now - self.pending_fix[3]) <= 8.0:
            ctx_t, fix_pe, wrong, _ = self.pending_fix
            if (commit != wrong and preedit_used and preedit_used == fix_pe
                    and preedit_used.isascii() and preedit_used.isalpha()
                    and _is_learnable_word(commit) and _is_learnable_word(wrong)
                    and len(commit) == len(wrong)):
                self._adjust(ctx_t, preedit_used, wrong, 'demote', 3)
                self._adjust(ctx_t, preedit_used, commit, 'boost', 3)
                self.save()
                mp = json.dumps({
                    'trace_id': f'linux-{int(time.time() * 1000)}', 'app_name': 'obric-ime-windows',
                    'src_text': ctx_t + wrong, 'dst_text': ctx_t + commit,
                    'debug_reason': 'keyboard_backspace_correction',
                }, ensure_ascii=False)
                with suppress(Exception):
                    transact_fn('U ' + mp.encode('utf-8').hex())
        self.pending_fix = None
        self.prev_ctx_tail, self.last_commit, self.last_preedit, self.last_commit_time = (
            self.last_ctx_tail, commit, preedit_used, now
        )
        self.last_ctx_tail = (self.last_ctx_tail + commit)[-6:]

    def dispatch(self, text: str, transact_fn):
        if text in ('F', 'R'):
            self.clear_active(); self.pending_fix = None; return transact_fn(text)
        if text == 'I' or text.startswith('U '): return transact_fn(text)
        if text == 'P': return self.rank(transact_fn('P'))
        if text.startswith('C '):
            _, hb, _, reason = text.split(' ', 3)
            before = '' if hb == '-' else bytes.fromhex(hb).decode('utf-8', 'ignore')
            now = time.monotonic()
            if reason == 'focus_in':
                self.pending_fix = None
            elif (reason == 'backspace' and self.last_commit and self.last_preedit
                  and self.last_preedit.isascii() and self.last_preedit.isalpha()
                  and _is_learnable_word(self.last_commit)
                  and (now - self.last_commit_time) <= 8.0
                  and not before.endswith(self.last_commit)
                  and (not self.prev_ctx_tail or before == '' or before.endswith(self.prev_ctx_tail))):
                self.pending_fix = (self.prev_ctx_tail, self.last_preedit, self.last_commit, now)
            elif reason == 'backspace':
                self.pending_fix = None
            self.last_ctx_tail = before[-6:]
            return transact_fn(text)
        if text.startswith('D '):
            idx = int(text.split()[1])
            if 0 <= idx < len(self.cur_cands) and self.cur_preedit and self.last_raw:
                self._adjust(self.last_ctx_tail, self.cur_preedit, self.cur_cands[idx], 'demote', 5)
                self.save()
                return {**self.rank(self.last_raw), 'commit': ''}
            return {'result': 0, 'cursor': 0, 'selected': 0, 'has_prev': 0, 'has_next': 0,
                    'preedit': self.cur_preedit, 'candidates': '\n'.join(self.cur_cands), 'commit': ''}
        if text.startswith('S '):
            idx, pe_used = int(text.split()[1]), self.cur_preedit
            eng_idx = self.display_to_engine[idx] if 0 <= idx < len(self.display_to_engine) else idx
            if eng_idx == -1:
                chosen = self.cur_cands[idx]; self.clear_active(); transact_fn('R')
                self._on_commit(chosen, pe_used, transact_fn)
                return {'result': 0, 'cursor': 0, 'selected': 0, 'has_prev': 0, 'has_next': 0,
                        'preedit': '', 'candidates': '', 'commit': chosen}
            reply = transact_fn(f'S {eng_idx}')
            self._on_commit(reply.get('commit', ''), pe_used, transact_fn)
            return self.rank(reply)
        if text.startswith('M '):
            req_existing = int(text.split()[1])
            return self.rank(transact_fn(f'M {max(0, req_existing - (1 if -1 in self.display_to_engine else 0))}'), lock_prefix=req_existing)
        pe_used, reply = self.cur_preedit, transact_fn(text)
        self._on_commit(reply.get('commit', ''), pe_used, transact_fn)
        return self.rank(reply)


PhraseState = UserLearner


def serve_forever(server, handle_command, on_send_error, wake_r, is_running, check_peercred=True):
    sel = selectors.DefaultSelector()
    server.setblocking(False)
    sel.register(server, selectors.EVENT_READ, data='accept')
    sel.register(wake_r, selectors.EVENT_READ, data='wake')
    clients = {}

    def close_client(sock):
        clients.pop(sock, None)
        with suppress(Exception): sel.unregister(sock)
        with suppress(OSError): sock.close()

    try:
        while is_running():
            now = time.monotonic()
            for sock, st in list(clients.items()):
                if st['buf'] and (now - st['last_rx']) > 2.0: close_client(sock)
            try: events = sel.select(timeout=1.0 if any(st['buf'] for st in clients.values()) else None)
            except InterruptedError: continue
            for key, _ in events:
                if key.data == 'wake':
                    with suppress(BlockingIOError):
                        while os.read(wake_r, 1024): pass
                    continue
                if key.data == 'accept':
                    while True:
                        try: client, _ = server.accept()
                        except BlockingIOError: break
                        if check_peercred:
                            try:
                                if struct.unpack('3i', client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != os.getuid():
                                    client.close(); continue
                            except OSError: client.close(); continue
                        client.setblocking(False)
                        clients[client] = {'buf': bytearray(), 'last_rx': time.monotonic()}
                        sel.register(client, selectors.EVENT_READ, data='client')
                    continue
                client, st = key.fileobj, clients.get(key.fileobj)
                if st is None: close_client(client); continue
                try: chunk = client.recv(4096)
                except BlockingIOError: continue
                except OSError: close_client(client); continue
                if not chunk or len(st['buf']) + len(chunk) > 8192: close_client(client); continue
                buf = st['buf']; buf.extend(chunk); st['last_rx'] = time.monotonic()
                while b'\n' in buf:
                    raw_line, _, rest = buf.partition(b'\n'); buf[:] = rest
                    try: text = raw_line.decode('ascii').strip() if len(raw_line) < 4096 else ''
                    except UnicodeDecodeError: text = ''
                    if not COMMAND_RE.fullmatch(text): close_client(client); break
                    encoded = (json.dumps(handle_command(text), ensure_ascii=False) + '\n').encode()
                    try: client.settimeout(0.5); client.sendall(encoded); client.setblocking(False)
                    except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                        on_send_error(); close_client(client); break
    finally:
        for sock in list(clients): close_client(sock)
        sel.close()


def main():
    wine_bin = wine()
    if os.getenv('WINEPREFIX') != str(KEYBOARD_PREFIX):
        raise SystemExit('Use scripts/headless.py --prefix keyboard')
    sock_path = keyboard_socket()
    os.umask(0o077)
    with suppress(Exception):
        cfg_file = config_path(KEYBOARD_PREFIX)
        enforce_headless_config(cfg_file)
        prune_doubao_logs(cfg_file.parent.parent / 'log')
    log = (STATE / 'keyboard-host.log').open('a')
    host = subprocess.Popen([wine_bin, str(ROOT / 'build/keyboard-host.exe')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
    host_sel, pending = selectors.DefaultSelector(), bytearray()
    host_sel.register(host.stdout, selectors.EVENT_READ)

    def response(timeout=1):
        deadline = time.monotonic() + timeout
        while b'\n' not in pending:
            rem = deadline - time.monotonic()
            if rem <= 0 or not host_sel.select(rem):
                raise TimeoutError('Keyboard engine timed out')
            chunk = os.read(host.stdout.fileno(), 4096)
            if not chunk:
                raise RuntimeError('Keyboard engine exited')
            pending.extend(chunk)
            if len(pending) > 1000000:
                raise ValueError('Oversized response')
        line, _, rest = pending.partition(b'\n')
        pending[:] = rest
        return json.loads(line)

    def transact(cmd):
        host.stdin.write((cmd + '\n').encode()); host.stdin.flush()
        return response()

    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False); os.set_blocking(wake_w, False)
    old_wakeup_fd = signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
    running = True
    def stop(*_a):
        nonlocal running; running = False
    signal.signal(signal.SIGTERM, stop); signal.signal(signal.SIGINT, stop)
    server, bound, learner = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), False, UserLearner()
    try:
        if not response(30).get('ready'):
            raise RuntimeError('Keyboard not ready')
        if sock_path.exists():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                try: probe.connect(str(sock_path))
                except ConnectionRefusedError: sock_path.unlink()
                else: raise RuntimeError('Keyboard socket already owned by another service')
        server.bind(str(sock_path)); bound = True
        os.chmod(sock_path, 0o600); server.listen(8)
        print('Doubao keyboard ready', flush=True)
        serve_forever(server, lambda t: learner.dispatch(t, transact), lambda: transact('R'), wake_r, lambda: running)
    finally:
        signal.set_wakeup_fd(old_wakeup_fd); os.close(wake_r); os.close(wake_w)
        host_sel.close(); server.close()
        if bound: sock_path.unlink(missing_ok=True)
        if host.poll() is None:
            try:
                host.stdin.write(b'Q\n'); host.stdin.flush(); host.wait(timeout=3)
            except Exception:
                host.terminate()
                try: host.wait(timeout=3)
                except subprocess.TimeoutExpired: host.kill(); host.wait()
        log.close()


if __name__ == '__main__':
    main()
