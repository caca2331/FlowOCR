<div align="center">

# FlowOCR

**把视频里出现过的所有文字都抓出来——起止时间精确到一两帧、按位置分轨，直接导出 SRT、原位叠加 ASS，或抹掉原文烧进成品视频。**

[![PyPI](https://img.shields.io/pypi/v/flowocr?color=0284c7&label=PyPI)](https://pypi.org/project/flowocr/)
[![Python](https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-GPL--3.0--or--later-2563eb)](https://github.com/caca2331/FlowOCR/blob/main/LICENSE)
[![CI](https://github.com/caca2331/FlowOCR/actions/workflows/ci.yml/badge.svg)](https://github.com/caca2331/FlowOCR/actions/workflows/ci.yml)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20(WSL2)-475569)](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/install.md)

[快速上手](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/install.md) ·
[使用手册](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/README.md) ·
[图文示例](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/examples/README.md) ·
[常见问题](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/faq.md) ·
[更新日志](https://github.com/caca2331/FlowOCR/blob/main/CHANGELOG.md)

</div>

<p align="center">
  <img src="https://raw.githubusercontent.com/caca2331/FlowOCR/main/docs/assets/hero-compare.png" alt="FlowOCR 原画面与抹原文中文叠加对比" width="100%">
</p>

<details>
<summary>查看动态效果（打字机逐字显出 + 抹原文中文叠加）</summary>
<p align="center">
  <img src="https://raw.githubusercontent.com/caca2331/FlowOCR/main/docs/assets/hero-demo.gif" alt="FlowOCR 动态效果演示" width="880">
</p>
</details>

---

## 为什么用 FlowOCR

普通视频硬字幕提取工具大多只盯底部一条字幕带，遇到游戏对话框、说话人名牌、画面里的路牌和提示框，或者逐字打出的打字机效果，位置和时间轴就很难处理干净。

FlowOCR 按「全画面文字」来设计：

- **不只读底部字幕**：对话、名牌、选项、提示横幅、路牌、竖排说明字都会抓出来，再按位置和时间自动聚成不同的文字轨，常驻 UI 和水印单独标出。
- **时间精确到一两帧**：起止时间默认回抠到一两帧内（`--quality high` 精确到单帧），逐字打出的打字机效果和淡入淡出都能还原，不再卡在粗糙的采样格上。
- **改稿交给 Aegisub**：中间会生成一份干净的字幕稿（`*.script.ass`）。你可以在 Aegisub 里改译文、调时间、删多余行，改完再跑第 4 步，按你的改动重新排版出特效。
- **支持原文剧本对齐**：有现成原文和官方译文时，可以直接把 OCR 结果对上剧本（内置支持原神、崩坏：星穹铁道、绝区零文本包，以及 Naninovel 引擎剧本），省去大量校对。
- **两种烧录方式**：可以直接压底板快速烧录，也可以加 `--inpaint` 用本地 LaMa 模型先把原文抹干净，再叠上白字黑边译文。
- **完全本地运行**：基于 ONNX Runtime 跑 PaddlePaddle PP-OCRv6（可选 TensorRT 加速），有 NVIDIA 显卡就走显卡，没有也能用 CPU 跑。

## 工作流一览

<p align="center">
  <img src="https://raw.githubusercontent.com/caca2331/FlowOCR/main/docs/assets/pipeline-flow.svg" alt="FlowOCR 五阶段工作流" width="100%">
</p>

五个阶段相互独立，按需停在任意一步即可：只要纯文本字幕停在第 3 步；要翻画面各处的字、调样式或抹掉原文重烧，接着往后走第 4、5 步。

## 快速上手

### 1. 安装

先装 [uv](https://docs.astral.sh/uv/) 和完整版 [ffmpeg](https://ffmpeg.org/)（8.0 或更新），装完重开终端：

```powershell
winget install astral-sh.uv
winget install Gyan.FFmpeg
```

再安装 FlowOCR（有 NVIDIA 显卡选 `nvidia`，没有选 `cpu`）：

```powershell
uv tool install "flowocr[nvidia]"   # 无 N 卡改用 "flowocr[cpu]"
uv tool update-shell                # 首次使用 uv tool 时运行，然后重开终端
```

> Linux（WSL2 Ubuntu 24.04）、从源码安装、离线下载模型包的做法见[安装说明](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/install.md)。

### 2. 跑通第一段视频

拿一段视频的前 60 秒试跑（首次运行会自动下载约 0.2 GB 识别模型）：

```powershell
flowocr-ocr video.mp4 --out out\v\v.jsonl --start 0 --end 60
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v
flowocr-render out\v\v-tracks.json
```

跑完后在 `out\v\` 里会得到主字幕的叠加字幕 `v.ass`（带特效）和它的可编辑字幕稿 `v.script.ass`、画面全部文字的 `v-all.ass` / `v-all.script.ass`，以及主字幕的 SRT `v.srt`；用 [mpv](https://mpv.io/) 就能直接配原视频看效果：

```powershell
mpv video.mp4 --sub-file=out\v\v.ass
```

接下来按你的目标选路线（都在[三种常见用法](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/workflows.md)里）：

- **只要一份 SRT 字幕** → `flowocr-render out\v\v-tracks.json --preset default_srt`（只写 `v.srt`）
- **把画面各处的文字翻译回原位** → 在 Aegisub 里改 `v-all.script.ass` 的译文，再跑 `flowocr-typeset` 和 `flowocr-burn`
- **对上游戏原文与官方译文**（原神 / 星铁 / 绝区零 / Naninovel）→ 见[原文匹配指南](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/matching.md)

<details>
<summary>系统要求与支持范围</summary>

| 项目 | 说明 |
| --- | --- |
| 操作系统 | Windows 10 / 11（64 位）；Linux 已在 WSL2 Ubuntu 24.04 验证（原生 Linux 未实测）；macOS 14 及以上的 Apple silicon（M 系列）Mac；Intel 芯片的 Mac 不支持 |
| 显卡（可选） | NVIDIA 显卡，驱动 R580 或更新（推理库带 RTX 20 / GTX 16 至 RTX 50 系列原生代码；目前仅在 RTX 5070 Ti 上实跑过，其他显卡或无卡机器欢迎反馈）。无 N 卡或驱动不够时自动退回 CPU |
| 内存与显存 | 默认设置下显存峰值约 4–5 GB，内存约 3–5 GB（长片、4K、`--quality high` 更多，见[系统要求](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/install.md#系统要求)） |
| 识别语言 | 默认模型支持简中、繁中、日文、英文及常见拉丁语系（实际验证过日文与简体中文，英文仅零星试跑，日文竖排在 8 段片段上验证过）；另可选韩、俄、泰语模型 |
| 外部依赖 | 完整版 ffmpeg 8.0+（含 `ffprobe` 与 `showinfo` 滤镜）；改稿推荐 Aegisub，预览推荐 mpv |

</details>

## 文档与示例

手册分成三级——**快速上手**只讲最短路径，不堆参数；**完整指南**展开面向用户的核心功能与 Prompt Agent 用法；**精确参考**汇总精确 CLI 契约、微语法与扩展接口，供编码 Agent 与进阶用户查表。仓库还自带自制演示样片（随本仓库许可发布），方便直接跟着跑。

| 板块 | 入口 | 适合什么时候看 |
| --- | --- | --- |
| **第一级 · 快速上手** | [安装](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/install.md) · [第一次跑通](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/first-run.md) · [三种常见用法](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/quickstart/workflows.md) | 第一次接触，想用最少步骤跑出结果 |
| **第二级 · 完整指南** | [用 AI Agent 调用](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/use-with-agent.md) · [输出与预设](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/outputs.md) · [改稿与排版](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/editing.md) · [原文匹配](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/matching.md) · [烧进视频](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/burn.md) · [调优与加速](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/tuning.md) · [自定义扩展](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/extensions.md) · [常见问题](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/guide/faq.md) | 让 Agent 代跑、抹原文烧录、游戏文本包、竖排、加速或排错时 |
| **第三级 · 精确参考（Agent）** | [Agent 操作入口](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/reference/README.md) · [CLI 与匹配/烧录](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/reference/cli-and-matching.md) · [字幕稿程序化编辑](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/reference/script-ass-editing.md) · [局部识别与环境](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/reference/tuning-and-env.md) · [扩展开发契约](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/reference/extensions.md) | 给 Claude Code / Codex / Cursor 等 Agent 读取，或查阅精确参数与契约 |
| **图文示例** | [RPG 全流程手把手教程](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/examples/rpg-walkthrough.md) · [全画面与竖排翻译](https://github.com/caca2331/FlowOCR/blob/main/docs/manual/examples/screen-translation.md) · [本地示例文件](https://github.com/caca2331/FlowOCR/tree/main/examples) | 想先看实际效果图、或拿现成样片亲手跑一遍 |
| **开发文档** | [开发指南](https://github.com/caca2331/FlowOCR/blob/main/docs/dev-guide/README.md) · [架构说明](https://github.com/caca2331/FlowOCR/blob/main/docs/architecture/README.md) · [文档地图](https://github.com/caca2331/FlowOCR/blob/main/docs/README.md) | 想了解内部原理、产物格式或二次开发时 |

## 相关项目

- **[game-text-data](https://github.com/caca2331/game-text-data)**：从原神、崩坏：星穹铁道、绝区零的社区解包数据中提取中日英对齐对白，打包成 FlowOCR 可直接读取的文本包（仅公开提取代码，文本本身不分发）。
- **[Nonoka Sub X](https://github.com/Ricori/nonoka-sub-x)**：桌面 AI 字幕工作台（语音转写、LLM 翻译、画面文字识别与擦除、ASS 实时编辑），部分使用了 FlowOCR 的逻辑。

## 问题与反馈

- 遇到报错、识别异常，或者在不同显卡 / 系统上跑出了结果，欢迎提交 [Issue](https://github.com/caca2331/FlowOCR/issues)。
- 项目目前由维护者个人开发，暂不接受 Pull Request。

## 致谢

- 感谢 B 站 UP 主 [因果交流電灯-](https://space.bilibili.com/389007) 对本项目的推广。

## 许可

本项目按 [GPL-3.0-or-later](https://github.com/caca2331/FlowOCR/blob/main/LICENSE) 开源。第三方组件说明：

- 识别与检测模型：PaddlePaddle PP-OCRv6（Apache-2.0），来源与改动见 [PP-OCRv6-NOTICE](https://github.com/caca2331/FlowOCR/blob/main/LICENSES/PP-OCRv6-NOTICE.md)。
- 抹原文修补模型：big-lama ONNX（Apache-2.0），见 [LaMa-NOTICE](https://github.com/caca2331/FlowOCR/blob/main/LICENSES/LaMa-NOTICE.md)。
- 可选加速后端：NVIDIA TensorRT，由用户自行按 NVIDIA 许可下载，FlowOCR 不分发，见 [TensorRT-NOTICE](https://github.com/caca2331/FlowOCR/blob/main/LICENSES/TensorRT-NOTICE.md)。
- 随包字体：Barlow Condensed（SIL OFL 1.1），见 [BarlowCondensed-NOTICE](https://github.com/caca2331/FlowOCR/blob/main/LICENSES/BarlowCondensed-NOTICE.md)。
