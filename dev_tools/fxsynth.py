"""合成样例生成器：造一批带已知文字效果的视频 + 精确到帧的真值，量 flowocr 认这些效果的准确度（text-fx 计划的"合成样例与尺"）。

    python dev_tools/pyrun.py dev_tools/fxsynth.py build fx-dev [--out DIR] [--only CLIP_ID ...] [--no-video]
    python dev_tools/pyrun.py dev_tools/fxsynth.py build fx-holdout
    python dev_tools/pyrun.py dev_tools/fxsynth.py selfcheck <DIR> [--only CLIP_ID ...]
    python dev_tools/pyrun.py dev_tools/fxsynth.py list fx-dev        # 各段的 id、时长、主题、效果参数、分辨率、fps、退化、底图

**产出**：`<数据根>/data/synth/<集名>/` 下每段三个文件：`<id>.mp4`（h264、yuv420p、无音轨）、`<id>.ass`（生成它的 ASS，原样留着）、
`<id>.truth.json`（真值）。调试中间产物（字体副本、底图静帧、量框的单行 ASS、selfcheck 的单行 ASS）在 `<数据根>/tmp/fxsynth/`。
同一个集名重跑，ASS 和真值逐字节相同（`--no-video` 只出这两样）；视频受编码器影响，不保证逐字节。

**两个集**：`fx-dev`（24 段 × 30 s，调参用）、`fx-holdout`（12 段 × 30 s，只验不调）。种子、底图静帧、句子都不同：
句库（写在本文件里，日 / 中 / 英各几十句，非真实台词）按句子的 sha256 分成两半，两个集各用一半，所以 holdout 的句子不会在 dev 里出现。
每段只考一个主题（typewriter / fade / translate / danmaku / marquee / ticker / vscroll / path / negative / combo；横滚和 ticker 各多几段）；
约三分之一的段 CRF 28–32、其中一部分再加 3 帧居中的 `tmix` 运动模糊，其余 CRF 18；1080p / 720p、30 / 60 fps 都有。
真值按干净渲染算：加了 `tmix` 的段，视频里首字出现早约 1 帧、完全消失晚约 1 帧（真值的 `degrade.blur` 记着，读这几段的误差时扣掉）。
底图是真实画面（`still` / `pan`）的段另出一份 `<段>.bg.mp4`：同样的底图、条带、退化，不带字（真值 `background.video`），
评测拿它上面读出的字当底图自带的字。横滚：每个集按主题排出的最后一段横滚，最后一个句间空大于屏宽（屏上空过一段）；另加的横滚段
每隔一个句间空就有一个大于屏宽的，另加的 ticker 每隔 1 条空一段比条带宽的。

**画字**一律用 libass（ffmpeg 的 `subtitles` 滤镜，`fontsdir` 指向 `tmp/fxsynth/fonts/`，里面是从 `C:/Windows/Fonts` 拷来的四款字体），
`PlayResX/Y` 等于视频分辨率，锚点一律 `\\an7`。逐字出现是每字一段 `{\\alpha&HFF&\\t(t,t+1,\\alpha&H00&)}`，淡入淡出 `\\fad`，运动 `\\move`；
变速 / 折线 / 走走停停是同一行的几条首尾相接的 Dialogue（前一条的 End = 后一条的 Start，前一条 `\\move` 的终点 = 后一条的起点）。
每条 Dialogue 的 Name 字段写它所属真值行的 `id`；条带 / 面板的底色用 ffmpeg 的 `drawbox` 画在底图上，不占 ASS 行。

**时刻**：ASS 时刻都是 10 ms 的整数倍，而且**不落在任何帧时刻上**（30 fps 避开 100 ms 的整数倍，60 fps 避开 50 ms 的）。
原因：`subtitles` 滤镜给 libass 的时刻是 `int(pts × (1/fps) × 1000)` 毫秒，帧时刻正好是整毫秒时浮点截断会少 1 ms（如 30 fps 第 111 帧
算成 3699 ms），落在帧上的端点就会按"n/fps"和按渲染器各差一帧。避开之后两种算法给的可见帧完全一致：第 n 帧可见 ⇔ Start ≤ n/fps < End。
真值按渲染器的算法逐帧模拟（`\\move` 的插值、`\\fad` 的取整、`\\t` 的 1 ms 过渡都照 libass 的公式）。

**真值**（`schema: fxsynth/1`，评测按它读）——框一律 `[x0, y0, x1, y1]`，右、下边不含（宽 = x1 − x0），像素坐标：
- `keyframes_us` / `keyframes_frame`：四个关键帧都是"那个状态的第一帧"。`first` 首字第一次有墨迹（在可视范围内）；`full` 第一次所有字都出现、
  完全不透明、整句墨迹框都在可视范围内；`last_full` 是 `full` 之后第一帧不再满足它（开始淡出、开始离开可视范围，先到的那个）；
  `gone` 是最后一帧有墨迹的下一帧。比可视范围还宽的字（横滚、长 ticker）从来不完整显示，`full` / `last_full` 是 null。`_us = round(帧 / fps × 1e6)`。
- `motion_keyframes_us`（另给同结构的 `motion_keyframes_frame`）：`enter_screen` 只在这一行从可视范围外进来时给，是第一帧有墨迹进入可视范围
  （`clip_rect`，没有就 `content_rect`）；`exit_screen` 只在它离开到可视范围外时给，是墨迹全部离开后的第一帧。所以"首字 / 末字"按
  "最先进来的墨迹 / 最后离开的墨迹"解，方向不限于从右往左。`starts` / `stops` 是静止段→运动段 / 运动段→静止段交界后的第一帧，
  `corners` 是两段运动方向差 >15° 的交界后的第一帧（只是变速不算拐弯）；只列这一行看得见时的交界。静止的字全是 null / 空。
- `track`：整句（不论字是否已出现、是否在可视范围内）的墨迹外接框，含描边阴影，在每条 Dialogue 的起止各一个点（静止的字只有首尾两点），
  其间线性。框是**量出来的**：把这一行单独在纯黑底上、白字白边白影真渲一次，取墨迹（灰度 > 0）的外接框相对锚点的偏移，再按 `\\pos` / `\\move` 平移。
  libass 按截断的毫秒插值，所以快速移动的字比线性插值落后至多 0.67 ms × 速度；平移速度封顶 1500 px/s（误差 ≤ 1 px）。
- `enter` / `exit`：`kind` 是 instant / typewriter / fade；逐字的 `ms` 是首字到末字、`per_char_ms` 是每字间隔；从屏外滑进来的算 instant（运动在 `motion`）。
- `group`：反例里同一位置接连换句的一组共用一个值（`same-position-A`…），其余 null。底图自带的字不在 `lines` 里，`background.source` 记来源。

**字体**：Noto Sans JP / SC 是可变字体，libass 只取得到默认实例 Thin，所以这两款在样式里开了 Bold（libass 的合成加粗，出来约 Light）；
Yu Gothic 用 `Yu Gothic Medium`（YuGothM.ttc）、Meiryo 用常规体。中文只用 Noto Sans SC。量框时检查 libass 的 fontselect，
选到别的字体（缺字回退）就报错退出。

**selfcheck**：每段每一行单独渲（只这一行、纯黑底、白字白边白影、灰度），只渲需要的帧（ffmpeg `select`），逐项核：
- 关键帧：在真值帧前后 ±2 帧里找像素上的状态切换（有无墨迹；完整显示——静止时与参照帧逐像素相同；在动时墨迹不碰可视范围的边、
  墨迹总量不低于全显时的 98%（缺一个字差得远多于此），不透明按 Dialogue 的 `\\fad` 算——所以在动的淡入淡出行的全字出现
  不由像素独立核验，只靠静止的淡入淡出行逐像素核过同一个 `fade_alpha`），离真值超过 1 帧或找不到就报；
- 运动关键帧：墨迹质心逐帧的位移——起动 = 位移由 0 变非 0、停下 = 之后位移为 0、拐弯 = 位移方向由更像前一段变成更像后一段，±1 帧；
- `track`：均匀抽约 12 帧加全部关键帧，只比完全不透明（按 Dialogue 的 `\\fad` 算）、字已打全的帧；没截断的帧比四条边，被可视范围截断的帧只比没被截的那条边，差 ≤ 2 px；
- 分段交界：交界前后三帧都有墨迹、框对得上 `track`、墨迹总量在全显时的 ±10% 内（不缺帧、不叠两份），同一行的 Dialogue 不重叠；
- ASS 的每条 Dialogue 的 Name 都是某个真值 id，每个真值 id 至少有一条 Dialogue。
任何一项不过就列出段、行、哪一项、差多少，退出码 1。只用 CPU。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # 用这份 checkout 的 flowocr
from flowocr import priority  # noqa: E402
from flowocr.paths import data_root  # noqa: E402

SCHEMA = "fxsynth/1"
ROOT = data_root()
TMP = ROOT / "tmp" / "fxsynth"
FONTS_DIR = TMP / "fonts"
CLIPS_DIR = ROOT / "tmp" / "clips"
SYS_FONTS = Path("C:/Windows/Fonts")
CLIP_MS = 30_000
SPEED_CAP = 1500          # px/s：平移速度上限（libass 按截断的毫秒插值，见模块说明）

FONTS = {   # ASS 里的字体名 → (文件, libass 应选中的 PostScript 名, 样式里开 Bold)
    "Noto Sans JP": ("NotoSansJP-VF.ttf", "NotoSansJP-Thin", True),
    "Noto Sans SC": ("NotoSansSC-VF.ttf", "NotoSansSC-Thin", True),
    "Yu Gothic Medium": ("YuGothM.ttc", "YuGothic-Medium", False),
    "Meiryo": ("meiryo.ttc", "Meiryo", False),
}
FONTS_BY_LANG = {"zh": ["Noto Sans SC"], "ja": ["Noto Sans JP", "Yu Gothic Medium", "Meiryo"], "en": list(FONTS)}
COLOURS = ["&H00FFFFFF", "&H00FFFFFF", "&H0080F0FF", "&H00FFF0C0"]   # 白、白、淡黄、淡青（ASS 是 AABBGGRR）

STILLS = {   # 底图静帧：素材（数据根 tmp/clips/ 下，只读）、时刻、crop=w:h:x:y（挑的是几乎没有字的区域）
    "gamesub-a": ("zh-gamesub.mp4", 10.0, (820, 430, 180, 70)),
    "gamesub-b": ("zh-gamesub.mp4", 25.0, (820, 430, 180, 70)),
    "dialogue-a": ("ja-dialogue.mp4", 30.0, (1380, 1080, 0, 0)),
    "title-a": ("ja-title.mp4", 20.0, (1300, 640, 0, 0)),
}
SOLIDS = ["0x1b2633", "0x2d1f2f", "0x12301f", "0x3a3a3a", "0x0f1a40", "0x4a3b2a"]
GRADIENTS = [("0x0f2027", "0x2c5364"), ("0x232526", "0x5a5d60"), ("0x1f1c2c", "0x6d6888"),
             ("0x3a1c71", "0x8d4a55"), ("0x134e5e", "0x4f7d58")]

SETS = {
    "fx-dev": {"seed": 20261207, "half": 0, "per_theme": 2, "stills": ["gamesub-a", "title-a"],
               "extra": ["marquee-3", "marquee-4", "ticker-3", "ticker-4"]},
    "fx-holdout": {"seed": 77017, "half": 1, "per_theme": 1, "stills": ["gamesub-b", "dialogue-a"],
                   "extra": ["marquee-2", "ticker-2"]},
}
THEMES = ("typewriter", "fade", "translate", "danmaku", "marquee", "ticker", "vscroll", "path", "negative", "combo")
STATIC_THEMES = {"typewriter", "fade", "negative"}     # 只有这几个主题的段用平移底图（底图在动、字不动）

# ---------------------------------------------------------------- 句库（自拟，非任何作品的台词）

SENTENCES = {
    "ja": [
        "今日は少し寒いね", "駅前の本屋が閉まってしまった", "明日の朝は早いから先に寝るよ", "その鍵、どこで見つけたの？",
        "窓の外で雪が降り始めた", "約束の時間まであと五分しかない", "地図によると、この先に古い橋があるらしい", "お腹すいた",
        "次の角を右に曲がってください", "あの店のパンは昼前に売り切れるんだって", "忘れ物はない？", "海の向こうに小さな島が見える",
        "電車が遅れているみたいだから、少し待とう", "この手紙を彼女に渡してほしい", "夜になると星がよく見える場所なんだ",
        "ありがとう、助かったよ", "雨が止んだら散歩に行こう", "昔はこの辺りに大きな池があったそうだ", "準備ができたら声をかけて",
        "思ったより道が混んでいる", "先週借りた傘、まだ返してなかったね", "灯台の明かりが三回点滅した", "もう一度だけ確かめさせて",
        "山の上の神社まで歩いて二時間かかる", "冷蔵庫に昨日のカレーが残っている", "静かに、誰か来る",
        "子どもの頃、この坂道を自転車で下るのが好きだった", "時計の針が止まっている", "そろそろ出発しようか",
        "図書館は月曜日が休みです", "このスープ、ちょっと塩が足りないかも", "風が強くなってきたから窓を閉めて",
        "遠くで汽笛が鳴っている", "新しい靴はまだ足になじまない", "二階の部屋から変な音が聞こえた", "よく眠れた？",
        "花屋の前で待ち合わせしよう", "川沿いの道は桜がきれいだった", "財布を家に置いてきてしまった",
        "次の休みは温泉に行きたいな", "今のうちに洗濯物を取り込んでおこう", "あとで電話するね",
        "すごい", "かわいい", "ここ好き", "初見です", "おつかれさま", "なつかしい", "また明日",
        "この道をまっすぐ行くと港に出る", "朝ごはんはもう食べた？", "猫が屋根の上で寝ている",
    ],
    "zh": [
        "今天的风有点大", "楼下的面包店换了新招牌", "我们明天早上七点出发", "你把钥匙放在哪里了？", "窗外开始下雪了",
        "离约定的时间只剩五分钟", "地图上说前面有一座旧桥", "我饿了", "下一个路口请向右转", "听说那家店的包子中午之前就卖完了",
        "东西都带齐了吗？", "海的那一边能看到一个小岛", "火车好像晚点了，我们再等一会儿", "请把这封信交给她",
        "到了晚上，这里能看见很多星星", "谢谢你，帮了大忙", "等雨停了我们去散步吧", "听说以前这附近有一片很大的湖",
        "准备好了就叫我一声", "路上比想象中堵", "上周借你的伞还没还呢", "灯塔的灯闪了三下", "让我再确认一遍",
        "走到山顶的寺庙要两个小时", "冰箱里还剩一点昨天的汤", "嘘，有人来了", "小时候我最喜欢骑车冲下这条坡道",
        "墙上的钟停了", "差不多该走了", "图书馆周一闭馆", "这碗汤好像有点淡", "风越来越大，把窗户关上吧", "远处传来汽笛声",
        "新鞋子穿着还有点磨脚", "楼上的房间传来奇怪的声音", "昨晚睡得好吗？", "我们在花店门口见面吧", "河边那条路的樱花开得正好",
        "我把钱包落在家里了", "下次放假想去泡温泉", "趁现在把晒的衣服收进来", "晚点给你打电话",
        "来了来了", "好看", "这里好美", "第一次来", "辛苦了", "好怀念啊", "明天见",
        "沿着这条路一直走就能到码头", "早饭吃了吗？", "猫在屋顶上睡觉",
    ],
    "en": [
        "It's a little cold today.", "The bookshop by the station has closed.", "We leave at seven tomorrow morning.",
        "Where did you find that key?", "It started snowing outside.", "Only five minutes left until we meet.",
        "According to the map, there's an old bridge ahead.", "I'm hungry.", "Please turn right at the next corner.",
        "They say the bakery sells out before noon.", "Did you forget anything?", "You can see a small island across the sea.",
        "The train seems to be late, so let's wait a bit.", "Please give this letter to her.",
        "At night you can see so many stars from here.", "Thanks, that really helped.", "Let's go for a walk when the rain stops.",
        "There used to be a big pond around here.", "Call me when you're ready.", "The roads are busier than I expected.",
        "I still haven't returned the umbrella you lent me.", "The lighthouse blinked three times.", "Let me check one more time.",
        "It takes two hours to walk up to the shrine.", "There's some soup left from yesterday.", "Quiet, someone's coming.",
        "As a kid I loved riding my bike down this hill.", "The clock on the wall has stopped.", "We should get going.",
        "The library is closed on Mondays.", "This soup needs a pinch more salt.", "The wind is picking up, close the window.",
        "A ship's horn sounded in the distance.", "My new shoes still pinch a little.", "I heard a strange noise from upstairs.",
        "Did you sleep well?", "Let's meet in front of the flower shop.", "The cherry trees along the river were beautiful.",
        "I left my wallet at home.", "Next holiday I want to visit a hot spring.", "Let's bring the laundry in while we can.",
        "I'll call you later.", "So cool", "Love this part", "First time here", "Good job", "This brings back memories", "Wow",
        "See you tomorrow", "Follow this road and you'll reach the harbor.", "Have you had breakfast?", "A cat is sleeping on the roof.",
    ],
}
CHAINS = {   # 反例：前一句的结尾和后一句的开头有相同的词
    "ja": [
        ["明日は海に行こう", "海に行くなら日焼け止めが必要だね", "必要なものはもう買ってあるよ"],
        ["その本は田中さんに貸した", "田中さんは週末に返すって", "返すって言ってたけど、まだ来ない"],
        ["まず駅で切符を買おう", "切符を買う列がすごく長い", "長い列は改札の外まで続いていた"],
        ["部屋の明かりがついている", "ついているのは彼女の部屋だ", "部屋には誰もいないみたい"],
        ["公園に傘を忘れてきた", "忘れてきた傘はベンチの上にあった", "ベンチの上には名前が書いてあった"],
        ["夕飯はラーメンにしよう", "ラーメンなら駅の裏の店がいい", "いい店はいつも混んでいる"],
    ],
    "zh": [
        ["我们明天去海边", "海边的风可能很冷", "很冷的话就多穿一件"],
        ["这本书我借给了小林", "小林说周末还我", "还我之前别弄丢就行"],
        ["先去车站买票", "买票的人排了很长的队", "队伍一直排到门外"],
        ["晚饭想吃面条", "面条要不要加辣", "加辣的话再配一碗汤"],
        ["灯一直亮着", "亮着的那扇窗是她的房间", "房间里好像没有人"],
        ["他把伞忘在了公园", "公园的长椅上还放着那把伞", "伞上写着他的名字"],
    ],
    "en": [
        ["Let's go to the beach tomorrow.", "Tomorrow the beach will be windy.", "Windy days are perfect for kites."],
        ["I lent the book to Sam.", "Sam said he'd return it on Sunday.", "Sunday is when the library opens late."],
        ["First we need to buy tickets.", "Tickets are sold at the end of the hall.", "Hall lights flickered as we waited."],
        ["The light upstairs is still on.", "On the desk lies an open letter.", "Letter by letter, she read it again."],
        ["He left his umbrella in the park.", "Park benches were still wet from the rain.", "Rain kept falling all evening."],
        ["Dinner tonight is noodles.", "Noodles from the shop behind the station?", "Station food is always the best."],
    ],
}


def half_of(s: str) -> int:
    return hashlib.sha256(s.encode("utf-8")).digest()[0] & 1


def units(text: str) -> float:
    """宽度估计（字号的倍数），挑句子用；真正的宽度靠量。"""
    u = 0.0
    for c in text:
        o = ord(c)
        u += 1.0 if o >= 0x2E80 else 0.3 if c == " " else 0.62 if c.isupper() else 0.52
    return u


class Library:
    def __init__(self, half: int):
        self.pool = {k: [s for s in v if half_of(s) == half] for k, v in SENTENCES.items()}
        self.chains = {k: [c for c in v if half_of(c[0]) == half] for k, v in CHAINS.items()}

    def pick(self, rng: random.Random, lang: str, umin: float, umax: float, recent: list[str]) -> str:
        pool = self.pool[lang]
        cand = [s for s in pool if umin <= units(s) <= umax and s not in recent]
        if not cand:    # 区间里的都用过了：取最久没用的那几句
            inr = [s for s in pool if umin <= units(s) <= umax]
            cand = sorted(inr, key=lambda s: recent.index(s) if s in recent else -1)[:2]
        if not cand:    # 放宽到离区间最近的
            cand = sorted(pool, key=lambda s: min(abs(units(s) - umin), abs(units(s) - umax)))[:3]
        s = rng.choice(cand)
        if s in recent:
            recent.remove(s)
        recent.append(s)
        del recent[:-20]   # 同一段里最近 20 句不重复（句子不够时取最久没用的），免得同屏两行同文
        return s



# ---------------------------------------------------------------- 渲染器的时刻与插值（照 libass / vf_subtitles）

def render_ms(n: int, fps: int) -> int:
    """vf_subtitles：`double time_ms = pts * av_q2d(tb) * 1000`，传给 ass_render_frame 的 long long（截断）。"""
    return int(n * (1.0 / fps) * 1000)


def first_frame(ms: int, fps: int) -> int:
    """render_ms(n) >= ms 的最小 n。"""
    n = max(0, ms * fps // 1000 - 1)
    while render_ms(n, fps) < ms:
        n += 1
    while n > 0 and render_ms(n - 1, fps) >= ms:
        n -= 1
    return n


def frame_us(n: int, fps: int) -> int:
    return (2 * n * 1_000_000 + fps) // (2 * fps)


def fade_alpha(now: int, dur: int, fad: tuple[int, int]) -> int:
    """libass `\\fad(in,out)`：interpolate_alpha(now, 0, in, dur-out, dur, 255, 0, 255)，结果截断成 int。"""
    fi, fo = fad
    if not fi and not fo:
        return 0
    t1, t2, t3, t4 = 0, fi, dur - fo, dur
    if now < t1:
        return 255
    if now < t2:
        cf = (now - t1) / (t2 - t1)
        return int(255 * (1 - cf))
    if now < t3:
        return 0
    if now < t4:
        cf = (now - t3) / (t4 - t3)
        return int(255 * cf)
    return 255


def ass_time(ms: int) -> str:
    cs = ms // 10
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def parse_ass_time(s: str) -> int:
    h, m, rest = s.split(":")
    sec, cs = rest.split(".")
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * 1000 + int(cs) * 10


def fonts_filter_arg() -> str:
    return FONTS_DIR.as_posix().replace(":", "\\:")


def sub_filter(name: str) -> str:
    return f"subtitles={name}:fontsdir='{fonts_filter_arg()}'"


def ensure_fonts() -> None:
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    for fname, _, _ in FONTS.values():
        src, dst = SYS_FONTS / fname, FONTS_DIR / fname
        if not src.exists():
            raise SystemExit(f"缺字体 {src}")
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            shutil.copyfile(src, dst)


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f"命令失败：{' '.join(cmd[:12])} …\n{p.stderr.decode(errors='replace')[-800:]}")
    return p


# ---------------------------------------------------------------- 数据结构

@dataclass(frozen=True)
class Style:
    font: str
    size: int
    border: int
    shadow: int
    colour: str

    @property
    def bold(self) -> bool:
        return FONTS[self.font][2]


STYLE_FORMAT = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
                "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
                "MarginV, Encoding")
EVENT_FORMAT = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
WHITE = "&H00FFFFFF"


def style_line(name: str, st: Style, white: bool = False) -> str:
    p, o, b = (WHITE, WHITE, WHITE) if white else (st.colour, "&H00000000", "&H80000000")
    return (f"Style: {name},{st.font},{st.size},{p},&H000000FF,{o},{b},{-1 if st.bold else 0},0,0,0,100,100,0,0,1,"
            f"{st.border},{st.shadow},7,0,0,0,1")


def ass_doc(W: int, H: int, styles: list[str], events: list[str], comment: str = "") -> str:
    head = ["[Script Info]"] + ([f"; {comment}"] if comment else []) + [
        "ScriptType: v4.00+", "WrapStyle: 2", "ScaledBorderAndShadow: yes", f"PlayResX: {W}", f"PlayResY: {H}", "",
        "[V4+ Styles]", STYLE_FORMAT, *styles, "", "[Events]", EVENT_FORMAT]
    return "\n".join(head + events) + "\n"


@dataclass
class Meas:
    """单独真渲量出的墨迹外接框（相对 `\\an7` 锚点，右下不含）和墨迹掩码的积分图。"""
    dx0: int
    dy0: int
    dx1: int
    dy1: int
    integ: np.ndarray

    @property
    def w(self) -> int:
        return self.dx1 - self.dx0

    @property
    def h(self) -> int:
        return self.dy1 - self.dy0

    def ink_in(self, x: float, y: float, rect) -> bool:
        ox, oy = math.floor(x + 0.5) + self.dx0, math.floor(y + 0.5) + self.dy0
        h, w = self.integ.shape[0] - 1, self.integ.shape[1] - 1
        cx0, cx1 = max(rect[0] - ox, 0), min(rect[2] - ox, w)
        cy0, cy1 = max(rect[1] - oy, 0), min(rect[3] - oy, h)
        if cx0 >= cx1 or cy0 >= cy1:
            return False
        I = self.integ
        return int(I[cy1, cx1] - I[cy0, cx1] - I[cy1, cx0] + I[cy0, cx0]) > 0


@dataclass
class Seg:
    t0: int
    t1: int
    p0: tuple[int, int]
    p1: tuple[int, int]
    fad: tuple[int, int] = (0, 0)

    @property
    def moving(self) -> bool:
        return self.p0 != self.p1

    def pos(self, rm: int) -> tuple[float, float]:
        """libass `\\move(x1,y1,x2,y2)`（不带时刻 = 整条事件）：k = (now−Start)/Duration。"""
        if not self.moving:
            return float(self.p0[0]), float(self.p0[1])
        dt, T = rm - self.t0, self.t1 - self.t0
        k = 0.0 if dt < 0 else 1.0 if dt >= T else dt / T
        return k * (self.p1[0] - self.p0[0]) + self.p0[0], k * (self.p1[1] - self.p0[1]) + self.p0[1]


@dataclass
class Line:
    lid: str
    text: str
    lang: str
    style: Style
    meas: Meas
    segs: list[Seg]
    motion: str
    typed: list[int] | None = None
    per_char: int | None = None
    clip: tuple[int, int, int, int] | None = None
    group: str | None = None


def body(text: str, rel: list[int] | None = None, blocks: bool = False) -> str:
    if set(text) & set("{}\\"):
        raise ValueError(f"句子里不能有 ASS 控制字符：{text}")
    if rel is not None:
        return "".join(f"{{\\alpha&HFF&\\t({t},{t + 1},\\alpha&H00&)}}{c}" for c, t in zip(text, rel))
    if blocks:   # 逐字的行打完之后的样子：同样的标签分块（排版和逐字时一致），全部不透明
        return "".join(f"{{\\alpha&H00&}}{c}" for c in text)
    return text


# ---------------------------------------------------------------- 段配置

@dataclass
class ClipCfg:
    set: str
    cid: str
    theme: str
    seed: int
    half: int
    W: int
    H: int
    fps: int
    crf: int = 18
    blur: int = 0
    bg: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)

    @property
    def frames(self) -> int:
        return CLIP_MS * self.fps // 1000


def seed_of(*parts) -> int:
    return int.from_bytes(hashlib.sha256("/".join(map(str, parts)).encode()).digest()[:4], "big")


ALL_MOVES = [   # (方向, 每 0.5 s 挪框宽的倍数, 形式)
    ("L", 0.2, "inner"), ("R", 0.2, "in"), ("U", 0.2, "out"), ("DR", 0.2, "inner"),
    ("L", 0.5, "in"), ("D", 0.5, "cross"), ("UL", 0.5, "out"), ("R", 0.5, "inner"),
    ("R", 1, "cross"), ("U", 1, "cross"), ("DL", 1, "in"), ("L", 1, "out"),
    ("L", 2, "cross"), ("UR", 2, "cross"), ("D", 2, "in"),
    ("R", 3, "cross"), ("L", 3, "cross"), ("U", 3, "out"),
]
DIRS = {"L": (-1, 0), "R": (1, 0), "U": (0, -1), "D": (0, 1),
        "UL": (-1, -0.6), "UR": (1, -0.6), "DL": (-1, 0.6), "DR": (1, 0.6)}


def theme_params(theme: str, rng: random.Random, W: int, H: int, fps: int) -> dict:
    sc = W / 1920
    if theme == "typewriter":
        return {"per_char_ms": rng.sample([20, 40, 60, 100, 150, 200], 6)}
    if theme == "fade":
        tiers = [100, 200, 300, 500, 700, 1000]
        pairs = [(x, 0) for x in rng.sample(tiers, 3)] + [(0, x) for x in rng.sample(tiers, 3)]
        pairs += [(rng.choice(tiers), rng.choice(tiers)) for _ in range(4)] + [(0, 0), (0, 0)]
        rng.shuffle(pairs)
        return {"fades": pairs}
    if theme == "translate":
        return {"moves": rng.sample(ALL_MOVES, len(ALL_MOVES))}
    if theme == "danmaku":
        return {"lanes": rng.choice([6, 7, 8, 9]), "target": rng.choice([4, 5, 6]),
                "dur_ms": rng.choice([(5000, 8000), (6000, 10000)])}
    if theme == "marquee":
        return {"ratios": rng.choice([[2.5, 1.5], [3.5, 1.5], [3.0, 2.0], [1.5, 2.5, 1.5]]),
                "speed": round(rng.choice([240, 320, 420, 560]) * sc), "gap": round(rng.choice([0.15, 0.3]) * W)}
    if theme == "ticker":
        return {"speed": round(rng.choice([150, 220, 300]) * sc), "band_x": rng.choice([0.04, 0.2, 0.36]),
                "ratios": rng.sample([0.4, 0.8, 1.5, 2.5, 0.6, 1.2], 6), "gap": round(rng.choice([0.08, 0.15]) * W)}
    if theme == "vscroll":
        slow = round(1.2 * fps)
        return {"fast": max(round(rng.choice([120, 160, 200]) * H / 1080), 2 * slow), "slow": slow,
                "step_ms": rng.choice([1400, 1800, 2200]), "page_ms": rng.choice([2500, 3200])}
    if theme == "path":
        return {"shapes": rng.sample(["walkstop", "ease", "polyline"] * 3, 9)}
    if theme == "negative":
        return {"groups": rng.choice([6, 7])}
    if theme == "combo":
        return {"kinds": rng.sample(["move+fade", "type+fadeout", "slideup+fade", "replace+type"] * 3, 12)}
    raise ValueError(theme)


def configs(set_name: str) -> list[ClipCfg]:
    S = SETS[set_name]
    rng = random.Random(S["seed"])
    out: list[ClipCfg] = []
    for ti, theme in enumerate(THEMES):
        for j in range(S["per_theme"]):
            if S["per_theme"] == 2:
                W, H = ((1920, 1080), (1280, 720))[j]
                fps = (60, 30)[(ti + j) % 2]
            else:
                W, H = ((1920, 1080), (1280, 720))[ti % 2]
                fps = (30, 60)[(ti // 2) % 2]
            cid = f"{theme}-{j + 1}"
            out.append(ClipCfg(set_name, cid, theme, seed_of(set_name, cid, S["seed"]), S["half"], W, H, fps))
    n = len(out)
    low = rng.sample(range(n), round(n / 3))
    blur = set(low[: max(1, len(low) // 2)])
    for i, c in enumerate(out):
        if i in low:
            c.crf = rng.choice([28, 30, 32])
            c.blur = 3 if i in blur else 0
    static_kinds = ["pan", "still", "gradient", "solid", "pan", "still"]
    moving_kinds = ["solid", "gradient", "still"]
    rng.shuffle(static_kinds)
    rng.shuffle(moving_kinds)
    si = mi = 0
    for c in out:
        if c.theme in STATIC_THEMES:
            kind = static_kinds[si % len(static_kinds)]
            si += 1
        else:
            kind = moving_kinds[mi % len(moving_kinds)]
            mi += 1
        if kind == "solid":
            c.bg = {"kind": kind, "color": rng.choice(SOLIDS)}
        elif kind == "gradient":
            c0, c1 = rng.choice(GRADIENTS)
            c.bg = {"kind": kind, "c0": c0, "c1": c1, "diag": rng.choice([0, 1])}
        else:
            c.bg = {"kind": kind, "still": rng.choice(S["stills"])}
        c.params = theme_params(c.theme, rng, c.W, c.H, c.fps)
    for c in out:   # 每个集的第一段横滚固定带一句 3.5–4 倍屏宽的，保证 1.5–4 倍两头都有
        if c.cid == "marquee-1":
            c.params["ratios"] = [3.5, 1.5]
    marquees = [c for c in out if c.theme == "marquee"]
    for c in marquees:     # 句间空；最后一段横滚的最后一个句间空大于屏宽：屏上空过一段，检验"屏上空了才断"
        n = len(c.params["ratios"]) - 1
        c.params["gaps"] = [c.params["gap"]] * n
        if c is marquees[-1]:
            c.params["gaps"][-1] = round(1.3 * c.W)
    xr = random.Random(seed_of(set_name, "extra", S["seed"]))   # 加段用自己的随机流：前面各段的参数不变
    for k, cid in enumerate(S["extra"]):     # 加几段横滚 / ticker，屏上多空几次（检验"屏上空了才断"，横滚的可比条数也多些）
        theme = cid.rsplit("-", 1)[0]
        W, H = ((1920, 1080), (1280, 720))[k % 2]
        fps = (30, 60)[(k // 2) % 2]
        c = ClipCfg(set_name, cid, theme, seed_of(set_name, cid, S["seed"]), S["half"], W, H, fps, crf=xr.choice([18, 18, 30]))
        kind = xr.choice(["solid", "gradient", "still"])
        if kind == "solid":
            c.bg = {"kind": kind, "color": xr.choice(SOLIDS)}
        elif kind == "gradient":
            c0, c1 = xr.choice(GRADIENTS)
            c.bg = {"kind": kind, "c0": c0, "c1": c1, "diag": xr.choice([0, 1])}
        else:
            c.bg = {"kind": kind, "still": xr.choice(S["stills"])}
        c.params = theme_params(theme, xr, W, H, fps)
        if theme == "marquee":
            c.params["ratios"] = xr.choice([[1.5, 1.5, 1.5], [2.0, 1.5, 1.5], [1.5, 2.0, 1.5]])
            c.params["gaps"] = [round(1.3 * W) if i % 2 == 0 else c.params["gap"] for i in range(len(c.params["ratios"]) - 1)]
        else:              # 快一些、条目短一些，30 s 里能空好几次
            c.params.update(speed=round(xr.choice([300, 400]) * W / 1920), ratios=xr.sample([0.4, 0.6, 0.8, 1.2, 1.5], 5), long_every=2)
        out.append(c)
    return out


def still_png(key: str, W: int, H: int) -> Path:
    return TMP / "bg" / f"{key}-{W}x{H}.png"


def prepare_still(key: str, W: int, H: int) -> Path:
    out = still_png(key, W, H)
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    src, t, (cw, ch, cx, cy) = STILLS[key]
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t}", "-i", str(CLIPS_DIR / src), "-frames:v", "1",
         "-vf", f"crop={cw}:{ch}:{cx}:{cy},scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}",
         str(out)])
    return out


def bg_source(cfg: ClipCfg) -> str | None:
    if cfg.bg["kind"] not in ("still", "pan"):
        return None
    src, t, (cw, ch, cx, cy) = STILLS[cfg.bg["still"]]
    s = f"tmp/clips/{src}@{t:.3f}s crop={cw}:{ch}:{cx}:{cy}"
    return s + (" (1.25x, panned)" if cfg.bg["kind"] == "pan" else "")


def bg_video(cfg: ClipCfg) -> str | None:
    """底图是真实画面时，同样底图、同样退化、不带字的那份视频（评测拿它上面读出的字当"底图自带的字"）。"""
    return f"{cfg.cid}.bg.mp4" if cfg.bg["kind"] in ("still", "pan") else None


def effects_summary(cfg: ClipCfg) -> str:
    p = cfg.params
    t = cfg.theme
    if t == "typewriter":
        return "每字 " + "/".join(map(str, p["per_char_ms"])) + " ms"
    if t == "fade":
        return "淡入/淡出 " + " ".join(f"{a}/{b}" for a, b in p["fades"]) + " ms"
    if t == "translate":
        return "方向×倍速×形式 " + " ".join(f"{d}{m}{k[0]}" for d, m, k in p["moves"]) + "（按时长取前若干）"
    if t == "danmaku":
        return f"{p['lanes']} 道，目标同屏 {p['target']} 条，单条 {p['dur_ms'][0] // 1000}-{p['dur_ms'][1] // 1000} s"
    if t == "marquee":
        return f"句宽/屏宽 {p['ratios']}（各自 +0.5 以内，至多 4），{p['speed']} px/s 起，句间空 {p['gaps']} px"
    if t == "ticker":
        return (f"条带宽 0.6W（x={p['band_x']}W），{p['speed']} px/s，条目宽/带宽 {p['ratios']}"
                + (f"，每 {p['long_every']} 条空一段比条带宽的" if p.get("long_every") else ""))
    if t == "vscroll":
        return f"左：平滑 {p['fast']} → 慢速 {p['slow']} px/s；右：逐行步进 {p['step_ms']} ms → 整页替换 {p['page_ms']} ms"
    if t == "path":
        return "轨迹 " + " ".join(p["shapes"]) + "（按时长取前若干）"
    if t == "negative":
        return f"{p['groups']} 组同位置换句（含首尾同词的链）"
    if t == "combo":
        return "组合 " + " ".join(p["kinds"]) + "（按时长取前若干）"
    return ""


# ---------------------------------------------------------------- 排一段

FONTSELECT = re.compile(r"fontselect: \((.+?), (\d+), (\d+)\) -> ([^,]+),")


class Builder:
    def __init__(self, cfg: ClipCfg, workdir: Path):
        self.cfg = cfg
        self.W, self.H, self.fps = cfg.W, cfg.H, cfg.fps
        self.rng = random.Random(cfg.seed)
        self.lib = Library(cfg.half)
        self.workdir = workdir
        self.lines: list[Line] = []
        self.boxes: list[tuple[int, int, int, int]] = []    # drawbox 画的条带 / 面板底色
        self.recent: list[str] = []
        self._mc: dict = {}
        self.end = CLIP_MS - 600

    # -- 小工具
    def snap(self, ms: float) -> int:
        """取 10 ms 的整数倍，并避开帧时刻。"""
        t = int(round(ms / 10.0)) * 10
        while (t * self.fps) % 1000 == 0:
            t += 10
        return t

    def lang(self) -> str:
        return self.rng.choice(("ja", "zh", "en"))

    def style(self, lang: str, size_frac: float | None = None, font: str | None = None) -> Style:
        font = font or self.rng.choice(FONTS_BY_LANG[lang])
        size = round(self.H * (size_frac or self.rng.choice([0.045, 0.055, 0.065])))
        border = max(1, round(size * self.rng.choice([0.03, 0.05, 0.07])))
        shadow = self.rng.choice([0, 0, max(1, round(size * 0.04))])
        return Style(font, size, border, shadow, self.rng.choice(COLOURS))

    def pick(self, lang: str, umin: float, umax: float) -> str:
        return self.lib.pick(self.rng, lang, umin, umax, self.recent)

    def text_fit(self, lang: str, st: Style, umin: float, umax: float, maxw: float, typed: bool = False):
        """挑一句、量出来宽不超过 maxw 的。"""
        for _ in range(30):
            text = self.pick(lang, umin, umax)
            m = self.measure(text, st, typed)
            if m.w <= maxw:
                return text, m
            umax = max(umin, units(text) * maxw / m.w * 0.95)
        raise RuntimeError(f"{self.cfg.cid}：挑不出宽 ≤ {maxw:.0f} px 的 {lang} 句子")

    def measure(self, text: str, st: Style, typed: bool = False) -> Meas:
        key = (text, st, typed)
        if key in self._mc:
            return self._mc[key]
        A = 150
        CW = int(units(text) * st.size * 1.3 + 4 * st.size + 40 * (st.border + st.shadow) + 2 * A) // 2 * 2
        CH = int(st.size * 3 + 8 * (st.border + st.shadow) + 2 * A) // 2 * 2
        ev = f"Dialogue: 0,0:00:00.00,0:00:10.00,M,,0,0,0,,{{\\an7\\pos({A},{A})}}{body(text, blocks=typed)}"
        doc = ass_doc(CW, CH, [style_line("M", st, white=True)], [ev])
        name = "m" + hashlib.sha1(doc.encode()).hexdigest()[:16] + ".ass"
        self.workdir.mkdir(parents=True, exist_ok=True)
        (self.workdir / name).write_text(doc, encoding="utf-8")
        p = run(["ffmpeg", "-nostdin", "-v", "verbose", "-f", "lavfi", "-i", f"color=c=black:s={CW}x{CH}:r=1:d=1",
                 "-vf", f"format=gray,{sub_filter(name)}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                cwd=self.workdir)
        got = {m.group(4) for m in FONTSELECT.finditer(p.stderr.decode(errors="replace"))}
        want = FONTS[st.font][1]
        if got != {want}:
            raise RuntimeError(f"{self.cfg.cid}：{st.font} 期望 libass 选 {want}，实际 {sorted(got)}（缺字回退？）：{text}")
        arr = np.frombuffer(p.stdout, np.uint8).reshape(CH, CW)
        ink = arr > 0
        cols, rows = np.flatnonzero(ink.any(0)), np.flatnonzero(ink.any(1))
        if not len(cols):
            raise RuntimeError(f"{self.cfg.cid}：量框没渲出墨迹：{text}")
        bx0, bx1, by0, by1 = int(cols[0]), int(cols[-1]) + 1, int(rows[0]), int(rows[-1]) + 1
        if bx0 < 4 or by0 < 4 or bx1 > CW - 4 or by1 > CH - 4:
            raise RuntimeError(f"{self.cfg.cid}：量框画布太小：{text}")
        mask = ink[by0:by1, bx0:bx1]
        integ = np.zeros((mask.shape[0] + 1, mask.shape[1] + 1), np.int32)
        integ[1:, 1:] = mask.astype(np.int32).cumsum(0).cumsum(1)
        m = Meas(bx0 - A, by0 - A, bx1 - A, by1 - A, integ)
        self._mc[key] = m
        return m

    def long_fit(self, lang: str, st: Style, lo_px: float, hi_px: float) -> tuple[str, Meas]:
        """整句拼起来的长文本（横滚、ticker），量出来的墨迹宽落在 [lo_px, hi_px]：先按估计拼到够宽，
        量了不够再接一句；超了就换最后一句。"""
        sep = " " if lang == "en" else "　"
        pool = list(self.lib.pool[lang])
        self.rng.shuffle(pool)
        parts: list[str] = []
        i = 0
        while units(sep.join(parts)) * st.size < lo_px:
            parts.append(pool[i % len(pool)])
            i += 1
        for _ in range(40):
            text = sep.join(parts)
            m = self.measure(text, st)
            if m.w >= lo_px:
                break
            parts.append(pool[i % len(pool)])
            i += 1
        if m.w > hi_px:
            for alt in sorted(pool, key=units):
                t2 = sep.join(parts[:-1] + [alt])
                m2 = self.measure(t2, st)
                if lo_px <= m2.w <= hi_px:
                    return t2, m2
        if not lo_px <= m.w <= hi_px:
            raise RuntimeError(f"{self.cfg.cid}：拼不出宽在 {lo_px:.0f}–{hi_px:.0f} px 的长句")
        return text, m

    def cx(self, m: Meas, center: float | None = None) -> int:
        return round((self.W / 2 if center is None else center) - (m.dx0 + m.dx1) / 2)

    def y_bottom(self, m: Meas, frac: float) -> int:
        return round(self.H * frac - m.dy1)

    def y_top(self, m: Meas, frac: float) -> int:
        return round(self.H * frac - m.dy0)

    def add(self, text, lang, st, m, segs, motion, typed=None, per_char=None, clip=None, group=None) -> Line:
        for a, b in zip(segs, segs[1:]):
            assert a.t1 == b.t0 and a.p1 == b.p0, (self.cfg.cid, text)
        for i, s in enumerate(segs):
            assert s.t0 < s.t1 and s.t0 % 10 == 0 and s.t1 % 10 == 0, (self.cfg.cid, text, s)
            assert (s.t0 * self.fps) % 1000 and (s.t1 * self.fps) % 1000, (self.cfg.cid, "端点落在帧上", s)
            assert (i == 0 or s.fad[0] == 0) and (i == len(segs) - 1 or s.fad[1] == 0), (self.cfg.cid, text)
            assert s.t1 - s.t0 >= s.fad[0] + s.fad[1], (self.cfg.cid, text, s)
        assert segs[0].t0 >= 200 and segs[-1].t1 <= CLIP_MS - 300, (self.cfg.cid, text)
        if typed is not None:
            assert len(typed) == len(text) and typed[0] == segs[0].t0 and typed[-1] < segs[0].t1
            assert all(t % 10 == 0 and (t * self.fps) % 1000 for t in typed)
            assert not segs[0].moving
        ln = Line(f"L{len(self.lines) + 1:03d}", text, lang, st, m, segs, motion, typed, per_char, clip, group)
        self.lines.append(ln)
        return ln

    def speed_for(self, mult: float, m: Meas) -> float:
        return min(SPEED_CAP, max(1.5 * self.fps, mult * m.w / 0.5))

    def out_dist(self, x, y, m: Meas, u, rect) -> float:
        """从锚点 (x, y) 沿 u 走多远，墨迹框整个出 rect（外加 2 px）。"""
        c = []
        if u[0] > 0:
            c.append((rect[2] + 2 - (x + m.dx0)) / u[0])
        if u[0] < 0:
            c.append((rect[0] - 2 - (x + m.dx1)) / u[0])
        if u[1] > 0:
            c.append((rect[3] + 2 - (y + m.dy0)) / u[1])
        if u[1] < 0:
            c.append((rect[1] - 2 - (y + m.dy1)) / u[1])
        return min(c)

    def in_dist(self, x, y, m: Meas, u, rect, margin: int = 20) -> float:
        """从锚点沿 u 走多远，墨迹框开始碰到 rect 的边（留 margin）。"""
        c = []
        if u[0] > 0:
            c.append((rect[2] - margin - (x + m.dx1)) / u[0])
        if u[0] < 0:
            c.append((rect[0] + margin - (x + m.dx0)) / u[0])
        if u[1] > 0:
            c.append((rect[3] - margin - (y + m.dy1)) / u[1])
        if u[1] < 0:
            c.append((rect[1] + margin - (y + m.dy0)) / u[1])
        return max(0.0, min(c))

    def rand_anchor(self, m: Meas, region) -> tuple[int, int] | None:
        x0, x1 = region[0] - m.dx0, region[2] - m.dx1
        y0, y1 = region[1] - m.dy0, region[3] - m.dy1
        if x1 < x0 or y1 < y0:
            return None
        return self.rng.randint(x0, x1), self.rng.randint(y0, y1)

    # -- 各主题
    def lay_typewriter(self):
        tiers = self.cfg.params["per_char_ms"]
        t, i = 600, 0
        while True:
            pc = tiers[i % len(tiers)]
            i += 1
            lang = self.lang()
            st = self.style(lang)
            text, m = self.text_fit(lang, st, 5, min(24, 0.85 * self.W / st.size), 0.92 * self.W, typed=True)
            hold = self.rng.choice([1200, 1600, 2000, 2400])
            ex = self.rng.choice([0, 0, 200, 400])
            t0 = self.snap(t)
            T = [self.snap(t0 + j * pc) for j in range(len(text))]
            t1 = self.snap(T[-1] + hold + ex)
            if t1 > self.end:
                break
            x = round(self.W * 0.08 - m.dx0) if self.rng.random() < 0.35 else self.cx(m)
            y = self.y_bottom(m, self.rng.choice([0.86, 0.9, 0.93]))
            self.add(text, lang, st, m, [Seg(t0, t1, (x, y), (x, y), (0, ex))], "static", typed=T, per_char=pc)
            t = t1 + self.rng.choice([300, 500, 800])

    def lay_fade(self):
        rows = [[500, "bottom"], [900, "top"]]
        for fi, fo in self.cfg.params["fades"]:
            row = min(rows, key=lambda r: r[0])
            lang = self.lang()
            st = self.style(lang)
            text, m = self.text_fit(lang, st, 4, min(22, 0.85 * self.W / st.size), 0.9 * self.W)
            hold = self.rng.choice([900, 1300, 1800])
            t0 = self.snap(row[0])
            t1 = self.snap(t0 + fi + hold + fo)
            if t1 > self.end:
                continue
            y = self.y_bottom(m, 0.9) if row[1] == "bottom" else self.y_top(m, 0.1)
            x = self.cx(m)
            self.add(text, lang, st, m, [Seg(t0, t1, (x, y), (x, y), (fi, fo))], "static")
            row[0] = t1 + self.rng.choice([300, 600])

    def lay_translate(self):
        scr = (0, 0, self.W, self.H)
        t = 500
        for d, mult, kind in self.cfg.params["moves"]:
            ux, uy = DIRS[d]
            n = math.hypot(ux, uy)
            u = (ux / n, uy / n)
            lang = self.lang()
            st = self.style(lang, size_frac=0.045 if mult >= 2 else None)
            maxw = min(0.6 * self.W, SPEED_CAP * 0.5 / mult) if mult >= 1 else 0.6 * self.W
            umin = 1 if mult >= 1 else 7
            text, m = self.text_fit(lang, st, umin, maxw / st.size, maxw)
            v = self.speed_for(mult, m)
            # 中心点：水平运动随机行，垂直运动随机列，斜向在中间
            if uy == 0:
                C = (self.cx(m), self.rng.randint(round(0.12 * self.H) - m.dy0, round(0.85 * self.H) - m.dy1))
            elif ux == 0:
                C = (self.rng.randint(round(0.05 * self.W) - m.dx0, round(0.95 * self.W) - m.dx1), round(self.H / 2 - (m.dy0 + m.dy1) / 2))
            else:
                C = (self.cx(m), round(self.H / 2 - (m.dy0 + m.dy1) / 2))
            back = math.ceil(self.out_dist(C[0], C[1], m, (-u[0], -u[1]), scr))
            fwd = math.ceil(self.out_dist(C[0], C[1], m, u, scr))
            S = (round(C[0] - u[0] * back), round(C[1] - u[1] * back))
            E = (round(C[0] + u[0] * fwd), round(C[1] + u[1] * fwd))
            hold = self.rng.choice([1000, 1400])
            t0 = self.snap(t)
            if kind == "cross":
                t1 = self.snap(t0 + math.dist(S, E) / v * 1000)
                segs = [Seg(t0, t1, S, E)]
            elif kind == "in":
                t1 = self.snap(t0 + math.dist(S, C) / v * 1000)
                segs = [Seg(t0, t1, S, C), Seg(t1, self.snap(t1 + hold), C, C)]
            elif kind == "out":
                t1 = self.snap(t0 + hold)
                segs = [Seg(t0, t1, C, C), Seg(t1, self.snap(t1 + math.dist(C, E) / v * 1000), C, E)]
            else:
                half = min(v * 1.25, self.in_dist(C[0], C[1], m, u, scr), self.in_dist(C[0], C[1], m, (-u[0], -u[1]), scr))
                A = (round(C[0] - u[0] * half), round(C[1] - u[1] * half))
                B = (round(C[0] + u[0] * half), round(C[1] + u[1] * half))
                if A == B:
                    continue
                segs = [Seg(t0, self.snap(t0 + math.dist(A, B) / v * 1000), A, B)]
            if segs[-1].t1 > self.end:
                continue
            self.add(text, lang, st, m, segs, "translate")
            t = segs[-1].t1 + self.rng.choice([300, 500])

    def lay_danmaku(self):
        P = self.cfg.params
        size = round(self.H * 0.042)
        lane_h = round(size * 1.5)
        top = round(self.H * 0.05)
        lanes: list[Line | None] = [None] * P["lanes"]
        gap = round(size * 1.5)
        t = 300
        while t < self.end - P["dur_ms"][0]:
            vis = sum(1 for ln in self.lines if ln.segs[0].t0 <= t < ln.segs[0].t1)
            if vis < P["target"] or (vis < 7 and self.rng.random() < 0.1):
                lang = self.lang()
                st = Style(self.rng.choice(FONTS_BY_LANG[lang]), size, max(1, round(size * 0.06)), 0, self.rng.choice(COLOURS))
                text, m = self.text_fit(lang, st, 2, 14, 0.5 * self.W)
                dur = self.rng.randint(*P["dur_ms"])
                t0 = self.snap(t)
                t1 = self.snap(t0 + dur)
                if t1 <= self.end:
                    xs, xe = self.W + 2 - m.dx0, -2 - m.dx1
                    order = list(range(len(lanes)))
                    self.rng.shuffle(order)
                    for li in order:
                        y = top + li * lane_h
                        if self._lane_free(lanes[li], t0, t1, xs, xe, m, gap):
                            lanes[li] = self.add(text, lang, st, m, [Seg(t0, t1, (xs, y), (xe, y))], "danmaku")
                            break
            t += 100

    def _lane_free(self, last: Line | None, t0, t1, xs, xe, m: Meas, gap) -> bool:
        if last is None:
            return True
        s = last.segs[0]
        if s.t1 <= t0:
            return True

        def new_x0(t):
            return xs + (xe - xs) * (t - t0) / (t1 - t0) + m.dx0

        def old_x1(t):
            return s.pos(t)[0] + last.meas.dx1
        te = min(t1, s.t1)
        return new_x0(t0) - old_x1(t0) >= gap and new_x0(te) - old_x1(te) >= gap

    def lay_marquee(self):
        P = self.cfg.params
        lang = self.lang()
        st = self.style(lang, size_frac=self.rng.choice([0.06, 0.075]))
        frac = self.rng.choice([0.88, 0.12])
        texts = []
        for r in P["ratios"]:
            texts.append(self.long_fit(lang, st, r * self.W, min(4.0, r + 0.5) * self.W))
        t_first = 800
        total = sum(m.w for _, m in texts) + sum(P["gaps"][:len(texts) - 1]) + self.W + 8
        v = max(P["speed"], total / ((self.end - 200 - t_first) / 1000))
        prev: Line | None = None
        t0 = self.snap(t_first)
        for i, (text, m) in enumerate(texts):
            y = self.y_bottom(m, frac) if frac > 0.5 else self.y_top(m, frac)
            xs, xe = self.W + 2 - m.dx0, -2 - m.dx1
            if prev is not None:   # 前一句的尾巴离右边一个句间空时，这一句开始从右边进（空大于屏宽时按前一句的匀速外推）
                s = prev.segs[0]
                x_tail = self.W - P["gaps"][i - 1] - prev.meas.dx1
                t0 = self.snap(s.t0 + (x_tail - s.p0[0]) / (s.p1[0] - s.p0[0]) * (s.t1 - s.t0))
            t1 = self.snap(t0 + (xs - xe) / v * 1000)
            if t1 > self.end:
                break
            prev = self.add(text, lang, st, m, [Seg(t0, t1, (xs, y), (xe, y))], "marquee")

    def lay_ticker(self):
        P = self.cfg.params
        lang = self.lang()
        st = self.style(lang, size_frac=0.045)
        bw = round(0.6 * self.W)
        bx0 = round(P["band_x"] * self.W)
        bh = round(st.size * 1.8)
        by0 = round(self.H * 0.86 - bh / 2)
        rect = (bx0, by0, bx0 + bw, by0 + bh)
        self.boxes.append(rect)
        v = P["speed"]
        prev: Line | None = None
        t0 = self.snap(500)
        for i in range(40):
            r = P["ratios"][i % len(P["ratios"])]
            if r < 1:
                text, m = self.text_fit(lang, st, 0.6 * r * bw / st.size, r * bw / st.size, 0.95 * bw)
            else:
                text, m = self.long_fit(lang, st, r * bw, (r + 0.5) * bw)
            y = round(by0 + bh / 2 - (m.dy0 + m.dy1) / 2)
            xs, xe = rect[2] + 2 - m.dx0, rect[0] - 2 - m.dx1
            if prev is not None:   # long_every：每隔几条，空一段比条带还宽的（条带里空过）
                s = prev.segs[0]
                gap = round(1.2 * bw) if P.get("long_every") and i % P["long_every"] == 0 else P["gap"]
                x_tail = rect[2] - gap - prev.meas.dx1
                t0 = self.snap(s.t0 + (x_tail - s.p0[0]) / (s.p1[0] - s.p0[0]) * (s.t1 - s.t0))
            t1 = self.snap(t0 + (xs - xe) / v * 1000)
            if t1 > self.end:
                break
            prev = self.add(text, lang, st, m, [Seg(t0, t1, (xs, y), (xe, y))], "marquee", clip=rect)

    def lay_vscroll(self):
        P = self.cfg.params
        W, H = self.W, self.H
        lang = self.lang()
        st = self.style(lang, size_frac=0.04)
        gap = round(st.size * 0.5)
        pad = round(0.015 * W)
        mid = CLIP_MS // 2
        # 左面板：平滑上滚，前半快、后半慢（整块在同一时刻换速）
        L = (round(0.03 * W), round(0.1 * H), round(0.47 * W), round(0.9 * H))
        self.boxes.append(L)
        maxw = L[2] - L[0] - 2 * pad
        prev: Line | None = None
        t = 400
        t_mid = self.snap(mid)
        for _ in range(200):
            text, m = self.text_fit(lang, st, 3, maxw / st.size, maxw)
            x = L[0] + pad - m.dx0
            ys, ye = L[3] + 2 - m.dy0, L[1] - 2 - m.dy1
            if prev is not None:   # 前一行的底离面板底 gap 时，这一行从面板底下进来
                y_need = L[3] + 2 - gap - prev.meas.dy1
                s = next((s for s in prev.segs if s.p1[1] <= y_need), prev.segs[-1])
                t = s.t0 + (y_need - s.p0[1]) / (s.p1[1] - s.p0[1]) * (s.t1 - s.t0)
            t0 = self.snap(t)
            if t0 >= t_mid:
                segs = [Seg(t0, self.snap(t0 + (ys - ye) / P["slow"] * 1000), (x, ys), (x, ye))]
            elif t0 + (ys - ye) / P["fast"] * 1000 <= t_mid:
                segs = [Seg(t0, self.snap(t0 + (ys - ye) / P["fast"] * 1000), (x, ys), (x, ye))]
            else:          # 跨过换速时刻：到 t_mid 为止快、之后慢，和面板里别的行同时换速
                y_m = round(ys - P["fast"] * (t_mid - t0) / 1000)
                segs = [Seg(t0, t_mid, (x, ys), (x, y_m)), Seg(t_mid, self.snap(t_mid + (y_m - ye) / P["slow"] * 1000), (x, y_m), (x, ye))]
            if segs[-1].t1 > self.end:
                break
            prev = self.add(text, lang, st, m, segs, "vscroll", clip=L)
        # 右面板：逐行步进，再整页替换。先挑好全部句子、量完，按最高的字排槽位
        N = 4
        Rx0, Rx1 = round(0.53 * W), round(0.97 * W)
        maxw = Rx1 - Rx0 - 2 * pad
        step_ms, M = P["step_ms"], 300
        t_s = 600
        n_step = max(1, int((mid + 1500 - t_s - M) // step_ms) - N + 1)
        page_lines = [N, N - 1, N]
        picks = [self.text_fit(lang, st, 3, maxw / st.size, maxw) for _ in range(n_step + sum(page_lines))]
        dy0 = min(m.dy0 for _, m in picks)
        dy1 = max(m.dy1 for _, m in picks)
        s = dy1 - dy0 + gap
        y_0 = round(0.16 * H) - dy0
        R = (Rx0, y_0 + dy0 - gap // 2, Rx1, y_0 + N * s + dy0)
        self.boxes.append(R)
        slot = [y_0 + k * s for k in range(-1, N + 1)]   # slot[k + 1] = 第 k 槽（-1 与 N 在面板外）
        tau = [self.snap(t_s + j * step_ms) for j in range(n_step + N + 1)]
        tauM = [self.snap(x + M) for x in tau]
        for i in range(n_step):
            text, m = picks[i]
            x = Rx0 + pad - m.dx0
            segs = []
            for j in range(N + 1):     # 第 i 行在第 i+j 步从 N-j 槽挪到 N-j-1 槽
                a, b = slot[N - j + 1], slot[N - j]
                segs.append(Seg(tau[i + j], tauM[i + j], (x, a), (x, b)))
                if j < N:
                    segs.append(Seg(tauM[i + j], tau[i + j + 1], (x, b), (x, b)))
            self.add(text, lang, st, m, segs, "vscroll", clip=R)
        t0 = self.snap(tauM[n_step - 1 + N] + 400)
        k = n_step
        for nl in page_lines:
            t1 = self.snap(t0 + P["page_ms"])
            if t1 > self.end:
                break
            for j in range(nl):
                text, m = picks[k + j]
                x = Rx0 + pad - m.dx0
                self.add(text, lang, st, m, [Seg(t0, t1, (x, slot[j + 1]), (x, slot[j + 1]))], "static", clip=R)
            k += nl
            t0 = t1

    def lay_path(self):
        W, H = self.W, self.H
        regions = [[500, (round(0.04 * W), round(0.05 * H), round(0.96 * W), round(0.48 * H))],
                   [1500, (round(0.04 * W), round(0.52 * H), round(0.96 * W), round(0.95 * H))]]
        for shape in self.cfg.params["shapes"]:
            reg = min(regions, key=lambda r: r[0])
            region = reg[1]
            lang = self.lang()
            st = self.style(lang, size_frac=0.05)
            text, m = self.text_fit(lang, st, 3, 0.35 * W / st.size, 0.35 * W)
            segs = self._path_segs(shape, m, region, self.snap(reg[0]))
            if segs is None or segs[-1].t1 > self.end:
                continue
            self.add(text, lang, st, m, segs, "path")
            reg[0] = segs[-1].t1 + self.rng.choice([400, 700])

    def _far_point(self, m, region, P, dmin, tries=200):
        for _ in range(tries):
            Q = self.rand_anchor(m, region)
            if Q and math.dist(P, Q) >= dmin:
                return Q
        return None

    def _path_segs(self, shape, m, region, t0):
        W = self.W
        rng = self.rng
        P0 = self.rand_anchor(m, region)
        if P0 is None:
            return None
        if shape == "walkstop":
            v = rng.choice([200, 300, 450, 600]) * W / 1920
            P1 = self._far_point(m, region, P0, 0.2 * W)
            P2 = P1 and self._far_point(m, region, P1, 0.2 * W)
            if not P2:
                return None
            a = self.snap(t0 + rng.choice([700, 1000, 1300]))
            b = self.snap(a + math.dist(P0, P1) / v * 1000)
            c = self.snap(b + rng.choice([700, 1000, 1300]))
            d = self.snap(c + math.dist(P1, P2) / v * 1000)
            e = self.snap(d + rng.choice([700, 1000]))
            return [Seg(t0, a, P0, P0), Seg(a, b, P0, P1), Seg(b, c, P1, P1), Seg(c, d, P1, P2), Seg(d, e, P2, P2)]
        if shape == "ease":
            P1 = self._far_point(m, region, P0, 0.3 * W)
            if not P1:
                return None
            T, K = rng.choice([1500, 2000, 2500]), 6
            a = self.snap(t0 + rng.choice([600, 900]))
            tk = [a] + [self.snap(a + T * k / K) for k in range(1, K + 1)]
            q = [(round(P0[0] + (P1[0] - P0[0]) * (1 - math.cos(math.pi * k / K)) / 2),
                  round(P0[1] + (P1[1] - P0[1]) * (1 - math.cos(math.pi * k / K)) / 2)) for k in range(K + 1)]
            segs = [Seg(t0, a, P0, P0)] + [Seg(tk[k], tk[k + 1], q[k], q[k + 1]) for k in range(K)]
            segs.append(Seg(tk[K], self.snap(tk[K] + rng.choice([600, 900])), P1, P1))
            return segs
        # polyline：三段直线，每个拐角 45°–135°
        v = rng.choice([300, 400, 500]) * W / 1920
        for _ in range(300):
            pts = [P0]
            for _k in range(3):
                Q = self._far_point(m, region, pts[-1], 0.15 * W, tries=50)
                if Q is None:
                    break
                pts.append(Q)
            if len(pts) < 4:
                continue
            ok = True
            for k in range(1, 3):
                d1 = (pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1])
                d2 = (pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
                ang = math.degrees(math.acos(max(-1, min(1, (d1[0] * d2[0] + d1[1] * d2[1]) / math.hypot(*d1) / math.hypot(*d2)))))
                ok &= 45 <= ang <= 135
            if ok:
                break
        else:
            return None
        a = self.snap(t0 + rng.choice([600, 900]))
        segs, tt = [Seg(t0, a, pts[0], pts[0])], a
        for k in range(3):
            nt = self.snap(tt + math.dist(pts[k], pts[k + 1]) / v * 1000)
            segs.append(Seg(tt, nt, pts[k], pts[k + 1]))
            tt = nt
        segs.append(Seg(tt, self.snap(tt + rng.choice([600, 900])), pts[3], pts[3]))
        return segs

    def lay_negative(self):
        rows = [[500, "bottom"], [1300, "top"]]
        chains = [(lang, c) for lang in ("ja", "zh", "en") for c in self.lib.chains[lang]]
        self.rng.shuffle(chains)
        ci = 0
        for g in range(self.cfg.params["groups"]):
            row = min(rows, key=lambda r: r[0])
            if g % 2 == 0 and ci < len(chains):
                lang, texts = chains[ci]
                ci += 1
            else:
                lang = self.lang()
                texts = [self.pick(lang, 4, 18) for _ in range(3)]
            st = self.style(lang)
            ms = [self.measure(tx, st) for tx in texts]
            if max(m.w for m in ms) > 0.92 * self.W:
                continue
            t = row[0]
            group = f"same-position-{chr(65 + g)}"
            planned = []
            for tx, m in zip(texts, ms):
                t0 = self.snap(t)
                fi = self.rng.choice([0, 0, 0, 150])
                fo = self.rng.choice([0, 0, 0, 150])
                t1 = self.snap(t0 + fi + self.rng.choice([1500, 2000, 2500, 3000]) + fo)
                y = self.y_bottom(m, 0.9) if row[1] == "bottom" else self.y_top(m, 0.1)
                planned.append((tx, m, Seg(t0, t1, (self.cx(m), y), (self.cx(m), y), (fi, fo))))
                t = t1 + self.rng.choice([0, 0, 100, 200])
            if planned[-1][2].t1 > self.end:
                continue
            for tx, m, seg in planned:
                self.add(tx, lang, st, m, [seg], "static", group=group)
            row[0] = planned[-1][2].t1 + 700

    def lay_combo(self):
        W, H = self.W, self.H
        rng = self.rng
        t = 500
        scr = (0, 0, W, H)
        for kind in self.cfg.params["kinds"]:
            lang = self.lang()
            st = self.style(lang)
            t0 = self.snap(t)
            if kind == "move+fade":
                text, m = self.text_fit(lang, st, 4, 0.4 * W / st.size, 0.4 * W)
                ux, uy = DIRS[rng.choice(["L", "R", "UR", "DL"])]
                n = math.hypot(ux, uy)
                u = (ux / n, uy / n)
                fi, fo = rng.choice([200, 400, 600]), rng.choice([200, 400, 600])
                T = max(fi + fo + 800, 2000)
                C = (self.cx(m), round(H * 0.5 - (m.dy0 + m.dy1) / 2))
                v = self.speed_for(rng.choice([0.3, 0.5, 1.0]), m)
                half = min(v * T / 2000, self.in_dist(C[0], C[1], m, u, scr), self.in_dist(C[0], C[1], m, (-u[0], -u[1]), scr))
                A = (round(C[0] - u[0] * half), round(C[1] - u[1] * half))
                B = (round(C[0] + u[0] * half), round(C[1] + u[1] * half))
                segs = [Seg(t0, self.snap(t0 + T), A, B, (fi, fo))]
                if segs[-1].t1 > self.end:
                    continue
                self.add(text, lang, st, m, segs, "translate")
                t = segs[-1].t1 + 400
            elif kind == "type+fadeout":
                text, m = self.text_fit(lang, st, 5, min(20, 0.85 * W / st.size), 0.9 * W, typed=True)
                pc = rng.choice([40, 60, 100])
                fo = rng.choice([300, 500, 800])
                T = [self.snap(t0 + j * pc) for j in range(len(text))]
                t1 = self.snap(T[-1] + 1000 + fo)
                if t1 > self.end:
                    continue
                P = (self.cx(m), self.y_bottom(m, 0.9))
                self.add(text, lang, st, m, [Seg(t0, t1, P, P, (0, fo))], "static", typed=T, per_char=pc)
                t = t1 + 400
            elif kind == "slideup+fade":
                text, m = self.text_fit(lang, st, 4, min(20, 0.85 * W / st.size), 0.9 * W)
                P = (self.cx(m), self.y_bottom(m, rng.choice([0.6, 0.9])))
                Q = (P[0], P[1] - round(0.8 * m.h))
                a = self.snap(t0 + 1500)
                b = self.snap(a + rng.choice([400, 600, 800]))
                if b > self.end:
                    continue
                self.add(text, lang, st, m, [Seg(t0, a, P, P), Seg(a, b, P, Q, (0, b - a))], "translate")
                t = b + 400
            else:   # replace+type：旧行上滑淡出的同时新行在原位打字
                pc = rng.choice([40, 60, 80])
                Mv = rng.choice([300, 400, 500])
                picks = [self.text_fit(lang, st, 4, min(16, 0.8 * W / st.size), 0.85 * W, typed=True) for _ in range(3)]
                up = round(st.size * 1.4)
                plan, ts = [], t0
                for k, (text, m) in enumerate(picks):
                    T = [self.snap(ts + j * pc) for j in range(len(text))]
                    te = self.snap(T[-1] + 1200)
                    P = (self.cx(m), self.y_bottom(m, 0.9))
                    if k < 2:
                        tm = self.snap(te + Mv)
                        segs = [Seg(ts, te, P, P), Seg(te, tm, P, (P[0], P[1] - up), (0, tm - te))]
                    else:
                        segs = [Seg(ts, self.snap(te + 300), P, P, (0, 300))]
                    plan.append((text, m, segs, T))
                    ts = te
                if plan[-1][2][-1].t1 > self.end:
                    continue
                for text, m, segs, T in plan:
                    self.add(text, lang, st, m, segs, "translate" if len(segs) > 1 else "static", typed=T, per_char=pc)
                t = plan[-1][2][-1].t1 + 400

    # -- 收尾：ASS 和真值
    def build(self) -> tuple[str, dict]:
        getattr(self, f"lay_{self.cfg.theme}")()
        if not self.lines:
            raise RuntimeError(f"{self.cfg.cid}：一行都没排出来")
        names: dict[Style, str] = {}
        for ln in self.lines:
            names.setdefault(ln.style, f"S{len(names) + 1}")
        styles = [style_line(n, st) for st, n in names.items()]
        events = []
        for ln in self.lines:
            for i, s in enumerate(ln.segs):
                events.append(f"Dialogue: 1,{ass_time(s.t0)},{ass_time(s.t1)},{names[ln.style]},{ln.lid},0,0,0,,{self.ev_text(ln, i)}")
        c = self.cfg
        doc = ass_doc(c.W, c.H, styles, events, comment=f"{SCHEMA} {c.set} {c.cid} seed={c.seed} theme={c.theme}")
        truth = {
            "schema": SCHEMA, "set": c.set, "clip": c.cid, "seed": c.seed,
            "video": f"{c.cid}.mp4", "width": c.W, "height": c.H, "fps": c.fps, "duration_us": CLIP_MS * 1000,
            "theme": c.theme, "degrade": {"crf": c.crf, "blur": c.blur},
            "background": {"kind": c.bg["kind"], "source": bg_source(c), "video": bg_video(c)},
            "content_rect": [0, 0, c.W, c.H],
            "lines": [self.truth_line(ln) for ln in self.lines],
        }
        return doc, truth

    def ev_text(self, ln: Line, i: int) -> str:
        s = ln.segs[i]
        tags = "\\an7" + (f"\\move({s.p0[0]},{s.p0[1]},{s.p1[0]},{s.p1[1]})" if s.moving else f"\\pos({s.p0[0]},{s.p0[1]})")
        if s.fad != (0, 0):
            tags += f"\\fad({s.fad[0]},{s.fad[1]})"
        if ln.clip:
            tags += "\\clip({},{},{},{})".format(*ln.clip)
        if ln.typed is None:
            b = body(ln.text)
        elif i == 0:
            b = body(ln.text, rel=[T - s.t0 for T in ln.typed])
        else:
            b = body(ln.text, blocks=True)
        return "{" + tags + "}" + b

    def truth_line(self, ln: Line) -> dict:
        fps, m = self.fps, ln.meas
        rect = ln.clip or (0, 0, self.W, self.H)
        nch = len(ln.text)
        lo = first_frame(ln.segs[0].t0, fps) - 2
        hi = first_frame(ln.segs[-1].t1, fps) + 2
        vis, full, inside = {}, {}, {}
        for n in range(max(0, lo), hi + 1):
            rm = render_ms(n, fps)
            seg = next((s for s in ln.segs if s.t0 <= rm < s.t1), None)
            if seg is None:
                vis[n] = full[n] = inside[n] = False
                continue
            a = fade_alpha(rm - seg.t0, seg.t1 - seg.t0, seg.fad)
            k = nch if ln.typed is None else sum(1 for T in ln.typed if rm > T)
            x, y = seg.pos(rm)
            ins = x + m.dx0 >= rect[0] and y + m.dy0 >= rect[1] and x + m.dx1 <= rect[2] and y + m.dy1 <= rect[3]
            vis[n] = a < 255 and k > 0 and m.ink_in(x, y, rect)
            full[n] = a == 0 and k == nch and ins
            inside[n] = ins
        vf = [n for n, v in vis.items() if v]
        if not vf or vf != list(range(vf[0], vf[-1] + 1)):
            raise RuntimeError(f"{self.cfg.cid} {ln.lid}：可见帧不连续或为空")
        first, gone = vf[0], vf[-1] + 1
        ff = [n for n, v in full.items() if v]
        if ff and ff != list(range(ff[0], ff[-1] + 1)):
            raise RuntimeError(f"{self.cfg.cid} {ln.lid}：完整显示的帧不连续")
        kf = {"first": first, "full": ff[0] if ff else None, "last_full": ff[-1] + 1 if ff else None, "gone": gone}
        mk = {"enter_screen": first if not inside[first] else None,
              "exit_screen": gone if not inside[gone - 1] else None, "starts": [], "stops": [], "corners": []}
        for a, b in zip(ln.segs, ln.segs[1:]):
            F = first_frame(b.t0, fps)
            if not (vis.get(F - 1) and vis.get(F)):
                continue
            if not a.moving and b.moving:
                mk["starts"].append(F)
            elif a.moving and not b.moving:
                mk["stops"].append(F)
            elif a.moving and b.moving:
                d1 = (a.p1[0] - a.p0[0], a.p1[1] - a.p0[1])
                d2 = (b.p1[0] - b.p0[0], b.p1[1] - b.p0[1])
                cosv = (d1[0] * d2[0] + d1[1] * d2[1]) / (math.hypot(*d1) * math.hypot(*d2))
                if cosv < math.cos(math.radians(15)):
                    mk["corners"].append(F)

        def box(p):
            return [p[0] + m.dx0, p[1] + m.dy0, p[0] + m.dx1, p[1] + m.dy1]
        track = [[s.t0 * 1000, *box(s.p0)] for s in ln.segs] + [[ln.segs[-1].t1 * 1000, *box(ln.segs[-1].p1)]]
        s0, sl = ln.segs[0], ln.segs[-1]
        if ln.typed is not None:
            enter = {"kind": "typewriter", "ms": ln.typed[-1] - ln.typed[0], "per_char_ms": ln.per_char}
        elif s0.fad[0]:
            enter = {"kind": "fade", "ms": s0.fad[0], "per_char_ms": None}
        else:
            enter = {"kind": "instant", "ms": 0, "per_char_ms": None}
        exit_ = {"kind": "fade", "ms": sl.fad[1]} if sl.fad[1] else {"kind": "instant", "ms": 0}

        def us(v):
            return None if v is None else frame_us(v, fps)
        return {
            "id": ln.lid, "text": ln.text, "lang": ln.lang, "font": ln.style.font, "size": ln.style.size,
            "border": ln.style.border, "shadow": ln.style.shadow, "clip_rect": list(ln.clip) if ln.clip else None,
            "enter": enter, "exit": exit_, "motion": ln.motion,
            "keyframes_us": {k: us(v) for k, v in kf.items()}, "keyframes_frame": kf,
            "motion_keyframes_us": {k: (us(v) if not isinstance(v, list) else [us(x) for x in v]) for k, v in mk.items()},
            "motion_keyframes_frame": mk,
            "track": track, "group": ln.group,
        }


def dump_json(obj) -> str:
    s = json.dumps(obj, ensure_ascii=False, indent=1)
    return re.sub(r"\[[-\d\s,]*\]", lambda mm: "[" + ", ".join(x.strip() for x in mm.group(0)[1:-1].split(",") if x.strip()) + "]", s) + "\n"


# ---------------------------------------------------------------- 编码

def encode(cfg: ClipCfg, out: Path, boxes: list[tuple[int, int, int, int]], subs: bool = True) -> str:
    """编码这一段；`subs=False` 出不带字的底图版（`bg_video`）。返回文件名。"""
    W, H, fps, N = cfg.W, cfg.H, cfg.fps, cfg.frames
    dsec = f"{(N + 3) / fps:.6f}"
    inputs: list[str] = []
    bg = cfg.bg
    if bg["kind"] == "solid":
        inputs = ["-f", "lavfi", "-i", f"color=c={bg['color']}:s={W}x{H}:r={fps}:d={dsec}"]
        graph = "[0:v]null"
    elif bg["kind"] == "gradient":
        x0, y0, x1, y1 = (0, 0, W, H) if bg["diag"] else (0, H, W, 0)
        inputs = ["-f", "lavfi", "-i", f"gradients=s={W}x{H}:r={fps}:d={dsec}:c0={bg['c0']}:c1={bg['c1']}:"
                                        f"x0={x0}:y0={y0}:x1={x1}:y1={y1}:speed=0:seed=1"]
        graph = "[0:v]null"
    elif bg["kind"] == "still":
        inputs = ["-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={fps}:d={dsec}", "-i", str(still_png(bg["still"], W, H))]
        graph = "[0:v][1:v]overlay=0:0"
    else:
        W2, H2 = round(W * 1.25) // 2 * 2, round(H * 1.25) // 2 * 2
        inputs = ["-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={fps}:d={dsec}", "-i", str(still_png(bg["still"], W2, H2))]
        graph = (f"[0:v][1:v]overlay=x='-{W2 - W}*(0.5-0.5*cos(2*PI*t/13))':"
                 f"y='-{H2 - H}*(0.5-0.5*cos(2*PI*t/19))':eval=frame")
    for x0, y0, x1, y1 in boxes:
        graph += f",drawbox=x={x0}:y={y0}:w={x1 - x0}:h={y1 - y0}:color=black@0.55:t=fill"
    graph += ",format=yuv420p" + (f",{sub_filter(cfg.cid + '.ass')}" if subs else "")
    if cfg.blur:
        graph += f",tmix=frames={cfg.blur},trim=start_frame={cfg.blur // 2},setpts=PTS-STARTPTS"
    graph += "[v]"
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", *inputs, "-filter_complex", graph, "-map", "[v]", "-frames:v", str(N),
         "-c:v", "libx264", "-preset", "fast", "-crf", str(cfg.crf), "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
         name := (f"{cfg.cid}.mp4" if subs else bg_video(cfg))], cwd=out)
    return name


def build_clip(cfg: ClipCfg, out: Path) -> tuple[ClipCfg, Builder]:
    work = TMP / "work" / cfg.set / cfg.cid
    shutil.rmtree(work, ignore_errors=True)
    b = Builder(cfg, work)
    doc, truth = b.build()
    (out / f"{cfg.cid}.ass").write_text(doc, encoding="utf-8", newline="\n")
    (out / f"{cfg.cid}.truth.json").write_text(dump_json(truth), encoding="utf-8", newline="\n")
    return cfg, b


def cmd_build(args) -> int:
    cfgs = configs(args.set)
    if args.only:
        unknown = set(args.only) - {c.cid for c in cfgs}
        if unknown:
            raise SystemExit(f"没有这些段：{sorted(unknown)}")
        cfgs = [c for c in cfgs if c.cid in args.only]
    out = Path(args.out) if args.out else ROOT / "data" / "synth" / args.set
    out.mkdir(parents=True, exist_ok=True)
    ensure_fonts()
    for c in cfgs:
        if c.bg["kind"] == "still":
            prepare_still(c.bg["still"], c.W, c.H)
        elif c.bg["kind"] == "pan":
            prepare_still(c.bg["still"], round(c.W * 1.25) // 2 * 2, round(c.H * 1.25) // 2 * 2)
    with ThreadPoolExecutor(6) as ex:
        built = list(ex.map(lambda c: build_clip(c, out), cfgs))
    for cfg, b in built:
        n_ev = sum(len(ln.segs) for ln in b.lines)
        print(f"{cfg.cid:14s} {len(b.lines):3d} 行 {n_ev:4d} 条 Dialogue  {cfg.W}x{cfg.H}@{cfg.fps}  crf{cfg.crf}"
              f"{' blur' + str(cfg.blur) if cfg.blur else ''}  底图 {cfg.bg['kind']}", flush=True)
    if not args.no_video:
        jobs = [(cfg, b, True) for cfg, b in built] + [(cfg, b, False) for cfg, b in built if bg_video(cfg)]

        def enc(job):
            cfg, b, subs = job
            name = encode(cfg, out, b.boxes, subs)
            return name, (out / name).stat().st_size
        with ThreadPoolExecutor(3) as ex:
            for name, size in ex.map(enc, jobs):
                print(f"  编码完 {name}  {size / 1e6:.1f} MB", flush=True)
    print(f"{len(built)} 段 → {out}")
    return 0


def cmd_list(args) -> int:
    cfgs = configs(args.set)
    print(f"{'id':14s} {'时长':>6s}  {'主题':10s} {'分辨率':10s} {'fps':>3s}  {'退化':12s} {'底图':18s} 效果")
    total = 0
    for c in cfgs:
        total += CLIP_MS
        bg = c.bg["kind"] + (f"({c.bg['still']})" if "still" in c.bg else "")
        deg = f"crf{c.crf}" + (f"+tmix{c.blur}" if c.blur else "")
        print(f"{c.cid:14s} {CLIP_MS / 1000:5.1f}s  {c.theme:10s} {c.W}x{c.H:<5d} {c.fps:3d}  {deg:12s} {bg:18s} {effects_summary(c)}")
    print(f"{len(cfgs)} 段，合计 {total / 60000:.1f} 分钟")
    return 0


# ---------------------------------------------------------------- selfcheck

@dataclass
class FStat:
    ink: bool
    mx: int = 0
    total: int = 0
    bbox: tuple[int, int, int, int] | None = None
    c: tuple[float, float] | None = None
    digest: bytes = b""


def render_frames(ass_path: Path, W: int, H: int, fps: int, frames: list[int]) -> dict[int, FStat]:
    lo, hi = frames[0], frames[-1]
    rel = [f - lo for f in frames]
    ranges, a = [], rel[0]
    for p, q in zip(rel, rel[1:] + [None]):
        if q is None or q != p + 1:
            ranges.append((a, p))
            if q is not None:
                a = q
    sel = "+".join(f"between(n,{x},{y})" for x, y in ranges)
    vf = f"format=gray,setpts=PTS+{lo},select='{sel}',{sub_filter(ass_path.name)}"
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={fps}:d={(hi - lo + 3) / fps:.6f}",
           "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    p = subprocess.Popen(cmd, cwd=ass_path.parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    xs, ys = np.arange(W, dtype=np.float64), np.arange(H, dtype=np.float64)
    out: dict[int, FStat] = {}
    try:
        for f in frames:
            buf = p.stdout.read(W * H)
            if len(buf) < W * H:
                break
            arr = np.frombuffer(buf, np.uint8).reshape(H, W)
            mx = int(arr.max())
            if mx == 0:
                out[f] = FStat(False)
                continue
            cols = arr.sum(0, dtype=np.int64)
            rows = arr.sum(1, dtype=np.int64)
            cx, cy = np.flatnonzero(cols), np.flatnonzero(rows)
            tot = int(cols.sum())
            out[f] = FStat(True, mx, tot, (int(cx[0]), int(cy[0]), int(cx[-1]) + 1, int(cy[-1]) + 1),
                           (float(cols @ xs) / tot, float(rows @ ys) / tot), hashlib.blake2b(buf, digest_size=16).digest())
    finally:
        p.stdout.close()
        err = p.stderr.read().decode(errors="replace")
        rc = p.wait()
    if rc != 0 or len(out) != len(frames):
        raise RuntimeError(f"selfcheck 渲 {ass_path.name} 失败（得到 {len(out)}/{len(frames)} 帧）：{err.strip()[:300]}")
    return out


def white_header(ass: str) -> str:
    head = ass.split("[Events]")[0]
    lines = []
    for ln in head.splitlines():
        if ln.startswith("Style:"):
            f = ln[len("Style:"):].split(",")
            f[3:7] = [WHITE] * 4
            ln = "Style:" + ",".join(f)
        lines.append(ln)
    return "\n".join(lines) + "\n[Events]\n" + EVENT_FORMAT + "\n"


FAD_RE = re.compile(r"\\fad\((\d+),(\d+)\)")


def ass_events(ass: str) -> list[tuple[str, int, int, str]]:
    out = []
    for ln in ass.splitlines():
        if ln.startswith("Dialogue:"):
            f = ln[len("Dialogue:"):].split(",", 9)
            out.append((f[4], parse_ass_time(f[1].strip()), parse_ass_time(f[2].strip()), ln))
    return out


def track_box(track, t_us: float):
    if t_us <= track[0][0]:
        return track[0][1:]
    for a, b in zip(track, track[1:]):
        if t_us <= b[0]:
            k = (t_us - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 1.0
            return [a[i] + (b[i] - a[i]) * k for i in range(1, 5)]
    return track[-1][1:]


def check_line(job) -> tuple[str, str, list[str], dict]:
    T, ln, evs, header, work = job
    W, H, fps = T["width"], T["height"], T["fps"]
    lid = ln["id"]
    rect = ln["clip_rect"] or T["content_rect"]
    kf, mk, track = ln["keyframes_frame"], ln["motion_keyframes_frame"], ln["track"]
    fails: list[str] = []
    stats: dict = {"kf": 0, "track_px": 0.0, "track_n": 0, "junctions": 0}
    evs = sorted(evs, key=lambda e: e[1])
    for a, b in zip(evs, evs[1:]):
        if b[1] < a[2]:
            fails.append(f"Dialogue 重叠：{ass_time(a[1])}–{ass_time(a[2])} 与 {ass_time(b[1])}–{ass_time(b[2])}")
    first, gone = kf["first"], kf["gone"]

    def tb(f):
        return track_box(track, f * 1e6 / fps)
    need: set[int] = set()

    def win(K, a, b):
        need.update(range(max(1, K - a), K + b + 1))
    for k in ("first", "full", "last_full", "gone"):
        if kf[k] is not None:
            win(kf[k], 3, 2)
    for k in ("enter_screen", "exit_screen"):
        if mk[k] is not None:
            win(mk[k], 3, 2)
    for K in mk["starts"] + mk["corners"]:
        win(K, 4, 2)
    for K in mk["stops"]:
        win(K, 3, 3)
    samples = sorted({first + round((gone - 1 - first) * i / 11) for i in range(12)})
    need.update(samples)
    if kf["full"] is not None:   # 全显段里再抽几帧，当墨迹总量的参照
        need.update(kf["full"] + round((kf["last_full"] - 1 - kf["full"]) * i / 6) for i in range(7))
    jframes = []
    for e in evs[1:]:
        F = first_frame(e[1], fps)
        jframes.append(F)
        need.update((F - 1, F, F + 1))
    frames = sorted(need)
    work.mkdir(parents=True, exist_ok=True)
    ap = work / f"{lid}.ass"
    ap.write_text(header + "".join(e[3] + "\n" for e in evs), encoding="utf-8", newline="\n")
    S = render_frames(ap, W, H, fps, frames)

    def opaque(f) -> bool:
        """这一帧落在某条 Dialogue 里、且那条的 `\\fad` 在这一帧的 alpha 是 0（最亮像素不灵，见 geo_complete）。"""
        rm = render_ms(f, fps)
        e = next((e for e in evs if e[1] <= rm < e[2]), None)
        if e is None:
            return False
        mm = FAD_RE.search(e[3])
        return fade_alpha(rm - e[1], e[2] - e[1], (int(mm[1]), int(mm[2])) if mm else (0, 0)) == 0

    def static_at(K):
        b0 = tb(K - 3)
        return all(max(abs(x - y) for x, y in zip(tb(f), b0)) < 1e-6 for f in range(K - 3, K + 4))

    def strictly_inside(s: FStat):
        x0, y0, x1, y1 = s.bbox
        return x0 > rect[0] and y0 > rect[1] and x1 < rect[2] and y1 < rect[3]

    full_tot = [S[f].total for f in S if kf["full"] is not None and kf["full"] <= f < kf["last_full"] and S[f].ink]
    ref_full = float(np.median(full_tot)) if full_tot else None

    def geo_complete(f):
        """在动时的"完整显示"：墨迹不碰可视范围的边、字都在（墨迹总量 ≥ 全显时的 98%）、完全不透明（按 `\\fad` 算）。
        不透明不能从像素读：淡入头一级 alpha 只让墨迹总量降约 0.4%，而同一行在不同亚像素位置上的总量本身离散到 0.2%（fx-dev 实测）；
        最亮像素也不灵——白字白边白影三层叠起来，低 alpha 时仍是满值。`fade_alpha` 本身由静止的淡入淡出行逐像素核过。"""
        s = S.get(f)
        if s is None or ref_full is None:
            return None
        return s.ink and strictly_inside(s) and s.total >= 0.98 * ref_full and opaque(f)

    def trans(name, K, pred, rising):
        best = None
        for f in range(K - 2, K + 3):
            p0, p1 = pred(f - 1), pred(f)
            if p0 is None or p1 is None:
                continue
            if (not p0 and p1) if rising else (p0 and not p1):
                if best is None or abs(f - K) < abs(best):
                    best = f - K
        if best is None:
            fails.append(f"{name}：真值第 {K} 帧，±2 帧内渲染上找不到这个切换")
        elif abs(best) > 1:
            fails.append(f"{name}：真值第 {K} 帧，渲染上是第 {K + best} 帧（差 {best} 帧）")
        else:
            stats["kf"] = max(stats["kf"], abs(best))

    def ink(f):
        s = S.get(f)
        return None if s is None else s.ink
    trans("first", first, ink, True)
    trans("gone", gone, ink, False)
    if mk["enter_screen"] is not None:
        trans("enter_screen", mk["enter_screen"], ink, True)
    if mk["exit_screen"] is not None:
        trans("exit_screen", mk["exit_screen"], ink, False)
    for key, rising in (("full", True), ("last_full", False)):
        K = kf[key]
        if K is None:
            continue
        if static_at(K):
            R = K + 2 if key == "full" else K - 3
            if key == "last_full" and R < kf["full"]:
                R = kf["full"]
            ref = S.get(R)

            def pred(f, ref=ref):
                s = S.get(f)
                return None if s is None or ref is None else s.digest == ref.digest
        else:
            pred = geo_complete
        trans(key, K, pred, rising)

    def cen(f):
        s = S.get(f)
        return s.c if s is not None and s.ink else None

    def moved(f):
        a, b = cen(f), cen(f - 1)
        return None if a is None or b is None else math.dist(a, b) > 0.01
    for K in mk["starts"]:
        trans("starts", K, moved, True)
    for K in mk["stops"]:
        trans("stops", K, lambda f: (None if moved(f + 1) is None else not moved(f + 1)), True)
    for K in mk["corners"]:
        t_c = K * 1e6 / fps
        i = next(i for i in range(1, len(track)) if track[i][0] >= t_c - 1e6 / fps)
        pc, pa, pn = track[i], track[i - 1], track[i + 1] if i + 1 < len(track) else track[i]
        d1 = ((pc[1] + pc[3] - pa[1] - pa[3]) / 2, (pc[2] + pc[4] - pa[2] - pa[4]) / 2)
        d2 = ((pn[1] + pn[3] - pc[1] - pc[3]) / 2, (pn[2] + pn[4] - pc[2] - pc[4]) / 2)
        d1, d2 = ((d[0] / math.hypot(*d), d[1] / math.hypot(*d)) for d in (d1, d2))   # 单位向量：两段长短不同时不偏向长的那段

        def towards2(f, d1=d1, d2=d2):
            a, b = cen(f), cen(f - 1)
            if a is None or b is None:
                return None
            v = (a[0] - b[0], a[1] - b[1])
            return v[0] * d2[0] + v[1] * d2[1] > v[0] * d1[0] + v[1] * d1[1]
        trans("corners", K, towards2, True)

    full_from = kf["full"] if ln["enter"]["kind"] == "typewriter" else first

    def track_err(f) -> float | None:
        s = S[f]
        if not s.ink or not opaque(f) or f < full_from:
            return None
        bx = tb(f)
        cl = [max(bx[0], rect[0]), max(bx[1], rect[1]), min(bx[2], rect[2]), min(bx[3], rect[3])]
        cut = [bx[0] < rect[0], bx[1] < rect[1], bx[2] > rect[2], bx[3] > rect[3]]
        if not any(cut):
            return max(abs(a - b) for a, b in zip(s.bbox, bx))
        if (cut[0] or cut[2]) and (cut[1] or cut[3]):
            return None   # 横竖都被截（斜着进出屏的角上）：露出的那块墨迹不一定伸到哪条边，没有可比的边
        # 只在一个方向上被截：比这个方向上没被截的那条边（另一方向的边取决于露出的是哪几个字形，不比）
        errs = []
        if cut[0] != cut[2]:
            errs.append(abs(s.bbox[2] - cl[2]) if cut[0] else abs(s.bbox[0] - cl[0]))
        if cut[1] != cut[3]:
            errs.append(abs(s.bbox[3] - cl[3]) if cut[1] else abs(s.bbox[1] - cl[1]))
        return max(errs) if errs else None
    worst = (0.0, None)
    for f in sorted(set(samples) | {k for k in kf.values() if k is not None and k in S}):
        if f not in S or not (first <= f < gone):
            continue
        e = track_err(f)
        if e is None:
            continue
        stats["track_n"] += 1
        if e > worst[0]:
            worst = (e, f)
    stats["track_px"] = worst[0]
    if worst[0] > 2:
        fails.append(f"track：第 {worst[1]} 帧渲出的框 {S[worst[1]].bbox} 对真值 {[round(v, 1) for v in tb(worst[1])]}，差 {worst[0]:.1f} px")
    if stats["track_n"] == 0:
        fails.append("track：没有可比的帧（都不是完全不透明）")
    ref_tot = [S[f].total for f in S if first <= f < gone and S[f].ink and opaque(f) and f >= full_from
               and (kf["full"] is not None and kf["full"] <= f < kf["last_full"])]
    ref = float(np.median(ref_tot)) if ref_tot else None
    for F in jframes:
        for f in (F - 1, F, F + 1):
            if not (first <= f < gone):
                continue
            s = S[f]
            if not s.ink:
                fails.append(f"分段交界：第 {f} 帧没有墨迹（缺帧）")
                continue
            e = track_err(f)
            if e is not None and e > 2:
                fails.append(f"分段交界：第 {f} 帧框差 {e:.1f} px")
            if ref and kf["full"] is not None and kf["full"] <= f < kf["last_full"] and opaque(f):
                r = s.total / ref
                if not 0.9 <= r <= 1.1:
                    fails.append(f"分段交界：第 {f} 帧墨迹总量是全显时的 {r:.2f} 倍")
        stats["junctions"] += 1
    return T["clip"], lid, fails, stats


def cmd_selfcheck(args) -> int:
    d = Path(args.dir)
    truths = sorted(d.glob("*.truth.json"))
    if args.only:
        truths = [p for p in truths if p.name[: -len(".truth.json")] in args.only]
    if not truths:
        raise SystemExit(f"{d} 下没有 *.truth.json")
    ensure_fonts()
    jobs, clip_fails = [], {}
    for tp in truths:
        T = json.loads(tp.read_text(encoding="utf-8"))
        ass = (d / f"{T['clip']}.ass").read_text(encoding="utf-8")
        header = white_header(ass)
        evs = ass_events(ass)
        ids = {ln["id"] for ln in T["lines"]}
        cf = clip_fails.setdefault(T["clip"], [])
        for name in sorted({e[0] for e in evs} - ids):
            cf.append(f"ASS 里有 Name = {name!r} 的 Dialogue，真值里没有这个 id")
        by = {}
        for e in evs:
            by.setdefault(e[0], []).append(e)
        work = TMP / "selfcheck" / d.name / T["clip"]
        shutil.rmtree(work, ignore_errors=True)
        for ln in T["lines"]:
            if ln["id"] not in by:
                cf.append(f"{ln['id']}：ASS 里没有它的 Dialogue")
                continue
            jobs.append((T, ln, by[ln["id"]], header, work))
    results: dict[str, list] = {}
    with ThreadPoolExecutor(8) as ex:
        for clip, lid, fails, st in ex.map(check_line, jobs):
            results.setdefault(clip, []).append((lid, fails, st))
    n_fail = 0
    for clip in sorted(clip_fails):
        rs = results.get(clip, [])
        bad = [(lid, f) for lid, fs, _ in rs for f in fs] + [("-", f) for f in clip_fails[clip]]
        kfmax = max((st["kf"] for _, _, st in rs), default=0)
        trmax = max((st["track_px"] for _, _, st in rs), default=0)
        ntr = sum(st["track_n"] for _, _, st in rs)
        nj = sum(st["junctions"] for _, _, st in rs)
        print(f"{clip:14s} {len(rs):3d} 行  关键帧最大差 {kfmax} 帧  track 比了 {ntr} 帧、最大差 {trmax:.1f} px  "
              f"分段交界 {nj} 处  {'通过' if not bad else f'**{len(bad)} 项不过**'}", flush=True)
        for lid, f in bad:
            print(f"    {clip} {lid}  {f}")
        n_fail += len(bad)
    print(f"\n{len(clip_fails)} 段、{len(jobs)} 行；" + ("全部通过" if not n_fail else f"**{n_fail} 项不过**"))
    return 1 if n_fail else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="生成一个集")
    b.add_argument("set", choices=sorted(SETS))
    b.add_argument("--out", help="输出目录（默认 <数据根>/data/synth/<集名>）")
    b.add_argument("--only", nargs="+", metavar="CLIP_ID")
    b.add_argument("--no-video", action="store_true", help="只出 ASS 和真值，不编码视频")
    s = sub.add_parser("selfcheck", help="逐行真渲核真值")
    s.add_argument("dir")
    s.add_argument("--only", nargs="+", metavar="CLIP_ID")
    li = sub.add_parser("list", help="列出一个集的各段")
    li.add_argument("set", choices=sorted(SETS))
    args = ap.parse_args()
    priority.lower()        # build 同时 6 路构建、3 路编码，selfcheck 8 路真渲：会把 CPU 吃满（`flowocr.priority`）
    return {"build": cmd_build, "selfcheck": cmd_selfcheck, "list": cmd_list}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
