#!/usr/bin/env python3
"""Install, configure, diagnose, and uninstall DoubaoGO components."""
import argparse, hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
from runtime import ROOT, STATE, VERSION, KEYBOARD_PREFIX, keyboard_socket

RPC_SHA = 'e3ee88527bf6bd38156e86b93413ca004a829809ad51f064a42db44814e9a5d5'

def digest(data): return hashlib.sha256(data).hexdigest()

def unit_quote(v): return '"' + str(v).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'

def _unit(desc, after, cmd, extra, wanted, part_of='graphical-session.target'):
    head = f'[Unit]\nDescription={desc}\nAfter={after}\n'
    if part_of: head += f'PartOf={part_of}\n'
    return (head + f'\n[Service]\nExecStart={unit_quote(cmd)}\nMemorySwapMax=0\n{extra}\nUMask=0077\n\n'
            f'[Install]\nWantedBy={wanted}\n')

def plan(prefix, unit_dir, settings=False):
    for v in (ROOT, STATE, prefix, unit_dir):
        if any(c in str(v) for c in '\n\r\x00'):
            raise ValueError('Installation paths must not contain control characters')
    files = {}
    def put(path, data, mode=0o644): files[path] = (data.encode() if isinstance(data, str) else data, mode)
    def launcher(name, args, extra_env=''):
        p = prefix / 'bin' / name
        env_line = extra_env or f'export DOUBAO_STATE_DIR={shlex.quote(str(STATE))}'
        put(p, f'#!/bin/sh\n{env_line}\nexec {shlex.join([sys.executable, *map(str, args)])} "$@"\n', 0o755)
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
        for n in ('doubaogo-settings.png', 'doubao-ime-linux.png'):
            put(prefix / 'share/icons/hicolor/256x256/apps' / n, png)

    for theme_dir in sorted((ROOT / 'themes').iterdir()):
        if not theme_dir.is_dir(): continue
        for asset in sorted(theme_dir.rglob('*')):
            if asset.is_file():
                put(prefix / 'share/fcitx5/themes' / theme_dir.name / asset.relative_to(theme_dir), asset.read_bytes())

    voice_dir = ROOT / 'voice'
    if (voice_dir / 'doubao_common.py').is_file():
        put(prefix / 'share/vinput/providers/doubaoime/doubao_common.py', (voice_dir / 'doubao_common.py').read_bytes())
    if (voice_dir / 'streaming').is_file():
        put(prefix / 'share/vinput/providers/doubaoime/streaming', (voice_dir / 'streaming').read_bytes(), 0o755)
    if (voice_dir / 'organize').is_file():
        org_script = prefix / 'share/vinput/adapters/doubaoime/organize'
        put(org_script, (voice_dir / 'organize').read_bytes(), 0o755)
        org_bin = launcher('doubaoime-organize', [org_script], 'export DOUBAOIME_PORT="${DOUBAOIME_PORT:-19283}"')
        put(unit_dir / 'doubaoime-organize.service',
            _unit('Doubao IME Smart Organize Local HTTP Adapter', 'network-online.target',
                  org_bin, 'Restart=always\nRestartSec=2', 'default.target', part_of=None))

    skin_dir = STATE / f'app/versions/v{VERSION}/files/data/skin/default'
    for asset_name in ('organize_feather.png', 'organize_star.png'):
        asset_path = skin_dir / asset_name
        if asset_path.is_file():
            put(prefix / 'share/doubao-ime-linux/assets' / asset_name, asset_path.read_bytes())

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

def _backup_file(path):
    if not (path.exists() or path.is_symlink()): return None
    ts = time.strftime('%Y%m%d-%H%M%S')
    bak = path.with_name(f'{path.name}.bak.{ts}')
    n = 1
    while bak.exists() or bak.is_symlink():
        bak = path.with_name(f'{path.name}.bak.{ts}.{n}'); n += 1
    shutil.move(str(path), str(bak))
    return bak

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

def apply_reinstall(files, manifest):
    if manifest.exists():
        rec = json.loads(manifest.read_text())
        for name, expected_sha in rec.get('files', {}).items():
            p = Path(name)
            if p.is_symlink(): _backup_file(p)
            elif p.is_file():
                if digest(p.read_bytes()) == expected_sha: p.unlink(missing_ok=True)
                else: _backup_file(p)
        manifest.unlink(missing_ok=True)
    for p in files:
        if p.exists() or p.is_symlink(): _backup_file(p)
    apply(files, manifest)

