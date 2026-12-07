#!/usr/bin/env python3
"""Official Doubao settings GUI via isolated Wine prefix with checked merge."""
import argparse, copy, fcntl, hashlib, json, os, selectors, shutil, socket, subprocess, sys, tempfile, time
from datetime import datetime
from pathlib import Path
from runtime import ROOT, STATE, VERSION, SETTINGS_PREFIX, KEYBOARD_PREFIX, config_path, keyboard_socket, wine, wine_env, wineserver
UNIT = 'doubao-keyboard.service'
def _ctl(*a, **kw): return subprocess.run(['systemctl', '--user', *a], **kw)
def read_config(path):
    if path.stat().st_size > 1024 * 1024: raise ValueError('配置文件过大')
    d = json.loads(path.read_text())
    if not isinstance(d, dict) or not isinstance(d.get('keyboard'), dict): raise ValueError('配置文件格式不正确')
    return d
def write_config(path, data):
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as s: s.write(json.dumps(data, ensure_ascii=False, indent=2) + '\n'); s.flush(); os.fsync(s.fileno())
        os.replace(tmp, path)
    finally: Path(tmp).unlink(missing_ok=True)
def merge_keyboard(before, after, current):
    changes = {k: v for k, v in after['keyboard'].items() if k in before['keyboard'] and before['keyboard'][k] != v}
    merged = copy.deepcopy(current)
    for k, v in changes.items():
        old = before['keyboard'][k]
        if type(v) is not type(old): raise ValueError('选项类型改变：' + k)
        if current['keyboard'].get(k) not in (old, v): raise ValueError('选项被其他程序修改，未覆盖：' + k)
        merged['keyboard'][k] = v
    return merged, changes
def notify(msg):
    if os.getenv('DOUBAO_SETTINGS_QUIET') != '1' and shutil.which('notify-send'):
        subprocess.run(['notify-send', '-a', '豆包设置', '豆包设置', msg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def owns_service():
    m = STATE / 'install-manifest.json'
    if not m.is_file(): return False
    rec = json.loads(m.read_text())
    if rec.get('root') != str(ROOT): return False
    p = Path(_ctl('show', UNIT, '-p', 'FragmentPath', '--value', capture_output=True, text=True, timeout=5).stdout.strip())
    return bool((exp := rec.get('files', {}).get(str(p))) and p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == exp)
def _wait_kb(timeout=30):
    path, end = keyboard_socket(), time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s: s.settimeout(0.5); s.connect(str(path)); return
        except OSError: time.sleep(0.2)
    raise RuntimeError('豆包键盘重启后未就绪，已尝试还原配置')
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--check', action='store_true'); args = ap.parse_args()
    w, live, ui = Path(wine()), config_path(KEYBOARD_PREFIX), config_path(SETTINGS_PREFIX)
    exe = SETTINGS_PREFIX / f'drive_c/DoubaoIme/versions/v{VERSION}/DoubaoImeSettings.exe'
    miss = [str(p) for p in (w, ROOT / 'build/keyboard-host.exe', exe, live) if not p.exists()]
    if miss: raise RuntimeError('缺少设置组件：' + ', '.join(miss))
    if args.check: print(json.dumps({'ready': True, 'live_config': str(live)})); return
    lock = (STATE / 'settings-prefix.lock').open('a')
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: notify('设置窗口已在运行。'); return
    if ui.resolve() == live.resolve(): raise RuntimeError('设置副本不能直接链接到活动配置')
    before = read_config(live); seed = copy.deepcopy(before)
    seed.setdefault('app', {})['lastOpenedTab'], seed.setdefault('update', {})['automaticUpdateEnabled'] = 'keyboard', False
    bdir = STATE / 'settings-backup' / datetime.now().strftime('%Y%m%d-%H%M%S-%f'); bdir.mkdir(mode=0o700, parents=True)
    write_config(ui, seed); write_config(bdir / 'before.json', before); env = wine_env(SETTINGS_PREFIX, settings=True)
    with (bdir / 'ui.log').open('w') as log:
        host = subprocess.Popen([str(w), str(ROOT / 'build/keyboard-host.exe')], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(host.stdout, selectors.EVENT_READ)
                if not sel.select(30) or b'"ready":true' not in host.stdout.readline(): raise RuntimeError('官方设置后台未能启动')
            res = subprocess.run([str(w), str(exe)], env=env, cwd=exe.parent, stdout=log, stderr=log)
        finally: subprocess.run([wineserver(), '-k'], env=env, stdout=log, stderr=log, timeout=10); host.wait(timeout=10)
    if res.returncode: raise RuntimeError('设置程序异常退出；日志：' + str(bdir))
    after = read_config(ui)
    if not merge_keyboard(before, after, read_config(live))[1]: notify('没有键盘配置变更。'); return
    active = owns_service() and _ctl('is-active', '--quiet', UNIT).returncode == 0
    if active: _ctl('stop', UNIT, check=True, timeout=25)
    with (STATE / 'wineprefix.lock').open('a') as el:
        try: fcntl.flock(el, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('键盘进程未由本服务管理，请先停止后再应用')
        cur = read_config(live); merged, changes = merge_keyboard(before, after, cur)
        try:
            write_config(live, merged); fcntl.flock(el, fcntl.LOCK_UN)
            if active: _ctl('start', UNIT, check=True, timeout=40); _wait_kb()
        except Exception:
            if active: _ctl('stop', UNIT, check=True, timeout=25)
            fcntl.flock(el, fcntl.LOCK_EX | fcntl.LOCK_NB); write_config(live, cur); fcntl.flock(el, fcntl.LOCK_UN)
            if active: _ctl('start', UNIT, timeout=40)
            raise
    notify(f'已保存 {len(changes)} 项键盘设置。')
if __name__ == '__main__':
    os.umask(0o077)
    try: main()
    except Exception as e: print(str(e), file=sys.stderr); notify('未能完成设置：' + str(e)); raise SystemExit(1)
