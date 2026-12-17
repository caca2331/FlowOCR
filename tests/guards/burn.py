"""阶段 5（烧进视频）的守卫。"""
from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from guards._common import *  # noqa: F401,F403


def t_burn_encode() -> None:
    """编码器按先后挑、质量值什么时候搜、输出名。"""
    print("阶段 5：编码器与质量值")
    from flowocr.burn import encode as E, pipeline as P
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=8", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", str(Path(td) / "v.mp4")], check=True)
        here = os.getcwd()
        os.chdir(td)
        try:
            with E.Prober("v.mp4", 0, 8, "libx264", (160, 90), Fraction(10)) as pr:
                got = (len(pr.starts), all(f > 0 for f in pr.frames))
        finally:
            os.chdir(here)
    check("质量值搜索的抽样认相对路径的视频（抽样在临时目录里跑）", got == (4, True), got)

    def only(*ok):
        return lambda n: n in ok
    with patch.object(E, "usable", only("h264_nvenc", "libx264", "hevc_amf")):
        check("auto 按先后挑第一个能用的：H.265 硬件优先于 H.264 硬件", E.resolve("auto") == "hevc_amf")
    with patch.object(E, "usable", only("h264_qsv", "libx264")):
        check("没有 H.265 硬件就挑 H.264 硬件", E.resolve("auto") == "h264_qsv")
    with patch.object(E, "usable", only("libx264", "libx265")):
        check("都没有硬件就挑 libx264（libx265 太慢、不进自动选择）", E.resolve("auto") == "libx264")
        check("指定的编码器：不认识、压不了的当场报错，能用的照用",
              raises(lambda: E.resolve("vp9"), ValueError) and raises(lambda: E.resolve("hevc_nvenc"), ValueError)
              and E.resolve("libx265") == "libx265")
    with patch.object(E, "usable", only("hevc_nvenc", "libx264", "libx265")):
        check("--device cpu：auto 只挑软件编码器（libx264），指定硬件编码器报错、libx265 照用",
              E.resolve("auto", "cpu") == "libx264" and raises(lambda: E.resolve("hevc_nvenc", "cpu"), ValueError)
              and E.resolve("libx265", "cpu") == "libx265")
    with patch.object(E, "usable", only()):
        check("一个能用的编码器都没有：报带说明的 ValueError（不是光秃秃的 StopIteration）", raises(lambda: E.resolve("auto"), ValueError))
    with patch.object(E, "usable", only("hevc_videotoolbox", "h264_videotoolbox", "libx264")):
        check("VideoToolbox（Apple silicon）不进自动选择：auto 挑 libx264，指定了照用，--device cpu 时指定报错",
              E.resolve("auto") == "libx264" and E.resolve("auto", "cpu") == "libx264"
              and E.resolve("hevc_videotoolbox") == "hevc_videotoolbox" and E.resolve("h264_videotoolbox") == "h264_videotoolbox"
              and raises(lambda: E.resolve("h264_videotoolbox", "cpu"), ValueError))
    check("自动选择的先后：H.265 硬件（NVENC、QSV、AMF）→ H.264 硬件（同）→ libx264",
          E.AUTO == ("hevc_nvenc", "hevc_qsv", "hevc_amf", "h264_nvenc", "h264_qsv", "h264_amf", "libx264"), E.AUTO)
    vt = E.venc("hevc_videotoolbox", 70)
    check("VideoToolbox 的参数：-q:v 带质量值、显式 -allow_sw 0（不悄悄换软件编码）、H.265 标 hvc1；只有它们标着质量越大画质越高",
          vt == ["-c:v", "hevc_videotoolbox", "-q:v", "70", "-allow_sw", "0", "-tag:v", "hvc1"]
          and E.venc("h264_videotoolbox", 70) == ["-c:v", "h264_videotoolbox", "-q:v", "70", "-allow_sw", "0"]
          and {n for n, e in E.ENCODERS.items() if e.get("up")} == {"hevc_videotoolbox", "h264_videotoolbox"}, vt)

    def searched(enc, score, target=95.0):
        """搜索换成假的打分（分数只随 q 变），看选中的值和试过的值。"""
        pr = object.__new__(E.Prober)
        pr.encoder, pr.cache, pr.extract_s = enc, {}, 0.0
        with patch.object(E.Prober, "probe", lambda self, q: self.cache.setdefault(q, {"q": q, "vmaf": score(q), "kbps": 1, "s": 0.0})):
            return pr.search(target)
    down = searched("hevc_nvenc", lambda q: 101 - 0.25 * q)                  # 达标 ⇔ q ≤ 24
    up = searched("hevc_videotoolbox", lambda q: 70 + 0.4 * q)              # 达标 ⇔ q ≥ 63（62.5 往上取整）
    check("质量值搜索按编码器的方向找文件最小的达标值：NVENC 的 cq 往大找（试的顺序同原来），VideoToolbox 的 -q:v 往小找",
          (down["q"], down["met"], down["tried"]) == (24, True, [26, 18, 24, 25]) and (up["q"], up["met"]) == (63, True)
          and up["vmaf"] >= 95 > 70 + 0.4 * 62, (down, up))
    never, always = searched("hevc_videotoolbox", lambda q: 50.0), searched("hevc_videotoolbox", lambda q: 99.0)
    never_nv = searched("hevc_nvenc", lambda q: 50.0)
    check("达不到目标就取画质最高的一端（VideoToolbox 是上限、NVENC 是下限，met 为假）；怎么都达标就取最省体积的一端",
          (never["q"], never["met"], always["q"], never_nv["q"], never_nv["met"])
          == (E.ENCODERS["hevc_videotoolbox"]["range"][1], False, E.ENCODERS["hevc_videotoolbox"]["range"][0],
              E.ENCODERS["hevc_nvenc"]["range"][0], False), (never, always, never_nv))

    class R:
        def __init__(self, avg, nom):
            self.stdout = '{"streams": [{"avg_frame_rate": "%s", "r_frame_rate": "%s"}]}' % (avg, nom)
    fps = lambda avg, nom: (patch.object(E.subprocess, "run", lambda *a, **k: R(avg, nom)), lambda: E.src_fps("v"))  # noqa: E731
    got = []
    for avg, nom in (("1630078001/27167966", "60/1"), ("24000/1001", "24000/1001"), ("45/1", "60/1"), ("60000/1001", "60/1"), ("0/0", "30/1")):
        ctx, f = fps(avg, nom)
        with ctx:
            got.append(f())
    check("源帧率：平均和标称相差不到 0.01% 取标称的（录像的 59.9998 -> 60），59.94 对 60 和真可变帧率取平均的，只记一个就用那个",
          got == [60, Fraction(24000, 1001), 45, Fraction(60000, 1001), 30], got)
    check("默认质量值按同一画质保守取：NVENC 26、libx264 14、VideoToolbox 72；目标 VMAF 95、不短于 30 分钟才默认搜",
          E.ENCODERS["hevc_nvenc"]["q"] == E.ENCODERS["h264_nvenc"]["q"] == 26 and E.ENCODERS["libx264"]["q"] == 14
          and E.TARGET == 95 and E.AUTO_MIN_S == 1800
          and E.ENCODERS["hevc_videotoolbox"]["q"] == E.ENCODERS["h264_videotoolbox"]["q"] == 72)
    check("抽样段数：每分钟一段，4–10 段", [E.n_samples(x) for x in (30, 299, 301, 3600)] == [4, 5, 6, 10])

    calls = []

    def plan(dur, quality, start=None, end=None, vmaf=True):
        calls.clear()
        with patch.object(P, "video_of", lambda a, v: "v.mp4"), patch.object(P.timeaxis, "duration", lambda v: dur), \
                patch.object(E, "src_size", lambda v: (1920, 1080)), patch.object(E, "src_fps", lambda v: Fraction(60)), \
                patch.object(E, "resolve", lambda c, d: "hevc_nvenc"), patch.object(E, "has_vmaf", lambda: vmaf), \
                patch.object(E, "search", lambda *a: calls.append(a) or {"q": 31}):
            return P.plan(Path("x.ass"), None, None, False, start, end, None, None, "auto", quality, 95.0)
    j = plan(1799, None)
    check("不给质量值、不到 30 分钟：用编码器的默认值，不搜", j.quality == 26 and not calls and j.probe is None)
    j = plan(7200, None, 0, 1800)
    check("不给质量值、范围不短于 30 分钟：搜（按输出的尺寸、源帧率）", j.quality == 31 and calls and calls[0][5:] == ((1920, 1080), Fraction(60)))
    j = plan(7200, None, 100, 200)
    check("长视频只烧其中一段：按这一段的长短定搜不搜", j.quality == 26 and not calls)
    check("--quality auto 不管长短都搜，给数就用这个数", plan(60, "auto").quality == 31 and plan(7200, "20").quality == 20 and not calls)
    j = plan(7200, None, vmaf=False)
    check("ffmpeg 没带 libvmaf：长视频退回默认值并提示，--quality auto 报错",
          j.quality == 26 and not calls and j.notes and raises(lambda: plan(60, "auto", vmaf=False), ValueError))
    check("范围不对（终点不在起点之后、读不出时长）报错", raises(lambda: plan(60, None, 30, 10), ValueError)
          and raises(lambda: plan(float("inf"), None), ValueError))
    check("输出名：x.ass -> x.burn.mp4（产物在视频旁、tag 同视频名时不撞源视频），inpainting 是 x.inpaint.mp4，和 ASS 放在一起",
          P.default_out(Path("d/x.ass"), False) == Path("d/x.burn.mp4") and P.default_out(Path("d/x.ass"), True) == Path("d/x.inpaint.mp4"))


def t_burn_plate() -> None:
    """底板路线端到端：小视频 + 一行字，烧出来的尺寸、帧率、音轨；失败不留文件。"""
    print("阶段 5：底板路线")
    from flowocr.burn import pipeline as P
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)

        def src(name, audio, lavfi="testsrc2=s=320x180:r=30:d=2"):
            a = {"aac": ["-f", "lavfi", "-i", "sine=f=440:d=2", "-c:a", "aac"],
                 "vorbis": ["-f", "lavfi", "-i", "sine=f=440:d=2", "-c:a", "libvorbis"], None: []}[audio]
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", lavfi, *a,
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(d / name)], check=True)
            return str(d / name)
        ass = d / "x.ass"
        ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n\n[V4+ Styles]\n"
                       "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
                       "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
                       "MarginR, MarginV, Encoding\nStyle: B,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,"
                       "0,0,1,2,0,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
                       "Effect, Text\nDialogue: 0,0:00:00.50,0:00:01.50,B,,0,0,0,,x\n", encoding="utf-8")

        def probe(p):
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,avg_frame_rate",
                                "-of", "csv=p=0", str(p)], capture_output=True, text=True, check=True)
            return sorted(r.stdout.split())

        def burn(video, **kw):
            o = {"start": None, "end": None, "size": None, "fps": None, "quality": None, **kw}
            job = P.plan(ass, video, d / "o.mp4", False, o["start"], o["end"], o["size"], o["fps"], "libx264", o["quality"], 95.0)
            return P.burn_plate(job), job
        out, job = burn(src("a.mp4", "aac"))
        check("按源尺寸、帧率出，音轨照拷", probe(out) == ["aac,audio,0/0", "h264,video,320,180,30/1"] and not job.notes, probe(out))
        out, job = burn(src("n.mp4", None), size=(160, 90), fps=Fraction(15), start=0.5, end=1.5)
        check("没有音轨就不带；尺寸、帧率可以覆盖；只烧一段", probe(out) == ["h264,video,160,90,15/1"]
              and abs(float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                                           capture_output=True, text=True).stdout) - 1.0) < 0.1, probe(out))
        out, job = burn(src("v.mkv", "vorbis"))
        check("mp4 收不下的音轨重编成 AAC 并提示", probe(out)[0].startswith("aac,audio") and job.notes, (probe(out), job.notes))
        (d / "o.mp4").unlink()
        black = src("k.mp4", None, "color=c=black:s=320x180:r=30:d=3")
        box = ass.read_text(encoding="utf-8").replace("Dialogue: 0,0:00:00.50,0:00:01.50,B,,0,0,0,,x",
                                                       "Dialogue: 0,0:00:01.00,0:00:02.00,B,,0,0,0,,"
                                                       "{\\an7\\pos(0,0)\\p1\\bord0\\shad0\\1c&HFFFFFF&}m 0 0 l 320 0 320 180 0 180{\\p0}")
        ass2 = d / "box.ass"
        ass2.write_text(box, encoding="utf-8")
        job = P.plan(ass2, black, d / "o.mp4", False, 0.5, 2.5, None, None, "libx264", None, 95.0)
        out = P.burn_plate(job)

        def luma(t):
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                                "-pix_fmt", "gray", "-"], capture_output=True, check=True)
            return sum(r.stdout) / len(r.stdout)
        lum = [round(luma(t)) for t in (0.25, 1.0, 1.75)]
        check("只烧一段：ASS 的时间按原片算（原片 1–2 s 的白框落在输出的 0.5–1.5 s）", lum[0] < 30 < 200 < lum[1] and lum[2] < 30, lum)
        before = (d / "a.mp4").read_bytes()
        same = d / "a.ass"
        same.write_text(ass.read_text(encoding="utf-8"), encoding="utf-8")
        check("输出就是源视频或 ASS：报错，源视频一个字节不动；ASS 和视频同名同目录时默认输出名带 .burn，不撞源视频",
              raises(lambda: P.plan(same, str(d / "a.mp4"), d / "a.mp4", False, None, None, None, None, "libx264", None, 95.0), ValueError)
              and P.default_out(same, False) == d / "a.burn.mp4"
              and raises(lambda: P.plan(ass, str(d / "a.mp4"), ass, False, None, None, None, None, "libx264", None, 95.0), ValueError)
              and (d / "a.mp4").read_bytes() == before)
        (d / "o.mp4").unlink()
        with patch.object(P.encode, "venc", lambda n, q: ["-c:v", "no_such_encoder"]):
            failed = raises(lambda: burn(str(d / "a.mp4")), RuntimeError)
        check("ffmpeg 失败：报错，不留成品也不留 .part", failed and not (d / "o.mp4").exists() and not (d / "o.mp4.part").exists())


