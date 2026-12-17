# 示例目录

这里放着两类东西：**可直接跑通的用户演示样片**，以及**开发者自定义扩展的最小模板**。

## 面向用户的演示示例

| 目录 | 内容 | 配套图文教程 |
| --- | --- | --- |
| [`walkthrough-rpg/`](walkthrough-rpg/README.md) | 22.6 秒 1080p 自制虚构 RPG 样片（`clip.mp4`，随本仓库许可发布）、Naninovel 剧本与实跑产物（SRT、字幕稿、特效 ASS） | [RPG 实况全流程手把手教程](../docs/manual/examples/rpg-walkthrough.md) |
| [`screen-translation/`](screen-translation/README.md) | 8 秒 1080p 竖排 + 横排演示短片（`vertical-clip.mp4`）与中/英文实跑产物 | [全画面多位置与竖排文字翻译](../docs/manual/examples/screen-translation.md) |

## 开发者扩展模板（可复制修改）

用法和入口协议见[自定义扩展开发契约](../docs/manual/reference/extensions.md)与各文件头部注释：

| 文件 | 扩展类型 | 说明 |
| --- | --- | --- |
| [`matcher_minimal.py`](matcher_minimal.py) | 匹配器 | 按 JSON 对照表把主轨 OCR 文本替换成原文 |
| [`preset_minimal.py`](preset_minimal.py) | 输出预设 | 遍历所有区域轨，每条轨各写一份带前缀的 SRT |
| [`preset_srt_oneline.py`](preset_srt_oneline.py) | 输出预设 | 复用 `default_srt` 筛选逻辑，将多行字幕拼成一行 |
| [`fx_minimal.py`](fx_minimal.py) | 第 4 步特效 | 给带 `;frame` 标记的字幕行沿原文框外画一圈边框 |
