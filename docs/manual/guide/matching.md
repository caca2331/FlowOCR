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

也可以通过命令行 `--gametext <文件或目录>` 或环境变量 `FLOWOCR_GAMETEXT` 临时指过去。解压放进去也认，但同一款游戏不要同时放两个不同版本（会报错；zip 和它自己解压出的目录并存不算两份）。换新包后只需重跑 `flowocr-gamescript` 和 `flowocr-match`，不需要重跑 OCR 和建轨。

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

然后用 Aegisub 校对保存 `out\v\v-cn-main.script.ass`，再跑第 4、5 步出特效和烧录（不校对也可以在上面的 `flowocr-render` 直接用 `--preset default --opt lang=cn` 一步出完字幕稿和叠加 ASS；只要 SRT 则用 `--preset matched_srt --opt lang=cn`）。

> **几个实用小细节**：
> - 观测文件名取到第一个 `-` 为止、去掉末尾的数字后正好是 `gi` / `hsr` / `zzz` 时（如 `gi2-0101.jsonl`、`hsr.jsonl`），`flowocr-gamescript` 可以省略 `--game`。
> - 命令里会出现三种 `键=值` 参数：建轨的 `--matcher-ctx` 记录游戏并自动传给匹配；匹配的 `--ctx` / `--opt` 交给匹配器（键名写错或写反会打 ⚠ 警告并列出合法键，但照样跑完，这个键不起作用）；`flowocr-render` / `flowocr-typeset` 的 `--opt` 分别控制预设和特效。
> - 建轨带 `--matcher gametext` 是让第 2 步按这款游戏的版式微调分轨参数（目前只有星铁有调整）：星铁已经按默认跑过第 2 步的，带上它再跑一次。

### 3. 英文译文、过场字幕与阅读面板