def t_burn_lamagraph() -> None:
    """LaMa 派生图的来源标记：源文件、做法版本、ORT 版本有一样变了就重做，都没变不重做（真模型 200 MB，这里换成一个小图）。"""
    print("阶段 5：LaMa 派生图")
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto, helper
    from flowocr import models, paths
    from flowocr.burn import lamagraph as L
    tiny = helper.make_model(helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g",
                                               [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])],
                                               [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])]))
    made = []
    with tempfile.TemporaryDirectory() as td, patch.object(paths, "models_root", lambda: Path(td)), \
            patch.object(models, "path", lambda n: str(Path(td) / "src.onnx")), \
            patch.object(L, "folded", lambda src: made.append(1) or onnx.ModelProto.FromString(tiny.SerializeToString())), \
            patch.object(L, "flat", lambda m, h, w: m), patch.object(L, "scaled", lambda m, k: m):
        models.MODELS["lama"].dir.mkdir()                 # 真流程里取源文件时建
        first = L.path(320, 768, 64)
        L.path(320, 768, 64)
        n_same = len(made)
        with patch.object(ort, "__version__", "0.0.0"):
            L.path(320, 768, 64)
        n_ort = len(made)
        with patch.object(L, "VERSION", L.VERSION + 1):
            other = L.path(320, 768, 64)
        check("派生图：第一次做、没变不重做；ORT 版本变了重做；做法版本变了另起一个文件名重做",
              n_same == 1 and n_ort == 2 and len(made) == 3 and other != first and Path(first).is_file(), (n_same, n_ort, len(made)))



def t_burn_lamagraph_coreml() -> None:
    """LaMa 的 CoreML 版图（`lamagraph.for_coreml`）：取实虚部的 Gather 换成通道步长 Slice、带 output_padding 的 ConvTranspose
    换成不带 pads 的再裁，CPU EP 上输出逐位相同；图里不再有这两种写法（小图上核，真模型 200 MB）。"""
    print("阶段 5：LaMa 的 CoreML 版图")
    import numpy as np
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto, helper, numpy_helper
    from flowocr.burn import lamagraph as L
    rng = np.random.default_rng(0)
    w = numpy_helper.from_array(rng.standard_normal((2, 3, 3, 3)).astype(np.float32), "w")
    b = numpy_helper.from_array(rng.standard_normal(3).astype(np.float32), "b")
    shp = numpy_helper.from_array(np.array([1, -1, 2, 3, 5], np.int64), "shp")
    i0, i1 = (numpy_helper.from_array(np.array(k, np.int64), f"i{k}") for k in (0, 1))
    nodes = [helper.make_node("Relu", ["x"], ["r"], name="u_fu_flat/relu"),
             helper.make_node("Reshape", ["r", "shp"], ["r2"], name="u_fu_flat/r2"),
             helper.make_node("Gather", ["r2", "i0"], ["re"], name="u_fu_flat/Re", axis=2),
             helper.make_node("Gather", ["r2", "i1"], ["im"], name="u_fu_flat/Im", axis=2),
             helper.make_node("Sub", ["re", "im"], ["d"], name="d"),
             helper.make_node("ConvTranspose", ["d", "w", "b"], ["y"], name="up", kernel_shape=[3, 3], strides=[2, 2],
                              pads=[1, 1, 1, 1], output_padding=[1, 1])]
    m = helper.make_model(helper.make_graph(nodes, "g", [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 4, 3, 5])],
                                            [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 3, 6, 10])], [w, b, shp, i0, i1]),
                          opset_imports=[helper.make_opsetid("", 17)])
    m.ir_version = 8
    x = {"x": rng.standard_normal((1, 4, 3, 5)).astype(np.float32)}
    run = lambda g: ort.InferenceSession(g.SerializeToString(), providers=["CPUExecutionProvider"]).run(None, x)[0]   # noqa: E731
    before = run(m)
    cm = L.for_coreml(onnx.ModelProto.FromString(m.SerializeToString()))
    after = run(cm)
    ops = [n.op_type for n in cm.graph.node]
    check("CoreML 版图：CPU 上逐位相同、输出尺寸不变；没有 Gather、ConvTranspose 不带 output_padding；没人用的 Reshape 和常量删掉",
          before.shape == after.shape == (1, 3, 6, 10) and np.array_equal(before, after) and "Gather" not in ops and "Reshape" not in ops
          and not any(a.name == "output_padding" for n in cm.graph.node for a in n.attribute)
          and not {"shp", "i0", "i1"} & {t.name for t in cm.graph.initializer}, (ops, float(np.abs(before - after).max())))
    check("图和预期不同（没有可换的写法）时报错，不悄悄给出原图",
          raises(lambda: L.for_coreml(helper.make_model(helper.make_graph(
              [helper.make_node("Relu", ["x"], ["y"])], "g", [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])],
              [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])]))), ValueError))


def t_inpaint_coreml() -> None:
    """修补器的 CoreML 后端（Apple silicon）：按平台挑后端（Windows / Linux 不变）；CoreML 出 NaN 时用 CPU EP 重算；
    过不了防降级门时整步按 CPU 记。"""
    print("阶段 5：修补器的 CoreML 后端")
    import numpy as np
    import onnxruntime as ort
    from flowocr.burn import inpaint as I
    from guards.extract import on_platform
    have = lambda *eps: patch.object(ort, "get_available_providers", lambda: [*eps, "CPUExecutionProvider"])   # noqa: E731
    with on_platform("Darwin", "arm64"), have("CoreMLExecutionProvider"):
        mac = (I.backend_of("auto"), I.backend_of("cpu"))
    with on_platform("Darwin", "arm64"), have():
        mac_no = I.backend_of("auto")
    with on_platform("Windows", "AMD64"), have("CoreMLExecutionProvider"):
        win_no = I.backend_of("auto")
    check("Apple silicon 上 auto 走 coreml、--device cpu 走 cpu、这份 ORT 没有 CoreML EP 时走 cpu 并说明；Windows 上不看 CoreML EP（照旧要 CUDA EP）",
          mac == (("coreml", ""), ("cpu", "")) and mac_no[0] == "cpu" and "CoreML" in mac_no[1]
          and win_no[0] == "cpu" and "CUDA" in win_no[1], (mac, mac_no, win_no))

    class Out:
        def __init__(self, v):
            self.v, self.n = v, 0

        def run(self, _, feed):
            self.n += 1
            return [np.full_like(feed["image"], self.v)]
    cpu = Out(7.0)

    class Fac:
        def cpu_session(self, name):
            made.append(name)
            return cpu
    made = []
    cfg = I.PRESETS["default"]
    TH, TW = cfg.win
    imgs, masks = np.zeros((1, 3, TH, TW), np.float32), np.zeros((1, 1, TH, TW), np.float32)
    with patch.object(I, "coreml_factory", lambda c: Fac()):
        inp = I.Inpainter(cfg, Out(np.nan), 30.0, "coreml")
        r = [inp.run(imgs, masks) for _ in range(2)]
        ok = I.Inpainter(cfg, Out(3.0), 30.0, "coreml")
        r_ok = ok.run(imgs, masks)
    from flowocr.burn import pipeline as P
    job = lambda codec: P.Job(Path("x.ass"), "v.mp4", Path("o.mp4"), 0, 1, (64, 36), None, codec, 1)   # noqa: E731
    with patch.object(I, "backend_of", lambda d: ("coreml", "")):
        g = [P.gpu_free(job("libx264"), False), P.gpu_free(job("hevc_videotoolbox"), False), P.gpu_free(job("libx264"), True)]
    with patch.object(I, "backend_of", lambda d: ("cpu", "")):
        g.append(P.gpu_free(job("libx264"), True))
    check("降不降优先级：VideoToolbox 编码、CoreML 修补都算用 GPU（不降）；软件编码 + 不修补或修补走 CPU 才降",
          g == [True, False, False, True], g)
    check("CoreML 出 NaN：那一窗用同一张图的 CPU EP 会话重算（用到才建、只建一次），计进 nan_tiles；没出 NaN 不建",
          all(float(x.max()) == 7.0 for x in r) and made == ["lama"] and cpu.n == 2 and inp.stats["nan_tiles"] == 2
          and float(r_ok.max()) == 3.0 and ok.fallback is None, (made, cpu.n, inp.stats["nan_tiles"]))


ASS_HEAD = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, Encoding\nStyle: B,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,"
            "0,0,1,2,0,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")


def plate_line(start: str, end: str, pos: str, w: int, h: int, extra: str = "", effect: str = "fo-fx|plate") -> str:
    return (f"Dialogue: 0,{start},{end},B,,0,0,0,{effect},{{\\an7{pos}\\p1\\bord0\\shad0\\1c&H000000&\\1a&H20&{extra}}}"
            f"m 0 0 l {w} 0 {w} {h} 0 {h}{{\\p0}}")


def erase_line(start: str, end: str, pos: str, w: int, h: int) -> str:
    """阶段 4 `plate_src=erase` 写的擦除标记：几何同底板，`Comment:`、Effect `fo-fx|erase`。"""
    return "Comment:" + plate_line(start, end, pos, w, h, effect="fo-fx|erase")[len("Dialogue:"):]


