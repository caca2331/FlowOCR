# 原文匹配

手上有现成的原文和官方译文时，可以在第 2 步建轨之后加上**匹配**一步：把 OCR 读到的字替换成精准原文，同时带上官方译文，再去出字幕稿、叠加 ASS 或 SRT。

FlowOCR 内置了两种匹配器：
1. **`gametext`**：原神、崩坏：星穹铁道、绝区零的游戏文本包。
2. **`naninovel`**：Naninovel 引擎导出的本地化剧本（如《魔法少女ノ魔女裁判》）。

其他来源的原文可以自己写一个几十行的匹配器脚本，见[自定义扩展](extensions.md)。

---

## 游戏文本包（原神 / 崩坏：星穹铁道 / 绝区零）

> **前提**：录像必须是游戏的**日文界面**。匹配按日文原文检索对齐，中文界面的录像对不上；中文、英文是在对上日文之后画出来的译文。

### 1. 准备与放置文本包

文本包由配套项目 [game-text-data](https://github.com/caca2331/game-text-data) 从社区解包数据提取。文本版权归游戏权利人，FlowOCR 不分发文本包，需要按 game-text-data 的说明自己打包。（原神 7.2.0 请检出 game-text-data 的 `v0.2.1` 标签并按其说明打包。）

打好的包形如 `<游戏>-<版本>-<指纹>.zip`（例如 `genshin-7.2.0-c95edd4bc412.zip`），直接放进[数据目录](tuning.md#数据目录离线模型与源码安装)下的 `gametext\` 即可，**不用解压**：

```powershell
# 直接安装版默认路径（不确定在哪可先跑 flowocr-paths）
mkdir "$env:LOCALAPPDATA\flowocr\gametext"
```

也可以通过 `--gametext` 或 `FLOWOCR_GAMETEXT` 临时指过去；同游戏版本冲突与换包重跑规则见[精确参考·原文匹配精确规格](../reference/cli-and-matching.md#参数分工推断与优先级)。

### 2. 完整流程

下面以星穹铁道出中文译文为例（原神把 `starrail` 换成 `genshin`，绝区零换成 `zzz`）：

```powershell
# 1. 读字
flowocr-ocr video.mp4 --out out\v\v.jsonl

# 2. 从文本包圈出这段视频里打过的剧本对话
flowocr-gamescript out\v\v.jsonl --out out\v\v-ref.json --game starrail

# 3. 建轨（带上 --matcher gametext 以启用对应游戏的版式微调）
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v --matcher gametext --matcher-ctx game=starrail

# 4. 对上原文
flowocr-match out\v\v-tracks.json --matcher gametext --ctx ref=out\v\v-ref.json --out out\v\v-matched.json

# 5. 出字幕稿（lang=cn 中文译文，en 英文译文，不给则出日文原文）
flowocr-render out\v\v-matched.json --preset script --opt lang=cn
```

然后用 Aegisub 校对保存 `out\v\v-cn.script.ass`，再跑第 4、5 步出特效和烧录（不校对也可以在上面的 `flowocr-render` 去掉 `--preset script`，一步出齐主轨叠加 `v-cn.ass`、全部组的叠加 `v-cn-all.ass` 和中文 SRT `v-cn.srt`；只要 SRT 用 `--preset default_srt --opt lang=cn`，要按匹配记录整份拍平的 SRT 用 `--preset matched_srt --opt lang=cn`，写 `v-cn-flat.srt`）。

> **小提示**：建轨带 `--matcher gametext` 是让第 2 步按对应游戏微调分轨参数（目前仅星铁有调整）。参数分工（`--matcher-ctx` / `--ctx` / `--opt`）、文件名前缀自动推断与文本包覆盖规则见[精确参考·原文匹配精确规格](../reference/cli-and-matching.md#原文匹配精确规格)。

### 3. 英文译文、过场字幕与阅读面板

- **英文译文（`--opt lang=en`）**：只要文本包里含英文，叠加就会按对应游戏英文版的字宽与对齐方式自动排版、按空格折行（英文字宽量过原神、星铁、绝区零，对不上版式文件时按默认值画）。1.0.0 之前做的剧本和匹配产物没有英文（也读不了），重做的顺序见[常见问题](faq.md#提示-schema-版本不匹配如-不是-flowocr-gameref7-或-给的是-flowocr-matched7)。
- **过场字幕（`cutscene` 组）**：默认开启。绝区零一直在包里；星铁需要 game-text-data 0.3.0 起打的、带 `cutscene_captions` 表的包（上游解包数据目前仅覆盖到 4.0.0，之后的预渲染过场暂未包含）；原神过场字幕暂不在包里。
- **阅读面板（书籍、信件、教程长文本）**：需要带 `readables` 表的包（原神 0.2.0+、星铁 0.2.1+，绝区零暂不支持），匹配时手动开启并在渲染时加 `--opt show=panel`，完整命令见[精确参考·原文匹配精确规格](../reference/cli-and-matching.md#参数分工推断与优先级)。面板滚动时边缘只露出一行的段落可能暂时不盖，避免认错。

### 4. 运行时才定的字（玩家名、性别称谓、宠物名）

- **主角性别称谓**：原神里「他/她」「哥哥/妹妹」等称谓会按视频里认出的主角性别自动填好（需 game-text-data 0.2.0+ 带称谓表的包，旧包里这些称谓会被删掉）。
- **玩家名与自定义名**：
  - 原神里的 `{NICKNAME}`、流浪者名字等占位在字幕稿里会写成 `` [`0:值] ``：值为匹配时从画面认出的名字，认不出则留空（`` [`1:] ``）。
  - 星铁里玩家给宠物、飞船、社团起的名字（`{TEXTJOIN#n}`）同样标成 `` [`0:值] ``：按画面原文认出对应候选并给出所选语种的名字，认不出时使用游戏的默认名（需 game-text-data 0.2.0+ 带 `textjoins_*` 表的包，旧包里会留空）。
  - 第 3 步会打印有哪些占位、各出现几处。想改名直接在 Aegisub 里查找替换 `` [`0:旧名] `` 即可（第 4 步自动消去标记）。**SRT 不会做这一步替换**，输出后请搜 `` [` `` 手动改（细节见[精确参考·改稿安全契约](../reference/script-ass-editing.md#agent-直接翻译--清理-scriptass-的安全契约)）。

### 5. 核对文本包完整性与指纹

读包时会自动校验文件哈希和内容契约版本，包损坏或版本差太远会直接报错。想核对手上的包是不是 game-text-data 正式发布的语料，可运行 `flowocr-gtdbundle starrail` 打印指纹核对，完整选项见[精确参考·游戏文本包完整性与指纹核对](../reference/cli-and-matching.md#游戏文本包完整性与指纹核对flowocr-gtdbundle)。

---

## Naninovel 剧本（如《魔法少女ノ魔女裁判》）

如果游戏使用 Naninovel 引擎，且手头有从游戏导出的本地化脚本目录（包含若干 `*.bytes`，每条是 `# key`、`; 日文原文`、译文），直接用内置匹配器 `naninovel`：

```powershell
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v --matcher naninovel --matcher-ctx game=mocai
flowocr-match out\v\v-tracks.json --matcher naninovel --ctx script=<剧本目录>\Scripts --out out\v\v-matched.json
flowocr-render out\v\v-matched.json --preset script --opt lang=cn
```

- 别的 Naninovel 游戏去掉 `--matcher-ctx game=mocai`；不校对时直接跑 `flowocr-render out\v\v-matched.json`，默认走推荐预设 `default --opt lang=cn`，一步出齐主轨叠加、全部组的叠加和中文 SRT `v-cn.srt`（按匹配记录整份拍平的 SRT 用 `--preset matched_srt --opt lang=cn`）。
- 覆盖主轨台词、选项、法庭辩论屏发言（自动按剧本倾斜角旋转）、Toast 与名牌；跳着玩、回放、分支都能接上。证物/人物档案说明与审判界面固定字不在剧本导出里，认不到。
- 自定义角色名文件（`--ctx names=`）、`merge_gap` 与分段匹配等选项见[精确参考·原文匹配精确规格](../reference/cli-and-matching.md#参数分工推断与优先级)。

---

## 控制画哪些内容（`show` / `hide`）

匹配器把画面上的元素分成了不同**显示组**（如台词、名牌、选项、界面文字、阅读面板、未译出原文等）：默认该画的可用 `--opt hide=<组>` 关掉，默认不画的可用 `--opt show=<组>` 打开，`--opt show=all` 全部打开（如 `default_all` / `dev` 预设）。

两个匹配器完整的显示组列表、填位（`fill`）开关与交互规则见[精确参考·完整显示组与填位](../reference/cli-and-matching.md#完整显示组show--hide与填位fill)。

## 同一句出现在多处

同一句台词常会在对话记录面板里再次出现，或同时出现在画面两处。导出 **SRT**（`matched_srt` / `default_srt`）默认过滤掉同刻别处和对话记录面板里的回显，保持一句一条；要全部保留加 `--opt echo=keep`。**叠加 ASS** 默认每一处都画译文。回显四形态的详细判定见[精确参考·回显形态与 SRT 过滤](../reference/cli-and-matching.md#回显形态与-srt-过滤)。

## 名牌与字色

只有正下方同时有一句已认上台词的名牌才会默认画出；队伍栏、好友列表、对话记录里的名字默认不画（需要时 `--opt show=stray_name`）。

- **短片段认不出名牌**：名牌需要同一个名字在片段里首末相隔 30 秒以上、配过 3 句以上不同台词才会认出，太短的片段（如 [RPG 示例](../examples/rpg-walkthrough.md)的 22 秒样片）不会自动换译名。
- **名牌颜色**：原神（名字金色、称号暗金）和星铁（米金）会照游戏原色画；原文字色对不上（如蓝底白字面板）会自动退回白字的 `PlainName` 样式。想统一换色直接在 Aegisub 里改 `Name` / `Title` / `PlainName` 样式即可。

## 译文分行、短片段版式与画面裁剪（`--viewport`）

叠加排版会尽量贴近目标语言版游戏的真实效果：能从录像量出自动折行宽度时按该宽度折行，写死换行的游戏照剧本换行；在 Aegisub 里手改换行后第 4 步完全照你的换行来。片段太短时会自动套用内置版式文件（原神、星铁、绝区零、《魔裁》）。

如果录像里游戏画面不占满全屏（主播布局 / 画中画 / 黑边），且自动推算失败，可以通过 `--viewport <左上角x,左上角y,宽,高>` 直接指定游戏画面的像素坐标（或者让 AI Agent 替你量坐标并拼命令，见[让 AI Agent 替你调用 FlowOCR](use-with-agent.md#4-自然语言生成---regions-局部识别配置或主播画中画---viewport)）。推荐建轨时写进去，以后重跑匹配会自动带上：

```powershell
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v --matcher gametext --matcher-ctx game=starrail --viewport 240,0,1440,810
```

`--viewport` 与 `--ctx layout=` 的精确用法见[精确参考·名牌判定门、版式文件与 `--viewport`](../reference/cli-and-matching.md#名牌判定门版式文件与---viewport)。

## 剧本里的样式与 Ruby

- **行内样式**：剧本自带的粗体、斜体、下划线、删除线和重点字色默认照搬进字幕稿和叠加 ASS（SRT 一律纯文本）。不要就加 `--opt style=off`。如果底板换成浅色、正文跟着变成深色字，浅色强调字可能不好认，在字幕稿里微调或关掉样式即可。
- **Ruby 注音**：正文上方的小字注释默认写成 `{ruby:岁月之泰坦}欧洛尼斯{/ruby}`，在 Aegisub 预览里不碍眼、改字时标记跟着走；不要哪一处直接删掉前后标记，全都不要加 `--opt ruby=off`。最终 ASS 会把它画在对应字上方（字号约正文一半，跟随打字机和淡入淡出；阅读面板、移动块与 SRT 不画）。