def remove(manifest):
    rec = json.loads(manifest.read_text())
    if rec.get('root') != str(ROOT): raise RuntimeError('Manifest belongs to a different checkout')
    paths = [Path(n) for n in rec['files']]
    for p in paths:
        if p.is_symlink() or (p.exists() and digest(p.read_bytes()) != rec['files'][str(p)]):
            raise RuntimeError('Installed file modified; retained all files: ' + str(p))
    for p in paths: p.unlink(missing_ok=True)
    manifest.unlink()

def _merge_ini_lines(existing, updates):
    lines = existing.splitlines() if existing else []
    seen, out = set(), []
    for line in lines:
        s = line.strip()
        if s and not s.startswith('#') and not s.startswith('[') and '=' in line:
            k = line.split('=', 1)[0].strip()
            if k in updates:
                if k not in seen:
                    out.append(f'{k}={updates[k]}'); seen.add(k)
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen: out.append(f'{k}={v}')
    return '\n'.join(out).rstrip('\n') + '\n'

def _update_fcitx_profile(existing):
    if not existing.strip():
        return ('[Groups/0]\n# Group Name\nName=Default\n# Layout\nDefault Layout=us\n'
                '# Default Input Method\nDefaultIM=doubao\n\n[Groups/0/Items/0]\n# Name\n'
                'Name=keyboard-us\n# Layout\n# Layout=\n\n[Groups/0/Items/1]\n# Name\n'
                'Name=doubao\n# Layout\n# Layout=\n\n[GroupOrder]\n0=Default\n')
    lines = existing.splitlines()
    if any(l.strip() == 'Name=doubao' for l in lines):
        return existing
    indices = [int(m.group(1)) for l in lines if (m := re.match(r'^\[Groups/0/Items/(\d+)\]$', l.strip()))]
    next_idx = (max(indices) + 1) if indices else 0
    block = [f'[Groups/0/Items/{next_idx}]', '# Name', 'Name=doubao', '# Layout', '# Layout=', '']
    out, inserted = [], False
    for i, line in enumerate(lines):
        if line.strip() == '[GroupOrder]':
            if out and out[-1].strip(): out.append('')
            out.extend(block); inserted = True
        if line.strip().startswith('DefaultIM='):
            val = line.split('=', 1)[1].strip()
            if not val or val.startswith('keyboard-'):
                line = 'DefaultIM=doubao'
        out.append(line)
    if not inserted:
        if out and out[-1].strip(): out.append('')
        out.extend(block)
    return '\n'.join(out).rstrip('\n') + '\n'

def _upsert_by_id(items, entry):
    out, replaced = [], False
    for item in items:
        if isinstance(item, dict) and item.get('id') == entry['id']:
            out.append(entry); replaced = True
        else:
            out.append(item)
    if not replaced: out.append(entry)
    return out

