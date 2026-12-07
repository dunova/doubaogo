#!/usr/bin/env bash
# DoubaoGO One-Line Installer for Linux x86_64
# Usage: curl -fsSL https://raw.githubusercontent.com/dunova/doubaogo/main/install.sh | bash
set -euo pipefail

REPO_URL="${DOUBAO_REPO_URL:-https://github.com/dunova/doubaogo.git}"
RELEASE_TAG="${DOUBAO_RELEASE_TAG:-v1.1.0}"
INNOEXTRACT_COMMIT="e561d8cb6004776eecb3184c0d56b3534a0c7e15"
VINPUT_COMMIT="5808fd0"
VINPUT_PKG_FILE="fcitx5-vinput-doubaogo-2.5.0-x86_64.pkg.tar.zst"

INSTALL_DIR=""
PREFIX="${HOME}/.local"
INSTALLER_PATH=""
THEME="auto"
WITH_VOICE=1
FORCE_SOURCE=0
MODE="install"
PURGE=0

if [ -t 1 ]; then
  C_BLUE='\033[1;34m' C_GREEN='\033[1;32m' C_YELLOW='\033[1;33m' C_RED='\033[1;31m' C_RESET='\033[0m'
else
  C_BLUE='' C_GREEN='' C_YELLOW='' C_RED='' C_RESET=''
fi

info()  { printf '%b[DoubaoGO]%b %s\n' "$C_BLUE" "$C_RESET" "$*"; }
ok()    { printf '%b[OK]%b %s\n' "$C_GREEN" "$C_RESET" "$*"; }
warn()  { printf '%b[WARN]%b %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2; }
die()   { printf '%b[ERROR]%b %s\n' "$C_RED" "$C_RESET" "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
DoubaoGO One-Line Installer (Linux x86_64)

Usage:
  install.sh [OPTIONS]

Options:
  --dir PATH         Checkout directory (default: current repo or ~/.local/share/doubaogo)
  --prefix PATH      Install prefix (default: ~/.local)
  --installer PATH   Path to local DoubaoIME_Installer_0.9.2.7_release.exe
  --theme MODE       ClassicUI theme: auto|compact|dark|light|official-dark|official-light|omarchy (default: compact obsidian dark)
  --version TAG      Release asset tag (default: v1.1.0)
  --no-voice         Skip patched fcitx5-vinput installation
  --source           Force compiling binaries from source instead of release bundles
  --doctor           Run read-only diagnostics and exit
  --uninstall        Stop services and remove DoubaoGO installed files
  --purge            Used with --uninstall to also remove cloned repo dir
  -h, --help         Show this help message
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dir)       INSTALL_DIR="$2"; shift 2 ;;
    --prefix)    PREFIX="$2"; shift 2 ;;
    --installer) INSTALLER_PATH="$2"; shift 2 ;;
    --theme)     THEME="$2"; shift 2 ;;
    --version)   RELEASE_TAG="$2"; shift 2 ;;
    --no-voice)  WITH_VOICE=0; shift ;;
    --source)    FORCE_SOURCE=1; shift ;;
    --doctor)    MODE="doctor"; shift ;;
    --uninstall) MODE="uninstall"; shift ;;
    --purge)     PURGE=1; shift ;;
    -h|--help)   usage; exit 0 ;;
    *)           die "Unknown option: $1 (try --help)" ;;
  esac
done

case "$THEME" in
  auto|compact|dark|light|official-dark|official-light|omarchy) ;;
  *) die "--theme must be 'auto', 'compact', 'dark', 'light', 'official-dark', 'official-light', or 'omarchy'" ;;
esac

TMP_WORK=""
cleanup() {
  if [ -n "$TMP_WORK" ] && [ -d "$TMP_WORK" ]; then
    rm -rf "$TMP_WORK"
  fi
}
trap cleanup EXIT

detect_repo_dir() {
  if [ -n "$INSTALL_DIR" ]; then
    return 0
  fi
  local src="${BASH_SOURCE[0]:-}"
  if [ -n "$src" ] && [ -f "$src" ]; then
    local here
    here="$(cd "$(dirname "$src")" && pwd)"
    if [ -f "$here/scripts/install.py" ] && [ -f "$here/CMakeLists.txt" ]; then
      INSTALL_DIR="$here"
      return 0
    fi
  fi
  if [ -f "./scripts/install.py" ] && [ -f "./CMakeLists.txt" ]; then
    INSTALL_DIR="$(pwd)"
  else
    INSTALL_DIR="${HOME}/.local/share/doubaogo"
  fi
}

