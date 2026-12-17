# 手把手示例：全画面多位置与竖排文字翻译

没有现成剧本也没关系——FlowOCR 同样适合「漫画式」视频画面翻译：把屏幕各个角落的文字全抓出来，在字幕稿里自己改译文，再自动按原位置、原字号和原方向贴回去。

这一页用两个真实运行的例子演示：
1. **多位置全画面翻译**：不用剧本，把 RPG 画面里的对白、名牌、拾取提示、路牌、三个选项按钮全部译成中文。
2. **日文竖排说明字**：把综艺/信息卡风格的竖排日文分别译成中文（自动竖排回填）和英文（自动横排成块）。

---

## 场景一：无剧本全画面多位置翻译

继续用 [`examples/walkthrough-rpg/clip.mp4`](https://github.com/caca2331/FlowOCR/tree/main/examples/walkthrough-rpg)，但这次**不带任何匹配器和剧本**：

```powershell
# 1. 读字 & 建轨（刚跑过 RPG 教程的，可以跳过第一条，下一条改读 out\demo\clip.jsonl）
flowocr-ocr examples\walkthrough-rpg\clip.mp4 --out out\all\clip.jsonl
flowocr-tracks out\all\clip.jsonl --outdir out\all --tag clip

# 2. 用 default_all 导出画面全部区域的字幕稿
flowocr-render out\all\clip-tracks.json --preset default_all
```

打开生成的 `out\all\clip-all.script.ass`，按 Actor 列扫一遍：
- `r0`：底部对白与名牌
- `scene/r04`、`scene/r05`、`scene/r07`：居中的 3 个选项按钮
- `scene/r06`：左侧拾取提示横幅
- `scene/r02`：左上任务栏的标题 `消えた灯台守`
- `ui/r08`：木制路牌（读出来是 `この先灯台`）
- `ui/r01`、`ui/r02`、`ui/r03`：右下按键提示、左上任务栏的其余两行和右上频道水印

在 Aegisub 里把不想动的水印/任务栏/按键提示直接删掉，把其余几处原文改成中文保存（改好的成品字幕稿可以参考仓库里的 [`clip-all-translated.script.ass`](https://github.com/caca2331/FlowOCR/blob/main/examples/walkthrough-rpg/outputs/clip-all-translated.script.ass)），然后出特效并抹原文烧录：

```powershell
flowocr-typeset out\all\clip-all.script.ass --opt plate_src=erase
flowocr-burn out\all\clip-all.ass --inpaint
```

对白、名牌、选项按钮、拾取提示和路牌都贴回各自原来的位置（下图是 18 秒处：选项按钮已经出来，拾取提示已经消失）：

![全画面多位置翻译效果（对白、选项按钮与路牌同时回填）](../../assets/multi-region-overlay.png)

> **注**：无剧本模式下没有游戏对话框版式宽度可用，单行字号会按各自原文行宽缩放（如图中第二行较短的「既然这样——」会显得小一号）；需要统一字号时直接在 Aegisub 里调整 `\fs` 或走原文匹配路线即可。

---

## 场景二：日文竖排说明字（中 / 英文自动选摆法）

综艺节目和解说视频里常有竖排说明字。仓库自带一段 8 秒 1080p 演示短片 [`examples/screen-translation/vertical-clip.mp4`](https://github.com/caca2331/FlowOCR/tree/main/examples/screen-translation)（71 KB），画面里同时有右侧两列日文竖排说明字、底部横排字幕和左上角台标。

### 1. 提取与出字幕稿

因为竖排说明字通常不在底部主字幕带里，第 3 步要用 `--preset default_all`：

```powershell
flowocr-ocr examples\screen-translation\vertical-clip.mp4 --out out\vert\vertical.jsonl
flowocr-tracks out\vert\vertical.jsonl --outdir out\vert --tag vertical
flowocr-render out\vert\vertical-tracks.json --preset default_all
```

打开生成的 `out\vert\vertical-all.script.ass`（仓库里现成的在 [`vertical-all.script.ass`](https://github.com/caca2331/FlowOCR/blob/main/examples/screen-translation/outputs/vertical-all.script.ass)），你会看到右侧两列竖排被自动合成了带 `;col;` 标记的一行，按从右到左的阅读顺序用 `\N` 分列：

```text
Dialogue: 0,0:00:00.60,0:00:07.40,Body,scene/r00,0,0,0,fo:ev=0 1;box=1694 143 1764 506|1574 143 1636 576;col;fit=src;plate;...,{\an5\pos(1669,360)\fs69\bord5.5\fad(0,33)}今夜の特集\N星灯りの灯台
Dialogue: 0,0:00:01.20,0:00:06.80,Body,scene/r02,0,0,0,fo:ev=3;box=496 941 1392 993;fit=src;rows;plate;...,{\an5\pos(944,965)\fs61\bord5.1\fad(0,33)}海辺の古い灯台で、静かな夜が始まります。
```

### 2. 分别译成中文与英文

删掉左上角台标（`ui/r01`），然后直接改正文即可——不需要任何额外参数：

- **译成中文**（[`vertical-cn.script.ass`](https://github.com/caca2331/FlowOCR/blob/main/examples/screen-translation/outputs/vertical-cn.script.ass)）：把 `今夜の特集\N星灯りの灯台` 改成 `今晚特辑\N星灯下的灯塔`。
- **译成英文**（[`vertical-en.script.ass`](https://github.com/caca2331/FlowOCR/blob/main/examples/screen-translation/outputs/vertical-en.script.ass)）：改成 `Tonight's Feature\NThe Starlight Lighthouse`（注意：竖排自动转横排时会把多列合并成一段再按行宽均衡断行，因此会忽略 `\N`）。

再分别跑第 4、5 步：

```powershell
# 中文版：自动竖排回填原列
flowocr-typeset examples\screen-translation\outputs\vertical-cn.script.ass --opt plate_src=erase -o out\vert\vertical-cn.ass
flowocr-burn out\vert\vertical-cn.ass --inpaint

# 英文版：自动切换为横排居中块（使用随包窄体 Barlow Condensed）
flowocr-typeset examples\screen-translation\outputs\vertical-en.script.ass --opt plate_src=erase -o out\vert\vertical-en.ass
flowocr-burn out\vert\vertical-en.ass --inpaint
```

三联对比效果如下：

![日文竖排原画面、中文竖排回填与英文自动横排对比](../../assets/vertical-text-demo.png)

> 如果想强制竖排或横排，见[字幕稿编辑与特效排版·竖排文字](../guide/editing.md#竖排文字日文综艺--竖排说明字)；更换横排英文字体及 mpv 预览随包字体的设置，见[精确参考·竖排文字底层细节](../reference/script-ass-editing.md#竖排文字col字体微调与限制)。
