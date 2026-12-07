# Third-Party Notices & License Boundaries

The [MIT License](LICENSE) covers DoubaoGO's own bridge, Fcitx 5 keyboard addon, Wayland voice overlay, voice streaming/organization adapters, ClassicUI themes, scripts, tests, and documentation.

This project is an independent, unofficial Linux interoperability effort. It is not affiliated with, sponsored by, or endorsed by ByteDance or Doubao. Users must supply their own official DoubaoIME Windows installer; no proprietary ByteDance binaries, dictionaries, models, or credentials are distributed in this repository.

## Component & Dependency Matrix

| Dependency / Upstream | Role | License / Distribution in This Repo |
|---|---|---|
| [Fcitx 5](https://github.com/fcitx/fcitx5) | Input method framework and ClassicUI theme engine | LGPL-2.1+; not bundled, linked dynamically against system install |
| [json-c](https://github.com/json-c/json-c) | JSON parsing in `fcitx5/keyboard.cpp` | MIT; not bundled, linked dynamically |
| [GTK 4](https://www.gtk.org/) & [gtk4-layer-shell](https://github.com/wmww/gtk4-layer-shell) | Native Wayland bottom voice capsule (`overlay/doubao-voice-overlay.c`) | LGPL-2.1+ / MIT; not bundled, linked dynamically |
| [Opus (`libopus`)](https://opus-codec.org/) & [OpenSSL (`libcrypto`)](https://www.openssl.org/) | Real-time 16 kHz Opus encoding and EVP encryption in `voice/` | BSD-3-Clause / Apache-2.0; not bundled, loaded dynamically via `ctypes` |
| [Wine](https://gitlab.winehq.org/wine/wine) | Runs the isolated Windows keyboard engine | LGPL-2.1+; not bundled |
| [Wine Mono 11.3.0](https://github.com/wine-mono/wine-mono/releases/tag/wine-mono-11.3.0) | Optional runtime for the official settings window | MIT / GPL / LGPL; not bundled |
| [Noto CJK](https://github.com/notofonts/noto-cjk) | Optional CJK font for the settings window | SIL OFL 1.1; not bundled |
| [MinGW-w64](https://www.mingw-w64.org/) | Cross-compiles `bridge/keyboard_host.c` to `keyboard-host.exe` | ZPL-2.1 / Public Domain; not bundled |
| [innoextract_win](https://github.com/UserUnknownFactor/innoextract_win/tree/e561d8cb6004776eecb3184c0d56b3534a0c7e15) | Extracts official Inno Setup 6.7 installers on Linux | Zlib; not bundled |
| [fcitx5-vinput](https://github.com/xifan2333/fcitx5-vinput/tree/5808fd0) | Upstream voice dictation daemon and Fcitx 5 module | **GPL-3.0**; upstream source not bundled. `patches/fcitx5-vinput/` carries our patch delta against commit `5808fd0` under **GPL-3.0** |
| [rime-winime](https://github.com/xdqi/rime-winime/tree/641ea31c2e8966bdd040fb459d2d2607005fd04c) | Architectural inspiration for bridging Windows IMEs | Reference only; zero source copied (DoubaoGO bridges `rpc.dll`, not IMM) |

## GPL-3.0 Isolation Note

Patch files under `patches/fcitx5-vinput/` are derived from GPL-3.0 code and are provided exclusively under **GPL-3.0**. They are applied to an external `fcitx5-vinput` checkout at build time and are never compiled into or linked with the MIT-licensed components of this repository. Anyone distributing binaries compiled from a patched `fcitx5-vinput` tree must satisfy GPL-3.0 obligations for those binaries.
