#!/usr/bin/env python3
"""Private X server and exclusive, project-local Wine prefix."""
import argparse, fcntl, os, selectors, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
from runtime import STATE, KEYBOARD_PREFIX, SETTINGS_PREFIX, executable, wine_env, wineserver
class _Stop(BaseException): pass
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prefix', choices=['keyboard', 'settings', 'none'], default='keyboard')
    ap.add_argument('command', nargs=argparse.REMAINDER); args = ap.parse_args()
    cmd = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not cmd: ap.error('command required after --')
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    prefix = {'keyboard': KEYBOARD_PREFIX, 'settings': SETTINGS_PREFIX, 'none': None}[args.prefix]
    if prefix:
        lock = (STATE / (prefix.name + '.lock')).open('a')
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('Wine prefix already in use: ' + str(prefix))
    env = wine_env(prefix, args.prefix == 'settings') if prefix else dict(os.environ)
    env.pop('WAYLAND_DISPLAY', None); env['LIBGL_ALWAYS_SOFTWARE'] = '1'
    if args.prefix == 'settings': env['MESA_LOADER_DRIVER_OVERRIDE'] = 'llvmpipe'
    disp = next((d for d in range(95, 120) if not Path(f'/tmp/.X11-unix/X{d}').exists() and not Path(f'/tmp/.X{d}-lock').exists()), 95)
    screen_geom = '64x64x24' if args.prefix == 'keyboard' else '1280x800x24'
    read_fd, write_fd = os.pipe(); child = None
    with (STATE / 'xvfb.log').open('a') as log:
        xvfb = subprocess.Popen([executable('xvfb', 'Xvfb'), f':{disp}', '-displayfd', str(write_fd),
            '-screen', '0', screen_geom, '-nolisten', 'tcp', '-ac'], pass_fds=(write_fd,), stdout=log, stderr=log)
        os.close(write_fd)
        def stop(sig, _):
            if child and child.poll() is None: raise _Stop(sig)
            raise SystemExit(128 + sig)
        signal.signal(signal.SIGTERM, stop); signal.signal(signal.SIGINT, stop)
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(read_fd, selectors.EVENT_READ)
                if not sel.select(10): raise RuntimeError('Xvfb startup timed out')
                display = os.read(read_fd, 32).decode().strip()
            if not display.isdecimal(): raise RuntimeError('Xvfb failed; see work/xvfb.log')
            env['DISPLAY'], env['DOUBAO_PRIVATE_DISPLAY'] = ':' + display, '1'
            child = subprocess.Popen(cmd, env=env); return child.wait()
        except _Stop as s: return 0 if s.args[0] == signal.SIGTERM else 128 + s.args[0]
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_IGN); signal.signal(signal.SIGINT, signal.SIG_IGN)
            if child and child.poll() is None:
                child.terminate()
                try: child.wait(timeout=5)
                except subprocess.TimeoutExpired: child.kill(); child.wait()
            try:
                if prefix:
                    time.sleep(0.35); ws = wineserver()
                    try: subprocess.run([ws, '-w'], env=env, stdout=log, stderr=log, timeout=0.25)
                    except subprocess.TimeoutExpired:
                        subprocess.run([ws, '-k'], env=env, stdout=log, stderr=log, timeout=10)
                        subprocess.run([ws, '-w'], env=env, stdout=log, stderr=log, timeout=10)
            finally:
                xvfb.terminate()
                try: xvfb.wait(timeout=5)
                except subprocess.TimeoutExpired: xvfb.kill(); xvfb.wait()
                os.close(read_fd)
if __name__ == '__main__': os.umask(0o077); raise SystemExit(main())
