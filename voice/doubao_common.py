from __future__ import annotations

import ctypes, ctypes.util, fcntl, gzip, hashlib, json, os, re, secrets, tempfile, threading, time, unicodedata, uuid
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

APP_KEY = "OrnqKvSSrs"
DEFAULT_IDENTITY = Path.home() / ".cache/vinput/doubaoime/credentials.json"
CORRECTIONS_PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "doubao-ime/voice_corrections.json"
IDENTITY_FIELDS = ("device_id", "install_id", "cdid", "openudid", "clientudid")
PRESERVED = frozenset("]})>\u300b\u201d'\"\u3011\u2019\uff09%\u2103:\uff1a")
_TT_MAGIC = bytes.fromhex("746305100000")
_TT_CONST = bytes.fromhex(
    "4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524"
    "f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58"
)
_REG_HEADER_BASE = {
    "aid": 401734, "app_name": "oime", "channel": "official", "package": "com.bytedance.android.doubaoime",
    "app_version": "1.5.1", "app_version_minor": "6", "version_code": 100501006, "update_version_code": 100501006,
    "manifest_version_code": 100501006, "not_request_sender": 1, "release_build": "", "custom": {},
    "device_platform": "android", "os": "Android", "os_version": "14", "os_api": 34, "device_model": "Python protocol test",
    "device_brand": "generic", "device_manufacturer": "generic", "cpu_abi": "arm64-v8a", "language": "zh",
    "timezone": 8, "tz_name": "Asia/Shanghai", "tz_offset": 28800, "access": "wifi", "git_hash": "b416399",
    "sdk_version_code": 4030263, "sdk_target_version": 30, "sdk_version": "4.3.2-rc.13", "sdk_flavor": "cnInner",
    "guest_mode": 0, "is_system_app": 0,
}
_lock, _crypto_lib = threading.Lock(), None
_corr_cache: dict[Path, tuple[tuple[int, int] | None, re.Pattern[str] | None, dict[str, str]]] = {}

def _try_cdll(name: str):
    try:
        return ctypes.CDLL(name)
    except OSError:
        return None

def _load_crypto():
    global _crypto_lib
    if _crypto_lib is not None:
        return _crypto_lib
    with _lock:
        if _crypto_lib is None:
            lib = next((l for c in ("libcrypto.so.4", "libcrypto.so.3", ctypes.util.find_library("crypto")) if c and (l := _try_cdll(c))), None)
            if lib is None:
                raise RuntimeError("OpenSSL libcrypto is required")
            vp, cp, ip = ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)
            lib.EVP_CIPHER_CTX_new.restype = lib.EVP_aes_128_cbc.restype = lib.EVP_chacha20.restype = vp
            lib.EVP_CIPHER_CTX_free.argtypes, lib.EVP_CIPHER_CTX_set_padding.argtypes = [vp], [vp, ctypes.c_int]
            lib.EVP_EncryptInit_ex.argtypes, lib.EVP_EncryptUpdate.argtypes, lib.EVP_EncryptFinal_ex.argtypes = [vp, vp, vp, cp, cp], [vp, vp, ip, cp, ctypes.c_int], [vp, vp, ip]
            _crypto_lib = lib
    return _crypto_lib

def _evp_encrypt(cipher_fn: str, data: bytes, key: bytes, iv: bytes, *, pad: bool) -> bytes:
    lib = _load_crypto()
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise RuntimeError("EVP_CIPHER_CTX_new failed")
    try:
        out, n1, n2 = ctypes.create_string_buffer(len(data) + 32), ctypes.c_int(), ctypes.c_int()
        ok = lib.EVP_EncryptInit_ex(ctx, getattr(lib, cipher_fn)(), None, key, iv) == 1
        lib.EVP_CIPHER_CTX_set_padding(ctx, int(pad))
        ok = ok and (not data or lib.EVP_EncryptUpdate(ctx, out, ctypes.byref(n1), data, len(data)) == 1)
        ok = ok and (not pad or lib.EVP_EncryptFinal_ex(ctx, ctypes.byref(out, n1.value), ctypes.byref(n2)) == 1)
        if not ok:
            raise RuntimeError(f"OpenSSL EVP error in {cipher_fn}")
        return out.raw[: n1.value + n2.value]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)

def encode_tt_encrypt(gzip_bytes: bytes, salt: bytes | None = None) -> bytes:
    salt = secrets.token_bytes(32) if salt is None else salt
    if len(salt) != 32:
        raise ValueError("ttEncrypt salt must contain exactly 32 bytes")
    digest = hashlib.sha512(hashlib.sha512(salt).digest() + _TT_CONST).digest()
    payload = hashlib.sha512(gzip_bytes).digest() + gzip_bytes
    return _TT_MAGIC + salt + _evp_encrypt("EVP_aes_128_cbc", payload, digest[:16], digest[16:32], pad=True)

