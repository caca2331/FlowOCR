"""两份建轨产物是不是**同一个结果**：`<tag>-tracks.json` 去掉 `provenance`（git_head / code_fp / argv 这类追溯字段，两棵树必然不同）
（以及 `boundary_refined.code_fp`）之后逐字节比，外加 provenance 里决定导出结果的两项（`main_track` / `main_cues`）。建轨不写 SRT，SRT 是这份 JSON 的投影，
JSON 相同导出就相同，不另比文件。给"逐字节相同地提速"这类改动当验收尺（analysis-speed 实验）。

    python dev_tools/tracks_identical.py <目录 A> <目录 B>

退出码：0 = 相同；1 = 有差异（打出第一处）；2 = 用法 / 文件缺失。
⚠ 先拿同一份代码跑两遍（A/A）确认 build_tracks 本身是确定的，再拿它比 A/B——否则比出来的差异分不清是改动还是不确定性。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


PROV_KEYS = ("main_track", "main_cues")
"""provenance 里不是追溯字段、而是结果的那几项：哪条轨导出成主轨、导出多少条。"""


def canon(p: Path) -> str:
    d = json.loads(p.read_text(encoding="utf-8"))
    prov = d.pop("provenance", None) or {}
    d["provenance"] = {k: prov.get(k) for k in PROV_KEYS}
    (d.get("boundary_refined") or {}).pop("code_fp", None)       # 回抠代码的指纹，同是追溯字段
    return json.dumps(d, ensure_ascii=False, sort_keys=False)


def first_diff(a: str, b: str) -> str:
    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return f"第 {n} 个字符起不同：A …{a[max(0, n - 60):n + 60]!r}\n                    B …{b[max(0, n - 60):n + 60]!r}"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__)
        return 2
    da, db = Path(argv[0]), Path(argv[1])
    ta, tb = sorted(da.glob("*-tracks.json")), sorted(db.glob("*-tracks.json"))
    if len(ta) != 1 or len(tb) != 1:
        print(f"每个目录要恰好一份 *-tracks.json：{[p.name for p in ta]} / {[p.name for p in tb]}")
        return 2
    bad = 0
    ca, cb = canon(ta[0]), canon(tb[0])
    if ca != cb:
        bad += 1
        print(f"✗ tracks.json（provenance 只留 {'/'.join(PROV_KEYS)}）不同，{len(ca)} 对 {len(cb)} 字符；{first_diff(ca, cb)}")
    if bad:
        return 1
    print(f"✓ 相同：tracks.json（provenance 只留 {'/'.join(PROV_KEYS)}）逐字节相同")
    return 0


if __name__ == "__main__":
    sys.exit(main())
