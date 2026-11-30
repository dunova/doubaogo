#!/usr/bin/env python3
"""Local, same-user socket for a single official Doubao keyboard engine."""
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import struct
import subprocess

from runtime import ROOT, STATE, KEYBOARD_PREFIX, wine, keyboard_socket, config_path
WINE=wine()
if os.getenv('WINEPREFIX')!=str(KEYBOARD_PREFIX):
    raise SystemExit('Use scripts/headless.py --prefix keyboard')
sock_path=keyboard_socket()
os.umask(0o077)
try:
    cfg_file = config_path(KEYBOARD_PREFIX)
    if cfg_file.is_file():
        cfg_data = json.loads(cfg_file.read_text(encoding='utf-8'))
        kb = cfg_data.setdefault('keyboard', {})
        if (kb.get('defaultChinese') is not True or kb.get('useShift') is not False or
                kb.get('useCtrl') is not False or kb.get('enableEnglishMode') is not False):
            kb['defaultChinese'] = True
            kb['useShift'] = False
            kb['useCtrl'] = False
            kb['enableEnglishMode'] = False
            cfg_file.write_text(json.dumps(cfg_data, ensure_ascii=False, indent=3) + '\n', encoding='utf-8')
except Exception:
    pass
log=(STATE/'keyboard-host.log').open('a')
host=subprocess.Popen([WINE,str(ROOT/'build/keyboard-host.exe')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log)
selector=selectors.DefaultSelector();selector.register(host.stdout,selectors.EVENT_READ)
pending=bytearray()

def response(timeout=1):
    import time
    deadline=time.monotonic()+timeout
    while b'\n' not in pending:
        remaining=deadline-time.monotonic()
        if remaining<=0 or not selector.select(remaining):raise TimeoutError('Keyboard engine timed out')
        chunk=os.read(host.stdout.fileno(),4096)
        if not chunk:raise RuntimeError('Keyboard engine exited')
        pending.extend(chunk)
        if len(pending)>1000000:raise ValueError('Oversized response')
    line,_,rest=pending.partition(b'\n');pending[:]=rest
    return json.loads(line)

def transact(command):
    host.stdin.write((command+'\n').encode());host.stdin.flush()
    return response()

server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
running=True
def stop(*args):
    global running
    running=False
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
bound=False
CUSTOM_PHRASE_PATH = Path.home() / '.config/doubao-ime/custom_phrase.txt'
DEFAULT_PHRASES = {
    'tuoyaruou': '脱亚入欧',
    'tyro': '脱亚入欧',
    'tuyarugou': '涂鸦入钩',
}
_cached_phrases = dict(DEFAULT_PHRASES)
_last_phrase_mtime = 0

def load_phrases():
    global _cached_phrases, _last_phrase_mtime
    if CUSTOM_PHRASE_PATH.is_file():
        try:
            mtime = CUSTOM_PHRASE_PATH.stat().st_mtime
            if mtime != _last_phrase_mtime:
                phrases = dict(DEFAULT_PHRASES)
                for line in CUSTOM_PHRASE_PATH.read_text(encoding='utf-8').splitlines():
                    line = line.strip()
                    if not line or line.startswith('#'): continue
                    parts = line.split(maxsplit=1)
                    if len(parts) == 2:
                        py = parts[0].replace("'", "").replace(" ", "").lower()
                        phrases[py] = parts[1].strip()
                _cached_phrases = phrases
                _last_phrase_mtime = mtime
        except Exception:
            pass
    return _cached_phrases

current_injected_phrase = None
current_injected_offset = 0

def apply_custom_phrase(payload):
    global current_injected_phrase, current_injected_offset
    preedit_norm = payload.get('preedit', '').replace("'", "").replace(" ", "").lower()
    phrases = load_phrases()
    if preedit_norm in phrases:
        phrase = phrases[preedit_norm]
        cands = payload.get('candidates', '')
        cand_list = [c for c in cands.split('\n') if c]
        was_present = phrase in cand_list
        if was_present:
            cand_list.remove(phrase)
        cand_list.insert(0, phrase)
        payload['candidates'] = '\n'.join(cand_list) + '\n'
        current_injected_phrase = phrase
        current_injected_offset = 0 if was_present else 1
    else:
        current_injected_phrase = None
        current_injected_offset = 0
    return payload

try:
    if not response(30).get('ready'):raise RuntimeError('Keyboard not ready')
    if sock_path.exists():
        probe=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:probe.connect(str(sock_path))
        except ConnectionRefusedError:sock_path.unlink()
        else:raise RuntimeError('Keyboard socket already owned by another service')
        finally:probe.close()
    server.bind(str(sock_path));bound=True;os.chmod(sock_path,0o600)
    server.listen(4);server.settimeout(0.5)
    print('Doubao keyboard ready',flush=True)
    while running:
        try:client,_=server.accept()
        except socket.timeout:continue
        with client:
            _,uid,_=struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=os.getuid():continue
            client.settimeout(1)
            command=bytearray()
            try:
                while b'\n' not in command and len(command)<256:
                    chunk=client.recv(256)
                    if not chunk:break
                    command.extend(chunk)
                text=command.decode('ascii').strip()
            except (UnicodeDecodeError,TimeoutError,ConnectionError):
                continue
            import re
            if not re.fullmatch(r'(F|R|K (?:[0-9]{1,5}) [01]|[SM] (?:[0-9]{1,3}))',text):continue
            if text == 'F' or text == 'R':
                current_injected_phrase = None
                current_injected_offset = 0
                payload = transact(text)
            elif text.startswith('S '):
                idx = int(text.split()[1])
                if current_injected_phrase is not None:
                    if idx == 0:
                        chosen = current_injected_phrase
                        current_injected_phrase = None
                        current_injected_offset = 0
                        transact('R')
                        payload = {'result': 0, 'cursor': 0, 'selected': 0, 'has_prev': 0, 'has_next': 0,
                                   'preedit': '', 'candidates': '', 'commit': chosen}
                    else:
                        current_injected_phrase = None
                        current_injected_offset = 0
                        payload = transact(f'S {idx - 1}')
                else:
                    payload = transact(text)
            elif text.startswith('M '):
                idx = int(text.split()[1])
                target = max(0, idx - current_injected_offset)
                payload = apply_custom_phrase(transact(f'M {target}'))
            else:
                payload = apply_custom_phrase(transact(text))
            try:client.sendall((json.dumps(payload,ensure_ascii=False)+'\n').encode())
            except (BrokenPipeError,ConnectionResetError):
                # A timed-out frontend must never receive a stale commit later.
                transact('R')
finally:
    server.close()
    if bound:sock_path.unlink(missing_ok=True)
    if host.poll() is None:host.terminate()
    try:host.wait(timeout=3)
    except subprocess.TimeoutExpired:host.kill();host.wait()
    log.close()
