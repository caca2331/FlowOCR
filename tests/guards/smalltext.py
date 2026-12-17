"""小字补检（`run_ocr2 --small-text`，`flowocr.extract.finedet`，smalltext 计划）的守卫：合成小图、假 runner，秒级。"""
from __future__ import annotations

import ast
import contextlib
import time as _time

from guards._common import *  # noqa: F401,F403

REV_HASHES = {
    "1": "37135102981d896c",
    "2": "07f5f452c58b2ebc",     # E1 3、E2 2000、滞回 1 s、加 FINE_MAX_H 16（quick 集与 GTFO 的证据分布，2026-12-07）
    "3": "da511f8501d9cca7",     # 加 FINE_MIN_H 4（quick 集上 7 px 以下的细检框多是纹理乱码，2026-12-07）
    "4": "da511f8501d9cca7",     # 门槛不变；拼缝不再截断跨竖缝的行、对齐前缩放比 ≥ 1 的跳过、竖屏 2×2（验收 peer，2026-12-07）
    "5": "da511f8501d9cca7",     # 门槛不变；E2 不数高于 FINE_MAX_H 的残留块（大字名牌、纹理；quick 集细检量 −47%，2026-12-07）
}
"""版本串 -> 门槛常数字典的哈希（`finedet.thresholds_hash`）。**改了 finedet 的门槛常数就升 `SMALL_TEXT_REV` 并在这里加一行**；
常数变了、版本串没升，哈希对不上，守卫失败。"""


def _spec():
    from flowocr.extract import detpost
    return detpost.DetSpec(model_name="PP-OCRv6_medium_det", limit_side_len=960, limit_type="max", max_side_limit=4000,
                           img_mode="BGR", alpha=(1 / 255 / 0.229, 1 / 255 / 0.224, 1 / 255 / 0.225),
                           beta=(-0.485 / 0.229, -0.456 / 0.224, -0.406 / 0.225),
                           thresh=0.3, box_thresh=0.6, unclip_ratio=2.0, max_candidates=1000)


class FakeRunner:
    """假 det：输入 blob 第 0 通道里亮的像素（白字）当文字，概率 0.95；腐蚀掉 det 尺度上不到 `min_px` 的笔画——
    缩图之后太细的字检测器看不见，原分辨率切块上看得见（小字补检要补的正是这个）。`weak` > 0 时被腐蚀掉的笔画留一个弱响应
    （过 `thresh` 0.3、不过 `box_thresh` 0.6：概率图上有、后处理不出框，即 auto 的证据 E2）。记下每次调用的批形状。"""

    def __init__(self, min_px: int = 4, weak: float = 0.0) -> None:
        self.min_px, self.weak, self.calls = min_px, weak, []

    def __call__(self, blobs):
        import cv2
        import numpy as np
        x = blobs[0]
        self.calls.append(tuple(x.shape))
        out = np.zeros((x.shape[0], 1, x.shape[2], x.shape[3]), np.float32)
        k = np.ones((self.min_px, self.min_px), np.uint8)
        for i in range(x.shape[0]):
            raw = (x[i, 0] > 1.0).astype(np.uint8)
            m = cv2.dilate(cv2.erode(raw, k), k)
            out[i, 0] = np.maximum(m * np.float32(0.95), raw * np.float32(self.weak))
        return [out]


def _fast(runner=None):
    from flowocr.extract import detpost
    from flowocr.extract.fast_det import FastDet
    spec = _spec()
    return FastDet(spec, runner or FakeRunner(), detpost.DBPostProcess(spec))


def _lift(name: str, ns: dict):
    tree = ast.parse((ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module([fn], []), f"run_ocr2.{name}", "exec"), ns)
    return ns[name]


def t_fastdet_probs() -> None:
    """FastDet 三条路（`predict`、`infer_batch` 的 "preds" / "done"）都带着每帧的概率图，`probs(state)` / `predict_full` 交出来；
    `predict` / `post_batch` 的结果和重构之前一样只是 `(polys, scores)`（off 逐字节不变靠这一条和端到端 obs_identical）。"""
    print("FastDet 的概率图")
    import numpy as np
    from flowocr.extract.fast_det import FastDet
    fd = _fast()
    a = np.zeros((360, 640, 3), np.uint8)
    a[100:140, 50:300] = 255
    b = a.copy()
    b[200:260, 300:500] = 255
    p1, s1 = fd.predict(a)
    p1f, s1f, (pr1, sh1) = fd.predict_full(a)
    st_preds = fd.infer_batch([a, b])
    st_done = fd.infer_batch([a, np.zeros((300, 500, 3), np.uint8)])
    res = fd.post_batch(st_preds)
    pr = FastDet.probs(st_preds)
    prd = FastDet.probs(st_done)
    check("predict = predict_full 的前两项；概率图是 [H, W] float32，shape 向量是 [src_h, src_w, ratio_h, ratio_w]",
          np.array_equal(p1, p1f) and s1 == s1f and pr1.ndim == 2 and pr1.dtype == np.float32
          and list(sh1[:2]) == [360, 640] and pr1.shape == (fd._target_hw(360, 640)))
    check("infer_batch 的 \"preds\" 路：probs 逐帧给出概率图和 shape，post_batch 照旧只回 (polys, scores)",
          st_preds[0] == "preds" and len(pr) == 2 and np.array_equal(pr[0][0], pr1) and pr[1][0].max() > 0
          and all(len(r) == 2 for r in res) and np.array_equal(res[0][0], p1))
    check("infer_batch 的 \"done\" 路（形状不一 / 单帧）：probs 同样逐帧给出，post_batch 照旧",
          st_done[0] == "done" and len(prd) == 2 and np.array_equal(prd[0][0], pr1) and prd[1][0].shape == (fd._target_hw(300, 500))
          and np.array_equal(fd.post_batch(st_done)[0][0], p1)
          and FastDet.probs(fd.infer_batch([a]))[0][0].shape == pr1.shape)


