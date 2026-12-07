<div align="center">

<img src="docs/images/hero.png" alt="DoubaoGO 横幅" width="100%" />

# DoubaoGO

**生产级 Linux Fcitx 5 输入法方案，将字节跳动官方豆包输入法 0.9.2.7 神经网络打字内核与零 Wine 原生 Wayland 流式语音听写、大模型智能整理融为一体。**

[English](README.md) | **简体中文**

[![Release v1.0.0](https://img.shields.io/badge/Release-v1.0.0-4F84FF?style=flat-square)](https://github.com/dunova/doubaogo/releases/tag/v1.0.0)
[![Tests](https://img.shields.io/badge/Tests-21%20Pytest%20%2B%2048%20CTest-10B981?style=flat-square)](#测试与验证)
[![Fcitx 5.1+](https://img.shields.io/badge/Fcitx-5.1+-10B981?style=flat-square)](https://fcitx-im.org/)
[![Wayland / X11](https://img.shields.io/badge/Session-Wayland%20%7C%20X11-0EA5E9?style=flat-square)](docs/architecture.md)
[![License MIT](https://img.shields.io/badge/License-MIT-6366F1?style=flat-square)](LICENSE)

[动态演示](#动态演示) · [核心特性](#核心特性) · [双平面架构](#架构总览) · [实测基准](#v100-实测性能基准) · [快速开始](#快速开始) · [快捷键](#快捷键一览) · [测试验证](#测试与验证) · [文档导航](#文档索引)

</div>

---

## 动态演示

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/voice_demo.gif" alt="原生 Wayland 语音听写与智能整理动态演示" width="100%" /><br />
      <strong>零 Wine 原生语音听写</strong><br />
      <sub>光标处 <code>ClientPreedit</code> 实时流式预览、底部 GTK4 Layer-Shell 声波胶囊、豆包大模型智能整理与 10 秒内 <code>Ctrl+Z</code> 一键恢复原文。</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/keyboard_demo.gif" alt="豆包 0.9.2.7 神经网络键盘输入与即时降权动态演示" width="100%" /><br />
      <strong>豆包 0.9.2.7 神经网络键盘</strong><br />
      <sub>中位数 3.22 ms 按键 RPC 响应、上下文语境同步、140 ms 异步云端候选刷新与 <code>Ctrl+Shift+1-9</code> 即时降权自学习。</sub>
    </td>
  </tr>
</table>

---

## 核心特性

DoubaoGO 将**语音听写**与**键盘打字**解耦为两条清晰的独立管线，既完整保留字节跳动官方豆包引擎的识别与组词精度，又彻底规避 Wine 录音桥接、抢焦点和候选框错位问题。

### 1. 零 Wine 原生 Wayland 语音管线

<img src="docs/images/voice_flow.png" alt="DoubaoGO 语音工作流" width="100%" />

- **纯净光标内联 `ClientPreedit` 预览**：通过 `zwp_text_input_v3` 与 X11 IM 在当前编辑光标处直接渲染带下划线的流式草稿，已说完句子逐句 `commitString` 落定，超长听写不折叠、不卡死富文本编辑器。
- **原生 GTK4 Layer-Shell 底部胶囊（`overlay/doubao-voice-overlay.c`）**：纯 C 编写，锚定屏幕底部居中并启用空输入区域完全鼠标穿透（`KEYBOARD_MODE_NONE`），订阅 D-Bus `AudioLevel` 与 `OverlayNotice` 信号渲染 60 fps 声波与整理动画，隐藏时停帧实现 0% 空闲 CPU 占用。
- **豆包大模型智能整理（`voice/organize`，端口 `:19283`）**：通过长连接 HTTPS 连接池（`KeepAliveHttpsPool`）在 408.8 ms 暖态下自动去除口语赘词、纠正同音错别字并补全中文标点。
- **10 秒 Smart Undo 与非阻塞自学习**：智能整理上屏后 10 秒内按 **`Ctrl+Z`** 可立即撤回至原始 ASR 文本；后台异步学习用户稳定改写规则并落盘至 `~/.config/doubao-ime/voice_corrections.json`。

### 2. 官方豆包 0.9.2.7 键盘引擎与持久化 `UserLearner`

<img src="docs/images/candidate_themes.png" alt="豆包官方浅色与深色候选栏主题" width="100%" />

- **深度对接 `0.9.2.7` `rpc.dll` x64 ABI**：经同用户 `AF_UNIX` 套接字串联 `RpcPipe_UpdateHostContextUtf8`（支持 `focus_in`、`key_down_sync` 与退格语境同步）、`RpcPipe_UploadModifyPair`、`RpcPipe_GetInputState` 及优雅退出 `RpcPipe_DeActivate`（触发 `SaveUsrDict`）。
- **即时降权与改写自学习**：候选排序不满意时按 **`Ctrl+Shift+1-9`** 立即降权并持久化至 `~/.config/doubao-ime/user_learning.json`；退格重写同拼音词条也会自动学习上下文偏好，并支持 `~/.config/doubao-ime/custom_phrase.txt` 自定义短语。
- **1:1 官方深浅双色 ClassicUI 主题**：内置 `themes/Doubao-Official-Light/` 与 `themes/Doubao-Official-Dark/`，严格还原官方 `0.9.2.7` 圆角阴影卡片、`#4F84FF` / `#5B8CFF` 首选胶囊及 `LabelTextSizeFactor=84` 柔和数字编号。

---

## 架构总览

```mermaid
flowchart LR
    subgraph Voice["语音平面（零 Wine 原生）"]
        PW["PipeWire 音频采集"] --> VD["vinput-daemon（fcitx5-vinput + 补丁 0001..0003）"]
        VD --> VS["voice/streaming（Opus + WS 流式识别）"]
        VD --> VO["voice/organize（127.0.0.1:19283 智能整理）"]
        VD --> OVL["overlay/doubao-voice-overlay（GTK4 Layer-Shell）"]
        VD --> CP["ClientPreedit 内联草稿 + 10 秒 Ctrl+Z 恢复原文"]
    end

    subgraph Keyboard["键盘平面（隔离 Wine 宿主）"]
        FC["Fcitx 5 doubaoime.so"] --> BR["AF_UNIX keyboard_broker.py + UserLearner"]
        BR --> KH["Wine keyboard-host.exe（MinGW-w64）"]
        KH --> IM["豆包 0.9.2.7 ImeService.exe（rpc.dll）"]
    end
```

关于 `0.9.2.7` x64 RPC 导出签名、D-Bus 接口规范与 ClassicUI 主题细节，请参阅 [架构与协议文档](docs/architecture.md)。

---

## v1.0.0 实测性能基准

以下数据均来自 `v1.0.0` 实机压测与运行态观测，所有用户级 systemd 服务均启用 `MemorySwapMax=0`：

| 评测维度 | `v1.0.0` 实测数据 | 说明 |
|---|---|---|
| **按键 RPC 端到端延迟** | **p50 `3.22 ms`** / **p95 `5.91 ms`** / **p99 `6.49 ms`** | `doubaoime.so` -> `keyboard_broker.py` -> `keyboard-host.exe` -> `rpc.dll` 全链路 |
| **WS 音频掩码与流式编码** | **`184.78 MB/s` XOR**，**0 逐帧建线程** | `voice/streaming` 预计算掩码查表 + `libopus` + OpenSSL EVP |
| **大模型智能整理（`:19283`）** | **暖态 `408.8 ms`** / **冷态 `434.5 ms`** | `voice/organize` 持久 TLS 连接池 |
| **常驻内存与 Swap 占用** | `vinput-daemon` **`9.51 MB` RSS**（`0 kB VmSwap`）；`doubao-keyboard` **`434.8 MB` PSS**（`0 kB VmSwap`） | 全部 5 项 systemd 用户服务均为 **`0 kB VmSwap`** |
| **代码库精简率** | **有效代码 `2,795` 行**，较基线 `5,660` 行精简 **`-50.62%`** | 清理历史 Wine 语音与冗余脚本，性能提升且零功能回退 |

---

## 快速开始

Arch / Omarchy、Ubuntu 与 Fedora 完整依赖表、`innoextract` 构建指引及常见排障请查阅 [完整安装指南](docs/installation.md)。

### 1. 编译原生模块与 Windows RPC 宿主

```bash
git clone https://github.com/dunova/doubaogo.git
cd doubaogo

# 编译 Windows x64 RPC 宿主（MinGW-w64）
mkdir -p build
x86_64-w64-mingw32-gcc -O2 -s -Wall -Wextra -Wno-cast-function-type -fno-tree-loop-distribute-patterns \
  -nostdlib -Wl,--entry=mainCRTStartup bridge/keyboard_host.c -o build/keyboard-host.exe \
  -lkernel32 -luser32 -ladvapi32

# 编译 Fcitx 5 键盘插件（doubaoime.so）与 Wayland 语音胶囊（doubao-voice-overlay）
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j"$(nproc)"
```

### 2. 提取官方豆包 0.9.2.7 运行时并安装服务

```bash
# 请自行准备官方 DoubaoIME 0.9.2.7 安装包（scripts/prepare.py 会自动校验 SHA-256）
python3 scripts/prepare.py extract --installer /path/to/DoubaoIME_Installer_0.9.2.7_release.exe
python3 scripts/prepare.py init

# 安装 Fcitx 5 插件、语音胶囊与 systemd 用户服务
python3 scripts/install.py install --enable
fcitx5 --replace -d
```

### 3. 安装官方候选主题、语音适配器与 `fcitx5-vinput` 补丁

```bash
# 安装 1:1 官方浅色与深色 ClassicUI 主题
mkdir -p ~/.local/share/fcitx5/themes
cp -r themes/Doubao-Official-Light themes/Doubao-Official-Dark ~/.local/share/fcitx5/themes/

# 部署零 Wine 语音流式识别与智能整理适配器
mkdir -p ~/.local/share/vinput/providers/doubaoime ~/.local/share/vinput/services
install -m 644 voice/doubao_common.py ~/.local/share/vinput/providers/doubaoime/
install -m 755 voice/streaming ~/.local/share/vinput/providers/doubaoime/streaming
install -m 755 voice/organize ~/.local/share/vinput/services/doubaoime-organize

# 在上游 fcitx5-vinput 基线 5808fd0 上按序应用 0001..0003 补丁
git clone https://github.com/xifan2333/fcitx5-vinput /tmp/fcitx5-vinput
git -C /tmp/fcitx5-vinput checkout 5808fd0
git -C /tmp/fcitx5-vinput am "$PWD"/patches/fcitx5-vinput/000*.patch
```

关于补丁版 `fcitx5-vinput` 编译参数、ClassicUI `EnableFractionalScale=False` 高分屏清晰度配置与用户服务管理，请见 [完整安装指南](docs/installation.md)。

---

## 快捷键一览

| 快捷键 | 功能说明 | 通道 |
|---|---|---|
| **`Space`** / **`1-9`** | 上屏当前高亮候选词或对应编号候选词 | 键盘 |
| **`-` / `=`** 或 **`PgUp` / `PgDn`** | 候选栏上一页 / 下一页（同时支持 `,` / `.`） | 键盘 |
| **`Ctrl+Shift+1-9`** | **即时降权**当前编号候选词并持久化写入用户学习库 | 键盘 |
| **`Esc`** | 清空当前拼音组合区 | 键盘 |
| **`Right Alt`** / **`Right Ctrl`** | 按住说话（`Right Alt`）或单击启停（`Right Ctrl`）流式语音听写 | 语音 |
| **`Ctrl+Z`** | **10 秒 Smart Undo**：智能整理上屏后 10 秒内一键恢复原始 ASR 文本 | 语音 |
| **`Right Shift`** | 唤起语音场景与命令面板 | 语音 |

---

## 测试与验证

所有自动化测试均在私有目录或独立显示会话中运行，不会改动现有桌面配置：

```bash
# 1. 运行核心单元测试（原子安装回滚、设置合并、键盘就绪与性能回归）
pytest -q tests/

# 2. 暂存目录安装、systemd 单元语法校验与无损卸载测试
python3 tests/integration_install.py

# 3. 隔离 D-Bus + Fcitx 5 + Mock 引擎端到端联调测试
python3 scripts/headless.py --prefix none -- dbus-run-session -- python3 tests/integration_fcitx.py --mock-engine

# 4. 完整无头 Wine + 官方豆包 0.9.2.7 键盘引擎集成测试
python3 scripts/headless.py --prefix keyboard -- python3 tests/integration_keyboard.py
```

---

## 文档索引

- [架构与协议深度说明](docs/architecture.md)：双平面架构、`0.9.2.7` `rpc.dll` x64 ABI、D-Bus 信号规范与 ClassicUI 主题机制。
- [完整安装指南](docs/installation.md)：Arch / Omarchy、Ubuntu、Fedora 依赖安装、`fcitx5-vinput` 补丁构建与常见故障排查。
- [隐私、网络与隔离边界](docs/privacy.md)：外连域名说明、本地数据路径、凭据管理与安全边界。
- [v1.0.0 发布说明](docs/releases/1.0.0.md) 与 [变更日志](CHANGELOG.md)。
- [贡献指南](CONTRIBUTING.md) 与 [第三方许可声明](THIRD_PARTY.md)。

---

## 许可协议

- **仓库核心代码（`bridge/`、`fcitx5/`、`overlay/`、`voice/`、`themes/`、`scripts/`、`tests/` 与文档）**：采用 [MIT 协议](LICENSE) 开源。
- **上游语音补丁（`patches/fcitx5-vinput/`）**：派生自 `fcitx5-vinput`（`5808fd0`），仅按 **GPL-3.0** 提供并在构建时单独作用于上游源码树，不与本仓库 MIT 模块混合链接。
- **官方豆包输入法 0.9.2.7 运行时**：属于字节跳动专有软件，须由用户自行通过官方渠道获取，本仓库不托管亦不重新分发其二进制文件。详情见 [THIRD_PARTY.md](THIRD_PARTY.md)。
