"""文字效果评测：合成集（`fxsynth.py` 产的 `data/synth/<集>/`）和真实素材（集名 `fx-real`，读帧标的真值在 `data/gt/fxreal/`，
schema `fxreal/1`）上跑管线、按真值逐行打分（text-fx 计划"尺"那一节）。真实素材只打配对、拆散、误并、字准、效果判对和四个关键帧
（被切片截断的一端不打；时刻精度 0.1 s，按秒报），不打轨迹、运动关键帧、复刻；它只标了带效果的字，配不上的事件除了碎片都记"未标"、不算幽灵。

    hw status && python dev_tools/pyrun.py dev_tools/fx_eval.py pipeline fx-dev --arm base [--clips id…] [--obs-tag base] [--stage1=--no-rec-vertical] [-- 建轨参数]
    python dev_tools/pyrun.py dev_tools/fx_eval.py score fx-dev --arm base [--clips id…] [--out x.jsonl] [--replica] [--sampled]
    python dev_tools/pyrun.py dev_tools/fx_eval.py manifest fx-dev            # 写 data/eval/fx-dev.json（evalset 的清单）
    python dev_tools/evalset.py compare a.jsonl b.jsonl                       # 比臂：只在两臂都配上的真值上比

**pipeline**：每段阶段 1（`run_ocr2`，obs 在 `tmp/fxeval/obs/<obs-tag>/<集>/<段>.jsonl`，视频的 sha256 和阶段 1 代码
（`src/flowocr/extract` 的树 + 未提交改动的摘要）和 `--stage1` 给的阶段 1 参数都没变才复用；视频没变、代码变了就报错，换 `--obs-tag` 或加 `--refresh-obs`）
→ 阶段 2（`build_tracks`，产物在 `tmp/fxeval/<臂>/<集>/<段>/`，`--` 之后是臂参数）→ 阶段 3+4（`render --preset default_all --force`：
纯运动的样例没有主轨，`default_main` 会报错退出（新 `default` 会退化成只出 `default_all`））。底图是真实画面的合成段，另把底图版视频（真值 `background.video`）跑一遍阶段 1–2
（阶段 1 共用 `tmp/fxeval/obs/bgref/`，阶段 2 用这条臂的参数建到 `tmp/fxeval/<臂>/<集>/<段>/bg/`），当"底图自带的字"的参照。路径都在数据根下。
阶段 1 用 GPU，本命令不调 `hw`：调用方在外面 `hw status && …` 链上。哪一步失败就报出段和日志、接着跑下一段，最后非零退出。

**score**：每条真值一条 `evalset` 记录（尺 `fx`，`sample` = `<集>/<段>`，`item` = 真值行 id，`kind` = 段的主题，判定 配上 / 漏检 / 未测），
每段一条计数记录（`count: true`：幽灵、碎片、底图字、未标、误并）；写 jsonl、印表。比臂走 `evalset.py compare`（`compare_report` 在本文件）。

**横滚按一次连续滚动打分**（D2：屏上空了才断，产出一次滚动一条事件）：同一条带里在屏时段首尾相叠的几句并成一条伪真值行
（id 是各句 id 用 `+` 连起来；文本拼起来；首字出现取第一句的、完全消失取最后一句的；整段框是第一句左沿到最后一句右沿，区间外按匀速外推）。

尺（真值 `fxsynth/1`；时刻误差按真值的 fps 换成帧，带符号 = 产出 − 真值）：

| 尺 | 怎么算 |
| --- | --- |
| 配对 | 时间重叠（事件 `[t_start, t_end)` 对真值 `[first, gone)`）+ 重叠时段里抽 3–41 个时刻（含两端、约每 0.25 s 一个），至少一处两框相交或中心相距 < 2 个字高（真值框和可视范围求交，看不见的部分不算）+ 文本相容（NFKC、去空白后一方包含另一方且短的 ≥3 字；短的 ≥5 字时容 `len // 10`、至少 1 个字读错——横滚、截断的碎片；或字准 ≥0.5；产出是不足 3 字的子串时不配）。一个事件配上几行时先归最像的一行（字准、重叠时长、距离），别的行要在事件文本去掉已认领那段后的部分里完整出现才也算配上 |
| 漏检 / 拆散 / 误并 | 没配上事件的真值行 / 配上 ≥2 个事件的行（分布 2、3、4+）/ 配上 ≥2 条真值的事件（其中同一 `group` 的单列） |
| 配不上的事件 | 碎片（落在某行的框里、文本完整出现在那行里）、底图字（底图版视频上同处读到同样的字：静帧底图不看时间，平移底图差 1 s 以内）、未标（真实素材）、其余是幽灵 |
| 字准 | 配上的事件里最好的：`1 − 编辑距离 / 真值字数`，下限 0 |
| 效果判对 | 进场看 `t_start` 最早那个事件所在的字幕稿行（`tw` → typewriter，`\\fad(a,·)` a 超过 2 个原生帧 → fade，否则 instant）；退场看 `t_end` 最晚那个事件的行（`\\fad(·,b)`，同一个门）；运动：`scrolling` → 横滚，`moving` → 轨迹各段的纵向位移累加大于横向是纵移、否则横移，都没有 → 静止（真值同一口径，按整句框） |
| 时刻 | `first` ← 最早的 `t_start`；`gone` ← 最晚的 `t_end`（`t_end_how` 是 open / moving 的记"未量出"）；`full` ← 最早那个事件的 `t_full`（`--sampled`：`t_full_sampled`）；`last_full` ← 最晚那个的 `t_full_end`；缺的记"未测"。运动关键帧：进屏 = first、出屏 = gone；起动 / 停下 / 拐弯从配上的事件连成的轨迹里找（相邻两点速度 < 0.6 字高/s 或位移 < 0.1 字高算静止，起动 / 停下取交界点本身），真值每个时刻配 ±1 s 内最近的同类产出时刻（一对一），配不上记"漏"，产出里没配上的记"多报" |
| 轨迹 | 非静止的行：`[first, gone)` 的每个原生帧上，覆盖它的配上事件的框（有 `boxes` 插值，否则 `box`；几个同时覆盖取离真值最近的）中心对真值整句框中心的距离 ÷ 字高：中位、95 分位、覆盖率；逐帧的偏移存进记录，比臂只在两臂都覆盖的帧上比 |
| 复刻（`--replica`） | 生成器 ASS 里这一行的 Dialogue 对叠加 ASS 里这一行事件那几组的 `fo-fx` 生成行（去底板），黑底上 libass 逐帧渲（从视频的帧格上起）：可见一致率、墨迹框中心偏移 ÷ 字高（中位、95 分位）、归一化墨迹量曲线差、左右沿推进曲线差（只给静止的行） |

字高 = 真值 `track` 框高的中位。门槛都是模块常量（`PAIR_*`、`STILL_V`、`CORNER_DEG`、`MOTION_TOL_US`、`INK_THR`）。
真实素材的时刻按秒报、按 ≤0.1 / ≤0.3 / ≤1 / >1 s 分档（真值精确到 0.1 s）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections import Counter
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / "dev_tools"))
sys.path.insert(0, str(CODE / "src"))
from flowocr.artifacts.evalkit import median, pctl  # noqa: E402
from flowocr.paths import data_root  # noqa: E402
from flowocr.typeset import assfile  # noqa: E402
from typewriter_eval import BINS  # noqa: E402

SUITE = "fx"
SCHEMA = "fxsynth/1"
REAL_SCHEMA = "fxreal/1"
REAL_SET = "fx-real"
"""真实素材的集：真值在 `data/gt/fxreal/`（读帧标的，时刻精度 0.1 s，框是可见部分的粗框），视频是真值的 `video`，相对真值所在目录（`../../media/…`，数据根的 `data/media/`）。"""
PRODUCTS = "tmp/fxeval"
MATCHED, MISSED = "配上", "漏检"
UNMEASURED = "未测"          # 产物没给这一项（也是 evalset 里"产物不在"的判定）
OPEN = "未量出"              # 完全消失的事件 t_end_how 是 open / moving：终点只是采样级的下界
LOST = "漏"                  # 运动关键帧配不上产出
GROUPED = "成组"             # 复刻：这一行的事件和别的行的事件并在同一组叠加行里
NO_LINE = "无行"             # 字幕稿 / 叠加里找不到这个事件的行

PAIR_STEP_US = 250_000
PAIR_MAX_SAMPLES = 41
PAIR_NEAR_H = 2.0
PAIR_ACC = 0.5
PAIR_MIN_CONTAIN = 3
PAIR_FUZZY_MIN = 5            # 子串容错的最短长度（同横滚拼接的重叠容错门）
STILL_V = 0.6                # 轨迹相邻两点的中心速度 < 0.6 字高/s 算静止（按速度：精确关键帧紧挨着采样点时，短的运动段位移也小）
STILL_MIN_H = 0.1            # 且位移 < 0.1 字高也算静止：OCR 框 1–2 px 的抖动在相隔一帧的两点间折成速度会超过上面的门；
                             # 例外是和相邻在动段同向、位移合乎它的速度的短段（贴着采样点写的精确起动 / 停下 / 拐弯点），算在动；
                             # 代价：沿运动方向的 1–2 px 抖动恰好挨着在动段时，起动 / 停下最多错 1 帧
CORNER_DEG = 15.0            # 和生成器真值的拐弯定义同一个门
MOTION_TOL_US = 1_000_000
INK_THR = 16
FADE_MIN_FR = 2.0             # 效果判对：淡入 / 淡出 ≤2 个原生帧看不出来，算即时（回抠在即时消失的字上常量出 1–2 帧的过渡）；时刻误差照量
REPLICA_PAD_S = 0.5

KEYS = (("first", "首字出现"), ("full", "全字出现"), ("last_full", "完全显示结束"), ("gone", "完全消失"))
MKEYS = (("enter_screen", "进屏"), ("exit_screen", "出屏"), ("starts", "起动"), ("stops", "停下"), ("corners", "拐弯"))
ENTERS = ("instant", "typewriter", "fade")
EXITS = ("instant", "fade")
MOTIONS = ("静止", "横移", "纵移", "横滚")
"""运动判对的四类：横移 / 纵移按首末两点的主方向分（真值和产出同一口径；上滑渐隐、上下平移的弹幕都算纵移），横滚是 `scrolling`。"""
REAL_BG = ("still", "pan")
REAL_BINS = (("≤0.1s", 0.1 + 1e-6), ("≤0.3s", 0.3 + 1e-6), ("≤1s", 1.0 + 1e-6), (">1s", float("inf")))
"""真实素材的时刻按秒分档：真值读帧精确到 0.1 s（首字出现记成第一个看得见字的 0.1 s 格点，系统性偏晚 0–1 格）。"""
GHOST_KEYS = ("幽灵", "碎片", "底图字", "未标")
"""配不上真值的事件分四类：碎片（落在某行的框里、文本是那行的子串）、底图字（底图版视频上同时同处读到同样的字）、
未标（真实素材：只标了带效果的字，不知道是不是幽灵）、其余是幽灵。"""


# ---- 几何 ---------------------------------------------------------------------------------------------------------
def lerp_box(pts: list, t: float) -> list[float]:
    """`pts` = [(t, [x0, y0, x1, y1]), …]（时刻递增）；区间外取端点。"""
    if t <= pts[0][0]:
        return list(pts[0][1])
    if t >= pts[-1][0]:
        return list(pts[-1][1])
    lo, hi = 0, len(pts) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if pts[mid][0] <= t:
            lo = mid
        else:
            hi = mid
    (ta, a), (tb, b) = pts[lo], pts[hi]
    w = (t - ta) / (tb - ta) if tb > ta else 0.0
    return [a[i] + (b[i] - a[i]) * w for i in range(4)]


def lerp_box_ext(pts: list, t: float) -> list[float]:
    """同 `lerp_box`，区间外按首 / 末两点线性外推（横滚的整段框：同一次滚动里各句同速）。"""
    if len(pts) >= 2 and (t < pts[0][0] or t > pts[-1][0]):
        (ta, a), (tb, b) = (pts[0], pts[1]) if t < pts[0][0] else (pts[-2], pts[-1])
        w = (t - ta) / (tb - ta) if tb > ta else 0.0
        return [a[i] + (b[i] - a[i]) * w for i in range(4)]
    return lerp_box(pts, t)


def span(L: dict) -> tuple[float, float]:
    """这一行在屏的时段 [首字出现, 完全消失)；真实素材被切片截断的一端不打时刻，但区间照样用 `span_us`。"""
    kf = L["keyframes_us"]
    return tuple(L.get("span_us") or (kf["first"], kf["gone"]))


def track_pts(L: dict) -> list:
    return [(p[0], p[1:5]) for p in L["track"]]


def event_box(e: dict, t: float) -> list[float]:
    """事件在 t 的框：有 `boxes` 线性插值（区间外取端点），否则 `box`。"""
    if e.get("boxes"):
        return lerp_box([(p[0], p[1]) for p in e["boxes"]], t)
    return list(e["box"])


def intersect(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return [x0, y0, x1, y1] if x0 < x1 and y0 < y1 else None


def center(b) -> tuple[float, float]:
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def cdist(a, b) -> float:
    (ax, ay), (bx, by) = center(a), center(b)
    return math.hypot(ax - bx, ay - by)


def char_h(L: dict) -> float:
    return median([p[4] - p[2] for p in L["track"]])


def view_of(truth: dict, L: dict) -> list[float]:
    return list(L.get("clip_rect") or truth.get("content_rect") or [0, 0, truth["width"], truth["height"]])


# ---- 文本 ---------------------------------------------------------------------------------------------------------
def norm(t: str) -> str:
    """全角半角统一（NFKC）、去空白。"""
    return "".join(unicodedata.normalize("NFKC", t).split())


def edit_distance(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def char_acc(truth: str, got: str) -> float:
    t = norm(truth)
    if not t:
        return 0.0
    return max(0.0, 1 - edit_distance(t, norm(got)) / len(t))


def infix_span(short: str, long_: str) -> tuple[int, int, int]:
    """`short` 对 `long_` 里最像的那一段：(编辑距离, 起, 止)（半全局对齐：`long_` 两头不计罚）。"""
    prev = [(0, j) for j in range(len(long_) + 1)]          # (代价, 这条对齐在 long_ 里的起点)
    for i, cs in enumerate(short, 1):
        cur = [(i, 0)]
        for j, cl in enumerate(long_, 1):
            cur.append(min((prev[j][0] + 1, prev[j][1]), (cur[j - 1][0] + 1, cur[j - 1][1]),
                           (prev[j - 1][0] + (cs != cl), prev[j - 1][1])))
        prev = cur
    j = min(range(len(prev)), key=lambda j: prev[j][0])
    return prev[j][0], prev[j][1], j


def infix_distance(short: str, long_: str) -> int:
    return infix_span(short, long_)[0]


def fuzzy_in(short: str, long_: str) -> tuple[int, int] | None:
    """`short`（已 `norm`）在 `long_` 里完整出现的位置 [起, 止)：≥`PAIR_FUZZY_MIN` 字容 `len // 10`（至少 1）个字读错，更短的要精确。"""
    if not short or len(short) > len(long_):
        return None
    d, a, b = infix_span(short, long_)
    return (a, b) if d <= (max(1, len(short) // 10) if len(short) >= PAIR_FUZZY_MIN else 0) else None


def text_ok(truth: str, got: str) -> bool:
    """短的一方 ≥3 字、是长的一方的子串就算相容；≥`PAIR_FUZZY_MIN` 字时容 `len // 10`（至少 1）个字读错
    （横滚、截断的碎片只读到整句的一段，读错 1 个字就不再是子串，字准又远低于门槛）。否则看字准。
    产出是真值的子串、但不足 3 字的不相容（否则 2 字碎片对 3–4 字的行按字准配得上、对长句配不上，口径不一）。"""
    a, b = norm(truth), norm(got)
    if len(b) < PAIR_MIN_CONTAIN and b != a and b in a:      # 不足 3 字的碎片不配（不论整句多长），记"碎片"
        return False
    short, long_ = sorted((a, b), key=len)
    if len(short) >= PAIR_MIN_CONTAIN and short in long_:
        return True
    if len(short) >= PAIR_FUZZY_MIN and infix_distance(short, long_) <= max(1, len(short) // 10):
        return True
    return char_acc(truth, got) >= PAIR_ACC


# ---- 配对 ---------------------------------------------------------------------------------------------------------
def sample_times(a: float, b: float) -> list[float]:
    n = min(PAIR_MAX_SAMPLES, max(3, math.ceil((b - a) / PAIR_STEP_US) + 1))
    return [a + (b - a) * k / (n - 1) for k in range(n)]


def near(truth: dict, L: dict, e: dict) -> bool:
    """时间重叠、重叠时段里至少一处两框相交或中心相距 < `PAIR_NEAR_H` 字高。两边都用看得见的部分：真值框和它的可视范围求交，
    产出的框和画面、横滚的再和它自己的条带求交（整句虚框伸出条带的那截看不见，拿它配会认领条带外同高处的同文）。"""
    from flowocr.artifacts.tracksio import visible
    f, g = span(L)
    a, b = max(e["t_start"], f), min(e["t_end"], g)
    if a >= b:
        return False
    pts, view, h = track_pts(L), view_of(truth, L), char_h(L)
    for t in sample_times(a, b):
        lb = intersect(lerp_box(pts, t), view)
        if lb is None:
            continue
        eb = visible(e, event_box(e, t), (truth["width"], truth["height"]))
        if eb is None:
            continue
        if intersect(lb, eb) or cdist(lb, eb) < PAIR_NEAR_H * h:
            return True
    return False


def pairs(truth: dict, L: dict, e: dict) -> bool:
    return near(truth, L, e) and text_ok(L["text"], e["text"])


def settle(truth: dict, events: list[dict], pm: dict[str, list[int]]) -> dict[str, list[int]]:
    """一个事件配上几行时（相邻条目文本互相包含、相邻道的同文弹幕）：先归最像的一行（字准高、重叠久、离得近）；
    别的行要在事件文本里去掉已认领那段之后的部分里完整出现（`fuzzy_in`），才也算配上——那才是真误并。
    最像的那行不在事件文本里完整出现（事件是它的碎片）时，整个事件归它。"""
    lines = {L["id"]: L for L in truth["lines"]}
    by_ev: dict[int, list[str]] = {}
    for lid, ids in pm.items():
        for i in ids:
            by_ev.setdefault(i, []).append(lid)
    for i, lids in by_ev.items():
        if len(lids) < 2:
            continue
        e = events[i]

        def rank(lid):
            L = lines[lid]
            f, g = span(L)
            a, b = max(e["t_start"], f), min(e["t_end"], g)
            t = (a + b) / 2
            return -char_acc(L["text"], e["text"]), -(b - a), cdist(lerp_box(track_pts(L), t), event_box(e, t)) / char_h(L)
        txt = list(norm(e["text"]))
        keep: list[str] = []
        for lid in sorted(lids, key=rank):
            c = fuzzy_in(norm(lines[lid]["text"]), "".join(txt))
            if c is None and keep:
                continue
            keep.append(lid)
            a, b = c or (0, len(txt))
            txt[a:b] = ["\0"] * (b - a)
        for lid in lids:
            if lid not in keep:
                pm[lid].remove(i)
    return pm


def pair_all(truth: dict, events: list[dict]) -> dict[str, list[int]]:
    """真值行 id -> 配上的事件下标（按 t_start 排），一个事件配上几行的按 `settle` 认领。"""
    pm = {L["id"]: sorted((i for i, e in enumerate(events) if pairs(truth, L, e)),
                          key=lambda i: (events[i]["t_start"], i)) for L in truth["lines"]}
    return settle(truth, events, pm)


def is_fragment(truth: dict, L: dict, e: dict) -> bool:
    """配不上的事件落在这一行的框里、文本完整出现在这一行里（读到的一两个字、读错的半句）。"""
    g = norm(e["text"])
    return bool(g) and near(truth, L, e) and fuzzy_in(g, norm(L["text"])) is not None


BG_SLACK_US = {"still": None, "pan": 1_000_000}
"""底图字的时间容差：静帧底图上的字一直在原处，不看时间；平移底图差 1 s 以内。两份视频编码不同，OCR 对底图字时读时不读。"""


def same_text_at(b: dict, e: dict, slack_us: float | None) -> bool:
    """底图版视频上的事件 `b` 和事件 `e`：时间相距不超过 `slack_us`（None 不看时间）、同一时刻（`e` 的中点，落到 `b` 的区间里）
    两框相交、文本一方含另一方或字准 ≥0.5。"""
    if slack_us is not None and (b["t_start"] - slack_us >= e["t_end"] or e["t_start"] >= b["t_end"] + slack_us):
        return False
    t = (e["t_start"] + e["t_end"]) / 2
    if not intersect(event_box(b, min(max(t, b["t_start"]), b["t_end"])), event_box(e, t)):
        return False
    x, y = norm(b["text"]), norm(e["text"])
    return bool(x and y) and (x in y or y in x or char_acc(b["text"], e["text"]) >= PAIR_ACC)


# ---- 横滚：一次连续滚动并成一条 ------------------------------------------------------------------------------------
def band_y(L: dict) -> float:
    return median([(p[2] + p[4]) / 2 for p in L["track"]])


def scroll_runs(truth: dict) -> dict:
    """横滚（motion = marquee）的行按"一次连续的滚动"并成一条（D2：屏上空了才断；产出一次滚动一条事件）：
    同一条带（同 `clip_rect`、纵向中心差 < 1 字高）里在屏时段首尾相叠的几句是一次滚动。只一句的不变。"""
    runs: list[list[dict]] = []
    for L in sorted((L for L in truth["lines"] if L["motion"] == "marquee"), key=lambda L: span(L)[0]):
        r = next((r for r in runs if r[-1].get("clip_rect") == L.get("clip_rect") and abs(band_y(r[-1]) - band_y(L)) < char_h(L)
                  and span(L)[0] < max(span(x)[1] for x in r)), None)
        if r:
            r.append(L)
        else:
            runs.append([L])
    first = {id(r[0]): run_line(truth, r) for r in runs if len(r) >= 2}
    rest = {id(L) for r in runs if len(r) >= 2 for L in r[1:]}
    return {**truth, "lines": [first.get(id(L), L) for L in truth["lines"] if id(L) not in rest]}


def run_line(truth: dict, ms: list[dict]) -> dict:
    """一次滚动的伪真值行：文本是各句拼起来，首字出现取第一句的、完全消失取最后离开的那句的，全字出现 / 完全显示结束没有；
    框：合成集取各句整句框（区间外线性外推）的并，即第一句的左沿到最后一句的右沿；真实素材的框是可见部分，取当时在屏的几句的并。"""
    a, z = ms[0], max(ms, key=lambda L: span(L)[1])
    real = truth.get("real", False)
    track = []
    for t in sorted({p[0] for L in ms for p in L["track"]}):
        bs = ([lerp_box(track_pts(L), t) for L in ms if span(L)[0] <= t <= span(L)[1]] if real
              else [lerp_box_ext(track_pts(L), t) for L in ms])
        if bs:
            track.append([t, min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)])
    mka, mkz = a.get("motion_keyframes_us"), z.get("motion_keyframes_us") or {}
    fa, fz = a.get("keyframes_frame") or {}, z.get("keyframes_frame") or {}
    mk = None if mka is None else {   # 真实素材没有运动关键帧
        "enter_screen": mka.get("enter_screen"), "exit_screen": mkz.get("exit_screen"),
        **{k: sorted(x for L in ms for x in (L.get("motion_keyframes_us") or {}).get(k) or []) for k in ("starts", "stops", "corners")}}
    return {**a, "id": "+".join(L["id"] for L in ms), "members": [L["id"] for L in ms], "text": " ".join(L["text"] for L in ms),
            "exit": z["exit"], "group": None, "span_us": (span(a)[0], span(z)[1]), "track": track,
            "keyframes_us": {"first": a["keyframes_us"]["first"], "full": None, "last_full": None, "gone": z["keyframes_us"]["gone"]},
            "keyframes_frame": {"first": fa.get("first"), "full": None, "last_full": None, "gone": fz.get("gone")},
            "motion_keyframes_us": mk}


# ---- 字幕稿 / 叠加 ASS --------------------------------------------------------------------------------------------
ASS_TIME = re.compile(r"(\d+):(\d+):(\d+)\.(\d+)")
FAD = re.compile(r"\\fad\(\s*(\d+)\s*,\s*(\d+)\s*\)")


def ass_us(s: str) -> int:
    h, m, sec, cs = ASS_TIME.fullmatch(s.strip()).groups()
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * 1_000_000 + int(cs.ljust(2, "0")[:2]) * 10_000


def event_rows(text: str, kinds=("Dialogue",)) -> list[tuple[int, assfile.Row]]:
    """`[Events]` 里的行：(在这一节 `lines` 里的下标, 行)。"""
    doc = assfile.loads(text)
    sec = doc.section("Events")
    names = assfile.format_of(sec) if sec else None
    if not names:
        return []
    return [(k, r) for k, r in ((k, assfile.parse_row(ln, names, kinds)) for k, ln in enumerate(sec.lines)) if r is not None]


def ass_rows(text: str, kinds=("Dialogue",)) -> list[assfile.Row]:
    return [r for _, r in event_rows(text, kinds)]


def fo_of(effect: str) -> dict:
    eff = effect.split("|", 1)[1] if effect.startswith("fo-src|") else effect
    return assfile.parse_fo(eff) or {}


def ev_ids(params: dict) -> list[int]:
    v = params.get("ev")
    return [int(x) for x in v.split()] if isinstance(v, str) else []


def script_index(text: str) -> dict[int, list[dict]]:
    """字幕稿：事件 id -> 含它的行 `{start, end, tw, fad: (a, b) | None}`。"""
    out: dict[int, list[dict]] = {}
    for r in ass_rows(text):
        p = fo_of(r.get("Effect"))
        m = FAD.search(r.get("Text"))
        line = {"start": ass_us(r.get("Start")), "end": ass_us(r.get("End")), "tw": "tw" in p,
                "fad": (int(m[1]), int(m[2])) if m else None}
        for i in ev_ids(p):
            out.setdefault(i, []).append(line)
    return out


def enter_of(line: dict | None, fps: float) -> str:
    if line is None:
        return NO_LINE
    if line["tw"]:
        return "typewriter"
    return "fade" if line["fad"] and line["fad"][0] * fps / 1000 > FADE_MIN_FR else "instant"


def exit_of(line: dict | None, fps: float) -> str:
    if line is None:
        return NO_LINE
    return "fade" if line["fad"] and line["fad"][1] * fps / 1000 > FADE_MIN_FR else "instant"


def main_dir(boxes: list) -> str:
    """按各段的 |dx|、|dy| 累加分横移 / 纵移（折线、走走停停回到起点附近时，首末两点的方向是任意的）。"""
    cs = [center(b) for b in boxes]
    dx = sum(abs(q[0] - p[0]) for p, q in zip(cs, cs[1:]))
    dy = sum(abs(q[1] - p[1]) for p, q in zip(cs, cs[1:]))
    return "纵移" if dy > dx else "横移"


def motion_of(evs: list[dict]) -> str:
    if any("scrolling" in e.get("flags", []) for e in evs):
        return "横滚"
    mv = [e for e in evs if "moving" in e.get("flags", []) and e.get("boxes")]
    if not mv:
        return "横移" if any("moving" in e.get("flags", []) for e in evs) else "静止"
    return main_dir([b for _, b in chain(mv)])


def truth_motion(L: dict, real: bool) -> str:
    """真值的运动类：和 `motion_of` 同一口径（横移 / 纵移按整句框各段位移累加的主方向）；真实素材的框是可见部分，按标注的类。"""
    if L["motion"] == "static":
        return "静止"
    if L["motion"] == "marquee":
        return "横滚"
    if real:
        return "纵移" if L["motion"] == "vscroll" else "横移"
    return main_dir([p[1:5] for p in L["track"]])


# ---- 运动关键帧 ---------------------------------------------------------------------------------------------------
def chain(evs: list[dict]) -> list[tuple[float, list]]:
    """配上的事件连成一条轨迹：有 `boxes` 取它的点，没有取 `(t_start, box)`、`(t_end, box)`；按时刻排，同一时刻只留一个。"""
    pts = []
    for e in evs:
        pts += [(p[0], p[1]) for p in e["boxes"]] if e.get("boxes") else [(e["t_start"], e["box"]), (e["t_end"], e["box"])]
    out: list = []
    for t, b in sorted(pts, key=lambda p: p[0]):
        if not out or t > out[-1][0]:
            out.append((t, list(b)))
    return out


def motion_points(pts: list, h: float) -> dict[str, list[float]]:
    """相邻两点中心速度 < `STILL_V` 字高/s 或位移 < `STILL_MIN_H` 字高算静止段；静止 -> 运动是起动、运动 -> 静止是停下，时刻取交界点本身（最后一个静止点 /
    第一个停下的点：产出把精确的起动、停下写成轨迹点时误差是 0，只有采样点时差到相邻采样点）。前提：轨迹点大致相隔一个采样
    间隔，只有精确关键帧挨着采样点；逐帧写的 `boxes[]` 里慢速运动的每一段都不到位移下限，会全判成静止（要支持就改成位移累计过下限）；拐弯 = 两段运动之间、方向夹角 >
    `CORNER_DEG` 的那个点。"""
    out = {"starts": [], "stops": [], "corners": []}
    if len(pts) < 2:
        return out
    cs = [center(b) for _, b in pts]
    vec = [(cs[i + 1][0] - cs[i][0], cs[i + 1][1] - cs[i][1]) for i in range(len(pts) - 1)]
    dt = [(pts[i + 1][0] - pts[i][0]) / 1e6 for i in range(len(pts) - 1)]
    d = [math.hypot(*v) for v in vec]
    moving = [d[i] >= max(STILL_V * h * dt[i], STILL_MIN_H * h) for i in range(len(vec))]

    def follows(i, j) -> bool:
        """短段 i 和在动段 j 同向（夹角 ≤ `CORNER_DEG`）、位移合乎 j 的速度（差不到一半加 0.02 字高）。"""
        if not (0 <= j < len(vec)) or not moving[j] or not d[i] or not dt[j]:
            return False
        cosang = (vec[i][0] * vec[j][0] + vec[i][1] * vec[j][1]) / (d[i] * d[j])
        expect = d[j] / dt[j] * dt[i]
        return cosang >= math.cos(math.radians(CORNER_DEG)) and abs(d[i] - expect) <= 0.5 * expect + 0.02 * h
    moving = [m or (d[i] >= STILL_V * h * dt[i] and (follows(i, i - 1) or follows(i, i + 1))) for i, m in enumerate(moving)]
    for k in range(1, len(moving)):
        if not moving[k - 1] and moving[k]:
            out["starts"].append(pts[k][0])
        elif moving[k - 1] and not moving[k]:
            out["stops"].append(pts[k][0])
        elif moving[k - 1] and moving[k]:
            v1 = (cs[k][0] - cs[k - 1][0], cs[k][1] - cs[k - 1][1])
            v2 = (cs[k + 1][0] - cs[k][0], cs[k + 1][1] - cs[k][1])
            cosang = (v1[0] * v2[0] + v1[1] * v2[1]) / (math.hypot(*v1) * math.hypot(*v2))
            if math.degrees(math.acos(max(-1.0, min(1.0, cosang)))) > CORNER_DEG:
                out["corners"].append(pts[k][0])
    return out


def match_times(truth_ts: list[float], got_ts: list[float], conv) -> list:
    """真值每个时刻配 ±`MOTION_TOL_US` 内最近的产出时刻（一对一，按差的绝对值从小到大贪心）；配不上的记 `LOST`。
    `conv`：微秒差 -> 报的单位（合成集是帧）。"""
    cand = sorted((abs(g - t), i, j) for i, t in enumerate(truth_ts) for j, g in enumerate(got_ts) if abs(g - t) <= MOTION_TOL_US)
    res: list = [LOST] * len(truth_ts)
    used: set[int] = set()
    for _, i, j in cand:
        if res[i] == LOST and j not in used:
            res[i] = conv(got_ts[j] - truth_ts[i])
            used.add(j)
    return res


# ---- 时刻 ---------------------------------------------------------------------------------------------------------
def fr(err_us: float, fps: float) -> float:
    return round(err_us * fps / 1e6, 2)


def bins_of(unit: str):
    return REAL_BINS if unit == "s" else BINS


def bin_of(v: float, unit: str = "帧") -> str:
    return next(name for name, ub in bins_of(unit) if abs(v) <= ub)


def keyframes(L: dict, evs: list[dict], conv, sampled: bool) -> dict:
    """四个关键帧和运动关键帧的误差（`conv`：微秒差 -> 报的单位）。运动关键帧（合成集、非静止的行）另记每类的多报
    （`<类>_extra` = 产出里没配上真值的点数：碎成静止片段的阶梯每一级都产出一对起动 / 停下）。"""
    kf = L["keyframes_us"]
    e0 = min(evs, key=lambda e: e["t_start"])
    e1 = max(evs, key=lambda e: e["t_end"])
    open_end = e1.get("t_end_how") in ("open", "moving")
    got = {"first": e0["t_start"], "gone": None if open_end else e1["t_end"],
           "full": e0.get("t_full_sampled") if sampled else e0.get("t_full"),
           "last_full": None if sampled else e1.get("t_full_end")}
    out = {}
    for k, _ in KEYS:
        if kf.get(k) is None:
            continue
        if k == "gone" and open_end:
            out[k] = OPEN
        else:
            out[k] = UNMEASURED if got[k] is None else conv(got[k] - kf[k])
    mk = L.get("motion_keyframes_us")
    if mk is None:              # 真实素材不打运动关键帧
        return out
    if mk.get("enter_screen") is not None:
        out["enter_screen"] = conv(e0["t_start"] - mk["enter_screen"])
    if mk.get("exit_screen") is not None:
        out["exit_screen"] = OPEN if open_end else conv(e1["t_end"] - mk["exit_screen"])
    if L["motion"] != "static":
        got_m = motion_points(chain(evs), char_h(L))
        for k in ("starts", "stops", "corners"):
            res = match_times(list(mk.get(k) or []), got_m[k], conv)
            if mk.get(k):
                out[k] = res
            out[f"{k}_extra"] = len(got_m[k]) - sum(x != LOST for x in res)
    return out


def trajectory(L: dict, evs: list[dict], fps: float) -> dict:
    kf = L["keyframes_us"]
    pts, h = track_pts(L), char_h(L)
    kfr = L.get("keyframes_frame") or {}
    n = (kfr["gone"] - kfr["first"] if kfr.get("gone") is not None and kfr.get("first") is not None
         else math.ceil((kf["gone"] - kf["first"]) * fps / 1e6 - 1e-6))
    n = max(0, n)
    per: list = []           # 逐帧的偏移，没有事件覆盖的帧是 None（比臂时只在两臂都覆盖的帧上比）
    for k in range(n):
        t = kf["first"] + k * 1e6 / fps
        cov = [e for e in evs if e["t_start"] <= t < e["t_end"]]
        per.append(round(min(cdist(event_box(e, t), lerp_box(pts, t)) for e in cov) / h, 3) if cov else None)
    out = {"traj_frames": n, "traj_offs": per}
    out.update(traj_stats(per))
    return out


def traj_stats(per: list) -> dict:
    offs = [x for x in per if x is not None]
    out = {"traj_covered": len(offs), "traj_cover": round(len(offs) / len(per), 4) if per else None}
    if offs:
        p95 = pctl(offs, 0.95)
        out.update(traj_med=round(median(offs), 4), traj_p95=None if p95 is None else round(p95, 4))
    return out


# ---- 复刻 ---------------------------------------------------------------------------------------------------------
def keep_events(text: str, keep) -> str:
    """一份 ASS 只留 `[Events]` 里的 `Format` 和 `keep(下标, 行)` 为真的 Dialogue（别的节原样）。"""
    doc = assfile.loads(text)
    sec = doc.section("Events")
    rows = dict(event_rows(text))
    sec.lines = [ln for k, ln in enumerate(sec.lines)
                 if ln.startswith("Format:") or (k in rows and rows[k].kind == "Dialogue" and keep(k, rows[k]))] + [""]
    return doc.dumps()


def overlay_groups(text: str) -> list[tuple[set[int], list[tuple[int, assfile.Row]]]]:
    """叠加 ASS：每条 `fo-src` 源行（Comment）的 `ev` 和紧跟其后的生成行（下标, 行）。"""
    out: list = []
    for k, r in event_rows(text, ("Dialogue", "Comment")):
        eff = r.get("Effect")
        if r.kind == "Comment" and eff.startswith("fo-src|"):
            out.append((set(ev_ids(fo_of(eff))), []))
        elif r.kind == "Dialogue" and eff.startswith("fo-fx") and out:
            out[-1][1].append((k, r))
    return out


def replica_docs(L: dict, ev: set[int], gen_ass: str, overlay: str) -> tuple[str, str] | str:
    """(参照 ASS, 被测 ASS)；这一行的事件和别的行的事件并在同一组里是 `GROUPED`，叠加里没有它的组是 `NO_LINE`。"""
    groups = [g for g in overlay_groups(overlay) if g[0] & ev]
    if not groups:
        return NO_LINE
    if any(g[0] - ev for g in groups):
        return GROUPED
    keep = {k for _, rows in groups for k, r in rows if r.get("Effect") != "fo-fx|plate"}
    got = keep_events(overlay, lambda k, r: k in keep)
    names = set(L.get("members") or [L["id"]])          # 横滚并成一条的：各句的 Dialogue 一起渲
    ref = keep_events(gen_ass, lambda k, r: r.get("Name").strip() in names)
    return ref, got


REPLICA_SCALE = 2
"""复刻尺渲成 1/2 分辨率的灰度再传回来：整幅 1080p rgb24 逐帧走管道太慢（fx-dev 全集要几个小时）；量的都是相对字高的量，
半分辨率够用。框按这个倍数换回原分辨率。"""


def ink_stats(ass: Path, size: tuple[int, int], t0: float, t1: float, fps: float, fontsdir: str | None) -> list:
    """逐帧 (墨迹像素数, 墨迹外接框 | None)，框按原分辨率；墨迹 = 灰度 > `INK_THR`。"""
    import numpy as np
    from flowocr.output import export
    old = os.environ.get(export.FONTS_ENV)
    if fontsdir:
        os.environ[export.FONTS_ENV] = fontsdir
    try:
        vf = f"setpts=PTS+{t0}/TB,{export.sub_filter(ass.name)}"
    finally:
        if fontsdir:
            if old is None:
                os.environ.pop(export.FONTS_ENV, None)
            else:
                os.environ[export.FONTS_ENV] = old
    W, H = size
    w, h = W // REPLICA_SCALE, H // REPLICA_SCALE
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x000000:s={W}x{H}:r={fps}:d={t1 - t0}",
           "-vf", f"{vf},scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    out = []
    k, nb = REPLICA_SCALE, w * h
    with tempfile.TemporaryFile() as err:          # stderr 进文件：管道不读满会卡住 ffmpeg
        p = subprocess.Popen(cmd, cwd=ass.parent, stdout=subprocess.PIPE, stderr=err)
        try:
            while True:
                buf = p.stdout.read(nb)
                if len(buf) < nb:
                    break
                out.append(frame_ink(np.frombuffer(buf, np.uint8).reshape(h, w), k))
        finally:
            p.stdout.close()
            if p.wait() != 0:
                err.seek(0)
                raise RuntimeError(f"ffmpeg 渲 {ass.name} 失败：{err.read().decode(errors='replace').strip()[:300]}")
    return out


def frame_ink(img, k: int) -> tuple:
    import numpy as np
    m = img > INK_THR
    n = int(m.sum()) * k * k
    if not n:
        return 0, None
    cols, rows = np.flatnonzero(m.any(axis=0)), np.flatnonzero(m.any(axis=1))
    return n, (int(cols[0]) * k, int(rows[0]) * k, (int(cols[-1]) + 1) * k, (int(rows[-1]) + 1) * k)


def edge_pos(box, full) -> tuple[float, float]:
    w = max(1e-9, full[2] - full[0])
    clip = lambda v: max(0.0, min(1.0, v))  # noqa: E731
    return clip((box[0] - full[0]) / w), clip((box[2] - full[0]) / w)


def replica_metrics(ref: list, got: list, h: float, edges: bool = True) -> dict:
    n = min(len(ref), len(got))
    ref, got = ref[:n], got[:n]
    if not n:
        return {"rep": UNMEASURED}
    vis = sum((a[0] > 0) == (b[0] > 0) for a, b in zip(ref, got)) / n
    both = [(a, b) for a, b in zip(ref, got) if a[0] and b[0]]
    offs = [cdist(a[1], b[1]) / h for a, b in both]
    ma, mb = max(a[0] for a in ref), max(b[0] for b in got)
    ink = sum(abs((a[0] / ma if ma else 0) - (b[0] / mb if mb else 0)) for a, b in zip(ref, got)) / n
    out = {"rep_vis": round(vis, 4), "rep_ink": round(ink, 4), "rep_frames": n, "rep_both": len(both)}
    if offs:
        p95 = pctl(offs, 0.95)
        out.update(rep_ctr_med=round(median(offs), 4), rep_ctr_p95=None if p95 is None else round(p95, 4))
    if edges and both and ma and mb:        # 左右沿推进相对墨迹最多那一帧的框：只对静止的字有意义
        fa = next(a[1] for a in ref if a[0] == ma)
        fb = next(b[1] for b in got if b[0] == mb)
        ea, eb = [edge_pos(a[1], fa) for a, _ in both], [edge_pos(b[1], fb) for _, b in both]
        out["rep_left"] = round(sum(abs(x[0] - y[0]) for x, y in zip(ea, eb)) / len(both), 4)
        out["rep_right"] = round(sum(abs(x[1] - y[1]) for x, y in zip(ea, eb)) / len(both), 4)
    return out


def ref_fonts() -> str:
    """参照 ASS 的字体目录：生成器用的那份字体副本（`fxsynth.FONTS_DIR`，只有四款；指 `C:/Windows/Fonts` 时 libass 每次都把整个目录读进来）。"""
    import fxsynth
    fxsynth.ensure_fonts()
    return str(fxsynth.FONTS_DIR)


def replica(truth: dict, L: dict, ev: set[int], gen_ass: str, overlay: str) -> dict:
    docs = replica_docs(L, ev, gen_ass, overlay)
    if isinstance(docs, str):
        return {"rep": docs}
    kf, fps = L["keyframes_us"], truth["fps"]
    kfr = L.get("keyframes_frame") or {}
    f0 = kfr["first"] if kfr.get("first") is not None else round(kf["first"] * fps / 1e6)
    f1 = kfr["gone"] if kfr.get("gone") is not None else round(kf["gone"] * fps / 1e6)
    pad = round(REPLICA_PAD_S * fps)                  # 起点对齐到视频的帧格：ASS 端点刻意避开帧时刻，渲染的帧也得在帧格上
    t0, t1 = max(0, f0 - pad) / fps, (f1 + pad) / fps
    size = (truth["width"], truth["height"])
    with tempfile.TemporaryDirectory(prefix="fxeval-rep-") as d:
        pa, pb = Path(d) / "ref.ass", Path(d) / "got.ass"
        pa.write_text(docs[0], encoding="utf-8")
        pb.write_text(docs[1], encoding="utf-8")
        ra = ink_stats(pa, size, t0, t1, fps, ref_fonts())
        rb = ink_stats(pb, size, t0, t1, fps, None)
    return replica_metrics(ra, rb, char_h(L), edges=L["motion"] == "static")


# ---- 一段 ---------------------------------------------------------------------------------------------------------
def from_real(doc: dict) -> dict:
    """`fxreal/1`（读帧标的真实素材）-> 打分用的 `fxsynth/1` 形状：`first_s` / `gone_s`（被切片截断的那一端不打：标了
    `clipped_start` / `clipped_end`，或 `first_s` 在切片开头一个时刻精度以内、`gone_s` 在结尾一个精度以内；`clipped` 是空间上被裁，不看）、
    标注的 `content_rect`（ticker 条带、评论列）只当在动的字的可视范围，静止的字按整幅画面配、
    有 `full_s` / `last_full_s` 的才打全字出现 / 完全显示结束；`boxes` 当 `track`（可见部分，只用来配对）；不打运动关键帧。"""
    lines = []
    res, dur = doc.get("time_res_us", 100_000) / 1e6, doc["duration_us"] / 1e6
    for L in doc["lines"]:
        us = lambda k: None if L.get(k) is None else round(L[k] * 1e6)  # noqa: E731
        cut0 = L.get("clipped_start") or L["first_s"] <= res + 1e-9          # 切片开头就在屏上：首字出现不是真的
        cut1 = L.get("clipped_end") or L["gone_s"] >= dur - res - 1e-9       # 切片结尾还在屏上：完全消失不是真的
        kf = {"first": None if cut0 else us("first_s"), "full": us("full_s"),
              "last_full": us("last_full_s"), "gone": None if cut1 else us("gone_s")}
        span = (round(L["first_s"] * 1e6), round(L["gone_s"] * 1e6))
        track = [[round(b[0] * 1e6), *b[1:5]] for b in L["boxes"]] or [[span[0], 0, 0, 1, 1]]
        clip = None if L["motion"] == "static" else doc["content_rect"]     # 标注的可视范围（条带、评论列）只框在动的字
        lines.append({**{k: L[k] for k in ("id", "text", "lang", "motion", "enter", "exit")}, "keyframes_us": kf,
                      "span_us": span, "track": track, "clip_rect": clip, "group": None})
    return {**{k: doc[k] for k in ("clip", "width", "height", "fps", "theme")}, "content_rect": [0, 0, doc["width"], doc["height"]],
            "schema": SCHEMA,
            "set": REAL_SET, "background": {"kind": "real", "source": doc.get("video")}, "real": True, "lines": lines}


def score_clip(truth: dict, events: list[dict], script: str | None, overlay: str | None = None,
               gen_ass: str | None = None, replica_on: bool = False, sampled: bool = False,
               bg_events: list[dict] | None = None) -> tuple[list[dict], dict]:
    """一段的逐行记录和计数记录（不含 suite / sample / arm，`records` 补）。`events` 是 tracks 的 `events[]`；
    `bg_events` 是底图版视频（`background.video`）上的事件，底图是真实画面的合成段必给。"""
    if truth.get("schema") == REAL_SCHEMA:
        truth = from_real(truth)
    elif truth.get("schema") != SCHEMA:
        raise SystemExit(f"真值 schema 不是 {SCHEMA} / {REAL_SCHEMA}：{truth.get('schema')}")
    real = truth.get("real", False)
    bg_kind = (truth.get("background") or {}).get("kind")
    real_bg = bg_kind in REAL_BG
    if real_bg and not real and bg_events is None:
        raise SystemExit(f"{truth['clip']}：底图是真实画面，缺底图版视频上的事件（先跑 fx_eval.py pipeline）")
    truth = scroll_runs(truth)
    fps, theme = truth["fps"], truth["theme"]
    unit = "s" if real else "帧"
    conv = (lambda us: round(us / 1e6, 3)) if real else (lambda us: fr(us, fps))  # noqa: E731
    pm = pair_all(truth, events)
    sidx = script_index(script) if script is not None else None
    by_ev: dict[int, list[str]] = {}
    for lid, ids in pm.items():
        for i in ids:
            by_ev.setdefault(i, []).append(lid)
    rows = []
    for L in truth["lines"]:
        ids = pm[L["id"]]
        tr = {"enter": L["enter"]["kind"], "exit": L["exit"]["kind"], "motion": truth_motion(L, real), "group": L.get("group")}
        base = {"item": L["id"], "kind": theme, "text": L["text"], "truth": tr, "unit": unit}
        if not ids:
            rows.append({**base, "verdict": MISSED, "metrics": {}, "events": []})
            continue
        evs = [events[i] for i in ids]
        m: dict = {"n_ev": len(ids), "acc": round(max(char_acc(L["text"], e["text"]) for e in evs), 4)}
        if sidx is not None:
            i0 = min(ids, key=lambda i: events[i]["t_start"])
            i1 = max(ids, key=lambda i: events[i]["t_end"])
            l0 = min(sidx.get(i0, []), key=lambda x: x["start"], default=None)
            l1 = max(sidx.get(i1, []), key=lambda x: x["end"], default=None)
            m.update(enter_got=enter_of(l0, fps), exit_got=exit_of(l1, fps))
        else:
            m.update(enter_got=UNMEASURED, exit_got=UNMEASURED)
        m["motion_got"] = motion_of(evs)
        m.update(keyframes(L, evs, conv, sampled))
        if L["motion"] != "static" and not real:      # 真实素材的框是可见部分的粗框，不算轨迹误差
            m.update(trajectory(L, evs, fps))
        if replica_on:
            m.update(replica(truth, L, set(ids), gen_ass, overlay) if gen_ass is not None and overlay is not None
                     else {"rep": UNMEASURED})
        rows.append({**base, "verdict": MATCHED, "metrics": m,
                     "events": [{"id": events[i].get("id", i), "text": events[i]["text"]} for i in ids]})
    groups = {L["id"]: L.get("group") for L in truth["lines"]}
    merged = {i: lids for i, lids in by_ev.items() if len(lids) >= 2}
    same_group = [i for i, lids in merged.items()
                  if any(g is not None and sum(groups[x] == g for x in lids) >= 2 for g in {groups[x] for x in lids})]
    gk: dict[str, list[int]] = {k: [] for k in GHOST_KEYS}
    for i in (i for i in range(len(events)) if i not in by_ev):
        e = events[i]
        if any(is_fragment(truth, L, e) for L in truth["lines"]):
            gk["碎片"].append(i)
        elif real:          # 真实素材只标了带效果的字（有的只标了子集）：配不上的事件不知道是不是幽灵
            gk["未标"].append(i)
        elif bg_events and any(same_text_at(b, e, BG_SLACK_US.get(bg_kind)) for b in bg_events):
            gk["底图字"].append(i)
        else:
            gk["幽灵"].append(i)
    gl = [{"id": events[i].get("id", i), "text": events[i]["text"], "t": [events[i]["t_start"], events[i]["t_end"]], "as": k}
          for k in ("幽灵", "碎片") for i in gk[k]]
    cnt = {"item": "#计数", "kind": theme, "verdict": "计数", "count": True, "bg": (truth.get("background") or {}).get("kind"),
           "metrics": {**{k: len(v) for k, v in gk.items()}, "误并": len(merged), "误并·同组": len(same_group)},
           "ghosts": gl, "merged": [{"id": events[i].get("id", i), "text": events[i]["text"], "lines": merged[i]} for i in merged]}
    return rows, cnt


def records(sample: dict, arm: str, man: dict, resolve, unmeasured: str) -> list[dict]:
    """evalset 的接口：样本 `{id, truth, gen_ass, tracks, script, overlay, bg_tracks}`（路径模板），清单顶层可带 `replica` / `sampled`。"""
    truth = json.loads(resolve(sample["truth"]).read_text(encoding="utf-8"))
    tracks = resolve(sample["tracks"])
    bg = resolve(sample["bg_tracks"]) if sample.get("bg_tracks") else None
    if not tracks.is_file() or (bg is not None and not bg.is_file() and not bg_none(bg).is_file()):    # 底图参照缺了也打不了幽灵
        rows = [{"item": L["id"], "kind": truth["theme"], "text": L["text"], "verdict": unmeasured, "metrics": {}}
                for L in truth["lines"]]
        return rows + [{"item": "#计数", "kind": truth["theme"], "verdict": unmeasured, "count": True, "metrics": {}}]
    from flowocr.artifacts import tracksio
    doc = tracksio.load(tracks)
    read = lambda key: (resolve(sample[key]).read_text(encoding="utf-8-sig")  # noqa: E731
                        if sample.get(key) and resolve(sample[key]).is_file() else None)
    bg_events = None if bg is None else tracksio.load(bg)["events"] if bg.is_file() else []
    rows, cnt = score_clip(truth, doc["events"], read("script"), read("overlay"), read("gen_ass"),
                           bool(man.get("replica")), bool(man.get("sampled")), bg_events)
    return rows + [cnt]


# ---- 表 -----------------------------------------------------------------------------------------------------------
def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _f(v, nd: int = 2) -> str:
    return "—" if v is None else f"{v:.{nd}f}"


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _confusion(title: str, lines: list[dict], key: str, got_key: str, truths, gots) -> None:
    c = Counter((r["truth"][key], r["metrics"].get(got_key)) for r in lines)
    cols = list(gots) + sorted({g for _, g in c} - set(gots), key=str)
    rows_ = list(truths) + sorted({t for t, _ in c} - set(truths), key=str)
    print(f"\n{title}（行 = 真值，列 = 产出；只数配上的真值行）")
    print("  " + f"{'':12s}" + "".join(f"{str(g):>12s}" for g in cols) + f"{'判对':>12s}")
    for t in rows_:
        n = sum(c[(t, g)] for g in cols)
        if not n:
            continue
        print("  " + f"{t:12s}" + "".join(f"{c[(t, g)]:>12d}" for g in cols) + f"{c[(t, t)]:>8d}/{n}")


def run_summary(rows: list[dict]) -> None:
    """每段一行、按主题分组的总表、三张混淆表、时刻误差分档、轨迹误差、复刻误差。"""
    rows = [r for r in rows if r.get("suite", SUITE) == SUITE]
    lines = [r for r in rows if not r.get("count")]
    cnts = [r for r in rows if r.get("count")]
    hit = [r for r in lines if r["verdict"] == MATCHED]
    samples = list(dict.fromkeys(r["sample"] for r in rows))
    print("\n每段：")
    print(f"  {'段':28s}{'主题':12s}{'真值':>5s}{'配上':>5s}{'漏检':>5s}{'拆散':>5s}{'误并':>5s}"
          + "".join(f"{k:>5s}" for k in GHOST_KEYS) + f"{'字准均值':>9s}")
    for s in samples:
        ls = [r for r in lines if r["sample"] == s]
        h = [r for r in ls if r["verdict"] == MATCHED]
        c = next((r for r in cnts if r["sample"] == s), None)
        cm = (c or {}).get("metrics") or {}
        if ls and all(r["verdict"] == UNMEASURED for r in ls):
            print(f"  {s:28s}{ls[0]['kind']:12s}{len(ls):>5d}  **未测**（产物不在）")
            continue
        print(f"  {s:28s}{(ls or [c])[0]['kind']:12s}{len(ls):>5d}{len(h):>5d}"
              f"{sum(r['verdict'] == MISSED for r in ls):>5d}{sum(r['metrics']['n_ev'] >= 2 for r in h):>5d}"
              f"{cm.get('误并', 0):>5d}" + "".join(f"{cm.get(k, 0):>5d}" for k in GHOST_KEYS) +
              f"{_f(_mean([r['metrics']['acc'] for r in h]), 3):>9s}")
    print("\n按主题（真值行：横滚一次连续滚动算一行；拆散分布 = 配上 2 / 3 / 4+ 个事件的行数；误并里括号是同一 group 的反例；"
          "配不上的事件分幽灵 / 碎片 / 底图字 / 未标；字准是配上的行的均值 / 最小）：")
    themes = list(dict.fromkeys(r["kind"] for r in rows))
    for th in themes + ["全部"]:
        ls = [r for r in lines if (r["kind"] == th or th == "全部") and r["verdict"] != UNMEASURED]
        h = [r for r in ls if r["verdict"] == MATCHED]
        cs = [r["metrics"] for r in cnts if (r["kind"] == th or th == "全部") and r["verdict"] != UNMEASURED]
        ne = Counter(min(r["metrics"]["n_ev"], 4) for r in h)
        acc = [r["metrics"]["acc"] for r in h]
        print(f"  {th:12s} 真值 {len(ls):>3d}  漏检 {sum(r['verdict'] == MISSED for r in ls):>3d}  "
              f"拆散 {sum(v for k, v in ne.items() if k >= 2):>3d}（{ne[2]}/{ne[3]}/{ne[4]}）  "
              f"误并 {sum(c.get('误并', 0) for c in cs):>3d}（{sum(c.get('误并·同组', 0) for c in cs)}）  "
              + "".join(f"{k} {sum(c.get(k, 0) for c in cs):>3d}  " for k in GHOST_KEYS) +
              f"字准 {_f(_mean(acc), 3)} / {_f(min(acc) if acc else None, 3)}")
    gh = [(r["sample"], g) for r in cnts for g in r.get("ghosts", [])]
    if gh:
        print("\n幽灵与碎片的文本（供人工看）：")
        for s, g in gh:
            print(f"  {s}  {g.get('as', '幽灵')}  #{g['id']}  {g['t'][0] / 1e6:.2f}–{g['t'][1] / 1e6:.2f} s  {g['text'][:40]}")
    mg = [(r["sample"], g) for r in cnts for g in r.get("merged", [])]
    if mg:
        print("\n误并的事件：")
        for s, g in mg:
            print(f"  {s}  #{g['id']}  {g['text'][:30]}  <- {'、'.join(g['lines'])}")
    _confusion("进场", hit, "enter", "enter_got", ENTERS, ENTERS)
    _confusion("退场", hit, "exit", "exit_got", EXITS, EXITS)
    _confusion("运动", hit, "motion", "motion_got", MOTIONS, MOTIONS)
    for unit in ("帧", "s"):
        hu = [r for r in hit if r.get("unit", "帧") == unit]
        if not hu:
            continue
        print("\n时刻误差（" + ("帧，按真值 fps；分档上界照 typewriter_eval.BINS" if unit == "帧" else
                             "秒：真实素材的真值精确到 0.1 s，首字出现系统性偏晚 0–1 格") +
              "；中位是 |误差| 的中位，均值带符号 = 产出 − 真值；多报 = 产出里没配上真值的运动关键帧）：")
        print(f"  {'':12s}" + "".join(f"{b:>7s}" for b, _ in bins_of(unit)) + f"{UNMEASURED:>7s}{OPEN:>7s}{LOST:>5s}{'多报':>5s}"
              f"{'中位':>8s}{'均值':>8s}")
        for k, lab in KEYS + MKEYS:
            vals, miss = [], Counter()
            extra = sum(r["metrics"].get(f"{k}_extra", 0) for r in hu)
            for r in hu:
                v = r["metrics"].get(k)
                for x in (v if isinstance(v, list) else [] if v is None else [v]):
                    (vals.append(x) if _num(x) else miss.update([x]))
            if not vals and not miss and not extra:
                continue
            bc = Counter(bin_of(x, unit) for x in vals)
            print(f"  {lab:12s}" + "".join(f"{bc[b]:>7d}" for b, _ in bins_of(unit))
                  + f"{miss[UNMEASURED]:>7d}{miss[OPEN]:>7d}{miss[LOST]:>5d}{extra:>5d}"
                  f"{_f(median([abs(x) for x in vals]) if vals else None):>8s}{_f(_mean(vals)):>8s}")
    tj = [r for r in hit if "traj_frames" in r["metrics"]]
    if tj:
        print("\n轨迹误差（非静止的行；每行在原生帧上算中心偏移 ÷ 字高的中位 / 95 分位，这里是各行的中位、最大；覆盖 = 有事件覆盖的帧 / 全部帧）：")
        for th in list(dict.fromkeys(r["kind"] for r in tj)) + ["全部"]:
            rs = [r["metrics"] for r in tj if r["kind"] == th or th == "全部"]
            med = [m["traj_med"] for m in rs if m.get("traj_med") is not None]
            p95 = [m["traj_p95"] for m in rs if m.get("traj_p95") is not None]
            fr_, cov = sum(m["traj_frames"] for m in rs), sum(m["traj_covered"] for m in rs)
            print(f"  {th:12s} 行 {len(rs):>3d}  中位：各行中位 {_f(median(med) if med else None)}、最大 {_f(max(med) if med else None)}  "
                  f"95 分位：各行中位 {_f(median(p95) if p95 else None)}、最大 {_f(max(p95) if p95 else None)}  覆盖 {cov}/{fr_}")
    rp = [r for r in hit if "rep" in r["metrics"] or "rep_vis" in r["metrics"]]
    if rp:
        print("\n复刻误差（各行的均值；可见一致率越高越好，其余越小越好；成组 / 无行 / 未测的不算）：")
        for th in list(dict.fromkeys(r["kind"] for r in rp)) + ["全部"]:
            rs = [r["metrics"] for r in rp if r["kind"] == th or th == "全部"]
            ok = [m for m in rs if "rep_vis" in m]
            skip = Counter(m["rep"] for m in rs if "rep" in m)
            cell = lambda k: _f(_mean([m[k] for m in ok if m.get(k) is not None]), 3)  # noqa: E731
            print(f"  {th:12s} 量了 {len(ok):>3d}  " + "  ".join(f"{k} {v}" for k, v in skip.items())
                  + f"  可见一致 {cell('rep_vis')}  中心偏移中位 {cell('rep_ctr_med')}  95 分位 {cell('rep_ctr_p95')}"
                  f"  墨迹量 {cell('rep_ink')}  左沿 {cell('rep_left')}  右沿 {cell('rep_right')}")


NUMERIC = [k for k, _ in KEYS + MKEYS[:2]] + ["acc", "traj_cover", "rep_vis", "rep_ctr_med", "rep_ctr_p95", "rep_ink", "rep_left",
                                              "rep_right"]
ABS_KEYS = {k for k, _ in KEYS + MKEYS}


def compare_report(A: dict, B: dict, arm_a: str, arm_b: str) -> None:
    """只在两臂都配上的真值上逐项比（某一项两臂都量出才进它的共同集合）；只一边量出的单列。"""
    keys = [k for k in A if k in B and not A[k].get("count") and A[k]["verdict"] == MATCHED and B[k]["verdict"] == MATCHED]
    print(f"\n文字效果（fx），两臂都配上的真值 {len(keys)} 条，逐项两臂都量出的共同集合（时刻是 |误差|：合成集按帧、真实素材按秒）：")
    for m in NUMERIC:
        both, bk, oa, ob = [], [], 0, 0
        for k in keys:
            va, vb = A[k]["metrics"].get(m), B[k]["metrics"].get(m)
            if _num(va) and _num(vb):
                both.append((abs(va), abs(vb)) if m in ABS_KEYS else (va, vb))
                bk.append(k)
            else:
                oa += _num(va) and not _num(vb)
                ob += _num(vb) and not _num(va)
        if not (both or oa or ob):
            continue
        extra = "".join(f"；只 {arm} 量出 {n}" for arm, n in ((arm_a, oa), (arm_b, ob)) if n)
        if m in ABS_KEYS:
            bins = ""
            for unit in ("帧", "s"):
                bu = [(a, b) for (a, b), k in zip(both, bk) if A[k].get("unit", "帧") == unit]
                if bu:
                    ba, bb = Counter(bin_of(a, unit) for a, _ in bu), Counter(bin_of(b, unit) for _, b in bu)
                    bins += "  分档 " + " ".join(f"{name} {ba[name]}->{bb[name]}" for name, _ in bins_of(unit))
        else:
            bins = ""
        print(f"  {m:12s} 共同 {len(both):>4d}：{arm_a} 均值 {_f(_mean([a for a, _ in both]), 3)}  |  {arm_b} {_f(_mean([b for _, b in both]), 3)}"
              f"{bins}{extra}")
    # 轨迹：逐帧偏移，只在两臂都有事件覆盖的帧上比（覆盖率单列在上面）
    ma, mb = [], []
    for k in keys:
        pa, pb = A[k]["metrics"].get("traj_offs"), B[k]["metrics"].get("traj_offs")
        if pa and pb and len(pa) == len(pb):
            common = [(x, y) for x, y in zip(pa, pb) if x is not None and y is not None]
            if common:
                ma.append(traj_stats([x for x, _ in common]))
                mb.append(traj_stats([y for _, y in common]))
    for key, lab in (("traj_med", "轨迹中位"), ("traj_p95", "轨迹 95 分位")):
        va = [m[key] for m in ma if m.get(key) is not None]
        vb = [m[key] for m in mb if m.get(key) is not None]
        if va:
            print(f"  {lab:10s} 行 {len(va):>4d}（只两臂都覆盖的帧）：{arm_a} 均值 {_f(_mean(va), 3)}  |  {arm_b} {_f(_mean(vb), 3)}")
    # 运动关键帧：两臂各自配上几个、漏几个、配上的 |误差| 均值、多报几个
    for k, lab in MKEYS[2:]:
        cell = []
        for X in (A, B):
            got = [x for kk in keys for x in X[kk]["metrics"].get(k) or []]
            ok = [abs(x) for x in got if _num(x)]
            cell.append(f"配上 {len(ok)} 漏 {len(got) - len(ok)} 均值 {_f(_mean(ok), 2)} 多报 "
                        f"{sum(X[kk]['metrics'].get(f'{k}_extra', 0) for kk in keys)}")
        if any(A[kk]["metrics"].get(k) or A[kk]["metrics"].get(f"{k}_extra") for kk in keys):
            print(f"  {lab}  {arm_a} {cell[0]}  |  {arm_b} {cell[1]}")
    for lab, key, gk in (("进场", "enter", "enter_got"), ("退场", "exit", "exit_got"), ("运动", "motion", "motion_got")):
        ca = sum(A[k]["metrics"].get(gk) == A[k]["truth"][key] for k in keys)
        cb = sum(B[k]["metrics"].get(gk) == B[k]["truth"][key] for k in keys)
        print(f"  {lab}判对  {arm_a} {ca}/{len(keys)}  |  {arm_b} {cb}/{len(keys)}")
    sa = sum(A[k]["metrics"]["n_ev"] >= 2 for k in keys)
    sb = sum(B[k]["metrics"]["n_ev"] >= 2 for k in keys)
    print(f"  拆散（共同集合里配上 ≥2 个事件的行）  {arm_a} {sa}  |  {arm_b} {sb}")


# ---- 命令 ---------------------------------------------------------------------------------------------------------
def set_dir(name: str) -> Path:
    return data_root() / "data" / ("gt/fxreal" if name == REAL_SET else f"synth/{name}")


def clip_ids(name: str, only: list[str] | None) -> list[str]:
    d = set_dir(name)
    ids = sorted(p.name[:-len(".truth.json")] for p in d.glob("*.truth.json"))
    if not ids:
        raise SystemExit(f"{d} 里没有 *.truth.json（先用 fxsynth.py 生成）")
    if only:
        bad = [c for c in only if c not in ids]
        if bad:
            raise SystemExit(f"{name} 里没有这几段：{bad}")
        ids = [c for c in ids if c in only]
    return ids


def sample_of(name: str, cid: str) -> dict:
    prod = "{products}/{arm}/" + f"{name}/{cid}/{cid}"
    rel = set_dir(name).relative_to(data_root()).as_posix()
    s = {"id": f"{name}/{cid}", "truth": f"{rel}/{cid}.truth.json",
         "tracks": f"{prod}-tracks.json", "script": f"{prod}-all.script.ass", "overlay": f"{prod}-all.ass"}
    if name != REAL_SET:                  # 真实素材没有生成器的 ASS，不算复刻误差
        s["gen_ass"] = f"{rel}/{cid}.ass"
        truth = json.loads((set_dir(name) / f"{cid}.truth.json").read_text(encoding="utf-8"))
        if (truth.get("background") or {}).get("video"):
            s["bg_tracks"] = "{products}/{arm}/" + f"{name}/{cid}/bg/{cid}.bg-tracks.json"
    return s


def manifest_of(name: str, ids: list[str], split: str | None = None) -> dict:
    return {"name": name, "split": split or ("holdout" if "holdout" in name else "regression"), "suite": SUITE,
            "products": PRODUCTS,
            "note": (f"文字效果的真实素材 {name}（读帧标的真值在 data/gt/fxreal/，时刻精度 0.1 s；只标了带效果的字，配不上的事件记'未标'、不算幽灵）；"
                     if name == REAL_SET else f"文字效果合成集 {name}（fxsynth.py 生成，data/synth/{name}/）；") + "产物由 fx_eval.py pipeline 写到 "
                    "{products}/{arm}/<集>/<段>/。复刻误差慢，清单默认不算（fx_eval.py score --replica 才算）。",
            "samples": [sample_of(name, c) for c in ids]}


def file_sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


BG_REF = "bgref"
"""底图版视频的阶段 1 obs 在 `<产物根>/obs/bgref/<集>/`（各臂共用，视频没变就不重跑，不跟阶段 1 的代码走）；阶段 2 按臂各建一次，
放在这条臂这一段的 `bg/` 下（臂改了连链，底图字的读法也跟着变）。"""


def extract_stamp() -> dict:
    """阶段 1 代码的身份：HEAD 里 `src/flowocr/extract` 的树，加上对它未提交改动（含未跟踪的文件）的摘要。"""
    git = lambda *a: subprocess.run(["git", "-C", str(CODE), *a], capture_output=True, text=True, check=True).stdout  # noqa: E731
    diff = git("diff", "HEAD", "--", "src/flowocr/extract")
    for f in git("ls-files", "--others", "--exclude-standard", "--", "src/flowocr/extract").split():   # 新加、还没 add 的模块
        diff += f"\n{f}\n" + (CODE / f).read_text(encoding="utf-8", errors="replace")
    return {"extract_tree": git("rev-parse", "HEAD:src/flowocr/extract").strip(),
            "extract_diff": hashlib.sha256(diff.encode()).hexdigest()[:16] if diff else None}


def stage1(video: Path, obs: Path, want: dict, refresh: bool, args: list[str] = ()) -> tuple[str, int]:
    """阶段 1：obs 旁的 `.src.json` 和 `want`（视频 sha256，必要时加阶段 1 代码的身份）全对上就复用。视频一样、代码不一样的
    报错不跑（防止换了阶段 1 却忘了换 `--obs-tag`，静默复用旧 obs，或把别的臂在用的 obs 盖掉），`refresh` 时重跑。
    `args` 是附加的阶段 1 参数（调用方把它也放进 `want`）。返回 (复用 / 新跑 / 代码不符, rc)。"""
    stamp = obs.with_name(obs.name + ".src.json")
    st = json.loads(stamp.read_text(encoding="utf-8")) if stamp.is_file() else {}
    st.setdefault("stage1", [])                     # 没带 --stage1 跑出来的戳没有这个键：当空参数比，不让两种参数的 obs 互相复用
    if obs.is_file() and all(st.get(k) == v for k, v in want.items()):
        return "复用", 0
    if obs.is_file() and st.get("sha256") == want["sha256"] and not refresh:
        return "代码不符", 1
    stamp.unlink(missing_ok=True)
    rc = run_step(["-m", "flowocr.extract.run_ocr2", str(video), "--out", str(obs), *args], obs.with_suffix(".log"))
    if rc == 0 and obs.is_file():
        stamp.write_text(json.dumps({"video": str(video), **want}, ensure_ascii=False), encoding="utf-8")
    return "新跑", rc if obs.is_file() else (rc or 1)


def bg_ref(a, cid: str, video: Path, out: Path, extra: list[str]) -> str | None:
    """底图版视频跑阶段 1（共用）和这条臂的阶段 2，出参照事件到 `out`；失败返回原因。"""
    obs = data_root() / PRODUCTS / "obs" / BG_REF / a.set / f"{cid}.bg.jsonl"
    _, rc = stage1(video, obs, {"sha256": file_sha(video)}, False)
    if rc != 0:
        return f"底图版阶段 1 rc={rc}，日志 {obs.with_suffix('.log')}"
    tracks = out / f"{cid}.bg-tracks.json"
    none = bg_none(tracks)
    tracks.unlink(missing_ok=True)
    none.unlink(missing_ok=True)
    log = out / "build.log"
    rc = run_step(["-m", "flowocr.analyze.build_tracks", str(obs), "--outdir", str(out), "--tag", f"{cid}.bg", *extra], log)
    if rc != 0 and NO_OBS in log.read_text(encoding="utf-8", errors="replace"):     # 底图上没有读得出的字：参照是空的
        none.write_text(json.dumps({"reason": NO_OBS, "obs": str(obs)}, ensure_ascii=False), encoding="utf-8")
        return None
    if rc != 0 and REFINE_FAIL in log.read_text(encoding="utf-8", errors="replace"):
        # 底图上只读到零星几条、一条起止证据都没认领到时回抠结算报错（fx-holdout marquee-1）：参照只用来认同处同字，
        # 不要精确的起止，退到采样级重建
        rc = run_step(["-m", "flowocr.analyze.build_tracks", str(obs), "--outdir", str(out), "--tag", f"{cid}.bg", *extra,
                       "--refine", "off"], log)
    return None if rc == 0 and tracks.is_file() else f"底图版阶段 2 rc={rc}，日志 {log}"


NO_OBS = "没有满足置信度的观测"      # build_tracks 在 obs 里一条可用观测都没有时的报错
REFINE_FAIL = "结算失败"            # build_tracks 的回抠一条证据都没认领到时的报错（要采样级的产物就加 --refine off）


def bg_none(tracks: Path) -> Path:
    """底图版上一条字都没读到时，`build_tracks` 报错不出 tracks；在旁边记一个空参照的标记。"""
    return tracks.with_name(tracks.name.replace("-tracks.json", "-none.json"))


def run_step(cmd: list[str], log: Path) -> int:
    from pyrun import code_env, interpreter
    log.parent.mkdir(parents=True, exist_ok=True)
    env = code_env(CODE, dict(os.environ, PYTHONIOENCODING="utf-8"))
    with log.open("w", encoding="utf-8") as f:
        f.write(" ".join(cmd) + "\n")
        f.flush()
        return subprocess.run([str(interpreter(CODE)), *cmd], cwd=data_root(), env=env, stdout=f, stderr=subprocess.STDOUT).returncode


def cmd_pipeline(a, extra: list[str]) -> int:
    from evalset import check_extra
    check_extra(extra)
    root = data_root()
    fail = []
    code = extract_stamp()
    for cid in clip_ids(a.set, a.clips):
        truth = json.loads((set_dir(a.set) / f"{cid}.truth.json").read_text(encoding="utf-8"))
        video = set_dir(a.set) / truth["video"]
        obs = root / PRODUCTS / "obs" / a.obs_tag / a.set / f"{cid}.jsonl"
        s1 = shlex.split(a.stage1)
        how, rc = stage1(video, obs, {"sha256": file_sha(video), **code, "stage1": s1}, a.refresh_obs, s1)
        if how == "代码不符":
            print(f"{cid:24s} obs-tag {a.obs_tag} 里的 obs 是另一份阶段 1 代码或 --stage1 参数产的：换 --obs-tag，或确认要重跑时加 --refresh-obs", flush=True)
            fail.append(cid)
            continue
        if rc != 0:
            print(f"{cid:24s} 阶段 1 **失败** rc={rc}，日志 {obs.with_suffix('.log')}", flush=True)
            fail.append(cid)
            continue
        reuse = how == "复用"
        if (truth.get("background") or {}).get("video"):
            err = bg_ref(a, cid, set_dir(a.set) / truth["background"]["video"], root / PRODUCTS / a.arm / a.set / cid / "bg", extra)
            if err:
                print(f"{cid:24s} {err}", flush=True)
                fail.append(cid)
                continue
        out = root / PRODUCTS / a.arm / a.set / cid
        tracks = out / f"{cid}-tracks.json"
        t0 = time.time_ns()
        rc = run_step(["-m", "flowocr.analyze.build_tracks", str(obs), "--outdir", str(out), "--tag", cid, *extra], out / "build.log")
        if rc != 0 or not tracks.is_file() or tracks.stat().st_mtime_ns < t0:
            print(f"{cid:24s} 阶段 2 **失败** rc={rc}，日志 {out / 'build.log'}", flush=True)
            fail.append(cid)
            continue
        t0 = time.time_ns()
        rc = run_step(["-m", "flowocr.output.render", str(tracks), "--preset", "default_all", "--force"], out / "render.log")
        made = [p for p in (out / f"{cid}-all.script.ass", out / f"{cid}-all.ass")
                if p.is_file() and p.stat().st_mtime_ns >= t0]
        if rc != 0 or len(made) < 2:
            print(f"{cid:24s} 阶段 3+4 **失败** rc={rc}（写出 {[p.name for p in made]}），日志 {out / 'render.log'}", flush=True)
            fail.append(cid)
            continue
        print(f"{cid:24s} 完成（obs {'复用' if reuse else '新跑'}）-> {out}", flush=True)
    if fail:
        print(f"**失败 {len(fail)} 段**：{fail}")
        return 1
    return 0


def cmd_score(a) -> int:
    ids = clip_ids(a.set, a.clips)
    man = manifest_of(a.set, ids)
    man.update(replica=a.replica, sampled=a.sampled)
    products = a.products or PRODUCTS
    resolve = lambda tmpl: data_root() / tmpl.format(arm=a.arm, products=products)  # noqa: E731
    rows = []
    for s in man["samples"]:
        for r in records(s, a.arm, man, resolve, UNMEASURED):
            rows.append({"suite": SUITE, "set": man["name"], "split": man["split"], "arm": a.arm, "sample": s["id"], **r})
    out = Path(a.out) if a.out else data_root() / products / a.arm / a.set / ("score-replica.jsonl" if a.replica else "score.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    c = Counter(r["verdict"] for r in rows if not r.get("count"))
    print(f"{a.set} 臂 {a.arm}：{sum(c.values())} 条真值；{dict(c)} -> {out}")
    run_summary(rows)
    return 0


def cmd_manifest(a) -> int:
    ids = clip_ids(a.set, None)
    p = data_root() / "data" / "eval" / f"{a.set}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(manifest_of(a.set, ids, a.split), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(ids)} 段 -> {p}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pipeline", help="跑阶段 1–4（-- 之后是这条臂的建轨参数）")
    p.add_argument("set")
    p.add_argument("--arm", required=True)
    p.add_argument("--clips", nargs="+")
    p.add_argument("--obs-tag", default="base", help="阶段 1 的 obs 放哪一份（改了阶段 1 的臂换一个）")
    p.add_argument("--refresh-obs", action="store_true", help="obs 是另一份阶段 1 代码产的也重跑、覆盖（默认报错）")
    p.add_argument("--stage1", default="", metavar="ARGS",
                   help="附加的阶段 1 参数（一个字符串；值以 - 开头，要写成 --stage1=--no-rec-vertical），记进 obs 旁的 .src.json；换参数要换 --obs-tag。底图版参照不带它")
    s = sub.add_parser("score", help="逐行打分，写 jsonl、印表")
    s.add_argument("set")
    s.add_argument("--arm", required=True)
    s.add_argument("--clips", nargs="+")
    s.add_argument("--out", default="")
    s.add_argument("--products", default="", help="产物根（相对数据根，默认 tmp/fxeval）")
    s.add_argument("--replica", action="store_true", help="算复刻误差（逐行 libass 真渲，慢）")
    s.add_argument("--sampled", action="store_true", help="全字出现取 t_full_sampled、不打完全显示结束（没回抠的轨）")
    m = sub.add_parser("manifest", help="写 data/eval/<集>.json")
    m.add_argument("set")
    m.add_argument("--split", choices=("regression", "holdout"))
    a = ap.parse_args(argv)
    if a.cmd == "pipeline":
        return cmd_pipeline(a, extra)
    if extra:
        raise SystemExit("`--` 之后的建轨参数只给 pipeline")
    return cmd_score(a) if a.cmd == "score" else cmd_manifest(a)


if __name__ == "__main__":
    raise SystemExit(main())
