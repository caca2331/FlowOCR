# 图文示例

光看参数说明不容易直观感受到效果。仓库里的 [`examples/`](https://github.com/caca2331/FlowOCR/tree/main/examples) 目录直接放好了两段自制轻量演示样片（随本仓库许可发布）、配套剧本以及真实跑出来的 SRT / ASS 产物，你可以一边看图，一边在本机照着命令复现。

## 两个手把手教程

| 示例 | 展示哪些核心功能 | 附带文件 |
| --- | --- | --- |
| **[RPG 实况全流程](rpg-walkthrough.md)** | 全画面分轨识别、打字机帧级时间轴、Naninovel 原文剧本匹配、Aegisub 改稿、默认底板烧录 vs `--inpaint` 抹原文烧录对比 | 22.6 秒 1080p 样片（`clip.mp4`，1.55 MB）、剧本目录、真实产出的 SRT / `.script.ass` / `.ass` |
| **[全画面多位置与竖排翻译](screen-translation.md)** | 无剧本时用 `default_all` 抓全屏文字（对话 + 名牌 + 路牌 + 拾取提示 + 选项）并贴回原位；日文竖排说明字译成中文竖排回填 / 英文自动横排 | 8 秒竖排合成样片（`vertical-clip.mp4`，71 KB）、中英文改稿与特效 ASS |

## 怎么在本机跟着跑

先克隆仓库拿到示例文件（用 `uv tool install` 安装 FlowOCR 后，克隆仓库只是为了取 `examples/` 里的样片和剧本；也可以在 GitHub 网页上单独下载这几个文件）。没装 Git 的先 `winget install Git.Git`，重开终端：

```powershell
git clone https://github.com/caca2331/FlowOCR.git
cd FlowOCR
```

即使暂时不装环境，也可以直接打开 `examples/*/outputs/` 里现成的 `.srt` 和 `.script.ass` 文件看看格式，或者用 mpv 挂载 `.ass` 配样片播放。

> 想写自己的匹配器、输出预设或特效？`examples/` 根目录还附带 4 个可直接复制修改的 Python 模板，见[精确参考·自定义扩展模板](../reference/extensions.md#可直接复制修改的模板)。
