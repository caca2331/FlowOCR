# 示例 1：RPG 实况全流程（星灯りの丘）

本目录包含一段 22.6 秒、1080p 自制虚构 RPG 实况片段（随本仓库许可发布）与配套剧本，用于演练 FlowOCR 的核心五阶段流程。完整的图文说明与对比图见[RPG 实况全流程手把手教程](../../docs/manual/examples/rpg-walkthrough.md)。

## 目录内容

- `clip.mp4`：演示样片（1920×1080@30，22.6 秒，1.55 MB），包含打字机对白、说话人名牌、拾取提示横幅、木制路牌、三选一选项按钮以及常驻任务栏/水印/按键提示。
- `script/`：Naninovel 格式本地化剧本（`Scripts/Ch03_Hill.bytes` 与说话人译名表 `CharacterNames.bytes`）。
- `outputs/`：使用当前版本 FlowOCR 真实跑出的参考产物，不装环境也能直接打开看：
  - `clip-cn-flat.srt`：对上剧本后、把匹配记录整份拍平的中文 SRT 字幕（`matched_srt`）。
  - `clip-cn.script.ass`：按教程在 Aegisub 里收过尾的字幕稿（名牌改成中文、删掉孤立的 `『`）。短片段认不出名牌，见教程第 3 步。
  - `clip-cn.ass`：第 4 步用默认底板（不加 `--opt plate_src=erase`）生成的特效叠加 ASS，适合直接预览（`mpv clip.mp4 --sub-file=outputs/clip-cn.ass`）；下面的复现命令要抹原文，加了 `plate_src=erase`，不画底板、只记要抹的范围。
  - `clip-all-translated.script.ass`：无剧本 `default_all` 全画面翻译后的字幕稿示例（含选项、路牌和拾取提示）。

## 复现命令（在仓库根目录运行）

```powershell
flowocr-ocr examples\walkthrough-rpg\clip.mp4 --out out\demo\clip.jsonl
flowocr-tracks out\demo\clip.jsonl --outdir out\demo --tag clip --matcher naninovel
flowocr-match out\demo\clip-tracks.json --matcher naninovel --ctx script=examples\walkthrough-rpg\script\Scripts --out out\demo\clip-matched.json
flowocr-render out\demo\clip-matched.json --preset matched_srt --opt lang=cn
flowocr-render out\demo\clip-matched.json --preset script --opt lang=cn
flowocr-typeset out\demo\clip-cn.script.ass --opt plate_src=erase
flowocr-burn out\demo\clip-cn.ass --inpaint
```
