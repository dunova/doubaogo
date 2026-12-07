"""Regression tests for keyboard idle guards, persistent broker, and headless optimizations."""
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bridge'))

import keyboard_broker  # noqa: E402
import runtime  # noqa: E402


class HeadlessConfigAndLogsTest(unittest.TestCase):
    def test_enforce_headless_config_preserves_cloud_and_smart_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / 'config.json'
            initial = {
                'appearance': {'fontLevel': 3, 'showStatus': True, 'themeMode': 'system'},
                'keyboard': {
                    'defaultChinese': False,
                    'useShift': True,
                    'useCtrl': True,
                    'enableEnglishMode': True,
                    'enableCloudCandidate': True,
                },
                'status_bar': {'enabled': True, 'pos_x': -1, 'pos_y': -1},
                'voice': {'smartTextEnabled': True},
            }
            cfg_file.write_text(json.dumps(initial), encoding='utf-8')
            self.assertTrue(keyboard_broker.enforce_headless_config(cfg_file))
            updated = json.loads(cfg_file.read_text(encoding='utf-8'))
            self.assertIs(updated['appearance']['showStatus'], False)
            self.assertIs(updated['status_bar']['enabled'], False)
            self.assertIs(updated['keyboard']['defaultChinese'], True)
            self.assertIs(updated['keyboard']['useShift'], False)
            self.assertIs(updated['keyboard']['useCtrl'], False)
            self.assertIs(updated['keyboard']['enableEnglishMode'], False)
            # Cloud candidate and smartText must be strictly preserved
            self.assertIs(updated['keyboard']['enableCloudCandidate'], True)
            self.assertIs(updated['voice']['smartTextEnabled'], True)
            # Idempotent second pass
            self.assertFalse(keyboard_broker.enforce_headless_config(cfg_file))

    def test_prune_doubao_logs_caps_total_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp) / 'log'
            nested = log_dir / 'alog' / 'alog' / 'log'
            nested.mkdir(parents=True)
            f_old_dmp = log_dir / 'ImeService-old.dmp'
            f_old_alog = nested / 'old__ImeService__default.alog.hot'
            f_new_alog = nested / 'new__ImeService__default.alog.hot'
            f_keep = log_dir / 'crash_server.log'

            f_old_dmp.write_bytes(b'a' * 1000)
            f_old_alog.write_bytes(b'b' * 1000)
            f_new_alog.write_bytes(b'c' * 1000)
            f_keep.write_bytes(b'k' * 2000)

            now = time.time()
            os.utime(f_old_dmp, (now - 300, now - 300))
            os.utime(f_old_alog, (now - 200, now - 200))
            os.utime(f_new_alog, (now - 100, now - 100))

            removed = keyboard_broker.prune_doubao_logs(log_dir, max_bytes=1500)
            self.assertEqual(removed, 2)
            self.assertFalse(f_old_dmp.exists())
            self.assertFalse(f_old_alog.exists())
            self.assertTrue(f_new_alog.exists())
            self.assertTrue(f_keep.exists())


class PersistentBrokerLoopTest(unittest.TestCase):
    def test_persistent_oneshot_malformed_and_instant_wakeup_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            sock_path = Path(tmp) / 'broker.sock'
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(str(sock_path))
            server.listen(8)

            wake_r, wake_w = os.pipe()
            os.set_blocking(wake_r, False)
            os.set_blocking(wake_w, False)
            running = True
            seen = []
            send_errors = []

            def handle(cmd):
                seen.append(cmd)
                return {
                    'result': 1 if cmd.startswith('K ') else 0,
                    'cursor': 0,
                    'selected': 0,
                    'has_prev': 0,
                    'has_next': 0,
                    'preedit': '',
                    'candidates': '',
                    'commit': '',
                }

            thread = threading.Thread(
                target=keyboard_broker.serve_forever,
                args=(server, handle, lambda: send_errors.append(1), wake_r, lambda: running),
                daemon=True,
            )
            thread.start()
            try:
                # 1. Persistent connection: 4 commands on one socket
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(2)
                    s.connect(str(sock_path))
                    buf = bytearray()
                    for cmd in ('F', 'K 78 0', 'K 73 0', 'R'):
                        s.sendall((cmd + '\n').encode())
                        while b'\n' not in buf:
                            chunk = s.recv(4096)
                            self.assertTrue(chunk)
                            buf.extend(chunk)
                        line, _, rest = buf.partition(b'\n')
                        buf[:] = rest
                        reply = json.loads(line)
                        self.assertIn('result', reply)

                # 2. One-shot connection
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(2)
                    s.connect(str(sock_path))
                    s.sendall(b'F\n')
                    reply = json.loads(s.recv(4096).decode())
                    self.assertEqual(reply['result'], 0)

                # 3. Malformed client gets disconnected without crashing broker
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as bad:
                    bad.settimeout(2)
                    bad.connect(str(sock_path))
                    bad.sendall(b'\xff\n')
                    self.assertEqual(bad.recv(1024), b'')

                # 4. Broker still serves after malformed client
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(2)
                    s.connect(str(sock_path))
                    s.sendall(b'R\n')
                    reply = json.loads(s.recv(4096).decode())
                    self.assertEqual(reply['result'], 0)

                self.assertEqual(seen, ['F', 'K 78 0', 'K 73 0', 'R', 'F', 'R'])
                self.assertEqual(send_errors, [])
            finally:
                t0 = time.monotonic()
                running = False
                os.write(wake_w, b'x')
                thread.join(timeout=1.0)
                elapsed = time.monotonic() - t0
                server.close()
                os.close(wake_r)
                os.close(wake_w)
            self.assertFalse(thread.is_alive())
            self.assertLess(elapsed, 0.3)


class RuntimeAndSourceGuardsTest(unittest.TestCase):
    def test_runtime_wine_env_overrides(self):
        kb_env = runtime.wine_env(Path('/tmp/kb'), settings=False)
        st_env = runtime.wine_env(Path('/tmp/st'), settings=True)
        self.assertIn('winemenubuilder.exe', kb_env['WINEDLLOVERRIDES'])
        self.assertNotIn('wined3d', st_env['WINEDLLOVERRIDES'])

    def test_headless_keyboard_geometry_shrunk(self):
        headless_src = (ROOT / 'scripts/headless.py').read_text(encoding='utf-8')
        self.assertIn("'64x64x24' if args.prefix == 'keyboard' else '1280x800x24'", headless_src)

    def test_keyboard_cpp_has_idle_guards_and_persistent_client(self):
        cpp = (ROOT / 'fcitx5/keyboard.cpp').read_text(encoding='utf-8')
        self.assertIn('class BrokerClient', cpp)
        self.assertIn('hasActiveComposition_', cpp)
        self.assertIn('if(!hasActiveComposition_&&currentPreedit_.empty())', cpp)
        self.assertIn('if(command=="F"&&!hadActive&&reply.commit.empty()&&!nowActive)', cpp)


if __name__ == '__main__':
    unittest.main()
