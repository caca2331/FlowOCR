"""结构化评测：固定样本清单 -> 逐条记录 -> 两臂逐条配对（共同集合、只在一边、判定怎么变的）。

    python dev_tools/evalset.py build <清单.json> --arm <臂> [--src <另一份 src>] [--products <目录>] [-- 建轨参数]
    python dev_tools/evalset.py run <清单.json> --arm <臂> --out <x.jsonl> [--products <目录>]
    python dev_tools/evalset.py compare <a.jsonl> <b.jsonl>

**为什么**：各把尺各自报合计，比臂时最容易错在"两臂量的不是同一批条目"（打字机真值上一条高误差的真值在新臂配不上，
就从总账里消失、读成打平）。这里把每把尺的输出统一成**逐条记录**，比臂只走 `compare`：
按 `(尺, 样本, 条目)` 配对，共同集合上比数、只在一边测到的单列、判定的转移矩阵（完整 -> 位置错 几条）逐格列出，
`metrics` 里变了的数逐条列出——判定不变的也列；最后按那把尺自己的表再印一遍（只用共同集合）。

- **记录**（jsonl 一行一条）：`suite`（哪把尺）、`sample`（样本 id）、`item`、`kind`（分项）、`verdict`（判定）、`metrics`（数值，可空），
  有的尺另带 `text`。`verdict` 用各尺自己的词；`未测`（产物不在）不进共同集合；`计数`是样本或时刻一级的计数（误报块、重复认领），
  带 `count: true`（没测到时判定是 `未测`、照样留一条），不配对判定，`compare` 只把测到的 `metrics` 两臂各自加总，并列出各臂测到、没测到几条。
  同一个 `(尺, 样本, 条目)` 出现两次时 `compare` 报错。
- **清单**（数据根 `data/eval/<名>.json`）：`{"name", "split": "regression|holdout", "suite", "samples": [...]}` 加各尺自己的顶层设置。
  样本里的路径是模板：`{arm}` 换成 `--arm`，`{products}` 换成 `--products`（默认清单顶层的 `products`，没有是 `tmp/evalset`）；相对路径按数据根解析。
  `split`：`regression` = 被反复调参的固定回归集，`holdout` = 按素材隔离、只拿来下泛化结论的集合。
- **建轨**（`build`）：样本带 `obs` / `tag` / `tracks` 的，用 `--src` 那份代码（默认本 checkout）在数据根里跑 `build_tracks`，
  产物写到 `tracks` 所在的目录（旁边留 `build.log`）；样本的 `build` 是这份样本固定要带的参数（游戏素材的 `--matcher gametext`），`--` 之后的是这条臂的
  （`--outdir` / `--tag` 由清单定、`--print-defaults` / `--help` 不建轨，这几个不许给）。退出码非零、或 tracks 不是这一轮写的都算失败，非零退出。
  清单本身的相对路径也按数据根解析。

接上的尺（`SUITES`；接一把尺 = 写 `records(样本, 臂, 清单, resolve, 未测的词) -> [记录]`，可选 `compare_report` / `run_summary`）：

| 尺 | 量什么 | 样本 | 判定 |
| --- | --- | --- | --- |
| `delivery` | 交付病例（`delivery_cases.py`）：最终 ASS 或剔 UI 的 SRT 画了什么 | `case`、`ass` | 完整 / 位置错 / 残缺 / 缺 |
| `typewriter` | 打字机与结尾真值（`typewriter_eval.py`）：四个关键帧的帧代价 | `obs`、`tag`、`build`、`gt`、`tracks` | 配上 / 配不上 |
| `script_hit` | 《魔裁》剧本命中（`hit_delta.py`）：命中要有 OCR 文本支撑，填位另记 | `film`；顶层 `match_dir`、`by` | 命中 / 填位 / 未命中 |
| `events` | 事件级真值（`events_eval.py`）：某一刻屏幕上每处文字，按位置 + 文字对产物 | `truth`、`tracks`（可带 `obs` / `tag` 建轨）；顶层 `alt` | 完整 / 残缺 / 读错 / 缺 |
| `fx` | 文字效果合成集和读帧标的真实素材（`fx_eval.py`）：漏检 / 拆散 / 误并 / 幽灵（碎片、底图字单列）、字准、效果判对、关键帧与轨迹误差、复刻误差（顶层 `replica` 打开才算）；产物由 `fx_eval.py pipeline` 建 | `truth`、`gen_ass`、`tracks`、`script`、`overlay`、`bg_tracks`（底图是真实画面的段）；顶层 `replica`、`sampled` | 配上 / 漏检 |
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / "dev_tools"))
sys.path.insert(0, str(CODE / "src"))
from flowocr.artifacts.evalkit import denom, require_nonzero  # noqa: E402
from flowocr.paths import data_root  # noqa: E402

UNMEASURED = "未测"
COUNT = "计数"
PRODUCTS = "tmp/evalset"


def delivery_records(sample: dict, arm: str, man: dict, resolve, unmeasured: str) -> list[dict]:
    import delivery_cases as DC
    case = json.loads(resolve(sample["case"]).read_text(encoding="utf-8"))
    ass = resolve(sample["ass"])
    if not ass.is_file():
        return [{"item": it["id"], "kind": it["kind"], "verdict": unmeasured, "metrics": {}}
                for m in case["moments"] for it in m["items"]]
    out = []
    for r in DC.score_case(case, ass):
        met = {"sim": r["sim"]}
        if "on_ok" in r or "off_ok" in r:
            met["time_ok"] = int(r.get("on_ok", True) and r.get("off_ok", True))
        out.append({"item": r["id"], "kind": r["kind"], "verdict": r["verdict"], "metrics": met})
    return out


SUITES = {"delivery": None, "typewriter": "typewriter_eval", "script_hit": "hit_delta", "events": "events_eval", "fx": "fx_eval"}
"""尺名 -> 实现它的模块（`None` = 本文件里的 `delivery_records`）。模块要有 `records`（events 的叫 `suite_records`），
可选 `compare_report(A, B, 臂 A, 臂 B)`、`run_summary(记录)`、`ASIDE`（单列、不进"全部"的分项）。"""


def suite(name: str):
    if name not in SUITES:
        raise SystemExit(f"不认识的尺：{name}（有 {list(SUITES)}）")
    return importlib.import_module(SUITES[name]) if SUITES[name] else None


def suite_records(name: str):
    mod = suite(name)
    if mod is None:
        return delivery_records
    return getattr(mod, "suite_records", None) or mod.records


def resolver(arm: str, products: str | None, man: dict):
    """`products` 没给（None）时取清单顶层的 `products`，再没有是 `PRODUCTS`。"""
    root = data_root()
    products = products or man.get("products", PRODUCTS)
    return lambda tmpl: root / tmpl.format(arm=arm, products=products)


def load_manifest(p: str) -> dict:
    """清单的相对路径按数据根解析（同清单里的路径；worktree 里没有 `data/`）。"""
    path = Path(p) if Path(p).is_absolute() else data_root() / p
    man = json.loads(path.read_text(encoding="utf-8"))
    suite(man["suite"])
    return man


BUILD_OWNED = ("--outdir", "--tag", "--print-defaults", "--help")
"""`build` 自己定、或会让 build_tracks 不建轨就退出的参数：`--` 之后不许给（argparse 认前缀缩写，`--out` 也算）。"""


def check_extra(extra: list[str]) -> None:
    for tok in extra:
        name = tok.split("=", 1)[0]
        if name == "-h" or (name.startswith("--") and len(name) > 2 and any(o.startswith(name) for o in BUILD_OWNED)):
            raise SystemExit(f"建轨参数里不许有 {tok}（`--` 之后的和清单样本的 `build` 都查）：产物的目录和文件名由清单的 tracks / tag 定，"
                             "`--print-defaults` / `--help` 不建轨")


def cmd_build(a, extra: list[str]) -> int:
    check_extra(extra)
    man = load_manifest(a.manifest)
    resolve = resolver(a.arm, a.products, man)
    todo = [s for s in man["samples"] if "obs" in s]
    if not todo:
        raise SystemExit(f"{man['name']} 的样本没有 obs：这份清单量的是现成的产物，不用建轨")
    for s in todo:                      # 起任何子进程之前：清单样本自带的参数过同一道检查，产物名对得上 tag
        check_extra(s.get("build", []))
        if resolve(s["tracks"]).name != f"{s['tag']}-tracks.json":
            raise SystemExit(f"{s['id']}：tracks 模板的文件名要是 <tag>-tracks.json（{resolve(s['tracks']).name}）")
    env = dict(os.environ, PYTHONPATH=str(Path(a.src).resolve()), PYTHONIOENCODING="utf-8")
    fail = []
    for s in todo:
        tracks = resolve(s["tracks"])
        tracks.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, "-m", "flowocr.analyze.build_tracks", str(resolve(s["obs"])), "--outdir", str(tracks.parent),
               "--tag", s["tag"], *s.get("build", []), *extra]
        t0 = time.time_ns()
        r = subprocess.run(cmd, cwd=data_root(), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        (tracks.parent / "build.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        ok = r.returncode == 0 and tracks.is_file() and tracks.stat().st_mtime_ns >= t0   # 上一轮留下的轨不算
        print(f"{s['id']:10s} 臂 {a.arm} 建轨 rc={r.returncode}{'' if ok else '  **失败**'} -> {tracks}", flush=True)
        if not ok:
            fail.append(s["id"])
    if fail:
        raise SystemExit(f"建轨失败：{fail}（看各自的 build.log）")
    return 0


def cmd_run(a) -> int:
    man = load_manifest(a.manifest)
    fn = suite_records(man["suite"])
    resolve = resolver(a.arm, a.products, man)
    rows = []
    for s in man["samples"]:
        for r in fn(s, a.arm, man, resolve, UNMEASURED):
            rows.append({"suite": man["suite"], "set": man["name"], "split": man.get("split", ""), "arm": a.arm,
                         "sample": s["id"], **r})
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    c = Counter(r["verdict"] for r in rows if not is_count(r))
    print(f"{man['name']}（{man['suite']}，{man.get('split')}）臂 {a.arm}：{sum(c.values())} 条；{dict(c)} -> {out}")
    mod = suite(man["suite"])
    if mod is not None and hasattr(mod, "run_summary"):
        mod.run_summary(rows)
    return 0


def load(p: str) -> dict[tuple, dict]:
    """`(尺, 样本, 条目)` -> 记录；同一个键出现两次直接报错（配对时会悄悄只留后一条）。"""
    out: dict[tuple, dict] = {}
    for x in Path(p).read_text(encoding="utf-8").splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        k = (r["suite"], r["sample"], r["item"])
        if k in out:
            raise SystemExit(f"{p}：条目重复 {k}——记录的 item 要在样本里唯一")
        out[k] = r
    return out


def is_count(r: dict) -> bool:
    """计数记录：测到时 `verdict` = 计数，没测到时是 `未测` 带 `count: true`。"""
    return r["verdict"] == COUNT or bool(r.get("count"))


def metric_changes(A: dict, B: dict, common: list[tuple]) -> dict[str, list[tuple]]:
    """共同集合上，两臂判定相同或不同、`metrics` 里同名的数变了的条目：`{指标: [(键, A 的值, B 的值)]}`。
    只比判定会把"判定不变、时段变错"（交付病例的 `time_ok` 1 -> 0）读成不变（验收 peer 2026-10-06）。"""
    out: dict[str, list[tuple]] = {}
    for k in common:
        ma, mb = A[k].get("metrics") or {}, B[k].get("metrics") or {}
        for m in sorted(set(ma) | set(mb)):
            if ma.get(m) != mb.get(m):
                out.setdefault(m, []).append((k, ma.get(m), mb.get(m)))
    return out


def counts(R: dict) -> dict[tuple, tuple[Counter, set, int]]:
    """计数记录按 (尺, 分项)：(`metrics` 加总, 测到的那几条的键, 没测到几条)。没测到的不当 0 加进去，但要报出来。"""
    out: dict[tuple, list] = {}
    for k, r in R.items():
        if is_count(r):
            o = out.setdefault((k[0], r["kind"]), [Counter(), set(), 0])
            if r["verdict"] == COUNT:
                o[0].update(r.get("metrics") or {})
                o[1].add(k)
            else:
                o[2] += 1
    return {k: tuple(v) for k, v in out.items()}


def cmd_compare(a) -> int:
    A, B = load(a.a), load(a.b)
    arm_a = next(iter(A.values()))["arm"] if A else a.a
    arm_b = next(iter(B.values()))["arm"] if B else a.b
    keys = [k for k in dict.fromkeys([*A, *B]) if not is_count(A.get(k) or B.get(k))]
    measured = lambda R, k: k in R and R[k]["verdict"] != UNMEASURED  # noqa: E731
    common = [k for k in keys if measured(A, k) and measured(B, k)]
    only_a = [k for k in keys if measured(A, k) and not measured(B, k)]
    only_b = [k for k in keys if measured(B, k) and not measured(A, k)]
    require_nonzero(len(common), "两臂都测到的条目", "清单、臂名或产物路径对不上")
    print(f"两臂都测到 {denom(len(common), len(keys))}；只有 {arm_a} 测到 {len(only_a)}、只有 {arm_b} 测到 {len(only_b)}")
    suites = list(dict.fromkeys(k[0] for k in keys))
    for s in suites:
        mod = suite(s)
        aside = set(getattr(mod, "ASIDE", ()))
        sk = [k for k in common if k[0] == s]
        kinds = sorted({A[k]["kind"] for k in sk})
        if len(suites) > 1:
            print(f" {s}：")
        for kind in [k for k in kinds if k not in aside] + ["全部"] + [k for k in kinds if k in aside]:
            sel = [k for k in sk if A[k]["kind"] == kind or (kind == "全部" and A[k]["kind"] not in aside)]
            tr = Counter((A[k]["verdict"], B[k]["verdict"]) for k in sel)
            moved = {f"{x}->{y}": n for (x, y), n in sorted(tr.items()) if x != y}
            label = kind if kind != "全部" or not aside else f"全部（不含 {'、'.join(sorted(aside))}）"
            print(f"  {label:<10}共同 {len(sel)}：不变 {sum(n for (x, y), n in tr.items() if x == y)}"
                  + (f"；变了 {moved}" if moved else ""))
    ca, cb = counts(A), counts(B)
    for key in dict.fromkeys([*ca, *cb]):
        (xa, sa, ma), (xb, sb, mb) = ca.get(key, (Counter(), set(), 0)), cb.get(key, (Counter(), set(), 0))
        print(f"  {key[1]}（计数，两臂各自加总；{arm_a} 测到 {len(sa)}、未测 {ma}，{arm_b} 测到 {len(sb)}、未测 {mb}"
              + ("；**两臂测到的不是同一批，合计不能直接比**" if sa != sb else "") + "）：  "
              + "  ".join(f"{m} {xa.get(m, 0)} -> {xb.get(m, 0)}" for m in dict.fromkeys([*xa, *xb])))
    print("\n判定变了的条目：")
    for k in common:
        if A[k]["verdict"] != B[k]["verdict"]:
            print(f"  {k[1]}/{k[2]}（{A[k]['kind']}）{A[k]['verdict']} -> {B[k]['verdict']}")
    mc = metric_changes(A, B, common)
    if mc:
        print("\n数值变了的条目（判定不变的也列）：")
        for m, lst in mc.items():
            print(f"  {m}：{len(lst)} 条")
            for k, va, vb in lst:
                print(f"    {k[1]}/{k[2]}（{A[k]['kind']}，{A[k]['verdict']} -> {B[k]['verdict']}）{va} -> {vb}")
    def show(R, k):
        r = R.get(k)
        return "没有" if r is None else UNMEASURED if r["verdict"] != COUNT else r.get("metrics")
    cnt = [k for k in dict.fromkeys([*A, *B]) if is_count(A.get(k) or B.get(k)) and show(A, k) != show(B, k)]
    if cnt:
        print("\n计数变了的：")
        for k in cnt:
            print(f"  {k[1]}/{k[2]}：{show(A, k)} -> {show(B, k)}")
    for lab, lst in ((f"只有 {arm_a} 测到", only_a), (f"只有 {arm_b} 测到", only_b)):
        if lst:
            print(f"{lab}：" + "、".join(f"{k[1]}/{k[2]}" for k in lst))
    for s in suites:
        mod = suite(s)
        if mod is not None and hasattr(mod, "compare_report"):
            mod.compare_report({k: v for k, v in A.items() if k[0] == s}, {k: v for k, v in B.items() if k[0] == s},
                               arm_a, arm_b)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="给带 obs 的样本建轨（-- 之后是这条臂的建轨参数）")
    b.add_argument("manifest")
    b.add_argument("--arm", required=True)
    b.add_argument("--src", default=str(CODE / "src"), help="跑哪份代码（默认本 checkout 的 src）")
    b.add_argument("--products", default=None, help="模板里的 {products}（相对数据根；默认清单顶层的 products，没有是 tmp/evalset）")
    r = sub.add_parser("run", help="逐条打分，写 jsonl")
    r.add_argument("manifest")
    r.add_argument("--arm", required=True, help="模板里的 {arm}；剧本命中这把尺是 head2head 的 SUFFIX，默认臂写 --arm=")
    r.add_argument("--out", required=True)
    r.add_argument("--products", default=None, help="模板里的 {products}（相对数据根；默认清单顶层的 products，没有是 tmp/evalset）")
    c = sub.add_parser("compare", help="两臂逐条配对")
    c.add_argument("a")
    c.add_argument("b")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        return cmd_build(a, extra)
    if extra:
        raise SystemExit("`--` 之后的建轨参数只给 build")
    return cmd_run(a) if a.cmd == "run" else cmd_compare(a)


if __name__ == "__main__":
    raise SystemExit(main())