def t_small_text_config() -> None:
    """`--small-text` 进 config：默认 auto；off 由 ADDED_NOOP 赦免（加旋钮之前的 obs 按 off 算、不写版本串）；auto / on 判重建、写 `small_text_rev`，
    版本串不同也判重建；`finedet.py` 进代码指纹的文件表；档位名只写在 `ocr_args.SMALL_TEXT_MODES` 一处。"""
    print("--small-text 的复用判据")
    from flowocr.extract import finedet, ocr_args as oa
    base = ["v.mp4", "--out", "o.jsonl"]
    dflt = oa.config_of(base)
    off = oa.config_of(base + ["--small-text", "off"])
    auto = oa.config_of(base + ["--small-text", "auto"])
    on = oa.config_of(base + ["--small-text", "on"])
    old = {k: v for k, v in off.items() if k != "small_text"}          # 加旋钮之前的产物：没有这个键
    check("默认 auto；off 由 ADDED_NOOP 赦免，旧产物（没这个键）按 off 算、默认跑判重建；off 不写 small_text_rev",
          dflt == auto and oa.ADDED_NOOP.get("small_text") == "off"
          and oa.config_differs(old, off) == [] and "small_text_rev" not in off
          and oa.config_differs(old, dflt) == ["small_text", "small_text_rev"])
    check("auto / on：写 small_text_rev，和 off、和旧产物都判差异；版本串不同判差异",
          auto.get("small_text_rev") == on.get("small_text_rev") == finedet.SMALL_TEXT_REV
          and oa.config_differs(off, auto) == ["small_text", "small_text_rev"]
          and oa.config_differs(old, on) == ["small_text", "small_text_rev"]
          and oa.config_differs({**auto, "small_text_rev": "0"}, auto) == ["small_text_rev"]
          and oa.config_differs(auto, on) == ["small_text"])
    check("finedet.py 在代码指纹的文件表里；档位名从 ocr_args.SMALL_TEXT_MODES 一处取（第一个是 off）",
          "src/flowocr/extract/finedet.py" in oa.CODE_FP_FILES
          and (finedet.OFF, finedet.AUTO, finedet.ON) == oa.SMALL_TEXT_MODES and oa.SMALL_TEXT_MODES[0] == "off")
    check("--small-text 只收三档", raises(lambda: oa.parse_args(base + ["--small-text", "max"]), SystemExit))
    import subprocess
    import sys
    code = ("import sys; from flowocr.extract import ocr_args as oa; c = oa.config_of(['v.mp4', '--out', 'o.jsonl']); "
            "print(c['small_text'], c.get('small_text_rev'), 'cv2' in sys.modules, 'flowocr.extract.finedet' in sys.modules)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    check("ocr_args 算默认配置（auto、带版本串）不 import cv2 / finedet（ocr_complete 在系统 Python 里跑）",
          r.stdout.split() == ["auto", oa.SMALL_TEXT_REV, "False", "False"], r.stdout + r.stderr[-300:])


def t_small_text_rev() -> None:
    """版本串 → 门槛常数哈希的对照表和当前常数对得上：改了 finedet 的门槛常数没升 `SMALL_TEXT_REV`（或升了没在表里加行）就失败。"""
    print("小字补检的门槛版本串")
    from flowocr.extract import finedet
    want = REV_HASHES.get(finedet.SMALL_TEXT_REV, "缺行")
    got = finedet.thresholds_hash()
    check("当前门槛常数的哈希 = 表里这个版本串那一行（改了常数就升 SMALL_TEXT_REV、在 REV_HASHES 加一行）",
          want == got, f"SMALL_TEXT_REV={finedet.SMALL_TEXT_REV} 表里 {want}、当前常数 {got}")


def t_finedet_build() -> None:
    """off 不建 FineDet（`run_ocr2.make_fine` 返回 None、det 照旧是粗检那个对象）；auto / on 建的 FineDet 细检用独立的 FastDet 实例
    （runner / spec / 后处理共用，缓冲区不共用）；在 `apply_region_crop` 之前、`record_devices` 之后建（试推理之后）。"""
    print("FineDet 的建法")
    import types
    from flowocr.extract import finedet
    make_fine = _lift("make_fine", {"finedet": finedet, "print": lambda *a, **k: None})
    coarse = _fast()
    vp = types.SimpleNamespace(clock=types.SimpleNamespace(interval_us=500_000))
    none = make_fine(types.SimpleNamespace(small_text="off", det_batch=4), coarse, vp)
    fd = make_fine(types.SimpleNamespace(small_text="on", det_batch=4), coarse, vp)
    check("off 不建 FineDet；on 建，细检的 FastDet 是另一个实例（缓冲区字典不同），runner / spec / 后处理共用",
          none is None and isinstance(fd, finedet.FineDet) and fd.fine is not coarse and fd.fine._bufs is not coarse._bufs
          and fd.fine.runner is coarse.runner and fd.fine.spec is coarse.spec and fd.fine.post_op is coarse.post_op)
    src = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    i_dev, i_fine, i_crop = (src.index("= resolve_device(args, (H, W))\n"), src.index("fine = make_fine("),
                             src.index("fast_det = apply_region_crop(args, grp, fine or fast_det"))
    check("make_fine 在建模型（含 GPU 试推理）之后、apply_region_crop 之前：嵌套是 CroppedDet(FineDet(FastDet))",
          i_dev < i_fine < i_crop)
    check("FineDet 拒绝 off 档", raises(lambda: finedet.FineDet(coarse, "off", 4, 0.5), ValueError))


# -- 细检（步骤 2：窗口、拼缝、合并、缓存） ----------------------------------------------