detect_distro() {
  DISTRO_FAMILY="unknown"
  if [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    local ids=" ${ID:-} ${ID_LIKE:-} "
    case "$ids" in
      *" arch "*|*" omarchy "*|*" cachyos "*|*" endeavouros "*|*" manjaro "*)
        DISTRO_FAMILY="arch" ;;
      *" ubuntu "*|*" debian "*)
        DISTRO_FAMILY="debian" ;;
      *" fedora "*)
        DISTRO_FAMILY="fedora" ;;
    esac
  fi
}

run_sudo() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  else
    die "Need root privileges (install sudo or run as root) to run: $*"
  fi
}

pacman_install_missing() {
  local missing=() pkg
  for pkg in "$@"; do
    if ! pacman -Qi "$pkg" >/dev/null 2>&1; then
      missing+=("$pkg")
    fi
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    info "Installing missing Arch packages: ${missing[*]}"
    run_sudo pacman -S --needed --noconfirm "${missing[@]}"
  fi
}

apt_install_missing() {
  local missing=() pkg
  for pkg in "$@"; do
    if ! dpkg -s "$pkg" >/dev/null 2>&1; then
      missing+=("$pkg")
    fi
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    info "Installing missing Debian/Ubuntu packages: ${missing[*]}"
    run_sudo apt-get update -qq
    run_sudo apt-get install -y "${missing[@]}"
  fi
}

dnf_install_missing() {
  local missing=() pkg
  for pkg in "$@"; do
    if ! rpm -q "$pkg" >/dev/null 2>&1; then
      missing+=("$pkg")
    fi
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    info "Installing missing Fedora packages: ${missing[*]}"
    run_sudo dnf install -y "${missing[@]}"
  fi
}

install_runtime_deps() {
  local need_build="$1"
  case "$DISTRO_FAMILY" in
    arch)
      local pkgs=(fcitx5 fcitx5-gtk fcitx5-qt fcitx5-configtool json-c gtk4 gtk4-layer-shell opus wine xorg-server-xvfb python noto-fonts-cjk git curl boost-libs)
      if [ "$need_build" -eq 1 ]; then
        pkgs+=(cmake base-devel boost pkgconf)
      fi
      pacman_install_missing "${pkgs[@]}"
      ;;
    debian)
      local pkgs=(fcitx5 fcitx5-frontend-gtk4 fcitx5-frontend-qt5 fcitx5-config-qt libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev fcitx5-modules-dev libjson-c-dev libgtk-4-dev libcairo2-dev libopus0 cmake g++ pkg-config wine xvfb python3 fonts-noto-cjk git curl libboost-dev libboost-iostreams-dev libboost-filesystem-dev libboost-program-options-dev liblzma-dev libbz2-dev zlib1g-dev libcurl4-openssl-dev libarchive-dev libpulse-dev qt6-base-dev)
      if apt-cache show libgtk4-layer-shell-dev >/dev/null 2>&1; then
        pkgs+=(libgtk4-layer-shell-dev)
      fi
      apt_install_missing "${pkgs[@]}"
      if ! pkg-config --exists gtk4-layer-shell-0 2>/dev/null; then
        info "Building gtk4-layer-shell from source (not in this distro release)..."
        apt_install_missing meson ninja-build libwayland-dev wayland-protocols gobject-introspection
        git clone --depth 1 https://github.com/wmww/gtk4-layer-shell.git "$TMP_WORK/gtk4-layer-shell"
        meson setup "$TMP_WORK/gtk4-layer-shell/build" "$TMP_WORK/gtk4-layer-shell" --prefix=/usr/local
        ninja -C "$TMP_WORK/gtk4-layer-shell/build"
        run_sudo ninja -C "$TMP_WORK/gtk4-layer-shell/build" install
        run_sudo ldconfig
      fi
      ;;
    fedora)
      dnf_install_missing fcitx5 fcitx5-devel fcitx5-gtk fcitx5-qt fcitx5-configtool json-c-devel gtk4-devel gtk4-layer-shell-devel opus cmake gcc-c++ pkgconf-pkg-config wine xorg-x11-server-Xvfb python3 google-noto-sans-cjk-ttc-fonts git curl boost-devel xz-devel bzip2-devel zlib-devel libcurl-devel libarchive-devel pulseaudio-libs-devel qt6-qtbase-devel
      ;;
    *)
      warn "Unrecognized distro family; assuming Fcitx 5, GTK4, gtk4-layer-shell, Wine, Xvfb, and Python 3 are already installed."
      ;;
  esac
}

