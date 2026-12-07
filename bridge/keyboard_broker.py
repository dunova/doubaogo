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
    """Official-parity statistical candidate ranker, correction learner, and custom-phrase injector."""

    HALF_LIFE_SECS = 30.0 * 86400.0
    MAX_KEYS = 2000
    WEIGHT_MIN, WEIGHT_MAX = -20.0, 20.0

    def __init__(self, learning_path: Path = LEARNING_PATH, phrase_path: Path = CUSTOM_PHRASE_PATH):
        self.learning_path, self.phrase_path = learning_path, phrase_path
        self._phrases, self._phrase_mtime = dict(DEFAULT_PHRASES), 0
        self.data = {'version': 2, 'ctx': {}, 'glob': {}}
        with suppress(Exception):
            loaded = json.loads(learning_path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                self.data = self._load_data(loaded)
        self.last_ctx_tail = self.prev_ctx_tail = self.last_preedit = self.last_commit = self.cur_preedit = ''
        self.last_commit_time, self.pending_fix, self.session_partial_commits = 0.0, None, 0
        self.display_to_engine, self.cur_cands, self.last_raw = [], [], None

    def _load_data(self, raw: dict):
        now = time.time()
        if raw.get('version') == 2 and isinstance(raw.get('ctx'), dict) and isinstance(raw.get('glob'), dict):
            out = {'version': 2, 'ctx': {}, 'glob': {}}
            for store in ('ctx', 'glob'):
                for k, words in raw[store].items():
                    if not isinstance(words, dict): continue
                    clean = {}
                    for w, rec in words.items():
                        if isinstance(rec, list) and len(rec) == 3:
                            wt = max(self.WEIGHT_MIN, min(self.WEIGHT_MAX, float(rec[0])))
                            clean[w] = [round(wt, 4), int(rec[1]), int(rec[2])]
                    if clean: out[store][k] = clean
            return out
        out = {'version': 2, 'ctx': {}, 'glob': {}}
        for kind, sign in (('boost', 1.0), ('demote', -1.0)):
            for k, words in (raw.get(kind) or {}).items():
                if not isinstance(words, dict): continue
                store = 'glob' if k.startswith('|') else 'ctx'
                bucket = out[store].setdefault(k, {})
                for w, val in words.items():
                    cur = bucket.get(w, [0.0, 0, int(now)])
                    cur[0] = round(max(self.WEIGHT_MIN, min(self.WEIGHT_MAX, cur[0] + sign * float(val))), 4)
                    cur[1] += 1
                    bucket[w] = cur
        return out

    def _decay(self, rec, now: float) -> float:
        age = max(0.0, now - float(rec[2]))
        return float(rec[0]) * (0.5 ** (age / self.HALF_LIFE_SECS))

    def _prune(self, now: float):
        for store in ('ctx', 'glob'):
            d = self.data[store]
            for k in list(d):
                words = d[k]
                for w in list(words):
                    if abs(self._decay(words[w], now)) < 0.05:
                        del words[w]
                if not words:
                    del d[k]
            if len(d) > self.MAX_KEYS:
                ranked_keys = sorted(d, key=lambda k: max(abs(self._decay(r, now)) for r in d[k].values()), reverse=True)
                for k in ranked_keys[self.MAX_KEYS:]:
                    del d[k]

    def save(self):
        with suppress(OSError):
            self._prune(time.time())
            self.learning_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.learning_path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            os.chmod(tmp, 0o600)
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
        return [(f'{ctx_tail[-n:]}|{preedit}', 1.0 if n == 3 else 0.7) for n in (3, 2) if len(ctx_tail) >= n]

    def _add_weight(self, store: str, key: str, word: str, delta: float, cap_lo: float, cap_hi: float, now: float):
        bucket = self.data[store].setdefault(key, {})
        rec = bucket.get(word)
        base = self._decay(rec, now) if rec else 0.0
        hits = (rec[1] if rec else 0) + 1
        new_wt = max(cap_lo, min(cap_hi, base + delta))
        bucket[word] = [round(max(self.WEIGHT_MIN, min(self.WEIGHT_MAX, new_wt)), 4), hits, int(now)]

    def _update_ctx_and_glob(self, ctx_tail: str, pe: str, word: str,
                             ctx_delta: float, ctx_lo: float, ctx_hi: float,
                             glob_delta: float, glob_lo: float, glob_hi: float, now: float):
        for k, _ in self._ctx_keys(ctx_tail, pe):
            if ctx_delta:
                self._add_weight('ctx', k, word, ctx_delta, ctx_lo, ctx_hi, now)
        if glob_delta:
            self._add_weight('glob', f'|{pe}', word, glob_delta, glob_lo, glob_hi, now)

    def _is_explicitly_demoted(self, ctx_tail: str, preedit: str, word: str, now: float) -> bool:
        gk = f'|{preedit}'
        if gk in self.data['glob'] and word in self.data['glob'][gk]:
            if self._decay(self.data['glob'][gk][word], now) <= -8.0:
                return True
        for k, _ in self._ctx_keys(ctx_tail, preedit):
            if k in self.data['ctx'] and word in self.data['ctx'][k]:
                if self._decay(self.data['ctx'][k][word], now) <= -8.0:
                    return True
        return False

    def score(self, ctx_tail: str, preedit: str, word: str, now: float | None = None) -> float:
        t = time.time() if now is None else now
        s = sum(mult * self._decay(self.data['ctx'][k][word], t)
                for k, mult in self._ctx_keys(ctx_tail, preedit)
                if k in self.data['ctx'] and word in self.data['ctx'][k])
        gk = f'|{preedit}'
        if gk in self.data['glob'] and word in self.data['glob'][gk]:
            s += 0.45 * self._decay(self.data['glob'][gk][word], t)
        return s

    def _sort_key(self, ctx_tail: str, preedit: str, orig_idx: int, word: str, now: float):
        demoted = self._is_explicitly_demoted(ctx_tail, preedit, word, now)
        learned = self.score(ctx_tail, preedit, word, now)
        # Keep unboosted emoji/symbols below non-demoted learnable words that lost only minor ctx weight
        if not _is_learnable_word(word) and learned <= 0.0:
            learned -= 0.05
        return (0 if demoted else 1, round(learned - 0.35 * orig_idx, 6), -orig_idx)

    def clear_active(self):
        self.cur_preedit, self.display_to_engine, self.cur_cands, self.last_raw = '', [], [], None

    def rank(self, payload, lock_prefix: int = 0):
        raw_cands = [c for c in payload.get('candidates', '').split('\n') if c]
        preedit = payload.get('preedit', '').replace("'", '').replace(' ', '').lower()
        if not raw_cands:
            self.clear_active()
            return payload
        self.cur_preedit, self.last_raw = preedit, dict(payload)
        now = time.time()
        if lock_prefix > 0 and len(self.cur_cands) >= lock_prefix:
            pinned_disp = list(self.cur_cands[:lock_prefix])
            pinned_eng = list(self.display_to_engine[:lock_prefix])
            seen_eng = {e for e in pinned_eng if e >= 0}
            seen_words = set(pinned_disp)
            tail = [(ei, w) for ei, w in enumerate(raw_cands) if ei not in seen_eng and w not in seen_words]
            if preedit:
                tail.sort(key=lambda item: self._sort_key(self.last_ctx_tail, preedit, item[0], item[1], now), reverse=True)
            self.display_to_engine = pinned_eng + [ei for ei, _ in tail]
            self.cur_cands = pinned_disp + [w for _, w in tail]
            return {**payload, 'candidates': '\n'.join(self.cur_cands) + '\n'}
        entries, pinned, cp = list(enumerate(raw_cands)), [], self.load_phrases().get(preedit)
        if cp:
            idx = next((i for i, (_, w) in enumerate(entries) if w == cp), None)
            pinned.append(entries.pop(idx) if idx is not None else (-1, cp))
        if preedit:
            has_signal = any(
                self._is_explicitly_demoted(self.last_ctx_tail, preedit, w, now)
                or self.score(self.last_ctx_tail, preedit, w, now) != 0.0
                for _, w in entries
            )
            if has_signal:
                entries.sort(key=lambda item: self._sort_key(self.last_ctx_tail, preedit, item[0], item[1], now), reverse=True)
        ranked = pinned + entries
        self.display_to_engine, self.cur_cands = [ei for ei, _ in ranked], [w for _, w in ranked]
        return {**payload, 'candidates': '\n'.join(self.cur_cands) + '\n'}

    def _valid_pinyin_ratio(self, pe: str, word: str) -> bool:
        return bool(pe) and pe.isascii() and pe.isalpha() and len(word) <= len(pe) <= (len(word) * 6 + 2)

    def _heal_if_negative(self, ctx_tail: str, pe: str, word: str, target_min: float, now: float):
        healed = False
        for k, _ in self._ctx_keys(ctx_tail, pe):
            rec = self.data['ctx'].get(k, {}).get(word)
            if rec and self._decay(rec, now) < 0.0:
                val = max(target_min, self._decay(rec, now) + 1.0)
                self.data['ctx'][k][word] = [round(val, 4), rec[1] + 1, int(now)]
                healed = True
        rec = self.data['glob'].get(f'|{pe}', {}).get(word)
        if rec and self._decay(rec, now) < 0.0:
            val = max(target_min, self._decay(rec, now) + 1.0)
            self.data['glob'][f'|{pe}'][word] = [round(val, 4), rec[1] + 1, int(now)]
            healed = True
        return healed

    def _on_commit(self, commit: str, preedit_used: str, disp_idx: int | None, skipped_top: str,
                   remaining_preedit: str, transact_fn):
        if not commit:
            if remaining_preedit:
                self.session_partial_commits += 1
            else:
                self.pending_fix = None
            return
        now_mono, now_wall = time.monotonic(), time.time()
        clean_single = (self.session_partial_commits == 0 and not remaining_preedit
                        and self._valid_pinyin_ratio(preedit_used, commit))
        dirty = False
        corrected = False

        if (clean_single and self.pending_fix and (now_mono - self.pending_fix[3]) <= 8.0):
            ctx_t, fix_pe, wrong, _ = self.pending_fix
            if (commit != wrong and preedit_used == fix_pe
                    and _is_learnable_word(commit) and _is_learnable_word(wrong)
                    and len(commit) == len(wrong)):
                self._update_ctx_and_glob(ctx_t, preedit_used, wrong, -3.0, self.WEIGHT_MIN, 0.0,
                                          -1.0, self.WEIGHT_MIN, 0.0, now_wall)
                self._update_ctx_and_glob(ctx_t, preedit_used, commit, 3.0, 0.0, self.WEIGHT_MAX,
                                          1.2, 0.0, self.WEIGHT_MAX, now_wall)
                dirty = corrected = True
                mp = json.dumps({
                    'trace_id': f'linux-{int(now_wall * 1000)}', 'app_name': 'obric-ime-windows',
                    'src_text': ctx_t + wrong, 'dst_text': ctx_t + commit,
                    'debug_reason': 'keyboard_backspace_correction',
                }, ensure_ascii=False)
                with suppress(Exception):
                    transact_fn('U ' + mp.encode('utf-8').hex())

        if clean_single and not corrected and _is_learnable_word(commit):
            if disp_idx is not None and disp_idx > 0:
                if self._heal_if_negative(self.last_ctx_tail, preedit_used, commit, 1.2, now_wall):
                    dirty = True
                self._update_ctx_and_glob(self.last_ctx_tail, preedit_used, commit,
                                          1.2, 0.0, 12.0, 0.6, 0.0, 4.0, now_wall)
                if skipped_top and skipped_top != commit and _is_learnable_word(skipped_top):
                    self._update_ctx_and_glob(self.last_ctx_tail, preedit_used, skipped_top,
                                              -0.15, -0.20, self.WEIGHT_MAX, 0.0, 0.0, 0.0, now_wall)
                dirty = True
            elif disp_idx == 0:
                if self._heal_if_negative(self.last_ctx_tail, preedit_used, commit, 0.0, now_wall):
                    dirty = True

        if dirty:
            self.save()
        self.pending_fix = None
        self.session_partial_commits = 0
        self.prev_ctx_tail, self.last_commit, self.last_preedit, self.last_commit_time = (
            self.last_ctx_tail, commit, preedit_used, now_mono
        )
        self.last_ctx_tail = (self.last_ctx_tail + commit)[-6:]

    def dispatch(self, text: str, transact_fn):
        if text in ('F', 'R'):
            self.clear_active(); self.pending_fix = None; self.session_partial_commits = 0
            return transact_fn(text)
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
                word, now_wall = self.cur_cands[idx], time.time()
                for k, _ in self._ctx_keys(self.last_ctx_tail, self.cur_preedit):
                    rec = self.data['ctx'].get(k, {}).get(word)
                    base = min(0.0, self._decay(rec, now_wall)) if rec else 0.0
                    self._add_weight('ctx', k, word, -12.0 + (base - (self._decay(rec, now_wall) if rec else 0.0)),
                                     self.WEIGHT_MIN, self.WEIGHT_MAX, now_wall)
                gk = f'|{self.cur_preedit}'
                grec = self.data['glob'].get(gk, {}).get(word)
                gbase = min(0.0, self._decay(grec, now_wall)) if grec else 0.0
                self._add_weight('glob', gk, word, -12.0 + (gbase - (self._decay(grec, now_wall) if grec else 0.0)),
                                 self.WEIGHT_MIN, self.WEIGHT_MAX, now_wall)
                self.save()
                return {**self.rank(self.last_raw), 'commit': ''}
            return {'result': 0, 'cursor': 0, 'selected': 0, 'has_prev': 0, 'has_next': 0,
                    'preedit': self.cur_preedit, 'candidates': '\n'.join(self.cur_cands), 'commit': ''}
        if text.startswith('S '):
            idx = int(text.split()[1])
            pe_used = self.cur_preedit
            skipped_top = self.cur_cands[0] if self.cur_cands else ''
            chosen = self.cur_cands[idx] if 0 <= idx < len(self.cur_cands) else ''
            eng_idx = self.display_to_engine[idx] if 0 <= idx < len(self.display_to_engine) else idx
            if eng_idx == -1:
                self.clear_active(); transact_fn('R')
                self._on_commit(chosen, pe_used, idx, skipped_top, '', transact_fn)
                return {'result': 0, 'cursor': 0, 'selected': 0, 'has_prev': 0, 'has_next': 0,
                        'preedit': '', 'candidates': '', 'commit': chosen}
            reply = transact_fn(f'S {eng_idx}')
            commit_txt = reply.get('commit', '')
            self._on_commit(commit_txt, pe_used, idx if commit_txt == chosen else None,
                            skipped_top, reply.get('preedit', ''), transact_fn)
            return self.rank(reply)
        if text.startswith('M '):
            req_existing = int(text.split()[1])
            return self.rank(transact_fn(f'M {max(0, req_existing - (1 if -1 in self.display_to_engine else 0))}'), lock_prefix=req_existing)
        pe_used, skipped_top = self.cur_preedit, (self.cur_cands[0] if self.cur_cands else '')
        reply = transact_fn(text)
        self._on_commit(reply.get('commit', ''), pe_used, 0 if reply.get('commit') else None,
                        skipped_top, reply.get('preedit', ''), transact_fn)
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
