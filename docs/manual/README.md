# FlowOCR 使用手册

欢迎使用 FlowOCR。它能把视频里出现过的所有文字都抓出来——不只是底部字幕，还有对话框、名牌、画面里的路牌和提示框——算准每条字的起止时间，按位置分成不同的文字轨。你可以只导出一份 SRT，也可以在 Aegisub 里改好译文、贴回原位，甚至先把原文抹掉再烧进成品视频。

> **从旧版升上来**（各版本的变化见[更新日志](https://github.com/caca2331/FlowOCR/blob/main/CHANGELOG.md)）：
> - 1.0.1 及更早建的轨道文件（`*-tracks.json`）读不进来：用原来的观测重跑第 2 步，再重跑匹配和第 3 步。已经出好的字幕稿（`*.script.ass`）第 4、5 步照旧能用。
> - 1.0.0 及更早的观测文件（`*.jsonl`）不能复用，要重跑第 1 步。

手册分成**两级**，加上**图文示例**，按你现在的阶段直接挑着看就行：

- **第一次用？** 先看[第一级：快速上手](#第一级快速上手)，不讲花哨参数，三步跑通。
- **已经跑通、想用更多功能？** 直接查[第二级：完整指南](#第二级完整指南)。
- **想先看真实效果、拿现成样片跟着做？** 直接看[图文示例](examples/README.md)。

---

## 你想做什么？

| 你的目标 | 需要准备什么 | 推荐阅读路线 |
| --- | --- | --- |
| **只要一份字幕 SRT**（提取硬字幕、给语音转录去重） | 一段视频 | [安装](quickstart/install.md) → [第一次跑通](quickstart/first-run.md) → [只要字幕 SRT](quickstart/workflows.md#路线一只要一份-srt-字幕) |
| **画面文字翻译**（把屏幕各处的字翻成译文、叠回原位） | 视频；译文在 Aegisub 里自己改 | [安装](quickstart/install.md) → [第一次跑通](quickstart/first-run.md) → [画面文字翻译](quickstart/workflows.md#路线二画面文字自己翻回原位) → [烧进视频](guide/burn.md) |
| **对上游戏原文与官方译文**（原神 / 星铁 / 绝区零 / Naninovel） | 视频 + 游戏文本包或本地化剧本 | [安装](quickstart/install.md) → [对上游戏原文](quickstart/workflows.md#路线三对上游戏原文与官方译文) → [原文匹配完整指南](guide/matching.md) |
| **先抹掉原文再烧译文**（类似原生字幕效果） | 第 4 步出的叠加 ASS | [烧进视频](guide/burn.md) |

---

## 第一级：快速上手

只讲最短的跑通路径，不堆可选参数。

- [安装与环境](quickstart/install.md) — 系统要求，以及在 Windows / Linux（WSL2）上装好工具。
- [第一次跑通](quickstart/first-run.md) — 拿一段视频的前 1 分钟走完读字、建轨、预览效果。
- [三种常见用法](quickstart/workflows.md) — 只要 SRT、画面文字翻译、对上游戏原文的最短命令。

## 第二级：完整指南

覆盖全部面向用户的开放功能与进阶选项，按需查阅。

- [输出格式与预设](guide/outputs.md) — 全部产物文件说明、命名规则、6 个输出预设和逐轨导出。
- [字幕稿编辑与特效排版](guide/editing.md) — 在 Aegisub 里改稿、样式表、底板（原文、译文、形状、底色）、竖排文字、时间疑点检查。
- [原文匹配](guide/matching.md) — 游戏文本包（原神 / 星铁 / 绝区零）、Naninovel 剧本、显示组、名牌、分行与 Ruby 注音。
- [烧进视频](guide/burn.md) — 默认底板烧录 vs `--inpaint` 抹原文烧录、画质编码与离线模型。
- [调优、加速与离线部署](guide/tuning.md) — 精度档位、GPU / CPU、TensorRT、小字、局部识别 `--regions`、多语言、离线模型包。
- [自定义扩展](guide/extensions.md) — 自己写匹配器、输出预设和排版特效。
- [常见问题与排错](guide/faq.md) — 按常见报错和现象快速定位解决办法。

## 图文示例

仓库自带自制演示样片与剧本（随本仓库许可发布），可以一边看对比图、一边自己跑一遍：

- [RPG 实况全流程手把手教程](examples/rpg-walkthrough.md) — 原片 → 建轨分区 → 对上剧本 → 改稿 → 底板与抹原文烧录对比。
- [全画面多位置与竖排文字翻译](examples/screen-translation.md) — 没有剧本时如何翻译整屏文字，以及日文竖排翻中/英文的效果。

---

> 手册里的命令默认按 `uv tool install` 直接安装的方式写。想参与开发、修改代码或查看内部产物结构，请看[开发指南](../dev-guide/README.md)与[架构说明](../architecture/README.md)。