ensure_mingw_compiler() {
  if command -v x86_64-w64-mingw32-gcc >/dev/null 2>&1; then
    return 0
  fi
  case "$DISTRO_FAMILY" in
    arch)   pacman_install_missing mingw-w64-gcc ;;
    debian) apt_install_missing gcc-mingw-w64-x86-64 ;;
    fedora) dnf_install_missing mingw64-gcc ;;
    *)      die "Please install x86_64-w64-mingw32-gcc to build keyboard-host.exe" ;;
  esac
}

verify_sha_from_sums() {
  local sums_file="$1" target_name="$2" target_path="$3"
  local expected actual
  expected="$(awk -v n="$target_name" '$2 == n {print $1; exit}' "$sums_file")"
  if [ -z "$expected" ]; then
    return 1
  fi
  actual="$(sha256sum "$target_path" | awk '{print $1}')"
  [ "$expected" = "$actual" ]
}

ldd_clean() {
  local bin="$1"
  ! ldd "$bin" 2>/dev/null | grep -q 'not found'
}

update_config_local_innoextract() {
  local cfg="$INSTALL_DIR/config.local.json" inno="$1"
  python3 - "$cfg" "$inno" <<'PY'
import json, sys
from pathlib import Path
cfg_path, inno_path = Path(sys.argv[1]), sys.argv[2]
data = json.loads(cfg_path.read_text()) if cfg_path.is_file() else {}
data.setdefault("wine", "wine")
data.setdefault("wineserver", "wineserver")
data.setdefault("xvfb", "Xvfb")
data.setdefault("mingw_cc", "x86_64-w64-mingw32-gcc")
data["innoextract"] = inno_path
cfg_path.write_text(json.dumps(data, indent=2) + "\n")
PY
}

setup_repo() {
  if [ -d "$INSTALL_DIR/.git" ]; then
    info "Using existing repository at $INSTALL_DIR"
    if [ -z "$(git -C "$INSTALL_DIR" status --porcelain)" ]; then
      git -C "$INSTALL_DIR" pull --ff-only origin main >/dev/null 2>&1 || warn "Could not fast-forward $INSTALL_DIR; continuing with local copy"
    fi
  elif [ -f "$INSTALL_DIR/scripts/install.py" ]; then
    info "Using local checkout at $INSTALL_DIR"
  else
    command -v git >/dev/null 2>&1 || install_runtime_deps 0
    info "Cloning DoubaoGO into $INSTALL_DIR..."
    mkdir -p "$(dirname "$INSTALL_DIR")"
    git clone --depth 1 "$REPO_URL" "$INSTALL_DIR"
  fi
}

