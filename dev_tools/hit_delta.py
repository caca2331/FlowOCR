"""两条 A/B 臂的**命中集合差**，按内容字数分三档。

存在的理由（methodology-audit-3 报告 §1）：docs/dev-guide/verification.md「有原文剧本时：三档、命中集合、重复认领」 立过一条对的规矩——
三档分类**不能跨臂比**，因为 `gap_short + gap_long ≡ dialogue_entries − dialogue_hit`，
周围条目被匹配上之后，长 gap 里的漏条会被**重新分桶**成短 gap。
但那条规矩顺手把唯一能看"收益落在哪一档"的口径也关掉了，而没有补替代品。

替代品就是这个：**命中是一个集合**，集合差不经过 gap 分桶，跨臂比是合法的。
而 `script_align` 的 JSON 只写 `dialogue_hit` 这个**数**、逐条清单只有 `missed`，
所以这个差算不出来——这里把它补上。

**默认按归一化文本的多重集求差，不按 key。** `align()` 给同文本的多条剧本条目挑的是
"游标前方第一条"，游标错开一格就会让命中从 keyA 挪到 keyB；按 key 求差会把这种
纯记账变动算成"丢了一条又新增一条"（实测 f1 按 key 是 +108/−42、按文本是 +91/−25，
净值都是 +66）。要看 key 口径用 `--by key`。

判据一律复用 `script_align`（`align` / `is_dialogue` / `read_subs`）和
`evalkit.triviality`，**不在这里重写第二份**——这个项目在"同一条规则抄两份"上
栽过（methodology-audit 报告：5 个工具各写各的 SRT 解析）。

**代价侧一并报：「重复认领」。** 收益（命中）单看会把噪音当成免费的：
任何往轨里多灌条目的改动，在命中这把尺下都显得有效（docs/dev-guide/verification.md「有原文剧本时：三档、命中集合、重复认领」）。
所以这里同时数：输出里某条剧本行出现的次数，比**整部剧本**里它的条数多出多少。
这个判据不依赖游标、不依赖 gap 分桶、不依赖参照的时间轴，只数两个多重集，
而且能在**匹配器输出**上算（`unmatched_subs` 那个"幽灵条目上限"在这里结构上恒为 0，
它量不了任何东西）。

> **它是报警，不是已确认的错误数**（methodology-audit-4 报告 §1 纠正了
> 审计三 §1.5 的措辞）。反例：剧本只有一句、视频真的播了两次（回想/回读/重播——
> 产品目标里明确要求支持），A 抓到一次、B 抓到两次，**两边都没错**，
> 这个数却从 0 变成 1。而且即便每臂的超额数各自是错误的下界，
> **两个下界之差也不是错误增量的下界**。
> 所以：可以说"重复认领涨了多少"，不能换算成"多了多少条确认的错"，
> 也不能用它定位是哪一处错。

**命中要有 OCR 文本支撑**（2026-10-05，09-26 审计）：量的是匹配器的输出，文本已换成剧本原文，游标对齐必然逐字命中；
而参照匹配器会按上下文动量把剧本行填在没读到这句的 cue 上（yuka f5 发饰误读的 `大` / `米`）。所以一条剧本行要在认领它的
输出 cue 时段里、喂给匹配器的那份 OCR（`tmp/match/ours{N}{SUFFIX}.srt`）有一条和它共有足够多的内容字（`script_align.FILL_SIM`），才进命中；
其余的另记「填位」一列（`script_align.text_support`）。不分开的话，往主轨里灌垃圾 cue 的改动在这把尺上显得有收益。

用法（**臂名以 `-` 开头，必须写成 `--b=-xxx`**，空格形式会被 argparse 当成选项）：
    python dev_tools/hit_delta.py 1 2 3 4 5 --b=-sr20mb

逐条配对的版本是 `evalset.py` 的 `script_hit` 尺（本文件的 `records` / `compare_report`，同一套判据）：
每部片子参照圈出的区间里每一行对白一条记录（命中 / 填位 / 未命中），`compare` 列出判定变了的每一行，再印这里的这张表。
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # 正式包（没装 flowocr 的 venv 里也能跑）
from flowocr.artifacts import evalkit  # noqa: E402
from flowocr import paths  # noqa: E402
from flowocr.analyze import script_align as SA  # noqa: E402

ROOT = paths.data_root()
"""**素材与产物的根**（worktree 里解析回主 checkout，见 flowocr.paths）。
不是这份代码所在的目录——槽里没有 `data/corpus` 和 `tmp/match`。"""
SCRIPT_RAW = ROOT / "data/corpus/mocai/script-raw/Scripts"
SCRIPT_JP = ROOT / "data/corpus/mocai/script-jp/Scripts"
GT = ROOT / "data/corpus/mocai/game_text"


def reset(script) -> None:
    for e in script:
        e.matched, e.sim = -1, 0.0


def load_script():
    return SA.load_script(SCRIPT_RAW, SCRIPT_JP)


def film_span(script, n: int, window: int, fuzzy: float) -> tuple[int, int]:
    """参照字幕（随素材来的 `lower<N>_jp.ass`）对上剧本的下标区间：两臂共用的分母。"""
    reset(script)
    SA.align(script, SA.read_subs([GT / f"lower{n}_jp.ass"]), window, fuzzy)
    got = [i for i, e in enumerate(script) if e.matched >= 0]
    evalkit.require_nonzero(len(got), f"input{n} 的参照字幕对上剧本的条目", "圈不出区间，两臂就没有共同分母")
    return min(got), max(got)


def arm_files(md: Path, n: int, suffix: str) -> tuple[Path, Path]:
    """一条臂的匹配器输出（`ours{N}{SUFFIX}_jp.ass`）和喂给匹配器的那份 OCR（`head2head.sh` 抄进来的 `ours{N}{SUFFIX}.srt`）。"""
    return md / f"ours{n}{suffix}_jp.ass", md / f"ours{n}{suffix}.srt"


def claims(script, subs_path: Path, ocr_path: Path, span, window: int, fuzzy: float) -> tuple[list[int], list[int]]:
    """跑一遍游标对齐，返回区间里对白行的**有 OCR 文本支撑的**命中、**填位**（剧本下标，按剧本顺序）。区间由参照字幕圈出，两臂共用。

    命中要 OCR 读到过这一行（`script_align.text_support`）：匹配器输出的文本已换成剧本原文，游标对齐必然逐字命中，
    而匹配器会按上下文把剧本行填在没读到这句的 cue 上（2026-10-05 起分开记，见模块说明）。"""
    reset(script)
    st = SA.align(script, SA.read_subs([subs_path]), window, fuzzy)
    ok = SA.text_support(script, st["sub_hit"], SA.read_timed([subs_path]), SA.read_ocr([ocr_path]))
    lo, hi = span
    got = [i for i, e in enumerate(script) if SA.is_dialogue(e) and lo <= i <= hi and e.matched >= 0]
    return [i for i in got if i in ok], [i for i in got if i not in ok]


def hits(script, subs_path: Path, ocr_path: Path, span, window: int, fuzzy: float) -> tuple[Counter, Counter, Counter]:
    """`claims` 折成多重集：(命中的文本, 命中的 key, 填位的文本)。"""
    sup, fill = claims(script, subs_path, ocr_path, span, window, fuzzy)
    return (Counter(script[i].text for i in sup), Counter(script[i].key for i in sup),
            Counter(script[i].text for i in fill))


def overclaim(subs, have: Counter) -> int:
    """输出里比**整部剧本**多出来的条目数——**重复认领报警**，不是已确认的错误数。

    真实重播（回想/回读）也会让它涨，见模块 docstring 里的反例。
    """
    out = Counter(SA.norm(t) for _, t, _ in subs if SA.norm(t))
    return sum((out - have).values())


def classify(c: Counter, text_of: dict[str, str] | None) -> dict[str, int]:
    out = {cls: 0 for cls in evalkit.CLASSES}
    for k, n in c.items():
        out[evalkit.triviality(text_of[k] if text_of else k)] += n
    return out


# ---- evalset 的 adapter（尺名 `script_hit`）---------------------------------------------------------------------
HIT, FILL, NONE = "命中", "填位", "未命中"
_CACHE: dict = {}


def _script():
    if "script" not in _CACHE:
        s = load_script()
        _CACHE["script"] = s
        _CACHE["have"] = Counter(SA.norm(e.text) for e in s if SA.norm(e.text))
    return _CACHE["script"]


def records(sample: dict, arm: str, man: dict, resolve, unmeasured: str) -> list[dict]:
    """一部片子一组记录：参照圈出的区间里每一行对白一条（同一个编号下的第几行），判定 `命中` / `填位` / `未命中`，
    外加一条重复认领计数（`verdict` = 计数）。编号默认是归一化前的剧本文本（`by: "text"`，同本工具的默认口径：
    同文本的几行只比条数，游标错开一格不算一增一减），`by: "key"` 用剧本 key。
    `arm` 是 `head2head.sh` 的 SUFFIX（空串 = 默认臂），匹配器输出在清单的 `match_dir`（默认 `tmp/match`）。"""
    window, fuzzy, by = man.get("window", 400), man.get("fuzzy", 0.75), man.get("by", "text")
    script = _script()
    n = sample["film"]
    span_key = (n, window, fuzzy)
    if span_key not in _CACHE:
        _CACHE[span_key] = film_span(script, n, window, fuzzy)
    lo, hi = _CACHE[span_key]
    groups: dict[str, list[int]] = {}
    for i in range(lo, hi + 1):
        if SA.is_dialogue(script[i]):
            groups.setdefault(script[i].text if by == "text" else script[i].key, []).append(i)
    subs, ocr = arm_files(resolve(man.get("match_dir", "tmp/match")), n, arm)
    measured = subs.exists() and ocr.exists()
    sup, fill = claims(script, subs, ocr, (lo, hi), window, fuzzy) if measured else ([], [])
    sup, fill = set(sup), set(fill)
    out = []
    for gid, idx in groups.items():
        order = [i for i in idx if i in sup] + [i for i in idx if i in fill] + [i for i in idx if i not in sup | fill]
        for k, i in enumerate(order):
            v = unmeasured if not measured else HIT if i in sup else FILL if i in fill else NONE
            out.append({"item": f"{gid}#{k + 1}", "kind": evalkit.triviality(script[i].text), "verdict": v,
                        "metrics": {}, "text": script[i].text, "idx": i})
    if measured:
        oc = overclaim(SA.read_subs([subs]), _CACHE["have"])
        out.append({"item": "@重复认领", "kind": "重复认领", "verdict": "计数", "count": True, "metrics": {"n": oc}})
    else:
        out.append({"item": "@重复认领", "kind": "重复认领", "verdict": unmeasured, "count": True, "metrics": {}})
    return out


def compare_report(A: dict, B: dict, arm_a: str, arm_b: str) -> None:
    """`evalset compare` 里按本工具的表印：每部片子的命中、净、新增 / 丢失按三档、重复认领、填位（有内容）。"""
    P, T, C = evalkit.CLASSES
    name_a, name_b = arm_a or "默认", arm_b or "默认"
    print(f"\n命中集合差（剧本命中，按清单的编号口径）：**{name_a} -> {name_b}**，分档口径同 evalkit.triviality")
    print(f"{'片':<5}{'基准':>7}{'对比':>7}{'净':>6}{'新增':>6}{'丢失':>6}"
          f"{P:>12}{T:>16}{C:>16}{'重复认领':>12}{'填位（有内容）':>16}")
    samples = list(dict.fromkeys(k[1] for k in A if k[0] == "script_hit"))
    rows = []
    for s in samples:
        keys = [k for k in A if k[0] == "script_hit" and k[1] == s and k in B
                and {A[k]["verdict"], B[k]["verdict"]}.isdisjoint({"计数", "未测"})]
        if not keys:
            continue
        ha = [k for k in keys if A[k]["verdict"] == HIT]
        hb = [k for k in keys if B[k]["verdict"] == HIT]
        gained = [k for k in keys if B[k]["verdict"] == HIT and A[k]["verdict"] != HIT]
        lost = [k for k in keys if A[k]["verdict"] == HIT and B[k]["verdict"] != HIT]
        cls = {c: sum(1 for k in gained if A[k]["kind"] == c) - sum(1 for k in lost if A[k]["kind"] == c)
               for c in evalkit.CLASSES}
        oa, ob = (X.get(("script_hit", s, "@重复认领"), {}).get("metrics", {}).get("n") for X in (A, B))
        fa = [k for k in keys if A[k]["verdict"] == FILL]
        fb = [k for k in keys if B[k]["verdict"] == FILL]
        fac, fbc = (sum(1 for k in f if A[k]["kind"] == C) for f in (fa, fb))
        net = len(hb) - len(ha)
        print(f"{s:<5}{len(ha):>7}{len(hb):>7}{net:>+6}{len(gained):>+6}{-len(lost):>+6}"
              + "".join(f"{cls[c]:>+12}" if c == P else f"{cls[c]:>+16}" for c in evalkit.CLASSES)
              + f"{f'{oa}->{ob}':>12}" + f"{f'{len(fa)}({fac})->{len(fb)}({fbc})':>18}")
        rows.append((s, cls[C], net, (ob or 0) - (oa or 0)))
        gid = lambda k: k[2].rsplit("#", 1)[0]  # noqa: E731
        first = {}
        for k in ha:
            first[gid(k)] = min(first.get(gid(k), A[k]["idx"]), A[k]["idx"])
        lost_g = {gid(k): A[k]["text"] for k in lost if A[k]["kind"] == C}
        ex = [lost_g[g] for g in sorted(lost_g, key=first.get)]
        if ex:
            print(f"      丢失的『{C}』样例：" + " | ".join(x[:26] for x in ex[:5]))
    print(f"**只有 `{C}` 这一档是『该抓到而没抓到』**：" + "  ".join(f"{s} {d:+d}" for s, d, _, _ in rows))
    print("**代价侧报警**（重复认领，是报警不是已确认的错）：每多拿 1 条净覆盖，重复认领涨几条——"
          + "  ".join(f"{s} {(do / net if net else float('nan')):.1f}" for s, _, net, do in rows))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("films", nargs="+", type=int, help="片号，如 1 2 3 4 5")
    ap.add_argument("--a", default="", help="基准臂的 head2head.sh SUFFIX（空 = 默认臂）")
    ap.add_argument("--b", required=True,
                    help="对比臂的 SUFFIX。**写成 `--b=-sr20mb`**：SUFFIX 以 `-` 开头，"
                         "空格形式 argparse 会当成另一个选项（arm_table 踩过同一个坑）")
    ap.add_argument("--match-dir", default=str(ROOT / "tmp/match"),
                    help="匹配器输出所在目录（ours{N}{SUFFIX}_jp.ass）")
    ap.add_argument("--by", choices=("text", "key"), default="text",
                    help="按归一化文本的多重集求差（默认）还是按剧本 key。"
                         "**key 口径会把同文本条目之间的记账变动算成一增一减**")
    ap.add_argument("--window", type=int, default=400, help="和 script_align 保持一致")
    ap.add_argument("--fuzzy", type=float, default=0.75, help="同上")
    ap.add_argument("--show", type=int, default=5, help="列几条丢失的『有内容』行")
    a = ap.parse_args()

    md = Path(a.match_dir)
    script = load_script()
    text_of = {e.key: e.text for e in script}
    P, T, C = evalkit.CLASSES
    # 两侧都要能写"默认"：把旧默认冻成命名臂之后，**基准臂常常是那条命名臂、
    # 对比臂才是默认**（audit-5 §2 的 `-band0` -> 默认就是这个方向）。
    name_a, name_b = a.a or "默认", a.b or "默认"
    print(f"命中集合差（{a.by} 口径）：**{name_a} -> {name_b}**，分档口径同 evalkit.triviality")
    have = Counter(SA.norm(e.text) for e in script if SA.norm(e.text))
    print(f"{'片':<5}{'基准':>7}{'对比':>7}{'净':>6}{'新增':>6}{'丢失':>6}"
          f"{P:>12}{T:>16}{C:>16}{'重复认领':>12}{'填位（有内容）':>16}")
    rows = []
    for n in a.films:
        (pa, oa_), (pb, ob_) = arm_files(md, n, a.a), arm_files(md, n, a.b)
        for p in (pa, pb, oa_, ob_):
            if not p.exists():
                raise SystemExit(f"{p} 不在——那条臂还没跑过？")
        span = film_span(script, n, a.window, a.fuzzy)
        ta, ka, fa = hits(script, pa, oa_, span, a.window, a.fuzzy)
        tb, kb, fb = hits(script, pb, ob_, span, a.window, a.fuzzy)
        ca, cb = (ta, tb) if a.by == "text" else (ka, kb)
        gained, lost = cb - ca, ca - cb
        g = classify(gained, None if a.by == "text" else text_of)
        l = classify(lost, None if a.by == "text" else text_of)
        net = sum(cb.values()) - sum(ca.values())
        oa = overclaim(SA.read_subs([pa]), have)
        ob = overclaim(SA.read_subs([pb]), have)
        print(f"f{n:<4}{sum(ca.values()):>7}{sum(cb.values()):>7}{net:>+6}"
              f"{sum(gained.values()):>+6}{-sum(lost.values()):>+6}"
              + "".join(f"{g[c]-l[c]:>+12}" if c == P else f"{g[c]-l[c]:>+16}"
                        for c in evalkit.CLASSES)
              + f"{f'{oa}->{ob}':>12}"
              + f"{f'{sum(fa.values())}({classify(fa, None)[C]})->{sum(fb.values())}({classify(fb, None)[C]})':>18}")
        rows.append((n, g[C] - l[C], net, ob - oa))
        if a.show:
            ex = [t if a.by == "text" else text_of[t]
                  for t in lost
                  if evalkit.triviality(t if a.by == "text" else text_of[t]) == C]
            if ex:
                print(f"      丢失的『{C}』样例：" + " | ".join(x[:26] for x in ex[:a.show]))
    print("命中 = 有 OCR 文本支撑的认领（认领它的输出 cue 时段里，原始 OCR 有一条和这一行共有的内容字过半，"
          "或 ≥3 字且占那条 OCR 过半：`script_align.FILL_SIM`）；匹配器按上下文填在没读到这句的 cue 上的另记『填位』，不进命中（2026-10-05 起）。")
    print(f"\n**只有 `{C}` 这一档是『该抓到而没抓到』**（owner 2026-09-06）："
          + "  ".join(f"f{n} {d:+d}" for n, d, _, _ in rows))
    print("三档在这里**可以跨臂比**：命中是集合，集合差不经过 gap 的长/短分桶。"
          "（`script_align` 的三档不行——那是 gap 分桶的产物）")
    print("**代价侧报警**：每多拿 1 条净覆盖，重复认领涨几条——"
          + "  ".join(f"f{n} {(do/net if net else float('nan')):.1f}"
                      for n, _, net, do in rows)
          + "\n  重复认领 = 输出里某条剧本行比整部剧本多出来的次数。"
            "**是报警，不是已确认的错**："
            "\n  真实重播（回想/回读，产品目标要求支持）也会让它涨，"
            "而且两臂之差不是错误增量的下界（methodology-audit-4 报告 §1）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
