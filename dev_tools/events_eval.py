"""事件级真值的打分器：某几个时刻"屏幕上每处文字的框和原文"（产物无关的真值），按**位置 + 文字**去对任意产物。

    python dev_tools/events_eval.py score <真值.json> <产物> [--alt <清单.json>] [--rows]
    python dev_tools/events_eval.py legacy <真值.json> <旧判定.json> <tracks.json>     # 换口径对照：只按位置复现旧的人工判定

**真值**（数据根 `data/gt/`，schema 沿用交付病例 `flowocr-delivery-cases/1`，见 `delivery_cases.py`）：每个时刻 `items` 一处文字一条
（`id`、`kind`、`text`、`box`），`kind` 比交付病例多一类 `other`（场景里的标牌、衣服印字）；
`text` 里读不出的字是半角 `?`、下标记在 `unreadable`；被挡住一截的条目 `text` 按看得见的标、`alt` 是补全后的整句；
整处读不出的文字不进 `items`，框记在时刻的 `ignore` 里。

**产物**（按扩展名认）：`*-tracks.json`（时刻 t 在屏的事件，半开区间 `[t_start, t_end)`；动过的事件按轨迹取 t 之前最后一个点的框，
`noise` 区域的事件记为 noise 块），或最终 ASS（`delivery_cases.parse_ass` 估的画面范围，见那里的 `EM`，是估计不是精确几何）。

**计分**（owner 2026-12-06 定的口径；标"owner 12-07 认可"的是实现时定的细节）：
- **定位**（`on_item`）：块框和条目框的交集占两者里小的那个的一半以上（`LOC`）；块比条目框小时还要和它至少有一个字相同、或两框 IoU ≥ `TIGHT`
  （多行正文的框是外接框，落在行尾空白处的鼠标光标、衣服图案不算框到；owner 12-07 认可）。
  合成一个大块的几处文字各自都能被它定位，一行字被切成几块也各块都能定位它。
- **认领**：一处文字取定位到它的块按阅读顺序拼起来（不超过 `SUBSET_MAX` 块时试任意几块、保持顺序：行间的振假名是夹在两行正文中间的单独块；多了只试连续的几块），
  一截字 `2 × 对上的字 / (真值字数 + 这一截的长度)` ≥ `SIM` 算认领、判 `完整`。
  每处文字列出所有过门的候选位置（`placements`：逐个起点、逐个长度，重叠的位置都列；两头紧挨着的错字要算进这一截，除非它被别的条目认领了——
  `22:02` 读成 `22:01` 是残缺 0.75，不是认领 `220` 加余字 `1`），在互不占用同一个字的组合里取最优：
  先认领的条数，再相似度之和、确定的字数（`claim`；结果不随真值的排列顺序变）。有任何截断——块多于 `SUBSET_MAX`、试的窗口多于 `WINDOW_MAX`、候选多于 `PLACE_MAX`、
  组合试了 `SEARCH_MAX` 步还没完——这一组退回贪心，报告里标"近似"，不当精确结果报；截断后一个候选也没剩的条目也记一次"近似"。
  比字前做 `textfold.fold`（NFKC + 小书写假名折大）、只留内容字（`textfold.is_content_char`：标点、空白、长音不比；owner 12-07 认可）。
  **同一产物块里能定位的不同片段各计一次**（合框不扣召回）；**同一片段只认领一条真值**：选中的组合里各条占用的字互不重叠，认领过的字不再算给别的条目。
- **部分可读**（`unreadable`）只比确定的字：读不出的字占一个位置（`WILD`）、不进分子分母，产物里**对到那个位置上的字**读成什么都不算错、
  也不算多出来的字；没对到占位上的字照算（占位在句首、错字在句尾时，错字照扣）。
- **`alt`** 只收有画面或原文证据的补全：收哪几条、依据是什么写在清单的 `alt` 里（`<clip>/<条目 id>`），清单里没有的 `alt` 一律不用；
  清单也可以给出有原文证据的另一种补全。收下的 `alt` 和 `text` 都过 `SIM` 时取字多的那种（补出来的字读到了算认领，不留成余字），
  看得见的那截认领到的位置另列一份沿补全连续扩出去的候选（`grow`：按整句的对齐关系找到两头的字在补全里的位置，
  紧挨着的字和补全的下一个字逐字相同才收，一个对不上就停），扩出去的字算这处文字占用的、进冲突检查，不留成余字。框仍是看得见的字形的框。
- **判定**：`完整`（认领）/ `残缺`（定位到了，最像的一截相似度在 `PART` 到 `SIM` 之间）/ `读错`（定位到了，低于 `PART`）/ `缺`（没有块定位到它）。
  另记 `located`（有块定位到）和 `noise_only`（定位到它的块全在 noise 区域）。
- **误报**：先认领，再看剩下的块。没认领、也不在任何条目上的，落在 `ignore` 框里（块面积一半以上落在 ignore 框的并集里，重叠只算一次）不算，其余记 `误报`；
  认领过的块里剩下的字按**自己的位置**判（`char_boxes` 按字在原文里的位置在块框里等分估框，按行断开；最终 ASS 的 `\\N` 行界也留着）：
  整截挨着这个块上某处没认领上的文字、且和它整截相似度到 `PART` 的，是那处文字的读数，不算；否则逐字看，估计框一半以上在 ignore 里、
  或在某处没认领上的文字的框里的字不算，框外的记 `余字`（一块算一处）；位置估不出时退回按整块判，不管豁免没豁免都在报告里标出来。
  落在某处没认领上的文字上的块记 `残读`（那处文字读错了，不是幻影）；只落在已被认领的文字上的记 `重复`（同一处的第二个读数、行间的振假名）。这两种不进误报。
- **`other` 单列**：汇总里"全部"不含 `other`，`other` 自成一项。

`legacy` 不比文字、只问"框没框到"，复现旧口径（对某一版产物逐帧标的 `label_missed` / `label_spurious` / `label_noise_text` / `label_noise_only`，时刻和这份真值相同）。
"块落在条目上"同 `on_item`：块比条目小时也要和它有一个字相同、或两框 IoU ≥ `TIGHT`，比字时真值文件里的 `alt` 全用上（不看清单收没收）。
所以它对照的是旧产物上的这几个计数，不验证新口径的文字计分。
条目没有块落在上面 = 漏；块不在任何条目上、也不在 `ignore` 里 = 多框；noise 块落在条目上 = noise 块框住真文字；条目只被 noise 块落在上面 = 只被 noise 框到。
块按旧判定画框时的方法取（事件的 `box`，按框的上沿、左沿排序），先核对每个时刻的块和旧文件里列的块逐个相同。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flowocr.artifacts import tracksio  # noqa: E402
from flowocr.textfold import fold, is_content_char  # noqa: E402
import delivery_cases as DC  # noqa: E402

SIM = 0.85
"""认领的门，同交付病例的 `完整`。"""
PART = 0.5
"""定位到了、最像的一截低于它判 `读错`，以上判 `残缺`（owner 12-07 认可）。"""
LOC = 0.5
"""定位：交集 / 两框里小的那个的面积（owner 12-07 认可）。"""
TIGHT = 0.5
"""块框和条目框的 IoU 到这么多，字全不同也算落在这处文字上（整个读错的短字，owner 12-07 认可）。"""
IGNORE_COVER = 0.5
"""块面积有这么多落在 `ignore` 框里，算"只落在 ignore 区域"（owner 12-07 认可）。"""
SUBSET_MAX = 8
"""定位到一处文字的块不超过这么多时，拼字试任意几块（保持阅读顺序），多了只试连续的几块。"""
PLACE_MAX = 5000
"""认领的候选：一处文字最多留几个候选位置，多了截掉、这一组退回贪心并记"近似"。"""
WINDOW_MAX = 20_000
"""认领的候选：一处文字最多试这么多个窗口（真实产物上一条最多约 600 个），超了停止枚举、记"近似"——大合框不让打分慢到不可用。"""
SEARCH_MAX = 1_000_000
"""认领：一组互相抢块的条目最多试这么多步，超了退回贪心并记"近似"。"""
VERDICTS = ("完整", "残缺", "读错", "缺")
ASIDE = ("other",)
"""单列的分项：不进"全部"。"""
MASK = "\x00"
"""认领过的字在块里换成它：不再和任何真值相同。"""
WILD = "\x01"
"""真值里读不出的字（`unreadable`）换成它：占一个字的位置，不和任何字相同、不计分。"""


# ---- 几何 ----------------------------------------------------------------------------------------------------
def area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def inter(a, b) -> float:
    return area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def locates(block_box, item_box) -> bool:
    small = min(area(block_box), area(item_box))
    return small > 0 and inter(block_box, item_box) / small > LOC


def iou(a, b) -> float:
    i = inter(a, b)
    return i / (area(a) + area(b) - i) if i else 0.0


def on_item(block: dict, item: dict, tgts: list[str]) -> bool:
    """块落在这处文字上：几何上定位到它（`locates`），而且块盖住了这处文字（块比它大、它一半以上在块里）、
    或两框基本重合（IoU ≥ `TIGHT`）、或和它至少有一个字相同。
    块比条目小、落在条目框里时要后两条：多行正文的框是外接框，行尾的空白处也在框里，落在空白处的鼠标光标、衣服图案不算"框到了正文"（owner 12-07 认可）。"""
    bb, ib = block["box"], item["box"]
    if not locates(bb, ib):
        return False
    if area(bb) >= area(ib) or iou(bb, ib) >= TIGHT:
        return True
    s = norm(block["text"])
    return any(frag(s, t)[0] > 0 for t in tgts)


def covered(box, boxes: list) -> float:
    """`box` 有多大比例落在这些框的并集里（框重叠的部分只算一次）。"""
    a = area(box)
    clip = [(max(box[0], g[0]), max(box[1], g[1]), min(box[2], g[2]), min(box[3], g[3])) for g in boxes]
    clip = [c for c in clip if area(c) > 0]
    if a <= 0 or not clip:
        return 0.0
    xs = sorted({v for c in clip for v in (c[0], c[2])})
    ys = sorted({v for c in clip for v in (c[1], c[3])})
    got = 0.0
    for x0, x1 in zip(xs, xs[1:]):
        for y0, y1 in zip(ys, ys[1:]):
            if any(c[0] <= x0 and x1 <= c[2] and c[1] <= y0 and y1 <= c[3] for c in clip):
                got += (x1 - x0) * (y1 - y0)
    return got / a


def in_ignore(box, ignore: list[dict]) -> bool:
    return covered(box, [g["box"] for g in ignore]) >= IGNORE_COVER


# ---- 产物 -> 某一刻的块 ----------------------------------------------------------------------------------------
def box_at(ev: dict, t_us: int, drawn: bool) -> list[float]:
    """动过的事件（`boxes` 轨迹，只给 moving 的）取 t 之前最后一个点；`drawn` 时取事件的 `box`（旧判定画框时用的就是它）。"""
    if drawn or not ev.get("boxes"):
        return ev["box"]
    past = [b for tb, b in ev["boxes"] if tb <= t_us]
    return past[-1] if past else ev["boxes"][0][1]


class Product:
    """`blocks(t)` -> `[{"box", "text", "noise", "ref"}]`，按框的上沿、左沿排好。"""

    def __init__(self, path: Path, size: list[int] | None = None, drawn: bool = False):
        self.path, self.drawn = path, drawn
        if path.suffix.lower() == ".json":
            doc = tracksio.load(path)
            noise = {r["index"] for r in doc["regions"] if r.get("label") == "noise"}
            self.events = [{**e, "noise": e["region"] in noise} for e in doc["events"]]
            self.size = doc["size"]
            self.kind = "tracks"
        elif path.suffix.lower() == ".ass":
            self.events = DC.to_video(DC.parse_ass(path), DC.play_res(path), size)
            self.kind = "ass"
        else:
            raise SystemExit(f"认不出的产物：{path}（要 *-tracks.json 或 .ass）")

    def blocks(self, t: float) -> list[dict]:
        if self.kind == "tracks":
            tu = int(t * 1e6)
            # 轨迹点可以是伸出画面、伸出横滚条带的整句虚框：取看得见的部分，整个看不见（还没进屏）的这一刻不出块
            out = [{"box": b, "text": e["text"], "noise": e["noise"], "ref": e["id"]}
                   for e in self.events if e["t_start"] <= tu < e["t_end"]
                   for b in [tracksio.visible(e, box_at(e, tu, self.drawn), self.size)] if b]
        else:
            out = []
            for i, e in enumerate(self.events):
                if e["t0"] <= t < e["t1"]:
                    ext = DC.extent(e, t)
                    if ext is not None:     # 行界留着（`\N` 换成换行）：余字按行断开要用
                        out.append({"box": list(ext), "text": "\n".join(e.get("rows") or [e["text"]]), "noise": False, "ref": i})
        return sorted(out, key=lambda b: (b["box"][1], b["box"][0]))


# ---- 文字 ----------------------------------------------------------------------------------------------------
def norm(s: str) -> str:
    """比字前的归一：`textfold.fold`（NFKC + 小书写假名折大：`ちょつと` 和 `ちょっと` 算同一句）之后只留内容字
    （`textfold.is_content_char`：空白、标点、符号、长音不比，OCR 丢了 `……` 不算读错；owner 12-07 认可）。"""
    return "".join(c for c in fold(s) if is_content_char(c))


def certain(item: dict) -> str:
    """真值里拿来比的字：`unreadable` 下标上的字换成占位符 `WILD`（不和任何字相同、不计分，只占一个字的位置）。"""
    raw = list(item["text"])
    for i in item.get("unreadable") or ():
        raw[i] = WILD
    return norm("".join(raw))


def targets(item: dict, clip: str, alt_policy: dict) -> list[str]:
    """拿来比的几种写法：确定的字，加清单里收下的 `alt`（`alt_policy["<clip>/<id>"]` 的 `use`）。"""
    out = [certain(item)]
    pol = alt_policy.get(f"{clip}/{item['id']}")
    if pol:
        out += [norm(a) for a in pol.get("use") or ()]
    return [x for x in out if x.replace(WILD, "")]


def frag(target: str, s: str) -> tuple[float, int, int]:
    """`s` 里和 `target` 最像的一截：(相似度, 起, 止)，相似度 = 2 × 对上的字 / (真值确定的字数 + 这一截里没对到占位上的长度)。

    对上的字取 `SequenceMatcher` 的匹配块；两头离群的匹配块（隔得老远碰巧相同的一个字）去掉能让相似度更高就去掉；
    真值两头没对上的字（读错的字、读不出的占位）这一截往外各扩同样多个字（不越过已认领的字）——`22:02` 读成 `22:01` 时那个 `1`
    算这一截里的错字、`??ms` 读成 `32ms` 时 `32` 是占位上的字，都不是块里多出来的字。
    只比确定的字：占位不进分子也不进分母；这一截里**对到占位上的字**（两头扩出来、正落在占位上的，和两个匹配块之间、最多和那段里的占位一样多的）不算长度，
    没对到占位上的照算——`???ABCD` 读成 `ABCX`，占位在前头、`X` 对的是 `D`，是错字（外审 2026-12-06）。"""
    if not target or not s:
        return 0.0, -1, -1
    mb = [m for m in SequenceMatcher(None, target, s, autojunk=False).get_matching_blocks() if m.size]
    if not mb:
        return 0.0, -1, -1
    wild = target.count(WILD)

    def val(bl):
        lo, hi = bl[0].b, bl[-1].b + bl[-1].size
        on_wild = 0
        k = bl[0].a
        while k > 0 and lo > 0 and s[lo - 1] != MASK:
            k, lo = k - 1, lo - 1
            on_wild += target[k] == WILD
        k = bl[-1].a + bl[-1].size
        while k < len(target) and hi < len(s) and s[hi] != MASK:
            on_wild += target[k] == WILD
            k, hi = k + 1, hi + 1
        for x, y in zip(bl, bl[1:]):
            on_wild += min(target[x.a + x.size:y.a].count(WILD), y.b - x.b - x.size)
        m = sum(x.size for x in bl)
        return 2 * m / (len(target) - wild + max(m, hi - lo - on_wild)), lo, hi

    best = val(mb)
    while len(mb) > 1:
        cand = max((val(mb[1:]), mb[1:]), (val(mb[:-1]), mb[:-1]), key=lambda x: x[0][0])
        if cand[0][0] <= best[0]:
            break
        best, mb = cand
    return best


def reading(blocks: list[dict], idx: list[int]) -> list[int]:
    return sorted(idx, key=lambda i: (round(blocks[i]["box"][1] / 8), blocks[i]["box"][0]))


def best_fragment(tgts: list[str], blocks: list[dict], cand: list[int], texts: dict[int, list[str]]):
    """定位到这处文字的块按阅读顺序拼起来，找最像的一截：(相似度, [(块, 字下标)…])。
    块不多（≤ `SUBSET_MAX`）时试保持顺序的任意几块（行间的振假名是单独的块，夹在两行正文中间），多了只试连续的几块。
    认领由 `claim` 做；这里给没认领上的条目报相似度（判残缺 / 读错），几种写法取最像的（都过 `SIM` 时取确定的字多的那种）。"""
    order = reading(blocks, cand)
    if len(order) <= SUBSET_MAX:
        runs = [[b for k, b in enumerate(order) if mask >> k & 1] for mask in range(1, 1 << len(order))]
    else:
        runs = [order[i:j] for i in range(len(order)) for j in range(i + 1, len(order) + 1)]
    per = [(0.0, [])] * len(tgts)
    for run in runs:
        s, where = "", []
        for b in run:
            s += "".join(texts[b])
            where += [(b, k) for k in range(len(texts[b]))]
        for n, tg in enumerate(tgts):
            sm, lo, hi = frag(tg, s)
            if sm > per[n][0] + 1e-9:
                per[n] = (sm, where[lo:hi])
    passed = [n for n in range(len(tgts)) if per[n][0] >= SIM]
    if passed:
        return per[max(passed, key=lambda n: (len(tgts[n].replace(WILD, "")), per[n][0], -n))]
    return max(per, key=lambda x: x[0], default=(0.0, []))


def score_moment(m: dict, blocks: list[dict], clip: str, alt_policy: dict) -> tuple[list[dict], list[dict], int]:
    """一个时刻：(逐条判定, 逐块状态, 认领受截断影响的组或条目数)。"""
    items = m["items"]
    ignore = m.get("ignore") or []
    tg = {it["id"]: targets(it, clip, alt_policy) for it in items}
    cand = {it["id"]: [i for i, b in enumerate(blocks) if on_item(b, it, tg[it["id"]])] for it in items}
    texts = {i: list(norm(b["text"])) for i, b in enumerate(blocks)}
    claimed_by, n_approx = claim(items, tg, cand, blocks, texts)
    rows = []
    for it in items:
        c = cand[it["id"]]
        if it["id"] in claimed_by:
            v, sm = "完整", None
        else:
            sm = best_fragment(tg[it["id"]], blocks, c, texts)[0] if c and tg[it["id"]] else 0.0
            v = "缺" if not c else "残缺" if sm >= PART else "读错"
        rows.append({"id": it["id"], "kind": it["kind"], "text": it["text"], "verdict": v,
                     "sim": None if sm is None else round(sm, 3), "located": int(bool(c)),
                     "noise_only": int(bool(c) and all(blocks[i]["noise"] for i in c)),
                     "blocks": claimed_by.get(it["id"], c)})
    done = {r["id"] for r in rows if r["verdict"] == "完整"}
    bstat = []
    for i, b in enumerate(blocks):
        on = [it for it in items if i in cand[it["id"]]]
        open_items = [it for it in on if it["id"] not in done]
        rest, whole = "", False
        if any(ch == MASK for ch in texts[i]):
            st = "认领"
            rest, whole = leftover(b, texts[i], [(it, tg[it["id"]]) for it in open_items], ignore)
            if rest:
                st = "认领+余字"
        elif open_items:
            st = "残读"
        elif on:
            st = "重复"
        elif in_ignore(b["box"], ignore):
            st = "ignore"
        else:
            st = "误报"
        bstat.append({"k": i, "text": b["text"], "noise": b["noise"], "status": st, "rest": rest, "rest_whole": whole})
    return rows, bstat, n_approx


def certain_len(t: str) -> int:
    return len(t) - t.count(WILD)


def window_fit(t: str, w: str) -> tuple[float, int, int]:
    """整截 `w` 当作 `t` 的读数：(相似度, 左缺, 右缺)。相似度不在 `w` 里挑子串，口径同 `frag`——
    `2 × 对上的字 / (确定的字数 + 这一截里没对到占位上的长度)`；左缺 / 右缺是 `t` 两头没对上、`w` 里也没有字对着的字数
    （`frag` 会把这一截往外扩同样多个字去对它们：`22:02` 读成 `22:01` 时 `1` 是错字，不能只取 `220` 把 `1` 甩成余字）。"""
    if not t or not w:
        return 0.0, 0, 0
    mb = [m for m in SequenceMatcher(None, t, w, autojunk=False).get_matching_blocks() if m.size]
    if not mb:
        return 0.0, 0, 0
    on_wild = t[mb[0].a - min(mb[0].a, mb[0].b):mb[0].a].count(WILD)
    end_a, end_b = mb[-1].a + mb[-1].size, mb[-1].b + mb[-1].size
    on_wild += t[end_a:end_a + min(len(t) - end_a, len(w) - end_b)].count(WILD)
    for x, y in zip(mb, mb[1:]):
        on_wild += min(t[x.a + x.size:y.a].count(WILD), y.b - x.b - x.size)
    m = sum(x.size for x in mb)
    return (2 * m / (certain_len(t) + max(m, len(w) - on_wild)),
            max(0, mb[0].a - mb[0].b), max(0, (len(t) - end_a) - (len(w) - end_b)))


def align_map(a: str, b: str) -> dict[int, int]:
    """`a` 的下标 -> `b` 里和它对上的下标（`SequenceMatcher` 的匹配块，单调）。"""
    return {m.a + k: m.b + k for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() for k in range(m.size)}


def grow(t: str, longer: str, s: str, lo: int, hi: int) -> tuple[int, int]:
    """写法 `t` 认领的一截 `s[lo:hi]` 沿两头**连续**往外扩，扩出去的字算这处文字的（收下的补全 `longer` 解释得了）：
    先把这一截按 `t` 对齐、`t` 再按 `longer` 对齐，得到这一截两头的字在补全里的位置（**沿整句的对齐关系**，不是只拿最长公共段定偏移）；
    两头的字要对得上（不然不知道补全从哪接），然后紧挨着的字和补全的下一个字逐字相同就收，一个对不上就停、不越过 `MASK`。
    看得见 `チ`、读到 `チャッRT…`：`ャッ` 收；看得见 `ABCD`、补全 `ABXYCD`、读到 `ABCDCD`：`D` 在补全里已是末字，后面的 `CD` 不收；
    隔着读错的字（`ABZZIJ` 对补全 `ABXYIJ`）不跳过去（外审 2026-12-06 第 2、3 轮）。"""
    w2t, t2l = align_map(s[lo:hi], t), align_map(t, longer)
    first, last = w2t.get(0), w2t.get(hi - lo - 1)
    nlo, nhi = lo, hi
    if last is not None and last in t2l:
        b, h = t2l[last] + 1, hi
        while b < len(longer) and h < len(s) and s[h] != MASK and s[h] == longer[b]:
            b, h = b + 1, h + 1
        nhi = h
    if first is not None and first in t2l:
        a, l = t2l[first] - 1, lo - 1
        while a >= 0 and l >= 0 and s[l] != MASK and s[l] == longer[a]:
            a, l = a - 1, l - 1
        nlo = l + 1
    return nlo, nhi


def windows(runs: list[list[int]], tgts: list[str], texts: dict):
    """`placements` 要试的窗口：每组块拼起来的一串 × 每种写法 × 逐个起点、逐个长度（长度只试过得了 `SIM` 门的范围）。
    产出 `(一串, 每个字的 (块, 字下标), 写法, 写法确定的字数, 起, 止)`。"""
    for run in runs:
        s, where = "", []
        for b in run:
            s += "".join(texts[b])
            where += [(b, k) for k in range(len(texts[b]))]
        for t in tgts:
            c, wild = certain_len(t), t.count(WILD)
            if not c:
                continue
            lmin = max(1, math.ceil(c * SIM / (2 - SIM) - 1e-9))
            lmax = math.floor(c * (2 - SIM) / SIM + 1e-9) + wild
            for lo in range(len(s)):
                for hi in range(lo + lmin, min(len(s), lo + lmax) + 1):
                    yield s, where, t, c, lo, hi


def placements(tgts: list[str], blocks: list[dict], cand: list[int], texts: dict) -> tuple[list, bool]:
    """一处文字所有过 `SIM` 的候选位置：`[(占用的 (块, 字下标) 集合, 相似度, 确定的字数, 要别人占着的字)]`，(候选, 是否有截断)。
    块的保序子集同 `best_fragment`（块多于 `SUBSET_MAX` 只试连续的几块，算截断）；每种写法在拼起来的一串里**逐个起点、逐个长度**列整截相似度过门的窗口
    （长度只试过得了门的范围：`SIM` 推出来的上下限），重叠的位置都列（`XAAAA` 里 `XA` 和末尾的 `AAA` 都在），由 `claim` 挑组合。
    窗口两头还有真值的字没对上（`window_fit` 的左缺 / 右缺）、外面紧挨着的又有字时，那个字是这处文字的错字，窗口要把它算进来——
    除非它被别的条目认领了（`frag` 扩到 `MASK` 就停的同一条规则）：这个字记进"要别人占着的字"，`claim` 在选中的组合里核对。
    短的写法另列一份沿收下的补全连续扩出去的（`grow`），扩出去的字算这处文字占用的、进冲突检查。
    同一个 (占用集合, 要别人占着的字) 只留最好的；按相似度、确定的字数、占用字数排，多于 `PLACE_MAX` 个截掉（算截断）；
    试过的窗口超过 `WINDOW_MAX` 就停止枚举（算截断）。"""
    order = reading(blocks, cand)
    cut = len(order) > SUBSET_MAX
    if not cut:
        runs = [[b for k, b in enumerate(order) if mask >> k & 1] for mask in range(1, 1 << len(order))]
    else:
        runs = [order[i:j] for i in range(len(order)) for j in range(i + 1, len(order) + 1)]
    found: dict[frozenset, tuple] = {}
    for n, (s, where, t, c, lo, hi) in enumerate(windows(runs, tgts, texts)):
        if n == WINDOW_MAX:
            cut = True
            break
        sm, need_l, need_r = window_fit(t, s[lo:hi])
        if sm < SIM:
            continue
        req = ({lo - 1} if need_l and lo > 0 else set()) | ({hi} if need_r and hi < len(s) else set())
        spans = {(lo, hi)} | {grow(t, t2, s, lo, hi) for t2 in tgts if certain_len(t2) > c}
        for a, b in spans:
            key = (frozenset(where[a:b]), frozenset(where[k] for k in req if not a <= k < b))
            if key not in found or (sm, c) > found[key]:
                found[key] = (sm, c)
    ranked = sorted(((pos, sm, c, req) for (pos, req), (sm, c) in found.items()),
                    key=lambda x: (-x[1], -x[2], -len(x[0]), len(x[3]), sorted(x[0]), sorted(x[3])))
    return ranked[:PLACE_MAX], cut or len(ranked) > PLACE_MAX


class _TooMany(Exception):
    pass


def claim(items: list[dict], tg: dict, cand: dict, blocks: list[dict], texts: dict) -> tuple[dict[str, list[int]], int]:
    """认领（会改 `texts`：认领过的字换成 `MASK`）：(`{条目 id: [块]}`, 受截断影响的组或条目数)。
    每处文字列出所有过门的候选位置（`placements`），在互不占用同一个字的组合里取最优：先认领的条数多，再相似度之和、确定的字数之和、
    占用的字数之和，还平就取按条目 id 排的第一个——**和真值的排列顺序无关**（`12345123` 对 `12345` + `123`、`ABCABCDEF` 对 `AB` / `BC` / `CD`
    都全认领；外审 2026-12-06 第 1–3 轮）。候选带的"要别人占着的字"（窗口外紧挨着的错字，见 `placements`）在选中的组合里要被别的条目占着，不然这个候选不成立。
    按共用块分组、组内回溯；某组试了 `SEARCH_MAX` 步还没完，或某处文字的候选被截断，
    这组退回贪心（按相似度、确定的字数挑，"要别人占着的字"得已经被先挑的占着），记一次"近似"、报告里列出来。"""
    live = [it["id"] for it in items if cand[it["id"]] and tg[it["id"]]]
    P, approx_ids = {}, set()
    for iid in live:
        P[iid], cut = placements(tg[iid], blocks, cand[iid], texts)
        if cut:
            approx_ids.add(iid)
    n_approx = sum(1 for iid in approx_ids if not P[iid])   # 截断后一个候选也没剩：这条判不上不一定是真没有，照样记近似
    live = sorted(iid for iid in live if P[iid])
    parent = {iid: iid for iid in live}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    owner: dict[int, str] = {}
    for iid in live:
        for b in {b for pos, _, _, req in P[iid] for b, _ in pos | req}:
            if b in owner:
                parent[root(iid)] = root(owner[b])
            else:
                owner[b] = iid
    groups: dict[str, list[str]] = {}
    for iid in live:
        groups.setdefault(root(iid), []).append(iid)

    chosen: dict[str, frozenset] = {}
    for ids in groups.values():
        ids = sorted(ids)
        best = None
        if not approx_ids & set(ids):
            nodes = [0]
            ub = [(0, 0.0, 0, 0)] * (len(ids) + 1)     # 后缀上界：剩下的条目都按各自最好的候选认领
            for i in range(len(ids) - 1, -1, -1):
                p = P[ids[i]]
                ub[i] = (ub[i + 1][0] + 1, ub[i + 1][1] + max(x[1] for x in p), ub[i + 1][2] + max(x[2] for x in p),
                         ub[i + 1][3] + max(len(x[0]) for x in p))

            def rec(i, used, pick, score):
                nonlocal best
                nodes[0] += 1
                if nodes[0] > SEARCH_MAX:
                    raise _TooMany
                if best is not None:
                    bound = (score[0] + ub[i][0], round(score[1] + ub[i][1], 9) + 1e-9, score[2] + ub[i][2], score[3] + ub[i][3])
                    if bound < best[0]:
                        return
                if i == len(ids):
                    if not all(req <= used for _, req in pick.values()):
                        return
                    canon = tuple((k, tuple(sorted(v[0]))) for k, v in sorted(pick.items()))
                    key = (score[0], round(score[1], 9), score[2], score[3])
                    if best is None or key > best[0] or (key == best[0] and canon < best[1]):
                        best = (key, canon, {k: v[0] for k, v in pick.items()})
                    return
                iid = ids[i]
                for pos, sm, ce, req in P[iid]:
                    if used.isdisjoint(pos):
                        pick[iid] = (pos, req)
                        rec(i + 1, used | pos, pick, (score[0] + 1, score[1] + sm, score[2] + ce, score[3] + len(pos)))
                        del pick[iid]
                rec(i + 1, used, pick, score)
            try:
                rec(0, frozenset(), {}, (0, 0.0, 0, 0))
            except _TooMany:
                best = None
        if best is None:
            n_approx += 1
            used: set = set()
            for pos, _, _, iid, req in sorted(((pos, sm, ce, iid, req) for iid in ids for pos, sm, ce, req in P[iid]),
                                              key=lambda x: (-x[1], -x[2], -len(x[0]), x[3], len(x[4]), sorted(x[0]), sorted(x[4]))):
                if iid not in chosen and used.isdisjoint(pos) and req <= used:
                    chosen[iid] = pos
                    used |= pos
        else:
            chosen.update(best[2])
    for iid, pos in chosen.items():
        for b, k in pos:
            texts[b][k] = MASK
    return {iid: sorted({b for b, _ in pos}) for iid, pos in chosen.items()}, n_approx


def char_boxes(block: dict) -> list | None:
    """块里每个比较字（`norm` 之后）的框，按字在原文里的位置在块框里等分估出来：按换行分行、行高等分，
    一行里按原文的字数等分（标点、空白也占位）；只有一行、框比宽还高的当竖排，沿竖向等分。
    返回 `[(x0, y0, x1, y1, 行号)]`；原文逐字归一拼起来和整句归一不一样时（NFKC 合并了前后字）定位不了，返回 None。"""
    x0, y0, x1, y1 = block["box"]
    lines = block["text"].split("\n")
    vertical = len(lines) == 1 and (y1 - y0) > (x1 - x0) and len(lines[0]) > 1
    out = []
    for li, line in enumerate(lines):
        n = max(len(line), 1)
        for j, ch in enumerate(line):
            for _ in norm(ch):
                if vertical:
                    out.append((x0, y0 + (y1 - y0) * j / n, x1, y0 + (y1 - y0) * (j + 1) / n, li))
                else:
                    ly0, ly1 = y0 + (y1 - y0) * li / len(lines), y0 + (y1 - y0) * (li + 1) / len(lines)
                    out.append((x0 + (x1 - x0) * j / n, ly0, x0 + (x1 - x0) * (j + 1) / n, ly1, li))
    return out if len(out) == len(norm(block["text"])) else None


def whole_sim(t: str, piece: str) -> float:
    """整段比：`2 × 对上的字 / (确定的字数 + 这一截里没对到占位上的长度)`，不挑子串（`frag` 会挑最像的一截，这里要整截都像）。"""
    m = sum(x.size for x in SequenceMatcher(None, t, piece, autojunk=False).get_matching_blocks())
    return 2 * m / (certain_len(t) + len(piece) - min(t.count(WILD), len(piece) - m)) if piece else 0.0


def near(box, item_box) -> bool:
    """这一截的估计框和条目框挨着：条目框往四周放宽一个行高（两者里高的那个）后有交集。"""
    pad = max(item_box[3] - item_box[1], box[3] - box[1])
    grown = (item_box[0] - pad, item_box[1] - pad, item_box[2] + pad, item_box[3] + pad)
    return inter(box, grown) > 0


def leftover(block: dict, chars: list[str], open_items: list[tuple[dict, list[str]]], ignore: list[dict]) -> tuple[str, bool]:
    """认领过的块里剩下的字：`MASK` 之外连成的每一截，再按行断开（两行各自的行尾、行首不拼成一截）。
    整截挨着这个块上某处没认领上的文字的框（`near`）、且和它的相似度到 `PART`（`whole_sim`）的，是那处文字的读数，不算
    （星铁任务导航 `13クエスト…` 的 `13` 是 L3 键读错，块框连图标一起框、等分估出的位置差了一截，靠这条认出来；远处、只共一个字的 `ZZ3ZZ` 不算）；
    否则**逐字**判：估计框一半以上在 ignore 框的并集里、或在某处没认领上的文字的框里的字不算（那处文字已经判了读错 / 残缺，不重复扣），
    框外的字照记余字（`ABCZZZZZZ`、L3 的框只盖两个 Z 时余字是另外四个 Z）。
    返回 (余字, 是否按整块判过)：位置估不出（`char_boxes` 返回 None）时每一截都按整块的框判，不管豁免没豁免都标出来（外审 2026-12-06 第 1–3 轮）。"""
    cb = char_boxes(block)
    runs, cur = [], []
    for k, ch in enumerate(chars):
        if ch == MASK or (cur and cb is not None and cb[k][4] != cb[cur[-1]][4]):
            if cur:
                runs.append(cur)
            cur = [] if ch == MASK else [k]
        else:
            cur.append(k)
    if cur:
        runs.append(cur)
    rest = []
    for run in runs:
        piece = "".join(chars[k] for k in run)
        if cb is None:                  # 位置估不出：整截都按整块的框判
            box = block["box"]
            if in_ignore(box, ignore) or any(locates(box, it["box"]) for it, _ in open_items):
                continue
        else:
            bs = [cb[k] for k in run]
            box = (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))
        if any(near(box, it["box"]) and max((whole_sim(t, piece) for t in tgts), default=0.0) >= PART for it, tgts in open_items):
            continue
        if cb is not None:              # 逐字：估计框一半以上在 ignore 并集里、或在某处没认领上的文字框里的字不算，框外的照算
            piece = "".join(chars[k] for k in run
                            if not (covered(cb[k][:4], [g["box"] for g in ignore]) >= IGNORE_COVER
                                    or any(covered(cb[k][:4], [it["box"]]) > LOC for it, _ in open_items)))
        if piece:
            rest.append(piece)
    return "".join(rest), cb is None and bool(runs)


def score(truth: dict, product: Product, alt_policy: dict) -> list[dict]:
    """逐时刻：`{"t", "rows", "blocks", "fp", "leftover"}`。"""
    out = []
    for m in truth["moments"]:
        blocks = product.blocks(m["t"])
        rows, bs, n_approx = score_moment(m, blocks, truth["clip"], alt_policy)
        out.append({"t": m["t"], "rows": rows, "blocks": bs,
                    "fp": sum(1 for b in bs if b["status"] == "误报"),
                    "leftover": sum(1 for b in bs if b["status"] == "认领+余字"),
                    "leftover_whole": sum(1 for b in bs if b["rest_whole"]), "claim_approx": n_approx})
    return out


def moment_key(t: float) -> str:
    """计数记录的时刻键：浮点的 `repr` 是无损的（`14893.29` 和 `14893.3` 不会撞；`:g` 会把两者都写成 `14893.3`）。"""
    return f"t{t!r}"


def records(truth: dict, product: Path | None, alt_policy: dict, unmeasured: str) -> list[dict]:
    """给 `evalset` 的逐条记录：每处文字一条（判定 + `sim` / `located` / `noise_only`），每个时刻一条误报计数（`verdict` = 计数）。"""
    if product is None or not product.is_file():
        out = []
        for m in truth["moments"]:
            out += [{"item": it["id"], "kind": it["kind"], "verdict": unmeasured, "metrics": {}} for it in m["items"]]
            out.append({"item": f"{moment_key(m['t'])}/误报", "kind": "误报", "verdict": unmeasured, "metrics": {}, "count": True})
        return out
    out = []
    for mo in score(truth, Product(product, truth.get("size")), alt_policy):
        for r in mo["rows"]:
            met = {"located": r["located"], "noise_only": r["noise_only"]}
            if r["sim"] is not None:
                met["sim"] = r["sim"]
            out.append({"item": r["id"], "kind": r["kind"], "verdict": r["verdict"], "metrics": met})
        out.append({"item": f"{moment_key(mo['t'])}/误报", "kind": "误报", "verdict": "计数", "count": True,
                    "metrics": {"n": mo["fp"] + mo["leftover"], "误报块": mo["fp"], "余字": mo["leftover"],
                                "余字按整块判": mo["leftover_whole"], "认领近似": mo["claim_approx"]}})
    return out


def suite_records(sample: dict, arm: str, man: dict, resolve, unmeasured: str) -> list[dict]:
    """evalset 的 adapter（尺名 `events`）：样本 = `truth`（真值）+ `tracks`（产物模板）；`alt` 收录表在清单顶层。"""
    truth = json.loads(resolve(sample["truth"]).read_text(encoding="utf-8"))
    return records(truth, resolve(sample["tracks"]), man.get("alt", {}), unmeasured)


def summary(rows: list[dict], fp: int, leftover: int, whole: int = 0, approx: int = 0) -> list[str]:
    kinds = sorted({r["kind"] for r in rows}, key=lambda k: (k in ASIDE, k))
    lines = []
    for k in [k for k in kinds if k not in ASIDE] + ["全部（不含 other）"] + [k for k in kinds if k in ASIDE]:
        sel = [r for r in rows if r["kind"] == k or (k.startswith("全部") and r["kind"] not in ASIDE)]
        if not sel:
            continue
        c = Counter(r["verdict"] for r in sel)
        lines.append(f"  {k:<12}" + " / ".join(str(c[v]) for v in VERDICTS) + f"（{len(sel)}）"
                     f"  定位到 {sum(r['located'] for r in sel)}、只被 noise 定位 {sum(r['noise_only'] for r in sel)}")
    lines.append(f"  误报：块 {fp}、认领块里的余字 {leftover}（ignore 区域里的不算）"
                 + (f"；{whole} 个认领过的块剩下的字位置估不出、按整块判过（含因此豁免的）" if whole else ""))
    if approx:
        lines.append(f"  **认领有 {approx} 处受截断影响、是近似结果**（块、窗口、候选截断或回溯超步数；退回贪心的组，或截断后没剩候选的条目）")
    return lines


def load_alt(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8")).get("alt", {}) if path else {}


def cmd_score(a) -> int:
    truth = json.loads(Path(a.truth).read_text(encoding="utf-8"))
    alt = load_alt(a.alt)
    res = score(truth, Product(Path(a.product), truth.get("size")), alt)
    rows = [r for mo in res for r in mo["rows"]]
    print(f"== {truth['clip']}  {a.product}（{len(res)} 个时刻、{len(rows)} 处文字；alt 收 "
          f"{sum(1 for k in alt if k.startswith(truth['clip'] + '/'))} 条）")
    if a.rows:
        for mo in res:
            print(f" t={mo['t']}")
            for r in mo["rows"]:
                print(f"   {r['id']:<12}{r['kind']:<10}{r['verdict']:<3} sim {r['sim'] if r['sim'] is not None else '—':<6}"
                      f"{' noise' if r['noise_only'] else ''}  {r['text'][:30]!r}")
            for b in mo["blocks"]:
                if b["status"] != "认领" or b["rest_whole"]:
                    print(f"     块{b['k']:<3}{b['status']:<6}{' noise' if b['noise'] else ''}  {b['text'][:30]!r}"
                          + (f"  余 {b['rest'][:20]!r}" if b["status"] == "认领+余字" else "")
                          + ("（位置估不出，按整块判）" if b["rest_whole"] else ""))
    print("按类：完整 / 残缺 / 读错 / 缺（总数）")
    print("\n".join(summary(rows, sum(m["fp"] for m in res), sum(m["leftover"] for m in res),
                            sum(m["leftover_whole"] for m in res), sum(m["claim_approx"] for m in res))))
    return 0


# ---- 旧口径对照 -----------------------------------------------------------------------------------------------
LEGACY = (("n_onscreen", "处数"), ("missed", "漏"), ("spurious", "多框"), ("noise_text", "noise 框住真文字"),
          ("noise_only", "只被 noise 框到"))


def legacy_moment(m: dict, blocks: list[dict]) -> tuple[dict, dict]:
    """只按位置：(五个数, 明细)。"落在这处文字上"同 `on_item`（比字时真值的 `alt` 全用上：这里只问框没框到）。"""
    ignore = m.get("ignore") or []
    tg = {it["id"]: [certain(it), *(norm(x) for x in it.get("alt") or ())] for it in m["items"]}
    cand = {it["id"]: [i for i, b in enumerate(blocks) if on_item(b, it, tg[it["id"]])] for it in m["items"]}
    on_text = {i for c in cand.values() for i in c}
    missed = [it for it in m["items"] if not cand[it["id"]]]
    spur = [i for i, b in enumerate(blocks) if i not in on_text and not in_ignore(b["box"], ignore)]
    ign = [i for i, b in enumerate(blocks) if i not in on_text and in_ignore(b["box"], ignore)]
    nt = [i for i, b in enumerate(blocks) if b["noise"] and i in on_text]
    no = [it for it in m["items"] if cand[it["id"]] and all(blocks[i]["noise"] for i in cand[it["id"]])]
    nums = {"n_onscreen": len(m["items"]), "missed": len(missed), "spurious": len(spur), "noise_text": len(nt),
            "noise_only": len(no)}
    det = {"missed": [f"{it['id']} {it['kind']} {it['text'][:20]!r}" for it in missed],
           "spurious": [f"块{i} {blocks[i]['text'][:20]!r}" for i in spur],
           "ignore": [f"块{i} {blocks[i]['text'][:20]!r}" for i in ign],
           "noise_text": [f"块{i} {blocks[i]['text'][:20]!r}" for i in nt],
           "noise_only": [f"{it['id']} {it['text'][:20]!r}" for it in no]}
    return nums, det


def cmd_legacy(a) -> int:
    truth = json.loads(Path(a.truth).read_text(encoding="utf-8"))
    old = json.loads(Path(a.old).read_text(encoding="utf-8"))
    prod = Product(Path(a.tracks), drawn=True)
    tot_new, tot_old, bad = Counter(), Counter(), 0
    print(f"== {truth['clip']}：旧判定 {a.old} 对 {a.tracks}")
    for m, s in zip(truth["moments"], old["samples"], strict=True):
        if abs(m["t"] - s["t"]) > 1e-6:
            raise SystemExit(f"时刻对不上：{m['t']} / {s['t']}")
        blocks = prod.blocks(m["t"])
        got = [(b["noise"], b["text"]) for b in blocks]
        want = [(b["noise"], b["text"]) for b in s["blocks"]]
        if got != want:
            raise SystemExit(f"t={m['t']}：块和旧文件列的不一样（{len(got)} 对 {len(want)}）——产物不是旧判定的那一版？")
        nums, det = legacy_moment(m, blocks)
        olds = {k: s.get(f"label_{k}") for k, _ in LEGACY}
        diff = [k for k, _ in LEGACY if nums[k] != olds[k]]
        bad += bool(diff)
        tot_new.update(nums)
        tot_old.update({k: v or 0 for k, v in olds.items()})
        print(f" t={m['t']:<8}" + "  ".join(f"{lab} {olds[k]}->{nums[k]}" + ("*" if k in diff else "") for k, lab in LEGACY))
        if diff or a.rows:
            for k in ("missed", "spurious", "ignore", "noise_text", "noise_only"):
                if det[k]:
                    print(f"     {k}: " + " | ".join(det[k]))
            if s.get("label_note"):
                print(f"     旧注：{s['label_note']}")
    print(" 合计（旧 -> 新）：" + "  ".join(f"{lab} {tot_old[k]}->{tot_new[k]}" for k, lab in LEGACY)
          + f"；{bad} / {len(truth['moments'])} 个时刻有不同（* 标出）")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score")
    s.add_argument("truth")
    s.add_argument("product")
    s.add_argument("--alt", default="", help="带 `alt` 收录表的清单（evalset 的事件级清单）；不给 = 一条 alt 都不收")
    s.add_argument("--rows", action="store_true", help="逐条、逐块列出")
    s.set_defaults(fn=cmd_score)
    g = sub.add_parser("legacy")
    g.add_argument("truth")
    g.add_argument("old")
    g.add_argument("tracks")
    g.add_argument("--rows", action="store_true", help="每个时刻都列明细（默认只列有不同的）")
    g.set_defaults(fn=cmd_legacy)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
