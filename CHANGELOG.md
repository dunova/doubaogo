# Changelog

All notable changes to DoubaoGO are documented in this file.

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