def t_burn_plates() -> None:
    """inpainting 读底板：按开始时间滑动筛出的和逐个扫的相同（集合和行序，含提前量的边界、\\move、打字机的 \\clip）；PlayRes 换像素；旧稿、取过色的稿报错。"""
    print("阶段 5：inpainting 读底板")
    from flowocr.burn import plates as PL
    lines = [plate_line("0:00:01.50", "0:00:03.00", "\\move(0,0,100,0,0,1000)", 40, 20),          # 行序在前、开始得晚
             plate_line("0:00:01.00", "0:00:02.00", "\\pos(10,100)", 50, 30),
             plate_line("0:00:00.50", "0:00:02.50", "\\pos(10,10)", 200, 20, "\\clip(10,10,10,30)\\t(0,1000,\\clip(10,10,60,30))"),
             plate_line("0:00:00.00", "0:00:03.00", "\\pos(0,0)", 320, 180, effect="fo-fx"),           # 扩展效果的框：不是底板
             "Dialogue: 0,0:00:00.50,0:00:01.50,B,,0,0,0,fo-fx,{\\pos(160,90)}译文"]
    text = ASS_HEAD + "\n".join(lines) + "\n"
    pl, rest = PL.load(text, (320, 180))
    check("只认打了标的行：三块底板；其余的行（扩展效果的框、正文）留给烧录，底板行不留",
          len(pl.evs) == 3 and len(rest) == len(text.splitlines()) - 3 and not any("fo-fx|plate" in ln for ln in rest))

    def brute(t):
        on = [ev for ev in pl.evs if ev.start - PL.LEAD <= t < ev.end + PL.LEAD]
        return ([pl.px(r) for r in (PL.region_at(ev, t, False) for ev in on) if r is not None],
                [pl.px(r) for r in (PL.shown_at(ev, t) for ev in on) if r is not None])
    edges = {b + d for ev in pl.evs for b in (ev.start - PL.LEAD, ev.end + PL.LEAD) for d in (-1e-9, 0.0, 1e-9)}
    ts = sorted({n / 30 for n in range(106)} | {t for t in edges if t >= 0})
    bad = [t for t in ts if pl.at(t) != brute(t)]
    check("滑动筛出的底板和逐个扫的相同（集合、行序；提前量边界两侧、\\move、打字机）", not bad, bad[:5])
    at = lambda t, size=(320, 180): PL.load(text, size)[0].at(t)      # noqa: E731 —— at 只往前滑，每个时刻用新的
    check("\\move 按时段插值（1.5 s 起、1 s 走 100 px，2.0 s 在 50）；打字机：要抹的部分取这一刻的裁剪框（1.0 s 时拉到一半），不按提前量往前展开",
          at(2.0)[0][0] == (50, 0, 90, 20) and at(1.0)[1] == [(10, 100, 60, 130), (10, 10, 35, 30)], (at(2.0), at(1.0)))
    check("打字机底板在提前量里已经在屏（分组、推理按它），但裁剪框还是起始的空框：不抹（0.3 s，底板 0.5 s 起）",
          at(0.3)[0] == [(10, 10, 210, 30)] and at(0.3)[1] == [], at(0.3))
    check("移动的底板：要抹的部分就是这一刻的矩形（不随提前量挪到前面去；1.4 s 还没起步、2.0 s 走到 50）",
          at(1.4)[1][0] == at(1.4)[0][0] == (0, 0, 40, 20) and at(2.0)[1][0] == at(2.0)[0][0] == (50, 0, 90, 20), (at(1.4), at(2.0)))
    check("PlayRes 和视频尺寸不同：按比例换成像素", at(1.25, (640, 360))[0] == [(0, 0, 80, 40), (20, 200, 120, 260), (20, 20, 420, 60)],
          at(1.25, (640, 360)))
    tilt = lambda a: PL.load(ASS_HEAD + plate_line("0:00:00.00", "0:00:01.00", "\\pos(0,50)", 100, 10, "\\org(0,55)\\frz%d" % a) + "\n",  # noqa: E731
                             (320, 180))[0].at(0.5)
    check("转过的底板（\\org\\frz，逆时针为正）：在屏范围（修补的掩码按它建）和要抹的部分都是转过的四边形，不是外接框；+30° 右端往上走、−30° 往下走",
          tilt(30)[0] == tilt(30)[1] == [PL.Poly(((-2, 51), (84, 1), (89, 9), (2, 59)))] and tilt(30)[0][0].box == (-2, 1, 90, 60)
          and tilt(-30)[0] == [PL.Poly(((2, 51), (89, 101), (84, 109), (-2, 59)))], (tilt(30), tilt(-30)))
    old = text.replace("fo-fx|plate", "fo-fx")
    check("旧稿（没有标、有绘图）报错；没有绘图的稿不报错、什么都不抹",
          raises(lambda: PL.load(old, (320, 180)), ValueError) and not PL.load(ASS_HEAD, (320, 180))[0].evs)
    cells = text.replace("m 0 0 l 50 0 50 30 0 30{\\p0}", "m 0 0 l 50 0 50 30 0 30")
    check("取过色的稿（底板换成了小格）报错，提示关掉取色重出", raises(lambda: PL.load(cells, (320, 180)), ValueError))

    # 新路（FlowOCR Typeset 带裸词 erase）：只抹擦除标记，底板留在要烧的行里；按头判、不按有没有标记判
    head = ASS_HEAD.replace("PlayResY: 180\n", "PlayResY: 180\nFlowOCR Typeset: plate=text alpha=0xB3 typewriter=on erase\n")
    mark, drawn = erase_line("0:00:01.00", "0:00:02.00", "\\pos(10,100)", 50, 30), plate_line("0:00:01.00", "0:00:02.00", "\\pos(10,140)", 80, 20)
    pl, rest = PL.load(head + mark + "\n" + drawn + "\n", (320, 180))
    check("新路：抹的是擦除标记（Comment 行）；译文底板（fo-fx|plate）留在要烧的行里，标记不留",
          pl.erase and len(pl.evs) == 1 and pl.at(1.5)[1] == [(10, 100, 60, 130)] and drawn in rest and mark not in rest, (pl.at(1.5), rest[-2:]))
    pl, rest = PL.load(head + drawn + "\n", (320, 180))
    check("新路：头里写了 erase 但一条标记都没有（每行都删了 ;plate）时不退回旧路，不把译文底板当成要抹的",
          pl.erase and not pl.evs and drawn in rest)
    erased = head.replace(" erase\n", " erased tidy\n")
    check("裸词精确匹配：erased 不算 erase（走旧路，抹底板）；typeset_words 按空格切开",
          not PL.load(erased + drawn + "\n", (320, 180))[0].erase and "tidy" in PL.typeset_words(erased)
          and "erase" not in PL.typeset_words(erased))


def t_burn_plates_turn() -> None:
    """转过的行（倾斜块底板计划第 3、4 项）：阶段 5 读 `\\fscx` 链 + 转角 + 静态 `\\clip` 出的多边形；`\\fscx0` 不抹；没转的照旧是矩形。"""
    print("阶段 5：转过的行按多边形抹")
    from flowocr.burn import plates as PL
    turn = "\\org(50,55)\\frz10"
    grow = "\\fscx0\\t(100,101,\\fscx25.5)\\t(101,600,\\fscx100)\\t(800,801,\\fscx0)"
    head = ASS_HEAD.replace("PlayResY: 180\n", "PlayResY: 180\nFlowOCR Typeset: plate=text alpha=0xB3 typewriter=on erase\n")
    mark = "Comment:" + plate_line("0:00:00.00", "0:00:01.00", "\\pos(0,50)", 100, 10, turn + grow + "\\clip(0,40,80,80)",
                                   effect="fo-fx|erase")[len("Dialogue:"):]
    pl, _ = PL.load(head + mark + "\n", (320, 180))
    ev = pl.evs[0]
    check("\\fscx 链按时刻插值（小数照读）：0.1 s 前 0、0.1 s 跳到 25.5%、0.35 s 线性到一半、0.6–0.8 s 100%、0.8 s 收回 0",
          [round(PL.scale_at(ev.text, ms), 4) for ms in (50, 100, 101, 350.5, 700, 800, 801)] == [0, 0, 0.255, 0.6275, 1, 1, 0],
          [PL.scale_at(ev.text, ms) for ms in (50, 100, 101, 350.5, 700, 800, 801)])
    check("\\fscx 是 0（段开始前、跳变的起点、段结束后）：这一刻不抹，在屏的整块照旧在（分组、推理按它）",
          all(pl.at(t)[1] == [] and len(pl.at(t)[0]) == 1 for t in (0.05, 0.1)) and PL.load(head + mark + "\n", (320, 180))[0].at(0.9)[1] == [],
          [pl.at(t) for t in (0.05, 0.1)])
    whole, shown = PL.load(head + mark + "\n", (320, 180))[0].at(0.7)
    full = PL.Poly(tuple((round(x), round(y)) for x, y in PL.cut(PL.core.turned_corners((0, 50, 100, 60), 50, 55, 10), (0, 40, 80, 80))))
    check("满宽时：要抹的 = 在屏的整块 = 转过的矩形 ∩ 静态 \\clip（右端伸出 x = 80 的部分不抹）",
          whole == shown == [full] and max(x for x, _ in full.pts) == 80, (whole, shown, full))
    half = PL.load(head + mark + "\n", (320, 180))[0].at(0.3505)
    k = PL.scale_at(ev.text, 350.5)
    want = PL.Poly(tuple((round(x), round(y)) for x, y in PL.cut(PL.core.turned_corners((0, 50, 100 * k, 60), 50, 55, 10), (0, 40, 80, 80))))
    check("拉到一半时：要抹的是从左沿长出的那一截（宽按这一刻的 \\fscx）转过去，在屏的整块仍是满宽",
          half == ([full], [want]) and 0.6 < k < 0.65, (half, want, k))
    drawn = plate_line("0:00:00.00", "0:00:01.00", "\\pos(0,50)", 100, 10, turn)
    old_whole, old_shown = PL.load(ASS_HEAD + drawn + "\n", (320, 180))[0].at(0.5)
    check("旧路（画出来的底板当擦除范围）：转过的底板没有 \\clip、没有 \\fscx，抹整个转过的矩形",
          old_whole == old_shown and len(old_whole[0].pts) == 4, (old_whole, old_shown))
    empty = mark.replace("\\clip(0,40,80,80)", "\\clip(200,0,300,10)")
    check("转过的矩形 ∩ 空的 \\clip：不抹，在屏的整块也没有", PL.load(head + empty + "\n", (320, 180))[0].at(0.7) == ([], []))
    check("PlayRes 和视频尺寸不同：多边形的顶点按比例换成像素",
          PL.load(head + mark + "\n", (640, 360))[0].at(0.7)[0][0].pts == tuple((round(x * 2), round(y * 2)) for x, y in
                                                                             PL.cut(PL.core.turned_corners((0, 50, 100, 60), 50, 55, 10), (0, 40, 80, 80))))


