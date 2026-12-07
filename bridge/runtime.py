"""Project-local runtime configuration; no desktop changes on import."""
import json, os, shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'config.local.json'
OPTIONS = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
STATE = Path(os.environ.get('DOUBAO_STATE_DIR', OPTIONS.get('state_dir', ROOT / 'work'))).expanduser().resolve()
VERSION, VERSION_DIR = '0.9.2.7', r'C:\DoubaoIme\versions\v0.9.2.7'
KEYBOARD_PREFIX, SETTINGS_PREFIX = STATE / 'wineprefix', STATE / 'settings-prefix'

def executable(key, default):
    val = os.environ.get('DOUBAO_' + key.upper(), OPTIONS.get(key, default))
    found = shutil.which(str(val))
    if not found: raise RuntimeError(f'Missing executable {val!r}; set {key} in config.local.json')
    return str(Path(found).absolute())

def wine(): return executable('wine', 'wine')
def wineserver():
    sib = Path(wine()).with_name('wineserver')
    return executable('wineserver', str(sib) if sib.exists() else 'wineserver')

def config_path(prefix):
    users, req = prefix / 'drive_c/users', OPTIONS.get('wine_user')
    if req:
        if req in ('.', '..') or '/' in req or '\\' in req: raise ValueError('wine_user must be a single directory name')
        cands = [users / req]
    else:
        cands = sorted(p for p in users.iterdir() if p.is_dir() and p.name.lower() not in ('public', 'default', 'all users'))
    if len(cands) != 1: raise RuntimeError('Cannot identify Wine user; set wine_user in config.local.json')
    return cands[0] / 'AppData/Roaming/DoubaoIme/conf/config.json'

def keyboard_socket():
    return Path(os.environ.get('DOUBAO_KEYBOARD_SOCKET', str(Path(os.environ['XDG_RUNTIME_DIR']) / 'doubaoime-keyboard.sock')))

def wine_env(prefix, settings=False):
    dlls = ('winemenubuilder.exe,mshtml=d;mscoree=b;winebus.sys=d' if settings
            else 'winemenubuilder.exe,mscoree,mshtml,winebus.sys,vulkan-1,ImeWatchdog.exe=d')
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEDEBUG='-all', DOUBAO_MANAGED_PREFIX=str(prefix),
               windir=r'C:\windows', WINEDLLOVERRIDES=dlls, LIBGL_ALWAYS_SOFTWARE='1')
    if settings: env['MESA_LOADER_DRIVER_OVERRIDE'] = 'llvmpipe'
    return env