try_prebuilt_binaries() {
  local base_url="https://github.com/dunova/doubaogo/releases/download/${RELEASE_TAG}"
  local sums="$TMP_WORK/SHA256SUMS"
  mkdir -p "$INSTALL_DIR/build" "$INSTALL_DIR/tools"

  if [ "$FORCE_SOURCE" -eq 1 ]; then
    return 1
  fi
  if ! curl -fsSL --retry 2 --max-time 20 "${base_url}/SHA256SUMS" -o "$sums" 2>/dev/null; then
    warn "Prebuilt release SHA256SUMS unavailable for ${RELEASE_TAG}; will build from source."
    return 1
  fi

  if [ ! -f "$INSTALL_DIR/build/keyboard-host.exe" ]; then
    if curl -fsSL --retry 2 --max-time 30 "${base_url}/keyboard-host.exe" -o "$TMP_WORK/keyboard-host.exe" 2>/dev/null \
       && verify_sha_from_sums "$sums" "keyboard-host.exe" "$TMP_WORK/keyboard-host.exe"; then
      cp "$TMP_WORK/keyboard-host.exe" "$INSTALL_DIR/build/keyboard-host.exe"
      ok "Downloaded verified keyboard-host.exe"
    fi
  fi

  if [ "$DISTRO_FAMILY" != "arch" ]; then
    return 1
  fi

  local bundle="doubaogo-${RELEASE_TAG}-arch-x86_64.tar.gz"
  if ! curl -fsSL --retry 2 --max-time 60 "${base_url}/${bundle}" -o "$TMP_WORK/${bundle}" 2>/dev/null; then
    warn "Could not download ${bundle}; falling back to source build."
    return 1
  fi
  if ! verify_sha_from_sums "$sums" "$bundle" "$TMP_WORK/${bundle}"; then
    warn "Checksum mismatch on ${bundle}; falling back to source build."
    return 1
  fi

  local unpack="$TMP_WORK/bundle"
  mkdir -p "$unpack"
  tar -xzf "$TMP_WORK/${bundle}" -C "$unpack"
  if [ -f "$unpack/lib/doubaoime.so" ] && [ -f "$unpack/bin/doubao-voice-overlay" ] \
     && [ -x "$unpack/bin/innoextract" ] \
     && ldd_clean "$unpack/lib/doubaoime.so" \
     && ldd_clean "$unpack/bin/doubao-voice-overlay" \
     && ldd_clean "$unpack/bin/innoextract" \
     && "$unpack/bin/innoextract" --version >/dev/null 2>&1; then
    cp "$unpack/lib/doubaoime.so" "$INSTALL_DIR/build/doubaoime.so"
    install -m 755 "$unpack/bin/doubao-voice-overlay" "$INSTALL_DIR/build/doubao-voice-overlay"
    install -m 755 "$unpack/bin/innoextract" "$INSTALL_DIR/tools/innoextract"
    if [ -f "$unpack/win/keyboard-host.exe" ] && [ ! -f "$INSTALL_DIR/build/keyboard-host.exe" ]; then
      cp "$unpack/win/keyboard-host.exe" "$INSTALL_DIR/build/keyboard-host.exe"
    fi
    update_config_local_innoextract "$INSTALL_DIR/tools/innoextract"
    ok "Verified prebuilt Arch x86_64 binaries (ABI check passed)"
    return 0
  fi

  warn "Prebuilt binary ABI check failed on this host; falling back to source build."
  return 1
}

build_from_source() {
  mkdir -p "$INSTALL_DIR/build" "$INSTALL_DIR/tools"
  install_runtime_deps 1

  if [ "$FORCE_SOURCE" -eq 1 ] || [ ! -f "$INSTALL_DIR/build/keyboard-host.exe" ]; then
    info "Cross-compiling Windows RPC host (keyboard-host.exe)..."
    ensure_mingw_compiler
    x86_64-w64-mingw32-gcc -O2 -s -Wall -Wextra -Wno-cast-function-type \
      -fno-tree-loop-distribute-patterns -nostdlib -Wl,--entry=mainCRTStartup \
      "$INSTALL_DIR/bridge/keyboard_host.c" -o "$INSTALL_DIR/build/keyboard-host.exe" \
      -lkernel32 -luser32 -ladvapi32
  fi

  if [ "$FORCE_SOURCE" -eq 1 ] || [ ! -f "$INSTALL_DIR/build/doubaoime.so" ] || [ ! -f "$INSTALL_DIR/build/doubao-voice-overlay" ]; then
    info "Building native Fcitx 5 addon and Wayland voice overlay..."
    cmake -S "$INSTALL_DIR" -B "$INSTALL_DIR/build" -DCMAKE_BUILD_TYPE=Release
    cmake --build "$INSTALL_DIR/build" -j"$(nproc)"
  fi

  if [ "$FORCE_SOURCE" -eq 1 ] || [ ! -x "$INSTALL_DIR/tools/innoextract" ]; then
    if command -v innoextract >/dev/null 2>&1 && innoextract --version 2>/dev/null | grep -q '6\.7'; then
      update_config_local_innoextract "$(command -v innoextract)"
    else
      info "Building Inno Setup 6.7 capable innoextract..."
      git clone https://github.com/UserUnknownFactor/innoextract_win.git "$TMP_WORK/innoextract-src"
      git -C "$TMP_WORK/innoextract-src" checkout "$INNOEXTRACT_COMMIT"
      cmake -S "$TMP_WORK/innoextract-src" -B "$TMP_WORK/innoextract-build" -DCMAKE_BUILD_TYPE=Release
      cmake --build "$TMP_WORK/innoextract-build" -j"$(nproc)"
      install -m 755 "$TMP_WORK/innoextract-build/innoextract" "$INSTALL_DIR/tools/innoextract"
      update_config_local_innoextract "$INSTALL_DIR/tools/innoextract"
    fi
  fi
}

