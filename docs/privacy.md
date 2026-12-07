# Privacy, Network & Sandbox Boundaries

This document describes exactly what data leaves your machine, what stays on disk, and what isolation guarantees DoubaoGO provides in `v1.0.0`.

---

## 1. Network Endpoints

DoubaoGO bridges official ByteDance services and does not claim offline-only operation:

| Component | Endpoint | Purpose | When Active |
|---|---|---|---|
| Official `ImeService.exe` (Wine) | `ime-gw3.oceancloudapi.com` and ByteDance IME services | Cloud candidates, fuzzy pinyin, optional engine telemetry | While typing with `doubao-keyboard.service` (cloud candidates toggleable in Doubao `config.json`) |
| `voice/streaming` | `wss://frontier-audio-ime-ws.doubao.com/ocean/api/v1/ws` | Real-time 16 kHz Opus streaming speech recognition | Strictly while voice dictation is actively recording; idle mic stream is closed |
| `voice/organize` (`127.0.0.1:19283`) | `https://ime.doubao.com/api/v2/ai/text_organization` | LLM disfluency removal and punctuation polishing | Only after a dictation segment finishes |
| `voice/doubao_common.py` | `https://log.snssdk.com/service/2/device_register/` & `https://tnc3-bjlgy.snssdk.com/get_domains/v5/` | One-time device identity registration and domain routing | First voice run when cached credentials are absent |

DoubaoGO itself operates no telemetry server, analytics endpoint, or third-party proxy.

---

## 2. Local Data & Credentials

| Path | Contents | Sensitivity |
|---|---|---|
| `<repo>/work/` (or `$DOUBAO_STATE_DIR`) | Extracted official binaries, isolated Wine prefix, user dictionary, engine logs, `install-manifest.json` | Personal (mode `0700`); never commit or attach to issues |
| `~/.cache/vinput/doubaoime/credentials.json` | Cached device/install IDs for voice streaming and organization | Secret (mode `0600`, file-locked during registration) |
| `~/.config/doubao-ime/user_learning.json` | Context-aware candidate boost/demote counts from `Ctrl+Shift+1-9` and backspace fixes | Personal typing preferences |
| `~/.config/doubao-ime/custom_phrase.txt` | User-defined custom abbreviation expansions | Personal phrases |
| `~/.config/doubao-ime/voice_corrections.json` | Confirmed voice post-edit replacement rules | Personal vocabulary |

### Voice Hygiene
- **Zero Clipboard Reading**: Patched `fcitx5-vinput` (`0001-feat-dictation.patch`) never reads your system clipboard to harvest context.
- **No Raw Audio Archiving**: `voice/streaming` streams Opus frames directly over TLS WebSocket without writing `.wav` recordings to disk.
- **Bounded Engine Logs**: `bridge/keyboard_broker.py` automatically prunes official `.dmp` and `.alog` files under the Wine prefix when they exceed `20 MB`.

---

## 3. Process & Display Isolation (Not a Security Sandbox)

- **Wine + Xvfb Isolation**: `scripts/headless.py` confines `ImeService.exe` to a dedicated `WINEPREFIX` and virtual `Xvfb` display so Windows windows, tray icons, and desktop shortcuts cannot touch your desktop. However, **Wine is not a security sandbox**: official Windows binaries execute with your current Linux user permissions.
- **Same-User Socket Guard**: `bridge/keyboard_broker.py` binds `$XDG_RUNTIME_DIR/doubaoime-keyboard.sock` with mode `0600` and verifies `SO_PEERCRED` UID equality on every accepted connection, rejecting cross-user clients and malformed commands.
- **Loopback-Only Organizer**: `voice/organize` binds strictly to `127.0.0.1` (`DOUBAOIME_PORT`, default `19283`) and enforces a 1 MB request ceiling plus 10-second hard cancellation deadlines.
- **Uninstall Behavior**: `scripts/install.py uninstall` verifies SHA-256 hashes of every managed file before removal and intentionally retains `work/` and `~/.config/doubao-ime/` so your learned vocabulary is preserved.
