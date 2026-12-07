# Architecture & Protocol Reference

DoubaoGO splits Linux input handling into two isolated planes so that **voice dictation** never touches Wine and **keyboard typing** runs inside a single minimal, headless Wine process with sub-4 ms median RPC latency.

---

## 1. Dual-Plane Design

```mermaid
flowchart LR
    subgraph Voice["Voice Plane (Zero-Wine Native)"]
        A["PipeWire / ALSA"] --> B["vinput-daemon (fcitx5-vinput + 0001..0003)"]
        B -->|PCM 16kHz| C["voice/streaming (Opus + WS)"]
        B -->|HTTP 127.0.0.1:19283| D["voice/organize (Doubao LLM)"]
        B -->|D-Bus AudioLevel & OverlayNotice| E["overlay/doubao-voice-overlay"]
        B -->|ClientPreedit & commitString| F["Active Linux Application"]
    end

    subgraph Keyboard["Keyboard Plane (Isolated Wine Host)"]
        G["Fcitx 5 doubaoime.so"] -->|AF_UNIX + SO_PEERCRED| H["bridge/keyboard_broker.py + UserLearner"]
        H -->|stdin/stdout JSON| I["Wine build/keyboard-host.exe"]
        I -->|Named Pipe rpc.dll| J["Doubao 0.9.2.7 ImeService.exe"]
    end
```

### Key Isolation Guarantees
1. **Zero-Wine Voice**: Audio capture, 10 ms `libopus` encoding, WebSocket XOR masking (`184.78 MB/s`, zero per-frame thread allocation), OpenSSL EVP ChaCha20/AES encryption (`voice/doubao_common.py`), and `:19283` LLM organization all execute natively on Linux.
2. **Headless Keyboard Container**: `scripts/headless.py` starts a private `Xvfb` display and pins `WINEPREFIX` to the checkout's isolated `work/wineprefix`, disabling `winemenubuilder.exe`, `mscoree`, `mshtml`, `winebus.sys`, `vulkan-1`, and `ImeWatchdog.exe`.
3. **Zero Swap Jitter**: User systemd units set `MemorySwapMax=0`, keeping `vinput-daemon` (`9.51 MB` RSS) and `doubao-keyboard` (`434.8 MB` PSS) at `0 kB VmSwap`.

---

## 2. Verified DoubaoIME `0.9.2.7` `rpc.dll` x64 ABI

The Windows bridge (`bridge/keyboard_host.c`) is compiled with MinGW-w64 (`-nostdlib`, `mainCRTStartup`) and dynamically loads `C:\DoubaoIme\versions\v0.9.2.7\rpc.dll`.

| Artifact | Pinned SHA-256 |
|---|---|
| `DoubaoIME_Installer_0.9.2.7_release.exe` | `d777027cc822a67dac04ba502616f6e6216a54c06681e21f8f45ef0a89cec5db` |
| `versions/v0.9.2.7/rpc.dll` | `e3ee88527bf6bd38156e86b93413ca004a829809ad51f064a42db44814e9a5d5` |

All `RpcPipe_*` calls take the named pipe endpoint string `\\.\pipe\ObricIme\oime-server` as their first parameter (not a C++ object pointer):

```c
void RpcPipe_EnsureServerRunning(void);
void RpcPipe_FocusIn(const char *endpoint, const char *host_application);
void RpcPipe_FocusOut(const char *endpoint);
void RpcPipe_DeActivate(const char *endpoint);
void RpcPipe_SetUIElementShowState(const char *endpoint, int show);

int  RpcPipe_KeyDown(const char *endpoint, unsigned int packed_key,
                     UINT_PTR timestamp_us, const char *host_application);
int  RpcPipe_KeyUp(const char *endpoint, unsigned int packed_key);

int  RpcPipe_GetCompTextUtf8(const char *endpoint, char *text, int capacity, int *cursor);
int  RpcPipe_GetCandidateListUtf8(const char *endpoint, char *text, int capacity,
                                  int *selected, int *has_prev, int *has_next);
int  RpcPipe_GetCommitTextUtf8(const char *endpoint, char *text, int capacity);

void RpcPipe_UpdateHostContextUtf8(const char *endpoint,
                                   const char *before_utf8,
                                   const char *after_utf8,
                                   const char *selected_utf8,
                                   ULONGLONG timestamp_ms,
                                   const char *reason,
                                   const char *host_exe,
                                   ULONGLONG window_id);
void RpcPipe_UploadModifyPair(const char *endpoint, const char *payload_utf8, int length);
int  RpcPipe_GetInputState(const char *endpoint, int index, int *out_value);
```