def _scene(h: int = 1080, w: int = 1920, fill: int = 0):
    """合成帧：小字 A（行高 6、只在左上窗口）、跨竖缝的小字 B（行高 6、x 800–1200）、大字 C（行高 40）。
    假 det 在粗检（1080p 缩一半）上看不见行高 6 的、在细检（约原分辨率）上看得见。"""
    import numpy as np
    img = np.full((h, w, 3), fill, np.uint8)
    img[300:306, 100:400] = 255         # A
    img[700:706, 800:1200] = 255        # B（跨 x = 960）
    img[100:140, 1200:1700] = 255       # C
    return img


def _fine(mode: str = "on", batch: int = 4, interval: float = 0.5, runner=None):
    from flowocr.extract import finedet
    return finedet.FineDet(_fast(runner), mode, batch, interval)


MECH = {"E1_MIN": 1, "E2_MIN": 100, "HOLD_SEC": 2.0}
"""测 auto 的**机制**（证据怎么数、原因怎么归、滞回怎么计）用的门槛：合成场景按它搭。现行门槛的值由 `t_small_text_rev` 的哈希钉住，
这里不跟着它改。"""


@contextlib.contextmanager
def _consts(**kw):
    """临时改 finedet 的门槛常数（FineDet 建的时候读 HOLD_SEC，所以要在建之前进）。"""
    from flowocr.extract import finedet as F
    old = {k: getattr(F, k) for k in kw}
    for k, v in kw.items():
        setattr(F, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(F, k, v)


def t_finedet_grid() -> None:
    """窗口几何：1080p、4K、1440p 的窗口 det 输入都是 544×960（和粗检同一个输入形状，TRT 不新建引擎）；720p 是 2×2 个 672×376、
    det 输入 384×672；长边 ≤ 960 细检是空操作；`--region-crop` 时按裁出来的图算（CroppedDet 包在 FineDet 外面）。"""
    print("细检的窗口几何")
    import numpy as np
    from flowocr.extract import finedet, regions
    co = _fast()
    got = {}
    for name, (h, w) in {"1080p": (1080, 1920), "4K": (2160, 3840), "1440p": (1440, 2560), "720p": (720, 1280)}.items():
        g = finedet.grid_for(co, h, w)
        x0, y0, x1, y1 = g.wins[0]
        sizes = {(b[2] - b[0], b[3] - b[1]) for b in g.wins}
        got[name] = ((g.nx, g.ny), x1 - x0, y1 - y0, co._target_hw(y1 - y0, x1 - x0), len(sizes),
                     g.wins[-1][2:] == (w, h))
    check("1080p / 4K / 1440p：2×2 个窗口、det 输入都是 544×960；1080p 的窗口 992×556、4K 的 1984×1112；窗口一样大、盖满整帧",
          all(got[k][0] == (2, 2) and got[k][3] == (544, 960) and got[k][4] == 1 and got[k][5] for k in ("1080p", "4K", "1440p"))
          and got["1080p"][1:3] == (992, 556) and got["4K"][1:3] == (1984, 1112), got)
    check("720p：2×2 个 672×376 的窗口、det 输入 384×672", got["720p"][:4] == ((2, 2), 672, 376, (384, 672)), got["720p"])
    check("长边 ≤ 960 细检是空操作，含对齐到 32 时缩小了的（720×480、720×576、940×540、810×600：粗检按对齐前的比例不缩）",
          all(finedet.grid_for(co, h, w) is None for h, w in ((540, 960), (600, 800), (480, 720), (576, 720), (540, 940), (600, 810))))
    gp = finedet.grid_for(co, 1920, 1080)
    x0, y0, x1, y1 = gp.wins[0]
    dh, dw = co._target_hw(y1 - y0, x1 - x0)
    check("竖屏 1080×1920：窗口两维对调，切 2×2（不是 2×4），det 输入在 960×960 之内",
          (gp.nx, gp.ny) == (2, 2) and max(dh, dw) <= 960 and gp.wins[-1][2:] == (1080, 1920), (gp.nx, gp.ny, (dh, dw)))
    fd = _fine()
    cd = regions.CroppedDet(fd, (100, 50, 1100, 650))       # 裁出 1000×600：长边 > 960，按裁出来的图切
    cd.predict(np.zeros((1080, 1920, 3), np.uint8))
    fd2 = _fine()
    regions.CroppedDet(fd2, (100, 50, 900, 650)).predict(np.zeros((1080, 1920, 3), np.uint8))    # 800×600：空操作
    check("--region-crop：FineDet 拿到的是裁好的图，窗口按它切（1000×600 切成 2×2）；裁出来 ≤ 960 就跳过",
          fd.stats["grid"].get("frame") == [1000, 600] and fd.stats["grid"].get("windows") == [2, 2]
          and "skip" in fd2.stats["grid"] and fd2.stats["fine"] == 0, (fd.stats.get("grid"), fd2.stats.get("grid")))


def t_finedet_stitch() -> None:
    """拼缝（合并规则 1）：左右相邻窗口里同一行的两段拼成一个框（重叠带里检到两遍的也是拼，不按包含去重）；
    上下相邻窗口里重复检到的按包含去重、留大的；不同行不拼；跨缝的词端到端只出现一次。"""
    print("细检的拼缝")
    import numpy as np
    from flowocr.extract import finedet
    b = np.array([[800, 100, 992, 112, .9], [928, 101, 1300, 113, .8],        # 同一行跨竖缝的两段
                  [940, 200, 980, 210, .9], [935, 199, 985, 211, .7],          # 重叠带里检到两遍
                  [900, 300, 990, 310, .9], [930, 330, 1100, 340, .9],         # 不同行（纵向不重叠）
                  [700, 400, 992, 412, .9], [928, 400, 1040, 412, .8],         # 跨竖缝、右段只伸出 48 px（包含比 64/112 过门）
                  [100, 530, 400, 545, .9], [95, 529, 405, 546, .8]])          # 横缝重叠带里上下两窗各检到一遍
    wid = np.array([0, 1, 0, 1, 0, 1, 0, 1, 0, 2])
    out, n_dup, n_st = finedet.stitch(b, wid, 2)
    rows = sorted(tuple(int(v) for v in r[:4]) for r in out)
    check("跨缝同一行的两段并成外接矩形（伸出不到一个重叠宽的那截也不丢）；横缝上重复的留大的；不同行各自留着",
          rows == sorted([(800, 100, 1300, 113), (935, 199, 985, 211), (900, 300, 990, 310), (930, 330, 1100, 340),
                          (700, 400, 1040, 412), (95, 529, 405, 546)])
          and (n_dup, n_st) == (1, 3), (rows, n_dup, n_st))
    same, d0, s0 = finedet.stitch(b[:2], np.array([0, 0]), 2)
    check("同一个窗口里的框不拼不去重", len(same) == 2 and (d0, s0) == (0, 0))
    fd = _fine()
    polys, _ = fd.predict(_scene())
    fine = [finedet.poly_boxes([p])[0].tolist() for p in polys if isinstance(p, finedet.FinePoly)]
    on_b = [f for f in fine if f[1] < 706 and f[3] > 700]
    check("端到端：跨竖缝的小字 B 只出现一次、横跨缝的两边", len(on_b) == 1 and on_b[0][0] < 960 < on_b[0][2], fine)


def t_finedet_merge() -> None:
    """合并规则 2–5 的边界：只有细检一边有框（加）；细检只盖住粗检小框的一部分（< 80%，粗检留着、细检丢）；盖满（换）；
    粗检只读出半行、细检找到整行（反向包含，换）；细检框落在粗检大框里（丢）；粗检大框粘着两行小字（换）；擦边的细检框（加）。
    已知漏洞照记不修：粗检小框盖着两行、细检找全了上一行而下一行只找到一半，横向并集照样满 80%，粗检框被换掉、下一行另一半丢掉。"""
    print("细检和粗检的合并")
    import numpy as np
    from flowocr.extract import finedet as F

    def run(cb, small, fb):
        p = F.merge(np.array(cb, float).reshape(-1, 4), np.array(small, bool), np.array(fb, float).reshape(-1, 5))
        return p.out, (p.replaced, p.replaced_by, p.added, p.dropped)

    check("只有细检一边有框：加进去", run([], [], [[10, 10, 100, 20, .9]]) == ([("f", 0)], (0, 0, 1, 0)))
    check("细检只盖住粗检小框宽度的一部分（< 80%）：粗检留着、细检丢掉",
          run([[0, 0, 100, 14]], [True], [[0, 2, 50, 12, .9]]) == ([("c", 0)], (0, 0, 0, 1)))
    check("细检盖满粗检小框（≥ 80%）：换成细检框（按 y、x 排）",
          run([[0, 0, 100, 16]], [True], [[50, 1, 100, 7, .9], [0, 1, 45, 7, .9], [0, 8, 98, 15, .9]])
          == ([("f", 1), ("f", 0), ("f", 2)], (1, 3, 0, 0)))
    check("粗检只读出半行（落在细检的整行里）：换成细检的整行，不两个都留",
          run([[50, 0, 100, 14]], [True], [[0, 0, 100, 14, .9]]) == ([("f", 0)], (1, 1, 0, 0)))
    check("同一行粗检拆成两段小框、细检一整行：两段都换掉，整行只出一次",
          run([[0, 0, 40, 14], [60, 0, 100, 14]], [True, True], [[0, 0, 100, 14, .9]]) == ([("f", 0)], (2, 1, 0, 0)))
    check("细检框落在粗检大框里：丢掉细检的（大字以粗检为准）",
          run([[0, 0, 300, 40]], [False], [[10, 5, 290, 35, .9]]) == ([("c", 0)], (0, 0, 0, 1)))
    check("粗检大框粘着两行小字（各矮于 0.6 倍、横向盖满）：换成细检框；一行几个词也算一行",
          run([[0, 0, 300, 40]], [False], [[0, 2, 140, 16, .9], [150, 2, 300, 16, .9], [0, 22, 295, 38, .9]])
          == ([("f", 0), ("f", 1), ("f", 2)], (1, 3, 0, 0)))
    check("大框里只有一行细检框（几个词）：不换、丢细检",
          run([[0, 0, 300, 40]], [False], [[0, 5, 140, 35, .9], [150, 5, 300, 35, .9]]) == ([("c", 0)], (0, 0, 0, 2)))
    check("和粗检大框擦边（落在里面 < 0.5）的细检框：加进去",
          run([[0, 0, 300, 40]], [False], [[280, 30, 400, 50, .9]]) == ([("c", 0), ("f", 0)], (0, 0, 1, 0)))
    check("没有细检框的粗检小框：留着", run([[0, 0, 100, 14]], [True], [[500, 0, 600, 14, .9]])
          == ([("c", 0), ("f", 0)], (0, 0, 1, 0)))
    # 已知漏洞：粗检小框 [0,0,200,16] 盖着两行，细检找到上一行整行 [0,0,200,7] 和下一行前一半 [0,9,100,16]
    check("已知漏洞（钉住现行为）：两行的粗检小框被上一行整行 + 下一行半行换掉，下一行另一半丢掉",
          run([[0, 0, 200, 16]], [True], [[0, 0, 200, 7, .9], [0, 9, 100, 16, .9]]) == ([("f", 0), ("f", 1)], (1, 2, 0, 0)))
    fd = _fine()
    polys, scores = fd.predict(_scene())
    kinds = sorted((isinstance(p, F.FinePoly), tuple(F.poly_boxes([p])[0].tolist())) for p in polys)
    check("端到端：粗检只找到大字 C；细检补上 A、B，C 只出一次（粗检那个）；分数和框一一对应",
          len(polys) == len(scores) == 3 and [k for k, _ in kinds].count(True) == 2
          and sum(1 for k, b in kinds if not k and b[1] < 140 < b[3] + 20) == 1, kinds)


def t_finedet_too_tall() -> None:
    """细检只交小字：按粗检尺度算超过 FINE_MAX_H 的（大字归粗检）、不到 FINE_MIN_H 的（多是纹理）推理回来就丢掉（不进缓存）、各自记账。"""
    print("细检只交小字")
    import types
    import numpy as np
    from flowocr.extract import finedet as F
    fd = _fine()
    g = fd._grid_of(1080, 1920)
    e = F._Entry(np.zeros((1, 1), np.uint8), 0)
    lim = F.FINE_MAX_H / g.s_c                                  # 原图上的界线（1080p 是 32 px）
    low = F.FINE_MIN_H / g.s_c                                  # 下限（1080p 是 8 px）
    boxes = [[0, 0, 100, lim - 2], [0, 100, 100, 100 + lim + 2], [0, 300, 100, 300 + low - 1], [0, 400, 100, 400 + low]]
    found = [F.rect_poly(np.round(b)) for b in boxes]
    fd.fine = types.SimpleNamespace(infer_batch=lambda imgs: imgs, post_batch=lambda st: [(found, [0.9] * len(found))])
    fd._infer([(np.zeros((1080, 1920, 3), np.uint8), (0, 0, 992, 556), g.s_c, e)])
    polys, _ = fd._merge([], [], g, np.zeros((0, 4)), np.zeros(0, bool), {0: e})
    check("界内的细检框留下；高过 FINE_MAX_H、矮过 FINE_MIN_H 的丢掉并各自记账",
          len(polys) == 2 and all(isinstance(p, F.FinePoly) for p in polys)
          and fd.stats["merge"]["too_tall"] == 1 and fd.stats["merge"]["too_tiny"] == 1, (len(polys), fd.stats["merge"]))


def t_finedet_cache() -> None:
    """切块缓存：第一帧、帧尺寸变了、超过强制重算间隔都重算；变化小于连通块门槛命中缓存（零散的单点也不算变）。"""
    print("细检的切块缓存")
    import numpy as np
    from flowocr.extract import finedet as F
    a = np.zeros((50, 50), np.uint8)
    b2 = a.copy(); b2[10:12, 10:12] = 200          # 4 px
    b6 = a.copy(); b6[10:12, 10:13] = 200          # 6 px 连成一块
    sc = a.copy(); sc[::7, ::7] = 200              # 49 个零散单点
    small = a.copy(); small[20:30, 20:30] = 10     # 差 10 < 16
    corner = a.copy(); corner[0:2, 0:2] = 200; corner[20, 20] = corner[30, 5] = 200    # 角上 2×2 + 两个单点：共 6 px、最大块 4
    check("changed：同图 / 4 px 的块 / 零散单点 / 差值不过门 / 贴角的 4 px 块 = 没变；6 px 的连通块 = 变了；尺寸不同 = 变了",
          not F.changed(a, a) and not F.changed(b2, a) and not F.changed(sc, a) and not F.changed(small, a)
          and not F.changed(corner, a) and F.changed(b6, a) and F.changed(a[:40], a))
    run = FakeRunner()
    fd = _fine(interval=8.0, runner=run)               # 强制重算 16 s = 2 个取样点
    img = _scene()
    moved = img.copy()
    moved[100:106, 100:106] = 255                      # 只在左上窗口里、半分辨率上 3×3 = 9 px 的块
    seq = []
    for frame in (img, img, moved, moved, moved, img[:1000]):
        before = dict(fine=fd.stats["fine"], hit=fd.stats["cache_hit"], ref=fd.stats["refresh"])
        fd.predict(frame)
        seq.append((fd.stats["fine"] - before["fine"], fd.stats["cache_hit"] - before["hit"], fd.stats["refresh"] - before["ref"]))
    check("第一帧 4 窗都细检；同一帧再来全命中；左上窗口变了只重算它；离上次细检超过 2 个取样点强制重算；帧尺寸变了全部重算",
          seq == [(4, 0, 0), (0, 4, 0), (1, 3, 0), (3, 1, 3), (0, 4, 0), (4, 0, 0)], seq)
    check("FineDet 刚建时缓存是空的（试推理之前不建，试推理那帧不进缓存）", _fine().cache == [] and _fine().seq == 0)
    # 缓存里一个框都没有（细检结果全被高度筛掉）：没触发的帧不再比对（cache_keep 不涨），触发了照样命中缓存、不重推理
    fd = _fine(mode="auto", runner=FakeRunner())
    g = fd._grid_of(1080, 1920)
    e = F._Entry(F._half_gray(img, g, 0), 0)
    e.boxes = np.zeros((0, 5))
    fd.cache[0], fd.seq = e, 1
    fd.trigger.left[0] = 0
    fd._causes = lambda *a: [None] * 4
    fd.predict(img)
    keep0 = fd.stats["cache_keep"]
    fd._causes = lambda *a: ["hold", None, None, None]
    fd.predict(img)
    check("空缓存：没触发的帧不比对（cache_keep 不涨）；触发了照样命中、不推理",
          keep0 == 0 and fd.stats["cache_hit"] == 1 and fd.stats["fine"] == 0, (keep0, fd.stats["cache_hit"], fd.stats["fine"]))


def t_finedet_fill() -> None:
    """整个窗口都是 `regions.FILL` 就跳过（含混合批里关闭的帧）；整批关闭的批不调 det、也不调细检。"""
    print("细检跳过整窗涂灰")
    import types
    import numpy as np
    from flowocr.extract import finedet as F, regions
    run = FakeRunner()
    fd = _fine(runner=run)
    half = _scene(fill=regions.FILL)
    half[:, 1000:] = 0                                  # 右半边不是涂的灰
    fd.predict_batch([np.full((1080, 1920, 3), regions.FILL, np.uint8), half])
    st = fd.stats
    check("整帧涂灰（混合批里关闭的帧）4 窗全跳过；另一帧只有左边两窗是整窗涂灰（重叠带不算）……",
          st["fill_skip"] == 4 + 0 and st["fine"] == 4, (st["fill_skip"], st["fine"]))
    left = _scene(fill=regions.FILL)
    left[:, :] = regions.FILL
    left[:, 1500:] = 0
    fd2 = _fine()
    fd2.predict(left)
    check("……左边两窗整窗涂灰才跳过（右边两窗照样细检）", (fd2.stats["fill_skip"], fd2.stats["fine"]) == (2, 2),
          (fd2.stats["fill_skip"], fd2.stats["fine"]))
    det_stream = _lift("det_stream", {"itertools": __import__("itertools"), "time": _time, "stage": lambda k, t0: None})

    class Src:
        def __init__(self, frames, closed):
            self.frames, self.detection_closed_at = frames, closed

        def __iter__(self):
            return iter(self.frames)

    run3 = FakeRunner()
    fd3 = _fine(runner=run3)
    frames = [types.SimpleNamespace(key=i, t=i * 0.5, image=_scene()) for i in range(4)]
    out = list(det_stream(Src(frames, lambda t: True), fd3, 4, False, 1))
    check("整批关闭的批：不调 det（粗检、细检都不调），交出空框", run3.calls == [] and all(o[3] == ([], []) for o in out)
          and fd3.stats["samples"] == 0)


def _seq_frames(n: int = 7):
    import types
    import numpy as np
    out = []
    for i in range(n):
        img = _scene()
        img[400 + 20 * (i // 2):406 + 20 * (i // 2), 1300:1600] = 255     # 每两帧往下挪一行的小字（缓存时中时不中）
        if i == 3:
            img[:] = 0
        out.append(types.SimpleNamespace(key=i, t=i * 0.5, image=img))
    return out


def _canon(items):
    from flowocr.extract import finedet as F
    return [(it[0], [(isinstance(p, F.FinePoly), [list(map(int, q)) for q in p]) for p in it[3][0]], [float(s) for s in it[3][1]])
            for it in items]


def t_finedet_lookahead() -> None:
    """`on` 开不开 `--det-lookahead` 产出相同（批的划分和细检的拼批只看批里的帧，和谁在哪个线程上算无关）；
    细检每次拼的窗口数不超过 `--det-batch`；逐帧（--det-batch 1）的结果在假 det 上也一样。"""
    print("细检和 det 流水")
    det_stream = _lift("det_stream", {"itertools": __import__("itertools"), "time": _time, "stage": lambda k, t0: None})
    res = {}
    for name, batch, look in (("b4-look0", 4, 0), ("b4-look1", 4, 1), ("b1", 1, 0), ("b3-look1", 3, 1)):
        run = FakeRunner()
        fd = _fine(batch=batch, runner=run)
        res[name] = (_canon(det_stream(_seq_frames(), fd, batch, False, look)), run.calls, dict(fd.stats["triggered"]))
    fine_calls = [c for c in res["b4-look1"][1] if c[2:] == (544, 960)]
    check("on：--det-lookahead 0 / 1 产出相同", res["b4-look0"][0] == res["b4-look1"][0] and len(res["b4-look0"][0]) == 7)
    check("细检一批不超过 --det-batch（4 / 3），跨帧拼批",
          fine_calls and max(c[0] for c in fine_calls) <= 4
          and max(c[0] for c in res["b3-look1"][1] if c[2:] == (544, 960)) <= 3
          and any(c[0] == 4 for c in fine_calls), fine_calls)
    check("逐帧（--det-batch 1）与批 3 / 批 4 在假 det 上结果相同",
          res["b1"][0] == res["b4-look0"][0] == res["b3-look1"][0])


def t_finedet_meta() -> None:
    """`_meta.small_text` 的计数自洽：触发 = 细检 + 缓存命中 + 涂灰跳过，按原因的分栏加起来等于触发总数；输出里细检来的框数 = 换上的 + 新加的。
    `"det": "fine"` 只出现在细检来的行上（写行的两处按框的 `DET` 属性写），建轨读不读它产出相同。"""
    print("小字补检的记账与 det 字段")
    import numpy as np
    from flowocr.extract import finedet as F
    for mode in ("on", "auto"):
        with _consts(**MECH):
            fd = _fine(mode=mode, runner=FakeRunner(weak=0.4))
            outs = [fd.predict(f.image) for f in _seq_frames()]
        m = fd.meta()
        trig = sum(m["triggered"].values())
        nfine = sum(isinstance(p, F.FinePoly) for o in outs for p in o[0])
        check(f"{mode}：触发 = 细检 + 缓存命中 + 涂灰跳过；细检来的框数 = 换上的 + 新加的",
              trig == m["fine"] + m["cache_hit"] + m["fill_skip"] and trig > 0
              and m["fine_boxes"] == m["merge"]["replaced_by"] + m["merge"]["added"] == nfine
              and m["samples"] == 7 and json.dumps(m), m)
    import io
    from flowocr.extract import ocr_args
    from flowocr.extract import regions as rg
    from flowocr.extract.reuse_v2 import ReuseV2
    shifted = rg.CroppedDet(None, (10, 20, 500, 400))._shift([F.rect_poly([0, 0, 5, 5])])[0]
    check("FinePoly 带 DET = fine，普通数组没有；CroppedDet 平移之后还是 FinePoly",
          getattr(F.rect_poly([0, 0, 5, 5]), "DET", None) == "fine" and getattr(np.zeros((4, 2)), "DET", None) is None
          and getattr(shifted, "DET", None) == "fine")
    args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused"])
    v = ReuseV2(args, lambda a, b: 1.0, lambda a, b: (0, 0), lambda crop: ("?", 0.9))
    boxes = [[0, 0, 10, 10], [0, 20, 10, 30], [0, 40, 10, 50]]
    polys = [np.array([[0, 0], [10, 0], [10, 10], [0, 10]]), F.rect_poly(boxes[1]), np.array([[0, 40], [10, 40], [10, 50], [0, 50]])]
    dec, todo, assign = v.decide(0, np.zeros((60, 60), np.uint8), boxes)
    v.commit(0, 0, boxes, polys, list(dec) + [(i, "字", 0.99, 0) for i in todo], set(todo), assign,
             lambda i: np.zeros((10, 10, 3), np.uint8), {}, False, io.StringIO())
    check("reuse_v2 写的行：只有细检来的框（FinePoly）那一行带 det: fine",
          [r.get("det") for r in v.buf[0]] == [None, "fine", None], v.buf[0])
    from flowocr.analyze import build_tracks as bt
    obs = [{"t_us": i * 500_000, "box": [0, 0, 100, 20], "text": "小字补检", "conf": 0.98} for i in range(6)]
    tagged = [{**o, "det": "fine"} if i % 2 else o for i, o in enumerate(obs)]
    a = bt.build_runs(obs, 500_000, 0.35, 0.55, 1)
    b = bt.build_runs(tagged, 500_000, 0.35, 0.55, 1)
    check("建轨读不读 det 字段产出相同", repr(a) == repr(b))


# -- auto（步骤 4：证据、滞回、触发原因） ------------------------------------------------

def t_finedet_auto() -> None:
    """auto 的证据和触发原因：E1 数中心落在窗口里的粗检小框；E2 数概率图上过 thresh、又不在任何输出框里的像素（E1 已够的窗口不算 E2）；
    原因按 E1 > E2 > 滞回归一个，滞回期内证据又成立记证据；滞回 2 s 按采样间隔折成取样点（0.5 s 4 个、1 s 2 个）。"""
    with _consts(**MECH):
        _auto_mech()


def _auto_mech() -> None:
    print("auto 的证据与滞回")
    import numpy as np
    from flowocr.extract import finedet as F
    co = _fast()
    g = F.grid_for(co, 1080, 1920)
    cb = np.array([[100, 100, 300, 112], [1500, 100, 1700, 160], [100, 700, 300, 714]])   # 小、大、小（h_c 6 / 30 / 7）
    small = (cb[:, 3] - cb[:, 1]) * g.s_c <= F.SMALL_H
    polys = [np.array([[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]) for b in cb]
    prob = np.zeros((544, 960), np.float32)
    prob[50:60, 500:720] = 0.5          # 右上窗口：框外响应 2200 px
    prob[352:360, 50:150] = 0.5         # 左下窗口：落在小框 [100,700,300,714] 的 det 尺度区域里（被框盖住，不算）
    prob[300:310, 700:710] = 0.2        # 过不了 thresh
    prob[55:75, 760:840] = 0.5          # 右上窗口：落在大框 [1500,100,1700,160] 里（被框盖住，不算）
    prob[400:420, 700:760] = 0.5        # 右下窗口：框外 1200 px，但这块高 20 > FINE_MAX_H（粗检没出框的大字 / 纹理，不算）
    shape = np.array([1080, 1920, 544 / 1080, 0.5])
    e1, e2 = F.evidence(g, cb, small, polys, prob, shape, 0.3)
    check("E1：左上、左下各 1 个小框（大框不算）；E2：右上 2200 px，被框盖住的（大框里那块）、过不了 thresh 的、高于 FINE_MAX_H 的块（右下）不算，E1 已够的窗口不算 E2",
          e1.tolist() == [1, 0, 1, 0] and e2.tolist() == [0, 2200, 0, 0], (e1.tolist(), e2.tolist()))
    def e2_of(blocks):
        pr = np.zeros((544, 960), np.float32)
        for y0, y1, x0, x1 in blocks:
            pr[y0:y1, x0:x1] = 0.5
        return F.evidence(g, cb, small, polys, pr, shape, 0.3)[1].tolist()
    hmax = F.FINE_MAX_H
    check("高块的界：残留块高 = FINE_MAX_H 照数，高一像素整块不算（右下窗口，宽 150）",
          e2_of([(400, 400 + hmax, 700, 850)])[3] == 150 * hmax and e2_of([(400, 401 + hmax, 700, 850)])[3] == 0,
          (e2_of([(400, 400 + hmax, 700, 850)]), e2_of([(400, 401 + hmax, 700, 850)])))
    few = [(55, 75, 760, 840), (50, 60, 600, 600 + F.E2_MIN // 10 - 1)]   # 大框里 1600 px + 框外不到 E2_MIN（门槛按这组守卫临时改的值）
    check("早退（触发上等价）：过门的大多被框盖住、框外不到 E2_MIN -> 全 0；框外够数但全在高块里 -> 全 0",
          e2_of(few) == [0, 0, 0, 0] and e2_of([(300, 340, 600, 700)]) == [0, 0, 0, 0],
          (F.E2_MIN, e2_of(few), e2_of([(300, 340, 600, 700)])))
    tr = F.Trigger(4, 2)
    steps = [tr.step([1, 0, 0, 0], [500, 500, 0, 0])]
    steps += [tr.step([0, 0, 0, 0], [0, 0, 0, 0]) for _ in range(2)]
    steps.append(tr.step([0, 0, 0, 0], [0, 0, 0, 0]))
    steps.append(tr.step([0, 0, 1, 0], [0, 0, 0, 0]))
    steps.append(tr.step([0, 0, 0, 0], [0, 0, 0, 0]))
    steps.append(tr.step([0, 0, 0, 0], [0, 0, 300, 0]))
    check("E1、E2 同时成立记 E1；证据消失后滞回 2 个取样点记 hold，之后不触发；滞回期内证据又成立记证据、滞回重新计",
          steps == [["E1", "E2", None, None], ["hold", "hold", None, None], ["hold", "hold", None, None],
                    [None, None, None, None], [None, None, "E1", None], [None, None, "hold", None], [None, None, "E2", None]], steps)
    check("滞回按采样间隔折成取样点：0.5 s 4 个、1 s 2 个", (_fine("auto", interval=0.5).hold_n, _fine("auto", interval=1.0).hold_n) == (4, 2))
    run = FakeRunner(weak=0.4)
    fd = _fine("auto", runner=run)
    img = _scene()
    blank = np.zeros_like(img)
    blank[100:140, 1200:1700] = 255                    # 只剩大字：没有证据
    outs = [fd.predict(f) for f in (img, blank, blank, blank, blank, blank)]
    st = fd.stats
    nfine = [sum(isinstance(p, F.FinePoly) for p in o[0]) for o in outs]
    check("端到端：概率图上有弱响应的小字（E2）触发细检、补上 A、B；证据消失后滞回 4 个取样点照样细检（走缓存）、之后不再触发",
          st["triggered"]["E2"] >= 2 and st["triggered"]["E1"] == 0 and nfine[0] == 2
          and st["triggered"]["hold"] == 4 * st["triggered"]["E2"] and st["triggered"]["on"] == 0, (st, nfine))
    run = FakeRunner(weak=0.4)
    fd = _fine("auto", runner=run)
    first = fd.predict(img)
    run.weak = 0.0                                     # 画面不变、粗检的证据没了（证据一帧有一帧没有）
    outs = [fd.predict(img) for _ in range(8)]
    st = fd.stats
    keep = [sum(isinstance(p, F.FinePoly) for p in o[0]) for o in outs]
    check("auto：证据没了、滞回也过了，但窗口画面没变：照用缓存的框（cache_keep，不算触发、不推理），补出来的框不断",
          sum(isinstance(p, F.FinePoly) for p in first[0]) == 2 and keep == [2] * 8
          and st["cache_keep"] > 0
          and st["fine_calls"] == 1, (st, keep))


import json  # noqa: E402


def t_small_text_parallel_meta() -> None:
    from flowocr.extract import ocr_parallel as OP
    seg = lambda fine, e2, sec: {"mode": "auto", "rev": "4", "thresholds": {"E2_MIN": 2000}, "grid": {"windows": [2, 2]},
                                 "samples": 300, "hold_samples": 2, "refresh_samples": 32, "fine": fine, "sec": sec,
                                 "triggered": {"E1": 1, "E2": e2, "hold": 0, "on": 0}, "merge": {"added": fine, "too_tall": 0}}
    got = OP.merge_small_text([seg(3, 2, 0.5), seg(4, 5, 0.25)])
    check("--workers：各段的 _meta.small_text 计数逐键相加（嵌套的按原因 / 合并也加），设定（档位、版本、门槛、窗口、滞回）取一份",
          got["samples"] == 600 and got["fine"] == 7 and got["sec"] == 0.75 and got["triggered"]["E2"] == 7
          and got["merge"]["added"] == 7 and got["hold_samples"] == 2 and got["thresholds"] == {"E2_MIN": 2000}
          and got["mode"] == "auto" and got["rev"] == "4", got)
    base = {"small_text": {"mode": "auto"}, "requested_us": 0}
    metas = [{"small_text": seg(3, 2, 0.5), "requested_us": 1, "advanced_us": 1},
             {"small_text": seg(4, 5, 0.25), "requested_us": 1, "advanced_us": 1}]
    m = OP.merge_metas(metas, base, wall=1.0, cuts_sec=[0.0])
    check("merge_metas 把各段的小字账汇总进整体（不再只剩父进程的 {mode}）", m["small_text"].get("fine") == 7, m.get("small_text"))
    check("off：各段只有 {mode: off}，原样", OP.merge_small_text([{"mode": "off"}, {"mode": "off"}]) == {"mode": "off"})


def t_regions_split_keeps_fine() -> None:
    import numpy as np
    from flowocr.extract import finedet as F
    from flowocr.extract import regions as RG
    m = np.zeros((100, 200), bool)
    m[:, :100] = True
    box = [20, 10, 160, 30]
    fine = F.rect_poly(box)
    plain = [[20, 10], [160, 10], [160, 30], [20, 30]]
    p, _, bxs, _ = RG.split_polys([fine, plain], [0.8, 0.8], m)
    split = [(type(q).__name__, b) for q, b in zip(p, bxs) if b != box]
    m2 = np.ones((100, 200), bool)
    m2[:, 80:120] = False                                   # 负矩形把框从中间切开
    p2, _, b2, _ = RG.split_polys([fine], [0.8], m2)
    check("--regions：细检框被从中间一拆二，两个子框都带来源",
          len(p2) == 2 and all(isinstance(q, F.FinePoly) for q in p2), (b2, [type(q).__name__ for q in p2]))
    check("--regions 按范围拆框：细检来的框（FinePoly）拆出的子框照样带来源，普通框拆出的还是普通框",
          len(split) == 2 and isinstance(p[0], F.FinePoly) and getattr(p[0], "DET", None) == "fine"
          and not isinstance(p[1], F.FinePoly) and bxs[0] == bxs[1], (split, bxs))
