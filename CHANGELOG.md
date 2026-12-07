# Changelog

All notable changes to DoubaoGO are documented in this file.

## 1.3.0 (2026-12-07)

### Added
- **Omarchy-Native Flat Voice Overlay (`overlay/doubao-voice-overlay.c`)**: Redesigned the GTK4 Layer-Shell voice bar as a pure-black `#000000` `0px` sharp rectangle (`1px #242424` frame, `2px` left theme accent stripe, `30px` height) with zero external PNG dependencies, replacing the skeuomorphic rounded pill, drop shadow, neon blue gradient, and `organize_feather.png` / `organize_star.png`.
- **Live `colors.toml` & `SIGUSR1` Theme Sync**: Reads `~/.local/state/omarchy/current/theme/colors.toml` with `stat()` `mtime` / `inode` caching, reloads instantaneously on `SIGUSR1` (and supports `DOUBAO_OVERLAY_ACCENT`), renders a `2x2` clockwise Cairo pixel-matrix + `2px` bottom sweep rail for `智能整理中`, and auto-contrasts black/white keycap text for `[Ctrl+Z]` Smart Undo by relative luminance.
- **Adaptive Silence Gate & Perceptual Voice Sensitivity**: Removed fake idle waveform ripple and REC pulsing so all `13` bars rest completely still at `3px` during silence, while adaptive `noise_floor` + `peak_ref` normalization and a `pow(norm, 0.58)` curve deliver responsive movement for normal speaking volumes.

### Changed
- **Flagship Bilingual README & Visuals (`README.md`, `README.zh-CN.md`, `docs/images/`)**: Rebuilt `hero.png`, `ui_showcase.png`, `voice_flow.png`, and `voice_demo.gif` at 2x Retina to showcase the `v1.3.0` flat UI, multi-theme adaptation, and comparison/FAQ sections.

## 1.2.0 (2026-12-07)

### Added
- **`UserLearner v2` Statistical Ranking Engine (`bridge/keyboard_broker.py`)**: Context-aware promotion on non-first selections (`S idx > 0`), multi-hit global generalization, self-healing re-selection recovery, strict same-pinyin and same-length backspace correction (`UploadModifyPair`), multi-part composition syllable guard, emoji protection, 30-day exponential decay, LRU key pruning (`MAX_KEYS = 2000`), and automatic `v1` to `v2` migration.
- **Omarchy-First Native Theme Detection (`scripts/install.py`, `install.sh`)**: `--theme auto` detects Omarchy and preserves the native `omarchy` Fcitx 5 theme alongside `EnableFractionalScale=False`.

### Changed
- **Standard System Default Font (`overlay/doubao-voice-overlay.c`)**: Replaced private `PingFang SC` font references with standard Linux `Sans`.
- **False-Positive Learning Guards**: Restricted backspace correction strictly to verified `backspace` events so Electron `SurroundingText` lag, rephrasing, and punctuation commits never demote normal Chinese words.

## 1.1.0 (2026-12-07)

### Added
- **Universal One-Line Beginner Installer (`install.sh`)**: Single command (`curl -fsSL https://raw.githubusercontent.com/dunova/doubaogo/main/install.sh | bash`) supporting Arch / Omarchy, Ubuntu / Debian, and Fedora, with SHA-256 verified prebuilt Release bundle download, automatic ABI check, transparent source-build fallback, `--doctor`, `--uninstall`, `--theme`, `--no-voice`, and `--source`.
- **Official ByteDance `0.9.2.7` Auto-Download (`scripts/prepare.py`)**: Automatically fetches `DoubaoIME_Installer_0.9.2.7_release.exe` from ByteDance's official CDN with strict SHA-256 verification (`d777027...`) when `--installer` is omitted, while keeping `--installer` offline usage intact.
- **Full-Stack Installer, Auto-Configurator & Health Doctor (`scripts/install.py`)**: Expanded `plan()` to deploy Official ClassicUI themes, `voice/` streaming and `:19283` Smart Organize adapters, `doubaoime-organize.service`, and extracted overlay PNG assets; added idempotent `configure` (backing up before edits and preserving `EnableFractionalScale=False`), `--reinstall`, and `doctor` diagnostics.
- **Arch Linux Packaging (`packaging/arch/`)**: Added AUR-ready `PKGBUILD`, `.SRCINFO`, `doubaogo.install` (`doubaogo-setup`), and `fcitx5-vinput-doubaogo/PKGBUILD`, plus reproducible prebuilt GitHub Release bundles (`keyboard-host.exe`, `doubaogo-v1.1.0-arch-x86_64.tar.gz` including Inno Setup 6.7 capable `innoextract`, and `fcitx5-vinput-doubaogo-2.5.0-x86_64.pkg.tar.zst`).

## 1.0.0 (2026-12-07)

### Added
- **Native Wayland Voice Capsule (`overlay/doubao-voice-overlay.c`)**: Pure-C GTK4 + `gtk4-layer-shell` bottom-centered click-through capsule (`KEYBOARD_MODE_NONE` + empty input region) subscribed to `org.fcitx.Vinput.Service` (`AudioLevel`, `StatusChanged`, `OverlayNotice`), with 60 fps live waveform, organizing icons, Smart Undo toasts, `NameOwnerChanged` crash auto-hide, and 0% idle CPU.
- **Voice Smart Undo & Self-Learning (`patches/fcitx5-vinput/0003-feat-overlay-smart-undo-and-stability.patch`)**: Clean `ClientPreedit` when the overlay is online, 10-second `Ctrl+Z` restore to raw ASR output, non-blocking background voice correction learning (`voice_corrections.json`), and silence-press stability fixes.
- **Full `0.9.2.7` Keyboard Context Sync & `UserLearner`**: Integrated `RpcPipe_UpdateHostContextUtf8` (`focus_in`, `key_down_sync`, `backspace`), `RpcPipe_UploadModifyPair`, `RpcPipe_GetInputState`, graceful `RpcPipe_DeActivate` (`SaveUsrDict`), `Ctrl+Shift+1-9` instant candidate demotion, backspace correction auto-learning (`user_learning.json`), custom phrases (`custom_phrase.txt`), and 140 ms async cloud candidate refresh.
- **1:1 Official ClassicUI Themes**: Added `themes/Doubao-Official-Light/` and `themes/Doubao-Official-Dark/` matching official DoubaoIME `0.9.2.7` colors, soft shadows, `#4F84FF` / `#5B8CFF` highlight pills, `Optional|Color` sub-sections, and `LabelTextSizeFactor=84`.
- **GitHub Actions CI**: Added `.github/workflows/ci.yml` verifying MinGW-w64 compilation, Fcitx 5 C++ addon compilation, Python syntax checks, `pytest` unit tests, SVG/theme validation, and Markdown link integrity.

### Changed
- **Codebase Slimming (-50.62%)**: Consolidated active source to `2,795` LOC (down from `5,660` baseline), unifying OpenSSL EVP crypto and device identity handling in `voice/doubao_common.py`.
- **Voice Throughput & Latency**: Raised WebSocket audio XOR masking to `184.78 MB/s` with zero per-frame threads; `:19283` LLM Smart Organize reaches `408.8 ms` warm (`434.5 ms` cold) via `KeepAliveHttpsPool`.
- **Zero-Swap Memory Profile**: Enforced `MemorySwapMax=0` across systemd user units (`vinput-daemon` `9.51 MB` RSS, `doubao-keyboard` `434.8 MB` PSS, all 5 services at `0 kB VmSwap`).

### Removed
- Removed deprecated Wine voice bridge modules, obsolete packaging manifests, and pre-1.0 historical release drafts.