def t_burn_inpaint() -> None:
    """inpainting 路线端到端（推理换成全零输出的假会话：补丁是黑的）：抹的地方和时刻、非 1080p 的换算；解码、编码失败不留文件；
    lama 的 TRT 选项和引擎缓存（flowocr-trt remove 认得）。"""
    print("阶段 5：inpainting 路线")
    import numpy as np
    from flowocr import trt as T
    from flowocr.burn import inpaint as I, pipeline as P
    from flowocr.extract import trt_engine as E

    class Zero:
        def run(self, _, feed):
            return [np.zeros_like(feed["image"])]
    asked = []
    with tempfile.TemporaryDirectory() as td, patch.object(I, "session", lambda *a: Zero()), \
            patch.object(I, "backend_of", lambda b: asked.append(b) or ("cpu", "")):
        d = Path(td)
        video = str(d / "w.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=320x180:r=30:d=3",
                        "-f", "lavfi", "-i", "sine=f=440:d=3", "-c:a", "aac", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", video],
                       check=True)
        ass = d / "x.ass"
        ass.write_text(ASS_HEAD + plate_line("0:00:01.00", "0:00:02.00", "\\pos(100,60)", 120, 60) + "\n", encoding="utf-8")
        out = d / "o.mp4"

        def burn(**kw):
            job = P.plan(ass, video, out, True, kw.get("start"), kw.get("end"), kw.get("size"), None, "libx264", "10", 95.0,
                         kw.get("device", "auto"))
            return P.burn_inpaint(job), job

        def gray(t, box):
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                                "-pix_fmt", "gray", "-"], capture_output=True, check=True)
            w, h = (int(v) for v in subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                                                    "-select_streams", "v", str(out)], capture_output=True, text=True).stdout.split(","))
            x0, y0, x1, y1 = box
            return round(float(np.frombuffer(r.stdout, np.uint8).reshape(h, w)[y0:y1, x0:x1].mean()))
        burn()
        inside, outside = (110, 70, 210, 110), (10, 10, 60, 40)
        got = [gray(t, inside) for t in (0.5, 1.5, 2.5)] + [gray(1.5, outside)]
        tags = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                               "stream=color_space,color_range,color_primaries,color_transfer", "-of", "json", str(out)],
                              capture_output=True, text=True).stdout
        check("inpainting 的输出标上色彩信息：源没标、高不到 720 时按 BT.601（smpte170m）、有限范围",
              all(f'"{k}": "{v}"' in tags for k, v in (("color_space", "smpte170m"), ("color_range", "tv"),
                                                       ("color_primaries", "smpte170m"), ("color_transfer", "smpte170m"))), tags)
        check("底板在屏时抹掉底板里的像素（提前 0.25 s 展开、延后收起），别处和别的时刻不动；音轨照拷",
              got[0] > 200 and got[1] < 30 and got[2] > 200 and got[3] > 200
              and "aac" in subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(out)],
                                          capture_output=True, text=True).stdout, got)
        burn(size=(640, 360), start=1.0, end=2.0, device="cpu")
        check("修补推理的后端听 --device（auto / cpu 原样交给 backend_of）", asked == ["auto", "cpu"], asked)
        got = [gray(0.5, (220, 140, 420, 220)), gray(0.5, (20, 20, 120, 80))]
        check("给了 --size（非 1080p、和 PlayRes 不同）、只烧一段：底板换到输出像素上抹，时刻按原片", got[0] < 30 and got[1] > 200, got)
        out.unlink()
        with patch.object(P.encode, "venc", lambda n, q: ["-c:v", "no_such_encoder"]):
            failed = raises(lambda: burn(), RuntimeError)
        check("编码失败：报错，不留成品也不留 .part", failed and not out.exists() and not Path(str(out) + ".part").exists())
        with patch.object(P, "audio_args", lambda v: ([], None)), patch.object(P.timeaxis, "rebase", lambda S, o: "no_such_filter"):
            failed = raises(lambda: burn(), RuntimeError)       # 解码的 ffmpeg 一启动就出错退出
        check("解码失败：报错，不留成品也不留 .part", failed and not out.exists() and not Path(str(out) + ".part").exists())

        class Rejected(Zero):                                # 过不了防降级门时 session() 给的是 CPU EP 会话
            def get_providers(self):
                return ["CPUExecutionProvider"]
        import io
        log = io.StringIO()
        with patch.object(I, "backend_of", lambda b: ("coreml", "")), patch.object(I, "session", lambda *a: Rejected()), \
                contextlib.redirect_stdout(log):
            burn()
        check("coreml 的会话过不了防降级门（拿到的是 CPU EP）：整步按 cpu 记", "default 档，cpu；" in log.getvalue(), log.getvalue()[-300:])
        out.unlink()

        class Boom:
            def run(self, _, feed):
                raise RuntimeError("推理出错")
        base = threading.active_count()
        with patch.object(I, "session", lambda *a: Boom()):
            failed = raises(lambda: burn(), RuntimeError)       # 推理在主线程上出错：读、写两个线程都卡在队列上
        time.sleep(0.5)
        check("推理出错：报错，不留文件，读解码、写编码两个线程都停下（不留在进程里）",
              failed and not out.exists() and not Path(str(out) + ".part").exists() and threading.active_count() <= base,
              (threading.active_count(), base))
        out.mkdir()
        failed = raises(lambda: burn(), OSError)                # 输出名是个目录：最后改名失败
        check("最后改名失败（输出名被目录占着）：报错，.part 删掉", failed and not Path(str(out) + ".part").exists())
        out.rmdir()
        rows = d / "rows.ass"
        rows.write_text(ASS_HEAD.replace("PlayResY: 180\n", "PlayResY: 180\nFlowOCR Typeset: plate=rows alpha=0x20\n")
                        + plate_line("0:00:01.00", "0:00:02.00", "\\pos(100,60)", 120, 60) + "\n", encoding="utf-8")
        tb = d / "textbox.ass"
        tb.write_text(rows.read_text(encoding="utf-8").replace("plate=rows", "plate=textbox"), encoding="utf-8")
        bare = d / "bare.ass"
        bare.write_text(ASS_HEAD, encoding="utf-8")
        mixed = d / "mixed.ass"
        mixed.write_text(rows.read_text(encoding="utf-8").replace("plate=rows", "plate=src plates_used=src,textbox"), encoding="utf-8")
        notes = [P.plan(x, video, out, True, None, None, None, None, "libx264", "10", 95.0).notes for x in (ass, rows, bare, tb, mixed)]
        check("inpainting 开跑前就提示：底板不是 plate=src 出的（rows 会连译文伸出的部分一起抹；text / textbox 只盖译文、原文可能没抹干净）、"
              "稿里没有底板（没有要抹的）；行上另写了样式时按实际画的几种（plates_used）提示",
              notes[0] == [] and len(notes[1]) == 1 and "plate=rows" in notes[1][0] and len(notes[2]) == 1 and "没有要抹" in notes[2][0]
              and len(notes[3]) == 1 and "plate=textbox" in notes[3][0] and "原文可能没抹干净" in notes[3][0] and "实际盖着" in notes[3][0]
              and len(notes[4]) == 1 and "plate=textbox" in notes[4][0] and "plate_src=erase" in notes[4][0], notes)
        new = d / "erase.ass"                                    # 新路：抹擦除标记、译文底板照画
        new.write_text(ASS_HEAD.replace("PlayResY: 180\n", "PlayResY: 180\nFlowOCR Typeset: plate=text alpha=0xB3 erase\n")
                       + erase_line("0:00:01.00", "0:00:02.00", "\\pos(100,60)", 120, 60) + "\n"
                       + plate_line("0:00:01.00", "0:00:02.00", "\\pos(100,60)", 120, 60) + "\n", encoding="utf-8")
        nomark = d / "nomark.ass"
        nomark.write_text("\n".join(ln for ln in new.read_text(encoding="utf-8").splitlines() if "fo-fx|erase" not in ln) + "\n",
                          encoding="utf-8")
        nn = [P.plan(x, video, out, inp, None, None, None, None, "libx264", "10", 95.0).notes
              for x, inp in ((new, True), (new, False), (nomark, True))]
        check("新路的提示：抹原文出的稿加 --inpaint 不提示；不加 --inpaint 提示原文不会被抹；头里写了抹原文但没有擦除标记时提示没有要抹的",
              nn[0] == [] and len(nn[1]) == 1 and "--inpaint" in nn[1][0] and len(nn[2]) == 1 and "擦除标记" in nn[2][0], nn)

    tall = []
    for preset, rect in (("default", (200, 100, 1700, 900)), ("hq", (200, 300, 1700, 800))):
        img = I.Inpainter(I.PRESETS[preset], Zero(), 60.0, "cpu")(np.full((1080, 1920, 3), 255, np.uint8), [rect], [rect])
        x0, y0, x1, y1 = rect
        inside = img[y0 + 2:y1 - 2, x0 + 2:x1 - 2].copy()         # 缩小 2 倍的档放大回来时底板边上一圈混进原图，往里缩 2 px 看
        img[y0:y1, x0:x1] = 255
        tall.append((int(inside.max()), int(img.min())))
    check("比推理窗还高的单块底板（default 800 px、hq 500 px）：竖向切几行窗，整块补完、只贴回底板里", tall == [(0, 255), (0, 255)], tall)
    class MaskShare:                                            # 输出 = 窗里掩码的占比：掩码多标了一块就看得出来
        def run(self, _, feed):
            return [np.full_like(feed["image"], float(feed["mask"].mean()) * 255)]
    white = np.full((1080, 1920, 3), 255, np.uint8)
    on, off = (200, 800, 600, 900), (-200, 820, -100, 880)
    one = I.Inpainter(I.PRESETS["default"], MaskShare(), 60.0, "cpu")(white, [on], [on])
    both = I.Inpainter(I.PRESETS["default"], MaskShare(), 60.0, "cpu")(white, [off, on], [off, on])
    gone = I.Inpainter(I.PRESETS["default"], MaskShare(), 60.0, "cpu")(white, [off], [off])
    check("整块出画的底板：不抹画面里别的地方（和只有画内那块时逐像素相同；只有它时整帧不动）",
          np.array_equal(one, both) and np.array_equal(gone, white))

    class Probe:
        def __init__(self, st):
            self.stdout = '{"streams": [%s]}' % json.dumps(st)
    got = []
    for st in ({"height": 1080}, {"height": 480}, {"height": 1080, "color_space": "bt2020nc", "color_range": "pc",
                                                   "color_primaries": "bt2020", "color_transfer": "smpte2084"}):
        with patch.object(P.subprocess, "run", lambda *a, **k: Probe(st)):
            got.append(P.colors("v"))
    check("源的色彩：标了的照抄，没标的高 ≥ 720 当 BT.709、否则 BT.601，范围当有限",
          got[0] == {"space": "bt709", "range": "tv", "primaries": "bt709", "trc": "bt709"}
          and got[1] == {"space": "smpte170m", "range": "tv", "primaries": "smpte170m", "trc": "smpte170m"}
          and got[2] == {"space": "bt2020nc", "range": "pc", "primaries": "bt2020", "trc": "smpte2084"}
          and P.MATRIX[got[2]["space"]] == "bt2020", got)

    o = E.provider_options("lama", "fp16", "p", Path("c"))
    check("lama 的 TRT 选项：形状固定不带 profile、workspace 2 GB；det / rec 照旧带 profile",
          not any(k.startswith("trt_profile") for k in o) and o["trt_max_workspace_size"] == str(2 << 30)
          and all("trt_profile_min_shapes" in E.provider_options(k, "fp32", "p", Path("c")) for k in ("det", "rec")))
    with tempfile.TemporaryDirectory() as td:
        eng = Path(td) / "engines"
        eng.mkdir()
        for n in ("lama_3dda85f72d1765c6_t1016111_o1290_sm120_fp16_cb4a90f6.lock",
                  "lama_3dda85f72d1765c6_t1016111_o1290_sm120_fp16_cb4a90f6_5960910791567646261_0_fp16_sm120.engine"):
            (eng / n).write_bytes(b"")
        check("lama 的引擎缓存（.engine、.lock）flowocr-trt remove 认得、会删", T.ours(eng))


@contextlib.contextmanager
def _offset_rig():
    """`t_burn_offset*` 共用的搭建：起点不为 0 的合成源（`offset_sources`）和四个带音轨的源、两段字幕加底板的 ASS、
    `seen`（烧一次、逐帧读回 (源帧号, 白框在不在, 底板抹黑了没有)）与 `covered`。推理换成全零输出的假会话（抹过的地方是黑的）。
    四个守卫各搭一份（合成源只读，成品写进各自的临时目录），好让 xdist 分给不同的 worker。"""
    import types

    import numpy as np
    from flowocr.burn import inpaint as I, pipeline as P

    class Zero:
        def run(self, _, feed):
            return [np.zeros_like(feed["image"])]
    with tempfile.TemporaryDirectory() as td, patch.object(I, "session", lambda *a: Zero()), \
            patch.object(I, "backend_of", lambda b: ("cpu", "")):
        d = Path(td)
        src = offset_sources(d, "320x180")
        avd, ed, ld = d / "av", d / "early", d / "late"
        for x in (avd, ed, ld):
            x.mkdir()
        av = {**av_sources(avd, "320x180"), "early": early_source(ed, "320x180"), "late": late_audio_source(ld, "320x180")}
        # 左上角白框（烧上去的字幕）、右下一块底板（inpainting 抹它），1.02–2.02 s 和 3.52–3.82 s 各一次：端点离最近的帧 13 ms 以上，
        # mkv 的毫秒时间戳在烧一段时会差 1 ms（正好落在帧上的端点那一帧可以合法地差一帧），这里不测那种情况
        spans = ((1.02, 2.02), (3.52, 3.82))
        ass = d / "x.ass"
        ass.write_text(ASS_HEAD + "".join(
            f"Dialogue: 0,0:00:0{a:.2f},0:00:0{b:.2f},B,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\bord0\\shad0\\1c&HFFFFFF&}}"
            "m 0 0 l 80 0 80 60 0 60{\\p0}\n" + plate_line(f"0:00:0{a:.2f}", f"0:00:0{b:.2f}", "\\pos(200,100)", 120, 80) + "\n"
            for a, b in spans), encoding="utf-8")

        outs = {}

        def seen(video, inpaint, start=None, end=None, fps=None):
            """逐帧 (源帧号, 白框在不在, 底板那块抹黑了没有)：源帧号从左下角没人动过的那块读（`frame_no`）。"""
            out = outs[video, inpaint, start] = d / f"o-{Path(video).stem}-{Path(video).suffix[1:]}-{int(inpaint)}-{start}-{fps}.mp4"
            job = P.plan(ass, video, out, inpaint, start, end, None, fps, "libx264", "10", 95.0, "cpu")
            (P.burn_inpaint if inpaint else P.burn_plate)(job)
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                                 capture_output=True, check=True).stdout          # passthrough：读的时候不从 0 起补帧
            a = np.frombuffer(raw, np.uint8).reshape(-1, 180, 320).astype(float)
            return [(frame_no(f),bool(f[5:55, 5:75].mean() > 200), bool(f[110:170, 210:310].mean() < 10))
                    for f in a]
        def covered(got, off, start, end):
            """成品的源帧号连续，头尾和这段范围里应有的源帧（off + N / 30 落在 [start, end) 里）各最多差一帧。"""
            ns = [x[0] for x in got]
            want = [n for n in range(120) if (start or 0.0) <= off + n / 30 < (end or 99.0)]
            return ns == list(range(ns[0], ns[-1] + 1)) and abs(ns[0] - want[0]) <= 1 and abs(ns[-1] - want[-1]) <= 1

        yield types.SimpleNamespace(d=d, src=src, av=av, spans=spans, ass=ass, outs=outs, seen=seen, covered=covered)


def t_burn_offset() -> None:
    """起点不为 0 的源上阶段 5 的时间：整段烧、烧一段，底板路线和 inpainting 路线，每个源帧上字幕在不在屏、底板抹没抹——
    ①mkv（start_time 2 s）、mpegts（约 1.4 s）和起点为 0 的 mp4 逐帧相同；②带音轨、画面比音轨晚起步的 mp4 和 mpegts，
    和另有一路没映射的视频先起步的 mpegts 上，直接按源帧的 pts − 容器 start_time 判对错（ASS 的时间是这把尺，阶段 1 的 t_us
    同一把），成品里音画的相对位置和源比（整段、从片头烧一段、从中间烧一段）。mpegts 上 seek 落到起点之后的关键帧、
    或起点在最后一个关键帧之后一帧都解不出时，解码起点往前退，烧出来的还是那一段。搭建在 `_offset_rig`；本守卫管①和 mpegts 往前退，带音轨的源在 `t_burn_offset_av`（mp4、mpegts）和 `t_burn_offset_av_shifted`（early、late），其余反例在 `t_burn_offset_av_guards`。"""
    print("阶段 5：起点不为 0 的源")
    from flowocr import timeaxis as TA
    from flowocr.burn import pipeline as P
    with _offset_rig() as r:
        d, src, ass, seen = r.d, r.src, r.ass, r.seen
        ranges = ((None, None), (1.4, 3.0), (3.4, 4.0))
        refs = {}
        for inpaint in (False, True):
            for start, end in ranges:
                ref = refs[inpaint, start] = seen(src["mp4"], inpaint, start, end)
                bad = {k: x for k in ("mkv", "ts") if (x := seen(src[k], inpaint, start, end)) != ref}
                what = ("inpainting" if inpaint else "底板路线") + ("整段" if start is None else f"烧 {start}–{end} s")
                check(f"{what}：mkv、mpegts 上每个源帧的字幕上下屏、底板抹没抹和起点为 0 的 mp4 逐帧相同",
                      not bad and any(r[1] for r in ref) and (not inpaint or any(r[2] for r in ref)),
                      {k: [(i, x, r) for i, (x, r) in enumerate(zip(v, ref)) if x != r][:3] for k, v in bad.items()})
        rng = {(k, s): P.seek_args(P.plan(ass, src[k], d / "r.mp4", False, s, e, None, None, "libx264", "10", 95.0, "cpu"))
               for k in ("ts", "mp4") for s, e in ranges[1:]}
        check("mpegts 烧一段：-ss 1.4 落到 2 s 的关键帧、-ss 3.4 一帧都解不出，解码起点都往前退；mp4 不退",
              rng["ts", 1.4].back and rng["ts", 1.4].p < 1.4 and rng["ts", 3.4].back and rng["ts", 3.4].p < 3.0
              and not rng["mp4", 1.4].back and not rng["mp4", 3.4].back, rng)
        with patch.object(TA, "seek_from", lambda v, s, tol, digits=3: s):
            late = seen(src["ts"], True, 1.4, 3.0)
            try:
                tail = seen(src["ts"], False, 3.4, 4.0) != refs[False, 3.4]
            except (RuntimeError, ValueError, subprocess.CalledProcessError):
                tail = True
        check("守卫会响：mpegts 上不往前退（照 -ss 1.4 直接解），烧出来的从 2 s 起、底板抹的时刻也错开；片尾 3.4 s 起那段一帧都烧不出",
              late != refs[True, 1.4] and tail, (late[:2], tail))




