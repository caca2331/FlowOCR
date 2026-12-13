"""主轨的不变量：逐份 tracks 核主轨契约（`flowocr-tracks/2`），打出各项计数。

下游按事件判在不在主轨（`tracksio.in_main`：事件带 `main` 标）。契约在 `tracksio.validate_main`，`load` 每次都核：
`main` 标 ⇔ 在主轨 cue 的 `events` 里；`main_doubt` ⇒ `main` 且有 `main_why`；有 `main_why` ⇔ `main_doubt` 或 `near_main` 组；
`near_main` 组的事件没有 `main`、`g-near_main` 轨装的正是它们；有主轨时恰有一条 `kind=main`、`id=main`，`seed`、`band` 齐；
`regions[].panel` 只在非种子区域上。这里另核契约之外、建轨的写法保证的一条：`near_main` 里没有带框位 UI 标、注音标的事件。

改建轨的主轨挑选、主轨或分组的写法之后，在一批现成产物上跑一遍；任何一份违反就退出码 1。

用法：python dev_tools/main_invariants.py <tracks.json 或 glob> [...]
"""
from __future__ import annotations

import glob
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # 正式包（没装 flowocr 的 venv 里也能跑）
from flowocr.artifacts import tracksio  # noqa: E402


def check(doc: dict) -> dict:
    """返回各项计数；`bad` 是违反的项名（`tracksio.validate` 不过的直接抛 `SchemaError`）。"""
    tracksio.validate(doc)
    evs = doc["events"]
    fl = [set(e.get("flags") or ()) for e in evs]
    near = [e for e in evs if e.get("group") == "near_main"]
    n = {"main": sum("main" in f for f in fl), "main_doubt": sum("main_doubt" in f for f in fl), "near_main": len(near),
         "panel": sum(bool(r.get("panel")) for r in doc["regions"]),
         "near_flagged": sum(bool({"ui_footprint", "ruby"} & set(e.get("flags") or ())) for e in near)}
    bad = [k for k in ("near_flagged",) if n[k]]
    return {**n, "bad": bad}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    n_bad = 0
    for pat in argv:
        paths = sorted(glob.glob(pat))
        if not paths:
            print(f"没有匹配的文件：{pat}")
            n_bad += 1
            continue
        for p in paths:
            try:
                r = check(tracksio.load(p))
            except tracksio.SchemaError as e:
                n_bad += 1
                print(f"违反契约  {p}：{e}")
                continue
            n_bad += bool(r["bad"])
            print(f"{'违反 ' + ','.join(r['bad']) if r['bad'] else 'ok'}  {p}：main {r['main']}，"
                  f"main_doubt {r['main_doubt']}，near_main {r['near_main']}（其中带框位 UI / 注音标 {r['near_flagged']}），面板区域 {r['panel']}")
    return 1 if n_bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
