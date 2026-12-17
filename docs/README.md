# 文档地图

公开文档每份一行：主题和状态。状态的含义：

| 状态 | 含义 |
| --- | --- |
| 规范 | 现行行为契约与开发规矩，改行为前先读 |
| 台账 | 按时间累计的决策日志或清单，按需检索 |
| 含实测 | 带实测读数，数字可能已过时 |

单份文档的现状以它自己开头的状态说明为准。agent 按动作找入口看 [AGENTS.md](https://github.com/caca2331/FlowOCR/blob/main/AGENTS.md)。

计划、实验报告与归档是维护者的过程记录，不在公开仓库里；正文里写作"x 报告 / x 计划"的就是它们，需要的结论已经写进正文。

## 使用手册（面向使用者）

| 文档 | 主题 | 状态 |
| --- | --- | --- |
| [manual/README.md](manual/README.md) | 使用手册首页：按目标选路线、三级目录与图文示例总览 | 规范 |
| [manual/quickstart/install.md](manual/quickstart/install.md) | 第一级·快速上手：系统要求与安装（Windows / Linux WSL2 / macOS Apple silicon） | 规范 |
| [manual/quickstart/first-run.md](manual/quickstart/first-run.md) | 第一级·快速上手：第一次跑通（三步出效果与预览） | 规范 |
| [manual/quickstart/workflows.md](manual/quickstart/workflows.md) | 第一级·快速上手：三种常见用法（SRT / 画面文字翻译 / 对上游戏原文） | 规范 |
| [manual/guide/use-with-agent.md](manual/guide/use-with-agent.md) | 第二级·完整指南：通过 Prompt 让 AI Agent 调用 FlowOCR（要点、护栏与 6 组示例） | 规范 |
| [manual/guide/outputs.md](manual/guide/outputs.md) | 第二级·完整指南：输出格式、7 个预设选型与主要产物 | 规范 |
| [manual/guide/editing.md](manual/guide/editing.md) | 第二级·完整指南：字幕稿编辑、Aegisub 样式、底板、竖排文字、时间疑点 | 规范 |
| [manual/guide/matching.md](manual/guide/matching.md) | 第二级·完整指南：原文匹配（游戏文本包、Naninovel、显示组、名牌、分行与 Ruby） | 规范 |
| [manual/guide/burn.md](manual/guide/burn.md) | 第二级·完整指南：烧进视频（底板烧录 vs `--inpaint` 抹原文、规格与离线 LaMa） | 规范 |
| [manual/guide/tuning.md](manual/guide/tuning.md) | 第二级·完整指南：精度档位、GPU/CPU/CoreML、TensorRT、小字、多语言与离线模型 | 规范 |
| [manual/guide/extensions.md](manual/guide/extensions.md) | 第二级·完整指南：自定义扩展简介（匹配器、输出预设与排版特效） | 规范 |
| [manual/guide/faq.md](manual/guide/faq.md) | 第二级·完整指南：常见问题与排错 | 规范 |
| [manual/reference/README.md](manual/reference/README.md) | 第三级·精确参考（Agent 操作入口）：五阶段命令速查、硬不变量与按任务路由表 | 规范 |
| [manual/reference/cli-and-matching.md](manual/reference/cli-and-matching.md) | 第三级·精确参考：产物命名、`flowocr-export`、完整显示组/回显、`gtdbundle`、`--viewport` 与烧录规格 | 规范 |
| [manual/reference/script-ass-editing.md](manual/reference/script-ass-editing.md) | 第三级·精确参考：Agent 程序化编辑 `*.script.ass` 契约、`fo:` 微语法、倾斜/竖排细节与 `timing-check --json` | 规范 |
| [manual/reference/tuning-and-env.md](manual/reference/tuning-and-env.md) | 第三级·精确参考：`--regions` JSON Schema、CoreML/TensorRT 底层开关、阶段 2 进阶开关与环境变量总表 | 规范 |
| [manual/reference/extensions.md](manual/reference/extensions.md) | 第三级·精确参考：自定义扩展 Python 入口签名、模板、模块级声明与兼容边界 | 规范 |
| [manual/examples/README.md](manual/examples/README.md) | 图文示例导览 | 规范 |
| [manual/examples/rpg-walkthrough.md](manual/examples/rpg-walkthrough.md) | 图文示例：RPG 实况全流程手把手教程 | 规范 |
| [manual/examples/screen-translation.md](manual/examples/screen-translation.md) | 图文示例：全画面多位置与竖排文字翻译 | 规范 |

## 开发手册

完整开发工具清单在 [`dev_tools/README.md`](https://github.com/caca2331/FlowOCR/blob/main/dev_tools/README.md)。

| 文档 | 主题 | 状态 |
| --- | --- | --- |
| [dev-guide/README.md](dev-guide/README.md) | 开发指南：环境、常用命令、worktree 并行开发与长任务纪律 | 规范 |
| [dev-guide/verification.md](dev-guide/verification.md) | 验证与报数：指标、跑多长、A/B、墙钟、报数口径与追溯 | 规范 |
| [dev-guide/rulers.md](dev-guide/rulers.md) | 评测尺与真值口径：evalset、miss_detect、events_eval、delivery_cases、slot_pairs | 规范 |
| [dev-guide/pitfalls.md](dev-guide/pitfalls.md) | 已知的坑：成立条件与排查陷阱 | 规范 |
| [architecture/README.md](architecture/README.md) | 架构说明：模块分工、产物契约、帧身份、推理服务、obs 复用与阶段 5 烧录 | 规范 |
| [architecture/pipeline.md](architecture/pipeline.md) | OCR 全流程技术路径与以采样间隔为单位的判据表 | 规范 · 含实测 |
| [architecture/artifacts.md](architecture/artifacts.md) | 一级产物与导出契约：`tracks.json`、`matched.json` 与四条契约 | 规范 |
| [architecture/script-ass.md](architecture/script-ass.md) | 字幕稿与阶段 4 排版契约：`*.script.ass`、`fo:` 参数、排版与竖排 | 规范 |
| [architecture/defaults.md](architecture/defaults.md) | 采纳规则与现行关键默认值速查 | 规范 |
| [architecture/defaults-log.md](architecture/defaults-log.md) | 默认值决策日志（1.1–1.96）与量过未采纳的实验台账 | 台账 · 含实测 |
