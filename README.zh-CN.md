<div align="center">

<img src="docs/images/hero.png" alt="DoubaoGO v1.3.0 横幅" width="100%" />

# DoubaoGO

**真正像原生系统组件一样融入 Linux Wayland / X11 桌面的豆包输入法方案**
**字节跳动 `0.9.2.7` 神经网络打字内核 × 零 Wine 原生流式语音 × 大模型智能整理 × Omarchy 极简扁平动态 UI**

[English](README.md) | **简体中文**

[![Release v1.3.0](https://img.shields.io/badge/Release-v1.3.0-8BCBB1?style=flat-square&labelColor=101815)](https://github.com/dunova/doubaogo/releases/tag/v1.3.0)
[![Tests](https://img.shields.io/badge/Tests-34%20Pytest%20%2B%2048%20CTest-10B981?style=flat-square&labelColor=101815)](#测试与验证)
[![Fcitx 5.1+](https://img.shields.io/badge/Fcitx-5.1+-10B981?style=flat-square&labelColor=101815)](https://fcitx-im.org/)
[![Wayland / X11](https://img.shields.io/badge/Session-Wayland%20%7C%20X11-0EA5E9?style=flat-square&labelColor=101815)](docs/architecture.md)
[![Omarchy Ready](https://img.shields.io/badge/Desktop-Omarchy%20Flat%20UI-8BCBB1?style=flat-square&labelColor=101815)](#全新-v130-视觉与交互系统)
[![License MIT](https://img.shields.io/badge/License-MIT-6366F1?style=flat-square&labelColor=101815)](LICENSE)

[痛点对比](#为什么选择-doubaogo) · [实机演示](#动态演示) · [全新 UI](#全新-v130-视觉与交互系统) · [核心能力](#核心能力详解) · [30 秒安装](#快速开始) · [架构与基准](#双平面架构) · [快捷键](#快捷键一览) · [FAQ](#常见问题)

</div>

---

## 为什么选择 DoubaoGO

在 Linux（尤其是 Hyprland / Sway 等 Wayland 平铺桌面）上用好中文输入法，往往要面对三座大山：**词库老旧、Wine 全家桶录音爆音/抢焦点、以及悬浮窗和桌面主题格格不入**。DoubaoGO 将键盘与语音彻底拆分为两条独立平面，一次解决全部痛点：

| 对比维度 | 传统 Wine 方案 / 常规 Linux 输入法 | **DoubaoGO `v1.3.0`** |
| :--- | :--- | :--- |
| **拼音组词与上下文理解** | 本地小词库或弱云端，长句整句易错别字 | **完整桥接字节跳动 `0.9.2.7` `rpc.dll`**，上下文整句预测 + 云端异步候选 |
| **个人用词习惯学习** | 手工翻页选词，错排候选屡教不改 | **`UserLearner v2` 统计引擎**：1 次选词上下文提权、`Ctrl+Shift+1-9` 即时降权、30 天衰减 |
| **语音听写与 AI 整理** | Wine 音频桥接易卡顿、无标点、文本不可撤回 | **零 Wine 原生 PipeWire 流式 ASR** + `:19283` 大模型智能去赘词加标点 + **10 秒 `Ctrl+Z` 撤回原文** |
| **桌面视觉融合度** | 圆角拟物黑灰胶囊 + 蓝色羽毛，与系统配色割裂 | **纯 C Cairo `0px` 锐角纯黑语音条** + **`colors.toml` 实时换肤** + **原生 Omarchy 纯黑候选栏同步** |
| **交互静噪与资源占用** | 空闲声波自己乱晃，常驻高占用与 Swap 抖动 | **自适应底噪门限（静音 0 像素静止）** + 轻声高灵敏跃动；隐藏 `0% CPU`；5 项服务 **`0 kB VmSwap`** |

---

## 动态演示

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/voice_demo.gif" alt="v1.3.0 原生 Wayland 扁平语音浮窗与智能整理演示" width="100%" /><br />
      <strong>`v1.3.0` 原生扁平语音条 × 实时流式上屏</strong><br />
      <sub>静音时 13 根柱条完全静止，开口即随人声高动态跃动；松手后 2x2 像素矩阵顺时针整理，上屏后提供高反差 <code>[Ctrl+Z]</code> 撤回键帽。</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/keyboard_demo.gif" alt="豆包 0.9.2.7 神经网络键盘输入与即时降权动态演示" width="100%" /><br />
      <strong>豆包 `0.9.2.7` 神经网络键盘 × `UserLearner v2`</strong><br />
      <sub>中位数 `3.22 ms` 按键 RPC 延迟、光标上下文同步、140 ms 异步云端候选刷新与 <code>Ctrl+Shift+1-9</code> 即时降权学习。</sub>
    </td>
  </tr>
</table>

---

## 全新 `v1.3.0` 视觉与交互系统

`v1.3.0` 彻底告别早期的圆角拟物胶囊与外部蓝色羽毛 PNG，将整个桌面语音与候选界面重构为**零外部贴图、零圆角、与系统主题同频呼吸的原生美学体系**：

<img src="docs/images/ui_showcase.png" alt="DoubaoGO v1.3.0 扁平视觉与多主题自适应展示" width="100%" />

1. **纯 C Cairo `0px` 直角极简语音条（`overlay/doubao-voice-overlay.c`）**
   - `#000000` 纯黑底色、`1px #242424` 极细边框、左侧 `2px` 主题强调竖条与 `30px` 紧凑高度，和 Wayland 纯黑直角候选框、Hyprland 窗口边框视觉统一。
   - 基于 `gtk4-layer-shell` 置于屏幕底部居中并设置空输入区域实现 100% 鼠标穿透（`KEYBOARD_MODE_NONE`），隐藏时停帧实现 `0%` 空闲 CPU。
2. **实时读取 Omarchy `colors.toml` 并支持 `SIGUSR1` 秒级换肤**
   - 浮窗在启动及每次唤起时检查 `~/.local/state/omarchy/current/theme/colors.toml`（基于 `stat` `mtime` / `inode` 缓存，零多余磁盘 I/O），并支持 `SIGUSR1` 与 `DOUBAO_OVERLAY_ACCENT` 环境变量覆盖。
   - 根据主题 `accent` 相对亮度（`0.2126*R + 0.7152*G + 0.0722*B`）自动切换 `[Ctrl+Z]` 按键帽黑/白文字反色，兼容浅色（如 `jade-horse` `#8bcbb1`）与深色主题。
   - 内置 Omarchy `theme-set.d` 联动脚本，系统切换配色后自动通知浮窗实时刷新。
3. **静音绝对静止 + 自适应底噪门限与高灵敏人声曲线**
   - **移除全部空闲伪动画**：彻底去掉空闲水波纹 `ripple` 与红点无意义闪烁；未说话或信号低于 `noise_floor * 1.6 + 0.008` 时，`13` 根柱条纹丝不动停在 `3px` 基线。
   - **自适应 AGC 与非线性增强**：实时追踪静态本底噪声与人声峰值参考 `peak_ref`，结合 `pow(norm, 0.58)` 感知映射，日常轻声说话即可触发饱满流畅的波形律动，无需刻意提高嗓门。
4. **Zero-PNG `2x2` 像素矩阵识别标 + `2px` 底部扫光轨**
   - 删除所有私有皮肤 PNG 依赖，使用纯矢量 Cairo 绘制 `2x2` 顺时针扫光矩阵、`2px` 底部扫光进度条与几何撤回/对勾图标，随主题色实时变色，高分屏下边缘锐利。
5. **Omarchy 原生优先策略与标准系统 `Sans` 字体 + 双套官方皮肤**
   - 安装器默认 `--theme auto` 会主动识别 Omarchy 桌面，保留系统原生 `omarchy` 主题并自动配置 `EnableFractionalScale=False` 保持小数缩放锐利度；全部 Pango 文本默认采用标准 Linux `Sans`。
   - 非 Omarchy 桌面或偏好官方豆包风格的用户，仍可随时通过 `--theme dark` / `--theme light` 选用内置 `1:1` 复刻的 `Doubao-Official-Dark` 与 `Doubao-Official-Light` 主题：

<img src="docs/images/candidate_themes.png" alt="内置官方深浅双色 ClassicUI 候选栏主题" width="100%" />

---

## 核心能力详解

### 1. 零 Wine 原生 Wayland 语音与智能整理管线

<img src="docs/images/voice_flow.png" alt="DoubaoGO v1.3.0 语音听写与智能整理工作流" width="100%" />

- **纯净光标内联 `ClientPreedit`**：通过 `zwp_text_input_v3` 与 X11 IM 在当前输入光标处渲染下划线实时听写草稿；当 `com.doubao.VoiceOverlay` 在线时自动抑制冗余文本提示，长句子逐句落定不卡死编辑器。
- **豆包大模型智能整理（`voice/organize`，`127.0.0.1:19283`）**：通过持久化 HTTPS 连接池（`KeepAliveHttpsPool`）在 `408.8 ms` 暖态下自动去除口语赘词（嗯、啊、那个）、修正同音错别字并补全自然标点。
- **10 秒 Smart Undo 与非阻塞自学习**：智能整理上屏后 `10` 秒内按 **`Ctrl+Z`** 立即回退至原始 ASR 文本；用户后续稳定改写会在后台异步学习并沉淀到 `~/.config/doubao-ime/voice_corrections.json`。

### 2. 官方豆包 `0.9.2.7` 键盘内核 × `UserLearner v2`

- **完整 x64 `rpc.dll` 桥接**：通过同用户 `AF_UNIX` 套接字对接 `RpcPipe_UpdateHostContextUtf8`（`focus_in`、`key_down_sync`、`backspace`）、`RpcPipe_UploadModifyPair`、`RpcPipe_GetInputState` 与优雅退出的 `RpcPipe_DeActivate`（保存词库）。
- **准确且防误伤的统计学习引擎（`bridge/keyboard_broker.py`）**：
  - **上下文 1 击提权 + 多击温和泛化**：选择非首选项后立即在 2 至 3 字语境内提权，多轮复用后温柔泛化。
  - **严格退格防污染**：仅当确认发生真实 `backspace`、同纯字母拼音、等长字词且为单步完整上屏时才触发降权，彻底防止 Electron / Chromium 应用 `SurroundingText` 延迟或改句误杀常用词。
  - **Emoji 保护与自动维护**：确保 Emoji 不会抢占正常汉字候选；30 天指数半衰期衰减、超出 `2000` 键 LRU 自动裁剪，旧版 `v1` 学习文件自动平滑迁移至 `~/.config/doubao-ime/user_learning.json`。

---

## 快速开始

### 一行命令全自动安装（支持 Arch / Omarchy、Ubuntu / Debian、Fedora `x86_64`）

```bash
curl -fsSL https://raw.githubusercontent.com/dunova/doubaogo/main/install.sh | bash
```

这一行命令会自动完成依赖检测、拉取带 SHA-256 校验的 `v1.3.0` Release 预编译产物（若宿主机 ABI 不同则自动本地源码构建）、从官方 CDN 校验获取 `DoubaoIME 0.9.2.7` 安装包并初始化隔离 Wine 键盘宿主、部署零 Wine 语音管线与扁平浮窗服务，并在安装末尾执行只读健康自检。

```bash
# 只读环境体检（不修改任何文件）
bash ~/.local/share/doubaogo/install.sh --doctor

# 指定主题模式安装（auto 会自动保留 Omarchy 原生主题；可选 omarchy|dark|light）
curl -fsSL https://raw.githubusercontent.com/dunova/doubaogo/main/install.sh | bash -s -- --theme dark

# 无损卸载集成文件与用户服务（保留个人词库与 work 运行目录）
bash ~/.local/share/doubaogo/install.sh --uninstall
```

<details>
<summary><strong>进阶选项：Arch AUR PKGBUILD、离线安装包与系统级主题自动刷新钩子</strong></summary>

- **Arch / Omarchy `PKGBUILD`**：仓库内置 [packaging/arch/PKGBUILD](packaging/arch/PKGBUILD)，直接运行 `makepkg -si && doubaogo-setup` 即可打包安装。
- **离线获取官方包**：可将提前下载的 `DoubaoIME_Installer_0.9.2.7_release.exe` 传入 `install.sh --installer /path/to/installer.exe`。
- **源码强制编译**：传入 `--source` 强制跳过 Release 二进制包，直接本机编译 `doubaoime.so`、`doubao-voice-overlay` 与 `keyboard-host.exe`。
- **Omarchy 主题切换实时同步**：如需在运行桌面时一键切换 Omarchy 主题并令候选栏与语音浮窗同步跟随，可在 `~/.config/omarchy/hooks/theme-set.d/` 中让钩子发送 `pkill -USR1 -x doubao-voice-overlay >/dev/null 2>&1 || true`。
- 更多各发行版依赖表与手动编译步骤见 [完整安装指南](docs/installation.md)。

</details>

---

## 双平面架构

```mermaid
flowchart LR
    subgraph Voice["语音平面（零 Wine 原生）"]
        PW["PipeWire 音频采集"] --> VD["vinput-daemon（fcitx5-vinput + 补丁 0001..0003）"]
        VD --> VS["voice/streaming（Opus + WS 流式识别）"]
        VD --> VO["voice/organize（127.0.0.1:19283 智能整理）"]
        VD --> OVL["overlay/doubao-voice-overlay（纯 C Cairo · 0px 扁平 · 主题实时同步）"]
        VD --> CP["ClientPreedit 内联草稿 + 10 秒 Ctrl+Z 恢复原文"]
    end

    subgraph Keyboard["键盘平面（隔离 Wine 宿主）"]
        FC["Fcitx 5 doubaoime.so"] --> BR["AF_UNIX keyboard_broker.py + UserLearner v2"]
        BR --> KH["Wine keyboard-host.exe（MinGW-w64）"]
        KH --> IM["豆包 0.9.2.7 ImeService.exe（rpc.dll）"]
    end
```

---

## 实测性能基准

以下基准来自真机持续压测（所有用户级 systemd 服务均强制开启 `MemorySwapMax=0`）：

| 评测维度 | 实测指标 | 说明 |
| :--- | :--- | :--- |
| **按键 RPC 端到端延迟** | **p50 `3.22 ms`** / **p95 `5.91 ms`** / **p99 `6.49 ms`** | `doubaoime.so` -> `keyboard_broker.py` -> `keyboard-host.exe` -> `rpc.dll` |
| **WS 音频掩码与流式编码** | **`184.78 MB/s` XOR**，**0 逐帧建线程** | `voice/streaming` 预计算掩码查表 + `libopus` + OpenSSL EVP |
| **大模型智能整理（`:19283`）** | **暖态 `408.8 ms`** / **冷态 `434.5 ms`** | `voice/organize` 持久 TLS 连接池 |
| **常驻内存与 Swap** | `vinput-daemon` **`9.51 MB` RSS**；`doubao-keyboard` **`434.8 MB` PSS** | 全部 `5` 项 systemd 用户服务 **`0 kB VmSwap`**；语音浮窗隐藏时 **`0%` CPU** |

---

## 快捷键一览

| 快捷键 | 功能说明 | 所属平面 |
| :--- | :--- | :--- |
| **`Space`** / **`1-9`** | 上屏当前高亮候选词或指定序号候选词 | 键盘 |
| **`-` / `=`** 或 **`PgUp` / `PgDn`** | 候选栏翻页（同步支持 `,` / `.`） | 键盘 |
| **`Ctrl+Shift+1-9`** | **即时降权**当前编号候选词并持久化写入 `UserLearner v2` | 键盘 |
| **`Esc`** | 取消当前拼音预编辑组合串 | 键盘 |
| **`Right Alt`** / **`Right Ctrl`** | 按住说话（`Right Alt`）或单击启停（`Right Ctrl`）流式语音听写 | 语音 |
| **`Ctrl+Z`** | **10 秒 Smart Undo**：智能整理上屏后 `10` 秒内一键恢复原始 ASR 文本 | 语音 |
| **`Right Shift`** | 唤起语音场景与命令配置面板 | 语音 |

---

## 常见问题

<details>
<summary><strong>1. 为什么切换成 `v1.3.0` 后语音浮窗按下不说话时柱子完全不动？</strong></summary>

这是 `v1.3.0` 刻意设计的「**静音零抖动门限**」。当未检测到高于环境本底噪声的人声时，13 根柱条会完全静止在 `3px` 基线、不再播放假冒 IDLE 波纹，让你一眼区分麦克风是否真正接收到声音；只要正常音量开口说话，自适应增益曲线就会立刻带动波形动态跃动。

</details>

<details>
<summary><strong>2. 如何临时预览或自定义语音条强调色？</strong></summary>

语音条默认实时读取 `~/.local/state/omarchy/current/theme/colors.toml` 中的 `accent`、`foreground`、`dark_foreground` 与 `red`。在非 Omarchy 桌面下或想测试其他配色时，可在启动环境设置 `DOUBAO_OVERLAY_ACCENT="#7aa2f7"`，并用 `doubao-voice-overlay --demo organizing` 本地直览（`Ctrl+C` 退出）。

</details>

<details>
<summary><strong>3. Wayland 下开启 125% 或 150% 分数缩放后候选框边缘会发虚吗？</strong></summary>

不会。`DoubaoGO` 安装器会自动检测并在 `~/.config/fcitx5/conf/classicui.conf` 中保持 `EnableFractionalScale=False`，搭配 `ScaleWithDPI=False` 的紧凑边距即可确保 `0px` 直角边框和文字像素锐利。

</details>

---

## 测试与验证

全部测试均在隔离临时目录或独立无头会话中执行，不会污染当前桌面会话：

```bash
# 1. 核心单元测试（UserLearner v2、安装器原子性、设置合并、性能契约）
pytest -q tests/

# 2. 暂存目录端到端安装、systemd 单元语法检查与无损卸载测试
python3 tests/integration_install.py

# 3. 隔离 D-Bus + Fcitx 5 + Mock 引擎联调
python3 scripts/headless.py --prefix none -- dbus-run-session -- python3 tests/integration_fcitx.py --mock-engine

# 4. 完整无头 Wine + 官方豆包 0.9.2.7 键盘引擎集成测试
python3 scripts/headless.py --prefix keyboard -- python3 tests/integration_keyboard.py
```

---

## 文档索引

- [架构与协议深度说明](docs/architecture.md)：双平面架构、`0.9.2.7` `rpc.dll` x64 ABI、D-Bus 信号规范、Wayland `0px` 浮窗机制与主题契约。
- [完整安装指南](docs/installation.md)：Arch / Omarchy、Ubuntu、Fedora 依赖表、`fcitx5-vinput` 补丁构建与排查指南。
- [隐私、网络与隔离边界](docs/privacy.md)：外连域名清单、本地数据存储路径与进程沙盒边界。
- [版本发布记录（v1.3.0）](docs/releases/1.3.0.md)、[v1.2.0](docs/releases/1.2.0.md)、[v1.1.0](docs/releases/1.1.0.md)、[v1.0.0](docs/releases/1.0.0.md) 与 [更新日志](CHANGELOG.md)。
- [贡献指南](CONTRIBUTING.md) 与 [第三方许可声明](THIRD_PARTY.md)。

---

## 许可协议

- **仓库核心代码（`bridge/`、`fcitx5/`、`overlay/`、`voice/`、`themes/`、`scripts/`、`tests/` 与文档）**：采用 [MIT 协议](LICENSE) 开源。
- **上游语音补丁（`patches/fcitx5-vinput/`）**：派生自 `fcitx5-vinput`（`5808fd0`），仅按 **GPL-3.0** 提供并在构建期作用于上游源码树，不与本仓库 MIT 模块混合链接。
- **官方豆包输入法 `0.9.2.7` 运行时**：属于字节跳动专有软件，由用户在安装时自行从官方渠道获取，本仓库不托管亦不分发其专有二进制文件。详情见 [THIRD_PARTY.md](THIRD_PARTY.md)。