install_patched_vinput() {
  if [ "$WITH_VOICE" -eq 0 ]; then
    info "Skipping fcitx5-vinput (--no-voice specified)."
    return 0
  fi

  local existing_daemon
  existing_daemon="$(command -v vinput-daemon 2>/dev/null || true)"
  if [ "$FORCE_SOURCE" -eq 0 ] && [ -n "$existing_daemon" ] && grep -qa "OverlayNotice" "$existing_daemon" 2>/dev/null; then
    ok "Patched vinput-daemon with DoubaoGO overlay support already installed ($existing_daemon)"
    return 0
  fi

  local base_url="https://github.com/dunova/doubaogo/releases/download/${RELEASE_TAG}"
  local sums="$TMP_WORK/SHA256SUMS"
  if [ "$FORCE_SOURCE" -eq 0 ] && [ "$DISTRO_FAMILY" = "arch" ] && [ -f "$sums" ]; then
    if curl -fsSL --retry 2 --max-time 60 "${base_url}/${VINPUT_PKG_FILE}" -o "$TMP_WORK/${VINPUT_PKG_FILE}" 2>/dev/null \
       && verify_sha_from_sums "$sums" "$VINPUT_PKG_FILE" "$TMP_WORK/${VINPUT_PKG_FILE}"; then
      info "Installing patched fcitx5-vinput Arch package..."
      if run_sudo pacman -U --noconfirm "$TMP_WORK/${VINPUT_PKG_FILE}"; then
        ok "Installed patched fcitx5-vinput package"
        return 0
      fi
      warn "Prebuilt fcitx5-vinput package install failed; building patched fcitx5-vinput from source..."
    fi
  fi

  info "Building patched fcitx5-vinput from upstream commit ${VINPUT_COMMIT}..."
  if [ "$DISTRO_FAMILY" = "arch" ]; then
    pacman_install_missing cmake base-devel pkgconf curl libarchive libpulse qt6-base
  fi
  git clone https://github.com/xifan2333/fcitx5-vinput.git "$TMP_WORK/fcitx5-vinput"
  git -C "$TMP_WORK/fcitx5-vinput" checkout "$VINPUT_COMMIT"
  git -C "$TMP_WORK/fcitx5-vinput" -c user.name="DoubaoGO Installer" -c user.email="installer@doubaogo.local" \
    am "$INSTALL_DIR"/patches/fcitx5-vinput/000*.patch
  cmake -S "$TMP_WORK/fcitx5-vinput" -B "$TMP_WORK/fcitx5-vinput-build" -DCMAKE_BUILD_TYPE=Release \
    -DVINPUT_ENABLE_LOCAL_ASR=OFF -DVINPUT_ENABLE_WERROR=OFF \
    -DVINPUT_ENABLE_LTO=OFF -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF
  cmake --build "$TMP_WORK/fcitx5-vinput-build" -j"$(nproc)"
  cmake --install "$TMP_WORK/fcitx5-vinput-build" --prefix "$PREFIX"
  ok "Built and installed patched fcitx5-vinput to $PREFIX"
}

stop_user_services() {
  if ! systemctl --user list-units >/dev/null 2>&1; then
    return 0
  fi
  for svc in doubao-voice-overlay.service doubao-keyboard.service doubaoime-organize.service; do
    if systemctl --user is-active --quiet "$svc" 2>/dev/null; then
      systemctl --user stop "$svc" || true
    fi
  done
}

