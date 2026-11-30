"""Deterministic socket fixture for Fcitx integration, not a Doubao engine."""
import json
import os
from pathlib import Path
import signal
import socket

path = Path(os.environ['DOUBAO_KEYBOARD_SOCKET'])
composition = ''
expanded = False
running = True
YAOSHI_PAGE1 = [f'词{i}' for i in range(24)] + ['遥'] + [f'单{i}' for i in range(28)]
YAOSHI_MORE = [f'扩{i}' for i in range(53)]
SHI_CANDS = [f'视词{i}' for i in range(16)] + ['视'] + [f'视尾{i}' for i in range(5)]


def stop(*args):
    global running
    running = False


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(str(path))
os.chmod(path, 0o600)
server.listen(4)
server.settimeout(0.2)
try:
    while running:
        try: client, _ = server.accept()
        except socket.timeout: continue
        with client:
            client.settimeout(2)
            command = bytearray()
            while b'\n' not in command:
                chunk = client.recv(256)
                if not chunk: break
                command.extend(chunk)
                if len(command) > 256: raise ValueError('Oversized test request')
            parts = command.decode('ascii').split()
            result, commit, has_next = 0, '', 0
            if parts[:1] in (['F'], ['R']):
                composition, expanded = '', False
            elif parts[:1] == ['M'] and composition == 'yaoshi':
                expanded, result = True, 1
            elif parts[:1] == ['S']:
                idx = int(parts[1])
                if composition == 'nihao':
                    commit = ['你好', '您好'][idx]
                    composition, result = '', 3
                elif composition == 'yaoshi':
                    all_y = YAOSHI_PAGE1 + (YAOSHI_MORE if expanded else [])
                    if idx == 24:
                        composition, expanded, result = '遥shi', False, 1
                    else:
                        commit = all_y[idx]
                        composition, expanded, result = '', False, 3
                elif composition == '遥shi':
                    commit = '遥' + SHI_CANDS[idx]
                    composition, expanded, result = '', False, 3
            elif parts[:1] == ['K'] and parts[2] == '0':
                key = int(parts[1])
                if 65 <= key <= 90:
                    composition += chr(key).lower()
                    expanded, result = False, 1
                elif key == 8:
                    composition, expanded, result = composition[:-1], False, 1
                elif key == 27:
                    composition, expanded, result = '', False, 1
            preedit = "ni'hao" if composition == 'nihao' else composition
            candidates = ''
            if composition == 'nihao':
                candidates = '你好\n您好'
            elif composition == 'yaoshi':
                all_y = YAOSHI_PAGE1 + (YAOSHI_MORE if expanded else [])
                candidates = '\n'.join(all_y)
                has_next = 0 if expanded else 1
            elif composition == '遥shi':
                candidates = '\n'.join(SHI_CANDS)
            reply = {'result': result, 'preedit': preedit, 'cursor': len(preedit),
                     'selected': 0, 'has_next': has_next, 'candidates': candidates,
                     'commit': commit}
            client.sendall((json.dumps(reply, ensure_ascii=False) + '\n').encode())
finally:
    server.close()
    path.unlink(missing_ok=True)