- **英文译文（`--opt lang=en`）**：只要文本包里含英文，叠加就会按对应游戏英文版的字宽与对齐方式自动排版、按空格折行（英文字宽量过原神、星铁、绝区零，对不上版式文件时按默认值画）。1.0.0 之前做的剧本和匹配产物没有英文（也读不了），重做的顺序见[常见问题](faq.md#提示-schema-版本不匹配如-不是-flowocr-gameref7-或-给的是-flowocr-matched7)。如果所选语种一条文本都没有，渲染会直接报错。
- **过场字幕（`cutscene` 组）**：默认开启。绝区零一直在包里；星铁需要 game-text-data 0.3.0 起打的、带 `cutscene_captions` 表的包（上游解包数据目前仅覆盖到 4.0.0，之后的预渲染过场暂未包含）；原神过场字幕暂不在包里。
- **阅读面板（书籍、信件、教程长文本）**：需要带 `readables` 表的包（原神 0.2.0+、星铁 0.2.1+，绝区零暂不支持；包里没有这张表会直接报错）。匹配时手动打开（要多读一遍观测文件）：
  ```powershell
  flowocr-match out\v\v-tracks.json --matcher gametext --ctx ref=out\v\v-ref.json --opt readables=1 --opt obs=out\v\v.jsonl --out out\v\v-matched.json
  ```
  渲染时阅读面板默认不画，加 `--opt show=panel`（或 `--preset default_all`）打开。面板滚动时边缘只露出一行的段落可能暂时不盖，避免认错。

### 4. 运行时才定的字（玩家名、性别称谓、宠物名）

- **主角性别称谓**：原神里「他/她」「哥哥/妹妹」等称谓会按视频里认出的主角性别自动填好（需 game-text-data 0.2.0+ 带称谓表的包，旧包里这些称谓会被删掉）。
- **玩家名与自定义名**：
  - 原神里的 `{NICKNAME}`、流浪者名字等占位在字幕稿里会写成 `` [`0:值] ``：值为匹配时从画面认出的名字，认不出则留空（`` [`1:] ``）。
  - 星铁里玩家给宠物、飞船、社团起的名字（`{TEXTJOIN#n}`）同样标成 `` [`0:值] ``：按画面原文认出对应候选并给出所选语种的名字，认不出时使用游戏的默认名（需 game-text-data 0.2.0+ 带 `textjoins_*` 表的包，旧包里会留空）。
  - 第 3 步会打印有哪些占位、各出现几处。想改名直接在 Aegisub 里查找替换 `` [`0:旧名] `` 即可；第 4 步出最终 ASS 时会自动去掉标记、空的连同多余标点一起删掉。SRT 不会做这一步替换，输出后请搜 `` [` `` 手动改一下。

### 5. 核对文本包完整性与指纹

- **契约版本对不上**：包里每张表带内容契约版本（由 game-text-data 定义）。契约主版本和本工具认得的不一样时，读包会报错并说明是哪张表；多半是两边版本差得太远，把 FlowOCR 和 game-text-data 都更新到最新、重新打包即可。
- **包是不是正式发布的那份**：读包时会自动校验文件哈希，包损坏会报错，但这只证明包和它自己的清单一致。剧本和匹配产物都记着包的指纹与 `rev`，换了新包后看指纹就知道一份字幕出自哪一版语料。想核对手上的包是不是 game-text-data 正式发布的语料，打印指纹再去 game-text-data 的 `releases/<游戏>/fingerprints.tsv` 找这一行（`rev` 形如 `1+0a1b2c3d` 的是本地打的包，不在表里）：

```powershell
flowocr-gtdbundle starrail              # 核完所有文件哈希后打印指纹
flowocr-gtdbundle starrail --field json # 查看指纹、rev 和上游版本等全部来源信息
```

---

## Naninovel 剧本（如《魔法少女ノ魔女裁判》）

如果游戏使用 Naninovel 引擎，且手头有从游戏导出的本地化脚本目录（包含若干 `*.bytes`，每条是 `# key`、`; 日文原文`、译文），直接用内置匹配器 `naninovel`：

```powershell
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v --matcher naninovel --matcher-ctx game=mocai
flowocr-match out\v\v-tracks.json --matcher naninovel --ctx script=<剧本目录>\Scripts --out out\v\v-matched.json
flowocr-render out\v\v-matched.json --preset script --opt lang=cn
```

- 别的 Naninovel 游戏不写 `--matcher-ctx game=mocai`（写它是为了让叠加套用《魔裁》内置的版式文件）。建轨时给的 `game` 记在轨道产物里，匹配时自动带上（匹配时给了 `--ctx game=` 以它为准）。
- 只要 SRT 时直接跑 `flowocr-render out\v\v-matched.json`（不给 `--preset` 默认走它推荐的 `matched_srt --opt lang=cn`）。
- 台词按主轨（字幕带）匹配，剧本按文件顺序走，跳着玩、回放、分支都能接上。
- 选项、法庭辩论屏的发言、Toast 不在字幕带里，另在画面其他位置的文字里找：只认这段录像播到了的剧本文件里的行，辩论屏的发言按行拆开读到大半就算。辩论屏的发言照剧本的倾斜角整块转（字幕稿里是 `\org` + `\frz`，在 Aegisub 里改角度或删掉即可）。
- 名牌（正文框上方单独的大字）按角色名表认，OCR 读错一个字也认；名牌在屏时要有认上的、正是这个人说的台词，图鉴里的角色名不会被当成名牌。
- 证物、人物档案的说明文字和审判界面上的固定字（如「審問開始」）不在剧本导出里，认不到。
- 说话人中文名默认从剧本目录上一级的 `CharacterNames.bytes` 读取，放在别处时加 `--ctx names=<文件>`。
- 常用匹配选项：`--opt merge_gap=<秒>` 控制同一句隔多久再显才拆成两条（默认 2 秒）；`--opt start=<秒> --opt end=<秒>` 只匹配其中一段。

---

## 控制画哪些内容（`show` / `hide`）

匹配器把画面上的元素分成了不同**显示组**，分三种档位：`always`（必画，关不掉）、`on`（默认画，用 `--opt hide=<组>` 关）、`off`（默认不画，用 `--opt show=<组>` 开）。

| 匹配器 | 默认画（`always` / `on`） | 默认不画（`off`） |
| --- | --- | --- |
| `gametext` | `dialogue`（台词，必画）、`name`（名牌与称号）、`choice`（选项）、`offband`（带外台词/居中旁白）、`cutscene`（过场字幕）、`narration`（黑屏旁白）、`special`（横幅、战斗喊话与提示） | `ui`（界面文字）、`elsewhere`（别处重现的台词，如对话记录）、`stray_name`（未挂在台词上的名字）、`panel`（阅读面板）、`unmatched`（未译出原文）、`unfed`（未送去匹配的区域） |
| `naninovel` | `dialogue`（台词，必画）、`name`（名牌）、`choice`（选项）、`debate`（法庭辩论屏的发言）、`toast`（Toast 提示）、`unmatched` | `stray_name`、`unfed` |

- 多个组用逗号隔开，如 `--opt show=ui,unmatched`；同一个组不能既 show 又 hide，写错组名会报错并列出这份产物支持的所有组。
- `--opt show=all` 打开全部组和填位（`default_all` / `dev` 预设就是如此），之后照样可以配 `hide` 关掉某几组；不支持 `hide=all`。
- **填位（`fill`）**：指匹配器推断这里该有一句、但 OCR 没读到的认领（如漏读的选项），默认开启。它不是组，是认领上的标记：填位的选项仍属于 `choice` 组，`hide=choice` 连它一起关；`--opt hide=fill` 只关填位。
- **`unmatched` 与 `unfed`**：打开时会把未译出或未送匹配的原文画出来；阅读面板开启时，被面板盖住时段里的这两组不会重画。
- **`special` 组**：在字幕稿里用单独的 `Special` 样式，方便在 Aegisub 里整批调位置或删掉；SRT 预设一律不出这一组。

## 同一句出现在多处

同一句台词常会在对话记录面板里再次出现，或同时出现在画面两处。匹配产物一般把最早那次出现标为「主」（游戏文本包匹配器认得出的对话记录面板不当「主」；认不出的对话记录比正文先出现时，「主」会落在对话记录那一次），其余标为回显形态：
- `same_time`：同一时刻别处的同一句；
- `log`：对话记录面板里的旧台词；
- `replay`：同一位置隔一阵再次出现（剧情回放、选错重来）；
- `other`：其余情形。

导出 **SRT**（`matched_srt` / `default_srt`）默认过滤掉 `same_time` 和 `log`，保持一句一条；要全部保留加 `--opt echo=keep`。**叠加 ASS** 默认每一处都画译文，同一句在画面上换位置时会按位置分段画。

## 名牌与字色

只有正下方同时有一句已认上台词的名牌，才算 `name` 组并默认画出；队伍栏、好友列表、角色头顶、对话记录面板里那些长得像名牌的字归 `stray_name`，默认不画（需要时 `--opt show=stray_name`）。台词没认上时，它上面的名牌也跟着不画。

- **短片段认不出名牌**：名牌是从「反复出现在台词上方的短行」里认的——同一个名字要在片段里首末相隔 30 秒以上、配过 3 句以上不同的台词。片段太短或这个角色只说了一两句时，名字没被认成名牌，不会换成译名，按没认上的原文处理（Naninovel 默认画识别原文）。[RPG 示例](../examples/rpg-walkthrough.md)的 22 秒样片就是这种情况。
- **名牌颜色**：原神（名字金色、称号暗金）和星铁（米金）会照游戏原色画；匹配时会抽查源视频，如果原文字色对不上（如蓝底白字面板），会自动改用白字的 `PlainName` 样式。字色按种量（同一个名字在画面同一处算一种，抽几帧），偶尔量错，那一种名牌整批画成白字。找不到源视频时统一退回白字。想统一换色，直接在 Aegisub 里改 `Name` / `Title` / `PlainName` 样式即可。
- **译名来源**：先查剧本说话人，查不到再查游戏短名词表，读错半截时还会结合下方台词或本场已译出的名牌容错推断。这几种来源偶尔会认错（任务目标、称号这类字也可能查到译名），匹配产物里名牌条目的 `name_src` 记着是哪一种。证据不够时不认、该名牌没有译文：此时 Naninovel 默认画识别原文，游戏文本包默认不画（加 `--opt show=unmatched` 才画）。

## 译文分行、短片段版式与画面裁剪（`--viewport`）

叠加排版会尽量贴近目标语言版游戏的真实效果：
- **折行与字号**：能从录像里量出自动折行宽度的（如原神、星铁、绝区零主对话框），译文超过该宽度才折行；写死换行的游戏则照剧本换行。字号尽量跟原文一致，译文偏宽时先顺着对齐方向往外扩到对话框边界，再宽才整体缩小。在 Aegisub 里手改了换行后，第 4 步会完全照你的换行来。
- **短片段版式文件**：片段太短、攒不够样本量对话框宽度时，匹配器会自动套用随包附带的版式文件（已内置原神、星铁、绝区零、《魔裁》）。不用时加 `--ctx layout=none`，换自己的文件用 `--ctx layout=<文件>`（从整场匹配产物导出自己的版式文件需从源码安装，使用 `dev_tools/layout_export.py`）。
- **游戏画面不占满录像（主播布局 / 画中画 / 黑边）**：匹配时会自动推算游戏画面在录像里的位置并打印在日志的「游戏画面」一行。如果对话框太少导致推错或推不出，可以直接给游戏画面的**像素坐标**（`左上角x,左上角y,宽,高`）：
  ```powershell
  # 建轨时记进去（推荐，以后重跑匹配自动带上）
  flowocr-tracks out\v\v.jsonl --outdir out\v --tag v --matcher gametext --matcher-ctx game=starrail --viewport 240,0,1440,810

  # 轨道已建好、不想重建时在匹配时临时给
  flowocr-match out\v\v-tracks.json --matcher gametext --ctx ref=out\v\v-ref.json --ctx viewport=240,0,1440,810 --out out\v\v-matched.json
  ```
  两边都给了时以匹配时的为准。

## 剧本里的样式与 Ruby

- **行内样式**：剧本自带的粗体、斜体、下划线、删除线和重点字色默认照搬进字幕稿和叠加 ASS（SRT 一律纯文本）。不要就加 `--opt style=off`。如果底板换成浅色、正文跟着变成深色字，浅色强调字可能不好认，在字幕稿里微调或关掉样式即可。
- **Ruby 注音**：正文上方的小字注释默认写成 `{ruby:岁月之泰坦}欧洛尼斯{/ruby}`。因为花括号里没有 `\`，在 Aegisub 预览里不碍眼、改字时标记跟着走；不要哪一处直接删掉前后标记，全都不要加 `--opt ruby=off`。最终 ASS 会把它画在对应字上方（字号约正文一半，跟随打字机和淡入淡出）；阅读面板和移动块不画，SRT 不带。