def _merge_vinput_config(existing_text, prefix):
    data = json.loads(existing_text) if existing_text.strip() else {'version': '>=2.4.0'}
    data.setdefault('version', '>=2.4.0')
    gl = data.setdefault('global', {})
    gl.setdefault('capture_device', 'default')
    gl.setdefault('duck_output_while_recording', False)
    gl.setdefault('duck_output_volume', 0.25)

    asr = data.setdefault('asr', {})
    if not asr.get('active_provider') or asr.get('active_provider') in ('sherpa-onnx', 'local'):
        asr['active_provider'] = 'provider.doubaoime.streaming'
    asr.setdefault('normalize_audio', True)
    asr.setdefault('input_gain', 1)
    vad = asr.setdefault('vad', {})
    vad.setdefault('enabled', False)
    asr['providers'] = _upsert_by_id(asr.get('providers', []), {
        'id': 'provider.doubaoime.streaming',
        'type': 'command',
        'command': 'python3',
        'args': [str(prefix / 'share/vinput/providers/doubaoime/streaming')],
        'timeout_ms': 60000,
    })

    llm = data.setdefault('llm', {})
    llm['providers'] = _upsert_by_id(llm.get('providers', []), {
        'id': 'doubaoime_local',
        'base_url': 'http://127.0.0.1:19283/v1',
    })
    llm['adapters'] = _upsert_by_id(llm.get('adapters', []), {
        'id': 'adapter.doubaoime.organize',
        'command': 'python3',
        'args': [str(prefix / 'share/vinput/adapters/doubaoime/organize')],
        'env': {
            'DOUBAOIME_IDENTITY_PATH': '',
            'DOUBAOIME_NO_TRAILING_PUNCTUATION': '',
            'DOUBAOIME_PORT': '19283',
        },
    })

    scenes = data.setdefault('scenes', {})
    if not scenes.get('active_scene') or scenes.get('active_scene') == '__raw__':
        scenes['active_scene'] = 'organize'
    defs = scenes.get('definitions', [])
    if not any(isinstance(d, dict) and d.get('id') == '__raw__' for d in defs):
        defs.append({'id': '__raw__', 'count': 0})
    defs = _upsert_by_id(defs, {
        'id': '__command__',
        'prompt': '<vinput-asr>\n{{asr}}\n</vinput-asr>',
        'provider_id': 'doubaoime_local',
        'model': 'doubaoime-organize',
        'raw_cand': False,
        'raw_prev': False,
    })
    defs = _upsert_by_id(defs, {
        'id': 'organize',
        'label': '智能文字整理',
        'prompt': '<vinput-asr>\n{{asr}}\n</vinput-asr>',
        'provider_id': 'doubaoime_local',
        'model': 'doubaoime-organize',
        'timeout_ms': 12000,
        'raw_cand': False,
        'raw_prev': False,
    })
    scenes['definitions'] = defs
    return json.dumps(data, indent=4, ensure_ascii=False) + '\n'

def _theme_settings(theme):
    t = 'compact' if theme == 'auto' else theme
    if t == 'omarchy':
        return {'UseDarkTheme': 'True', 'Theme': 'omarchy', 'DarkTheme': 'omarchy'}
    if t in ('official-dark', 'official-light'):
        return {
            'UseDarkTheme': 'False' if t == 'official-light' else 'True',
            'Theme': 'Doubao-Official-Light',
            'DarkTheme': 'Doubao-Official-Dark',
        }
    return {
        'UseDarkTheme': 'False' if t == 'light' else 'True',
        'Theme': 'Doubao-Compact-Light',
        'DarkTheme': 'Doubao-Compact-Dark',
    }

def configure(prefix, config_dir, theme='auto', dry_run=False):
    changed = []
    def write_if_changed(path, new_text):
        old_text = path.read_text() if path.is_file() else ''
        if old_text == new_text: return
        changed.append(str(path))
        if dry_run: return
        if path.exists() or path.is_symlink():
            bak = _backup_file(path)
            if bak: print('Backed up', path, '->', bak)
        atomic(path, new_text.encode(), 0o644)

    classic = config_dir / 'fcitx5/conf/classicui.conf'
    updates = {
        'Vertical Candidate List': 'False',
        'PerScreenDPI': 'True',
        'EnableFractionalScale': 'False',
        **_theme_settings(theme),
    }
    write_if_changed(classic, _merge_ini_lines(classic.read_text() if classic.is_file() else '', updates))

    profile = config_dir / 'fcitx5/profile'
    write_if_changed(profile, _update_fcitx_profile(profile.read_text() if profile.is_file() else ''))

    vcfg = config_dir / 'vinput/config.json'
    new_vcfg = _merge_vinput_config(vcfg.read_text() if vcfg.is_file() else '', prefix)
    if (not vcfg.is_file()) or json.loads(vcfg.read_text()) != json.loads(new_vcfg):
        changed.append(str(vcfg))
        if not dry_run:
            if vcfg.exists() or vcfg.is_symlink():
                bak = _backup_file(vcfg)
                if bak: print('Backed up', vcfg, '->', bak)
            atomic(vcfg, new_vcfg.encode(), 0o644)

    override = config_dir / 'systemd/user/vinput-daemon.service.d/override.conf'
    if not override.exists():
        ov_text = ('[Service]\nRestart=always\nRestartSec=2\nMemorySwapMax=0\n'
                   'Environment=VINPUT_CAPTURE_IDLE_DESTROY_MS=120000\n')
        changed.append(str(override))
        if not dry_run: atomic(override, ov_text.encode(), 0o644)

    print(('Would update: ' if dry_run else 'Configured: ') + (', '.join(changed) if changed else 'already up to date'))
    return changed