### ABI Details & Semantics
- **Packed Virtual Key (`packed_key`)**: Combines Windows VK code in the low byte with modifier flags: `Ctrl = 0x0400`, `Alt = 0x0800`, `Shift = 0x1000`, `CapsLock = 0x2000`.
- **Timestamp & Host Parameter**: `RpcPipe_KeyDown` expects `GetTickCount64() * 1000` (microseconds) as argument 3 and `"fcitx5-doubao.exe"` as argument 4.
- **Return Codes**: `KeyDown` returns `0` (not consumed), `1` (consumed/composing), `3` (commit occurred), or `< 0` (error).
- **Candidate Format**: `RpcPipe_GetCandidateListUtf8` writes a newline-delimited UTF-8 buffer and returns byte length, not candidate count. Segmented selection may modify preedit without committing the whole sentence.
- **Direct Launch & Graceful Flush**: `keyboard_host.c` writes `VersionDir` to both `HKCU` and `HKLM` registry keys in-process and spawns `ImeService.exe` directly with `DETACHED_PROCESS | CREATE_NO_WINDOW`, falling back to `RpcPipe_EnsureServerRunning`. On `Q` shutdown, it sends `VK_ESCAPE`, `RpcPipe_FocusOut`, and `RpcPipe_DeActivate` so `ImeService.exe` flushes user dictionary updates (`SaveUsrDict`).

---

## 3. Local `AF_UNIX` Broker Protocol & `UserLearner`

`fcitx5/keyboard.cpp` communicates with `bridge/keyboard_broker.py` over `$XDG_RUNTIME_DIR/doubaoime-keyboard.sock` (mode `0600`, validated via `SO_PEERCRED` to match `os.getuid()`).

| Command | Format | Semantics |
|---|---|---|
| Focus in | `F` | Escape, FocusOut, FocusIn, hide Windows UI, return snapshot |
| Reset / Focus out | `R` | Escape + FocusOut, clear active composition |
| Key event | `K <packed_vk> <0\|1>` | `0` = KeyDown, `1` = KeyUp |
| Select candidate | `S <display_index>` | Remap display index via `UserLearner`, move cursor, press `VK_SPACE` |
| Expand candidates | `M <target_index>` | Move engine cursor to load further candidate pages |
| Instant demote | `D <display_index>` | Demote candidate in `UserLearner`, persist to disk, re-rank immediately |
| Context sync | `C <before_hex> <after_hex> <reason>` | Calls `RpcPipe_UpdateHostContextUtf8` (`focus_in`, `key_down_sync`, `backspace`) |
| Upload modify pair | `U <payload_hex>` | Calls `RpcPipe_UploadModifyPair` on backspace correction |
| Cloud poll | `P` | Snapshot refresh triggered 140 ms after typing by `fcitx5/keyboard.cpp` |
| Input state | `I` | Queries `RpcPipe_GetInputState` bitmask (`0..3`) |
| Clean quit | `Q` | Invokes `shutdown_clean` inside `keyboard-host.exe` |

### `UserLearner` Re-ranking & Persistence
- **Storage**: `~/.config/doubao-ime/user_learning.json` (atomic `.tmp` + `os.replace`) and `~/.config/doubao-ime/custom_phrase.txt` (hot-reloaded on `mtime` change).
- **Context Keys**: Scores candidates across 4-, 3-, and 2-character left-context suffixes (`<ctx_tail>|<preedit>`) with 3x weight plus a global `|<preedit>` fallback.
- **Backspace Correction**: Deleting a recent commit and re-selecting another word for the same pinyin automatically boosts the replacement, demotes the deleted word, and sends `U <hex>` to `RpcPipe_UploadModifyPair`.
- **Idle-State Protection**: When no active preedit exists, `fcitx5/keyboard.cpp` passes navigation/edit keys (`BackSpace`, `Delete`, `Return`, arrows, `Home`, `End`, `PgUp`, `PgDn`) straight to the target app, preventing backspace repeat storms.

---

## 4. D-Bus Contracts & Wayland Voice Overlay

The voice subsystem exposes two session D-Bus interfaces:

