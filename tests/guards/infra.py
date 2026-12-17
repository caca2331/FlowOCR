"""产物读写、provenance、路径与打包、CLI 与文档同步的守卫。"""
from __future__ import annotations

import importlib  # noqa: F401
import inspect  # noqa: F401
import subprocess  # noqa: F401
import sys  # noqa: F401
import tempfile  # noqa: F401
from pathlib import Path  # noqa: F401

from guards._common import *  # noqa: F401,F403
# 第 2 条的正文就是数字 "3"——`grep -c '^[0-9]\\+$'` 会把它误算成序号行。
# 这正是 30 小时没被发现的那个计数错的一半来源，所以样本里必须有它。


def t_srtio() -> None:
    print("srtio")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "a.srt"
        p.write_text(SRT_OK, encoding="utf-8")
        cues = srtio.read_srt(p)
        check("count_cues 数时间戳行", srtio.count_cues(p) == 2, f"得到 {srtio.count_cues(p)}")
        check("解析条数与 count_cues 一致", len(cues) == 2, f"得到 {len(cues)}")
        check("多行 cue 不被拼掉", cues[0].lines == ("第一条", "第二行"), str(cues[0].lines))
        check("拼行分隔符由调用方决定",
              cues[0].text(" / ") == "第一条 / 第二行" and cues[0].text(" ") == "第一条 第二行")
        check("正文是纯数字的 cue 不被当成序号行", cues[1].lines == ("3",), str(cues[1].lines))

        # 一个块里两条时间戳 = 畸形，必须抛，不能静默少算
        bad = Path(d) / "b.srt"
        bad.write_text("1\n00:00:01,000 --> 00:00:02,000\n00:00:03,000 --> 00:00:04,000\nx\n\n",
                       encoding="utf-8")
        raised = False
        try:
            srtio.read_srt(bad)
        except srtio.CueCountMismatch:
            raised = True
        check("解析数与权威计数不符时抛错", raised)
        check("显式 strict=False 才放行", len(srtio.read_srt(bad, strict=False)) == 1)

        empty = Path(d) / "c.srt"
        empty.write_text("", encoding="utf-8")
        check("空文件解析为 0 条且不抛", srtio.read_srt(empty) == [])


def t_evalkit() -> None:
    print("evalkit")
    check("样本不足时 pctl 返回 None", evalkit.pctl([1.0] * 5, 0.9) is None)
    check("样本够时 pctl 出数", evalkit.pctl(list(range(30)), 0.9) is not None)
    check("fmt_pctl 在样本不足时明说，而不是给个数",
          "<" in evalkit.fmt_pctl([1.0] * 5, 0.9), evalkit.fmt_pctl([1.0] * 5, 0.9))
    check("denom 永远带分母", evalkit.denom(3, 4) == "3/4 = 75.0%", evalkit.denom(3, 4))

    hit = False
    try:
        evalkit.require_nonzero(0, "配上的条目")
    except SystemExit as e:
        hit = e.code != 0
    check("配上 0 条时非零退出", hit)
    try:
        evalkit.require_nonzero(1, "配上的条目")
        ok = True
    except SystemExit:
        ok = False
    check("非 0 时放行", ok)


def t_tools_exit_nonzero() -> None:
    """端到端：评测工具拿到空参照时必须非零退出，而不是打一行汇总走人。"""
    print("工具端到端")
    with tempfile.TemporaryDirectory() as d:
        empty = Path(d) / "empty.srt"
        empty.write_text("", encoding="utf-8")
        real = Path(d) / "real.srt"
        real.write_text(SRT_OK, encoding="utf-8")
        for tool, args in (("compare_text.py", [str(empty), str(real)]),
                           ("extra_entries.py", [str(empty), str(real)])):
            r = subprocess.run([sys.executable, str(ROOT / "dev_tools" / tool), *args],
                               capture_output=True, text=True)
            check(f"{tool} 空参照非零退出", r.returncode != 0, f"退出码 {r.returncode}")


