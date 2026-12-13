"""**和臂无关的打字机真值**：按随机时刻找下一次上屏，逐帧摆出来给人 / 模型标首字、全字。

现有的打字机真值（`data/gt/typewriter-*.json`）是从 fps 2 的产物里抽"恰好采到打字中途"的句子，量得了回抠、量不了采样网格。
这里的抽样**不看任何产物**：

1. `plan`：在窗口里按种子均匀抽时刻 t，每个 t 摆一张粗图（对话带的裁切，t 起每 0.5 s 一格、共 12 s），
   标注的人在粗图上找 **t 之后第一句开始打字的那一格**（没有就记 none）；
   第一格是 pts ≤ t 的最后一帧，它上面已有的字都算 t 之前；
2. `fine`：在那一格前后按**源帧率逐帧**摆细图（每格标 pts），标注的人读出首字出现、全字出现两帧的 pts；
3. 标注写进 `data/gt/twfree-<份>.json`（`split = "free"`、`labeled_by`、抽样用的 `seed` / `t_draw`），
   `typewriter_eval` 照常读；`evalset` 的打字机清单还没接这批（要接就在清单的样本里加 `gt`，样本的 obs 要盖住真值的时段）。

"随机时刻之后的第一句"偏向前面空档长的句子（长度偏差），但和任何采样网格的相位无关——这正是要量网格时需要的性质。

已经标过的时段用 `--exclude <真值.json>…` 避开：只看 `video` 和这份视频相同的文件，
每条真值排除 [首字 − span, 全字 + 1 s]（抽到那里，"之后的第一句"可能就是标过的那句；只有首字或只有全字的条目用它自己）。
这是保守的：区间里有些时刻其实会落到别的句子上，也一并不抽。认文件只比路径的大小写和斜杠，
相对路径、`..`、别名都认不出；整片和旧切片之间也不换算时间（切片上标的不会排除整片的对应时段）。
抽样窗口本身不排除：同一窗口换种子再抽是同一总体的追加样本。抽法是拒绝重抽，
不给 `--exclude` 时和改之前逐个相同（同种子同窗口抽出同一组 t）。

    python dev_tools/pyrun.py dev_tools/tw_sample.py plan <视频> --band 66,91 --n 10 --seed 1 [--start 秒 --end 秒] [--exclude data/gt/x.json …] --outdir tmp/x
    python dev_tools/pyrun.py dev_tools/tw_sample.py fine <视频> --band 66,91 --at 245.75 [--before 0.3 --after 1.2] [--cols 4 --width 480] --outdir tmp/x
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import cv2
import numpy as np


def band_of(frame, band: tuple[float, float], xband: tuple[float, float] = (0.0, 100.0)):
    h, w = frame.shape[:2]
    return frame[int(h * band[0] / 100):int(h * band[1] / 100), int(w * xband[0] / 100):int(w * xband[1] / 100)]


def read_span(video: str, t0: float, t1: float, every: float = 0.0):
    """[t0, t1) 里的帧（pts 秒, 帧）；`every` > 0 时是粗图的格，否则逐帧。
    粗图第一格是 pts ≤ t0 的最后一帧（t0 落在两帧之间时取前一帧：那一帧上已有的才算 t0 之前），
    之后每个格点 t0 + i·every 取 pts 不早于它的第一帧。
    先 seek 到 t0 前 2 s 再顺序读，pts 取 `CAP_PROP_POS_MSEC`（读之后，对齐 ffprobe 的 pts_time）。"""
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise SystemExit(f"打不开 {video}")
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t0 - 2.0) * 1000)
    out, nxt, prev = [], t0, None
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if t < t0 - 1e-6:
            prev = (t, fr)
            continue
        if t >= t1:
            break
        if every > 0 and not out and t > t0 + 1e-6 and prev is not None:
            out.append(prev)                         # t0 落在两帧之间：第一格用前一帧
            nxt = t0 + every
        if every <= 0 or t >= nxt - 1e-6:
            out.append((t, fr))
            while every > 0 and nxt <= t + 1e-6:     # 源里有缺口时格点一次跳过几格，别连着收
                nxt += every
    cap.release()
    return out


def _norm(path: str) -> str:
    return str(path).replace("\\", "/").lower()


def excluded_spans(video: str, gt_files: list[str], span: float) -> list[tuple[float, float]]:
    """这些真值文件里同一视频已经标过的时段（见模块说明）。"""
    out = []
    for f in gt_files:
        gt = json.loads(Path(f).read_text(encoding="utf-8"))
        if _norm(gt.get("video", "")) != _norm(video):
            continue
        for e in gt.get("events", []):
            a = e.get("first") if e.get("first") is not None else e.get("full")
            b = e.get("full") if e.get("full") is not None else a
            if a is not None:
                out.append((a - span, b + 1.0))
    return sorted(out)


def sheet(frames, band, xband, cols: int, width: int) -> np.ndarray:
    """逐格竖着拼成 cols 列，每格上方一条黑底写 pts（秒，3 位小数），不压在画面上。"""
    tiles = []
    for t, fr in frames:
        b = band_of(fr, band, xband)
        s = width / b.shape[1]
        b = cv2.resize(b, (width, max(1, int(b.shape[0] * s))))
        head = np.zeros((22, width, 3), np.uint8)
        cv2.putText(head, f"{t:.3f}", (4, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 1, cv2.LINE_AA)
        b = np.vstack([head, b])
        b[:, -2:] = 64                                  # 格间竖线，分得清左右两格
        tiles.append(b)
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    return np.vstack(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=("plan", "fine"))
    ap.add_argument("video")
    ap.add_argument("--band", default="66,91", help="对话带的上下沿（画面高的百分比）")
    ap.add_argument("--xband", default="0,100", help="对话带的左右沿（画面宽的百分比）")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=0.0, help="0 = 到片尾")
    ap.add_argument("--span", type=float, default=12.0, help="plan：粗图从 t 起看多久")
    ap.add_argument("--step", type=float, default=0.5, help="plan：粗图每格隔多久")
    ap.add_argument("--at", type=float, help="fine：粗图上标出的那一格的 pts")
    ap.add_argument("--exclude", nargs="*", default=[], help="plan：已有真值文件，同一视频标过的时段不再抽（见模块说明）")
    ap.add_argument("--before", type=float, default=0.3)
    ap.add_argument("--after", type=float, default=1.2)
    ap.add_argument("--cols", type=int, default=4, help="fine：每行几格")
    ap.add_argument("--width", type=int, default=480, help="fine：每格宽（像素）")
    a = ap.parse_args()
    band = tuple(float(x) for x in a.band.split(","))
    xband = tuple(float(x) for x in a.xband.split(","))
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    if a.cmd == "plan":
        cap = cv2.VideoCapture(a.video)
        dur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / max(cap.get(cv2.CAP_PROP_FPS), 1e-6)
        cap.release()
        hi = (a.end or dur) - a.span
        rnd = random.Random(a.seed)
        ex = excluded_spans(a.video, a.exclude, a.span)

        def draw() -> float:
            for _ in range(10000):
                t = rnd.uniform(a.start, hi)
                if not any(lo <= t <= up for lo, up in ex):
                    return t
            raise SystemExit("窗口几乎全被 --exclude 盖住了")
        ts = sorted(round(draw(), 3) for _ in range(a.n))
        man = {"video": a.video, "band": band, "xband": xband, "seed": a.seed, "window": [a.start, a.end or dur],
               "span": a.span, "step": a.step, "exclude": [Path(f).name for f in a.exclude],
               "excluded": [[round(lo, 3), round(up, 3)] for lo, up in ex], "draws": []}
        for k, t in enumerate(ts):
            fr = read_span(a.video, t, t + a.span, a.step)
            p = out / f"plan-{k:02d}-{t:.3f}.jpg"
            cv2.imwrite(str(p), sheet(fr, band, xband, 3, 640), [cv2.IMWRITE_JPEG_QUALITY, 85])
            man["draws"].append({"k": k, "t_draw": t, "sheet": p.name})
            print(p)
        (out / "plan.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        if a.at is None:
            raise SystemExit("fine 要 --at")
        fr = read_span(a.video, a.at - a.before, a.at + a.after)
        p = out / f"fine-{a.at:.3f}.jpg"
        cv2.imwrite(str(p), sheet(fr, band, xband, a.cols, a.width), [cv2.IMWRITE_JPEG_QUALITY, 90])
        print(p, f"{len(fr)} 帧")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