### `org.fcitx.Vinput.Service` (owned by `vinput-daemon` on `/org/fcitx/Vinput`)
Added by `patches/fcitx5-vinput/0003-feat-overlay-smart-undo-and-stability.patch`:
- `StatusChanged(s state)`: Emits `"recording"`, `"inferring"`, `"postprocessing"`, `"idle"`, or `"error"`.
- `AudioLevel(d level)`: Emits normalized microphone RMS (`0.0` to `1.0`) at approximately 35 Hz strictly during active recording.
- `OverlayNotice(s notice)`: Triggers transient toast states (`"toast_undo"`, `"toast_undo_done"`, `"toast_unfocused"`).

### `com.doubao.VoiceOverlay` (owned by `overlay/doubao-voice-overlay` on `/com/doubao/VoiceOverlay`)
- Methods: `ShowState(s state)` and `Hide()`.
- **Wayland Layer-Shell & Pure-C Cairo Flat Bar**:
  - Namespace: `"doubao-voice-overlay"`, `GTK_LAYER_SHELL_LAYER_OVERLAY`, exclusive zone `-1`, bottom-centered (`14 px` margin).
  - Geometry & Theme Sync: `0px` sharp pure-black (`#000000`) rectangle (`30 px` height, `1 px #242424` frame, `2 px` left theme stripe) with `colors.toml` live loading (`stat()` cached + `SIGUSR1` instant reload + `DOUBAO_OVERLAY_ACCENT` override), zero external PNG assets (`2x2` clockwise Cairo pixel-matrix for `智能整理中` + `2 px` bottom sweep rail), and relative-luminance contrast selection for the `[Ctrl+Z]` keycap.
  - Adaptive Silence Gate: Suppresses idle wave motion below adaptive `noise_floor * 1.6 + 0.008` (all `13` bars rest flat at `3 px`) and applies `peak_ref` normalization + `pow(norm, 0.58)` for responsive voice bars on normal speech.
  - Focus & Click-through: `GTK_LAYER_SHELL_KEYBOARD_MODE_NONE` plus an empty `cairo_region_t` input region applied on both `realize` and `map`.
- **Zero Idle CPU**: Frame tick callbacks (`gtk_widget_add_tick_callback`) run only while visible or fading out and detach cleanly upon hiding.
- **Daemon Crash Safety**: Subscribes to `org.freedesktop.DBus.NameOwnerChanged` for `org.fcitx.Vinput` and auto-hides if the daemon exits unexpectedly.
- **Clean `ClientPreedit` Contract**: When `com.doubao.VoiceOverlay` is present on the session bus, patched `fcitx5-vinput` suppresses textual status banners inside `ClientPreedit` so only clean underlined live speech text appears in the editor.

---

## 5. ClassicUI Theme Mechanics

`themes/Doubao-Official-Light/` and `themes/Doubao-Official-Dark/` reproduce the visual grammar of official DoubaoIME `0.9.2.7` (`color_light.xml`, `color_dark.xml`, and `bk_image_3.svg`) for Fcitx 5 ClassicUI:

1. **Color Format**: Official `#AARRGGBB` values are converted to Fcitx 5 `#RRGGBBAA` (for example `#4F84FFFF` light highlight pill and `#5B8CFFFF` dark highlight pill).
2. **`LabelTextSizeFactor=84`**: Scales candidate numbers `1..9` to 84% of candidate text height, matching the subtle typographic hierarchy of the official panel.
3. **`Optional|Color` Sub-Sections**: Fcitx 5 ClassicUI expects optional colors under dedicated INI sub-sections with a `Value=` key (`[InputPanel/CandidateLabelColor]`, `[InputPanel/HighlightCandidateLabelColor]`, `[InputPanel/CandidateCommentColor]`, `[InputPanel/HighlightCandidateCommentColor]`) so candidate labels and comments render with calibrated opacity instead of inheriting raw foreground contrast.
4. **Sharp HiDPI Rendering (`EnableFractionalScale=False`)**: Under fractional Wayland scaling (such as 125% or 150%), ClassicUI's `ScaleWithDPI=True` combined with fractional scaling can soften 9-slice SVG borders (`panel.svg`, `highlight.svg`). Setting `EnableFractionalScale=False` in `~/.config/fcitx5/conf/classicui.conf` keeps pixel-crisp shadows and pill edges while letting Fcitx 5 scale cleanly by DPI.