@high_quality_default
def t_added_knobs() -> None:
    """**新加的空操作旋钮不该让现成 obs 全部重建**（`ocr_args.config_differs` / `ADDED_NOOP`）。

    2026-09-18：一夜加了 5 个默认关着的旋钮，而复用判据是"两边的键取并集逐键比"——
    旧产物缺键就 `None != 0`，**所有整场素材都要重跑**（小时级），可默认路径的产物**逐字节相同**。
    所以缺键按 `ADDED_NOOP` 兜底。⚠ 这张表只收"默认不开时产物逐字节相同"的旋钮，
    所以这里也守住反面：真改了值、或者本来就有的键值不同，照样要报。
    """
    print("ocr_args.config_differs / ADDED_NOOP")
    from flowocr.extract import ocr_args

    # 采样 / 辅助流按时间桶取帧（frame-pts 计划，framegrid）：生效时间桶 + 复用判据按生效值比
    from fractions import Fraction as _F

    from flowocr.extract.framegrid import AuxClock, Axis, Clock, SampleClock, Window
    _ntsc = _F(60000, 1001)
    _s = lambda nom, fps=2.0: ocr_args.sample_clock(nom, fps).rate
    check("采样桶：就是 --fps；59.94 素材上 2 fps 不吸附（比值离 1/30 差 1e-3）、60 上 8 fps 照给（不再要求整除、不再拦最长间隔）",
          _s(60) == 2 and _s(_ntsc) == 2 and _s(60, 8) == 8 and _s(60, 45) == 45 and _s(None, 2) == 2)
    check("**NTSC 帧率吸附**（2026-09-24 审计）：59.94 素材上给 29.97 / 59.94、23.976 上给 23.976 吸附成名义帧率 × 简单分数",
          _s(_ntsc, 29.97) == _F(30000, 1001) and _s(_ntsc, 59.94) == _ntsc and _s(_F(24000, 1001), 23.976) == _F(24000, 1001)
          and _s("60000/1001", 29.97) == _F(30000, 1001))
    _a = lambda nom, mx=60.0, fps=2.0: ocr_args.aux_clock(nom, fps, mx).own.rate
    check("辅助桶 = 名义帧率 / k（不超过上限）：60 给 60 / 30 -> 60 / 30，120 -> 60（隔帧），119.88 -> 59.94，59.94 -> 59.94",
          [_a(60), _a(60, 30), _a(120), _a(2 * _ntsc), _a(_ntsc)] == [60, 30, 60, _ntsc, _ntsc])
    check("名义 / k 超上限时取上限本身：60 给 25、144 给 60；名义帧率是时间基推出来的（1000/1）按 k = 17 分桶（plan：接受约 2% 的辅助帧损失）",
          _a(60, 25) == 25 and _a(144) == 60 and _a(1000) == _F(1000, 17) and _a(None, 30) == 30)
    check("辅助流上限比采样帧率还低 -> 报错（辅助流不能比采样还粗）", raises(lambda: ocr_args.aux_clock(60, 2, 1), ValueError))
    # 桶号：Python 逐位复刻 ffmpeg 的双精度；表达式的字面就是那串运算
    import math as _m
    _c60, _c2 = Clock(60), SampleClock(2)
    _a0 = Axis((1, 60))
    check("ffmpeg 表达式的字面：floor((t+0.0010005)*N/D)；换桶条件比的是上一个输入帧（prev_t）",
          _c2.expr("t") == "floor((t+0.0010005)*2/1)"
          and _c2.changed(_a0) == r"not(eq(floor((t+0.0010005)*2/1)\,floor((prev_t+0.0010005)*2/1)))"
          and AuxClock(_c60, _c2).changed(_a0) == (r"not(eq(floor((t+0.0010005)*60/1)\,floor((prev_t+0.0010005)*60/1))"
                                               r"*eq(floor((t+0.0010005)*2/1)\,floor((prev_t+0.0010005)*2/1)))"))
    check("容器 start_time = S ≠ 0 时表达式在 t − S 上：S 写成整数 µs / 1e6（负的 S 写成加）",
          _c2.changed(Axis((1, 60), 2_000_000))
          == r"not(eq(floor(((t-2000000/1000000)+0.0010005)*2/1)\,floor(((prev_t-2000000/1000000)+0.0010005)*2/1)))"
          and Axis((1, 60), -21_333).t_expr("t") == "(t+21333/1000000)")

    _code: dict[str, object] = {}

    def _ev(expr: str, t: float) -> int:          # 按 ffmpeg 的求值顺序（左结合、double）在 Python 里算表达式；每种表达式只编译一次
        if expr not in _code:
            _code[expr] = compile(expr.replace("floor", "_f"), "<ffmpeg-expr>", "eval")
        return eval(_code[expr], {"_f": _m.floor, "t": t})
    _tbs = [(1, 1000), (1, 16000), (1, 15360), (1, 24000), (1, 90000), (1, 10_000_000), (1001, 60000)]
    _pts = [(tb, p) for tb in _tbs for p in range(0, 40 * tb[1] // tb[0], max(1, tb[1] // tb[0] // 997))]
    _origins = (0, 2_000_000, 1_234_567, -21_333)    # 容器的 start_time（µs）
    check("桶号的 Python 复刻 = 表达式按 double 求值（7 种时间基 × 4 种 start_time、0–40 s 抽查）；精确有理数只作参照、两者都落在同一桶的占绝大多数",
          all(_c2.cell(p, Axis(tb, o)) == _ev(_c2.expr(Axis(tb, o).t_expr("t")), float(p) * (tb[0] / tb[1]))
              for tb, p in _pts for o in _origins)
          and sum(_c2.cell(p, Axis(tb)) != _c2.cell_exact(p, Axis(tb)) for tb, p in _pts) <= len(_pts) // 1000, len(_pts))
    _b = 5_000_000 - 10_005                         # 1/10^7 时间基上正好落在第 1 个桶边界（T_1 − δ）上的帧
    check("δ = 1000.5 µs：毫秒时间基上正好早 1 ms 的帧（499 ms）离边界 0.5 µs、算进目标点那个桶；早 2 ms 的算前一个桶",
          _c2.cell(499, Axis((1, 1000))) == 1 and _c2.cell(498, Axis((1, 1000))) == 0
          and _c2.cell(_b - 1, Axis((1, 10_000_000))) == 0 and _c2.cell(_b + 1, Axis((1, 10_000_000))) == 1
          and _c2.cell(2499, Axis((1, 1000), 2_000_000)) == 1 and _c2.cell(2498, Axis((1, 1000), 2_000_000)) == 0)
    check("目标点：辅助桶与采样桶的 T_k（整数 µs、升序去重、闭区间）",
          AuxClock(Clock(30), _c2).targets_us(0, 100_000) == [0, 33333, 66667, 100000]
          and AuxClock(Clock(_ntsc), _c2).targets_us(480_000, 520_000) == [483817, 500000, 500500, 517183]
          and AuxClock(Clock(30), _c2).targets_us(1, 33_000) == [])
    _w = Window.of(_c2, 14843.2, 14903.4)
    check("窗口：起止吸附到最近的目标点、整桶的并集；精确 seek 落在 T_a − δ − 1 ms；-t 读到 T_b − δ 再多 1 s；--end 0 不设上限",
          (_w.a, _w.b) == (29686, 29807) and abs(_w.seek_sec() - (14843.0 - 0.0020005)) < 1e-9
          and abs(_w.read_sec(_w.seek_sec()) - (14903.5 - 0.0010005 - _w.seek_sec() + 1.0)) < 1e-9
          and Window.of(_c2, 0, 0).b is None and Window.of(_c2, 0, 0).seek_sec() == 0.0
          and Window.of(_c2, 0.0009, 0).seek_sec() == 0.0 and raises(lambda: Window.of(_c2, 10.1, 10.2), ValueError))
    from flowocr.extract.framesource import select_range
    check("窗口的 select 范围是采样桶号表达式（不另写 gte(t, …)）；负时刻的门在 t − S 上",
          select_range(_w, _a0) == r"gte(t\,0)*gte(floor((t+0.0010005)*2/1)\,29686)*lt(floor((t+0.0010005)*2/1)\,29807)"
          and select_range(Window(_c2, 0, None), _a0) == r"gte(t\,0)*gte(floor((t+0.0010005)*2/1)\,0)")
    check("--workers 的切点按桶号等分（切点就是目标点）；--end 0 按容器时长折的桶号切；太短切不开",
          Window(_c2, 29686, 29722).split(3, 0) == [29698, 29710] and Window(_c2, 0, None).split(2, 600) == [300]
          and Window(_c2, 0, 100).split(1, 0) == [] and raises(lambda: Window(_c2, 0, 2).split(3, 0), ValueError))
    import json
    from flowocr.extract import ocr_complete as _oc
    _argv = ["x.mp4", "--out", "y.jsonl"]
    with tempfile.TemporaryDirectory() as _d:
        def _reusable(meta_extra, argv_extra=(), drop=()):
            _p = Path(_d) / "o.jsonl"
            _m0 = {"complete": True, "timebase": "pts", "frame_key": "t_us", "config": ocr_args.config_of([*_argv, *argv_extra]),
                   "nominal_fps": 60.0, "sample_clock": [2, 1], "aux_clock": [60, 1, 2, 1], **meta_extra}
            for k in drop:
                _m0.pop(k, None)
            _p.write_text(json.dumps({"_meta": _m0}) + "\n", encoding="utf-8")
            return _oc.obs_reusable(_p, [*_argv, *argv_extra])
        check("复用判据拒收没有 `frame_key` 的旧 obs（帧身份是旧的帧号，重跑阶段 1）",
              _reusable({}) == (True, "") and _reusable({}, drop=("frame_key",))[0] is False
              and "帧身份是旧的帧号" in _reusable({}, drop=("frame_key",))[1]
              and _reusable({"frame_key": "nominal"})[0] is False,
              (_reusable({}), _reusable({}, drop=("frame_key",))))
        check("sample_clock / aux_clock 按生效值比（守卫钉 high 档，辅助流 60）：60 fps 素材上 --aux-max-fps 60 和 25 不混用；120 fps 素材上 60 = 120（都是每帧都要）",
              _reusable({"aux_clock": [25, 1, 2, 1]}, ["--aux-max-fps", "25"])[0]
              and not _reusable({}, ["--aux-max-fps", "25"])[0]
              and _reusable({"nominal_fps": 120.0, "aux_clock": [60, 1, 2, 1]}, ["--aux-max-fps", "60"])[0]
              and _reusable({"nominal_fps": 60.0, "aux_clock": [60, 1, 2, 1]}, ["--aux-max-fps", "120"])[0])
        check("采样桶按生效值比：59.94 素材上 --fps 29.97 吸附成 30000/1001，记的不一样就重建",
              _reusable({"nominal_fps": float(_ntsc), "sample_clock": [30000, 1001], "aux_clock": [60000, 1001, 30000, 1001]},
                        ["--fps", "29.97"])[0]
              and not _reusable({"nominal_fps": float(_ntsc), "sample_clock": [2997, 100], "aux_clock": [60000, 1001, 2997, 100]},
                                ["--fps", "29.97"])[0])

    base = ["x.mp4", "--out", "y.jsonl"]
    want = ocr_args.config_of(base)
    # 附带键：只在它的旋钮开着时写（`small_text_rev` 跟着不是 off 的 `--small-text`），旋钮出现之前的产物也没有它
    tagalong = {"small_text_rev"}
    old = {k: v for k, v in want.items() if k not in ocr_args.ADDED_NOOP and k not in tagalong}
    # ⚠ ADDED_NOOP 存的是**这个旋钮出现之前的行为**，不是"当前默认"——这两个在默认翻过之后就分家了
    # （2026-09-20 `--rec-engine` 翻成 ort，ADDED_NOOP 仍记 paddle）。所以"缺键 -> 不算差异"
    # 只对**没翻过默认**的那批成立；翻过的那几个，要的是**显式回退臂**才对得上。
    # 布尔旋钮（BooleanOptionalAction）不认 `=False`，要写成 `--x` / `--no-x`。
    # 已经不是命令行选项的键（`rec_engine` / `det_engine`：2026-10 去掉 Paddle 后成了固定的身份串）没有回退臂，跳过
    opts = {a.dest for a in ocr_args.build_parser()._actions}
    ident = sorted(k for k in ocr_args.ADDED_NOOP if k not in opts)
    back = [(f"--{k.replace('_', '-')}" if v else f"--no-{k.replace('_', '-')}") if isinstance(v, bool)
            else f"--{k.replace('_', '-')}={v}" for k, v in ocr_args.ADDED_NOOP.items() if want.get(k) != v and k in opts]
    _back_diff = ocr_args.config_differs(old, ocr_args.config_of(base + back))
    # 身份串键的期望：恰好报出 rec_engine（旧值 paddle 对 ort，没有回退臂）；det_engine 默认模型那一对由 NOISE_EQUIV_IF 放行
    check("ADDED_NOOP 兜的是『这个旋钮出现之前的行为』：缺键 + 回退臂 -> 不算差异；身份串键（rec_engine / det_engine）没有回退臂，"
          "恰好报出 rec_engine",
          ident == ["det_engine", "rec_engine"] and _back_diff == ["rec_engine"], f"身份串 {ident}，差异 {_back_diff}")
    # 2026-10 去掉 Paddle：rec_engine / det_engine 固定写进 config（身份串），两条判据（drop-paddle 计划「obs 复用判据」）
    _arms = ([], ["--no-reuse-v2"], ["--rec-window", "0"], ["--det-batch", "1"])
    _no_rec = [ocr_args.config_differs({k: v for k, v in ocr_args.config_of(base + a).items() if k != "rec_engine"},
                                       ocr_args.config_of(base + a)) for a in _arms]
    check("没有 rec_engine 键的旧 config（09-18 之前的 Paddle-rec 产物）对每条当前臂都判差异（默认 / --no-reuse-v2 / --rec-window 0 / --det-batch 1）",
          all("rec_engine" in d for d in _no_rec) and all(ocr_args.config_of(base + a)["rec_engine"] == "ort" for a in _arms), str(_no_rec))
    _old_paddle_det = {**want, "det_engine": "paddle", "det_model": "PP-OCRv6_medium_det", "rec_model": "PP-OCRv6_medium_rec",
                       "no_fast_det": False, "rec_batch_size": 0}
    _small = {**_old_paddle_det, "det_model": "PP-OCRv6_small_det"}
    check("det_engine=paddle + 默认模型的旧 obs 照旧可复用（删掉的四个选项按 REMOVED_NOOP）；换过 det 模型的照旧拦下",
          ocr_args.config_differs(_old_paddle_det, want) == []
          and ocr_args.config_differs(_small, want) == ["det_engine", "det_model"],
          f"{ocr_args.config_differs(_old_paddle_det, want)} / {ocr_args.config_differs(_small, want)}")
    check("默认翻过的那几个：缺键 + 现默认 -> 照样报差异（老产物是另一条路产的，该重建）",
          ocr_args.config_differs(old, want)       # det_onnx 的旧默认和新默认同属 EQUIV_VALUES 的一类（owner 认可的那批），不算
          == sorted([k for k, v in ocr_args.ADDED_NOOP.items() if not ocr_args.same_value(k, want.get(k), v)
                    and k not in ocr_args.NOISE_EQUIV
                    and not (k in ocr_args.NOISE_EQUIV_IF and ocr_args.NOISE_EQUIV_IF[k](old, want))] + [*(tagalong & set(want))]),
          # 翻过默认、但 owner 定为噪音级的（det_engine，限验证过的模型对）不比
          str(ocr_args.config_differs(old, want)))
    _old_ort = {**old, **{k: want[k] for k in ident}}     # 身份串照现在的值补上（它们没有回退臂，见上），只看新旋钮
    check("真开了新旋钮 -> 报差异",
          ocr_args.config_differs(_old_ort, ocr_args.config_of(base + back + ["--pregate"])) == ["pregate"])
    check("新旋钮给了非默认值 -> 报差异",
          ocr_args.config_differs(_old_ort, ocr_args.config_of(base + back + ["--ort-batch-ladder", "1,4,16"]))
          == ["ort_batch_ladder"])
    check("老键值不同 -> 照样报差异",
          ocr_args.config_differs({**want, "rec_bucket": 8}, want) == ["rec_bucket"])
    check("det_batch 是噪音级（owner 2026-10-04）：4 / auto / 1 / 2 之间都不报差异，默认翻成 auto 不重建",
          all(ocr_args.config_differs({**want, "det_batch": a}, {**want, "det_batch": b}) == []
              for a, b in ((4, "auto"), (1, 4), (2, "auto"))))
    # 反面：产物**有**这个键但值不同（不是"缺键"），不许被兜底放过
    got = {**want, "rec_engine": "paddle"}
    check("产物里有键但值不同 -> 不许被兜底放过",
          ocr_args.config_differs(got, want) == ["rec_engine"])


def t_provenance() -> None:
    """产物的版本戳：写得出来，而且版本对不上的时候**会响**。

    存在的理由（methodology-audit-2 报告 §2）：改了三次 `build_tracks`，
    产物落在临时目录，报数工具只按文件名 glob——
    **照着文档的复现命令跑，打出来的是另一张表，而且更好看**。
    """
    print("provenance")
    import argparse
    import io
    import json
    from contextlib import redirect_stdout

    from flowocr.analyze import build_tracks as bt
    import h2h_report as hr

    with tempfile.TemporaryDirectory() as d:
        obs = Path(d) / "x.jsonl"
        obs.write_text("{}\n", encoding="utf-8")
        args = argparse.Namespace(obs=str(obs), ui_share=0.5, tag="t")
        # provenance **并进了 `-tracks.json`**（`output-format-plan（已归档）` §2.1），
        # 不再是单独一个文件；这里测的是那个 dict 本身。
        got = bt.provenance(args, {"video": "v.mp4", "sample_fps": 2.0})
        check("provenance 带 git_head", got.get("git_head", "") != "", got.get("git_head"))
        # git_head 要能说出"跑的代码不是这个 commit"（2026-09-08）
        head = bt.git_head()
        check("git_head 拿得到东西", bool(head) and head != "?", head)
        # 路径清单问 build_tracks 要，**别在这里抄第二份**：抄的那份漏了
        # `tools/reference/`（产 `ours*_jp.ass` 的一级代码，audit-5 §7；原在 data/reference）也不会响。
        dirty_now = subprocess.run(
            ["git", "status", "--porcelain", "--", *bt.DIRTY_PATHS],
            capture_output=True, text=True, cwd=ROOT).stdout.strip()
        check("+dirty 的判据盖住 tools/reference（产 ours*_jp.ass 的一级代码）",
              "dev_tools" in bt.DIRTY_PATHS and (ROOT / "dev_tools/reference/match_ref.py").exists())
        # 正式包搬进 src/ 之后它也是产物代码（project-structure 计划 §9 第 1 条）
        check("+dirty 的判据盖住 src/（正式包）", "src" in bt.DIRTY_PATHS and (ROOT / "src/flowocr").is_dir())
        check("代码目录脏时 git_head 必须缀 +dirty，干净时必须不缀"
              "（HEAD 记的是最后一次提交，不是跑的那份代码）",
              head.endswith("+dirty") == bool(dirty_now),
              f"{head!r} / dirty={bool(dirty_now)}")

        # 代码指纹（audit-6 §2.1）：HEAD 移动而代码没变时 git_head 会不同，指纹不会；
        # 文件表要盖住 build_tracks import 的**全部**本地模块，漏一个就证明不了"同一份代码"
        check("provenance 带代码指纹", got.get("code_fp") == bt.code_fp() and len(got["code_fp"]) == 12)
        import re

        def local_files(mod: Path) -> set[str]:
            """`mod` 自己 + 它顶层 import 的本地模块，**仓库相对路径**。
            `import x` 先找 `tools/x.py`；那是 shim（带 `__flowocr_shim__`）就记它指向的真实现，
            **不再读已迁走的旧路径**；`flowocr.*` 直接落到 `src/`——`from flowocr.pkg import a, b as c`
            逐个名字落到 `src/flowocr/pkg/a.py`，落不到的（import 的是函数 / 常量）记 `pkg.py` 本身；
            shim 本身不算产物代码。"""
            def pkg_file(dotted: str) -> Path:
                return (ROOT / "src" / Path(*dotted.split("."))).with_suffix(".py")

            def tool_file(name: str) -> Path:
                cand = ROOT / "dev_tools" / f"{name}.py"
                if cand.exists():
                    m = re.search(r'^__flowocr_shim__ = "([\w.]+)"', cand.read_text(encoding="utf-8"), re.M)
                    if m:
                        return pkg_file(m.group(1))
                return cand

            text = mod.read_text(encoding="utf-8")
            found = [pkg_file(n) if n.startswith("flowocr") else tool_file(n)
                     for n in re.findall(r"^import ([\w.]+)", text, re.M)]
            for base, names in re.findall(r"^from ([\w.]+) import (\([^)]*\)|[^\n]+)", text, re.M):
                for chunk in names.strip("()").split(","):
                    item = chunk.split("#")[0].split()
                    if not item:
                        continue
                    if base.startswith("flowocr"):
                        leaf = pkg_file(base + "." + item[0])
                        found.append(leaf if leaf.exists() else pkg_file(base))
                    else:
                        found.append(tool_file(base))
            out = {mod.relative_to(ROOT).as_posix()}
            for cand in found:
                if cand.exists():
                    out.add(cand.relative_to(ROOT).as_posix())
            return out

        def lazy_files(mod: Path) -> set[str]:
            """函数里（缩进的）`from flowocr… import …` 落到的本地文件。"""
            out = set()
            for base, names in re.findall(r"^[ \t]+from (flowocr[\w.]*) import ([^\n#]+)",
                                          mod.read_text(encoding="utf-8"), re.M):
                for item in names.split(","):
                    leaf = (ROOT / "src" / Path(*(base + "." + item.split()[0]).split("."))).with_suffix(".py")
                    out.add((leaf if leaf.exists() else (ROOT / "src" / Path(*base.split("."))).with_suffix(".py"))
                            .relative_to(ROOT).as_posix())
            return out

        fp_mods = ("flowocr.analyze.build_tracks", "flowocr.analyze.gamescript", "flowocr.analyze.scriptmatch")
        for mod in fp_mods:
            m_ = importlib.import_module(mod)
            local = local_files(Path(m_.__file__).resolve())
            lazy = lazy_files(Path(m_.__file__).resolve())
            # 懒 import 的模块自己顶格 import 的本地模块也算，**一路传递下去**（slot_learned -> slot_lines -> slot_modes；
            # 2026-09-26 审计补进表，10-05 build_tracks 改成只经 slot_learned.cluster_groups 进聚类路径后要传递两层）
            while True:
                more = {f for lf in lazy if (ROOT / lf).exists() for f in local_files(ROOT / lf)} - lazy
                if not more:
                    break
                lazy |= more
            # 模型文件（`models/*.json`）：表里某个模块的源码点了它的名字（`textscore.MODEL_PATH`）——换了模型产物就变，进指纹是对的
            models = {f for f in m_.CODE_FP_FILES if f.endswith(".json") and "/models/" in f
                      and any(Path(f).name in (ROOT / g).read_text(encoding="utf-8") for g in m_.CODE_FP_FILES if g.endswith(".py"))}
            check(f"{mod.rsplit('.', 1)[1]} 的指纹文件表 = 它自己 + 它 import 的本地模块（仓库相对路径；多出来的只许是函数里懒 import 的，及其顶格 import，和这些模块点了名的模型文件）",
                  local <= set(m_.CODE_FP_FILES) and set(m_.CODE_FP_FILES) - local <= lazy | models,
                  f"import 出来的是 {sorted(local)}，懒 import {sorted(lazy)}，表里是 {sorted(m_.CODE_FP_FILES)}")
        # 懒 import 的本地模块也决定产物（2026-09-23：build_tracks 的 regions / slot_learned 两个都漏过）。
        # 例外要明说理由。gamescript / scriptmatch 的懒 import（build_tracks / 输出预设）还没核，记在 decode-buffer §8.15
        m_bt = importlib.import_module("flowocr.analyze.build_tracks")
        lazy_ok = {"src/flowocr/extensions.py"}   # 加载器；用户匹配器的身份另记在 provenance 的 `matcher`
        miss = lazy_files(Path(m_bt.__file__).resolve()) - lazy_ok - set(m_bt.CODE_FP_FILES)
        check("build_tracks 函数里懒 import 的本地模块也在指纹表里（例外只有加载器）", not miss, sorted(miss))
        # 聚类两条路（`--cluster learned` / `lines`）顶格 import 的本地模块也要在表里：它们只在这两条路上跑，
        # 没有自己的一级指纹（回抠结算另有 `boundary_refined.code_fp`，不在此列）
        deep = {f for m in ("slot_learned", "slot_lines")
                for f in local_files(ROOT / "src" / "flowocr" / "analyze" / f"{m}.py")} - set(m_bt.CODE_FP_FILES)
        check("build_tracks 的聚类路径顶格 import 的本地模块也在指纹表里（slot_lines -> slot_modes、slot_learned -> pair_features）", not deep, sorted(deep))
        check("指纹表里没有 tools/ 的文件（已迁模块全在 src/，tools/ 里只剩探针）",
              not any(f.startswith("tools/") for mod in fp_mods for f in importlib.import_module(mod).CODE_FP_FILES))
        variants = {
            "crlf": b"x = 1\r\ny = 2\r\n",
            "lf": b"x = 1\ny = 2\n",
            "other": b"x = 1\ny = 3\n",
            "base": b'"""mod doc"""\ndef f(a):\n    """doc"""\n    return a + 1\nK = 2\n"""K doc"""\n',
            "notes": b'# new comment\n"""changed mod doc"""\n\ndef f(a):  # tail\n    """changed doc"""\n    return a+1\nK = 2\n"""changed K doc"""\n',
            "code": b'"""mod doc"""\ndef f(a):\n    """doc"""\n    return a + 2\nK = 2\n"""K doc"""\n',
            "fstr": b'"""mod doc"""\ndef f(a):\n    """doc"""\n    f"{a}"\n    return a + 1\nK = 2\n"""K doc"""\n',
            "docfn": b'def g():\n    """only doc"""\n',
            "passfn": b'def g():\n    pass\n',
            "sa": b'S = "a"\ndef h():\n    return "x"\n',
            "sb": b'S = "b"\ndef h():\n    return "x"\n',
            "sc": b'S = "a"\ndef h():\n    return "y"\n',
            "nested": b'class C:\n    def m(self, a):\n        if a:\n            return 1\n        else:\n            return 2\n'
                      b'try:\n    import os\nfinally:\n    pass\n',
            "nested_doc": b'"""m"""\nclass C:\n    """c"""\n    def m(self, a):\n        """d"""\n        if a:\n            "if note"\n            return 1\n'
                          b'        else:\n            "else note"\n            return 2\ntry:\n    import os\n    "try note"\nfinally:\n    "fin note"\n',
            "empty": b'',
            "onlydoc": b'"""only a module doc"""\n',
        }
        for name, body in variants.items():
            (Path(d) / name).mkdir()
            (Path(d) / name / "a.py").write_bytes(body)
        fp = {name: bt.code_fp(("a.py",), Path(d) / name) for name in variants}
        check("指纹不看换行风格（主 checkout 和槽的 autocrlf 可能不同），改一个字就变",
              fp["crlf"] == fp["lf"] != fp["other"], fp)
        check("指纹不看注释、docstring、属性说明和排版（只改说明文字不让建轨缓存失效），改代码或加 f-string 语句就变",
              fp["base"] == fp["notes"] and len({fp["base"], fp["code"], fp["fstr"]}) == 3
              and fp["docfn"] == fp["passfn"], fp)
        check("增删 docstring（模块 / 类 / 方法）和 if / else / try / finally 里的裸字符串不换指纹；空模块等于只有 docstring 的模块",
              fp["nested"] == fp["nested_doc"] and fp["empty"] == fp["onlydoc"], fp)
        check("值位置上的字符串常量（赋值右边、return）改了换指纹",
              len({fp["sa"], fp["sb"], fp["sc"]}) == 3, fp)
        (Path(d) / "j").mkdir()
        for body in (b'{"a": 1}\r\n', b'{"a": 1}\n', b'{"a":1}\n'):
            (Path(d) / "j" / "m.json").write_bytes(body)
            fp.setdefault("json", []).append(bt.code_fp(("m.json",), Path(d) / "j"))
        check("非 .py 文件（随包模型）按原字节算指纹，只统一换行",
              fp["json"][0] == fp["json"][1] != fp["json"][2], fp["json"])

        check("provenance 记下参数", got["args"]["ui_share"] == 0.5)
        # argv 记的是"命令行上真打了什么"，head2head.sh 拿它判断旋钮变没变
        # （methodology-audit-3 报告 §4：缓存只看 mtime，换了 BUILD_ARGS 会静默复用）
        check("provenance 记下 argv", isinstance(got.get("argv"), list))

        # 主轨是哪条由 build_tracks 定，下游不许 glob 猜（2026-09-07）；建轨不写 SRT，provenance 不记文件名
        got2 = bt.provenance(args, {}, "r01", 4387)
        check("provenance 写下主轨是哪条轨、导出多少条，不记 SRT 文件名",
              got2["main_track"] == "r01" and got2["main_cues"] == 4387 and "main_srt" not in got2, got2)

        # 上一轮导出 / 旧版建轨写的 SRT 必须清掉，否则同 index 不同 label 的旧文件会被 glob 抢走
        od = Path(d) / "od"
        (od / "t-regions").mkdir(parents=True)
        for name in ("t-region01-static-overlay.srt", "t-region01-subtitle.srt",
                     "t-regions/t-region00-subtitle.srt", "t-offmain-ui.srt", "t-nameplate.srt"):
            (od / name).write_text("", encoding="utf-8")
        (od / "other-region01-subtitle.srt").write_text("", encoding="utf-8")
        for name in ("t-tracks.json", "t-main.srt", "t-main-full.srt", "t-matched.json"):
            (od / name).write_text("{}", encoding="utf-8")
        n = bt.clear_stale_products(od, "t")
        check("清掉本 tag 导出过的 SRT（区域 / 分组 / 主轨 / 名牌，含 -full）和上一轮的 tracks.json（建轨成功才重写它）", n == 8, n)
        check("别的 tag 和下游产物不动",
              {q.relative_to(od).as_posix() for q in od.rglob("*") if q.is_file()}
              == {"other-region01-subtitle.srt", "t-matched.json"},
              sorted(q.name for q in od.rglob("*")))

        # 版本不一致要出声
        for film, head in (("f1", "aaaaaaaaaaaa"), ("f2", "bbbbbbbbbbbb")):
            (Path(d) / f"{film}-prov.json").write_text(
                json.dumps({"git_head": head}), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            hr.check_provenance(Path(d), {"f1": {}, "f2": {}})
        check("各片 git_head 不一致时会响", "不一致" in buf.getvalue(), buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            hr.check_provenance(Path(d), {"f1": {}, "f9": {}})
        check("缺 prov.json 时明说『不知道是哪一版』", "f9" in buf.getvalue()
              and "不知道" in buf.getvalue(), buf.getvalue())

    # 默认值的指纹（audit-5 §2）：「默认」这条臂跑的是什么，日志里要留得下来——
    # 改默认那次直接把 A/B 的基准臂覆盖了，三处文档里引的数从产物里数不回来。
    ap = argparse.ArgumentParser()
    ap.add_argument("obs")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--main-band", type=float, default=3.0)
    ap.add_argument("--flag", action="store_true")
    fp, line = bt.defaults_fingerprint(ap)
    check("指纹里有每个旋钮的默认值", "main_band=3.0" in line and "flag=False" in line, line)
    check("**位置参数和每次都变的路径不进指纹**",
          "obs=" not in line and "outdir=" not in line, line)
    ap2 = argparse.ArgumentParser()
    ap2.add_argument("obs")
    ap2.add_argument("--outdir", required=True)
    ap2.add_argument("--main-band", type=float, default=0.0)     # 只改了一个默认
    ap2.add_argument("--flag", action="store_true")
    check("**改了一个默认，指纹必须变**（不然这行日志什么也证明不了）",
          bt.defaults_fingerprint(ap2)[0] != fp)
    check("同一个 parser 指纹稳定", bt.defaults_fingerprint(ap)[0] == fp)


def t_pipeline_wiring() -> None:
    """**接线守卫**：`run_ocr2` 的主循环真的把组批那几件事接上了（2026-09-19，一次真实的回归）。

    起因：删投机那一段时，我用"从 A 删到 B"切了一个区间，而**窗口分支正好夹在中间**，
    于是 `--rec-window` 被静默删成了空操作。当时跑的两道自检都照样绿——
    `--rec-window 1` 逐字节相同（分支没了，它当然相同）、守卫全过（守卫直接调 reuse_v2，不走主循环）。
    **是异步臂的读数（真读掉回 W=0 的 2,205、批 5.0 → 1.67）把它抓出来的。**

    所以这里钉的不是行为、是**接线**：拿 AST 看主循环里这几个调用还在不在。
    它挡不住"接错了"，但挡得住"整段没了"——而后者恰恰是自检看不见的那一种。
    """
    print("run_ocr2 的接线（组批那几件事有没有被接上）")
    import ast

    src = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    called = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            called.add(f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""))
    for name, why in (("commit_stage1", "窗口模式的 stage1"),
                      ("commit_stage2", "窗口结算"),
                      ("drain", "异步路径领先上限的阻塞结算与收尾"),
                      ("settle_ready", "异步路径每帧判决前的回来就结算"),
                      ("settle_window", "同步窗口的结算"),
                      ("submit", "把裁剪交给后台消费者"),
                      ("new_ids", "请求号")):
        check(f"主循环里还调着 `{name}`（{why}）", name in called, sorted(called)[:0] or name)
    # 旋钮真的被读到（删掉分支时 args.rec_window 会一个引用都不剩）
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for knob in ("rec_window", "rec_async", "rec_knee"):
        check(f"`args.{knob}` 在 run_ocr2 里真的被读到", knob in attrs, knob)


def t_config_noop() -> None:
    """配置比对的**两半兜底**：后加的旋钮（`ADDED_NOOP`）和删掉的旋钮（`REMOVED_NOOP`）。

    删掉一个旋钮时才发现只有前一半（2026-09-19）：`config_differs` 按 `set(got) | set(want)` 逐键比，
    删了 `--rec-lookahead` 之后，**产物里有、当前解析没有**——磁盘上所有现成 obs（含整片）
    会被判成"参数对不上"、全部重建，而它们和今天的默认**行为完全相同**。
    """
    print("config_differs 的两半兜底（加旋钮 / 删旋钮）")
    from flowocr.extract import ocr_args

    base = {"rec_bucket": 32, "start": 0.0}
    check("后加的旋钮：产物缺键、而要的正好是它的空操作值 -> 不重建",
          ocr_args.config_differs(dict(base), {**base, "rec_window": 0}) == [])
    check("后加的旋钮：要的**不是**空操作值 -> 要重建",
          ocr_args.config_differs(dict(base), {**base, "rec_window": 8}) == ["rec_window"])
    check("**删掉的旋钮**：产物里记着它没开 -> 不重建（`REMOVED_NOOP`）",
          ocr_args.config_differs({**base, "rec_lookahead": 0}, dict(base)) == [])
    check("**删掉的旋钮**：产物里记着它**开过** -> 照样要重建（那一趟和现在行为不同）",
          ocr_args.config_differs({**base, "rec_lookahead": 4}, dict(base)) == ["rec_lookahead"])
    check("没进任何一张表的键，缺了就是缺了",
          ocr_args.config_differs({**base, "reuse_corr": 0.8}, dict(base)) == ["reuse_corr"])
    check("`--rec-lookahead` 真的从解析器里删掉了（探针和驱动也不该再提它）",
          "rec_lookahead" not in ocr_args.config_of(["v.mp4", "--out", "o.jsonl"]))


def t_argparse_help() -> None:
    """`--help` 不许崩。

    来历（2026-09-09）：`run_ocr2 --decoder` 的说明里写了「文本 96.0–97.6% 相同」，
    而 **argparse 会对 help 串做 `%` 格式化**，于是 `--help` 直接
    `ValueError: unsupported format character`。这类错**只在有人敲 --help 时才发作**，
    正常跑一万遍都碰不到——正是"错了不会报错"的一类，所以放守卫里。

    静态查：`%` 后面只准跟 `%` 或 `(`（`%(default)s` 那种）。
    不 import 那些脚本——`run_ocr2` 顶层拉 cv2 和整个提取包，共享层够不着。
    """
    print("argparse help 不许崩")
    import ast

    files = sorted((ROOT / "dev_tools").glob("*.py"))
    files.append(ROOT / "src/flowocr/extract/run_ocr2.py")
    bad: list[str] = []
    n_help = 0
    for path in files:
        if not path.exists():
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            bad.append(f"{path.name}: 语法错误")
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "add_argument"):
                continue
            for kw in node.keywords:
                if kw.arg != "help":
                    continue
                try:
                    text = ast.literal_eval(kw.value)
                except (ValueError, TypeError):
                    continue                      # 拼出来的，静态查不了
                if not isinstance(text, str):
                    continue
                n_help += 1
                i = 0
                while (i := text.find("%", i)) != -1:
                    nxt = text[i + 1:i + 2]
                    if nxt not in ("%", "("):
                        bad.append(f"{path.name}:{node.lineno} …{text[max(0,i-12):i+3]}…")
                        break
                    i += 2 if nxt == "%" else 1
    check(f"**扫到了 help 串**（{n_help} 条），不然这个守卫没在测东西", n_help > 40)
    check("**每个 argparse 的 help 串里 `%` 都转义了**（单个 `%` 会让 --help 抛 "
          "ValueError，而那只在有人敲 --help 时才发作）",
          not bad, "有问题的：" + "；".join(bad[:5]))


def t_docs_in_sync() -> None:
    """文档索引跟着文件走：新文档没进索引、归档的计划书占了索引行，都会响。

    入口文件原来写着守卫项数、这里核它等于实际——2026-09-24 两样一起删了：
    并行分支各写一个数、合并必冲突，一个会话里为它撞了 27 次，而这个数不影响任何决定。
    """
    print("文档同步")

    # docs/ 下每篇 .md（含 dev/ reports/ plans/ 各子目录）都要在索引里，按 docs 相对路径找（README 自己除外）。
    # `docs/archive/` **故意不进索引**：那是退出日常指导的历史材料，现行内容另有正式文档。
    # `docs/notes/` 是只留本地的随手笔记（ignore），不是项目文档。
    # 索引有两份：公开的 docs/README.md 与私有的 plans 目录下的 README（计划、报告、归档；发布时剥离，公开树里没有）。
    # 两份里的链接都解析成 docs 相对路径再比（私有那份在 plans/ 下，链接写法不同）。
    import posixpath
    import re
    readme = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    indexed = set()
    for idx in ("README.md", "plans/README.md"):
        if (ROOT / "docs" / idx).is_file():
            base = posixpath.dirname(idx)
            for t in re.findall(r"\]\(([^)#\s]+)", (ROOT / "docs" / idx).read_text(encoding="utf-8")):
                indexed.add(posixpath.normpath(posixpath.join(base, t)))
    missing = [rel for p in sorted((ROOT / "docs").rglob("*.md"))
               if (rel := p.relative_to(ROOT / "docs").as_posix()) not in ("README.md", "plans/README.md")
               and not rel.startswith(("archive/", "notes/")) and rel not in indexed]
    check("**docs/ 下每篇文档都在索引里**（archive/ 除外）",
          not missing, "没索引：" + "、".join(missing))
    # 链接 / 锚点落得到、plan 开头有状态块：dev_tools/check_docs.py（连同 publish.py 从项目约定复制来，第二行是版本日期）
    import check_docs as CD
    probs = CD.check(ROOT, False, CD.DEFAULT_EXCLUDE, CD.DEFAULT_PLANS, None)
    check("**check_docs 0 个问题**（相对链接与锚点落得到、plans/*-plan.md 开头有状态块）", not probs, probs[:5])
    # 只禁**索引条目**（`| [archive/...]` 开头的行）；正文里提一句"过程见 archive/xxx"
    # 是应该的——归档不是藏起来。
    check("**归档的计划书不单独占一行索引**（现行契约看正式文档）",
          not [ln for idx in ("README.md", "plans/README.md") if (ROOT / "docs" / idx).is_file()
               for ln in (ROOT / "docs" / idx).read_text(encoding="utf-8").splitlines()
               if ln.startswith(("| [archive/", "| [../archive/"))])


def t_paths() -> None:
    """代码根 / 产物根：**worktree 解析回主 checkout**（照搬 finesub 的 paths.py）。

    这个项目里它是硬需求：`out/`、`tmp/`、素材、`explore 下各实验的 venv` 全是 ignore 的，
    linked worktree 里根本不存在——不解析回去，槽里就跑不了任何一条管线。
    """
    print("paths")
    from flowocr import paths

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        main, slot = d / "main", d / "main" / ".worktrees" / "s1"
        (main / ".git" / "worktrees" / "s1").mkdir(parents=True)
        slot.mkdir(parents=True)
        (slot / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 's1'}\n",
                                   encoding="utf-8")
        # 2026-09-21 起"是不是 checkout"要 .git + pyproject.toml 两样（flowocr.paths 文件头的三形态表）
        for r in (main, slot):
            (r / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
        check("有 .git + pyproject 才算 checkout（主 / 槽都算）",
              paths.is_checkout(main) and paths.is_checkout(slot))
        check("linked worktree 解析回主 checkout",
              paths.main_checkout(slot) == main, paths.main_checkout(slot))
        check("产物根跟着走", paths.data_root(slot) == main)
        check("认得出自己在槽里", paths.is_linked_worktree(slot))

        # 主 checkout 的 .git 是**目录**，不是文件
        (main / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        check("主 checkout 不会被当成槽", paths.main_checkout(main) is None)
        check("主 checkout 的产物根就是它自己", paths.data_root(main) == main)

        # **`gitdir:` 指向别处的仓库不算**——少了这道判据，随便一个 .git 文件
        # 都能把产物写到别人家去（finesub 的 `_main_worktree_root` 同款判据）
        odd = d / "odd"
        odd.mkdir()
        (odd / ".git").write_text("gitdir: /somewhere/else\n", encoding="utf-8")
        check("gitdir 不是 .git/worktrees/<slot> 形状就不认",
              paths.main_checkout(odd) is None)
        bare = d / "bare"
        bare.mkdir()
        check("没有 .git 也不炸", paths.main_checkout(bare) is None)

        # 第三形态：安装后运行（包在 site-packages 里，往上三层没有 checkout）→ 用户数据目录
        check("不是 checkout 就当安装态：产物根落到用户数据目录",
              not paths.is_checkout(bare) and paths.data_root(bare) == paths.user_data_root()
              and paths.user_data_root().name == "flowocr", paths.data_root(bare))
        # 只有 .git 没有 pyproject 也不算 checkout（site-packages 上一层碰巧在别的仓库里的情形）
        half = d / "half"
        (half / ".git").mkdir(parents=True)
        check("只有 .git 没有 pyproject 不算 checkout", not paths.is_checkout(half))
        # `FLOWOCR_DATA_ROOT` 三种形态下都能覆盖
        import os
        saved = os.environ.get("FLOWOCR_DATA_ROOT")
        os.environ["FLOWOCR_DATA_ROOT"] = str(d / "override")
        try:
            check("FLOWOCR_DATA_ROOT 在槽 / 主 / 安装态下都赢",
                  {paths.data_root(slot), paths.data_root(main), paths.data_root(bare)}
                  == {(d / "override").resolve()})
        finally:
            if saved is None:
                del os.environ["FLOWOCR_DATA_ROOT"]
            else:
                os.environ["FLOWOCR_DATA_ROOT"] = saved

    check("代码根是这份代码自己所在的 checkout",
          (paths.CODE_ROOT / "src" / "flowocr" / "paths.py").exists() and paths.is_checkout())
    # **实现只有一份**：迁移期间 tools/paths.py 是 shim；2026-09-22 nightly 调用方全部改成包 import 之后 shim 删光，
    # tools/ 里不许再出现已迁模块的同名文件（不然 `sys.path` 上 tools/ 在前，旧文件会盖住正式包）
    import flowocr.paths as fp
    migrated = [p.stem for pkg in ("extract", "analyze", "artifacts", "output") for p in (ROOT / "src" / "flowocr" / pkg).glob("*.py")
                if p.stem != "__init__"] + ["paths", "provenance"]
    leftovers = [n for n in migrated if (ROOT / "dev_tools" / f"{n}.py").exists() or (ROOT / "explore" / "paddleocr" / f"{n}.py").exists()]
    check("已迁模块在 tools/ 和 paddleocr 实验目录 里没有同名文件（shim 已删、也没被人加回来）", not leftovers, leftovers)
    check("data_root 只有 flowocr.paths 一份实现", paths.data_root is fp.data_root)

    # **驱动脚本里执行的工具必须走 `$CODE`**：`cd` 之后 cwd 是**产物根**，
    # 相对路径会去跑主 checkout 那一份——可能是另一版、甚至没有这个 CLI，
    # 于是"没跑完的产物"被判成已完成。（这条我自己踩过：收尾脚本把带 `echo`
    # 的那行整行还原了，`run_full_ocr.sh` 的复用判据就这么指回了旧文件。）
    import re

    bad_lines = []
    for sh in sorted((ROOT / "dev_tools").glob("*.sh")):
        for i, ln in enumerate(sh.read_text(encoding="utf-8").splitlines(), 1):
            if ln.lstrip().startswith("#"):
                continue
            if re.search(r'(^|[;&|(]|\$\()\s*(python|bash) dev_tools/', ln):
                bad_lines.append(f"{sh.name}:{i}")
    check("驱动脚本没有一处**执行** `python dev_tools/` / `bash dev_tools/`（必须 `$CODE`）",
          not bad_lines, "、".join(bad_lines))

    # **驱动里按 `$CODE` / `$CODE_W` 拼出来的路径必须真的存在**（2026-09-24 整理复审抓到的）：
    # `tools/` 改名 `dev_tools/` 时，`"$CODE"/tools/arm_check.py` 这种写法没被改写脚本认出来，
    # `bash -n` 也查不出——A/B 驱动在起跑前就退出，体检那几行则静默失败、驱动照样返回成功。
    # 内联 Python 里裸 import 正式包的模块（`import tracksio`）同理：09-22 shim 删光之后它一直失败，缓存判定每次都退回重建。
    shells = sorted((ROOT / "dev_tools").glob("*.sh")) + sorted((ROOT / "explore").rglob("*.sh"))
    pkg_mods = {p.stem for p in (ROOT / "src" / "flowocr").rglob("*.py")} - {"__init__"}
    tool_mods = {p.stem for p in (ROOT / "dev_tools").rglob("*.py")}
    missing_paths, bare_pkg = [], []
    for sh in shells:
        if ".venv" in sh.parts or "_cache" in sh.parts:
            continue
        for i, ln in enumerate(sh.read_text(encoding="utf-8").splitlines(), 1):
            if ln.lstrip().startswith("#"):
                continue
            for m in re.finditer(r'\$\{?CODE(?:_W)?\}?"?/([\w.\-/]+)', ln):
                rel = m.group(1).rstrip("/")
                if "$" not in rel and not rel.startswith(".venv/") and not (ROOT / rel).exists():   # .venv 只在本地
                    missing_paths.append(f"{sh.relative_to(ROOT).as_posix()}:{i} {rel}")
            m = re.match(r"\s*(?:import (\w+)|from (\w+) import)", ln)
            name = m and (m.group(1) or m.group(2))
            if name and name in pkg_mods and name not in tool_mods:
                bare_pkg.append(f"{sh.relative_to(ROOT).as_posix()}:{i} {name}")
    check("**驱动里 `$CODE` / `$CODE_W` 拼出的路径都存在**（改目录名时 `bash -n` 查不出）",
          not missing_paths, missing_paths[:8])
    check("**驱动的内联 Python 不裸 import 正式包的模块**（要 `from flowocr.… import …`）",
          not bare_pkg, bare_pkg[:8])
    # 体检工具出错（不是报警，报警照样返回 0）要计进失败：原来路径错了体检静默失败、驱动照样报成功（owner 2026-09-24 定）
    unchecked = []
    for sh in sorted((ROOT / "dev_tools").glob("*.sh")):
        lines = sh.read_text(encoding="utf-8").splitlines()
        for i, ln in enumerate(lines):
            if ln.lstrip().startswith("#") or not re.search(r"(track_health|usage1_health)\.py", ln):
                continue
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if "||" not in ln and not (ln.rstrip().endswith("\\") and "||" in nxt):
                unchecked.append(f"{sh.name}:{i + 1}")
    check("**驱动里调体检工具的地方都接住了失败**（`|| … FAILED`）", not unchecked, unchecked)
    # 驱动的解释器和 PYTHONPATH 只从 `dev_tools/pyenv.sh` 来：它取 `pyrun.py --which` 挑的解释器（槽里没有 .venv 就用主 checkout 的），
    # 把 PYTHONPATH 钉到 `$CODE/src`——槽里的 .venv 是指回主 checkout 的 junction 时，editable 安装会导回主 checkout 的代码（2026-09-26 审计）。
    # 原来每个驱动各写死 `$CODE/.venv/Scripts/python.exe`，槽里没有 .venv 就 exit 2（复盘 2026-10-06-1 D5）。
    pyenv = (ROOT / "dev_tools" / "pyenv.sh").read_text(encoding="utf-8")
    check("pyenv.sh 的解释器取自 pyrun.py --which，PYTHONPATH 取它给的 code（= $CODE/src）",
          '"$CODE/dev_tools/pyrun.py" --which' in pyenv and "PY=$(sed -n 's/^interpreter  *//p'" in pyenv
          and "export PYTHONPATH=$(sed -n 's/^code  *//p'" in pyenv)
    drivers = [sh for sh in sorted((ROOT / "dev_tools").glob("*.sh")) if sh.name != "pyenv.sh"]
    code_lines = {sh.name: [ln for ln in sh.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("#")] for sh in drivers}
    unsourced = [n for n, lines in code_lines.items()
                 if any(re.search(r"\$\{?PY\b", ln) for ln in lines)
                 and not any(re.match(r'\s*(source|\.) "\$CODE/dev_tools/pyenv\.sh"', ln) for ln in lines)]
    check("用 `$PY` 的驱动都 source `$CODE/dev_tools/pyenv.sh`", not unsourced, unsourced)
    hardcoded = [f"{n}:{ln.strip()[:60]}" for n, lines in code_lines.items() for ln in lines
                 if re.search(r"\.venv[/\\](Scripts|bin)[/\\]python", ln) or re.match(r"\s*(export\s+)?PY=", ln)
                 or re.search(r"(^|[\s;&|(])(export\s+)?PYTHONPATH=", ln)]   # 行内的 `PYTHONPATH=… python` 也算
    check("驱动里不写死解释器路径、不自己设 PY / PYTHONPATH（一律交给 pyenv.sh）", not hardcoded, hardcoded[:8])
    # dev_tools 的 Python 工具起开发 venv 的子进程同理：从 pyrun 取（`from pyrun import interpreter, code_env`），不自己拼 .venv 里的路径。
    # docstring 里 `<某实验的 venv>/Scripts/python.exe` 那种用法示例不含 `.venv`，不算。
    venv_py = re.compile(r"""\.venv(["']\s*[/,]\s*["']|[/\\])(Scripts|bin)\b""")   # `.venv/Scripts`、`".venv" / "Scripts"`、`Path(".venv", "Scripts")`
    py_hardcoded = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "dev_tools").rglob("*.py"))
                    if p.name != "pyrun.py" and venv_py.search(p.read_text(encoding="utf-8"))]
    check("dev_tools 的 Python 工具不自己拼 .venv 里的解释器路径（只有 pyrun.py 挑）", not py_hardcoded, py_hardcoded)


def t_package() -> None:
    """正式包（project-structure 计划 §4）：`src/flowocr/` + `pyproject.toml`，
    指纹 / git_head 只有 `flowocr.provenance` 这一份实现。"""
    print("正式包")
    import flowocr
    import flowocr.provenance as P

    check("pyproject.toml 在、声明 src 布局",
          (ROOT / "pyproject.toml").is_file()
          and 'where = ["src"]' in (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    check("import flowocr 拿到的是 src/ 里这份（不是别处装的）",
          Path(flowocr.__file__).resolve().parent == (ROOT / "src" / "flowocr").resolve()
          and isinstance(flowocr.__version__, str))
    import re
    # 版本号只写在 pyproject.toml；CHANGELOG 最上面那个已发布的标题要是它，release workflow 发版时再核一遍 tag
    import tomllib
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    ver = project["version"]
    heads = [m.group(1) for m in re.finditer(r"^## (\S+?)(?=[ （]|$)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)]
    released = next((h for h in heads if h != "未发布"), None)
    check("CHANGELOG 最上面那个已发布的标题与 pyproject.toml 的 version 相同", released == ver, (released, ver))
    # 命令行入口指向的函数要真的在：拼错只在装好的用户敲命令时才发作。静态查（入口模块有的顶层拉推理库）
    import ast
    scripts = project["scripts"]
    broken = []
    for name, target in scripts.items():
        mod, _, fn = target.partition(":")
        parts = mod.split(".")
        rel = ROOT / "src" / Path(*parts)
        src = rel / "__init__.py" if (rel / "__init__.py").is_file() else rel.with_suffix(".py")   # 包优先，和 import 一样
        if not all(p.isidentifier() for p in parts) or not src.is_file() or fn not in {n.name for n in ast.parse(src.read_text(encoding="utf-8")).body
                                           if isinstance(n, ast.FunctionDef)}:
            broken.append(f"{name} = {target}")
    check(f"pyproject 的 {len(scripts)} 个命令行入口都指向模块里真有的顶层函数",
          len(scripts) > 10 and not broken, broken)
    # 只建有真代码的模块：空壳子包不许先摆上（§4）。没有 __init__ 的目录只许是 package-data 登记过、有文件的数据目录（随包的 `fonts/`）
    pkg_data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"].get("flowocr", [])
    data_dirs = {g.split("/")[0] for g in pkg_data if "/" in g}
    subdirs = [p for p in (ROOT / "src" / "flowocr").iterdir() if p.is_dir() and p.name != "__pycache__"]
    empties = [p.name for p in subdirs
               if not any(f.suffix == ".py" and f.name != "__init__.py" for f in p.rglob("*"))
               and not (p.name in data_dirs and not (p / "__init__.py").exists() and any(p.iterdir()))]
    check("src/flowocr 下没有空子包、空目录；没 __init__ 的只有 package-data 登记过、有文件的数据目录", not empties, empties)
    # 指纹的实现只有一份：build_tracks / ocr_args 的 code_fp 都转发到它
    from flowocr.analyze import build_tracks as bt
    from flowocr.extract import ocr_args
    bt_src = (ROOT / "src" / "flowocr" / "analyze" / "build_tracks.py").read_text(encoding="utf-8")
    oa_src = (ROOT / "src" / "flowocr" / "extract" / "ocr_args.py").read_text(encoding="utf-8")
    check("git_head / DIRTY_PATHS 只在 flowocr.provenance 里定义（build_tracks 只转发）",
          bt.git_head is P.git_head and bt.DIRTY_PATHS is P.DIRTY_PATHS
          and "def git_head" not in bt_src and "DIRTY_PATHS = " not in bt_src)
    sl_src = (ROOT / "src" / "flowocr" / "analyze" / "slot_learned.py").read_text(encoding="utf-8")
    check("code_fp 的 hash 只在 flowocr.provenance 里算（build_tracks / ocr_args / slot_learned.fingerprint 都不再自己 sha256）",
          "hashlib" not in bt_src.split("def code_fp")[1][:400] and "hashlib.sha256" not in oa_src
          and "hashlib" not in sl_src.split("def fingerprint")[1][:600])
    from flowocr.analyze import slot_learned as SL
    check("聚类路径的指纹 = provenance.code_fp(FP_FILES)，文件都在",
          all(SL.fingerprint(k) == P.code_fp(SL.FP_FILES[k]) for k in SL.FP_FILES)
          and all(P.file_of(f).is_file() for k in SL.FP_FILES for f in SL.FP_FILES[k]))
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "a").mkdir()
        (d / "b").mkdir()
        (d / "a" / "m.py").write_bytes(b"x = 1\n")
        (d / "b" / "m.py").write_bytes(b"x = 1\n")
        check("路径进指纹：同一份内容换了位置就是另一个指纹（搬目录 = 换代码）",
              P.code_fp(("a/m.py",), d) != P.code_fp(("b/m.py",), d)
              and P.code_fp(("a/m.py",), d) == P.code_fp(("a/m.py",), d))
        check("不在仓库里 git_head 回 '?'（安装态没有 HEAD 可记）", P.git_head(d) == "?")
    # 安装态没有 src/：表里的 src/ 路径按包自己的位置解析（源码态是同一个文件，指纹不变）——2026-09-22 安装态第一次跑就栽在这
    check("指纹表的 src/ 路径按包位置解析，tools/ 路径按 checkout 解析",
          P.file_of("src/flowocr/paths.py") == P.PACKAGE_ROOT.parent / "flowocr" / "paths.py"
          and P.file_of("src/flowocr/paths.py").resolve() == (ROOT / "src" / "flowocr" / "paths.py").resolve()
          and P.file_of("dev_tools/refine_boundaries.py") == P.CODE_ROOT / "dev_tools" / "refine_boundaries.py")
    check("所有指纹表现在只剩 src/ 路径（安装态才算得出指纹）",
          all(f.startswith("src/") for m in (bt, ocr_args, importlib.import_module("flowocr.analyze.gamescript"), importlib.import_module("flowocr.analyze.scriptmatch"),
                                            importlib.import_module("flowocr.analyze.refine_boundaries"))
              for f in m.CODE_FP_FILES))
    # obs 那张表的指纹也走同一份实现：表 + 实现给出的值必须一致
    check("ocr_args.code_fp() == provenance.code_fp(ocr_args.CODE_FP_FILES)",
          ocr_args.code_fp() == P.code_fp(ocr_args.CODE_FP_FILES))


def t_portable_paths() -> None:
    """产物 provenance 里的路径不带用户名（release-plan F8）：`portable` 记、`local` 读回。"""
    print("产物里的路径")
    from flowocr import paths as fp
    from flowocr.provenance import local, portable
    dr, home = fp.data_root(), Path.home()
    inside = dr / "out" / "x" / "x.jsonl"
    elsewhere = home / "Videos" / "clip.mp4"
    check("portable：数据根下记相对数据根、用户目录下记 ~/…、相对路径和参数值原样、None 原样",
          portable(str(inside)) == "out/x/x.jsonl" and portable(str(elsewhere)) == "~/Videos/clip.mp4"
          and portable("out/x.jsonl") == "out/x.jsonl" and portable("0") == "0" and portable(None) is None,
          f"{portable(str(inside))} / {portable(str(elsewhere))}")
    check("local：~ 展开、当前目录没有的相对路径按数据根拼、空串原样（让'找不到 obs'报在原处）",
          local("~/Videos/clip.mp4") == elsewhere and local("out/nope-xyz/x.jsonl") == dr / "out/nope-xyz/x.jsonl"
          and str(local("")) == ".")


def t_runtime_backend() -> None:
    """推理后端装对了没有（2026-10-02，drop-paddle 计划第 7 步）：装成包时 `[nvidia]` / `[cpu]` 的互斥进不了元数据，
    `ffcheck.require_runtime` 起跑时查——一个都没有、两个都在都退出并说怎么修；非 Windows 只打一行说明、照跑（owner 2026-10-02）。"""
    print("推理后端检查")
    import contextlib
    import io
    import importlib.metadata as md
    from unittest import mock

    from flowocr.extract import ffcheck

    def run(installed, plat="win32"):
        def version(d):
            if d in installed:
                return "1.29.0"
            raise md.PackageNotFoundError(d)
        out = io.StringIO()
        with mock.patch.object(ffcheck.importlib.metadata, "version", version), \
             mock.patch.object(ffcheck.sys, "platform", plat), contextlib.redirect_stdout(out), \
             mock.patch.object(ffcheck.platform, "system", lambda: {"win32": "Windows", "linux": "Linux"}.get(plat, "Darwin")):
            # platform.system 也要换：假的 sys.platform 下真去算，`platform` 会把错的系统信息缓存下来（onnxruntime 随后 import 时读到就挂）
            try:
                ffcheck.require_runtime()
                return "ok", out.getvalue()
            except SystemExit as exc:
                return str(exc), out.getvalue()

    none, _ = run(())
    both, _ = run(("onnxruntime", "onnxruntime-gpu"))
    gpu, _ = run(("onnxruntime-gpu",))
    cpu, _ = run(("onnxruntime",))
    linux, warn = run(("onnxruntime",), "linux")
    check("没装 onnxruntime -> 退出并说选哪个 extra；两个都装 -> 退出并说只留一个；只装一个 -> 照跑",
          "flowocr[nvidia]" in none and "flowocr[cpu]" in none and "只留一个" in both and gpu == cpu == "ok", (none, both, gpu, cpu))
    with mock.patch.object(ffcheck, "_apple_silicon", lambda: True), mock.patch.object(ffcheck.platform, "machine", lambda: "arm64"), \
         mock.patch.object(ffcheck, "_macho_arch", lambda p: "arm64"):
        mac, mwarn = run(("onnxruntime",), "darwin")
    bsd, bwarn = run(("onnxruntime",), "freebsd")
    check("非 Windows：照跑（不报错）；Linux 说只在 WSL2 上验证过，原生 arm64 的 Apple silicon 不打警告，别的系统说没验证过",
          linux == mac == bsd == "ok" and "WSL2" in warn and "⚠" not in warn and mwarn == "" and "⚠" in bwarn and "没验证过" not in warn,
          (linux, warn, mac, mwarn, bsd, bwarn))
    W = ffcheck.mac_warnings
    check("macOS 的警告：Intel Mac 说不支持；Apple silicon 上 Rosetta 下的 Python、x86_64 的 ffmpeg 各警告一条；认不出 ffmpeg 架构时不报",
          len(W(False, "x86_64", "x86_64")) == 1 and "Intel" in W(False, "x86_64", None)[0]
          and len(W(True, "x86_64", "x86_64")) == 2 and W(True, "arm64", None) == W(True, "arm64", "arm64") == []
          and "ffmpeg" in W(True, "arm64", "x86_64")[0])
    import shutil as _sh
    ff = _sh.which("ffmpeg")
    check("Mach-O 文件头认架构：本机 ffmpeg 认得出或返回 None，非 Mach-O 文件返回 None",
          ffcheck._macho_arch(__file__) is None and ffcheck._macho_arch(None) is None
          and (ff is None or ffcheck._macho_arch(ff) in ("arm64", "x86_64", None)))
    lines = {"ffmpeg version 6.1.1-3ubuntu5 Copyright": True, "ffmpeg version n7.1.2-1-gabc Copyright": True,
             "ffmpeg version 8.0.1-full_build-www.gyan.dev Copyright": False, "ffmpeg version n8.1.3-18-g46d899d7a0": False,
             "ffmpeg version N-121234-g5a1b2c3 Copyright": False, "ffmpeg version 2025-10-01-git-0123abcd": False, "": False}
    got = {ln: bool(ffcheck.version_warning(ln)) for ln in lines}
    check("ffmpeg 低于 8 只警告（owner 2026-10-17）：6.1 / 7.x 警告；8.x、读不出版本号的快照构建不警告",
          got == lines and "6.1.1-3ubuntu5" in ffcheck.version_warning("ffmpeg version 6.1.1-3ubuntu5 Copyright"), got)


def t_models_offline_pack() -> None:
    """模型离线包（2026-10-02，drop-paddle 计划第 7 步）：`flowocr-models install` 只认表里的模型文件、逐个核 sha256，
    对不上 / 不认识的文件都不写；`LICENSES/` 一并装进模型根。"""
    print("模型离线包")
    import os
    import zipfile
    from unittest import mock

    from flowocr import models as M

    det = M.MODELS["det"]
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        with mock.patch.dict(os.environ, {"FLOWOCR_MODELS": str(td / "models")}):
            def mk(name, entries):
                z = td / name
                with zipfile.ZipFile(z, "w") as f:
                    for k, v in entries.items():
                        f.writestr(k, v)
                return z

            def err(z):
                try:
                    M.install(z)
                    return ""
                except SystemExit as exc:
                    return str(exc)

            bad_sha = err(mk("a.zip", {f"{det.dir.name}/inference.yml": b"not the real yml"}))
            unknown = err(mk("b.zip", {"evil/../x.onnx": b"x"}))
            escapes = [err(mk(f"e{i}.zip", {n: b"x"})) for i, n in
                       enumerate(("LICENSES/../x", "LICENSES/..\\..\\x", "LICENSES/a/b", "LICENSES/C:x"))]
            ok = M.install(mk("c.zip", {"LICENSES/NOTICE.md": b"n"}))
            check("离线包：LICENSES 下穿出模型根 / 带子目录 / 带盘符的名字都拒绝，模型根外什么都没写",
                  all("不认识的文件" in e for e in escapes) and not (td / "x").exists() and not (td / "models" / "x").exists(),
                  escapes)
            check("离线包：sha256 对不上的模型文件不写、不认识的文件拒绝、LICENSES 装进模型根",
                  "sha256 对不上" in bad_sha and not (det.dir / "inference.yml").exists()
                  and "不认识的文件" in unknown and len(ok) == 1 and (td / "models" / "LICENSES" / "NOTICE.md").is_file(),
                  (bad_sha, unknown, ok))


def t_trt_libs() -> None:
    """TensorRT 后端的库（TRT 后端计划第 3 步，`flowocr.trt`）：按算力挑成员、范围读 wheel、sha256 对不上不留文件、
    `remove` 只删自己那两个子目录、引擎缓存名跟着精度 / profile 变。全离线（造一个小 zip 冒充 wheel）。
    没有 TensorRT 的平台（macOS）`MEMBERS` 是空表、成员名按 Windows 算：借 Windows 的表测同一套逻辑。"""
    from unittest import mock

    from flowocr import trt as T
    with mock.patch.object(T, "MEMBERS", T.MEMBERS if T.PLATFORM in T.WHEELS else T.MEMBERS_BY["win32"]):
        _trt_libs()


def _trt_libs() -> None:
    print("TensorRT 库")
    import hashlib
    import io
    import os
    import zipfile
    from unittest import mock

    import re
    import time

    from flowocr import trt as T
    from flowocr.extract import trt_engine as E

    res = lambda arch: T.LIB + T._RES_NAME.format(arch)
    check("建引擎资源按算力挑：有专属文件的取专属，8.7 / 12.1 这类取 PTX，低于 7.5 直接拒绝",
          T.resource_for((12, 0)) == res("sm120") and T.resource_for((8, 6)) == res("sm86")
          and T.resource_for((8, 7)) == res("ptx") and T.resource_for((12, 1)) == res("ptx")
          and raises(lambda: T.resource_for((6, 1)), RuntimeError)
          and set(T.members_for((12, 0))) == {*T.COMMON, T.resource_for((12, 0)), T.LICENSE}
          and res("ptx") in T.members_for((12, 0), ptx=True)
          and all(m in T.MEMBERS for m in T.members_for((8, 9), ptx=True)))
    tables = {plat: {T.LICENSE, *(T.LIB + lib.format(n) for n in ("nvinfer", "nvinfer_plugin", "nvonnxparser")),
                     *(T.LIB + rn.format(a) for a in (*T.ARCHS.values(), "ptx"))} for plat, (lib, rn) in T.NAMES.items()}
    check("每个平台（Windows、Linux）都钉了 wheel 和全部成员（三个库、各算力和 PTX 的建引擎资源、许可证），sha256 是 64 位十六进制",
          set(T.WHEELS) == set(T.NAMES) == set(T.MEMBERS_BY) and all(set(T.MEMBERS_BY[p]) == tables[p] for p in tables)
          and all(re.fullmatch(r"[0-9a-f]{64}", h) and n > 0 for ms in T.MEMBERS_BY.values() for h, n in ms.values()),
          {p: sorted(set(T.MEMBERS_BY[p]) ^ tables[p]) for p in tables})
    # 造一个"wheel"：两个成员，一个 sha256 钉对、一个钉错
    good, bad = b"g" * 300_000, b"b" * 1000
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(T.LIB + "good.dll", good)
        z.writestr(T.LIB + "bad.dll", bad)
    data = buf.getvalue()
    calls = []

    def fetch(a, b):
        calls.append((a, b))
        return data[a:b + 1]
    rf = T.RangeFile(fetch, len(data), chunk=64 << 10)
    members = {T.LIB + "good.dll": (hashlib.sha256(good).hexdigest(), len(good)), T.LIB + "bad.dll": ("0" * 64, len(bad))}
    with tempfile.TemporaryDirectory() as td, mock.patch.dict(T.MEMBERS, members), \
            mock.patch.dict(os.environ, {"FLOWOCR_TRT": str(Path(td) / "trtroot")}):
        T.lib_dir().mkdir(parents=True)
        with zipfile.ZipFile(rf) as zf:
            T.extract(zf, T.LIB + "good.dll", T.lib_dir(), log=lambda *_: None)
            bad_err = ""
            try:
                T.extract(zf, T.LIB + "bad.dll", T.lib_dir(), log=lambda *_: None)
            except RuntimeError as exc:
                bad_err = str(exc)
        check("范围读 wheel：标准库 zipfile 经 RangeFile 读成员，按块缓存（请求数远少于读次数）；sha256 对上才落盘",
              (T.lib_dir() / "good.dll").read_bytes() == good and T.have(T.LIB + "good.dll", deep=True)
              and 0 < rf.requests <= len(data) // (64 << 10) + 4, rf.requests)
        check("sha256 对不上：报错、不留成品也不留 .part",
              "sha256" in bad_err and not (T.lib_dir() / "bad.dll").exists() and not list(T.lib_dir().glob("*.part")), bad_err)
        keep = Path(td) / "trtroot" / "other.txt"
        keep.write_text("x")
        (T.engine_dir()).mkdir(parents=True)
        (T.engine_dir() / "a.engine").write_bytes(b"e")
        oldv = Path(td) / "trtroot" / "10.0.0.1" / "engines"
        oldv.mkdir(parents=True)
        (oldv / "x.ref.npz").write_bytes(b"r")
        foreign = Path(td) / "trtroot" / "proj" / "lib"            # 名字不是版本号
        foreign.mkdir(parents=True)
        (foreign / "a.dll").write_bytes(b"x")
        mixed = Path(td) / "trtroot" / "9.9" / "lib"                # 名字像版本号，但 lib/ 里有不认识的文件
        mixed.mkdir(parents=True)
        (mixed / "nvinfer_9.dll").write_bytes(b"x")
        (mixed / "mine.txt").write_bytes(b"x")
        for ms in T.MEMBERS_BY.values():                  # 两个平台的库名 remove 都认得（.dll / .so.10 / .so.10.16.1）
            for m in list(ms)[1:3]:
                (T.lib_dir() / Path(m).name).write_bytes(b"x")
        T.remove(log=lambda *_: None)
        check("remove 删各版本目录下的 lib/ 和 engines/（含旧版本，版本目录空了顺带删），trt 根下别的东西不碰；"
              "名字不是版本号的目录、里面有不认识文件的 lib/ 都不删（FLOWOCR_TRT 指错时）",
              not T.root().exists() and not oldv.parent.exists() and keep.is_file()
              and (foreign / "a.dll").is_file() and (mixed / "mine.txt").is_file() and (mixed / "nvinfer_9.dll").is_file())
    check("RangeFile 边界：一次读跨过缓冲尾、seek 到文件尾之后读到空、服务器回少了抛 OSError",
          (lambda f: (f.seek(60_000), f.read(10_000))[1] == data[60_000:70_000] and (f.seek(0, io.SEEK_END), f.read(5))[1] == b"")
          (T.RangeFile(fetch, len(data), chunk=64 << 10))
          and raises(lambda: T.RangeFile(lambda a, b: b"x", len(data), chunk=1 << 10).read(100), OSError))
    with tempfile.TemporaryDirectory() as td:
        m = Path(td) / "m.onnx"
        m.write_bytes(b"model")
        cp = lambda prec="fp32", cap=(12, 0): E.cache_prefix("rec", m, prec, cap, T.TRT_VERSION)
        p32, p16 = cp(), cp("fp16")
        with mock.patch.dict(E.PROFILES, {"rec": ("x:1x3x48x320", "x:4x3x48x320", "x:8x3x48x3200")}):
            p_prof = cp()
        with mock.patch.dict(E.WORKSPACE, {"rec": 2 << 30}):
            p_ws = cp()
        m.write_bytes(b"model2")
        p_w = cp()
        check("引擎缓存名：精度、profile、workspace（会改引擎的 EP 选项都进）、模型内容（换权重不换结构也算）、算力任一变了名字就变；只用字母数字下划线",
              len({p32, p16, p_prof, p_ws, p_w, cp(cap=(8, 6))}) == 6 and all(c.isalnum() or c == "_" for c in p32), (p32, p16))
        # 建引擎：假的 make 往临时目录写 .profile 和 .engine
        eng = Path(td) / "engines"
        moved = []
        real_replace = os.replace

        def spy_replace(a, b):
            moved.append(Path(b).suffix)
            real_replace(a, b)

        class FakeSess:
            def __init__(self, bad=False):
                self.bad = bad

            def get_inputs(self):
                return [type("I", (), {"name": "x"})()]

            def run(self, _o, feed):
                import numpy as np
                x = feed["x"]
                return [np.full(x.shape[:1], np.nan if self.bad else 0.0, np.float32)]

        def fake_make(bad=False, fail=False):
            def make(kind, model, prec, prefix, cache, device):
                if fail:
                    raise ValueError("no implementation")
                (cache / f"{prefix}_x.profile").write_bytes(b"p")
                (cache / f"{prefix}_x.engine").write_bytes(b"e")
                return FakeSess(bad)
            return make
        quiet = lambda *_: None
        with mock.patch.object(os, "replace", spy_replace):
            pre = E.build("rec", m, "fp32", eng, (12, 0), T.TRT_VERSION, log=quiet, make=fake_make())
        again = E.build("rec", m, "fp32", eng, (12, 0), T.TRT_VERSION, log=quiet, make=fake_make(fail=True))
        check("build：.profile 先进 engines/、.engine 最后放；临时目录清掉；缓存在了就不再建（第二次给个会失败的 make 也照样返回）",
              moved == [".profile", ".engine"] and E.engine_ready(eng, pre) and again == pre
              and not list(eng.glob(".build-*")), moved)
        # 长度要和上一版不同：哈希按（路径, 大小, mtime）记在进程里，Linux 的 mtime 刻度粗，等长的两次改写会撞上同一个 mtime
        m.write_bytes(b"model-3")
        smoke_err = build_err = None
        try:
            E.build("rec", m, "fp32", eng, (12, 0), T.TRT_VERSION, log=quiet, make=fake_make(bad=True))
        except E.BuildError as e:
            smoke_err = "BuildError"
        except RuntimeError as e:
            smoke_err = str(e)
        try:
            E.build("rec", m, "fp32", eng, (12, 0), T.TRT_VERSION, log=quiet, make=fake_make(fail=True))
        except E.BuildError as e:
            build_err = str(e)
        check("build：冒烟出 NaN 抛普通错（不是 BuildError）、建 session 失败才是 BuildError；两种都不在 engines/ 里留引擎文件、留临时目录",
              smoke_err not in (None, "BuildError") and "NaN" in smoke_err and build_err and "no implementation" in build_err
              and len(list(eng.glob("*.engine"))) == 1 and not list(eng.glob(".build-*")),
              (smoke_err, build_err))
        # 锁：操作系统的文件锁。拿着的时候别人等到超时（锁着多久、拿着的一方在不在跑 Python 都一样）；
        # 拿着锁的进程被硬杀，系统放锁，别人马上拿到；锁文件是旧的、空的都不影响
        lk = eng / "x.lock"
        lk.write_bytes(b"")
        old = time.time() - 3600
        os.utime(lk, (old, old))
        with E.Lock(lk, timeout=5, poll=0.05):
            t0 = time.monotonic()
            timed_out = raises(lambda: E.Lock(lk, timeout=0.5, poll=0.05).__enter__(), TimeoutError)
            waited = time.monotonic() - t0
        with E.Lock(lk, timeout=1, poll=0.05):
            again = True
        holder = subprocess.Popen([sys.executable, "-c",
                                   "import importlib.util, sys, time\n"
                                   "s = importlib.util.spec_from_file_location('te', sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                                   "m.Lock(__import__('pathlib').Path(sys.argv[2])).__enter__(); print('held', flush=True); time.sleep(60)",
                                   E.__file__, str(lk)], stdout=subprocess.PIPE, text=True)
        try:
            held = holder.stdout.readline().strip() == "held"
            busy = raises(lambda: E.Lock(lk, timeout=0.3, poll=0.05).__enter__(), TimeoutError)
        finally:
            holder.kill()
            holder.wait()
        t0 = time.monotonic()
        with E.Lock(lk, timeout=5, poll=0.05):
            freed = time.monotonic() - t0 < 2
        check("建引擎锁：拿着时别人（同进程另一个句柄、别的进程）等到超时；放了再拿得到；拿着锁的进程被硬杀后系统放锁、马上拿得到；旧的空锁文件不碍事",
              timed_out and waited >= 0.45 and again and held and busy and freed, (timed_out, waited, held, busy, freed))
        lk.unlink()
    # install：只有 BuildError 且可能是缺资源时才补取 PTX
    log = []

    def run_install(cap, err):
        got = []
        calls = {"n": 0}

        def build():
            calls["n"] += 1
            if calls["n"] == 1 and err:
                raise err
        T.install(cap, ["fp32"], None, build=build, fetch=lambda ms: got.append(list(ms)) or [], log=log.append)
        return got, calls["n"]
    g1, n1 = run_install((12, 0), E.BuildError("rec fp32 引擎建不出来：x"))
    g2 = raises(lambda: run_install((12, 1), E.BuildError("x")), E.BuildError)
    g3 = raises(lambda: run_install((12, 0), E.BuildError("CUDA out of memory")), E.BuildError)
    g4 = raises(lambda: run_install((12, 0), RuntimeError("smoke NaN")), RuntimeError)
    check("install：建引擎失败（BuildError）才补取 PTX 再建一次；本机本来就用 PTX、显存不够、冒烟失败都直接抛",
          len(g1) == 2 and T.LIB + T._RES_NAME.format("ptx") in g1[1] and n1 == 2 and g2 and g3 and g4, g1)
    lo, opt, hi = E.PROFILES["rec"]
    check("rec 只一个 profile（ORT 1.29 的 TRT EP 只用第一个），上限盖住宽 3200、批 16",
          "," not in lo + opt + hi and E.profile_shapes(hi) == [(16, 3, 48, 3200)]
          and E.profile_shapes(E.PROFILES["det"][2]) == [(4, 3, 960, 960)])
    src = (ROOT / "src/flowocr/extract/trt_engine.py").read_text(encoding="utf-8")
    check("trt_engine 不 import flowocr（推理服务可能跑在别的解释器里、按文件路径载入它）",
          not re.search(r"^\s*(import flowocr|from flowocr)", src, re.M))


def t_priority() -> None:
    """`flowocr.priority`：只降默认优先级；`lower()` 之后起的子进程继承，`child_kwargs()` 只降那一个子进程、本进程不动
    （阶段 1 的 CPU 路径靠前者把 ORT 服务和 ffmpeg 一起降，阶段 5 喂 GPU 时靠后者只降搜质量值的纯 CPU 子进程）。
    在子进程里试，不动跑守卫的这个进程；守卫本身以非默认优先级跑（`hw prio low` 起的）时只核"什么都不动"。"""
    import psutil
    from flowocr.paths import child_env
    print("priority")
    probe = ("import subprocess, sys, psutil; from flowocr import priority; p = psutil.Process(); "
             "kid = lambda **k: subprocess.run([sys.executable, '-c', 'import psutil; print(int(psutil.Process().nice()))'], "
             "capture_output=True, text=True, **k).stdout.strip(); "
             "start = int(p.nice()); one = kid(**priority.child_kwargs()); still = int(p.nice()); "
             "first = priority.lower(); mine = int(p.nice()); second = priority.lower(); empty = priority.child_kwargs() == {}; "
             "print(start, one, still, first, mine, second, empty, kid())")
    # Windows 上探针显式以 Normal 起：守卫默认降了优先级（conftest），不这样就只剩"什么都不动"那一支可测；POSIX 上调不回去，照继承
    up = {"creationflags": subprocess.NORMAL_PRIORITY_CLASS} if sys.platform == "win32" else {}
    r = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, env=child_env(), **up)
    got = r.stdout.split()
    normal, low = (str(int(psutil.NORMAL_PRIORITY_CLASS)), str(int(psutil.BELOW_NORMAL_PRIORITY_CLASS))) if sys.platform == "win32" else ("0", "10")
    if got and got[0] != normal:                    # 守卫自己被降过：探针继承了，两种降法都该什么都不动
        s0 = got[0]
        check("非默认优先级时什么都不动：child_kwargs 给空、lower 返回 False、子进程跟着本进程",
              got == [s0, s0, s0, "False", s0, "False", "True", s0], f"{got} {r.stderr[-300:]}")
        return
    check("child_kwargs 只降那个子进程；lower 降一次、已经降过不再动、之后子进程继承、child_kwargs 给空",
          got == [normal, low, normal, "True", low, "False", "True", low], f"{got} {r.stderr[-300:]}")
