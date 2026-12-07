#!/usr/bin/env python3
"""Install reviewed Doubao keyboard and Wayland voice overlay files."""
import argparse, hashlib, json, os, shlex, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
from runtime import ROOT, STATE
def digest(data): return hashlib.sha256(data).hexdigest()
def unit_quote(v): return '"' + str(v).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'
def _unit(desc, after, cmd, extra, wanted):
    return (f'[Unit]\nDescription={desc}\nAfter={after}\nPartOf=graphical-session.target\n\n'
            f'[Service]\nExecStart={unit_quote(cmd)}\nMemorySwapMax=0\n{extra}\nUMask=0077\n\n'
            f'[Install]\nWantedBy={wanted}\n')
def plan(prefix, unit_dir, settings=False):
    for v in (ROOT, STATE, prefix, unit_dir):
        if any(c in str(v) for c in '\n\r\x00'): raise ValueError('Installation paths must not contain control characters')
    files = {}
    def put(path, data, mode=0o644): files[path] = (data.encode() if isinstance(data, str) else data, mode)
    def launcher(name, args):
        p = prefix / 'bin' / name
        put(p, f'#!/bin/sh\nexport DOUBAO_STATE_DIR={shlex.quote(str(STATE))}\nexec {shlex.join([sys.executable, *map(str, args)])} "$@"\n', 0o755)
        return p
    lib = prefix / 'lib/fcitx5/doubaoime.so'
    src_lib = next((p for p in (ROOT / 'build/doubaoime.so', ROOT / 'build/fcitx/doubaoime.so') if p.is_file()), ROOT / 'build/doubaoime.so')
    put(lib, src_lib.read_bytes())
    put(prefix / 'share/fcitx5/addon/doubaoime.conf',
        (ROOT / 'fcitx5/doubaoime.conf').read_text().replace('Library=doubaoime', 'Library=' + str(lib.with_suffix(''))))
    put(prefix / 'share/fcitx5/inputmethod/doubao.conf', (ROOT / 'fcitx5/doubao.conf').read_bytes())
    put(prefix / 'share/icons/hicolor/scalable/apps/doubao-ime-linux.svg', (ROOT / 'fcitx5/icons/doubao-ime-linux.svg').read_bytes())
    if (ROOT / 'fcitx5/icons/doubaogo.png').exists():
        png = (ROOT / 'fcitx5/icons/doubaogo.png').read_bytes()
        for n in ('doubaogo-settings.png', 'doubao-ime-linux.png'): put(prefix / 'share/icons/hicolor/256x256/apps' / n, png)
    kb = launcher('doubao-keyboard', [ROOT / 'scripts/headless.py', '--prefix', 'keyboard', '--', sys.executable, ROOT / 'bridge/keyboard_broker.py'])
    put(unit_dir / 'doubao-keyboard.service', _unit('Doubao keyboard for Fcitx 5', 'graphical-session.target', kb,
        'Restart=always\nRestartSec=2\nTimeoutStopSec=20\nKillMode=mixed', 'graphical-session.target default.target'))
    overlay = next((p for p in (ROOT / 'build/fcitx/doubao-voice-overlay', ROOT / 'build/doubao-voice-overlay') if p.is_file()), None)
    if overlay:
        ob = prefix / 'bin/doubao-voice-overlay'; put(ob, overlay.read_bytes(), 0o755)
        put(unit_dir / 'doubao-voice-overlay.service', _unit('Doubao voice overlay for Wayland',
            'graphical-session.target vinput-daemon.service', ob, 'Restart=on-failure\nRestartSec=1', 'graphical-session.target'))
    if settings:
        cmd = str(launcher('doubao-settings', [ROOT / 'bridge/settings.py']))
        dcmd = cmd.replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
        put(prefix / 'share/applications/doubao-settings.desktop',
            f'[Desktop Entry]\nType=Application\nName=DoubaoGO Settings\nName[zh_CN]=DoubaoGO 输入法设置\nExec="{dcmd}"\nIcon=doubaogo-settings\nTerminal=false\nCategories=Settings;Utility;\n')
    return files
def atomic(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.doubao-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as s: s.write(data); s.flush(); os.fsync(s.fileno())
        os.chmod(tmp, mode); os.replace(tmp, path)
    finally: Path(tmp).unlink(missing_ok=True)
def apply(files, manifest):
    if manifest.exists(): raise RuntimeError('Already installed; uninstall first using the existing manifest')
    conflicts = [str(p) for p in files if p.exists() or p.is_symlink()]
    if conflicts: raise RuntimeError('Existing files will not be replaced: ' + ', '.join(conflicts))
    written = []
    try:
        for path, (data, mode) in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)); written.append(path)
            atomic(path, data, mode)
        atomic(manifest, (json.dumps({'root': str(ROOT), 'files': {str(p): digest(d) for p, (d, _) in files.items()}}, indent=2) + '\n').encode(), 0o600)
    except BaseException:
        for path in reversed(written): path.unlink(missing_ok=True)
        raise
def remove(manifest):
    rec = json.loads(manifest.read_text())
    if rec.get('root') != str(ROOT): raise RuntimeError('Manifest belongs to a different checkout')
    paths = [Path(n) for n in rec['files']]
    for p in paths:
        if p.is_symlink() or (p.exists() and digest(p.read_bytes()) != rec['files'][str(p)]):
            raise RuntimeError('Installed file modified; retained all files: ' + str(p))
    for p in paths: p.unlink(missing_ok=True)
    manifest.unlink()
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('action', choices=['install', 'uninstall'])
    ap.add_argument('--prefix', type=Path, default=Path.home() / '.local')
    ap.add_argument('--unit-dir', type=Path, default=Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'systemd/user')
    ap.add_argument('--settings', action='store_true'); ap.add_argument('--enable', action='store_true'); ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args(); manifest = STATE / 'install-manifest.json'
    prefix, unit_dir = args.prefix.expanduser().resolve(), args.unit_dir.expanduser().resolve()
    if args.action == 'uninstall':
        if args.dry_run: print(manifest.read_text()); return
        for name in json.loads(manifest.read_text())['files']:
            p = Path(name)
            if p.parent == unit_dir and p.suffix == '.service' and subprocess.run(['systemctl', '--user', 'is-active', '--quiet', p.name]).returncode == 0:
                raise RuntimeError('Stop and disable this service before uninstall: ' + p.name)
        remove(manifest); print('Integration files removed; private runtime and settings retained.'); return
    if not (ROOT / 'build/keyboard-host.exe').is_file(): raise RuntimeError('Build Windows helper first')
    if args.settings: subprocess.run([sys.executable, str(ROOT / 'bridge/settings.py'), '--check'], check=True)
    files = plan(prefix, unit_dir, args.settings)
    if args.dry_run: print('\n'.join(map(str, files))); return
    for stale in (prefix / 'lib/fcitx5/doubaovoice.so', prefix / 'share/fcitx5/addon/doubaovoice.conf'): stale.unlink(missing_ok=True)
    apply(files, manifest)
    if args.enable:
        subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
        for p in files:
            if p.suffix == '.service': subprocess.run(['systemctl', '--user', 'enable', '--now', p.name], check=True)
    print('Installed files.')
if __name__ == '__main__': main()
