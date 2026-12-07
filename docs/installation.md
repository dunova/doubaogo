# Installation Guide

DoubaoGO targets **Linux x86_64** running **Fcitx 5.1+** under Wayland (Hyprland, Sway, GNOME, KDE) or X11.

---

## 1. System Dependencies

### Arch Linux / Omarchy

```bash
sudo pacman -S --needed \
  fcitx5 fcitx5-gtk fcitx5-qt fcitx5-configtool \
  json-c gtk4 gtk4-layer-shell opus \
  cmake base-devel mingw-w64-gcc \
  wine xorg-server-xvfb python python-pytest noto-fonts-cjk
```

### Ubuntu (24.04 LTS / Noble and newer)

```bash
sudo apt update
sudo apt install -y \
  fcitx5 fcitx5-frontend-gtk4 fcitx5-frontend-qt5 fcitx5-config-qt \
  libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev fcitx5-modules-dev \
  libjson-c-dev libgtk-4-dev libcairo2-dev libopus0 \
  cmake g++ pkg-config gcc-mingw-w64-x86-64 \
  wine xvfb python3 python3-pytest fonts-noto-cjk
```

> **Ubuntu 24.04 note for `gtk4-layer-shell`**: `libgtk4-layer-shell-dev` is not packaged in Ubuntu 24.04 official repositories. To build the optional Wayland voice capsule (`doubao-voice-overlay`) on Ubuntu 24.04, install `gtk4-layer-shell` from source first:
> ```bash
> sudo apt install -y meson ninja-build libwayland-dev wayland-protocols gobject-introspection
> git clone https://github.com/wmww/gtk4-layer-shell.git /tmp/gtk4-layer-shell
> meson setup /tmp/gtk4-layer-shell/build /tmp/gtk4-layer-shell --prefix=/usr/local
> ninja -C /tmp/gtk4-layer-shell/build && sudo ninja -C /tmp/gtk4-layer-shell/build install
> sudo ldconfig
> ```
> On Ubuntu 25.04+, install `libgtk4-layer-shell-dev` directly via `apt`.

### Fedora (40+)

```bash
sudo dnf install -y \
  fcitx5 fcitx5-devel fcitx5-gtk fcitx5-qt fcitx5-configtool \
  json-c-devel gtk4-devel gtk4-layer-shell-devel opus \
  cmake gcc-c++ pkgconf-pkg-config mingw64-gcc \
  wine xorg-x11-server-Xvfb python3 python3-pytest google-noto-sans-cjk-ttc-fonts
```

### Inno Setup 6.7 Extractor (`innoextract`)

Official DoubaoIME `0.9.2.7` uses Inno Setup 6.7. If your distro's `innoextract` cannot unpack it, build the verified commit of [innoextract_win](https://github.com/UserUnknownFactor/innoextract_win/tree/e561d8cb6004776eecb3184c0d56b3534a0c7e15):

```bash
git clone https://github.com/UserUnknownFactor/innoextract_win.git /tmp/innoextract-src
git -C /tmp/innoextract-src checkout e561d8cb6004776eecb3184c0d56b3534a0c7e15
cmake -S /tmp/innoextract-src -B /tmp/innoextract-build -DCMAKE_BUILD_TYPE=Release
cmake --build /tmp/innoextract-build -j"$(nproc)"
```

Point `config.local.json` (copied from `config.example.json`) to that binary:

```json
{
  "wine": "wine",
  "wineserver": "wineserver",
  "xvfb": "Xvfb",
  "mingw_cc": "x86_64-w64-mingw32-gcc",
  "innoextract": "/tmp/innoextract-build/innoextract"
}
```

Any tool path can also be overridden via `DOUBAO_WINE`, `DOUBAO_WINESERVER`, `DOUBAO_XVFB`, `DOUBAO_MINGW_CC`, or `DOUBAO_INNOEXTRACT`. State defaults to `<repo>/work/` and can be relocated with `DOUBAO_STATE_DIR`.

---

## 2. Build DoubaoGO Components

```bash
git clone https://github.com/dunova/doubaogo.git
cd doubaogo
mkdir -p build

# 1. Cross-compile Windows x64 RPC host
x86_64-w64-mingw32-gcc -O2 -s -Wall -Wextra -Wno-cast-function-type -fno-tree-loop-distribute-patterns \
  -nostdlib -Wl,--entry=mainCRTStartup bridge/keyboard_host.c -o build/keyboard-host.exe \
  -lkernel32 -luser32 -ladvapi32

# 2. Build Fcitx 5 keyboard addon (build/doubaoime.so) and Wayland overlay (build/doubao-voice-overlay)
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j"$(nproc)"
```

---

## 3. Prepare Official DoubaoIME `0.9.2.7` Runtime

Obtain the official `DoubaoIME_Installer_0.9.2.7_release.exe` directly from ByteDance (expected SHA-256: `d777027cc822a67dac04ba502616f6e6216a54c06681e21f8f45ef0a89cec5db`).

```bash
# Extract and verify rpc.dll SHA-256
python3 scripts/prepare.py extract --installer /path/to/DoubaoIME_Installer_0.9.2.7_release.exe

# Initialize isolated Wine prefix and smoke-test keyboard-host.exe
python3 scripts/prepare.py init
```

