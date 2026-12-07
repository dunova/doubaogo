#!/usr/bin/env python3
"""Prepare pinned official Doubao components in private checkout state."""
import argparse, hashlib, os, shutil, subprocess, sys, tempfile, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
from runtime import ROOT, STATE, VERSION, VERSION_DIR, KEYBOARD_PREFIX, SETTINGS_PREFIX, wine, executable
INSTALLER_NAME = 'DoubaoIME_Installer_0.9.2.7_release.exe'
INSTALLER_URL = 'https://lf-wave.doubaocdn.com/obj/doubao-ime/app/windows/' + INSTALLER_NAME
INSTALLER_SHA = 'd777027cc822a67dac04ba502616f6e6216a54c06681e21f8f45ef0a89cec5db'
RPC_SHA = 'e3ee88527bf6bd38156e86b93413ca004a829809ad51f064a42db44814e9a5d5'
MONO_SHA = 'df2dfc1665c2511882e7cabd56eafd0c0a3d94e5a7e86f969277f6c189d418d3'
def verify(path, expected):
    with Path(path).open('rb') as s:
        if hashlib.file_digest(s, 'sha256').hexdigest() != expected: raise RuntimeError('Unsupported or modified input: ' + str(path))
def _download_installer(dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.dl-', dir=dest.parent)
    os.close(fd); tmp = Path(tmp_name)
    try:
        print('Downloading official DoubaoIME ' + VERSION + ' installer from ByteDance CDN...')
        curl = shutil.which('curl')
        if curl:
            subprocess.run([curl, '-fL', '--retry', '3', '--progress-bar', '-o', str(tmp), INSTALLER_URL], check=True)
        else:
            with urllib.request.urlopen(INSTALLER_URL, timeout=60) as r, tmp.open('wb') as out:
                shutil.copyfileobj(r, out)
        verify(tmp, INSTALLER_SHA)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
        return dest
    finally:
        tmp.unlink(missing_ok=True)
def _resolve_installer(installer, force_download=False):
    if installer and not force_download: return installer
    candidates = [STATE / 'cache' / INSTALLER_NAME, Path.home() / 'Downloads' / INSTALLER_NAME]
    if not force_download:
        for cand in candidates:
            if cand.is_file():
                try:
                    verify(cand, INSTALLER_SHA)
                    print('Found verified installer: ' + str(cand))
                    return cand
                except RuntimeError:
                    pass
    return _download_installer(STATE / 'cache' / INSTALLER_NAME)
def extract(installer=None, force_download=False):
    target = STATE / 'app'
    if target.exists(): verify(target / f'versions/v{VERSION}/rpc.dll', RPC_SHA); print('Official files already extracted'); return
    src_exe = _resolve_installer(installer, force_download=force_download)
    verify(src_exe, INSTALLER_SHA)
    with tempfile.TemporaryDirectory(prefix='extract-', dir=STATE) as tmp:
        subprocess.run([executable('innoextract', 'innoextract'), '-d', tmp, str(src_exe)], check=True)
        app = Path(tmp) / 'app'; verify(app / f'versions/v{VERSION}/rpc.dll', RPC_SHA); shutil.move(str(app), target)
    print('Verified and extracted DoubaoIME ' + VERSION)
def initialize(kind, mono, font):
    prefix = SETTINGS_PREFIX if kind == 'settings' else KEYBOARD_PREFIX
    if os.environ.get('DOUBAO_MANAGED_PREFIX') != str(prefix): raise RuntimeError('Initialization requires the private display/prefix wrapper')
    app = STATE / 'app'; verify(app / f'versions/v{VERSION}/rpc.dll', RPC_SHA)
    if not (ROOT / 'build/keyboard-host.exe').is_file(): raise RuntimeError('Missing build/keyboard-host.exe')
    marker = prefix / '.doubao-release-managed'
    if prefix.exists() and not marker.exists(): raise RuntimeError('Refusing to initialize an unowned Wine prefix')
    prefix.mkdir(parents=True, exist_ok=True); marker.touch(mode=0o600)
    env = dict(os.environ, WINEDLLOVERRIDES='winemenubuilder.exe,mshtml,mscoree=d')
    subprocess.run([wine(), 'wineboot', '-u'], env=env, check=True, timeout=120)
    dest = prefix / 'drive_c/DoubaoIme'
    if not dest.exists(): shutil.copytree(app, dest)
    verify(dest / f'versions/v{VERSION}/rpc.dll', RPC_SHA)
    for hive in ('HKCU', 'HKLM'):
        subprocess.run([wine(), 'reg', 'add', hive + r'\SOFTWARE\DoubaoIme', '/v', 'VersionDir', '/t', 'REG_SZ', '/d', VERSION_DIR, '/f'], check=True, timeout=45)
    with (STATE / f'initialize-{kind}.log').open('w+') as log:
        res = subprocess.run([wine(), str(ROOT / 'build/keyboard-host.exe')], input='Q\n', text=True, stdout=log, stderr=log, timeout=60)
        log.seek(0)
        if res.returncode or '"ready":true' not in log.read(): raise RuntimeError('Official keyboard engine failed to initialize; see initialization log')
    if kind == 'settings':
        if not mono or not font: raise RuntimeError('Settings requires --mono-msi and --font')
        verify(mono, MONO_SHA)
        subprocess.run([wine(), 'msiexec', '/i', str(mono), '/qn'], check=True, timeout=300)
        subprocess.run([wine(), 'regsvr32', '/s', 'windowscodecs.dll'], check=True, timeout=45)
        fonts = prefix / 'drive_c/windows/Fonts'; fonts.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(font, fonts / 'NotoSansCJK-Regular.ttc')
    print('Prepared private ' + kind + ' runtime')
def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest='action', required=True)
    ext = sub.add_parser('extract')
    ext.add_argument('--installer', type=Path, required=False)
    ext.add_argument('--download', action='store_true')
    for name in ('init', '_init'):
        p = sub.add_parser(name)
        if name == 'init': p.add_argument('--settings', action='store_true')
        else: p.add_argument('kind', choices=['keyboard', 'settings'])
        p.add_argument('--mono-msi', type=Path); p.add_argument('--font', type=Path)
    args = ap.parse_args(); STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.action == 'extract':
        extract(args.installer.expanduser().resolve() if args.installer else None, force_download=args.download)
    elif args.action == '_init': initialize(args.kind, args.mono_msi, args.font)
    else:
        for kind in (['keyboard', 'settings'] if args.settings else ['keyboard']):
            cmd = [sys.executable, str(ROOT / 'scripts/headless.py'), '--prefix', kind, '--', sys.executable, str(Path(__file__).resolve()), '_init', kind]
            for flag, val in (('--mono-msi', args.mono_msi), ('--font', args.font)):
                if val: cmd += [flag, str(val.expanduser().resolve())]
            subprocess.run(cmd, check=True)
if __name__ == '__main__': os.umask(0o077); main()