def _burn_offset_av(keys: tuple[str, ...]) -> None:
    """`t_burn_offset` 的②：`keys` 里的带音轨的源，两条路线整段烧、烧一段，直接按源帧的 pts − 容器 start_time 判字幕上下屏，
    成品音画相对位置和源比。四个源分两个守卫跑（`t_burn_offset_av`、`t_burn_offset_av_shifted`），好让 xdist 分给不同的 worker。"""
    from flowocr.burn import pipeline as P
    with _offset_rig() as r:
        av, spans, outs, seen, covered = r.av, r.spans, r.outs, r.seen, r.covered
        # 带音轨、画面晚起步的源（early：另有一路没映射的视频先起步，容器起点不是音视频任何一路的起点）：字幕上下屏直接按
        # 源帧的 pts − S 判；inpainting 修补认的时刻（抹哪块底板按它定，抹的范围前后另有余量，不按字幕的起止判）逐帧核成
        # off + N / 30；成品里音画的相对位置按音轨里的两响对回源（`av_drift`），差不过一帧（画面时间戳落到 1/30 的格上，差半帧以内）。
        # late：音轨比画面晚起步。成品按普通 mp4 读（读的一方照 edit list 丢掉负时间戳的帧），源帧号覆盖范围前后各最多差一帧、
        # 中间不缺不重（音画守卫只按成品里还在的帧对回源，丢了开头的帧它看不出来）
        real = P.decoded
        avr = ((None, None), (0.0, 1.5), (1.4, 3.0))

        for k in keys:
            v = av[k]
            off = video_origin(v)
            on = lambda n, off=off: any(a <= off + n / 30 < b for a, b in spans)   # noqa: E731
            for inpaint in (False, True):
                for start, end in avr:
                    clock = []

                    def spy(*a, **kw):
                        for t, img in real(*a, **kw):
                            clock.append((round(t, 4), frame_no(img)))
                            yield t, img
                    with patch.object(P, "decoded", spy):
                        got = seen(v, inpaint, start, end)
                    drift = av_drift(str(outs[v, inpaint, start]), v)
                    wrong = [x[:2] for x in got if x[1] != on(x[0])] + [c for c in clock if abs(c[0] - off - c[1] / 30) > 1e-3]
                    what = ("inpainting" if inpaint else "底板路线") + ("整段" if start is None else f"烧 {start}–{end} s")
                    check(f"带音轨的 {k}（画面在相对时间轴的 {off * 1000:.1f} ms 起步）{what}：每个源帧的字幕上下屏按 pts − 容器 start_time 判都对"
                          + ("，修补认的时刻也是" if inpaint else "") + "；成品里的源帧中间连续、头尾和该有的范围各最多差一个源帧；成品音画相对位置和源差不过一帧",
                          not wrong and any(x[1] for x in got) and (not inpaint or len(clock) == len(got)) and covered(got, off, start, end)
                          and drift is not None and drift <= 1 / 30,
                          (wrong[:3], len(clock), len(got), got[0][0], got[-1][0], drift))


def t_burn_offset_av() -> None:
    """带音轨、画面比音轨晚起步的 mp4 和 mpegts（`_burn_offset_av`）。"""
    print("阶段 5：起点不为 0、带音轨的源（mp4、mpegts）")
    _burn_offset_av(("mp4", "ts"))


def t_burn_offset_av_shifted() -> None:
    """另有一路没映射的视频先起步的 mpegts（early）、音轨比画面晚起步的 mp4（late）（`_burn_offset_av`）。"""
    print("阶段 5：起点不为 0、带音轨的源（early、late）")
    _burn_offset_av(("early", "late"))


def t_burn_offset_av_guards() -> None:
    """`t_burn_offset_av` 的反例（守卫会响）与底板路线降帧率、视频晚于音轨起步时的 `--end`。"""
    print("阶段 5：起点不为 0 的源，反例与降帧率")
    import numpy as np
    from flowocr import timeaxis as TA
    from flowocr.burn import pipeline as P
    with _offset_rig() as r:
        d, av, spans, ass, outs, seen, covered = r.d, r.av, r.spans, r.ass, r.outs, r.seen, r.covered
        with patch.object(P, "first_frame", lambda *a, **k: 0.0):
            lost = seen(av["ts"], True)
        on = lambda n: any(a <= video_origin(av["ts"]) + n / 30 < b for a, b in spans)   # noqa: E731
        check("守卫会响：inpainting 不补第一帧的时刻（当成 0）时，带音轨的 mpegts 整段烧有源帧的字幕上下屏判错",
              any(x[1] != on(x[0]) for x in lost), lost[:2])
        sub = P.sub_filter
        with patch.object(P, "sub_filter", lambda at, out, fps=None, **k: [*sub(at, out, fps, **k), "setpts=PTS-STARTPTS"]):
            drift = [av_drift(str(outs[av["ts"], inpaint, 0.0]), av["ts"]) for inpaint in (False, True)
                     if seen(av["ts"], inpaint, 0.0, 1.5)]
        check("守卫会响：从片头烧一段、烧完把画面归到 0（d729ca13 的做法）时，带音轨的 mpegts 两条路线的成品画面都比音轨早 2 帧多",
              all(x is not None and x > 1 / 30 for x in drift), drift)
        with patch.object(P, "zero_of", lambda v, args, o, **k: o):
            plate = seen(av["early"], False)
            seen(av["early"], True)
        on = lambda n: any(a <= video_origin(av["early"]) + n / 30 < b for a, b in spans)   # noqa: E731
        drift = av_drift(str(outs[av["early"], True, None]), av["early"])
        check("守卫会响：不量 ffmpeg 把 0 放在哪儿（当成容器 start_time）时，early 上底板路线整段烧有源帧的字幕上下屏判错、"
              "inpainting 整段烧音轨提前约 179 ms", any(x[1] != on(x[0]) for x in plate) and drift is not None and drift > 1 / 30,
              (plate[:2], drift))
        with patch.object(P, "out_zero", lambda za, first: (za, 0.0)):
            head = seen(av["late"], True)
        check("守卫会响：inpainting 成品以音轨的 0 为 0（2544cade 的做法）时，音轨晚起步的 late 上开头的画面落到负时间戳、读的时候丢了",
              not covered(head, 0.0, None, None), (head[0][0], len(head)))
        # 底板路线换帧率（降到 15、20 fps）：fps 滤镜在相对时间轴上取帧。对照是带 -copyts 减 S 之后直接降帧：每个输出帧取哪个源帧、
        # 那一格的时刻上字幕在不在屏，成品逐帧一样。音画：画面落到相对时间轴的帧格上、烧完减回音轨的 0 时又落到成品的帧格上，
        # 两次取整，门是一个输出帧（20 fps 上实测 38 ms）
        e = av["early"]
        for f in (15, 20):
            r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-copyts", "-i", e, "-map", "0:v:0", "-vf",
                                f"{TA.rebase(TA.origin(e), 0.0)},fps={f},showinfo", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                               capture_output=True, check=True)
            ts = [float(x) for x in re.findall(rb"pts_time:\s*(-?[\d.e+-]+)", r.stderr)]
            want = [(frame_no(img), any(a <= t < b for a, b in spans))
                    for t, img in zip(ts, np.frombuffer(r.stdout, np.uint8).reshape(-1, 180, 320).astype(float))]
            got = [x[:2] for x in seen(e, False, fps=Fraction(f))]
            drift = av_drift(str(outs[e, False, None]), e)
            check(f"底板路线降到 {f} fps（early：ffmpeg 不带 -copyts 时 0 点不是容器 start_time）：每个输出帧取的源帧和字幕上下屏，"
                  "和带 -copyts 减 S 之后再降帧的对照逐帧相同；成品音画相对位置和源差不过一个输出帧",
                  got == want and any(x[1] for x in got) and drift is not None and drift <= 1 / f,
                  ([(i, x, y) for i, (x, y) in enumerate(zip(got, want)) if x != y][:3], len(got), len(want), drift))
        job = P.plan(ass, av["mp4"], d / "r.mp4", False, None, 4.0, None, None, "libx264", "10", 95.0, "cpu")
        check("视频晚于音轨起步、给 --end 4.0（视频在相对时间轴上 4.05 s 结束）：是烧一段，不当成整段烧到 4.05 s",
              bool(P.seek_args(job)) and abs(TA.duration(av["mp4"]) - 4.05) < 1e-3, P.seek_args(job))


def t_burn_gap() -> None:
    """中途时间戳断开的 mpegts（2 s 处的关键帧起视频、音轨一起推后 15 s）：ASS 的时间是阶段 1 的尺（带 `-copyts`，缺口在），
    两条路线整段烧、烧一段，每个源帧的字幕上下屏都按 pts − 容器 start_time 判对，成品里音轨的两响落在源里对着的那一帧上
    （`pipeline.KEEP_GAPS`：不带 `-copyts` 读源的底板路线、inpainting 取音轨的一路不让 ffmpeg 把缺口压掉）。推理换成全零的假会话。"""
    print("阶段 5：中途时间戳断开的 mpegts")
    import numpy as np
    from flowocr.burn import inpaint as I, pipeline as P

    class Zero:
        def run(self, _, feed):
            return [np.zeros_like(feed["image"])]

    def onsets(path: str) -> list[float]:
        """音轨每一响的起点（成品自己的时间轴）：缺口按静音补上（`aresample=async`）再数样本，mp4 里音轨的缺口记在样本时长上。"""
        st = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=start_time", "-of", "csv=p=0",
                                   path], capture_output=True, text=True, check=True).stdout)
        pcm = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-af", "aresample=async=1:min_hard_comp=0.01",
                                            "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=True).stdout, np.float32)
        loud = np.flatnonzero(np.abs(pcm) > 0.1)
        return [st + i / 48000 for j, i in enumerate(loud) if j == 0 or i - loud[j - 1] > 48000 * 0.3]

    with tempfile.TemporaryDirectory() as td, patch.object(I, "session", lambda *a: Zero()), \
            patch.object(I, "backend_of", lambda b: ("cpu", "")):
        d = Path(td)
        v = offset_sources(d, "320x180")["mp4"]
        av, ts = d / "av.mp4", d / "gap.ts"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", v, "-f", "lavfi", "-t", "4", "-i", BEEPS, "-map", "0:v", "-map", "1:a",
                        "-c:v", "copy", "-c:a", "aac", str(av)], check=True)
        shift = "setts=pts='if(gte({0}*TB,2),PTS+15/TB,PTS)':dts='if(gte({0}*TB,2),DTS+15/TB,DTS)'"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(av), "-map", "0", "-c", "copy", "-bsf:v", shift.format("PTS"),
                        "-bsf:a", shift.format("DTS"), "-f", "mpegts", str(ts)], check=True)
        off = video_origin(str(ts))
        t_of = lambda n: off + n / 30 + (15 if n >= 60 else 0)        # noqa: E731   源帧 n 在阶段 1 的尺上的时刻
        spans = ((0.52, 1.02), (1.52, 17.35), (17.52, 18.02))          # 断点前、跨断点、断点后（源帧 76–90）
        ass = d / "x.ass"
        ass.write_text(ASS_HEAD + "".join(
            f"Dialogue: 0,0:00:{a:05.2f},0:00:{b:05.2f},B,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\bord0\\shad0\\1c&HFFFFFF&}}m 0 0 l 80 0 80 60 0 60{{\\p0}}\n"
            + plate_line(f"0:00:{a:05.2f}", f"0:00:{b:05.2f}", "\\pos(200,100)", 100, 60) + "\n" for a, b in spans), encoding="utf-8")

        def seen(inpaint, start=None, end=None):
            out = d / f"o-{int(inpaint)}-{start}.mp4"
            job = P.plan(ass, str(ts), out, inpaint, start, end, None, None, "libx264", "10", 95.0, "cpu")
            (P.burn_inpaint if inpaint else P.burn_plate)(job)
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                                 capture_output=True, check=True).stdout
            a = np.frombuffer(raw, np.uint8).reshape(-1, 180, 320).astype(float)
            got = [(frame_no(f), bool(f[5:55, 5:75].mean() > 200)) for f in a]
            pts = [float(x.strip(",")) for x in subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                                                  "frame=pts_time", "-of", "csv=p=0", str(out)],
                                                                 capture_output=True, text=True, check=True).stdout.split()]
            # 每一响落在成品的哪个源帧上（时间戳不晚于响声的最后一帧）；源里两响对着第 18、66 帧（音轨自己的 0.6 s、2.2 s，2.2 s 推后了 15 s）
            hit = [got[max(i for i, p in enumerate(pts) if p <= b + 1e-6)][0] for b in onsets(str(out))]
            wrong = [n for n, on in got if on != any(a <= t_of(n) < b for a, b in spans)]
            return wrong, hit, got

        res = {}
        for inpaint in (False, True):
            for start, end in ((None, None), (0.3, 18.5)):
                wrong, hit, got = seen(inpaint, start, end)
                res[inpaint, start] = (wrong[:4], hit)
                check(f"{'inpainting' if inpaint else '底板路线'}{'整段' if start is None else f'烧 {start}–{end} s'}：断点前后每个源帧的字幕上下屏都对，"
                      "音轨的两响落在源里对着的第 18、66 帧（差不过一帧）",
                      not wrong and len(hit) == 2 and abs(hit[0] - 18) <= 1 and abs(hit[1] - 66) <= 1 and any(on for n, on in got if n >= 76),
                      (wrong[:4], hit))
        with patch.object(P, "KEEP_GAPS", []):
            plate, _, _ = seen(False)
            _, hit, _ = seen(True)
        check("守卫会响：不保住缺口时底板路线断点之后的字幕整段错开（源帧上下屏判错）、inpainting 断点之后的那一响提前 15 s",
              any(n >= 60 for n in plate) and len(hit) == 2 and abs(hit[1] - 66) > 1, (plate[:3], hit))