reload_desktop_services() {
  if ! systemctl --user list-units >/dev/null 2>&1; then
    warn "No user systemd bus detected; enable services manually after logging into your desktop session."
    return 0
  fi
  systemctl --user daemon-reload
  systemctl --user enable --now doubaoime-organize.service doubao-keyboard.service
  if [ "$WITH_VOICE" -eq 1 ]; then
    systemctl --user enable --now doubao-voice-overlay.service vinput-daemon.service || true
  fi
  if [ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then
    if systemctl --user is-active --quiet omarchy-fcitx5.service 2>/dev/null; then
      systemctl --user restart omarchy-fcitx5.service || true
    elif systemctl --user is-active --quiet fcitx5.service 2>/dev/null; then
      systemctl --user restart fcitx5.service || true
    elif command -v fcitx5 >/dev/null 2>&1; then
      fcitx5 --replace -d >/dev/null 2>&1 || true
    fi
  fi
}

do_uninstall() {
  detect_repo_dir
  [ -f "$INSTALL_DIR/scripts/install.py" ] || die "DoubaoGO checkout not found at $INSTALL_DIR"
  stop_user_services
  if systemctl --user list-units >/dev/null 2>&1; then
    for svc in doubao-voice-overlay.service doubao-keyboard.service doubaoime-organize.service; do
      systemctl --user disable "$svc" >/dev/null 2>&1 || true
    done
  fi
  python3 "$INSTALL_DIR/scripts/install.py" uninstall --prefix "$PREFIX"
  if [ "$PURGE" -eq 1 ] && [ "$INSTALL_DIR" = "${HOME}/.local/share/doubaogo" ]; then
    rm -rf "$INSTALL_DIR"
    ok "Purged $INSTALL_DIR"
  fi
  ok "Uninstalled DoubaoGO cleanly."
}

do_doctor() {
  detect_repo_dir
  [ -f "$INSTALL_DIR/scripts/install.py" ] || die "DoubaoGO checkout not found at $INSTALL_DIR"
  python3 "$INSTALL_DIR/scripts/install.py" doctor --prefix "$PREFIX"
}

main() {
  [ "$(uname -s)" = "Linux" ] || die "DoubaoGO requires Linux"
  [ "$(uname -m)" = "x86_64" ] || die "DoubaoGO currently supports x86_64 only"

  if [ "$MODE" = "doctor" ]; then
    do_doctor
    exit $?
  fi
  if [ "$MODE" = "uninstall" ]; then
    do_uninstall
    exit 0
  fi

  TMP_WORK="$(mktemp -d /tmp/doubaogo-install.XXXXXX)"
  detect_repo_dir
  detect_distro

  info "[1/6] Checking system packages and syncing repository..."
  install_runtime_deps "$FORCE_SOURCE"
  setup_repo

  info "[2/6] Obtaining binaries (Release ${RELEASE_TAG} or source build)..."
  if ! try_prebuilt_binaries; then
    build_from_source
  fi

  info "[3/6] Extracting & initializing official ByteDance DoubaoIME 0.9.2.7..."
  if [ -n "$INSTALLER_PATH" ]; then
    python3 "$INSTALL_DIR/scripts/prepare.py" extract --installer "$INSTALLER_PATH"
  else
    python3 "$INSTALL_DIR/scripts/prepare.py" extract
  fi
  python3 "$INSTALL_DIR/scripts/prepare.py" init

  info "[4/6] Setting up Zero-Wine voice dictation (fcitx5-vinput + overlay)..."
  install_patched_vinput

  info "[5/6] Installing DoubaoGO modules, themes, and desktop configuration..."
  stop_user_services
  python3 "$INSTALL_DIR/scripts/install.py" install --prefix "$PREFIX" --enable --reinstall
  python3 "$INSTALL_DIR/scripts/install.py" configure --prefix "$PREFIX" --theme "$THEME"
  if [ "$THEME" = "omarchy" ] && command -v omarchy-theme-set-fcitx5 >/dev/null 2>&1; then
    omarchy-theme-set-fcitx5 --activate || true
  fi
  reload_desktop_services

  info "[6/6] Running DoubaoGO self-check..."
  python3 "$INSTALL_DIR/scripts/install.py" doctor --prefix "$PREFIX"

  cat <<EOF

====================================================================
  DoubaoGO installation complete!
====================================================================
  Switch input method : Ctrl+Space (or Super+Space, select "Doubao")
  Demote candidate    : Ctrl+Shift+1..9
  Voice dictation     : Hold Right Alt (or tap Right Ctrl)
  10s Smart Undo      : Ctrl+Z after Smart Organize commits text
  Health check        : bash "${INSTALL_DIR}/install.sh" --doctor
  Clean uninstall     : bash "${INSTALL_DIR}/install.sh" --uninstall
====================================================================
EOF
}

main "$@"
