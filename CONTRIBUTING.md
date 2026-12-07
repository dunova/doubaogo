# Contributing to DoubaoGO

Thank you for helping improve DoubaoGO.

## Reporting Issues

When filing a bug report, please include:
- Linux distribution, kernel version, and session type (Wayland compositor or X11)
- Fcitx 5 and Wine versions
- Official DoubaoIME installer version and SHA-256
- Minimal reproduction steps plus expected versus actual behavior

**Privacy rule**: Attach only sanitized error summaries. Never attach `work/`, Wine prefixes, `credentials.json`, user dictionaries, personal recordings, official ByteDance binaries, or raw engine logs.

## Development & Verification

All desktop integration must remain opt-in, atomic, and cleanly reversible via `scripts/install.py`. Never write to user desktop paths during automated tests.

Before opening a pull request, run:

```bash
# 1. Cross-compile Windows RPC host
x86_64-w64-mingw32-gcc -O2 -s -Wall -Wextra -Wno-cast-function-type -fno-tree-loop-distribute-patterns \
  -nostdlib -Wl,--entry=mainCRTStartup bridge/keyboard_host.c -o build/keyboard-host.exe \
  -lkernel32 -luser32 -ladvapi32

# 2. Build native Fcitx 5 addon and Wayland voice overlay
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j"$(nproc)"

# 3. Run unit tests and staged install verification
pytest -q tests/
python3 tests/integration_install.py

# 4. Run isolated Fcitx 5 mock integration test
python3 scripts/headless.py --prefix none -- dbus-run-session -- python3 tests/integration_fcitx.py --mock-engine
```

Changes touching `bridge/keyboard_host.c`, `bridge/keyboard_broker.py`, or `fcitx5/keyboard.cpp` should also pass the full headless keyboard test against pinned DoubaoIME `0.9.2.7`:

```bash
python3 scripts/headless.py --prefix keyboard -- python3 tests/integration_keyboard.py
```

## License Boundaries

- Core repository contributions (`bridge/`, `fcitx5/`, `overlay/`, `voice/`, `themes/`, `scripts/`, `tests/`, docs) are contributed under the [MIT License](LICENSE).
- Patches under `patches/fcitx5-vinput/` modify GPL-3.0 upstream code and remain under **GPL-3.0**. Keep them strictly isolated from MIT-licensed files.
- Do not commit third-party proprietary binaries, copyrighted fonts, or unlicensed protocol code. Any new third-party dependency requires a corresponding entry in [THIRD_PARTY.md](THIRD_PARTY.md).
