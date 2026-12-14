# 示例 2：竖排说明字与多位置画面翻译

本目录包含一段 8 秒、1080p 自制合成短片（随本仓库许可发布），用来演示 FlowOCR 对日文竖排说明字和画面多位置文字的识别与翻译排版。完整图文教程见[全画面多位置与竖排文字翻译](../../docs/manual/examples/screen-translation.md)。

## 目录内容

- `vertical-clip.mp4`：演示样片（1920×1080@30，8 秒，71 KB），含右侧两列日文竖排说明字、底部横排字幕与左上角台标。
- `outputs/`：真实跑出的参考产物：
  - `vertical-default_all.script.ass`：第 3 步 `default_all` 生成的原始识别字幕稿（竖排列带 `col` 标记）。
  - `vertical-cn.script.ass` / `vertical-cn.ass`：译成中文并自动竖排回填的字幕稿与叠加 ASS。
  - `vertical-en.script.ass` / `vertical-en.ass`：译成英文并自动横排成块的字幕稿与叠加 ASS。

## 复现命令（在仓库根目录运行）

```powershell
flowocr-ocr examples\screen-translation\vertical-clip.mp4 --out out\vert\vertical.jsonl
flowocr-tracks out\vert\vertical.jsonl --outdir out\vert --tag vertical
flowocr-render out\vert\vertical-tracks.json --preset default_all

# 直接用现成的中文 / 英文译稿出特效并抹原文烧录（第 4 步不建输出目录：跳过上面三条时先 mkdir out\vert）
flowocr-typeset examples\screen-translation\outputs\vertical-cn.script.ass --opt plate_src=erase -o out\vert\vertical-cn.ass
flowocr-burn out\vert\vertical-cn.ass --inpaint
```