def t_inpaint_poly() -> None:
    """修补器收多边形（倾斜块底板计划第 3 项）：掩码按多边形填、只贴它里面的像素；和同一范围的矩形逐像素相同；非 1080p 换算顶点。"""
    print("阶段 5：修补器按多边形抹")
    import numpy as np
    from flowocr.burn import inpaint as I
    from flowocr.burn.plates import Poly

    class Zero:
        def run(self, _, feed):
            return [np.zeros_like(feed["image"])]

    def go(img, rects, shown=None):
        return I.Inpainter(I.PRESETS["default"], Zero(), 60.0, "cpu")(img, rects, rects if shown is None else shown)
    white = np.full((1080, 1920, 3), 255, np.uint8)
    tri = Poly(((300, 800), (900, 700), (920, 760), (320, 860)))      # 转过约 −9° 的一条
    out = go(white, [tri])
    inside, corner = out[790, 610], out[705, 320]                   # 四边形里的一点；外接矩形里、四边形外的一角
    check("多边形：里面抹掉（假会话的补丁是黑的），外接矩形里多边形外的角不动",
          inside.max() == 0 and corner.min() == 255, (inside, corner))
    rect = (300, 700, 921, 861)
    as_poly = Poly(((300, 700), (920, 700), (920, 860), (300, 860)))
    check("轴对齐的四边形和同一范围的矩形逐像素相同（矩形路径不受影响）",
          np.array_equal(go(white, [rect]), go(white, [as_poly])))
    half = Poly(((300, 800), (600, 750), (620, 810), (320, 860)))
    out = go(white, [tri], [half])
    check("打字机：在屏的整块按满宽的多边形推理，只贴这一刻要抹的那一截",
          out[800, 450].max() == 0 and out[760, 800].min() == 255, (out[800, 450], out[760, 800]))
    inp = I.Inpainter(I.PRESETS["default"], Zero(), 60.0, "cpu")
    tri2 = Poly(((300, 760), (900, 700), (920, 800), (320, 860)))       # 外接矩形同 tri、顶点不同
    inp(white, [tri], [tri])
    inp(white, [tri2], [tri2])
    check("修补器按多边形比这一帧的底板：外接矩形相同、顶点不同也算变了（缓存重来）", inp.keeps[0] == [tri2] and tri.box == tri2.box, inp.keeps[0])
    small = np.full((540, 960, 3), 255, np.uint8)
    q = Poly(((150, 400), (450, 350), (460, 380), (160, 430)))
    out = go(small, [q])
    check("非 1080p：顶点换到等效 1080p 修补、换回来只贴多边形里的像素",
          out[395, 305].max() == 0 and out[352, 160].min() == 255, (out[395, 305], out[352, 160]))


