<div align="center">

<img src="docs/images/hero.png" alt="DoubaoGO v1.3.0 Banner" width="100%" />

# DoubaoGO

**Production-grade Linux Fcitx 5 input method combining ByteDance DoubaoIME `0.9.2.7` neural typing, Zero-Wine Wayland streaming voice dictation, LLM smart organization, and a native Omarchy-grade flat dynamic UI.**

**English** | [简体中文](README.zh-CN.md)

[![Release v1.3.0](https://img.shields.io/badge/Release-v1.3.0-8BCBB1?style=flat-square&labelColor=101815)](https://github.com/dunova/doubaogo/releases/tag/v1.3.0)
[![Tests](https://img.shields.io/badge/Tests-34%20Pytest%20%2B%2048%20CTest-10B981?style=flat-square&labelColor=101815)](#testing--verification)
[![Fcitx 5.1+](https://img.shields.io/badge/Fcitx-5.1+-10B981?style=flat-square&labelColor=101815)](https://fcitx-im.org/)
[![Wayland / X11](https://img.shields.io/badge/Session-Wayland%20%7C%20X11-0EA5E9?style=flat-square&labelColor=101815)](docs/architecture.md)
[![Omarchy Ready](https://img.shields.io/badge/Desktop-Omarchy%20Flat%20UI-8BCBB1?style=flat-square&labelColor=101815)](#new-v130-ui--visual-system)
[![License MIT](https://img.shields.io/badge/License-MIT-6366F1?style=flat-square&labelColor=101815)](LICENSE)

[Why DoubaoGO](#why-doubaogo) · [Live Demo](#live-demo-in-motion) · [New UI](#new-v130-ui--visual-system) · [Core Capabilities](#core-capabilities) · [Quick Start](#quick-start) · [Architecture](#architecture) · [Shortcuts](#shortcuts) · [FAQ](#faq)

</div>

---

## Why DoubaoGO

Getting fast, accurate Chinese typing and dictation on Linux (especially tiling Wayland compositors like Hyprland and Sway) usually breaks on three fronts: weak local dictionaries, Wine audio glitches or focus theft during dictation, and floating overlays that clash visually with your desktop. DoubaoGO isolates **voice dictation** and **keyboard typing** into two clean planes to solve all three:

| Dimension | Conventional Linux / Wine IME Setups | **DoubaoGO `v1.3.0`** |
| :--- | :--- | :--- |
| **Pinyin & Context Accuracy** | Small offline lexicons or weak sentence models | **Full `0.9.2.7` `rpc.dll` context bridge** with surrounding-text sync & async cloud refresh |
| **Personal Ranking & Habits** | Manual paging; misranked words keep coming back | **`UserLearner v2` statistical engine**: 1-hit context promotion, `Ctrl+Shift+1-9` demotion, 30-day decay |
| **Voice Dictation & AI Polish** | Buggy Wine mic capture, raw text without punctuation | **Zero-Wine PipeWire streaming ASR** + `:19283` LLM Smart Organize + **10s `Ctrl+Z` Smart Undo** |
| **Desktop UI Coherence** | Skeuomorphic rounded gray pills & hardcoded blue logos | **Pure-C Cairo `0px` flat black bar** + **live `colors.toml` theme sync** + **Omarchy-native theme parity** |
| **Silence Hygiene & Memory** | Fake idle waves wobbling continuously; swap bloat | **Adaptive silence gate (zero idle motion)** + boosted speech response; `0%` hidden CPU; **`0 kB VmSwap`** |

---

## Live Demo (In Motion)

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/voice_demo.gif" alt="DoubaoGO v1.3.0 Flat Wayland Voice Bar and Smart Organize Demo" width="100%" /><br />
      <strong>`v1.3.0` Flat Voice Bar × Live Streaming Preedit</strong><br />
      <sub>13 bars rest crisp and still at `3px` during silence, surge dynamically on normal speech, transition into a `2x2` clockwise organizing matrix, and show a high-contrast <code>[Ctrl+Z]</code> undo keycap.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/keyboard_demo.gif" alt="DoubaoIME 0.9.2.7 Keyboard Typing and Candidate Demotion Demo" width="100%" /><br />
      <strong>DoubaoIME `0.9.2.7` Keyboard × `UserLearner v2`</strong><br />
      <sub>Sub-4 ms median keystroke RPC, surrounding-text context sync, 140 ms async cloud candidates, and instant <code>Ctrl+Shift+1-9</code> demotion.</sub>
    </td>
  </tr>
</table>

---

## New `v1.3.0` UI & Visual System

`v1.3.0` eliminates the legacy ByteDance rounded pill, drop shadows, neon blue gradient, and `organize_feather.png` asset, replacing them with a zero-PNG vector visual system engineered to match sharp tiling desktops like **Omarchy**:

<img src="docs/images/ui_showcase.png" alt="DoubaoGO v1.3.0 Omarchy Flat UI and Multi-Theme Adaptation Showcase" width="100%" />

1. **Pure-C Cairo `0px` Zero-Radius Voice Bar (`overlay/doubao-voice-overlay.c`)**
   - Crisp `0px` corners, solid `#000000` fill, `1px #242424` outer hairline, `2px` left theme accent stripe, and compact `30px` height matching pure-black candidate panels and Hyprland borders.
   - Anchored bottom-centered via `gtk4-layer-shell` with an empty input region (`KEYBOARD_MODE_NONE`) for 100% click-through and `0%` CPU when hidden.
2. **Real-Time Omarchy `colors.toml` Theme Sync + `SIGUSR1` Live Reload**
   - Inspects `~/.local/state/omarchy/current/theme/colors.toml` via `stat()` (`mtime` / `inode` cached) on startup and every state activation, plus `SIGUSR1` reload hooks and `DOUBAO_OVERLAY_ACCENT` override support.
   - Computes relative luminance (`0.2126*R + 0.7152*G + 0.0722*B`) to auto-select crisp black or white text inside the `[Ctrl+Z]` keycap across bright and dark palettes.
3. **Silence-Still Gate + Adaptive High-Sensitivity Voice Response**
   - **Zero Idle Motion**: Removed fake `ripple` animation and idle REC pulsing. While silent or below `noise_floor * 1.6 + 0.008`, all `13` bars rest flat and pixel-identical at `3px`.
   - **Adaptive AGC & Perceptual Curve**: Tracks ambient `noise_floor` and vocal `peak_ref` dynamically and applies `pow(norm, 0.58)` so normal conversational speech produces lively, expressive movement without shouting.
4. **Zero-PNG `2x2` Pixel-Matrix Logo & `2px` Bottom Sweep Rail**
   - Renders the clockwise `2x2` matrix icon, `2px` bottom progress rail, undo arrow `↺`, and completion check `✓` purely in Cairo vectors with zero external PNG files.
5. **Omarchy-First Theme Detection, System `Sans` Default & Official Fallbacks**
   - `--theme auto` preserves native Omarchy themes and sets `EnableFractionalScale=False` for razor-sharp HiDPI edges, using standard Linux `Sans` typography.
   - Non-Omarchy users or fans of the ByteDance card style can still select `--theme dark` or `--theme light` (`Doubao-Official-Dark` / `Doubao-Official-Light`):

<img src="docs/images/candidate_themes.png" alt="Doubao Official Light and Dark Candidate Themes" width="100%" />

---

## Core Capabilities

### 1. Zero-Wine Native Wayland Voice Pipeline

<img src="docs/images/voice_flow.png" alt="DoubaoGO v1.3.0 Voice Flow" width="100%" />

- **Clean Inline `ClientPreedit` Preview**: Renders underlined real-time ASR drafts directly at your editor caret (`zwp_text_input_v3` / X11 IM), suppresses clutter when `com.doubao.VoiceOverlay` is active, and commits sentences incrementally.
- **Doubao LLM Smart Organize (`voice/organize`, port `:19283`)**: Cleans disfluencies, resolves homophones, and restores natural punctuation in `408.8 ms` warm over persistent `KeepAliveHttpsPool` TLS connections.
- **10-Second Smart Undo & Background Self-Learning**: Press **`Ctrl+Z`** within `10` seconds after organization to revert cleanly to the raw ASR transcript; repeated user edits train `~/.config/doubao-ime/voice_corrections.json` asynchronously.

### 2. Official DoubaoIME `0.9.2.7` Keyboard + `UserLearner v2`

- **Full `0.9.2.7` `rpc.dll` x64 Context Integration**: Bridges `RpcPipe_UpdateHostContextUtf8` (`focus_in`, `key_down_sync`, `backspace`), `RpcPipe_UploadModifyPair`, `RpcPipe_GetInputState`, and graceful `RpcPipe_DeActivate` (`SaveUsrDict`) over a same-user `AF_UNIX` stream socket.
- **`UserLearner v2` Ranking Engine (`bridge/keyboard_broker.py`)**:
  - **1-Hit Context Promotion & Gentle Global Generalization**: Non-first candidate picks boost immediately in 2-to-3-char contexts without disturbing unrelated text.
  - **Electron & Rephrasing Safety**: Backspace correction strictly requires a verified `backspace` event, matching pure-ASCII pinyin, matching length, and single-step commits so app `SurroundingText` lag never demotes valid words.
  - **Emoji Protection & Auto-Maintenance**: Keeps emoji from outranking normal Chinese words, decays stale entries with a 30-day half-life, prunes cleanly above `2000` keys, and migrates `v1` files to `~/.config/doubao-ime/user_learning.json` plus `~/.config/doubao-ime/custom_phrase.txt`.

---

## Quick Start

### One-Line Installer (Arch / Omarchy, Ubuntu / Debian, Fedora `x86_64`)

```bash
curl -fsSL https://raw.githubusercontent.com/dunova/doubaogo/main/install.sh | bash
```

This single command detects your distro, installs runtime dependencies, downloads SHA-256 verified `v1.3.0` Release binaries (falling back transparently to local source compilation if ABI differs), fetches ByteDance's official `DoubaoIME 0.9.2.7` installer (`sha256` verified), configures all 5 user services, and runs read-only `--doctor` checks.

```bash
# Run read-only health diagnostics
bash ~/.local/share/doubaogo/install.sh --doctor

# Override theme mode (auto preserves Omarchy native theme; choices: auto|omarchy|dark|light)
curl -fsSL https://raw.githubusercontent.com/dunova/doubaogo/main/install.sh | bash -s -- --theme dark

# Cleanly uninstall integrated files and services (retains work/ & user dictionaries)
bash ~/.local/share/doubaogo/install.sh --uninstall
```

<details>
<summary><strong>Advanced Options: Arch PKGBUILD, Offline Installer & Live Theme Hook</strong></summary>

- **Arch Linux `PKGBUILD`**: Build and install cleanly via [packaging/arch/PKGBUILD](packaging/arch/PKGBUILD) (`makepkg -si && doubaogo-setup`).
- **Offline Installer Binary**: Pass `--installer /path/to/DoubaoIME_Installer_0.9.2.7_release.exe` to skip downloading from CDN.
- **Force Source Build**: Pass `--source` to compile `doubaoime.so`, `doubao-voice-overlay`, and `keyboard-host.exe` locally from source.
- **Instant Omarchy Theme Hook Reload**: Send `pkill -USR1 -x doubao-voice-overlay >/dev/null 2>&1 || true` inside `~/.config/omarchy/hooks/theme-set.d/` to redraw an active overlay immediately on theme change.
- Full distro dependency tables and manual build steps live in [docs/installation.md](docs/installation.md).

</details>

---

## Architecture

```mermaid
flowchart LR
    subgraph Voice["Voice Plane (Zero-Wine Native)"]
        PW["PipeWire Audio"] --> VD["vinput-daemon (fcitx5-vinput + patches 0001..0003)"]
        VD --> VS["voice/streaming (Opus + WS ASR)"]
        VD --> VO["voice/organize (127.0.0.1:19283 LLM)"]
        VD --> OVL["overlay/doubao-voice-overlay (Pure-C Cairo · 0px Flat · Live Theme)"]
        VD --> CP["ClientPreedit Inline Text + 10s Ctrl+Z Undo"]
    end

    subgraph Keyboard["Keyboard Plane (Isolated Wine Host)"]
        FC["Fcitx 5 doubaoime.so"] --> BR["AF_UNIX keyboard_broker.py + UserLearner v2"]
        BR --> KH["Wine keyboard-host.exe (MinGW-w64)"]
        KH --> IM["Doubao 0.9.2.7 ImeService.exe (rpc.dll)"]
    end
```

---

## Verified Benchmarks

Measured on real workloads with `MemorySwapMax=0` enforced across all systemd user units:

| Metric | Verified Result | Notes |
| :--- | :--- | :--- |
| **Keystroke RPC Latency** | **p50 `3.22 ms`** / **p95 `5.91 ms`** / **p99 `6.49 ms`** | End-to-end `doubaoime.so` -> `keyboard_broker.py` -> `keyboard-host.exe` -> `rpc.dll` |
| **WS Audio Masking / Streaming** | **`184.78 MB/s` XOR**, **0 per-frame threads** | Precomputed XOR mask path in `voice/streaming` with `libopus` + OpenSSL EVP |
| **LLM Smart Organize (`:19283`)** | **`408.8 ms` warm** / **`434.5 ms` cold** | Persistent `KeepAliveHttpsPool` in `voice/organize` |
| **Memory & Swap Footprint** | `vinput-daemon` **`9.51 MB` RSS**; `doubao-keyboard` **`434.8 MB` PSS** | All `5` systemd user services verified at **`0 kB VmSwap`**; **`0%` idle CPU** on overlay |

---

## Shortcuts

| Shortcut | Action | Plane |
| :--- | :--- | :--- |
| **`Space`** / **`1-9`** | Commit highlighted or numbered candidate | Keyboard |
| **`-` / `=`** or **`PgUp` / `PgDn`** | Previous / next candidate page (also `,` / `.`) | Keyboard |
| **`Ctrl+Shift+1-9`** | **Instant demotion** of misranked candidate + `UserLearner v2` persistence | Keyboard |
| **`Esc`** | Cancel active preedit composition | Keyboard |
| **`Right Alt`** / **`Right Ctrl`** | Hold-to-talk (`Right Alt`) or tap-to-toggle (`Right Ctrl`) voice dictation | Voice |
| **`Ctrl+Z`** | **10s Smart Undo** back to raw ASR transcript after LLM organization | Voice |
| **`Right Shift`** | Open voice command and scene configuration palette | Voice |

---

## FAQ

<details>
<summary><strong>1. Why do the recording bars stay completely flat when I hold the voice key silently?</strong></summary>

`v1.3.0` intentionally replaces fake idle wave animations with a **silence-still noise gate**. Signals at or below ambient `noise_floor * 1.6 + 0.008` keep all `13` bars locked flat at `3px` so you get honest feedback that the mic is waiting; as soon as normal speech starts, the adaptive `pow(norm, 0.58)` meter animates smoothly.

</details>

<details>
<summary><strong>2. Can I override or preview custom accent colors outside Omarchy?</strong></summary>

Yes. By default the overlay reads `accent`, `foreground`, `dark_foreground`, and `red` from `~/.local/state/omarchy/current/theme/colors.toml`. Set `DOUBAO_OVERLAY_ACCENT="#7aa2f7"` to force a custom accent, and test live via `doubao-voice-overlay --demo organizing`.

</details>

<details>
<summary><strong>3. Do fractional Wayland scales (125% or 150%) blur candidate borders?</strong></summary>

No. The installer preserves `EnableFractionalScale=False` in `~/.config/fcitx5/conf/classicui.conf` alongside compact padding (`ScaleWithDPI=False`) so sharp `0px` panel edges and glyphs remain pixel-crisp.

</details>

---

## Testing & Verification

All automated suites run isolated without mutating your desktop session:

```bash
# 1. Core unit test suite (UserLearner v2, installer atomicity, settings merge & perf)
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

- [Architecture & Protocol Reference](docs/architecture.md): Dual-plane design, `0.9.2.7` `rpc.dll` x64 ABI, D-Bus contracts, `0px` overlay architecture, and ClassicUI theme mechanics.
- [Installation Guide](docs/installation.md): Arch / Omarchy, Ubuntu, and Fedora setup, `fcitx5-vinput` patch build, systemd services, and troubleshooting.
- [Privacy & Sandbox Boundaries](docs/privacy.md): Network endpoints, local state paths, credential storage, and process isolation guarantees.
- [Release Notes (v1.3.0)](docs/releases/1.3.0.md), [v1.2.0](docs/releases/1.2.0.md), [v1.1.0](docs/releases/1.1.0.md), [v1.0.0](docs/releases/1.0.0.md) & [Changelog](CHANGELOG.md).
- [Contributing](CONTRIBUTING.md) & [Third-Party Notices](THIRD_PARTY.md).

---

## License

- **Core repository (`bridge/`, `fcitx5/`, `overlay/`, `voice/`, `themes/`, `scripts/`, `tests/`, docs)**: [MIT License](LICENSE).
- **Upstream voice patches (`patches/fcitx5-vinput/`)**: **GPL-3.0**, derived from `fcitx5-vinput` (`5808fd0`) and applied separately to the upstream tree at build time (never linked into the MIT components).
- **Official DoubaoIME `0.9.2.7` runtime**: Proprietary software owned by ByteDance, supplied by the user and never redistributed by this repository. See [THIRD_PARTY.md](THIRD_PARTY.md) for full notices.
