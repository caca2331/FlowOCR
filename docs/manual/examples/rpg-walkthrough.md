# 手把手示例：RPG 实况全流程

这个教程用一段 22.6 秒、1080p 的自制虚构 RPG 实况片段（`examples/walkthrough-rpg/clip.mp4`，1.55 MB，随本仓库许可发布）带你从头走到尾：读出全屏文字、自动分轨、对上剧本拿中文译文、在 Aegisub 里微调，最后对比「底板烧录」和「抹原文烧录」的效果。

样片、剧本和真实产出的示例文件都在仓库的 [`examples/walkthrough-rpg/`](https://github.com/caca2331/FlowOCR/tree/main/examples/walkthrough-rpg)。

## 先看看样片里有什么

这段片段浓缩了游戏实况里最常见的几类文字：
- **底部对话框 + 说话人名牌**（里欧 / 濑娜交替发言，带打字机逐字显出效果）
- **居中三选一选项按钮**（片段后半段）
- **左侧拾取横幅提示**（`「星のかけら」を手に入れた`，带淡入淡出）
- **场景里的木制路牌**（`この先　灯台`）
- **常驻干扰 UI**：左上角主线任务栏、右上角频道水印、右下角按键提示

下面是这段样片抹原文、叠上中文之后的样子。注意这张图走的是[全画面翻译](screen-translation.md#场景一无剧本全画面多位置翻译)路线（`default_all` 出稿、拾取提示和路牌也手译了）；本教程的剧本匹配路线只换对白和名牌，拾取提示、路牌、选项留着日文：

![原画面与 FlowOCR 抹原文中文叠加对比](../../assets/hero-compare.png)

---

## 第 1 步：读字并自动分轨

在仓库根目录运行：

```powershell
flowocr-ocr examples\walkthrough-rpg\clip.mp4 --out out\demo\clip.jsonl
flowocr-tracks out\demo\clip.jsonl --outdir out\demo --tag clip --matcher naninovel
```

想直观看看 FlowOCR 把画面分成了哪些区域，可以顺手渲一份 `dev` 排查视图：

```powershell
flowocr-render out\demo\clip-tracks.json --preset dev
mpv examples\walkthrough-rpg\clip.mp4 --sub-file=out\demo\clip-dev.ass
```

![dev 预设下的区域分轨视图](../../assets/tracks-regions.png)

可以看到：底部对话与名牌归进了主轨（白字，编号 `0`）；右上水印、右下按键提示、任务栏的「メインクエスト」和目标说明标成了常驻 UI（黄字，编号后带 `ui`）；任务栏标题、拾取提示、路牌和选项各自是非主轨区域（浅蓝字）。

---

## 第 2 步：对上原文剧本

把建好的轨道交给内置的 `naninovel` 匹配器，指定样片配套的剧本目录：

```powershell
flowocr-match out\demo\clip-tracks.json --matcher naninovel --ctx script=examples\walkthrough-rpg\script\Scripts --out out\demo\clip-matched.json
```

### 如果只要一份中文 SRT

```powershell
flowocr-render out\demo\clip-matched.json --preset matched_srt --opt lang=cn
```

打开生成的 `out\demo\clip-cn-flat.srt`（`matched_srt` 把匹配记录整份拍平；仓库里现成的在 [`clip-cn-flat.srt`](https://github.com/caca2331/FlowOCR/blob/main/examples/walkthrough-rpg/outputs/clip-cn-flat.srt)），4 句台词的原文已经自动换成中文译文，时间轴回抠到了帧级。不给 `--preset` 时走 Naninovel 匹配器推荐的默认预设，一次出齐主轨叠加 `clip-cn.ass`、全部组的叠加 `clip-cn-all.ass` 和按叠加条目一句一条的中文 SRT `clip-cn.srt`：

```srt
1
00:00:00,230 --> 00:00:04,600
这是……星星的碎片？还有一点点温热。

2
00:00:04,900 --> 00:00:09,630
这蓝色的光，和灯塔的灯是同一种颜色……
背面还刻着爷爷的字。

3
00:00:09,630 --> 00:00:15,130
『致濑娜。灯火，是为等待归人的人而燃的。』

4
00:00:15,430 --> 00:00:23,000
爷爷一定也在某个地方，等着那盏灯。
既然这样——
```

---

## 第 3 步：生成字幕稿并在 Aegisub 里微调

如果你要做原位叠加视频，用 `script` 预设只出字幕稿：

```powershell
flowocr-render out\demo\clip-matched.json --preset script --opt lang=cn
```

用 Aegisub 打开 `out\demo\clip-cn.script.ass` 并载入 `clip.mp4`。刚生成的文件里 `[Events]` 大致长这样（仓库里附带的 [`clip-cn.script.ass`](https://github.com/caca2331/FlowOCR/blob/main/examples/walkthrough-rpg/outputs/clip-cn.script.ass) 是按下面步骤把名牌改成中文后的版本）：

```text
Dialogue: 0,0:00:00.23,0:00:04.60,Body,r0,0,0,0,fo:ev=1;key=Ch03_Hill_Rio002;...tw=1333...,{\an4\pos(298,890)\fs66\bord5.3\fad(0,33)}这是……星星的碎片？还有一点点温热。
Dialogue: 0,0:00:04.90,0:00:09.63,Body,r0,0,0,0,fo:ev=3 4;key=Ch03_Hill_Sena003;...tw=1933...,{\an4\pos(292,924)\fs56\bord4.8}这蓝色的光，和灯塔的灯是同一种颜色……\N背面还刻着爷爷的字。
Dialogue: 0,0:00:00.23,0:00:04.60,StrayName,r0,0,0,0,fo:ev=0;box=298 782 372 824;...,{\an4\pos(298,801)\fs56\bord4.8}リオ
```

名牌这里没换成中文：名牌要在片段里首末相隔 30 秒以上、配过 3 句以上不同台词才认得出（见[原文匹配·名牌](../guide/matching.md#名牌与字色)），这段样片只有 22 秒，`リオ` / `セナ` 没被认成名牌，于是进了 Naninovel 默认会画的 `unmatched` 组，按识别原文画出，样式是 `StrayName`。整场录像上名牌会按 `CharacterNames.bytes` 自动出中文名。这段样片在 Aegisub 里顺手收尾，然后保存：
- 没自动译出的名牌（`StrayName` 行）直接改成中文名（`リオ` → `里欧`，`セナ` → `濑娜`）。
- 偶尔多出来的未匹配单字碎片（例如本片段 `0:00:09.93` 处的一个孤立 `『`），直接删掉那一行就行。
- 觉得哪句译文不通顺或换行不好看，直接改文字和 `\N`，不用去碰 Effect 列里的 `fo:…`。

---

## 第 4、5 步：出特效与烧进视频（底板 vs 抹原文）

改好字幕稿后，有两种成片路线：

### 路线 A：默认底板烧录（快，CPU 也能跑）

```powershell
flowocr-typeset out\demo\clip-cn.script.ass
flowocr-burn out\demo\clip-cn.ass
```

会生成 `out\demo\clip-cn.ass` 和 `out\demo\clip-cn.burn.mp4`。

### 路线 B：先抹掉原文再烧录（接近原生字幕）

记得在第 4 步加上 `--opt plate_src=erase`，让第 4 步记下日文原文的范围，再给第 5 步加 `--inpaint` 把它抹掉：

```powershell
flowocr-typeset out\demo\clip-cn.script.ass --opt plate_src=erase
flowocr-burn out\demo\clip-cn.ass --inpaint
```

会生成 `out\demo\clip-cn.inpaint.mp4`。

把对话框局部放大对比，两种路线的区别很直接：

![原画面、默认底板烧录与抹原文烧录局部对比](../../assets/plate-vs-inpaint.png)

- **中间（底板烧录）**：在原画面上压一块近黑底板再画中文，烧录快，适合快速出片或外挂 ASS 观看。
- **右侧（`--inpaint` 抹原文）**：LaMa 模型把原有日文抹成对话框底色，再叠白字黑边中文，涂抹跟着打字机逐字展开；镜头、人物在动时，补过的地方会和周围画面略微错开（见[烧进视频](../guide/burn.md#2-先抹原文再烧录--inpaint)）。

---

**继续看下一个示例**：没有剧本时怎么翻全屏文字，以及怎么处理日文竖排说明字 → [全画面多位置与竖排文字翻译](screen-translation.md)