def _find_vinput_addon(prefix):
    for d in (prefix / 'lib/fcitx5', Path('/usr/lib/fcitx5'), Path('/usr/lib64/fcitx5'),
              Path('/usr/lib/x86_64-linux-gnu/fcitx5'), Path('/usr/local/lib/fcitx5')):
        if (d / 'fcitx5-vinput.so').is_file(): return d / 'fcitx5-vinput.so'
    return None

def doctor(prefix, config_dir):
    fails, warns = 0, 0
    def check(level, name, ok, hint=''):
        nonlocal fails, warns
        tag = 'PASS' if ok else level
        print(f'[{tag}] {name}' + ('' if ok or not hint else f' -> {hint}'))
        if not ok:
            if level == 'FAIL': fails += 1
            else: warns += 1

    check('FAIL', 'doubaoime.so addon', (prefix / 'lib/fcitx5/doubaoime.so').is_file(), 'run install.py install')
    check('FAIL', 'doubao-voice-overlay binary', (prefix / 'bin/doubao-voice-overlay').is_file(), 'run install.py install')
    check('FAIL', 'keyboard-host.exe', (ROOT / 'build/keyboard-host.exe').is_file(), 'build or download keyboard-host.exe')

    rpc = STATE / f'app/versions/v{VERSION}/rpc.dll'
    rpc_ok = rpc.is_file() and digest(rpc.read_bytes()) == RPC_SHA
    check('FAIL', f'Official DoubaoIME {VERSION} rpc.dll', rpc_ok, 'run prepare.py extract')
    check('FAIL', 'Isolated Wine keyboard prefix', (KEYBOARD_PREFIX / 'drive_c/DoubaoIme').is_dir(), 'run prepare.py init')

    check('FAIL', 'voice/streaming adapter', (prefix / 'share/vinput/providers/doubaoime/streaming').is_file(), 'run install.py install')
    check('FAIL', 'voice/organize adapter', (prefix / 'share/vinput/adapters/doubaoime/organize').is_file(), 'run install.py install')
    assets_ok = all((prefix / 'share/doubao-ime-linux/assets' / n).is_file() for n in ('organize_feather.png', 'organize_star.png'))
    check('WARN', 'Official overlay PNG assets', assets_ok, 'extract DoubaoIME and re-run install.py install')

    vinput_bin = shutil.which('vinput-daemon', path=f"{prefix / 'bin'}:{os.environ.get('PATH', '')}")
    check('WARN', 'vinput-daemon executable', bool(vinput_bin), 'install patched fcitx5-vinput or re-run install.sh without --no-voice')
    check('WARN', 'fcitx5-vinput.so addon', bool(_find_vinput_addon(prefix)), 'install patched fcitx5-vinput')

    themes_ok = all((prefix / 'share/fcitx5/themes' / t / 'theme.conf').is_file()
                    for t in ('Doubao-Compact-Light', 'Doubao-Compact-Dark', 'Doubao-Official-Light', 'Doubao-Official-Dark'))
    check('FAIL', 'DoubaoGO ClassicUI themes', themes_ok, 'run install.py install')
    classic = config_dir / 'fcitx5/conf/classicui.conf'
    classic_txt = classic.read_text() if classic.is_file() else ''
    has_theme = any(tok in classic_txt for tok in ('Doubao-Compact-', 'Doubao-Official-', 'Theme=omarchy'))
    check('WARN', 'ClassicUI theme & EnableFractionalScale=False',
          has_theme and 'EnableFractionalScale=False' in classic_txt, 'run install.py configure')
    prof = config_dir / 'fcitx5/profile'
    check('WARN', 'Fcitx 5 profile contains doubao', prof.is_file() and 'Name=doubao' in prof.read_text(), 'run install.py configure')
    vcfg = config_dir / 'vinput/config.json'
    check('WARN', 'vinput config wired to doubaoime', vcfg.is_file() and 'provider.doubaoime.streaming' in vcfg.read_text(), 'run install.py configure')

    bus = subprocess.run(['systemctl', '--user', 'list-units'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if bus.returncode == 0:
        for svc in ('doubao-keyboard.service', 'doubao-voice-overlay.service', 'doubaoime-organize.service', 'vinput-daemon.service'):
            lvl = 'FAIL' if svc == 'doubao-keyboard.service' else 'WARN'
            res = subprocess.run(['systemctl', '--user', 'is-active', '--quiet', svc])
            check(lvl, f'systemd {svc} active', res.returncode == 0, f'systemctl --user restart {svc}')
        fcitx_up = subprocess.run(['pgrep', '-u', str(os.getuid()), '-x', 'fcitx5'], stdout=subprocess.DEVNULL).returncode == 0
        check('WARN', 'fcitx5 daemon running', fcitx_up, 'fcitx5 --replace -d')
        try: sock_ok = keyboard_socket().is_socket()
        except KeyError: sock_ok = False
        check('WARN', 'keyboard RPC socket ready', sock_ok, 'check journalctl --user -u doubao-keyboard.service')
        try:
            with urllib.request.urlopen('http://127.0.0.1:19283/health', timeout=2) as r:
                org_ok = r.status == 200
        except Exception:
            org_ok = False
        check('WARN', 'Smart Organize HTTP :19283 healthy', org_ok, 'check journalctl --user -u doubaoime-organize.service')
    else:
        print('[INFO] systemd user D-Bus unavailable; skipped live service checks')

    print(f'Doctor summary: {fails} failure(s), {warns} warning(s)')
    return 1 if fails else 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('action', choices=['install', 'uninstall', 'configure', 'doctor'])
    ap.add_argument('--prefix', type=Path, default=Path.home() / '.local')
    ap.add_argument('--unit-dir', type=Path, default=Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'systemd/user')
    ap.add_argument('--config-dir', type=Path, default=Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')))
    ap.add_argument('--theme', choices=['auto', 'compact', 'dark', 'light', 'official-dark', 'official-light', 'omarchy'], default='auto')
    ap.add_argument('--settings', action='store_true'); ap.add_argument('--enable', action='store_true')
    ap.add_argument('--reinstall', action='store_true'); ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args(); manifest = STATE / 'install-manifest.json'
    prefix = args.prefix.expanduser().resolve()
    unit_dir = args.unit_dir.expanduser().resolve()
    config_dir = args.config_dir.expanduser().resolve()

    if args.action == 'configure':
        configure(prefix, config_dir, theme=args.theme, dry_run=args.dry_run); return
    if args.action == 'doctor':
        raise SystemExit(doctor(prefix, config_dir))
    if args.action == 'uninstall':
        if args.dry_run: print(manifest.read_text()); return
        for name in json.loads(manifest.read_text())['files']:
            p = Path(name)
            if p.parent == unit_dir and p.suffix == '.service' and subprocess.run(['systemctl', '--user', 'is-active', '--quiet', p.name]).returncode == 0:
                frag = subprocess.run(['systemctl', '--user', 'show', '-p', 'FragmentPath', '--value', p.name],
                                      text=True, capture_output=True).stdout.strip()
                if not frag or Path(frag).resolve() == p.resolve():
                    raise RuntimeError('Stop and disable this service before uninstall: ' + p.name)
        remove(manifest); print('Integration files removed; private runtime and settings retained.'); return

    if not (ROOT / 'build/keyboard-host.exe').is_file(): raise RuntimeError('Build Windows helper first')
    if args.settings: subprocess.run([sys.executable, str(ROOT / 'bridge/settings.py'), '--check'], check=True)
    files = plan(prefix, unit_dir, args.settings)
    if args.dry_run: print('\n'.join(map(str, files))); return
    for stale in (prefix / 'lib/fcitx5/doubaovoice.so', prefix / 'share/fcitx5/addon/doubaovoice.conf',
                  prefix / 'share/vinput/services/doubaoime-organize'):
        stale.unlink(missing_ok=True)
    if args.reinstall: apply_reinstall(files, manifest)
    else: apply(files, manifest)
    if args.enable:
        subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
        for p in files:
            if p.suffix == '.service': subprocess.run(['systemctl', '--user', 'enable', '--now', p.name], check=True)
    print('Installed files.')

if __name__ == '__main__': main()