def chacha20_xor(data: bytes, key: bytes, nonce: bytes, counter: int = 0) -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20 requires a 32-byte key and 12-byte nonce")
    return _evp_encrypt("EVP_chacha20", data, key, counter.to_bytes(4, "little") + nonce, pad=False) if data else b""

def new_installation() -> dict:
    return {"openudid": secrets.token_hex(10), "clientudid": str(uuid.uuid4()),
            "cdid": str(uuid.uuid4()), "first_install_time": int(time.time() * 1000)}

def registration_request(state: dict) -> dict:
    req_id = str(uuid.uuid4())
    header = {**_REG_HEADER_BASE, "openudid": state["openudid"], "clientudid": state["clientudid"],
              "cdid": state["cdid"], "req_id": req_id, "apk_first_install_time": state["first_install_time"]}
    return {"url": "https://log.snssdk.com/service/2/device_register/", "params": {"req_id": req_id, "tt_data": "a"},
            "headers": {"Content-Type": "application/octet-stream;tt-data=a"},
            "body": {"magic_tag": "ss_app_log", "_gen_time": int(time.time() * 1000), "header": header}}

def register_device(request: dict) -> tuple[dict, dict]:
    raw = json.dumps(request["body"], ensure_ascii=False, separators=(",", ":")).encode()
    content = encode_tt_encrypt(gzip.compress(raw, mtime=0))
    with urlopen(Request(request["url"] + "?" + urlencode(request["params"]), data=content, headers=request["headers"]), timeout=20) as resp:
        body = json.loads(resp.read())
    did = body.get("device_id_str") or str(body.get("device_id") or "")
    iid = body.get("install_id_str") or str(body.get("install_id") or "")
    if not did or not iid or did == "0" or iid == "0":
        raise RuntimeError("Registration did not return nonzero device and installation IDs")
    return {"device_id": did, "install_id": iid}, body

def save_identity(path: Path, state: dict) -> None:
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(state, out); out.flush(); os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def _valid_identity(state: object) -> bool:
    return isinstance(state, dict) and all(state.get(k) and str(state[k]) != "0" for k in IDENTITY_FIELDS)

def ensure_identity(path: Path | str = DEFAULT_IDENTITY) -> dict:
    resolved = Path(path).expanduser()
    try:
        if resolved.exists() and _valid_identity(cached := json.loads(resolved.read_text(encoding="utf-8"))):
            return cached
    except (OSError, ValueError):
        pass
    resolved.parent.mkdir(parents=True, exist_ok=True)
    with resolved.with_suffix(resolved.suffix + ".lock").open("a") as lock:
        os.fchmod(lock.fileno(), 0o600)
        deadline = time.monotonic() + 30
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except BlockingIOError:
                if time.monotonic() >= deadline: raise TimeoutError("Identity lock deadline expired") from None
                time.sleep(0.05)
        state = json.loads(resolved.read_text(encoding="utf-8")) if resolved.exists() else new_installation()
        if not isinstance(state, dict): raise ValueError("Identity cache must be a JSON object")
        if state.get("device_id") or state.get("install_id"):
            if not _valid_identity(state): raise ValueError("Identity cache contains an incomplete or zero identity")
            resolved.chmod(0o600); return state
        if not all(state.get(k) for k in ("cdid", "openudid", "clientudid", "first_install_time")):
            raise ValueError("Identity cache contains an incomplete installation")
        save_identity(resolved, state)
        state.update(register_device(registration_request(state))[0])
        save_identity(resolved, state); resolved.chmod(0o600)
        return state

def _trim_punct(val: str) -> str:
    end = len(val)
    while end and val[end - 1] not in PRESERVED and unicodedata.category(val[end - 1]).startswith("P"):
        end -= 1
    return val[:end]

def remove_trailing_punctuation(text: str, *, per_line: bool = False) -> str:
    if not per_line:
        return _trim_punct(text)
    return "".join(
        _trim_punct(ln[:-2]) + "\r\n" if ln.endswith("\r\n") else (_trim_punct(ln[:-1]) + ln[-1] if ln.endswith(("\n", "\r")) else _trim_punct(ln))
        for ln in text.splitlines(keepends=True)
    )

def apply_voice_corrections(text: str, path: Path = CORRECTIONS_PATH) -> str:
    if not text: return text
    try: st = path.stat(); sig: tuple[int, int] | None = (st.st_mtime_ns, st.st_size)
    except OSError: sig = None
    entry = _corr_cache.get(path)
    if entry is None or entry[0] != sig:
        pat, rules = None, {}
        if sig is not None:
            try:
                src = (json.loads(path.read_text(encoding="utf-8")) or {}).get("rules")
                rules = {k: v for k, v in src.items() if isinstance(k, str) and k and isinstance(v, str)} if isinstance(src, dict) else {}
                pat = re.compile("|".join(re.escape(k) for k in sorted(rules, key=len, reverse=True))) if rules else None
            except (OSError, ValueError, AttributeError): pass
        with _lock: _corr_cache[path] = entry = (sig, pat, rules)
    return entry[1].sub(lambda m: entry[2][m.group(0)], text) if entry[1] is not None else text