def t_inpaint_still() -> None:
    """修补器到期时判静止（`inpaint.verdict`）：底板内部和上次重补那一帧比没明显变化就不重补；推理换成计数的全零假会话，按推理窗数算重补次数。"""
    print("阶段 5：修补器到期判静止")
    import numpy as np
    from flowocr.burn import inpaint as I

    class Zero:
        def run(self, _, feed):
            return [np.zeros_like(feed["image"])]
    rect = (200, 800, 1000, 900)                                # 一窗装得下：重补一次 = 推理 1 窗
    base = np.full((1080, 1920, 3), 255, np.uint8)

    def go(frame, n=600, rects=lambda t: [rect], shown=None, preset="default"):
        """跑 n 帧（60 fps），返回 (每帧之后累计的推理窗数, stats)。"""
        inp = I.Inpainter(I.PRESETS[preset], Zero(), 60.0, "cpu")
        tiles = []
        for t in range(n):
            rs = rects(t)
            inp(frame(t), rs, shown(t) if shown else rs)
            tiles.append(inp.stats["tiles"])
        return tiles, inp.stats

    tiles, st = go(lambda t: base)
    tiles_hq, st_hq = go(lambda t: base, preset="hq")
    check("完全静止 10 s：每组只推理一次；每次到期都判静止、重新计时（default 每 20 帧一次共 29 次，hq 每 12 帧一次共 49 次）",
          (tiles[-1], st["still"], tiles_hq[-1], st_hq["still"]) == (1, 29, 1, 49), (tiles[-1], st["still"], tiles_hq[-1], st_hq["still"]))

    def typed(t):                                               # 打字机：底板里的字 2 s 内逐帧露出来（黑块逐帧变宽）；第 400 帧起字下面一小块（900 px）变黑
        img = base.copy()
        img[820:880, 210:210 + 6 * min(t, 119)] = 0
        if t >= 400:
            img[882:900, 600:650] = 0
        return img
    tiles, _ = go(typed, shown=lambda t: [(200, 800, min(1000, 216 + 6 * t), 900)])
    check("打字机：露字期间（要抹的部分在长，到第 131 帧）和之后 2 个到期周期内这块底板不进静止判据，不重补；之后重新比，第 400 帧的变化当帧到期就重补",
          (tiles[399], tiles[400], tiles[-1]) == (1, 2, 2), (tiles[399], tiles[400], tiles[-1]))

    lines = [(200, 800, 1000, 850), (200, 860, 1000, 900)]     # 两行一组：第一行早就露完，第二行在露字

    def typed2(t):
        img = base.copy()
        img[865:895, 210:210 + 4 * min(t, 190)] = 0
        if t >= 30:
            img[810:840, 300:330] = 0                           # 第一行里一小块变了：900 px，超过整组底板面积的 0.2%
        return img
    tiles, _ = go(typed2, n=200, rects=lambda t: lines, shown=lambda t: [lines[0], (200, 860, min(1000, 210 + 4 * t), 900)])
    check("只跳过正在露字的那块底板：同组里早就露完的那一行变了，下次到期（第 40 帧）照常重补", (tiles[39], tiles[40], tiles[-1]) == (1, 2, 2),
          (tiles[39], tiles[40], tiles[-1]))

    def drift(t):                                               # 底板内部每 4 帧整体变暗 1：每次到期只比上一次多变 5
        img = base.copy()
        img[800:900, 200:1000] = 100 + t // 4
        return img
    tiles, _ = go(drift)
    check("底板内部缓慢渐变：跟上次重补那一帧比、累计超过门才重补（第 0、80、…、560 帧共 8 次；参照若逐次滚动就一次也不补）", tiles[-1] == 8, tiles[-1])

    def block(size):
        def f(t):
            img = base.copy()
            if t >= 30:
                img[820:820 + size, 300:300 + size] = 0
            return img
        return f
    big, _ = go(block(30))                                      # 900 px，底板面积 80000 px 的 1.1%
    small, _ = go(block(8))                                     # 64 px，0.08%
    check("底板内部一小块变了：超过 0.2% 的在下次到期（第 40 帧）重补，不到 0.2% 的不补", (big[39], big[40], big[-1], small[-1]) == (1, 2, 2, 1),
          (big[39], big[40], big[-1], small[-1]))

    rng = np.random.default_rng(0)
    noise = [np.clip(base.astype(np.int16) - rng.integers(0, 13, base.shape, dtype=np.int16), 0, 255).astype(np.uint8) for _ in range(4)]
    tiles, _ = go(lambda t: noise[t % 4], n=200)
    check("只有编码噪声那样的大面积小差（逐像素 ≤ 12）：判静止，只推理一次", tiles[-1] == 1, tiles[-1])

    two = lambda t: [(200, 800, 1000, 850), (200, 860, 600 if t < 30 else 700, 900)]   # 外接矩形不变，下面那块变宽
    tiles, _ = go(lambda t: base, rects=two, n=200)
    check("外接矩形不变、组里某块底板变了大小：下次到期（第 40 帧）重补", (tiles[39], tiles[40], tiles[-1]) == (1, 2, 2), (tiles[39], tiles[40], tiles[-1]))

    def ring(t):                                                # 底板内部不动，第 30 帧起外面整体变暗一大截
        img = base.copy() if t < 30 else np.full_like(base, 128)
        img[800:900, 200:1000] = 100
        return img
    tiles, _ = go(ring, n=60)
    check("每帧的上下文判据仍先判：底板内部不动、外圈第 30 帧大变，当帧重补，不等到期", (tiles[29], tiles[30]) == (1, 2), (tiles[29], tiles[30]))

    def ring_drift(t):                                          # 底板内部不动，外圈每 6 帧变暗 1，单帧远在上下文门以内
        img = np.full_like(base, 200 - t // 6)
        img[800:900, 200:1000] = 100
        return img
    tiles, st = go(ring_drift)
    check("判静止后上下文的参照（old.sig）不换：外圈缓慢漂移累计超门照样重补（这段 600 帧里 10 次以上；换了就一次也不补）",
          tiles[-1] > 10 and st["still"] > 0, (tiles[-1], st["still"]))

    def step(dv):                                               # 第 10 帧起底板内部整体亮 dv
        def f(t):
            img = base.copy()
            img[800:900, 200:1000] = 100 + (dv if t >= 10 else 0)
            return img
        return f
    at16, _ = go(step(16), n=30)
    at17, _ = go(step(17), n=30)
    check("明显变化是严格大于 16：整块差 16 判静止，差 17 在到期（第 20 帧）重补", (at16[-1], at17[19], at17[20]) == (1, 1, 2), (at16[-1], at17[19], at17[20]))

    def late(t):                                                # 要抹的部分第 60 帧就展开完，字却到第 90 帧才出完（字比涂抹区晚出）
        img = base.copy()
        img[820:880, 210:210 + 8 * min(t, 90)] = 0
        return img
    tiles, _ = go(late, n=200, shown=lambda t: [(200, 800, min(1000, 210 + 13 * t), 900)])
    check("涂抹区展开停下之后字还在晚出：2 个到期周期的保留期内不重补（保留期写成 0 就会在第 80 帧补）", tiles[-1] == 1, tiles[-1])

    class Gen:                                                  # 第 k 次推理输出整块 20·k：看得出显示的是哪一次生成
        def __init__(self):
            self.k = 0

        def run(self, _, feed):
            self.k += 1
            return [np.full_like(feed["image"], 20.0 * self.k)]
    inside = lambda o: sorted({int(v) for q in lines for v in np.unique(o[q[1] + 2:q[3] - 2, q[0] + 2:q[2] - 2])})   # noqa: E731  只看底板里；缩小 2 倍放大回来，边上一圈混进原图
    still_inp, two_inp = I.Inpainter(I.PRESETS["default"], Gen(), 60.0, "cpu"), I.Inpainter(I.PRESETS["default"], Gen(), 60.0, "cpu")
    for t in range(300):
        a_out = still_inp(base, [rect], [rect])
        b_out = two_inp(typed2(t), lines, [lines[0], (200, 860, min(1000, 210 + 4 * t), 900)])
        if t == 39:                                             # 第二行这时还没露完（没露的地方是原图），只看第一行
            q = lines[0]
            before = sorted({int(v) for v in np.unique(b_out[q[1] + 2:q[3] - 2, q[0] + 2:q[2] - 2])})
    check("显示的补丁始终是同一次生成的一整块：静止 5 s 一直是第 1 次生成；重补后渐变走完只剩第 2 次生成，没有两次生成拼在一起",
          (inside(a_out), before, inside(b_out)) == ([20], [20], [40]), (inside(a_out), before, inside(b_out)))

    def back(t):                                                # 第 36 帧起底板里一小块变了
        img = base.copy()
        if t >= 36:
            img[820:850, 300:330] = 0
        return img
    tiles, _ = go(back, n=80, rects=lambda t: [] if t == 30 else [rect],
                  shown=lambda t: [] if t == 30 else [(200, 800, 600, 900)] if t < 30 else [rect])
    check("底板消失一帧再出现：露字记录清空，出现那一帧不算露字，之后底板里的变化在到期（第 51 帧）照常重补",
          (tiles[30], tiles[31], tiles[50], tiles[51]) == (1, 2, 2, 3), (tiles[30], tiles[31], tiles[50], tiles[51]))

    slow = I.Inpainter(I.PRESETS["default"], Zero(), 3.0, "cpu")    # 3 fps：到期 = 1 帧
    for _ in range(30):
        slow(base, [rect], [rect])
    check("低帧率（到期 = 1 帧）的静止画面：每帧复查、判静止，整段只推理一次", (slow.n_age, slow.stats["tiles"], slow.stats["still"]) == (1, 1, 29),
          (slow.n_age, slow.stats["tiles"], slow.stats["still"]))

    small_frame = np.full((720, 1280, 3), 255, np.uint8)
    inp = I.Inpainter(I.PRESETS["default"], Zero(), 60.0, "cpu")
    for _ in range(300):
        inp(small_frame, [(130, 530, 670, 600)], [(130, 530, 670, 600)])
    check("720p 的静止画面：整段只推理一次", inp.stats["tiles"] == 1, inp.stats["tiles"])


def t_inpaint_carry() -> None:
    """修补器换行时接着用上一块补丁（`Inpainter.carry`）：什么时候接着用、怎么接、什么时候照现行整块重补。
    推理换成假会话：第 k 窗输出整块"窗里掩码外像素的均值 + step·(k − 1)"（补出来的和周围同色，又看得出是哪一次生成）；
    画面是一片灰，这一刻的底板里画一条黑的"字"；记下每次推理的帧号、组、掩码、图。"""
    print("阶段 5：修补器换行时接着用")
    import inspect
    import textwrap
    import numpy as np
    from flowocr.burn import inpaint as I

    class Fill:
        def __init__(self, step):
            self.k, self.step = 0, step

        def run(self, _, feed):
            self.k += 1
            img, m = feed["image"][0], feed["mask"][0, 0] < 0.5
            v = float(img[:, m].mean()) * 255 if m.any() else 128.0
            return [np.full_like(feed["image"], round(v) + self.step * (self.k - 1))]

    def spy(base):
        class Spy(base):
            def infer(self, img, mask, boxes):
                self.calls.append((self.stats["frames"] - 1, [tuple(b) for b in boxes], mask.copy(), img.copy()))
                return super().infer(img, mask, boxes)
        return Spy

    def go(rects, n, frame=None, cls=I.Inpainter, preset="default", keep=(), size=(1080, 1920), step=4.0):
        """逐帧跑 n 帧（60 fps，要抹的部分 = 整块底板）；返回 (修补器, {帧号: 输出})。frame(t) 给底图（默认一片 128 灰），再在这一刻的底板里画字。"""
        inp = spy(cls)(I.PRESETS[preset], Fill(step), 60.0, "cpu")
        inp.calls = []
        outs = {}
        for t in range(n):
            img = np.full((*size, 3), 128, np.uint8) if frame is None else frame(t)
            for x0, y0, x1, y1 in rects(t):
                img[y0 + (y1 - y0) // 3:y1 - (y1 - y0) // 3, x0 + 8:x1 - 8] = 0
            o = inp(img, rects(t), rects(t))
            if t in keep:
                outs[t] = o
        return inp, outs

    def val(o, r, k=4):                                         # 底板里面（去掉边上 k px：缩小 2 倍放大回来，边上混进原图）的取值
        return sorted({int(v) for v in np.unique(o[r[1] + k:r[3] - k, r[0] + k:r[2] - k])})

    def bg(v, extra=None):                                      # 整帧一片 v(t) 灰，extra(img, t) 再改一点
        def f(t):
            img = np.full((1080, 1920, 3), v(t), np.uint8)
            if extra is not None:
                extra(img, t)
            return img
        return f

    def frames(inp):
        return [c[0] for c in inp.calls]

    def carried(inp):
        return inp.stats["carried"] + inp.stats["carried_incr"]

    def mutant(*edits, name="carry"):
        """把 `Inpainter.<name>` 的源码按 (原文, 换成) 逐条改掉的变异体。"""
        src = inspect.getsource(getattr(I.Inpainter, name))
        for old, new in edits:
            assert src.count(old) == 1, old
            src = src.replace(old, new)
        ns = dict(vars(I))
        exec(textwrap.dedent(src), ns)
        return type("Mutant", (I.Inpainter,), {name: ns[name]})

    class Off(I.Inpainter):
        def carry(self, *a):
            return None

    def const(name, v):                                         # 临时改模块常量
        class Ctx:
            def __enter__(self):
                self.old = getattr(I, name)
                setattr(I, name, v)

            def __exit__(self, *e):
                setattr(I, name, self.old)
        return Ctx()

    A, B, C = (200, 800, 1000, 850), (200, 860, 1000, 900), (1100, 700, 1500, 740)   # A、B 同组（隔 10 px 的行间缝），C 自成一组、在 B 的推理窗里
    swap = lambda t: [A, C] if t < 3 else [A, B, C] if t < 6 else [B, C]             # noqa: E731  第 3 帧来了新行 B，第 6 帧旧行 A 收起

    def basic(cls=I.Inpainter, preset="default"):
        inp, o = go(swap, 8, cls=cls, preset=preset, keep=(2, 3, 5, 6))
        m3 = next((c for c in inp.calls if c[0] == 3), None)
        inc_ok = m3 is not None and bool(m3[2][B[1]:B[3], B[0]:B[2]].all() and m3[2][C[1]:C[3], C[0]:C[2]].all() and not m3[2][A[1]:A[3], A[0]:A[2]].any())
        return inp, o, inc_ok

    inp, o, inc_ok = basic()                                    # 第 0 帧 A 组是第 1 次生成（128）、C 组第 2 次；第 3 帧只补 B，第 3 次生成（136）
    check("换行、背景没变：新行出现时只补新增部分（推理的掩码只有新行和别组的底板，旧行贴回上一块），旧行收起时直接裁上一块、不推理；"
          "旧行那块前后逐像素相同",
          (frames(inp), inc_ok, val(o[2], A), val(o[3], A), val(o[3], B), val(o[5], B), val(o[6], B), inp.stats["carried_incr"], inp.stats["carried"])
          == ([0, 3], True, [128], [128], [136], [136], [136], 1, 1),
          (frames(inp), inc_ok, val(o[2], A), val(o[3], A), val(o[3], B), val(o[6], B), inp.stats))
    m3 = next(c for c in inp.calls if c[0] == 3)
    check("增量补给模型的图：旧行那块是上一块补丁，不是原图（字）", val(m3[3], A) == [128], val(m3[3], A))
    inp, _, _ = basic(Off)
    check("守卫会响：关掉接着用时，新行出现、旧行收起各整块重补一次", frames(inp) == [0, 3, 6], frames(inp))
    _, _, inc_ok = basic(mutant(("src, m = img.copy(), mask.copy()", "src, m = img.copy(), np.zeros_like(mask)"),
                                ("m[y0:y1, x0:x1][held] = False", "m[y0:y1, x0:x1][new] = True")))
    check("守卫会响：增量补的掩码漏掉别组的底板（原文露给模型）时被查出来", not inc_ok)
    inp, _, _ = basic(preset="hq")
    check("hq 档（不缩小）：同样只补新增部分、收起时裁上一块", (frames(inp), inp.stats["carried_incr"], inp.stats["carried"]) == ([0, 3], 1, 1),
          (frames(inp), inp.stats))
    k = 2 / 3                                                   # 720p：坐标按 2/3 缩，修补器内部换回等效 1080p
    sc = lambda r: tuple(round(v * k) for v in r)               # noqa: E731
    inp, _ = go(lambda t: [sc(r) for r in swap(t)], 8, size=(720, 1280))
    check("720p：同样只补新增部分、收起时裁上一块", (len(inp.calls), inp.stats["carried_incr"], inp.stats["carried"]) == (2, 1, 1), (len(inp.calls), inp.stats))

    # 背景变了：照现行整块重补（第 3 帧的推理补整组 A ∪ B）
    whole = (A[0], A[1], B[2], B[3])

    def redo_at3(frame, cls=I.Inpainter):
        inp, _ = go(lambda t: [A] if t < 3 else [A, B], 5, frame=frame, cls=cls)
        c = next((c for c in inp.calls if c[0] == 3), None)
        return c is not None and c[1] == [whole]
    gap = lambda n: lambda img, t: img.__setitem__((slice(852, 855), slice(500, 500 + n)), 255) if t >= 3 else None   # noqa: E731  行间缝里亮一小块
    check("换行时外圈整体变了（亮了 32）：整块重补", redo_at3(bg(lambda t: 128 if t < 3 else 160)))
    check("换行时外圈只是整体微亮 8（逐像素不到明显变化的门，Lab 均差超门）：整块重补", redo_at3(bg(lambda t: 128 if t < 3 else 136)))
    check("换行时紧贴底板的行间缝里有 27 px 明显变化（整圈占比远不到 0.2%，32 px 分块里超过 20）：整块重补", redo_at3(bg(lambda t: 128, gap(9))))
    check("同样位置只有 18 px 变化（分块里不超过 20）：照样接着用", not redo_at3(bg(lambda t: 128, gap(6))))
    with const("CARRY_BLOCK", 10 ** 9):
        check("守卫会响：去掉分块门时行间缝的 27 px 变化漏过、接着用", not redo_at3(bg(lambda t: 128, gap(9))))
    dots = lambda img, t: img.__setitem__((slice(None, None, 16), slice(None, None, 16)), 200) if t >= 3 else None   # noqa: E731  每 16 px 一个亮点
    check("换行时外圈零星的亮点（Lab 均差、每个 32 px 分块都在门内，但明显变化的像素占 0.39%）：整块重补", redo_at3(bg(lambda t: 128, dots)))
    with const("STILL_SHARE", 1.0):
        check("守卫会响：去掉占比门时零星亮点漏过、接着用", not redo_at3(bg(lambda t: 128, dots)))
    v = np.zeros((200, 300), bool)
    v[::9, ::9] = True                                          # 可比的像素零零星星，没有一个 1/8 的格全落在里面
    z = np.zeros((200, 300, 3), np.uint8)
    check("排除底板后没有可比的格：判成变了", not I.bg_same(z, z, v, 2.0) and not I.bg_same(z, z, np.zeros((200, 300), bool), 2.0))

    # 上一块怎么找
    inp, _ = go(lambda t: [(200, 800, 1000, 840), (200, 850, 400, 900)] if t < 3 else [(600, 860, 1000, 900)], 4)
    check("新底板和上一块的外接矩形相交、但和它的底板不相交：不接着用，整块重补", (frames(inp), carried(inp)) == ([0, 3], 0), (frames(inp), inp.stats))
    inp, _ = go(lambda t: [(200, 800, 1000, 840), (1200, 800, 1700, 840)] if t < 3 else [(200, 800, 1700, 840)], 4)
    check("上一帧有两块补丁都和这组相交：不接着用", carried(inp) == 0, inp.stats)
    inp, _ = go(lambda t: [(200, 600, 600, 900)] if t < 3 else [(200, 600, 600, 900), (200, 850, 600, 1000)], 4)   # 两块并起来超过组高，各自一组
    check("上一块被外接矩形相同的组续用了：别的组不拿它接着用", (frames(inp), carried(inp)) == ([0, 3], 0), (frames(inp), inp.stats))

    # 窄条：移动的底板、外扩几 px
    def sliver(before, after):
        inp, _ = go(lambda t: [before] if t < 3 else [after], 4)
        return carried(inp)
    cases = {"平移 2 px": (A, (202, 800, 1002, 850)), "左扩 6 px、下扩 4 px": (A, (194, 800, 1000, 854)),
             "贴着画面右边平移 4 px": ((1000, 800, 1916, 850), (1004, 800, 1920, 850))}
    got = {k: sliver(*v) for k, v in cases.items()}
    check("新增部分只是几 px 的窄条（平移、外扩，含贴着外接矩形边和画面边的）：不接着用", not any(got.values()), got)
    with const("CARRY_SOLID", 0.0):
        check("守卫会响：去掉窄条门时平移 2 px 的底板也接着用", sliver(*cases["平移 2 px"]) == 1)

    # 拼缝自检：增量补和保留部分的交界
    B2 = (200, 850, 1000, 900)                                 # 和 A 紧挨着
    inp, _ = go(lambda t: [A] if t < 3 else [A, B2], 4, step=40.0)
    check("增量补和保留部分紧挨着、补出来的比上一块亮 40（纯色上的硬缝）：拼缝自检不过，整块重补",
          (inp.stats["carry_seam_redo"], inp.stats["carried_incr"], [c[1] for c in inp.calls if c[0] == 3][-1]) == (1, 0, [(200, 800, 1000, 900)]), inp.stats)
    inp, _ = go(lambda t: [A] if t < 3 else [A, B2], 4, step=0.0)
    check("紧挨着、补出来的和上一块接得上：拼缝自检通过", (inp.stats["carry_seam_redo"], inp.stats["carried_incr"]) == (0, 1), inp.stats)
    inp, _ = go(lambda t: [A] if t < 3 else [A, B], 4, step=40.0)
    check("补出来的比上一块亮 40、但中间隔着行间缝（没有交界）：拼缝自检通过", (inp.stats["carry_seam_redo"], inp.stats["carried_incr"]) == (0, 1), inp.stats)
    ramp = np.repeat(np.repeat(np.arange(0, 200, 2, dtype=np.uint8)[None, :, None], 64, 0), 3, 2)
    a_, b_ = np.zeros((64, 100), bool), np.zeros((64, 100), bool)
    a_[:, :50], b_[:, 50:] = True, True
    step_img = ramp.copy()
    step_img[:, 50:] += 30
    check("拼缝的超额跳变：纹理照常延续的交界是 0，纹理上叠一道 30 的台阶就看得出", (I.seam(ramp, a_, b_), I.seam(step_img, a_, b_)) == (0.0, 30.0),
          (I.seam(ramp, a_, b_), I.seam(step_img, a_, b_)))

    # 拼缝自检：补丁和露出来的原图的交界（上一块补的时候那里还遮着）
    L = (200, 770, 400, 800)                                   # A 上面紧挨着一块底板（同组），盖着一个亮的标志；第 3 帧这块底板收起，标志露出来
    logo = bg(lambda t: 128, lambda img, t: img.__setitem__((slice(770, 800), slice(200, 400)), 250))
    inp, _ = go(lambda t: [L, A] if t < 3 else [A], 5, frame=logo)
    check("旧底板收起、露出来的原图（亮标志）和接着用的补丁接不上：整块重补", (frames(inp), inp.stats["carry_reveal"], carried(inp)) == ([0, 3], 1, 0),
          (frames(inp), inp.stats))
    inp, _ = go(lambda t: [L, A] if t < 3 else [A], 5)
    check("露出来的是和周围一样的背景：接着用（直接裁）", (frames(inp), inp.stats["carried"]) == ([0], 1), (frames(inp), inp.stats))
    inp, _ = go(lambda t: [L, A] if t < 3 else [A], 5, frame=logo,
                cls=mutant(("if reveal_seam(p, box, nm, img, mask, par.box, par.rmask) > CARRY_SEAM:", "if False:")))
    check("守卫会响：去掉露出来的交界的自检时，标志旁边留着上一块补丁", carried(inp) == 1, inp.stats)

    # mask 一类（外接矩形不变、组里某块底板变了大小）
    two = lambda t: [A, (200, 860, 600 if t < 3 else 700, 900)]   # noqa: E731
    inp, o = go(two, 22, keep=(19, 20), step=5.0)
    check("外接矩形不变、组里某块底板变宽：到期（第 20 帧）只补变宽的那截（第 2 次生成 133），其余逐像素是上一块",
          (frames(inp), inp.stats["carried_incr"], val(o[20], A), val(o[20], (200, 860, 600, 900)), val(o[20], (600, 860, 700, 900)))
          == ([0, 20], 1, [128], [128], [133]), (frames(inp), inp.stats, val(o[20], A), val(o[20], (600, 860, 700, 900))))
    inp, o = go(two, 22, frame=bg(lambda t: 128, gap(9)), keep=(20,), step=28.0)
    a20 = val(o[20], A)
    check("mask 一类判据没过（行间缝里亮了一小块）：照现行整块重补、带渐变（第一帧新的只占 1/7：128 → 156 的第一步是 132）",
          (frames(inp), a20) == ([0, 20], [132]), (frames(inp), a20))

    # ctx、age 两类重补不走接着用
    inp, _ = go(lambda t: [A], 5, frame=bg(lambda t: 128 if t < 3 else 160))
    check("每帧的上下文超门（外圈变亮）：整块重补，不试接着用", (frames(inp), inp.calls[-1][1], carried(inp)) == ([0, 3], [A], 0), (frames(inp), inp.stats))
    inp, _ = go(lambda t: [A], 22, frame=bg(lambda t: 128, lambda img, t: img.__setitem__((slice(810, 818), slice(300, 400)), 255) if t >= 3 else None))
    check("到期时底板内部变了：整块重补，不试接着用", (frames(inp), inp.calls[-1][1], carried(inp)) == ([0, 20], [A], 0), (frames(inp), inp.stats))

    # 接着用来的补丁到期时底板里出字：周围没变就不重补；周围变了、或不是接着用来的，照现行重补
    inside = lambda img, t: img.__setitem__((slice(870, 890), slice(500, 600)), 255) if t >= 10 else None   # noqa: E731  第 10 帧起 B 里出一块字
    inp, _ = go(swap, 30, frame=bg(lambda t: 128, inside))
    check("接着用来的补丁到期时底板里变了、周围和源头那一帧比没变：不重补（第 26 帧到期，参照换成这一刻的）",
          (frames(inp), inp.stats["carry_still"]) == ([0, 3], 1), (frames(inp), inp.stats))
    inp, _ = go(swap, 30, frame=bg(lambda t: 128, lambda img, t: (inside(img, t), gap(9)(img, t) if t >= 10 else None)))
    check("同上，但行间缝里同时亮了一小块（周围变了）：到期照现行重补", (frames(inp)[-1], inp.stats["carry_still"]) == (26, 0), (frames(inp), inp.stats))
    inp, _ = go(lambda t: [A], 22, frame=bg(lambda t: 128, lambda img, t: img.__setitem__((slice(810, 818), slice(300, 400)), 255) if t >= 3 else None),
                cls=mutant(('if how == "age" and old.carried and', 'if how == "age" and'), name="at_ref"))
    check("守卫会响：把这条用到新补的补丁上时，新补的补丁到期底板里变了也不重补（上面「到期时底板内部变了」那条同一个场景）", frames(inp) == [0], frames(inp))

    # 一串接着用：和源头那一帧比，排除源头那一帧和这一帧的底板
    A0, A1, B3 = (200, 800, 1000, 860), (200, 800, 1000, 840), (200, 870, 1000, 910)   # 第 3 帧旧行变矮、来了新行，第 6 帧旧行收起
    chain = lambda t: [A0] if t < 3 else [A1, B3] if t < 6 else [B3]                     # noqa: E731
    drift = bg(lambda t: 128 if t < 3 else 131 if t < 6 else 135)                       # 每一步都在门内，第 6 帧和源头（第 0 帧）比超了
    inp, _ = go(chain, 7, frame=drift)
    check("一串接着用时缓慢的变化和源头那一帧比：累积超门就整块重补（第 6 帧）", (frames(inp), inp.stats["carried_incr"], inp.stats["carried"]) == ([0, 3, 6], 1, 0),
          (frames(inp), inp.stats))
    inp, _ = go(chain, 7, frame=drift, cls=mutant(("par.org, par.orects, p, prev=prev", "img, rects, p, prev=prev")))
    check("守卫会响：源头换成每次接着用的那一帧时，累积的变化漏过", frames(inp) == [0, 3], frames(inp))
    text = bg(lambda t: 128, lambda img, t: img.__setitem__((slice(845, 858), slice(300, 900)), 0) if t < 3 else None)   # 旧行下半截的字只在第 0–2 帧
    inp, _ = go(chain, 7, frame=text)
    check("排除的是源头那一帧和这一帧的底板：源头那一帧有字、后来不是底板的地方不算变化，一串接着用到底", (frames(inp), inp.stats["carried"]) == ([0, 3], 1),
          (frames(inp), inp.stats))
    inp, _ = go(chain, 7, frame=text, cls=mutant(("""        for q in par.orects:
            if (o := overlap(box_of(q), r)) is not None:
                part(valid, r, o)[:] = False
""", """        part(valid, r, par.box)[:] &= ~par.rmask
"""), name="outside_same"))
    check("守卫会响：排除改成上一块的底板时，源头那一帧的字被当成背景变了", frames(inp) == [0, 3, 6], frames(inp))

    # 渐变中接着用
    lit = bg(lambda t: 128 if t < 5 else 160)                   # 第 5 帧外圈变亮：上下文超门重补（第 2 次生成 164），从校过色的旧补丁渐变过去
    _, ref = go(lambda t: [A], 8, frame=lit, keep=(7,))         # 不换行时第 7 帧旧行那块的样子
    inp, o = go(lambda t: [A] if t < 7 else [A, B], 13, frame=lit, keep=(7, 12))
    check("渐变中换行：旧行那块接着渐变（和不换行时同一帧逐像素相同），新行直接是新补的（第 3 次生成 168）、没有原图透出来；渐变走完只剩第 2 次生成",
          (frames(inp), val(o[7], A) == val(ref[7], A) and len(val(o[7], A)) == 1, val(o[7], B), val(o[12], A)) == ([0, 5, 7], True, [168], [164]),
          (frames(inp), val(o[7], A), val(ref[7], A), val(o[7], B), val(o[12], A)))
    Bd = (200, 895, 1000, 935)                                 # B 往下挪到隔开 45 px：一组拆成两组
    _, ref = go(lambda t: [A, B], 8, frame=lit, keep=(7,))
    inp, o = go(lambda t: [A, B] if t < 7 else [A, Bd], 8, frame=lit, keep=(7,))
    check("渐变中一组拆成两组：各自从上一块接着渐变（两组的重叠部分都和不拆时同一帧相同），新增部分是新补的",
          (inp.stats["carried"], inp.stats["carried_incr"], val(o[7], A) == val(ref[7], A), val(o[7], (200, 892, 1000, 903)) == val(ref[7], A),
           val(o[7], (200, 905, 1000, 935))) == (1, 1, True, True, [168]),
          (inp.stats, val(o[7], A), val(o[7], (200, 892, 1000, 903)), val(ref[7], A), val(o[7], (200, 905, 1000, 935))))


def t_burn_chain() -> None:
    """`flowocr-render --burn`：叠加预设写完接着烧（新 `default` 烧主轨那份）；只配叠加预设和 `default`；
    inpainting 替要烧的那份带 plate_src=erase、拒收取色（出文件之前就报）。"""
    print("阶段 5：阶段 3 的 --burn 连跑")
    import numpy as np
    from flowocr.artifacts import tracksio
    from flowocr.burn import inpaint as I
    from flowocr.output import render as R

    class Zero:
        def run(self, _, feed):
            return [np.zeros_like(feed["image"])]
    with tempfile.TemporaryDirectory() as td, patch.object(I, "session", lambda *a: Zero()), \
            patch.object(I, "backend_of", lambda b="auto": ("cpu", "")):
        d = Path(td)
        video = d / "v.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:r=30:d=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)], check=True)
        tp = d / "t-tracks.json"
        tracksio.dump(tp, with_main({"meta": {}, "frame_us": 500_000, "size": [320, 180],
                           "provenance": {"main_track": "r00", "video": str(video)},
                           "regions": [{"index": 0, "align": "center", "align_how": {"by": "none"}}],
                           "events": [{"id": 0, "region": 0, "t_start": 500_000, "t_end": 1_500_000, "text": "台词", "flags": [],
                                       "box": [100, 140, 220, 165]}],
                           "tracks": [{"id": "r00", "kind": "region", "region": 0, "label": "subtitle", "srt": "t-region00-subtitle.srt",
                                       "cues": [{"id": "c0", "t_start": 500_000, "t_end": 1_500_000, "events": [0]}]}]}))

        def dims(p):
            return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                                   "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout.strip()
        rc = R.main([str(tp), "--outdir", str(d / "a"), "--burn", "plate"])
        made = sorted(p.name for p in (d / "a").iterdir())
        check("--burn plate：default 的五个文件都写、烧的是主轨那份（tracks.burn.mp4，按源尺寸），底板默认按预设（不改成 plate=src）",
              rc == 0 and made == ["tracks-all.ass", "tracks-all.script.ass", "tracks.ass", "tracks.burn.mp4", "tracks.script.ass", "tracks.srt"]
              and dims(d / "a" / "tracks.burn.mp4") == "320,180"
              and "plate=src" not in (d / "a" / "tracks.ass").read_text(encoding="utf-8-sig"), made)

        def typeset_info(p):
            txt = p.read_text(encoding="utf-8-sig")
            return txt, next(ln for ln in txt.splitlines() if ln.startswith("FlowOCR Typeset:")).split()
        rc = R.main([str(tp), "--outdir", str(d / "b"), "--burn", "inpaint"])
        final, info = typeset_info(d / "b" / "tracks.ass")
        wide, info_all = typeset_info(d / "b" / "tracks-all.ass")
        check("--burn inpaint：没给 plate / plate_src 时给主轨那份带上 plate_src=erase（不画底板、写擦除标记），烧它、出 tracks.inpaint.mp4；"
              "全部轨那份照常带底板、不带擦除模式",
              rc == 0 and "erase" in info and "plate=none" in info and "\nComment:" in final and "fo-fx|erase" in final
              and "fo-fx|plate" not in final and (d / "b" / "tracks.inpaint.mp4").is_file()
              and "erase" not in info_all and "fo-fx|erase" not in wide, sorted(p.name for p in (d / "b").iterdir()))
        rc = R.main([str(tp), "--outdir", str(d / "e"), "--burn", "plate", "--opt", "plate_src=erase"])
        both = [typeset_info(d / "e" / n)[1] for n in ("tracks.ass", "tracks-all.ass")]
        check("用户自己给 plate_src=erase 加 --burn plate：两份叠加都是擦除模式（用户给的选项两份都给）",
              rc == 0 and all("erase" in i for i in both) and (d / "e" / "tracks.burn.mp4").is_file(), both)
        rc = R.main([str(tp), "--outdir", str(d / "f"), "--preset", "default_all", "--burn", "inpaint"])
        check("单个叠加预设加 --burn inpaint：照旧给它带 plate_src=erase、烧它",
              rc == 0 and "erase" in typeset_info(d / "f" / "tracks-all.ass")[1] and (d / "f" / "tracks-all.inpaint.mp4").is_file())
        check("--burn 配非叠加预设、inpainting 配 plate_color=on：报错，一个文件都不写",
              raises(lambda: R.main([str(tp), "--outdir", str(d / "c"), "--preset", "script", "--burn", "plate"]), SystemExit)
              and raises(lambda: R.main([str(tp), "--outdir", str(d / "c"), "--burn", "hq", "--opt", "plate_color=on"]), SystemExit)
              and not (d / "c").exists())