Optional official Settings UI (requires [Wine Mono 11.3.0 MSI](https://github.com/wine-mono/wine-mono/releases/tag/wine-mono-11.3.0), SHA-256 `df2dfc1665c2511882e7cabd56eafd0c0a3d94e5a7e86f969277f6c189d418d3`, and `NotoSansCJK-Regular.ttc`):

```bash
python3 scripts/prepare.py init --settings \
  --mono-msi /path/to/wine-mono-11.3.0-x86.msi \
  --font /usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc
```

---

## 4. Install Keyboard Addon, Overlay & ClassicUI Themes

```bash
# Preview install plan
python3 scripts/install.py install --dry-run

# Install files to ~/.local and enable systemd user units (add --settings if initialized above)
python3 scripts/install.py install --enable

# Install 1:1 Official Light and Dark ClassicUI themes
mkdir -p ~/.local/share/fcitx5/themes
cp -r themes/Doubao-Official-Light themes/Doubao-Official-Dark ~/.local/share/fcitx5/themes/
```

Configure `~/.config/fcitx5/conf/classicui.conf` for crisp 1:1 rendering:

```ini
Theme=Doubao-Official-Light
DarkTheme=Doubao-Official-Dark
UseDarkTheme=True
EnableFractionalScale=False
```

Restart Fcitx 5 and add **Doubao / 豆包** in `fcitx5-configtool`:

```bash
fcitx5 --replace -d
```

---

## 5. Install Zero-Wine Voice Adapters & Patched `fcitx5-vinput`

### 5.1 Deploy DoubaoGO Voice Adapters

```bash
mkdir -p ~/.local/share/vinput/providers/doubaoime ~/.local/share/vinput/services
install -m 644 voice/doubao_common.py ~/.local/share/vinput/providers/doubaoime/doubao_common.py
install -m 755 voice/streaming ~/.local/share/vinput/providers/doubaoime/streaming
install -m 755 voice/organize ~/.local/share/vinput/services/doubaoime-organize
```

### 5.2 Apply Patch Series (`0001..0003`) to Upstream `fcitx5-vinput`

Apply the patches strictly in order onto upstream commit `5808fd0`:

```bash
git clone https://github.com/xifan2333/fcitx5-vinput /tmp/fcitx5-vinput
cd /tmp/fcitx5-vinput
git checkout 5808fd0
git am /path/to/doubaogo/patches/fcitx5-vinput/0001-feat-dictation.patch \
       /path/to/doubaogo/patches/fcitx5-vinput/0002-fix-dictation.patch \
       /path/to/doubaogo/patches/fcitx5-vinput/0003-feat-overlay-smart-undo-and-stability.patch

cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DVINPUT_ENABLE_LOCAL_ASR=OFF -DVINPUT_ENABLE_WERROR=OFF \
  -DVINPUT_ENABLE_LTO=OFF -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF
cmake --build build -j"$(nproc)"
cmake --install build --prefix ~/.local
```

Configure `vinput-daemon` to invoke the `doubaoime` streaming provider and point post-processing at `http://127.0.0.1:19283/v1/chat/completions` (`model: "doubaoime-organize"`).

---

## 6. Systemd User Services

A complete DoubaoGO desktop session runs 5 lightweight user services (all configured with `MemorySwapMax=0`, `0 kB VmSwap`):

| Service | Purpose |
|---|---|
| `doubao-keyboard.service` | Headless `Xvfb` + `keyboard_broker.py` + Wine `keyboard-host.exe` (`ImeService.exe`) |
| `doubao-voice-overlay.service` | Native GTK4 Layer-Shell bottom voice waveform and Smart Undo capsule |
| `vinput-daemon.service` | PipeWire audio capture, `voice/streaming` lifecycle, D-Bus `org.fcitx.Vinput.Service` |
| `doubaoime-organize.service` | Local `127.0.0.1:19283` OpenAI-compatible Doubao LLM text organizer |
| `fcitx5.service` (or desktop autostart) | Fcitx 5 input method daemon loading `doubaoime.so` and `vinput` |

Inspect status and memory:

```bash
systemctl --user status doubao-keyboard.service doubao-voice-overlay.service vinput-daemon.service
```

---

## 7. Troubleshooting & Clean Uninstall

- **`doubaoime.so` not listed in `fcitx5-configtool`**: Confirm `~/.local/lib/fcitx5/doubaoime.so` and `~/.local/share/fcitx5/addon/doubaoime.conf` exist, and verify `FCITX_ADDON_DIRS` or XDG data dirs include `~/.local`.
- **Keyboard shows `豆包引擎启动中，请稍候...`**: Check `journalctl --user -u doubao-keyboard.service -n 50` and `work/keyboard-host.log`. Ensure `scripts/prepare.py init` succeeded and `$XDG_RUNTIME_DIR/doubaoime-keyboard.sock` is writable.
- **Voice overlay does not appear on X11**: `doubao-voice-overlay` uses `gtk4-layer-shell` (`wlr-layer-shell` on Wayland). On pure X11 sessions, `fcitx5-vinput` automatically falls back to inline status text in `ClientPreedit`.
- **Blurry candidate bar on fractional HiDPI**: Set `EnableFractionalScale=False` in `~/.config/fcitx5/conf/classicui.conf` and run `fcitx5 -r`.
- **Clean, verified uninstall** (retains `work/` state and learning JSONs):
  ```bash
  systemctl --user disable --now doubao-keyboard.service doubao-voice-overlay.service
  python3 scripts/install.py uninstall
  ```
