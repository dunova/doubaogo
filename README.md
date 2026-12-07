<div align="center">

<img src="docs/images/hero.png" alt="DoubaoGO Banner" width="100%" />

# DoubaoGO

**Production-grade Linux Fcitx 5 input method combining ByteDance DoubaoIME 0.9.2.7 neural typing with Zero-Wine native Wayland streaming voice dictation and LLM smart organization.**

**English** | [简体中文](README.zh-CN.md)

[![Release v1.0.0](https://img.shields.io/badge/Release-v1.0.0-4F84FF?style=flat-square)](https://github.com/dunova/doubaogo/releases/tag/v1.0.0)
[![Tests](https://img.shields.io/badge/Tests-21%20Pytest%20%2B%2048%20CTest-10B981?style=flat-square)](#testing--verification)
[![Fcitx 5.1+](https://img.shields.io/badge/Fcitx-5.1+-10B981?style=flat-square)](https://fcitx-im.org/)
[![Wayland / X11](https://img.shields.io/badge/Session-Wayland%20%7C%20X11-0EA5E9?style=flat-square)](docs/architecture.md)
[![License MIT](https://img.shields.io/badge/License-MIT-6366F1?style=flat-square)](LICENSE)

[Live Demo](#live-demo-in-motion) · [Features](#why-doubaogo) · [Architecture](#architecture) · [Benchmarks](#verified-v100-benchmarks) · [Quick Start](#quick-start) · [Shortcuts](#shortcuts) · [Testing](#testing--verification) · [Docs](#documentation)

</div>

---

## Live Demo (In Motion)

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/voice_demo.gif" alt="Native Wayland Voice Dictation and Smart Organize Demo" width="100%" /><br />
      <strong>Zero-Wine Native Voice Dictation</strong><br />
      <sub>Live <code>ClientPreedit</code> inline streaming, bottom GTK4 layer-shell waveform capsule, Doubao LLM Smart Organize, and 10s <code>Ctrl+Z</code> Smart Undo.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/keyboard_demo.gif" alt="DoubaoIME 0.9.2.7 Keyboard Typing and Candidate Demotion Demo" width="100%" /><br />
      <strong>DoubaoIME 0.9.2.7 Neural Keyboard</strong><br />
      <sub>Sub-4 ms median keystroke RPC, surrounding-text context sync, 140 ms async cloud candidates, and <code>Ctrl+Shift+1-9</code> instant demotion.</sub>
    </td>
  </tr>
</table>

---

## Why DoubaoGO

DoubaoGO separates **voice dictation** and **keyboard typing** into two clean, isolated planes so Linux users get ByteDance Doubao's full accuracy without Wine audio hacks, focus theft, or broken candidate panels.

### 1. Zero-Wine Native Wayland Voice Pipeline

<img src="docs/images/voice_flow.png" alt="DoubaoGO Voice Flow" width="100%" />

- **Clean Inline `ClientPreedit` Preview**: Real-time ASR text renders directly at your application cursor (`zwp_text_input_v3` / X11 IM) and commits finished sentences incrementally so long dictations never crash rich-text editors.
- **Native GTK4 Layer-Shell Capsule (`overlay/doubao-voice-overlay.c`)**: Bottom-centered, 100% click-through (`KEYBOARD_MODE_NONE` with an empty input region), driven by live `AudioLevel` and `OverlayNotice` signals over D-Bus, with 0% idle CPU when hidden.
- **Doubao LLM Smart Organize (`voice/organize`, port `:19283`)**: Cleans speech disfluencies, resolves homophones, and applies natural punctuation in `408.8 ms` warm over persistent keep-alive TLS connections.
- **10-Second Smart Undo & Self-Learning**: Press **`Ctrl+Z`** within 10 seconds to restore the raw ASR transcript instantly; repeated user edits train `~/.config/doubao-ime/voice_corrections.json` asynchronously without blocking typing.

### 2. Official DoubaoIME 0.9.2.7 Keyboard + Persistent `UserLearner`

<img src="docs/images/candidate_themes.png" alt="Doubao Official Light and Dark Candidate Themes" width="100%" />

- **Full `0.9.2.7` `rpc.dll` x64 Context Integration**: Bridges `RpcPipe_UpdateHostContextUtf8` (`focus_in`, `key_down_sync`, and `backspace`), `RpcPipe_UploadModifyPair`, `RpcPipe_GetInputState`, and graceful `RpcPipe_DeActivate` (`SaveUsrDict`) over a same-user `AF_UNIX` stream socket.
- **Instant Demotion & Correction Learning**: Press **`Ctrl+Shift+1-9`** to demote a misranked candidate on the spot, or backspace and re-select to teach context-aware re-ranking persisted in `~/.config/doubao-ime/user_learning.json` plus custom phrases in `~/.config/doubao-ime/custom_phrase.txt`.
- **1:1 Official ClassicUI Themes**: Ships `themes/Doubao-Official-Light/` and `themes/Doubao-Official-Dark/` matching official `0.9.2.7` card geometry, `#4F84FF` / `#5B8CFF` highlight pills, and `LabelTextSizeFactor=84` numeric labels.

---

## Architecture

```mermaid
flowchart LR
    subgraph Voice["Voice Plane (Zero-Wine Native)"]
        PW["PipeWire Audio"] --> VD["vinput-daemon (fcitx5-vinput + patches 0001..0003)"]
        VD --> VS["voice/streaming (Opus + WS ASR)"]
        VD --> VO["voice/organize (127.0.0.1:19283 LLM)"]
        VD --> OVL["overlay/doubao-voice-overlay (GTK4 Layer-Shell)"]
        VD --> CP["ClientPreedit Inline Text + 10s Ctrl+Z Undo"]
    end

    subgraph Keyboard["Keyboard Plane (Isolated Wine Host)"]
        FC["Fcitx 5 doubaoime.so"] --> BR["AF_UNIX keyboard_broker.py + UserLearner"]
        BR --> KH["Wine keyboard-host.exe (MinGW-w64)"]
        KH --> IM["Doubao 0.9.2.7 ImeService.exe (rpc.dll)"]
    end
```

Deep dive into the `0.9.2.7` x64 RPC ABI, D-Bus contracts, and ClassicUI theme tuning: [docs/architecture.md](docs/architecture.md).

---

## Verified v1.0.0 Benchmarks

All figures below were measured on real `v1.0.0` workloads with `MemorySwapMax=0` enforced across user units:

| Metric | Verified `v1.0.0` Result | Notes |
|---|---|---|
| **Keystroke RPC Latency** | **p50 `3.22 ms`** / **p95 `5.91 ms`** / **p99 `6.49 ms`** | End-to-end `doubaoime.so` -> `keyboard_broker.py` -> `keyboard-host.exe` -> `rpc.dll` |
| **WS Audio Masking / Streaming** | **`184.78 MB/s` XOR**, **0 per-frame threads** | Precomputed XOR mask path in `voice/streaming` with `libopus` + OpenSSL EVP |
| **LLM Smart Organize (`:19283`)** | **`408.8 ms` warm** / **`434.5 ms` cold** | Persistent `KeepAliveHttpsPool` in `voice/organize` |
| **Memory & Swap Footprint** | `vinput-daemon` **`9.51 MB` RSS** (`0 kB VmSwap`); `doubao-keyboard` **`434.8 MB` PSS** (`0 kB VmSwap`) | All 5 systemd user services verified at **`0 kB VmSwap`** |
| **Codebase Slimming** | **`2,795` active LOC** vs `5,660` baseline (**`-50.62%`**) | Zero feature regression; dead Wine-voice and duplicate scripts purged |

---

## Quick Start

Full dependency lists for **Arch / Omarchy**, **Ubuntu**, and **Fedora**, plus `innoextract` and troubleshooting, live in [docs/installation.md](docs/installation.md).

### 1. Build Native Components & Windows RPC Host

```bash
git clone https://github.com/dunova/doubaogo.git
cd doubaogo

# Compile Windows x64 RPC host (MinGW-w64)
mkdir -p build
x86_64-w64-mingw32-gcc -O2 -s -Wall -Wextra -Wno-cast-function-type -fno-tree-loop-distribute-patterns \
  -nostdlib -Wl,--entry=mainCRTStartup bridge/keyboard_host.c -o build/keyboard-host.exe \
  -lkernel32 -luser32 -ladvapi32

# Build Fcitx 5 keyboard addon (doubaoime.so) and Wayland voice overlay (doubao-voice-overlay)
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j"$(nproc)"
```

### 2. Extract Official DoubaoIME 0.9.2.7 & Install

```bash
# Supply your own official DoubaoIME 0.9.2.7 Windows installer (SHA-256 verified by prepare.py)
python3 scripts/prepare.py extract --installer /path/to/DoubaoIME_Installer_0.9.2.7_release.exe
python3 scripts/prepare.py init

# Install Fcitx 5 addon, overlay binary, launchers, and systemd user units
python3 scripts/install.py install --enable
fcitx5 --replace -d
```

### 3. Install Official ClassicUI Themes, Voice Adapters & `fcitx5-vinput` Patches

```bash
# Install 1:1 Light & Dark ClassicUI themes
mkdir -p ~/.local/share/fcitx5/themes
cp -r themes/Doubao-Official-Light themes/Doubao-Official-Dark ~/.local/share/fcitx5/themes/

# Install Zero-Wine voice streaming + organize adapters
mkdir -p ~/.local/share/vinput/providers/doubaoime ~/.local/share/vinput/services
install -m 644 voice/doubao_common.py ~/.local/share/vinput/providers/doubaoime/
install -m 755 voice/streaming ~/.local/share/vinput/providers/doubaoime/streaming
install -m 755 voice/organize ~/.local/share/vinput/services/doubaoime-organize

# Apply DoubaoGO voice patch series (0001..0003) onto upstream fcitx5-vinput commit 5808fd0
git clone https://github.com/xifan2333/fcitx5-vinput /tmp/fcitx5-vinput
git -C /tmp/fcitx5-vinput checkout 5808fd0
git -C /tmp/fcitx5-vinput am "$PWD"/patches/fcitx5-vinput/000*.patch
```

See [docs/installation.md](docs/installation.md) for building the patched `fcitx5-vinput` tree, setting ClassicUI `EnableFractionalScale=False`, and enabling the user services.

---

## Shortcuts

| Shortcut | Action | Plane |
|---|---|---|
| **`Space`** / **`1-9`** | Commit highlighted or numbered candidate | Keyboard |
| **`-` / `=`** or **`PgUp` / `PgDn`** | Previous / next candidate page (also `,` / `.`) | Keyboard |
| **`Ctrl+Shift+1-9`** | **Instant demotion** of misranked candidate + persistent learning | Keyboard |
| **`Esc`** | Cancel active preedit composition | Keyboard |
| **`Right Alt`** / **`Right Ctrl`** | Hold-to-talk (`Right Alt`) or tap-to-toggle (`Right Ctrl`) voice dictation | Voice |
| **`Ctrl+Z`** | **10s Smart Undo** back to raw ASR transcript after LLM organization | Voice |
| **`Right Shift`** | Open voice command and scene configuration palette | Voice |

---

## Testing & Verification

All automated suites run isolated without mutating your desktop session:

```bash
# 1. Core unit test suite (installer atomicity, settings merge, keyboard readiness & perf)
pytest -q tests/

# 2. Staged install, systemd unit syntax verification, and clean uninstall
python3 tests/integration_install.py

# 3. Isolated Fcitx 5 + D-Bus + mock engine end-to-end integration test
python3 scripts/headless.py --prefix none -- dbus-run-session -- python3 tests/integration_fcitx.py --mock-engine

# 4. Full headless Wine + official Doubao 0.9.2.7 keyboard engine integration test
python3 scripts/headless.py --prefix keyboard -- python3 tests/integration_keyboard.py
```

---

## Documentation

- [Architecture & Protocol Reference](docs/architecture.md): Dual-plane design, `0.9.2.7` `rpc.dll` x64 ABI, D-Bus contracts, and ClassicUI theme mechanics.
- [Installation Guide](docs/installation.md): Arch / Omarchy, Ubuntu, and Fedora setup, `fcitx5-vinput` patch build, systemd services, and troubleshooting.
- [Privacy & Sandbox Boundaries](docs/privacy.md): Network endpoints, local state paths, credential storage, and process isolation guarantees.
- [Release Notes (v1.0.0)](docs/releases/1.0.0.md) & [Changelog](CHANGELOG.md).
- [Contributing](CONTRIBUTING.md) & [Third-Party Notices](THIRD_PARTY.md).

---

## License

- **Core repository (`bridge/`, `fcitx5/`, `overlay/`, `voice/`, `themes/`, `scripts/`, `tests/`, docs)**: [MIT License](LICENSE).
- **Upstream voice patches (`patches/fcitx5-vinput/`)**: **GPL-3.0**, derived from `fcitx5-vinput` (`5808fd0`) and applied separately to the upstream tree at build time (never linked into the MIT components).
- **Official DoubaoIME 0.9.2.7 runtime**: Proprietary software owned by ByteDance, supplied by the user and never redistributed by this repository. See [THIRD_PARTY.md](THIRD_PARTY.md) for full notices.
