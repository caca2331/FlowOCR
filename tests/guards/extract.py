"""提取层（run_ocr2、解码、推理服务、复用判据、帧网格）的守卫。"""
from __future__ import annotations

import importlib  # noqa: F401
import inspect  # noqa: F401
import json  # noqa: F401
import subprocess  # noqa: F401
import sys  # noqa: F401
import tempfile  # noqa: F401
from pathlib import Path  # noqa: F401

from guards._common import *  # noqa: F401,F403

import contextlib as _contextlib
import functools as _functools


@_contextlib.contextmanager
def on_platform(system: str, machine: str):
    """把 `platform.system` / `machine` 换成假的（`hwdecode.apple_silicon`、`ocr_args.gpu_ep`、`coreml_ep.apple_silicon` 都读它）：
    按平台分支的代码在哪台机器上都测得到每一支。"""
    import platform
    from unittest import mock
    with mock.patch.object(platform, "system", lambda: system), mock.patch.object(platform, "machine", lambda: machine):
        yield


def as_windows(fn):
    """装饰守卫：整个守卫按 Windows（x86-64）跑。测 NVIDIA 那条路（CUDA EP、TensorRT、半精度 det）的守卫用它，
    Apple silicon 上解析参数时就拦掉的值（`--backend trt` 等）在这些守卫里照样测得到。"""
    @_functools.wraps(fn)
    def run(*a, **k):
        with on_platform("Windows", "AMD64"):
            return fn(*a, **k)
    return run


def t_shm_attach_untracked() -> None:
    """挂接别人建的共享内存段，挂接方退出不能把段带走（2026-10-17 WSL 上的 Linux 试跑）：POSIX 上 CPython 3.12 挂接也登记进
    挂接方的 resource_tracker，挂接方一退就 unlink 掉、打 leaked 警告。管线侧（`childproc.attach_shm`）和 ORT 服务侧
    （`ort_server.attach_shm`，那边不 import flowocr、另写一份）各核一次：子解释器挂上就退，段还在、建的一方 unlink 得掉、子进程没警告。"""
    print("共享内存挂接不登记")
    import subprocess
    from multiprocessing import shared_memory
    from pathlib import Path

    from flowocr.extract import childproc
    srv = Path(childproc.__file__).with_name("ort_server.py")     # 不 import：它顶层就拉 onnxruntime
    for what, code in (("childproc", "from flowocr.extract.childproc import attach_shm"),
                       ("ort_server", f"import importlib.util as u; s = u.spec_from_file_location('srv', {str(srv)!r}); "
                                      "m = u.module_from_spec(s); s.loader.exec_module(m); attach_shm = m.attach_shm")):
        seg = shared_memory.SharedMemory(create=True, size=4096)
        try:
            r = subprocess.run([sys.executable, "-c", f"{code}; m = attach_shm({seg.name!r}); m.buf[0] = 7; m.close()"],
                               capture_output=True, text=True, timeout=60)
            again = shared_memory.SharedMemory(name=seg.name)      # 段还在（挂接方没把它 unlink 掉）
            ok = r.returncode == 0 and again.buf[0] == 7 and "leaked" not in r.stderr
            again.close()       # 同一进程对同一个名字只登记一次（建的时候），下面 unlink 撤掉；这里再撤 tracker 会报 KeyError
        finally:
            seg.close()
            seg.unlink()
        check(f"{what}：挂接方退出后段还在、建的一方 unlink 得掉、挂接方没有 resource_tracker 警告", ok, r.stderr[-300:])


def t_ort_attachment_cancel_close() -> None:
    """取消 socket 后发送 bye 会失败，但缓冲流和 socket 仍须分别关闭。"""
    import socket
    from flowocr.extract.ortclient import OrtClient
    client,peer=socket.socketpair()
    cli=OrtClient.__new__(OrtClient)
    cli.shared=True
    cli.sock=client
    cli.f=client.makefile('rwb')
    cli.shm=None
    try:
        client.shutdown(socket.SHUT_RDWR)
        cli.close()
        check('ORT 附着连接取消后实际关闭两个句柄',cli.f.closed and client.fileno()==-1)
    finally:
        peer.close()
        cli.close()


def t_edge_completion_at_timeout() -> None:
    """完成和原始错误在超时边界到达时，不能被看门狗覆盖。"""
    from flowocr.extract import edge_proc as EP
    from unittest.mock import patch
    from types import SimpleNamespace

    for event in ("finished", "error", "progress", "slow_batch", "stalled"):
        class CV:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def wait(self, *args):
                if event == "finished": p.stats = {"finished": True}
                elif event == "error": p.error = "original error"
                elif event == "progress": p.done_seq += 1
                elif event == "slow_batch": p.work_progress += 1
        p = SimpleNamespace(cv=CV(), done_seq=0, work_progress=0, stats=None, error=None, stall_sec=60)
        with patch.object(EP.time, "perf_counter", side_effect=[0, 61, 122, 183]):
            EP.EdgeProxy._wait(p, lambda: p.stats is not None or p.done_seq >= 2 or p.work_progress >= 2, "probe")
        check(f"edge timeout boundary: {event}",
              p.error is None if event in ("finished", "progress", "slow_batch") else
              p.error == "original error" if event == "error" else "没前进" in p.error)


def t_edge_work_messages() -> None:
    """真实窗内工作产生进度和证据；进度消息不能提前放行批次水位。"""
    import threading
    import numpy as np
    from types import SimpleNamespace
    from flowocr.extract import edge_proc as EP, edge_refine as ER
    from flowocr.extract.framegrid import AuxClock, Clock, SampleClock

    messages = []
    edge = ER.EdgeRefiner(start_us=0, width=16, height=16, scale=1, clock=AuxClock(Clock(60), SampleClock(30)),
                          ref_fps=60, thr=.98, ring_cap=32)
    edge.on_progress = lambda: messages.append(("progress",))
    edge.on_done = lambda seq: messages.append(("done", seq))
    ref = EP.RowRef(1, messages.append)
    us = lambda i: round(i * 1e6 / 60)
    try:
        for i in range(24):
            edge.ring.push(us(i), np.zeros((16, 16), np.uint8))
        edge.ring.close()
        edge.sample(0, us(0), [(1, ref, [2, 2, 14, 14], "文字", "new")], [])
        edge.sample(1, us(2), [(1, ref, [2, 2, 14, 14], "文字", "same")], [])
        edge.sample(2, us(4), [], [(1, ref, [2, 2, 14, 14], "文字", us(2))])
        # Bounded join: a regression must fail the guard instead of hanging it.
        edge.q.put(("f", us(4)))
        edge.th.join(5)
        check("窗内工作线程完成且无异常", not edge.th.is_alive() and edge.error is None)
    finally:
        edge.abort()
        edge.th.join(1)
    messages.append(("fin", {"complete": True}))
    p = EP.EdgeProxy.__new__(EP.EdgeProxy)
    p.cv, p.rows = threading.Condition(), {1: ({}, 0)}
    p.done_seq, p.work_progress, p.stats, p.error = -1, 0, None, None
    seen = []
    pending = iter(messages)

    def recv():
        seen.append((p.done_seq, p.work_progress, set(p.rows[1][0].get("edge", {}))))
        return next(pending)

    p.conn = SimpleNamespace(recv=recv)
    p._recv()
    valid = True
    for i, msg in enumerate(messages[:-1]):
        before, after = seen[i], seen[i + 1]
        if msg[0] == "progress":
            valid &= before[0] == after[0] and after[1] == before[1] + 1
        if msg == ("done", 1):
            valid &= "on" in after[2]
        if msg == ("done", 2):
            valid &= "off" in after[2]
    check("实际工作产生 progress，证据先于 done，progress 不推进可落盘水位",
          valid and p.work_progress >= 3 and p.done_seq == 2 and p.error is None
          and set(p.rows[1][0]["edge"]) == {"on", "off"})


def t_reuse_probe() -> None:
    """按旧框补读（`ReuseV2.probe_targets` / `commit` 的 probes，gap-bridge 计划）：哪些断了的链补读、补读的文本落在补读行上。"""
    print("reuse_probe（按旧框补读）")
    import io
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.extract import ocr_args
    from flowocr.extract.reuse_v2 import ReuseV2

    box = [10, 10, 110, 30]

    def chain(text, *extra):
        """seq 0 上一个框真读成 text，返回 (v, 相关系数的开关)。"""
        st = {"corr": 1.0}
        args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused", *extra])
        v = ReuseV2(args, lambda a, b: st["corr"], lambda a, b: (0, 0), lambda c: (text, 0.99))
        dec, todo, assign = v.decide(0, np.zeros((40, 200), np.uint8), [box])
        v.commit(0, 0, [box], [[[10, 10], [110, 10], [110, 30], [10, 30]]], [(i, text, .99, 0) for i in todo],
                 set(todo), assign, lambda i: np.zeros((10, 10, 3), np.uint8), {}, False, io.StringIO())
        return v, st

    def targets(v, seq, boxes=()):
        dec, todo, assign = v.decide(seq, np.zeros((40, 200), np.uint8), list(boxes))
        return v.probe_targets(seq, list(boxes), assign)

    v, _ = chain("Return to Type")
    check("链断了、原位没有 det 框、像素还像：补读", len(targets(v, 1)) == 1)
    v, _ = chain("Return to Type")
    check("原位有 det 框（IoU ≥ --reuse-link-iou）：不补读（框变了归残片 / 合并块）", targets(v, 1, [[10, 10, 60, 30]]) == [])
    v, st = chain("Return to Type")
    st["corr"] = 0.1
    check("旧框处像素不像了（相关 < --reuse-probe-corr）：不补读", targets(v, 1) == [] and v.stats["probe_gated"] == 1)
    v, _ = chain("94")
    check("文本已知、不到 3 个字的链：不补读（阶段 2 不续 1–2 字的行）", targets(v, 1) == [])
    v, _ = chain("Return to Type")
    targets(v, 1), targets(v, 2)
    check("断了超过 --reuse-probe 个采样点：不再补读", targets(v, 3) == [])
    v, _ = chain("Return to Type", "--reuse-probe", "0")
    check("--reuse-probe 0：一次都不补读", targets(v, 1) == [])
    # 补读的读数（下标接在 det 框后面）落在补读行上，不落在 det 行上
    v, _ = chain("Return to Type")
    d2 = [[120, 10, 190, 30]]
    dec, todo, assign = v.decide(1, np.zeros((40, 200), np.uint8), d2)
    pt = v.probe_targets(1, d2, assign)
    v.commit(1, 500_000, d2, [[[120, 10], [190, 10], [190, 30], [120, 30]]], [(i, "Ammo", .99, 0) for i in todo],
             set(todo), assign, lambda i: np.zeros((10, 10, 3), np.uint8), {}, False, io.StringIO(),
             [(1, list(pt[0][0].box), pt[0][1])], {1: ("Return to Type", 0.97)})
    rows = v.buf[1]
    check("补读行带 probe、文本是补读读回来的；det 行照旧",
          [(r.get("probe", False), r["text"]) for r in rows] == [(False, "Ammo"), (True, "Return to Type")], rows)
    # 窗口 / 异步池那两路：stage1 只建补读行的骨架，文本按同一个下标（接在 det 框后面）在 stage2 回填
    v, _ = chain("Return to Type")
    dec, todo, assign = v.decide(1, np.zeros((40, 200), np.uint8), d2)
    pt = v.probe_targets(1, d2, assign)
    st = v.commit_stage1(1, 500_000, d2, [[[120, 10], [190, 10], [190, 30], [120, 30]]], [(i, "", 0.0, 0) for i in todo],
                         set(todo), assign, lambda i: np.zeros((10, 10, 3), np.uint8), {}, False,
                         [(1, list(pt[0][0].box), pt[0][1])])
    skeleton = [(r.get("probe", False), r["text"]) for r in v.buf[1]]
    v.commit_stage2(st, {0: ("Ammo", .99), 1: ("Return to Type", .97)}, io.StringIO())
    check("窗口模式：stage1 时补读行文本是空的，stage2 按下标回填，和同步那路落的一样",
          skeleton == [(False, ""), (True, "")]
          and [(r.get("probe", False), r["text"]) for r in v.buf[1]] == [(False, "Ammo"), (True, "Return to Type")],
          (skeleton, v.buf[1]))
    st = v.commit_stage1(2, 1_000_000, d2, [[[120, 10], [190, 10], [190, 30], [120, 30]]], [(0, "", 0.0, 0)],
                         {0}, {}, lambda i: np.zeros((10, 10, 3), np.uint8), {}, False, [(1, list(pt[0][0].box), pt[0][1])])
    v.commit_stage2(st, {0: ("Ammo", .99), 1: ("", 0.0)}, io.StringIO())
    out = io.StringIO()
    v.flush_all(out)
    wrote = [json.loads(x) for x in out.getvalue().splitlines()]
    check("落盘：补读读空的行不写，读到字的补读行和 det 行照写",
          [(r.get("probe", False), r["text"], r["t_us"]) for r in wrote]
          == [(False, "Return to Type", 0), (False, "Ammo", 500_000), (True, "Return to Type", 500_000),
              (False, "Ammo", 1_000_000)], wrote)
    # 文本还在途的链（窗口模式下首读还没回来）照样补读，不按"不到 3 个字"跳过：那时还不知道它多长
    args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused"])
    v = ReuseV2(args, lambda a, b: 1.0, lambda a, b: (0, 0), lambda c: ("94", 0.99))
    dec, todo, assign = v.decide(0, np.zeros((40, 200), np.uint8), [box])
    v.commit_stage1(0, 0, [box], [[[10, 10], [110, 10], [110, 30], [10, 30]]], [(i, "", 0.0, 0) for i in todo],
                    set(todo), assign, lambda i: np.zeros((10, 10, 3), np.uint8), {}, False)
    pending = [c.text_pending for c in v.live]
    check("文本还在途的链（窗口模式）照样补读", pending == [True] and len(targets(v, 1)) == 1, (pending, v.stats))


def t_obs_det_score() -> None:
    """obs 行的检测分数 `det_score`（可选字段，下游不读）：写 obs 的两处（`run_ocr2` 旧复用路径、`reuse_v2.commit_stage1`）都经
    `reuse_v2.det_fields` 取框本身的字段，生产路径把这一帧的分数传进去；沿用上一帧读数的行写这一帧这个框的分；`det_stream` 把检测器给的
    `(多边形, 分数)` 原样交下去。"""
    print("obs 的 det_score")
    import ast
    import io
    import time as _time
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.extract import ocr_args
    from flowocr.extract.reuse_v2 import ReuseV2, det_fields

    class Fine(np.ndarray):         # 同 finedet.FinePoly（不 import finedet：它会把上面的 cv2 桩绑进 fast_det，后面的守卫就坏了）
        DET = "fine"

    def fine_poly(b):
        x0, y0, x1, y1 = b
        return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.int16).view(Fine)

    check("det_fields：普通框只有 det_score（4 位小数）；细检框另带 det: fine；没有分数就不写",
          det_fields([[0, 0]], 0.876543) == {"det_score": 0.8765}
          and det_fields(fine_poly([0, 0, 9, 9]), np.float64(0.71)) == {"det": "fine", "det_score": 0.71}
          and det_fields([[0, 0]], None) == {} and det_fields(fine_poly([0, 0, 9, 9]), None) == {"det": "fine"})

    box = [10, 10, 110, 30]
    poly = [[10, 10], [110, 10], [110, 30], [10, 30]]
    args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused"])
    v = ReuseV2(args, lambda a, b: 1.0, lambda a, b: (0, 0), lambda c: ("Return to Type", 0.99))
    crop = lambda i: np.zeros((10, 10, 3), np.uint8)    # noqa: E731
    dec, todo, assign = v.decide(0, np.zeros((40, 200), np.uint8), [box])
    v.commit(0, 0, [box], [poly], dec + [(i, "Return to Type", .99, 0) for i in todo], set(todo), assign, crop, {}, False,
             io.StringIO(), det_scores=[0.91234])
    dec, todo, assign = v.decide(1, np.zeros((40, 200), np.uint8), [box])
    st = v.commit_stage1(1, 500_000, [box], [fine_poly(box)], dec + [(i, "", 0.0, 0) for i in todo], set(todo),
                         assign, crop, {}, False, det_scores=[0.65])
    v.commit_stage2(st, {}, io.StringIO())
    dec, todo, assign = v.decide(2, np.zeros((40, 200), np.uint8), [box])
    v.commit(2, 1_000_000, [box], [poly], dec + [(i, "Return to Type", .99, 0) for i in todo], set(todo), assign, crop, {},
             False, io.StringIO())
    out = io.StringIO()
    v.flush_all(out)
    rows = [json.loads(x) for x in out.getvalue().splitlines()]
    got = [(r["t_us"], bool(r.get("reused")), r.get("det"), r.get("det_score")) for r in rows]
    check("reuse_v2：真读行和沿用行都写这一帧这个框的分（沿用的不抄上一帧的）、细检框带 det；不给分数的调用不写 det_score",
          got == [(0, False, None, 0.9123), (500_000, True, "fine", 0.65), (1_000_000, True, None, None)], got)

    src = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    rsrc = (ROOT / "src/flowocr/extract/reuse_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    calls = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("commit", "commit_stage1") \
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "v2":
            calls.setdefault(n.func.attr, []).append(
                any(k.arg == "det_scores" and isinstance(k.value, ast.Name) and k.value.id == "scores" for k in n.keywords))
    step = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "step")
    step_src = ast.get_source_segment(src, step)
    rtree = ast.parse(rsrc)
    df = ast.get_source_segment(rsrc, next(n for n in rtree.body if isinstance(n, ast.FunctionDef) and n.name == "det_fields"))
    stage1 = ast.get_source_segment(rsrc, next(n for n in ast.walk(rtree) if isinstance(n, ast.FunctionDef) and n.name == "commit_stage1"))
    rest = rsrc.replace(df, "")
    check("写 obs 的两处字段一致：run_ocr2 的旧路径和 reuse_v2.commit_stage1 都经 det_fields 写框本身的字段，别处不自己写 det / det_score",
          "reuse_v2.det_fields(polys[i], scores[i])" in step_src and "det_fields(polys[i]," in stage1
          and not any(k in t for k in ('"det"', '"det_score"') for t in (step_src, rest)) and '"det_score"' in df,
          (step_src.count("det_fields"), stage1.count("det_fields")))
    check("run_ocr2 调 v2.commit / v2.commit_stage1 都带 det_scores=scores（不带就静默没有 det_score）",
          calls.get("commit") == [True] and calls.get("commit_stage1") == [True], calls)

    def lift(name, ns):
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        exec(compile(ast.Module([fn], []), f"run_ocr2.{name}", "exec"), ns)
        return ns[name]

    det_stream = lift("det_stream", {"itertools": __import__("itertools"), "time": _time, "stage": lambda k, t0: None})

    class ScoredDet:
        def infer_batch(self, imgs):
            return list(imgs)

        def post_batch(self, state):
            return [([f"p{v}"], [v / 10]) for v in state]

        def predict_batch(self, imgs):
            return self.post_batch(self.infer_batch(imgs))

        def predict(self, img):
            return self.predict_batch([img])[0]

    ok = all([item[3] for item in det_stream(iter([fake_frame(i, i, image=i) for i in range(5)]), ScoredDet(), b, False, look)]
             == [([f"p{i}"], [i / 10]) for i in range(5)] for b, look in ((1, 0), (2, 0), (2, 1)))
    check("det_stream 把检测器给的 (多边形, 分数) 原样交下去（批 1、批 2、批 2 带前瞻）", ok)


def t_reuse_v2() -> None:
    """复用判据第二版（src/flowocr/extract/reuse_v2.py）的两条不变量，都是 2026-09-17 审计的最小复现：

    ① **承诺了沿用就必须能回补**：缓存预留和放行是一个原子动作。第一版同一帧的几个框各自看同一个余额、
       又都不预留，卡在上限上时会双双获准沿用，commit 里第二个的裁剪放不下就被丢掉——行是 reused、
       却回补不了，错文本留在产物里。
    ② **回补改了过去，链事件只能往前发**：那一段的在线回抠证据要作废（stale），不能拿晚一个采样点的窗口
       去写产物的时刻。"""
    print("reuse_v2（缓存预留 / 回补与边界事件）")
    import io
    import random
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.extract import ocr_args
    from flowocr.extract.reuse_v2 import ReuseV2

    def make(cap_mb, rec_text="BBB"):
        args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused",
                                    "--reuse-cache-mb", str(cap_mb)])
        return ReuseV2(args, lambda a, b: 1.0, lambda a, b: (0, 0), lambda crop: (rec_text, 0.99))

    def step(v, seq, boxes, texts, crop_hw=(10, 10)):
        dec, todo, assign = v.decide(seq, np.zeros((40, 200), np.uint8), boxes)
        dec = list(dec) + [(i, texts[i], 0.99, 0) for i in todo]
        polys = [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]] for b in boxes]
        v.commit(seq, seq * 500_000, boxes, polys, dec, set(todo), assign,
                 lambda i: np.zeros((crop_hw[0], crop_hw[1], 3), np.uint8), {}, False, io.StringIO())
        return todo

    # ① 只剩 400 B、同一帧两个各 300 B 的裁剪：**不能两个都放行**
    v = make(400 / (1 << 20))
    boxes = [[0, 0, 10, 10], [20, 0, 30, 10]]
    step(v, 0, boxes, ["AAA", "AAA"])
    todo = step(v, 1, boxes, ["BBB", "BBB"])
    reused_rows = [r for r in v.buf[1] if r.get("reused")]
    cached_rows = [p[1] for c in v.live for p in c.pending]
    check("**缓存卡在上限上时，沿用的行必须都进了缓存**（预留和放行是一个原子动作）",
          v.stats["cache_overrun"] == 0 and all(r in cached_rows for r in reused_rows)
          and len(todo) == 1 and v.stats["cache_forced"] == 1, (todo, len(reused_rows), len(cached_rows)))
    v.a.reuse_corr = v.a.reuse_corr_digit = 1.1   # 下一帧一律真读（未证实的链走严门，两道门都要抬）：发现变化，回补历史
    step(v, 2, boxes, ["BBB", "BBB"])
    check("于是**历史行全都补对了**（第一版会留下一条 'AAA'）",
          [r["text"] for r in v.buf[1]] == ["BBB", "BBB"], [r["text"] for r in v.buf[1]])

    # 预算的账要处处对得上：随机序列跑 200 帧，cache 恒等于"活链已缓存 + 本帧预留"，且不越上限
    v = make(0.02)
    random.seed(7)
    bad = 0
    for seq in range(200):
        bs = []
        for _ in range(random.randint(0, 4)):
            x, y = random.choice([0, 30, 60, 90, 120]), random.choice([0, 20])
            bs.append([x, y, x + random.choice([20, 24, 40]), y + 18])
        step(v, seq, bs, {i: random.choice(["AAA", "BBB", "CCC"]) for i in range(len(bs))},
             crop_hw=(18, 30))
        # ⚠ **记账要对着"真东西"核，不能两个记账数互比**（2026-09-19 实测）：拆 commit 那次我手工切了
        # `chain.pending` 却没退 `cache_bytes`，**两边一起错**——这一行原来的判据照样通过，而缓存虚高
        # 让 `cache_forced` 多触发、判决跟着变（8,026 行里 14 行产物不同）。所以再核一条：
        # `cache_bytes` 必须等于那条链 `pending` 里裁剪的实际字节数。
        real = sum(int(pnd[2].nbytes) for c in (*v.live, *v.held) for pnd in c.pending)
        book = sum(c.cache_bytes for c in (*v.live, *v.held))
        if (v.cache != book + sum(v.reserved.values()) or v.cache > v.cache_cap or book != real):
            bad += 1
    check("缓存的账逐帧对得上、峰值不越上限（随机 200 帧）",
          bad == 0 and v.stats["cache_overrun"] == 0 and v.stats["cache_peak"] <= v.cache_cap,
          (bad, v.stats["cache_peak"], v.cache_cap))

    # ② 回补把变化点前移 -> 那条链这一批的边界证据要作废
    class Sink:
        def __init__(self):
            self.seen = []

        def sample(self, seq, t_us, items, ended, stale=()):
            self.seen.append((seq, [(it[3], it[4]) for it in items], set(stale)))

        def settled_by(self, seq):
            return seq

        def wait_batch(self, seq):
            pass

    v = make(8.0)
    v.edge = Sink()
    one = [[0, 0, 10, 10]]
    step(v, 0, one, ["AAA"])
    step(v, 1, one, ["AAA"])                   # 沿用（corr 1.0）
    v.a.reuse_corr = v.a.reuse_corr_digit = 1.1
    step(v, 2, one, ["BBB"])                   # 真读 BBB，回补发现第 1 帧其实已经是 BBB
    texts = [rs[0]["text"] for _, rs in sorted(v.buf.items())]
    check("**回补前移了变化点 -> 这一批的链事件带 stale**（否则在线回抠会按晚一个采样点的窗写时刻）",
          texts == ["AAA", "BBB", "BBB"] and v.stats["edge_stale"] == 1
          and v.edge.seen[-1][2] == {v.live[0].uid}, (texts, v.stats["edge_stale"], v.edge.seen))
    check("没改动历史的真读不标 stale（作废只发生在真的改写了过去的时候）",
          v.edge.seen[0][2] == set() and v.edge.seen[1][2] == set())

    # `_crop` 存 uint8 取 float32：和存 float32 整帧**逐位相同**（省四倍内存的前提）
    g8 = (np.arange(40 * 200, dtype=np.uint8) % 251).reshape(40, 200)
    c8 = ReuseV2._crop(g8, [10, 5, 60, 30])
    c32 = ReuseV2._crop(g8.astype(np.float32), [10, 5, 60, 30])
    check("灰度整帧存 uint8、取裁剪时转 float32：和存 float32 逐位相同",
          c8.dtype == np.float32 and np.array_equal(c8, c32))

    # ③ `--record-corr` 在 v2 路径上**不许静默空转**（2026-09-18 发现它就是这样）：
    #    `corr_of` 原来只有老的 prev 路径会填，而 v2 早就是默认——旋钮给了、产物里一个 corr 都没有，
    #    于是"按相关系数分析复用"的探针拿到的是空表。它是 NON_PRODUCT，不进复用判据，但必须真写出来。
    v = make(8.0)
    one = [[0, 0, 10, 10]]
    fh = io.StringIO()
    dec, todo, assign = v.decide(0, np.zeros((40, 200), np.uint8), one)
    v.commit(0, 0, one, [[[0, 0], [10, 0], [10, 10], [0, 10]]],
             list(dec) + [(i, "AAA", 0.99, 0) for i in todo], set(todo), assign,
             lambda i: np.zeros((10, 10, 3), np.uint8), dict(v.last_corr), True, fh)
    dec, todo, assign = v.decide(1, np.zeros((40, 200), np.uint8), one)
    v.commit(1, 500_000, one, [[[0, 0], [10, 0], [10, 10], [0, 10]]],
             list(dec) + [(i, "AAA", 0.99, 0) for i in todo], set(todo), assign,
             lambda i: np.zeros((10, 10, 3), np.uint8), dict(v.last_corr), True, fh)
    check("`--record-corr` 在 reuse_v2 路径上真的写出 `corr`（v2 的相关系数在 decide 里算，要取 last_corr）",
          "corr" in v.buf[1][0], v.buf[1][0])


@high_quality_default
def t_ocr_complete() -> None:
    print("ocr_complete.is_complete")
    from flowocr.extract import ocr_complete as oc

    sf = oc.aux_shortfall
    check("aux_shortfall：辅助流 pts 对不上 -> 判未完成；最后一个辅助帧早于最后一个采样帧（采样帧一定在辅助流里）-> 判未完成；"
          "aux_stopped_early 不算；没用辅助流 / 没有采样帧不判",
          sf({"aux_sent": 5, "aux_misaligned": "第 3 帧…"}, 100) is not None
          and sf({"aux_sent": 5, "aux_last_key": 99_999}, 100_000) is not None
          and sf({"aux_sent": 5, "aux_last_key": None}, 100_000) is not None
          and sf({"aux_sent": 5, "aux_last_key": 100_000, "aux_stopped_early": True}, 100_000) is None
          and sf({"aux_sent": 5, "aux_last_key": 116_667}, 100_000) is None
          and sf({"on": 3}, 100) is None and sf({"aux_sent": 5, "aux_last_key": 5}, None) is None and sf(None, 100) is None)
    _ro2 = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    check("run_ocr2：辅助流没交够一票否决 complete（接线）",
          "and loop.bad_pts is None and aux_bad is None" in _ro2 and "ocr_complete.aux_shortfall(" in _ro2)
    from flowocr.extract import timeline as _tlm
    _old = (_tlm._ev, _tlm._path, _tlm._role, _tlm._dropped, _tlm.MAX_EVENTS)
    try:
        _tlm._ev, _tlm._dropped, _tlm.MAX_EVENTS = [], 0, 3
        for _ in range(5):
            _tlm.mark("x")
        check("timeline：事件封顶，超了丢掉并记数（整片开时间线不会把内存吃光）", len(_tlm._ev) == 3 and _tlm._dropped == 2)
    finally:
        _tlm._ev, _tlm._path, _tlm._role, _tlm._dropped, _tlm.MAX_EVENTS = _old

    check("请求 36,361 帧、实际推进 36,001（容器元数据多报 1%）算跑完",
          oc.is_complete(36001, 36361))
    check("**解码器读到头也会提前返回，不能因此判未完成**——"
          "九段切片就是这么每次跑完都自称未完成的",
          oc.is_complete(36001, 36361) is True)
    check("中途真断了（40%）判未完成", not oc.is_complete(14000, 36361))
    check("请求远超片长（0.4%）判未完成", not oc.is_complete(601, 144600))
    check("刚好卡在容差上算跑完", oc.is_complete(98, 100))
    check("差一点点就不算", not oc.is_complete(97, 100))
    check("want 为 0 时不除零", oc.is_complete(1, 0))

    # 产物侧的复用判据（audit-5 §3）：三个驱动脚本以前各自内联一份，
    # `run_full_ocr.sh` 那份根本没读 `_meta`、只看 `[ -s ]`。
    import json

    def obs(d: Path, name: str, meta: dict | None, body: str = "") -> Path:
        p = d / name
        p.write_text(("" if meta is None else json.dumps({"_meta": meta}) + "\n") + body,
                     encoding="utf-8")
        return p

    with tempfile.TemporaryDirectory() as d:
        dd = Path(d)
        ok_meta = {"complete": True, "timebase": "pts", "frame_key": "t_us", "src_fps": 60.0, "nominal_fps": 60.0,
                   "sample_clock": [2, 1], "aux_clock": [60, 1, 2, 1], "start_sec": 100.0, "end_sec": 400.0}
        done = obs(dd, "done.jsonl", ok_meta)
        half = obs(dd, "half.jsonl", {"complete": False, "timebase": "pts", "frame_key": "t_us",
                                      "start_sec": 100.0, "end_sec": 400.0},
                   '{"t_us": 1}\n' * 50)
        # 旧口径的产物：`t_us = idx / src_fps`，`_meta` 里根本没有 timebase 这个键。
        # 它的 `complete` 也是 true——**这正是它危险的地方**。
        old = obs(dd, "old.jsonl", {"complete": True,
                                    "start_sec": 100.0, "end_sec": 400.0})
        check("跑完了就能复用", oc.obs_reusable(done)[0])
        check("**旧时间轴的产物不能复用**（`complete` 也是 true，"
              "不拦的话 sampleset 会一份都不重跑，代表性片段集停在错的时间轴上）",
              not oc.obs_reusable(old)[0])
        check("拦下来时要说得出是时间轴的事", "pts" in oc.obs_reusable(old)[1])
        check("将来换了别的时间轴口径同样拦",
              not oc.obs_reusable(obs(dd, "idx.jsonl",
                                      {"complete": True, "timebase": "index", "frame_key": "t_us"}))[0])
        # **帧身份是旧的帧号的产物整份重跑**（frame-pts 计划，owner 2026-11-23：之后整体重转素材库）：
        # 它们 `complete` 是 true、`timebase` 也是 pts——不拦就会被驱动脚本跳过、和新产物混着，而且不报错
        mixed = obs(dd, "mixed.jsonl", {k: v for k, v in ok_meta.items() if k != "frame_key"})
        check("**没有 `frame_key` 的旧 obs 不能复用**（帧身份是旧的帧号）",
              not oc.obs_reusable(mixed)[0] and not oc.obs_reusable(obs(dd, "fk.jsonl", {**ok_meta, "frame_key": "idx"}))[0])
        check("拦下来时要说得出是帧身份的事、该重跑阶段 1", "帧身份是旧的帧号，重跑阶段 1" == oc.obs_reusable(mixed)[1])
        check("seek_dropped_first 那道局部作废删了（它要认的旧产物全在 frame_key 那道门里）",
              not hasattr(oc, "seek_dropped_first"))
        check("**半截产物不能复用**（非空，`[ -s ]` 会放过它）", not oc.obs_reusable(half)[0])
        check("不能复用时要说得出原因", "complete" in oc.obs_reusable(half)[1])
        check("文件不在也不抛，只是不能复用",
              not oc.obs_reusable(dd / "nope.jsonl")[0])
        check("空文件不抛", not oc.obs_reusable(obs(dd, "empty.jsonl", None))[0])
        check("CLI 退出码：能复用 0", oc._main([str(done)]) == 0)
        check("CLI 退出码：不能复用 1", oc._main([str(half)]) == 1)
        # 读的一侧（gametext_eval）只问写完没有：整场 OCR 跑着的时候观测已经非空
        check("**半截产物不算写完**（整场 OCR 跑着时 eval 不能读它）",
              not oc.obs_finished(half)[0] and oc._main(["--finished", str(half)]) == 1)
        check("旧时间轴 / 旧帧身份的产物照读（文本检索不看时间）",
              oc.obs_finished(old)[0] and oc.obs_finished(mixed)[0]
              and oc._main(["--finished", str(old)]) == 0)
        check("--finished 不抛：文件不在、空文件",
              not oc.obs_finished(dd / "nope.jsonl")[0]
              and not oc.obs_finished(obs(dd, "empty2.jsonl", None))[0])
        check("窗口只有一种判法：没有 start/end 容差那条路了（审查 2026-09-10）",
              not hasattr(oc, "WINDOW_TOL_SEC")
              and list(inspect.signature(oc.obs_reusable).parameters) == ["path", "argv"])

        # 参数这一维（2026-09-10）：A/B 两条臂只差几个旋钮时，文件名一样就会
        # **静默复用另一条臂的产物**，而且更好看。`head2head.sh` 的
        # `same_build_args` 早为 build_tracks 堵过同一个洞，OCR 这级当时没堵。
        # 比的是**解析后的生效值**（`_meta.config`），不是命令行字面：
        # 字面比不出"默认值翻了"（审查 2026-09-10，tools/ocr_args.py 文件头）。
        from flowocr.extract import ocr_args

        vid = str(dd / "v.mp4")
        arm = [vid, "--out", "a.jsonl", "--rec-bucket", "8"]
        armed = obs(dd, "armed.jsonl", {**ok_meta, "config": ocr_args.config_of(arm)})
        check("参数对得上就能复用", oc.obs_reusable(armed, argv=arm)[0])
        check("**换了旋钮的产物不能复用**（A/B 静默串臂）",
              not oc.obs_reusable(armed, argv=[vid, "--out", "a.jsonl"])[0])
        check("参数对不上要说出是哪个键",
              "rec_bucket" in oc.obs_reusable(armed, argv=[vid, "--out", "a.jsonl"])[1])
        # 这一条是字面比较**做不到**的：命令行一字不差，产物却是旧默认值产的
        stale = obs(dd, "stale.jsonl",
                    {**ok_meta, "config": {**ocr_args.config_of(arm), "refresh_every": 3}})
        check("**命令行一字不差、但产物是旧默认值产的 → 不能复用**（字面比不出来的那种）",
              not oc.obs_reusable(stale, argv=arm)[0])
        check("旋钮顺序不同、生效值相同 → 能复用（比的是值，不是字面）",
              oc.obs_reusable(armed, argv=[vid, "--rec-bucket", "8", "--out", "a.jsonl"])[0])
        check("`--out` / `--progress-every` 不算产物参数",
              oc.obs_reusable(armed, argv=arm[:2] + ["b.jsonl", "--rec-bucket", "8",
                                                     "--progress-every", "5"])[0])
        check("同一个视频换成相对 / 绝对写法不算两条臂",
              ocr_args.config_of(["v.mp4", "--out", "x"])["video"]
              == ocr_args.config_of([str(Path("v.mp4").resolve()), "--out", "x"])["video"])
        from flowocr import paths as _paths, provenance as _pv
        in_root = _paths.data_root() / "out" / "v.mp4"
        check("**obs 不带本机路径**：数据根下的视频记成相对数据根，用户目录下记成 `~/…`（owner 2026-10-06）",
              ocr_args.config_of([str(in_root), "--out", "x"])["video"] == "out/v.mp4"
              and _pv.portable(Path.home() / "zz-not-in-root" / "v.mp4") == "~/zz-not-in-root/v.mp4")
        check("复用判据：旧 obs 记的绝对路径和新记的 portable 路径是同一个视频（现成 obs 不因此重建）",
              ocr_args.config_differs({"video": str(in_root)}, {"video": "out/v.mp4"}) == []
              and ocr_args.config_differs({"video": str(in_root)}, {"video": "out/w.mp4"}) == ["video"])
        # record_corr 是有意的唯一例外（2026-09-14，综合清单 X3）：只多写 obs 行上的 `corr` 字段、不改判决 / 文本 / 框，
        # 算进配置的代价是全部现成 obs 重跑；"开和不开去掉 corr 后逐行相同"在 quick 六段上核过（try-list-results 报告 X3）
        # refine_ring 只管帧环装多少帧（什么时候解码）：容量有下限 max(5, strides)，只能更大，不会少量出证据
        # ⚠ `refine_aux` **2026-09-17 挪出这个集合**（审计）：noop 根本不产 edge，
        #    config 相等就会让空臂的 obs 被当默认产物复用（见 ocr_args.OPT_IN_FUSED 那段）
        # `trace` 同 `record_corr` 的理由（2026-09-18）：只把复用判据的因果**另写一个文件**，
        # 不改判决 / 文本 / 框——进配置就是全部现成 obs 重跑，而它连 obs 都不碰
        # `quality`（2026-10-05）：档位只填 --fps / --aux-max-fps / --refine-scale 的默认值，那三个的**生效值**照旧进 config；
        # 档位名进 config 的话，没有这个键的旧产物全部判成对不上而重建
        check("不产物的参数只收这六个（输出去哪、打印多勤、精度档位名、只多写 corr 字段、帧环大小、另写一份因果轨迹）",
              ocr_args.NON_PRODUCT == {"out", "progress_every", "quality", "record_corr", "refine_ring", "timeline", "trace"},
              sorted(ocr_args.NON_PRODUCT))
        # owner 2026-09-16：三个提速旋钮进默认（docs/architecture/defaults-log.md §4.0）。上面那几条臂因此改用 --rec-bucket 16
        dflt = ocr_args.config_of([vid, "--out", "x"])
        # ⚠ `--workers` **2026-09-19 被 owner 改回 1**："默认 worker 改到 1，不容易出问题；
        #    确认显存时可传 3；等做完 worker 间的资源共享可以重新放宽要求。"
        #    3 个 worker 各开一套模型、显存按份数线性涨，而跑它的机器往往同时是日常用机（开发机 8 GB 配额）。
        #    它**改产物**（切点之后差几行闪烁的 UI，defaults-log.md §4.0.2），所以在复用判据里，
        #    翻默认 = **磁盘上所有现成 obs 的 config 都对不上、驱动会一律重建**。
        check("默认 rec_bucket 16 / det_batch auto / **workers 1**（rec_bucket owner 09-21 从 32 降到 16；workers 09-19 改回 1；det_batch 10-04 改按设备：GPU 4、CPU 1）",
              (dflt["rec_bucket"], dflt["det_batch"], dflt["workers"]) == (16, "auto", 1), dflt)
        off = ocr_args.config_of([vid, "--out", "x", "--no-reuse-v2"])
        check("**`--reuse-v2` 是默认**（owner 09-17）：那组参数默认就在 config 里，`--no-reuse-v2` / `--no-reuse` 时一个不留（OPT_IN）",
              ocr_args.OPT_IN <= set(dflt) and not (set(off) & ocr_args.OPT_IN)
              and not (set(ocr_args.config_of([vid, "--out", "x", "--no-reuse"])) & ocr_args.OPT_IN))
        check("**`--reuse-corr` / `--refresh-every` 的默认跟着复用判据走**：v2 时 0.8 / 32，旧判据 0.98 / 4（旧判据上 0.8 会放过换字）；"
              "config 里记的是生效值、没有 None",
              (dflt["reuse_corr"], dflt["refresh_every"]) == (0.8, 32) and (off["reuse_corr"], off["refresh_every"]) == (0.98, 4)
              and ocr_args.config_of([vid, "--out", "x", "--reuse-corr", "0.9"])["reuse_corr"] == 0.9
              and all(v is not None for k, v in dflt.items() if k != "predet"))
        check("**只有 argv、没有 config 的产物一律重建**（上一版就是这么记的）",
              not oc.obs_reusable(obs(dd, "argvonly.jsonl", {**ok_meta, "argv": arm}),
                                  argv=arm)[0])
        check("没有 config 字段时说得出原因",
              "config" in oc.obs_reusable(done, argv=arm)[1])
        check("不传 argv 时不检查这一维", oc.obs_reusable(armed)[0])
        try:
            oc.obs_reusable(armed, argv=[vid, "--out", "a.jsonl", "--rec-bukcet", "32"])
            raised = False
        except SystemExit:
            raised = True
        check("**驱动拼错参数要在判据这一步就炸**，不能静默判「不能复用」再去跑", raised)
        check("CLI 也认参数",
              oc._main([str(armed), "--argv", *arm]) == 0
              and oc._main([str(armed), "--argv", vid, "--out", "a.jsonl"]) == 1)
        # 窗口就在生效配置里：换了窗口 = 换了参数
        win = [vid, "--out", "w.jsonl", "--start", "100", "--end", "400"]
        windowed = obs(dd, "win.jsonl", {**ok_meta, "config": ocr_args.config_of(win)})
        check("同一个窗口能复用", oc.obs_reusable(windowed, argv=win)[0])
        check("**换了窗口的旧产物不能复用**（窗口在配置里比）",
              not oc.obs_reusable(windowed, argv=[vid, "--out", "w.jsonl", "--start", "700",
                                                  "--end", "900"])[0])
        check("窗口写法不同、值相同 → 能复用（100 和 100.0 是同一个值）",
              oc.obs_reusable(windowed, argv=[vid, "--out", "w.jsonl", "--start", "100.0",
                                              "--end", "400.0"])[0])
        check("**timebase 那道门独立于参数**（旧时间轴的产物参数对上了也不行）",
              not oc.obs_reusable(obs(dd, "oldcfg.jsonl",
                                      {"complete": True, "frame_key": "t_us", "config": ocr_args.config_of(win)}),
                                  argv=win)[0])
        src = (ROOT / "src" / "flowocr" / "extract" / "run_ocr2.py").read_text(encoding="utf-8")
        check("run_ocr2 用的是共享层那一个解析器、而且过 resolve（默认值跟着别的参数走的那几个，两边解析出同一组生效值）",
              "ocr_args.parse_args()" in src and "build_parser()" not in src
              and "add_argument(" not in src)
        snap, split = src.find("config = ocr_args.product_config(args)"), src.find("ocr_args.resolve_split(args)")
        check("run_ocr2 把生效配置写进 _meta.config，且在拆进程自动关之前取（config 记请求的值）",
              0 <= snap < split and '"config": config' in src, (snap, split))


def t_ocr_ab_report() -> None:
    """OCR 级 A/B 的观测对账（审查 2026-09-10）：**只数文本会漏掉跨 conf 门的行**。"""
    print("ocr_ab_report.compare_obs")
    from ocr_ab_report import compare_obs

    def row(f, box, text, conf):
        return {"t_us": f, "box": box, "text": text, "conf": conf}

    a = [row(0, [0, 0, 9, 9], "あいう", 0.99), row(0, [5, 5, 9, 9], "X", 0.501),
         row(30, [0, 0, 9, 9], "あいう", 0.99)]
    same = compare_obs(a, [dict(r) for r in a])
    check("两臂一样：identical，文本改 0", same["identical"] and same["text_diff"] == 0)
    b = [dict(r) for r in a]
    b[1]["conf"] = 0.499
    c = compare_obs(a, b)
    check("**文本没变、conf 跨过 0.5 门也要数出来**（上一版的表漏的就是这一栏）",
          c["text_diff"] == 0 and c["gate_cross_same_text"] == 1 and c["fate_changed"] == 1)
    b[0]["text"] = "あいえ"
    c = compare_obs(a, b)
    check("文本变 + 跨门：命运变 = 并集，不重复计",
          c["text_diff"] == 1 and c["fate_changed"] == 2)
    b[2]["text"] = "あいえ"
    b[2]["conf"] = 0.3
    check("同一行既改文本又跨门只算一次", compare_obs(a, b)["fate_changed"] == 3
          and compare_obs(a, b)["gate_cross_same_text"] == 1)
    check("conf 门可调", compare_obs(a, [dict(r, conf=0.8) for r in a], min_conf=0.9)
          ["gate_cross"] == 2)
    shifted = [dict(r) for r in a]
    shifted[1]["box"] = [5, 5, 9, 10]
    c = compare_obs(a, shifted)
    # ⚠ 这条 2026-09-20 改了契约：原来是"框序列不同就返回 None、不比"，
    # 意图（不许按下标错位比）对，但**汇总那边把 None 当 0 加**，印出假的"文本改 0"。
    # 现在改成**按 (帧, 框) 配对比**——错位在结构上不可能发生，而且换 det 引擎那种
    # 框会变的臂也对得了账。`cmp_rows` 是真比过的行数，报数必须拿它当分母。
    check("**框序列不同时按 (帧,框) 配对比，不按下标**",
          not c["same_boxes"] and c["text_diff"] is not None and c["cmp_rows"] <= len(a))
    check("行数不同也算框不同", not compare_obs(a, a[:2])["same_boxes"])


def t_reuse_confirm() -> None:
    """`--reuse-confirm`（2026-09-22，decode-buffer §8.8）：没被第二次真读证实的文本走严门。

    修的病：打字机中间态被真读之后，句尾再长一两个字只占整框很小的像素份额，整框相关系数 0.94 过得了非数字的 0.8 门，
    **半截读数被一路沿用到字消失**（yuka-f5 14954 s 缺句尾 `も` 6 秒）。"""
    print("reuse_confirm")
    import io
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.extract import ocr_args
    from flowocr.extract.reuse_v2 import ReuseV2

    box = [[0, 0, 60, 18]]
    poly = [[[0, 0], [60, 0], [60, 18], [0, 18]]]

    def make(*extra):
        args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused", *extra])
        state = {"corr": 1.0}
        return ReuseV2(args, lambda a, b: state["corr"], lambda a, b: (0, 0), lambda crop: ("?", 0.9)), state

    def step(v, state, seq, corr, read_text):
        """这一帧的像素相关系数是 corr；要真读的话读到 read_text。返回 (是否真读, 这一帧落进行里的文本)。"""
        state["corr"] = corr
        dec, todo, assign = v.decide(seq, np.zeros((40, 200), np.uint8), box)
        dec = list(dec) + [(i, read_text, 0.99, 0) for i in todo]
        v.commit(seq, seq * 500_000, box, poly, dec, set(todo), assign,
                 lambda i: np.zeros((18, 60, 3), np.uint8), {}, False, io.StringIO())
        return bool(todo), v.buf[seq][0]["text"]

    # f5 的形状：先读到半截（新链），下一帧句尾长出来、整框相关系数 0.94
    v, st = make()
    step(v, st, 0, 1.0, "連帯感に")
    read, text = step(v, st, 1, 0.94, "連帯感にも")
    check("未证实的新链 + 相关系数 0.94 -> **真读**，读到完整句尾（不再被沿用成半截）",
          read and text == "連帯感にも" and v.stats["gate_unconfirmed"] == 1, (read, text, v.stats["gate_unconfirmed"]))
    v0, st0 = make("--no-reuse-confirm")
    step(v0, st0, 0, 1.0, "連帯感に")
    read0, text0 = step(v0, st0, 1, 0.94, "連帯感にも")
    check("关掉 --reuse-confirm 就复现原来的病：0.94 过 0.8 门、半截被沿用",
          not read0 and text0 == "連帯感に", (read0, text0))

    # 两次真读逐字相同 -> 证实 -> 之后照旧用宽松门（背景一动就重读是 reuse-v2 当初放宽的理由，不动它）
    v, st = make()
    step(v, st, 0, 1.0, "ABC")
    step(v, st, 1, 0.5, "ABC")                     # 相关系数 0.5：任何门都拦，真读，读到同一串 -> 证实
    read, _ = step(v, st, 2, 0.94, "XYZ")
    check("证实过的链：0.94 过宽松门、沿用", not read and v.live[0].confirmed, (read, v.live[0].confirmed))
    step(v, st, 3, 0.5, "ABD")                     # 真读读到不一样的 -> 回到未证实
    after_change = v.live[0].confirmed
    read, _ = step(v, st, 4, 0.94, "ABD")          # 未证实 -> 0.94 过不了严门 -> 真读，读到同一串 -> 再证实
    check("文本变了就回到未证实、下一帧再走严门（真读），读到同一串才重新证实",
          after_change is False and read and v.live[0].confirmed is True, (after_change, read, v.live[0].confirmed))
    check("参数进了产物配置（改产物、所以旧 obs 要重建），关着 --reuse-v2 时不写",
          ocr_args.config_of(["x.mp4", "--out", "o.jsonl"]).get("reuse_confirm") is True
          and "reuse_confirm" not in ocr_args.config_of(["x.mp4", "--out", "o.jsonl", "--no-reuse-v2"]))

    # `--reuse-dw-anchor`（decode-buffer §8.12）：字从面板边缘一点点露出来，框每个采样点只宽 3 px。
    # 宽度门和上一个采样点比就永远过门；和**真读那一帧**比，累计宽过 --reuse-dw 8 就真读
    def step_w(v, state, seq, w, read_text):
        bx = [[0, 0, w, 18]]
        px = [[[0, 0], [w, 0], [w, 18], [0, 18]]]
        state["corr"] = 1.0
        dec, todo, assign = v.decide(seq, np.zeros((40, 200), np.uint8), bx)
        dec = list(dec) + [(i, read_text, 0.99, 0) for i in todo]
        v.commit(seq, seq * 500_000, bx, px, dec, set(todo), assign,
                 lambda i: np.zeros((18, w, 3), np.uint8), {}, False, io.StringIO())
        return bool(todo), v.buf[seq][0]["text"]

    for flag in ("--reuse-dw-anchor", "--no-reuse-dw-anchor"):
        v, st = make(flag)
        step_w(v, st, 0, 90, "白銀みさ")
        step_w(v, st, 1, 90, "白銀みさ")                 # 第二次真读：证实
        got = [step_w(v, st, k, 90 + 3 * (k - 1), "白銀みさき") for k in range(2, 7)]   # 93, 96, 99, 102, 105
        reads = [r for r, _ in got]
        if flag == "--reuse-dw-anchor":
            check("--reuse-dw-anchor：累计宽了 9 px（> --reuse-dw 8）那一帧真读、读到末字",
                  reads == [False, False, True, False, False] and got[-1][1] == "白銀みさき", got)
        else:
            check("关掉它就复现原来的病：每步 3 px、永远过宽度门，末字缺着被沿用",
                  not any(reads) and got[-1][1] == "白銀みさ", got)
    check("参数进了产物配置（改产物）",
          ocr_args.config_of(["x.mp4", "--out", "o.jsonl"]).get("reuse_dw_anchor") is True)


def t_detpost() -> None:
    """det 不借 Paddle（2026-09-25，`flowocr.extract.detpost`）：配置从官方 yml 读出来的就是 PaddleX 会用的那组；
    照抄的 DBPostProcess 在 40 张随机概率图上的输出和冻结的结果逐字节相同（回归：`tests/_oracle_dbpost.npz` 是 2026-10-02
    拿 PaddleX 3.7.2 的原实现在同一批输入上产的，输入一起存着，不随 cv2 版本变；要重冻得另开装了 paddlex 的环境）；
    `src/` 下任何地方都不 import paddle*（2026-10 运行时去掉了 Paddle，静态查）。"""
    print("detpost（det 的配置与后处理不借 Paddle）")
    import ast
    import random

    # 前面几条守卫把 cv2 桩成空模块（`sys.modules.setdefault`）；这里的对拍要**真 cv2**（findContours / minAreaRect）。
    # 有真的就换回来、detpost 重载让它绑到真的；没有（系统 Python）就只做 ① / ③
    _stub = sys.modules.get("cv2")
    if _stub is not None and not hasattr(_stub, "findContours"):
        del sys.modules["cv2"]
    try:
        import cv2
    except ImportError:
        cv2 = None
        if _stub is not None:
            sys.modules["cv2"] = _stub
    from flowocr.extract import detpost
    if cv2 is not None and detpost.cv2 is not cv2:
        detpost = importlib.reload(detpost)

    # ① 官方 yml -> 和 PaddleX 同一组参数（数值是 2026-09-25 从 Paddle predictor 上 dump 下来的，tmp/det_params.py）
    yml = ROOT / "tests" / "_det_inference.yml"
    spec = detpost.DetSpec.from_yml(yml)
    check("官方 det yml 解析出的缩放 / 归一化 / 阈值和 PaddleX 的一致（960/max、BGR、thresh 0.2 / box 0.45 / unclip 1.4 / 3000 候选）",
          (spec.limit_side_len, spec.limit_type, spec.max_side_limit, spec.img_mode) == (960, "max", 4000, "BGR")
          and spec.alpha == (1.0 / 255.0 / 0.229, 1.0 / 255.0 / 0.224, 1.0 / 255.0 / 0.225)
          and spec.beta == (-0.485 / 0.229, -0.456 / 0.224, -0.406 / 0.225)
          and (spec.thresh, spec.box_thresh, spec.unclip_ratio, spec.max_candidates) == (0.2, 0.45, 1.4, 3000), spec)
    # ② 后处理回归：冻结的 PaddleX 输出当基准（输入和输出都在 npz 里）
    if cv2 is None:
        print("        （这个解释器没有 cv2：跳过后处理回归）")
    else:
        import numpy as np
        fx = np.load(ROOT / "tests" / "_oracle_dbpost.npz")
        mine = detpost.DBPostProcess(spec)
        same = total = 0
        for i in range(40):
            preds = [fx[f"pm{i}"][None, None]]
            h4, w4, ry, rx = fx[f"shape{i}"].tolist()
            shape = (int(h4), int(w4), ry, rx)
            ob, os_ = fx[f"box{i}"], list(fx[f"score{i}"])
            mb, ms = mine(preds, [shape])
            total += len(os_)
            same += (np.array_equal(ob, mb[0]) and ob.dtype == mb[0].dtype and ob.shape == mb[0].shape
                     and os_ == list(ms[0]))
        check(f"DBPostProcess 照抄版的输出和冻结的 PaddleX 结果逐字节相同（40 张随机概率图、{total} 个框）", same == 40, same)
    # ③ 运行时没有 Paddle：`src/` 下任何 .py 都不 import paddle / paddleocr / paddlex（含函数里的延迟 import）
    hits = []
    for f in sorted((ROOT / "src").rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            hits += [f"{f.relative_to(ROOT).as_posix()}:{node.lineno} {m}" for m in mods if m.split(".")[0].startswith("paddle")]
    check("src/ 下任何地方都不 import paddle*（2026-10 运行时去掉了 Paddle）", not hits, hits)
    src = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    check("gpu_blocker 只问 onnxruntime 的 provider（便宜检查不建模型）", "get_available_providers" in src)
    _srv = (ROOT / "src/flowocr/extract/ort_server.py").read_text(encoding="utf-8")
    check("ort_server 有 --threads / --spin（CPU 路径的线程池旋钮；关自旋 gi-s1 60 s 64.1 → 51.3 s）",
          "intra_op_num_threads = a.threads" in _srv and "session.intra_op.allow_spinning" in _srv)
    _cli = (ROOT / "src/flowocr/extract/ortclient.py").read_text(encoding="utf-8")
    check("ort_server 的 --cublas-ws 不盖掉环境里已有的 CUBLAS_WORKSPACE_CONFIG、在载入 CUDA 库之前设；生效值经两种握手回到 OrtClient.stats()",
          'if a.cublas_ws and not os.environ.get("CUBLAS_WORKSPACE_CONFIG")' in _srv
          and _srv.index('os.environ["CUBLAS_WORKSPACE_CONFIG"]') < _srv.index("ort.preload_dlls()")
          and _srv.count('"cublas_ws"') >= 2 and '"cublas_ws": self.cublas_ws' in _cli)



@as_windows                 # 核的是 NVIDIA / CPU 机器上的服务参数（Apple silicon 上默认不预热，见 t_coreml_backend）
def t_audit_perf0925() -> None:
    """perf-nightly-0925 实验 审计（2026-09-25，Claude / Codex 两份）的整改，逐条钉行为：
    ① det 的 yml 读法对着冻结的 PaddleX `_build` 结果（几种写法，`tests/_oracle_dbpost.npz` 同一次冻结的 `_oracle_detspec.json`）；② 自带 ONNX 缺 yml 要报错、模型名读 yml；
    ③ det 流水 0 / 1 同序、尾批、异常、提前关；④ 字节预算的等待里主流交到块尾要放行；⑤ 子进程没清干净不重试；
    ⑥ `--rec-inflight auto`、`--det-lookahead` 只收 0 / 1、`--ort-server-extra` 进 config。"""
    print("audit_perf0925（perf-nightly 审计整改）")
    import ast
    import copy
    import threading as _th
    import time as _time
    from types import SimpleNamespace as NS
    from unittest import mock

    import yaml

    _stub = sys.modules.get("cv2")
    if _stub is not None and not hasattr(_stub, "findContours"):
        del sys.modules["cv2"]
        try:
            import cv2  # noqa: F401
        except ImportError:
            sys.modules["cv2"] = _stub
    from flowocr.extract import detpost

    # ① yml 的几种写法：冻结的 PaddleX `_build` 结果当基准（2026-10-02 PaddleX 3.7.2 产，DetSpec 全字段），另比写死的期望
    base = yaml.safe_load((ROOT / "tests" / "_det_inference.yml").read_text(encoding="utf-8"))

    def variant(fn):
        c = copy.deepcopy(base)
        fn(c)
        return c

    def op(c, name):
        return next(o for o in c["PreProcess"]["transform_ops"] if list(o)[0] == name)

    def set_rz(c, d):
        op(c, "DetResizeForTest")["DetResizeForTest"] = d

    def drop(c, name):
        c["PreProcess"]["transform_ops"] = [o for o in c["PreProcess"]["transform_ops"] if list(o)[0] != name]

    def norm(c, k, v=None):
        d = op(c, "NormalizeImage")["NormalizeImage"]
        if v is None:
            d.pop(k)
        else:
            d[k] = v

    variants = {
        "官方": (variant(lambda c: None), (960, "max", "BGR")),
        "yml 写了 limit_type / limit_side_len（PaddleX 不看）": (variant(lambda c: set_rz(c, {"limit_type": "min", "limit_side_len": 64})),
                                                             (960, "max", "BGR")),
        "resize_long 1280": (variant(lambda c: set_rz(c, {"resize_long": 1280})), (1280, "max", "BGR")),
        "没有 DecodeImage（PaddleX 默认 RGB）": (variant(lambda c: drop(c, "DecodeImage")), (960, "max", "RGB")),
        "Normalize 没写 order（按 hwc）": (variant(lambda c: norm(c, "order")), (960, "max", "BGR")),
        "scale 写成 1/255": (variant(lambda c: norm(c, "scale", "1/255")), (960, "max", "BGR")),
        "非长边模型（默认 736 / min）": (variant(lambda c: c["Global"].__setitem__("model_name", "PP-OCRv4_server_seal_det")),
                                  (736, "min", "BGR")),
    }
    import json
    frozen = json.loads((ROOT / "tests" / "_oracle_detspec.json").read_text(encoding="utf-8"))

    def oracle(name):
        d = frozen[name]
        return detpost.DetSpec(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items()})

    with tempfile.TemporaryDirectory() as td:
        yml = Path(td) / "inference.yml"
        bad = []
        for name, (cfg, want) in variants.items():
            yml.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
            spec = detpost.DetSpec.from_yml(yml)
            if (spec.limit_side_len, spec.limit_type, spec.img_mode) != want or spec.alpha[0] != 1 / 255 / 0.229:
                bad.append((name, spec))
            if name not in frozen or oracle(name) != spec:
                bad.append((name, "和冻结的 PaddleX 结果不一致", spec, frozen.get(name)))
        check(f"det yml 的 {len(variants)} 种写法读出的参数和冻结的 PaddleX `_build` 结果一致（全字段）",
              not bad and set(frozen) == set(variants), bad)
        rejected = []
        for name, fn in {"Normalize chw": lambda c: norm(c, "order", "chw"),
                         "image_shape 定形缩放": lambda c: set_rz(c, {"image_shape": [640, 640]}),
                         "认不得的 op": lambda c: c["PreProcess"]["transform_ops"].append({"Pad": None}),
                         "scale 是任意表达式": lambda c: norm(c, "scale", "__import__('os').getpid()")}.items():
            yml.write_text(yaml.safe_dump(variant(fn), allow_unicode=True), encoding="utf-8")
            try:
                detpost.DetSpec.from_yml(yml)
            except ValueError:
                rejected.append(name)
        check("det yml 里快路径没写的形态（chw / 定形缩放 / 生 op / 表达式 scale）都拒绝，不 eval", len(rejected) == 4, rejected)

        # ② 自带 ONNX（`--det-onnx`）：缺 yml 且不是默认那份 -> 报错；有 yml 时模型名和配置都从它来（`--det-model` 2026-10 删了）
        from flowocr.extract.fast_det import FastDet
        onnx = Path(td) / "sub" / "my_det.onnx"
        onnx.parent.mkdir()
        onnx.write_bytes(b"")
        errs = []
        try:
            FastDet.from_onnx(str(onnx), None, default_yml_ok=False)
        except ValueError as exc:
            errs.append(str(exc))
        (onnx.parent / "inference.yml").write_text(yaml.safe_dump(variant(
            lambda c: c["Global"].__setitem__("model_name", "PP-OCRv4_server_seal_det"))), encoding="utf-8")
        ok = FastDet.from_onnx(str(onnx), None, default_yml_ok=False)
        check("自带 det ONNX：缺 yml 报错（不再悄悄套默认模型的阈值）；有 yml 时模型名和缩放都读它（换模型不靠 --det-model）",
              len(errs) == 1 and "inference.yml" in errs[0]
              and (ok.spec.model_name, ok.spec.limit_side_len, ok.spec.limit_type) == ("PP-OCRv4_server_seal_det", 736, "min"), errs)

    # ③ det 流水：把 det_stream 从源码抠出来跑（不 import run_ocr2），假检测器按批记账
    tree = ast.parse((ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8"))

    def lift(name, ns):
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        exec(compile(ast.Module([fn], []), f"run_ocr2.{name}", "exec"), ns)
        return ns[name]

    det_stream = lift("det_stream", {"itertools": __import__("itertools"), "time": _time, "stage": lambda k, t0: None})
    # det 批按设备定（defaults §1.35）：auto 在 CPU 上 1、GPU 上 4，显式给数原样；check_args 认 auto、拒 0
    det_batch = lift("det_batch", {})
    _NS2 = __import__("types").SimpleNamespace
    check("det_batch：auto 在 cpu 上取 1、在 gpu / gpu:1 上取 4；显式给数照给",
          (det_batch(_NS2(det_batch="auto"), "cpu"), det_batch(_NS2(det_batch="auto"), "gpu"),
           det_batch(_NS2(det_batch="auto"), "gpu:1"), det_batch(_NS2(det_batch=2), "cpu")) == (1, 4, 4, 2))
    # 接在共享服务上（多组 / --workers，FLOWOCR_ORT_ADDR）时 rec 在途 auto 取 1（defaults §1.42）
    import os
    _env_old = os.environ.pop("FLOWOCR_ORT_SHARED", None)
    rec_inflight = lift("rec_inflight", {"SHARED_ENV": "FLOWOCR_ORT_SHARED"})
    _ri = _NS2(rec_async=True, rec_inflight="auto")
    _alone = (rec_inflight(_ri, "gpu"), rec_inflight(_ri, "cpu"))
    _addr_old = os.environ.get("FLOWOCR_ORT_ADDR")
    os.environ["FLOWOCR_ORT_ADDR"] = "det=127.0.0.1:1"     # 用户自己设的地址不算接在共享服务上
    _user = rec_inflight(_ri, "gpu")
    os.environ.pop("FLOWOCR_ORT_ADDR")
    if _addr_old is not None:
        os.environ["FLOWOCR_ORT_ADDR"] = _addr_old
    os.environ["FLOWOCR_ORT_SHARED"] = "1"
    _shared = (rec_inflight(_ri, "gpu"), rec_inflight(_NS2(rec_async=True, rec_inflight=2), "gpu"))
    os.environ.pop("FLOWOCR_ORT_SHARED")
    if _env_old is not None:
        os.environ["FLOWOCR_ORT_SHARED"] = _env_old
    check("rec_inflight：auto 单独跑 GPU 2 / CPU 1；接在共享服务上 auto 取 1、显式给数照给",
          _alone == (2, 1) and _user == 2 and _shared == (1, 2), (_alone, _user, _shared))
    from flowocr.extract import recort as _rc

    class _FakeCli:                                  # 记下 OrtRec.predict 每次发出去的批（不起服务）
        pre, sent = False, []

        def run(self, name, x):
            self.sent.append(tuple(x.shape))
            import numpy as _np
            return _np.zeros((x.shape[0], x.shape[-1] // 8), _np.int64), _np.zeros((x.shape[0], x.shape[-1] // 8), _np.float32)
    _orec = _rc.OrtRec.__new__(_rc.OrtRec)
    _orec.max_batch, _orec.grid, _orec.cli, _orec.pre_on_server, _orec.ladder = 16, 320, _FakeCli(), False, ()
    _orec.t, _orec.labels, _orec.vertical = {"pre": 0.0, "decode": 0.0}, ["_"], True
    import numpy as _np
    _orec.predict([_np.zeros((48, 2560, 3), _np.uint8)] * 16 + [_np.zeros((48, 320, 3), _np.uint8)] * 16)
    check("OrtRec.predict 按 batch_cap 拆批：16 张宽 2560 拆成两批各 8 张，16 张宽 320 照旧一批 16",
          sorted(s[0] for s in _FakeCli.sent if s[-1] == 2560) == [8, 8] and [s[0] for s in _FakeCli.sent if s[-1] == 320] == [16],
          _FakeCli.sent)
    check("recort.batch_cap：批 × 张量宽 ≤ 20480、取 2 的幂（宽 ≤ 1280 → 16，1600–2560 → 8，2880 / 3200 → 4）",
          [_rc.batch_cap(w) for w in range(320, 3201, 320)] == [16] * 4 + [8] * 4 + [4] * 2)
    _src_srv = (ROOT / "src/flowocr/extract/ort_server.py").read_text(encoding="utf-8")
    _admit_cls = next(n for n in ast.parse(_src_srv).body if isinstance(n, ast.ClassDef) and n.name == "Admit")
    _ns_ad = {"contextlib": __import__("contextlib"), "threading": __import__("threading"), "time": __import__("time")}
    exec(compile(ast.Module([_admit_cls], []), "ort_server.Admit", "exec"), _ns_ad)
    _det = _ns_ad["Admit"](4, "img")
    check("ort_server.Admit 的单位：img 按张数（竖屏 / 裁切也一样）、bw 按 批 × 张量宽",
          _det.units((4, 3, 960, 544)) == _det.units((4, 3, 544, 960)) == 4 and _ns_ad["Admit"](20480).units((8, 3, 48, 2560)) == 20480)
    _ad = _ns_ad["Admit"](10)
    _got = []
    _waits = []
    with _ad(30) as _w0:                            # 手上没有时超过上限的也放（不死锁）
        _got.append(_ad.used)
        _waits.append(_w0)
    with _ad(6):
        def _second():
            with _ad(6) as _w:
                _got.append(_ad.used)
                _waits.append(_w)
        _t = __import__("threading").Thread(target=_second)
        _t.start()
        _t.join(0.3)
        _blocked = _t.is_alive()                    # 6 + 6 > 10：第二个要等
    _t.join(2)
    check("ort_server.Admit：单个超上限的照放；在算的加上新来的超上限就等，放掉之后再进；`as` 拿到这次等了多久（秒）",
          _got[0] == 30 and _blocked and not _t.is_alive() and _got[-1] == 6
          and _waits[0] < 0.1 and _waits[-1] >= 0.25, (_got, _blocked, _waits))
    # 先来后到（2026-12-06）：在算 6、大请求 6 在等时，装得下的小请求 2（6 + 2 ≤ 10）也排在它后面；
    # 放掉之后大请求进、而且它还在算的时候小请求就能跟进——靠的是放行后那一下唤醒：
    # 包一层 cv.wait 把次序钉死（大请求被唤醒后，等小请求复查完、回去等着了才出队），小请求只能被那一下叫醒，不靠线程调度碰运气。
    _th = __import__("threading")
    _ad = _ns_ad["Admit"](10)
    _big_in, _big_go, _small_in = _th.Event(), _th.Event(), _th.Event()
    _orig_wait, _n_small_waits = _ad.cv.wait, [0]

    def _wait(timeout=None):
        _who = _th.current_thread().name
        if _who == "small":
            _n_small_waits[0] += 1
            return _orig_wait(timeout)
        _r = _orig_wait(timeout)
        if _who == "big":
            _t0 = __import__("time").perf_counter()       # 小请求第 1 次等是在释放之前；第 2 次 = 复查完回去等了（谁先醒都一样）
            while _n_small_waits[0] < 2 and __import__("time").perf_counter() - _t0 < 2:
                _orig_wait(0.01)                        # 放开锁，让小请求复查（队首还是大请求）、回去等
        return _r
    _ad.cv.wait = _wait

    def _big_fn():
        with _ad(6):
            _big_in.set()
            _big_go.wait(2)

    def _small_fn():
        with _ad(2):
            _small_in.set()
    with _ad(6):
        _big = _th.Thread(target=_big_fn, name="big", daemon=True)
        _big.start()
        for _ in range(200):                            # 等大请求进了等待队（旧代码没有队：等满 1 s 照样往下走，在插队那一步失败）
            if getattr(_ad, "q", None):
                break
            __import__("time").sleep(0.005)
        _small = _th.Thread(target=_small_fn, name="small", daemon=True)
        _small.start()
        _jumped = _small_in.wait(0.3)                   # 在算 6 + 2 ≤ 10，只看"装得下"就会插队
    _big_entered = _big_in.wait(3)
    _followed = _small_in.wait(1) and not _big_go.is_set()   # 大请求还占着 6 时小请求跟进
    _big_go.set()
    _big.join(2)
    _small.join(2)
    check("ort_server.Admit 先来后到：有人在等时装得下的新来者也排队、不插到前面；队首放行后唤醒下一个装得下的（大请求还在算时小请求就跟进）；队清空",
          not _jumped and _big_entered and _followed and not getattr(_ad, "q", None) and _ad.used == 0,
          (_jumped, _big_entered, _followed, getattr(_ad, "q", None), _ad.used))
    # 等的时候被打断（异常）：出队并唤醒，后面装得下的不会永远等一个不会来的队首
    _ad = _ns_ad["Admit"](10)
    _orig_wait = _ad.cv.wait

    def _wait(timeout=None):
        if _th.current_thread().name == "victim":
            raise RuntimeError("打断")
        return _orig_wait(timeout)
    _ad.cv.wait = _wait
    _victim_err, _next_in = [], _th.Event()

    def _victim_fn():
        try:
            with _ad(6):
                pass
        except RuntimeError as e:
            _victim_err.append(e)

    def _next_fn():
        with _ad(2):
            _next_in.set()
    with _ad(6):
        _v = _th.Thread(target=_victim_fn, name="victim", daemon=True)
        _v.start()
        _v.join(2)
        _n = _th.Thread(target=_next_fn, daemon=True)
        _n.start()
        _next_ok = _next_in.wait(1)                     # 在算 6 + 2 ≤ 10、队里没人：立刻进
    _n.join(2)
    check("ort_server.Admit：等的时候被打断的请求出队，异常照抛；后面装得下的照常放行，队清空、令牌归零",
          len(_victim_err) == 1 and _next_ok and not getattr(_ad, "q", None) and _ad.used == 0,
          (_victim_err, _next_ok, getattr(_ad, "q", None), _ad.used))
    _infer = _src_srv[_src_srv.index("    def infer("):_src_srv.index("    if a.warm and a.per_shape:")]
    _warm = _src_srv[_src_srv.index("    def warm("):_src_srv.index("    def infer(")]
    check("ort_server：推理和预热都过准入（admits[name]）；推理把这次准入等了多久回给客户端（`admit_ms`）",
          "admits[name](admits[name].units(shape))" in _infer and "admits[name](admits[name].units(shape))" in _warm
          and '"admit_ms": admit_s * 1000' in _infer)
    _ltl = next(n for n in ast.parse(_src_srv).body if isinstance(n, ast.FunctionDef) and n.name == "load_timeline")
    _ns_tl = {"json": json, "sys": sys, "__file__": str(ROOT / "src/flowocr/extract/ort_server.py")}
    exec(compile(ast.Module([_ltl], []), str(ROOT / "src/flowocr/extract/ort_server.py"), "exec"), _ns_tl)
    _env_tl = os.environ.pop("FLOWOCR_TIMELINE", None)
    try:
        _off = _ns_tl["load_timeline"]()
        with tempfile.TemporaryDirectory() as _td:
            os.environ["FLOWOCR_TIMELINE"] = str(Path(_td) / "x.tl.jsonl")
            _tlm = _ns_tl["load_timeline"]()
            _tlm.span("ort_run", 1.0, 2.0, ["rec", [1, 3, 48, 320]])
            _tlm.dump()
            _lines = (Path(_td) / "x.tl.jsonl.ort.jsonl").read_text(encoding="utf-8").splitlines()
    finally:
        os.environ.pop("FLOWOCR_TIMELINE", None)
        if _env_tl is not None:
            os.environ["FLOWOCR_TIMELINE"] = _env_tl
    check("ort_server.load_timeline：没开 --timeline 时返回 None；开着时写 `<路径>.ort.jsonl`（角色 ort）",
          _off is None and json.loads(_lines[0])["_meta"]["role"] == "ort" and json.loads(_lines[1])["k"] == "ort_run", _lines[:2])
    import contextlib as _cl
    import importlib.util as _ilu
    import io as _io
    _spec = _ilu.spec_from_file_location("_tlr", ROOT / "dev_tools" / "timeline_report.py")
    _tlr = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_tlr)
    _ev = [{"role": "ort", "th": "c1", "k": "ort_req", "t0": 9.9, "t1": 10.2, "a": "rec"},       # 跨窗口左边的请求：整个不算
           {"role": "ort", "th": "c1", "k": "ort_run", "t0": 10.0, "t1": 10.1, "a": ["rec", [1]]},
           {"role": "ort", "th": "c1", "k": "ort_out", "t0": 10.1, "t1": 10.2, "a": "rec"},
           {"role": "ort", "th": "c1", "k": "ort_req", "t0": 11.0, "t1": 12.0, "a": "rec"},
           {"role": "ort", "th": "c1", "k": "ort_run", "t0": 11.2, "t1": 11.9, "a": ["rec", [1]]},
           {"role": "ort", "th": "c2", "k": "ort_run", "t0": 11.0, "t1": 11.5, "a": ["rec", [1]]},   # 别的线程上、不属于任何请求
           {"role": "main", "th": "MainThread", "k": "rec_infer", "t0": 10.9, "t1": 12.1, "a": 1}]
    _buf = _io.StringIO()
    with _cl.redirect_stdout(_buf):
        _tlr.server_split(_ev, 10.0, 20.0)
    _buf2 = _io.StringIO()
    with _cl.redirect_stdout(_buf2):
        _tlr.server_split(_ev + [{"role": "main", "th": "MainThread", "k": "rec_infer", "t0": 15.0, "t1": 16.0, "a": 1}], 10.0, 20.0)
    check("timeline_report：服务端各段按所属请求收（跨窗口边的请求整个进或整个不进，别的线程的不串），\"其它\"不会是负数；"
          "两边请求数对不上时标出集合差",
          "rec 1 次" in _buf.getvalue() and "推理   0.70" in _buf.getvalue() and "其它  0.30" in _buf.getvalue()
          and "差值含窗口边上的请求" not in _buf.getvalue() and "客户端 2 次、服务端 1 次" in _buf2.getvalue(), (_buf.getvalue(), _buf2.getvalue()))
    check("ort_server：每次请求记 ort_sess / ort_run / ort_req 进时间线（关着时只多几次 None 判断）；断开连接和管道收尾时落盘",
          all(f'tl.span("{k}"' in _infer for k in ("ort_sess", "ort_run", "ort_req")) and "if tl is not None:" in _infer
          and _src_srv.count("on_close=tl_dump") == 2 and "    tl_dump()\n    return 0" in _src_srv)
    _bt = ast.parse((ROOT / "src/flowocr/analyze/build_tracks.py").read_text(encoding="utf-8"))
    _keys = set()
    # 只认 o / p / a / b / x 这几个名字的观测 dict（这几个函数现在就这么叫）；改了变量名要跟着改这里，不然新读的键扫不到
    for _fn in (n for n in _bt.body if isinstance(n, ast.FunctionDef) and n.name in ("build_runs", "rejoin_split_lines", "estimate_shift", "_joined")):
        for _n in ast.walk(_fn):
            if isinstance(_n, ast.Subscript) and isinstance(_n.slice, ast.Constant) and isinstance(_n.slice.value, str) \
                    and isinstance(_n.value, ast.Name) and _n.value.id in ("o", "p", "a", "b", "x"):
                _keys.add(_n.slice.value)
            if isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute) and _n.func.attr == "get" \
                    and isinstance(_n.func.value, ast.Name) and _n.func.value.id in ("o", "p", "a", "b", "x") \
                    and _n.args and isinstance(_n.args[0], ast.Constant):
                _keys.add(_n.args[0].value)
    from flowocr.artifacts import obsio as _obsio
    check("obsio.RUN_FIELDS 覆盖 build_runs / rejoin_split_lines / estimate_shift / _joined 从观测里读的全部键（阶段 2 只投影这几个，漏了是静默的）",
          _keys and _keys <= set(_obsio.RUN_FIELDS), sorted(_keys))
    _src_ro = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    _sos = _src_ro[_src_ro.index("def start_ort_services"):_src_ro.index("def run_parallel")]
    check("start_ort_services 只起一个服务（det 并进 rec）、带 --admit；FLOWOCR_ORT_ADDR 两个模型指同一个端口",
          _sos.count("subprocess.Popen(") == 1 and '"--admit", admit' in _sos and 'for m, _ in want]' in _sos
          and ":img,rec={recort.BATCH_AREA}:bw" in _sos and "env[SHARED_ENV] = \"1\"" in _sos)
    from flowocr.extract import ocr_args as _oa
    check_args = lift("check_args", {"ocr_args": _oa})
    _ok = True
    try:
        check_args(_oa.parse_args(["v.mp4", "--out", "x"]))
    except SystemExit:
        _ok = False
    check("check_args：默认的 --det-batch auto 不报错、--det-batch 0 报错",
          _ok and raises(lambda: check_args(_oa.parse_args(["v.mp4", "--out", "x", "--det-batch", "0"])), SystemExit))

    class FakeDet:
        def __init__(self, fail_at=None):
            self.calls, self.fail_at = 0, fail_at

        def infer_batch(self, imgs):
            self.calls += 1
            if self.fail_at is not None and self.calls == self.fail_at:
                raise RuntimeError("假的：推理炸了")
            return ("x", [int(im) for im in imgs])

        def post_batch(self, state):
            return [((v, len(state[1])), None) for v in state[1]]

        def predict_batch(self, imgs):
            return self.post_batch(self.infer_batch(imgs))

    def seq(n, batch, look, fail_at=None, take=None):
        g = det_stream(iter([fake_frame(i, i, image=i) for i in range(n)]), FakeDet(fail_at), batch, False, look)
        out = []
        try:
            for item in g:
                out.append((item[0], item[3]))
                if take is not None and len(out) >= take:
                    g.close()
                    break
        except RuntimeError as exc:
            out.append(("err", str(exc)))
        return out

    same = all(seq(n, b, 0) == seq(n, b, 1) for n in range(0, 18) for b in (2, 4))
    err0, err1 = seq(11, 2, 0, fail_at=3), seq(11, 2, 1, fail_at=3)
    t = _th.Thread(target=lambda: seq(40, 4, 1, take=3), daemon=True)
    t.start()
    t.join(5)
    check("det 流水：0 / 1 两档同序同值（0~17 帧、批 2 / 4，含尾批）；推理出错两档交出同样多帧再抛同一个错；提前关不卡",
          same and err0 == err1 and err1[-1] == ("err", "假的：推理炸了") and len(err1) == 5 and not t.is_alive(), (err0, err1))

    # 关闭时段只省检测：真实 PTS、空帧推进、混合批维和 pregate 的前帧都要保留。
    import numpy as np
    from flowocr.extract import regions as RG
    times = [0.03, 0.10, 0.18, 0.26, 0.34, 0.43, 0.51, 0.62, 0.72]
    group = RG.from_spec({"name": "closed", "rects": [
        {"box": [0, 0, 100, 100], "neg": True, "t": [0.15, 0.45]},
        {"box": [0, 0, 100, 100], "neg": True, "t": [0.7, None]},
    ]}, 4, 4)
    namespace = {"itertools": __import__("itertools"), "time": _time, "stage": lambda k, t0: None,
                 "cv2": NS(COLOR_BGR2GRAY=0, cvtColor=lambda f, _: f[:, :, 0].copy()),
                 "pregate_of": lambda gray, prev, polys: (gray, prev)}
    masked_stream = lift("det_stream", namespace)
    passed = []
    for batch, look in [(b, l) for b in (1, 2, 4) for l in (0, 1)]:
        frames = [np.full((4, 4, 3), i, np.uint8) for i in range(len(times))]
        from flowocr.extract.framesource import Frame as _Fr
        source = RG.MaskedSource([_Fr(i, t, f, i, i) for i, (t, f) in enumerate(zip(times, frames))], group)
        calls = []
        class ClosedDet:
            def infer_batch(self, images):
                calls.append(tuple(id(f) for f in images))
                return len(images)
            def post_batch(self, size):
                return [([size], []) for _ in range(size)]
            def predict_batch(self, images):
                return self.post_batch(self.infer_batch(images))
            def predict(self, frame):
                return self.predict_batch([frame])[0]
        detector = ClosedDet()
        got = list(masked_stream(source, detector, batch, True, look))
        expected = [tuple(id(f) for f in frames[i:i+batch]) for i in range(0, len(times), batch)
                    if not all(source.detection_closed_at(t) for t in times[i:i+batch])]
        passed.append(calls == expected and len(got) == len(times) and
                      all(row[0] == i and row[1] == times[i] and row[2] is frames[i] and
                          (row[4][1] is None if i == 0 else np.array_equal(row[4][1], frames[i-1][:, :, 0]))
                          for i, row in enumerate(got)))
    check("关闭检测：只省整批 / 尾批，混合批不压缩；真实帧和 PTS 全交付，灰度前帧照常推进（含逐帧批 1）", all(passed), passed)
    empty_source = RG.MaskedSource([], RG.from_spec({"name": "all", "rects": []}, 4, 4))
    positive = RG.MaskedSource([], RG.from_spec({"name": "pos", "rects": [
        {"box": [0, 0, 100, 100], "t": [1, 2]}]}, 4, 4))
    check("关闭判据：None 是无限制，负矩形未生效是开放，正矩形未生效是关闭；切点用真实 PTS、右端开",
          not empty_source.detection_closed_at(0) and not source.detection_closed_at(0.1499)
          and source.detection_closed_at(0.15) and not source.detection_closed_at(0.45)
          and positive.detection_closed_at(0.99) and not positive.detection_closed_at(1)
          and positive.detection_closed_at(2))

    # ④ 字节预算的等待里主流交到块尾：辅助帧要放行（原来 main_eof 只在进等待前算一次，Codex P1）
    from flowocr.extract import decode_shards as dsh
    s = dsh.ShardedSource("v", lanes=["hw"], blocks=[(None, None)], stream=fake_stream(), window=window2(0, 2),
                          width=4, height=4, hwaccel="cuda", aux_remote=None, budget_mb=0.00001)
    b = NS(k=0, last_main=None, max_cell=1, waiting=0, throttled=False, nbytes=0, err=None, aux_done=False)
    s._buffered = 10_000
    done = []

    def admit():
        with s._cv:
            s._admit(b, 100)
        done.append(True)

    th = _th.Thread(target=admit, daemon=True)
    th.start()
    _time.sleep(0.3)
    blocked = not done
    with s._cv:
        b.last_main = fake_frame(30, 1)                           # 桶 1 是块里最后可能的那个桶
        s._cv.notify_all()
    th.join(3)
    check("ShardedSource：辅助帧被预算挡着时主流交到块尾，等待当场放行（不等到收摊）", blocked and done == [True], (blocked, done))
    s.close()

    # ⑤ 硬解交付不对、子进程没清干净：监督者退 EXIT_HW_UNCLEAN（不是 75），广播那条路 run_groups 就不整批重跑（Codex P1）
    from flowocr.extract import supervisor as sv
    runs = []

    def fake_run(argv, env):
        runs.append(argv)
        return sv.EXIT_HW_MISMATCH, False

    with mock.patch.object(sv, "_run_worker", fake_run), mock.patch.dict(sv.os.environ, {"FLOWOCR_DECODE_HUB": "tcp://x"}):
        rc_hub = sv.supervise(["v"])
    runs_hub = len(runs)
    env = {k: v for k, v in sv.os.environ.items() if k != "FLOWOCR_DECODE_HUB"}
    with mock.patch.object(sv, "_run_worker", fake_run), mock.patch.dict(sv.os.environ, env, clear=True):
        rc_one = sv.supervise(["v"])
    check("硬解交付不对 + 子进程没清干净：监督者退 EXIT_HW_UNCLEAN（单组不起第二趟；广播那条路也不交给 run_groups 重跑）",
          rc_hub == rc_one == sv.EXIT_HW_UNCLEAN and runs_hub == 1 and len(runs) == 2, (rc_hub, rc_one, len(runs)))

    # run_groups.main 整条跑（假的组 / 广播进程 / 共享服务，不起任何子进程）：这一批自己起的进程没确认退出就不整批重跑（Codex 复审 P1）
    import types as _types
    from flowocr.extract import run_groups as rgm

    class Done:
        def __init__(self, rc):
            self.returncode = rc

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

        def kill(self):
            pass

    class Srv:
        def __init__(self, stuck):
            self.stuck, self.dead = stuck, False

        def kill(self):
            self.dead = not self.stuck

        def poll(self):
            return 0 if self.dead else None

        def wait(self, timeout=None):
            if not self.dead:
                raise rgm.subprocess.TimeoutExpired("假服务", timeout)
            return 0

    def batch(group_rc, srv_stuck=False, hub_ok=True):
        srv = Srv(srv_stuck)
        fake_r = _types.ModuleType("flowocr.extract.run_ocr2")
        fake_r.start_ort_services = lambda *a: ([srv], {})
        hub = NS(proc=Done(0), started=NS(is_set=lambda: True), close=lambda: hub_ok)
        retries = []
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(sys.modules, {"flowocr.extract.run_ocr2": fake_r}), \
                mock.patch.object(sys.modules["flowocr.extract"], "run_ocr2", fake_r, create=True), \
                mock.patch.object(rgm, "group_names", return_value=["a", "b"]), \
                mock.patch.object(rgm, "hub_wanted", return_value=""), \
                mock.patch.object(rgm, "Hub", return_value=hub), \
                mock.patch.object(rgm.subprocess, "Popen", side_effect=lambda *a, **k: Done(group_rc)), \
                mock.patch.object(rgm.subprocess, "call", side_effect=lambda c, **k: retries.append(c) or 0), \
                mock.patch("builtins.print"):
            rc = rgm.main(["v.mp4", "--regions", "r.json", "--outdir", td])
        return rc, len(retries)

    got = {"都退了": batch(sv.EXIT_HW_MISMATCH), "共享服务没退": batch(sv.EXIT_HW_MISMATCH, srv_stuck=True),
           "广播进程没退": batch(sv.EXIT_HW_MISMATCH, hub_ok=False), "组报 76": batch(sv.EXIT_HW_UNCLEAN)}
    check("run_groups：硬解交付不对时，组 / 广播进程 / 共享服务都确认退了才整批软解重跑；任何一样没退就不重跑、退 EXIT_HW_UNCLEAN",
          got == {"都退了": (0, 2), "共享服务没退": (sv.EXIT_HW_UNCLEAN, 0), "广播进程没退": (sv.EXIT_HW_UNCLEAN, 0),
                  "组报 76": (sv.EXIT_HW_UNCLEAN, 0)}, got)

    # ⑥ 参数：rec_inflight auto、det_lookahead 只收 0 / 1、ort_server_extra 进 config 且只赦免空
    from flowocr.extract import ocr_args
    ri = lift("rec_inflight", {"SHARED_ENV": "FLOWOCR_ORT_SHARED"})
    a = ocr_args.parse_args(["x.mp4", "--out", "o.jsonl"])
    a3 = ocr_args.parse_args(["x.mp4", "--out", "o.jsonl", "--rec-inflight", "3"])
    check("rec_inflight：auto = GPU 2 / CPU 1；显式给数 CPU 上也照给的；同步路径 1",
          a.rec_inflight == "auto" and ri(a, "gpu") == 2 and ri(a, "cpu") == 1 and ri(a3, "cpu") == 3
          and ri(NS(rec_async=False, rec_inflight=2), "gpu") == 1, a.rec_inflight)
    try:
        ocr_args.parse_args(["x.mp4", "--out", "o.jsonl", "--det-lookahead", "2"])
        la_ok = False
    except SystemExit:
        la_ok = True
    c0 = ocr_args.config_of(["x.mp4", "--out", "o.jsonl"])
    c1 = ocr_args.config_of(["x.mp4", "--out", "o.jsonl", "--ort-server-extra=--cudnn-conv-search HEURISTIC"])
    old = {k: v for k, v in c0.items() if k != "ort_server_extra"}
    check("--det-lookahead 只收 0 / 1；--ort-server-extra 进 config：没这个键的旧产物照复用，非空的不复用",
          la_ok and c1["ort_server_extra"] == "--cudnn-conv-search HEURISTIC" and not ocr_args.config_differs(old, c0)
          and "ort_server_extra" in ocr_args.config_differs(c0, c1), ocr_args.config_differs(c0, c1))
    sa = lift("ort_server_args", {"os": __import__("os"), "trt_plan": lambda a: {"server_args": [], "why": ""},   # TRT 的那份在 t_trt_backend
                                  "ocr_args": NS(gpu_ep=lambda: "cuda"), "coreml_server_args": lambda a: []})      # CoreML 的那份在 t_coreml_backend
    ax = ocr_args.parse_args(["x.mp4", "--out", "o.jsonl", "--ort-server-extra=--threads 4"])
    g, c = sa(ax, "gpu"), sa(ax, "cpu")
    a_on = ocr_args.parse_args(["x.mp4", "--out", "o.jsonl", "--ort-spin", "on"])
    check("ort_server_args：GPU 预热、按形状分 session；CPU 不预热、--per-shape 0；两边默认都 --spin 0（--ort-spin on 才自旋）；"
          "--ort-server-extra 原样追加在最后",
          "--warm" in g and "--per-shape" not in g and "--warm" not in c and c[c.index("--per-shape") + 1] == "0"
          and g[g.index("--spin") + 1] == c[c.index("--spin") + 1] == "0" and "--spin" not in sa(a_on, "gpu")
          and g[-2:] == c[-2:] == ["--threads", "4"], (g, c))
    a_old = ocr_args.parse_args(["x.mp4", "--out", "o.jsonl", "--ort-arena-extend", "pow2", "--ort-cublas-ws", "off"])
    g_old = sa(a_old, "gpu")
    check("ort_server_args：GPU 默认带 --arena-extend same / --cublas-ws :4096:1，CPU 不带；pow2 / off 回退时都不带；"
          "两个键在 NOISE_EQUIV（显存怎么分不改读数，defaults 1.41）",
          g[g.index("--arena-extend") + 1] == "same" and g[g.index("--cublas-ws") + 1] == ":4096:1"
          and "--arena-extend" not in c and "--cublas-ws" not in c
          and "--arena-extend" not in g_old and "--cublas-ws" not in g_old
          and {"ort_arena_extend", "ort_cublas_ws"} <= ocr_args.NOISE_EQUIV, (g, c, g_old))


def t_analysis_speed() -> None:
    """阶段二提速（analysis-speed 计划）的**逐位等价**：旧实现原样抄在这里当 oracle，固定种子随机对拍。"""
    print("analysis_speed（旧实现对拍）")
    import random
    from difflib import SequenceMatcher as SM
    from types import SimpleNamespace as NS

    from flowocr.analyze import build_tracks as BT
    from flowocr.analyze import uigate as UG
    from flowocr import textfold as TFOLD

    rnd = random.Random(20260924)
    alpha = "あいうえおかきくけこアイウエ…！、。abcAB12 "

    def rs(lo=0, hi=14):
        return "".join(rnd.choice(alpha) for _ in range(rnd.randint(lo, hi)))

    def old_text_sim(a, b, prefix_min=0):
        if not a or not b:
            return 0.0
        if a == b:
            return 1.0
        if (a.startswith(b) or b.startswith(a)) and min(len(a), len(b)) >= prefix_min:
            return 0.95
        return SM(None, a, b).ratio()

    bad = 0
    for _ in range(4000):
        a = rs()
        b = rnd.choice([rs(), a[:rnd.randint(0, len(a))], a + rs(0, 3), a[:-1] + rs(1, 1) if a else rs()])
        thr = rnd.choice([0.0, 0.5, 0.8, 0.9, 0.95, 1.0])
        pm = rnd.choice([0, 2, 5])
        bad += BT.text_sim_at_least(a, b, thr, pm) != (old_text_sim(a, b, pm) >= thr)
        bad += BT.text_sim(a, b, pm) != old_text_sim(a, b, pm)
    check("text_sim / text_sim_at_least 对旧定义逐位相同（4000 组随机串、六档门、三档 prefix_min）", bad == 0, bad)

    def old_best_overlap(head, tail, min_k=4, thr=0.85):
        best_k, best_score = 0, 0.0
        for k in range(min_k, min(len(head), len(tail)) + 1):
            ratio = SM(None, head[-k:], tail[:k]).ratio()
            if ratio < thr:
                continue
            score = ratio * k
            if score > best_score:
                best_k, best_score = k, score
        return best_k

    bad = 0
    for _ in range(3000):
        mid = rs(0, 12)
        head, tail = rs(0, 12) + mid, mid + rs(0, 12)
        if rnd.random() < 0.3:
            tail = rs(0, 20)
        bad += BT.best_overlap(head, tail) != old_best_overlap(head, tail)
    check("best_overlap 对旧实现逐位相同（3000 组，一半造了真重叠）", bad == 0, bad)

    def old_footprints(items, thr=0.6):
        fps = []
        for it in sorted(items, key=lambda x: x.t0):
            for f in fps:
                if UG.iou(f.box, it.box) >= thr:
                    f.items.append(it)
                    n = len(f.items)
                    f.box = [int((f.box[k] * (n - 1) + it.box[k]) / n) for k in range(4)]
                    break
            else:
                fps.append(UG.Footprint(box=list(it.box), items=[it]))
        return fps

    bad = 0
    for _ in range(40):
        items = []
        for i in range(rnd.randint(5, 250)):
            x, y = rnd.uniform(0, 1800), rnd.uniform(0, 1000)
            if rnd.random() < 0.5 and items:
                bx = items[rnd.randrange(len(items))].box
                x, y = bx[0] + rnd.uniform(-8, 8), bx[1] + rnd.uniform(-8, 8)
            w, h = rnd.uniform(20, 400), rnd.uniform(15, 60)
            items.append(UG.Item((x, y, x + w, y + h), rnd.randint(0, 10 ** 7), 0, "t", key=i))
        new = UG.footprints(items)
        old = old_footprints(items)
        bad += [(f.box, [it.key for it in f.items]) for f in new] != [(f.box, [it.key for it in f.items]) for f in old]
    check("uigate.footprints（网格索引）对逐个扫的旧实现：框位和成员顺序全同（40 组随机框集，一半贴着已有框）", bad == 0, bad)
    check("footprints：thr = 0 当场报错（网格索引靠 IoU ≥ thr > 0 ⇒ 有交集）",
          raises(lambda: UG.footprints([UG.Item((0, 0, 1, 1), 0, 0, "t")], thr=0.0), ValueError))

    def old_typewriter_growth(prev_box, prev_text, cur_box, cur_text, min_chars=BT.TYPEWRITER_MIN_CHARS):
        a, b = "".join(prev_text.split()), "".join(cur_text.split())
        if len(a) < max(1, min_chars) or len(b) <= len(a):
            return False
        fa, fb = TFOLD.fold(a), TFOLD.fold(b)     # 前缀比较先折字形（2026-10-05）；对拍的是"几何先判"这次重排
        if len(a) < 2:
            if not fb.startswith(fa):
                return False
        elif SM(None, fa, fb[:len(fa)]).ratio() < 0.8:
            return False
        ah, bh = prev_box[3] - prev_box[1], cur_box[3] - cur_box[1]
        if max(ah, bh) / max(1.0, min(ah, bh)) > 1.4:
            return False
        lo, hi = max(prev_box[1], cur_box[1]), min(prev_box[3], cur_box[3])
        if hi - lo < 0.6 * min(ah, bh):
            return False
        tol = 0.6 * min(ah, bh)
        grew_right = abs(cur_box[0] - prev_box[0]) <= tol and cur_box[2] > prev_box[2]
        grew_both = (cur_box[0] <= prev_box[0] + tol and cur_box[2] >= prev_box[2] - tol
                     and abs((cur_box[0] + cur_box[2]) - (prev_box[0] + prev_box[2])) <= 2 * tol)
        return grew_right or grew_both

    bad = 0
    for _ in range(4000):
        a = rs(0, 8)
        b = rnd.choice([a + rs(0, 6), rs(0, 14), a[:1] + rs(0, 6)])
        pb = [rnd.uniform(0, 100), rnd.uniform(0, 100), 0, 0]
        pb[2], pb[3] = pb[0] + rnd.uniform(10, 300), pb[1] + rnd.uniform(10, 60)
        cb = [pb[0] + rnd.uniform(-20, 20), pb[1] + rnd.uniform(-20, 20), 0, 0]
        cb[2], cb[3] = cb[0] + rnd.uniform(10, 400), cb[1] + rnd.uniform(10, 70)
        mc = rnd.choice([1, 2])
        # 旧实现写死框高比 1.4；默认 2026-09-24 放到 1.7，逐位对拍在同一个 1.4 上比
        bad += BT.typewriter_growth(pb, a, cb, b, mc, h_ratio=1.4) != old_typewriter_growth(pb, a, cb, b, mc)
    check("typewriter_growth（几何先判、文本后算）对旧实现逐位相同（4000 组，含 1 字那一支）", bad == 0, bad)
    # yuka-f1 遮罩臂 `はいはーい…`：半截框 35 px、整句框被 det 撑到 53 px（1.51 倍）——1.4 断链，默认 1.7 接上
    _half, _full = [428, 872, 758, 907], [424, 860, 1158, 913]
    check("打字机生长的框高比门默认 1.7：1.51 倍的框高变化照样算长出来的（1.4 时断链，ocr-regions §5.1）",
          BT.GROW_H_RATIO == 1.7
          and BT.typewriter_growth(_half, "はいはーい！私は橘", _full, "はいはーい！私は橘シェリーっていいますっ。")
          and not BT.typewriter_growth(_half, "はいはーい！私は橘", _full, "はいはーい！私は橘シェリーっていいますっ。",
                                       h_ratio=1.4))
    # zzz-s1 245.8 s：半截和整句的同一个字读成了不同字形（`!`/`！`、`っ`/`つ`、`よ`/`ょ`），逐字比 0.75 断链、首字晚 40 帧
    check("打字机生长判前缀先折字形（NFKC + 小书写假名）：`ビリー、行くよ!えっと…` 长成 `ビリー、行くょ！えつと…こうや…` 接得上；"
          "真换了字的仍不接",
          BT.typewriter_growth([676, 872, 1002, 899], "ビリー、行くよ!えっと…",
                               [678, 872, 1242, 899], "ビリー、行くょ！えつと…こうやればいいのかな")
          and not BT.typewriter_growth([676, 872, 1002, 899], "ビリー、来たね!さあね…",
                                       [678, 872, 1242, 899], "ビリー、行くょ！えつと…こうやればいいのかな"))

    def old_dominant(rs_):
        groups = []
        sm = SM(None)
        for r in rs_:
            dur = (r.t_end - r.t_start) / 1e6
            a = r.text
            la = len(a)
            if a:
                sm.set_seq1(a)
            for k, (rep, tot) in enumerate(groups):
                if not a or not rep:
                    continue
                if not (a == rep or a.startswith(rep) or rep.startswith(a)):
                    lb = len(rep)
                    if 3 * min(la, lb) < 2 * max(la, lb):
                        continue
                    sm.set_seq2(rep)
                    if sm.quick_ratio() < 0.8 or sm.ratio() < 0.8:
                        continue
                groups[k] = (rep if len(rep) >= la else a, tot + dur)
                break
            else:
                groups.append((a, dur))
        total = sum(t for _, t in groups)
        return max(t for _, t in groups) / total if total else 0.0

    bad = 0
    for _ in range(300):
        base = [rs(1, 10) for _ in range(rnd.randint(1, 6))]
        runs = []
        for _ in range(rnd.randint(1, 60)):
            t = rnd.choice(base)
            t = rnd.choice([t, t + rs(0, 2), t[:-1], rs(0, 10), ""])
            s0 = rnd.randint(0, 10 ** 7)
            runs.append(NS(text=t, t_start=s0, t_end=s0 + rnd.randint(1, 10 ** 6)))
        bad += BT.dominant_text_share(runs) != old_dominant(runs)
    check("dominant_text_share（每组一个 SequenceMatcher）对旧实现逐位相同（300 组随机 run 表，含空文本 / 抖动变体）", bad == 0, bad)


def t_edge_proc() -> None:
    """`--edge-proc`（回抠换进程）靠两个前提：①`EdgeRefiner` 对行**只做** `row.setdefault("edge", {})[键] = 证据`
    （那边的行是 `RowRef` 替身，只实现了这一件事）；②替身写证据 = 发 `("ev", 行号, 键, 证据)`。"""
    print("edge_proc（回抠换进程）")
    import re

    src = (ROOT / "src/flowocr/extract/edge_refine.py").read_text(encoding="utf-8")
    uses = [m.group(0) for m in re.finditer(r"\brow\b(?:\.\w+|\[)", src)]
    check("EdgeRefiner 对行只用 setdefault（RowRef 只替身了这一件事；加别的用法要同步改 edge_proc）",
          uses and set(uses) == {"row.setdefault"}, sorted(set(uses)))
    from flowocr.extract.edge_proc import RowRef
    sent = []
    r = RowRef(7, sent.append)
    r.setdefault("edge", {})["on"] = {"n": 1}
    check("RowRef：写证据就是发 (ev, 行号, 键, 证据)", sent == [("ev", 7, "on", {"n": 1})], sent)
    check("RowRef：碰 edge 以外的键当场报错（不静默丢）", raises(lambda: r.setdefault("text", ""), KeyError))
    from flowocr.extract import ocr_args as oa
    check("edge_proc 在 SCHEDULING（写进 config、分得开臂、不触发重建）",
          "edge_proc" in oa.SCHEDULING
          and not oa.same_arm(["v.mp4", "--out", "a"], ["v.mp4", "--out", "b", "--no-edge-proc"]))
    d = oa.parse_args(["v.mp4", "--out", "a"])
    check("拆进程：回抠那刀默认开", d.edge_proc)
    import contextlib
    import io as _io
    with contextlib.redirect_stderr(_io.StringIO()):
        _gone_aux = all(raises(lambda v=v: oa.parse_args(["v.mp4", "--out", "a", "--refine-aux", v]), SystemExit)
                        for v in ("nvdec", "cuvid"))
        _gone_fs = all(raises(lambda f=f: oa.parse_args(["v.mp4", "--out", "a", *f]), SystemExit)
                       for f in (["--decoder", "cv2"], ["--frame-select", "pts"]))
    check("--refine-aux nvdec / cuvid、--decoder、--frame-select 已删（frame-pts 计划）：解析器不认；config 里没有 decoder / frame_select / frame_id",
          _gone_aux and _gone_fs and not ({"decoder", "frame_select", "frame_id"} & set(oa.config_of(["v.mp4", "--out", "a"]))))
    # 2026-09-24 owner 定删掉的三个旋钮：解析器不认了；旧产物里记着的值不触发重建
    # （front_proc / det_proc 取任何值都不改产物、键留在 SCHEDULING；decode_cpu_lanes 只有 0 是空操作、进 REMOVED_NOOP）
    with contextlib.redirect_stderr(_io.StringIO()):
        gone = all(raises(lambda f=f: oa.parse_args(["v.mp4", "--out", "a", f]), SystemExit)
                   for f in ("--front-proc", "--det-proc"))
        gone = gone and raises(lambda: oa.parse_args(["v.mp4", "--out", "a", "--decode-cpu-lanes", "1"]), SystemExit)
    _now = oa.config_of(["v.mp4", "--out", "a"])
    check("--front-proc / --det-proc / --decode-cpu-lanes 已删：解析器不认；旧产物记着 front_proc=True / det_proc=True / decode_cpu_lanes=0 照样复用，"
          "decode_cpu_lanes=1 重建",
          gone and {"front_proc", "det_proc"} <= oa.SCHEDULING and oa.REMOVED_NOOP.get("decode_cpu_lanes") == 0
          and oa.config_differs({**_now, "front_proc": True, "det_proc": True, "decode_cpu_lanes": 0}, _now) == []
          and oa.config_differs({**_now, "decode_cpu_lanes": 1}, _now) == ["decode_cpu_lanes"])
    _ro = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    check("run_ocr2 不再引用 front_proc / det_proc / decode_cpu_lanes",
          not any(k in _ro for k in ("front_proc", "det_proc", "decode_cpu_lanes", "FrontProxy", "RemoteDet")))

    # 解码分片（decode-buffer §8.24）：块的规划、块的命令、拆进程规则
    from flowocr.extract import decode_shards as dsh
    from flowocr.extract import framesource as fsx
    from flowocr.extract.framegrid import Axis
    TB = Axis((1, 60))                             # 假视频的时间基 1/60：整数 pts 就是帧序号（start_time 0）
    bl = dsh.plan_blocks("v", window2(0, 100), TB, 10.0, kfs=[0, 240, 660, 720, 1500, 2994])
    check("plan_blocks：第一块从窗口起点（lo = None）、之后在 ≥ 起点 + 块长的关键帧处切（整数 pts）、首尾相接、最后一块到窗口尾（hi = None）；"
          "切完剩不到半块就不切（49.9 s 那个关键帧后面只剩 0.1 s，并进上一块）",
          bl == [(None, 660), (660, 1500), (1500, None)], bl)
    bl2 = dsh.plan_blocks("v", window2(20, 40), TB, 10.0, kfs=[300, 1800])
    check("plan_blocks：离起点不够一块 / 切完剩不到半块的关键帧不切", bl2 == [(None, None)], bl2)
    bl3 = list(dsh.iter_blocks(iter([0, 9000]), 0.0, 300.0, TB, 20.0))
    check("iter_blocks：关键帧来一个判一个（边探边切）；长 GOP 切出的就是长块（内存靠字节预算，不靠块长）",
          bl3 == [(None, 9000), (9000, None)], bl3)
    _kf2 = [120 * i for i in range(200)]
    tb2 = dsh.plan_blocks("v", window2(0, 600), TB, 60.0, kfs=_kf2, lanes=2)
    tb90 = dsh.plan_blocks("v", window2(0, 180), TB, 60.0, kfs=_kf2, lanes=2)
    check("plan_blocks 尾部按路数均分（rec-workload 计划 2026-10-16）：剩下不到 路数 × 块长 时每块取 剩下的 / 路数、逐块重算、不短于 10 s；"
          "90 s 窗口两路也切开；一路时和不均分一样；--end 0 时按容器时长均分",
          tb2 == [(None, 3600), (3600, 7200), (7200, 10800), (10800, 14400), (14400, 16200), (16200, 17160), (17160, None)]
          and tb90 == [(None, 2760), (2760, 4080), (4080, 4800), (4800, None)]
          and dsh.plan_blocks("v", window2(0, 600), TB, 60.0, kfs=_kf2, lanes=1)
          == [(None, 3600), (3600, 7200), (7200, 10800), (10800, 14400), (14400, None)]
          and dsh.plan_blocks("v", window2(0, None), TB, 60.0, kfs=_kf2, lanes=2, t1=300.0) == tb2,
          (tb2, tb90))
    check("解码分片同时在途的块默认 = 路数 + 1（尾部均分后先解完的那一路不用干等名额）",
          dsh.ShardedSource("v", lanes=["hw", "hw"], blocks=[(None, None)], stream=fake_stream(), window=window2(0, 2),
                            width=4, height=4, hwaccel="cuda").ahead == 3)
    _shard_behaviour_checks(dsh, fsx)
    _aux = {"clock": [60, 1, 2, 1], "scale": 0.35, "url": "tcp://x:1", "w": 672, "h": 378}
    cmd = fsx.build_ffmpeg_cmd("v.mp4", window=window2(0, 100), axis=TB, block=(660, 1500), aux=_aux)
    js = " ".join(cmd)
    check("build_ffmpeg_cmd 的块：精确 seek 到关键帧前半毫秒（不用 -noaccurate_seek：那时 -t 从解出的第一帧算，带 B 帧时块尾被截掉）、"
          "输入端 -t 从 seek 点读到块终点后 0.1 s、两路都按**整数 pts** 区间取",
          "-noaccurate_seek" not in cmd and cmd[cmd.index("-ss") + 1] == "10.999500"
          and abs(float(cmd[cmd.index("-t") + 1]) - (25.0 - 10.9995 + fsx.BLOCK_PAD_SEC)) < 1e-6
          and js.count(r"gte(t\,0)*gte(pts\,660)*lt(pts\,1500)*") == 2 and "-frames:v" not in cmd, js[:300])
    cmd0 = fsx.build_ffmpeg_cmd("v.mp4", window=window2(22, 100), axis=TB, block=(None, 1500), aux=_aux)
    js0 = " ".join(cmd0)
    check("build_ffmpeg_cmd 的**第一块**（lo = None）：照窗口精确 seek 到 T_a − δ − 1 ms，下界是窗口的桶号条件、上界是块终点的 pts",
          "-noaccurate_seek" not in cmd0 and abs(float(cmd0[cmd0.index("-ss") + 1]) - (11.0 - 0.0020005)) < 1e-6
          and "-t" in cmd0 and js0.count(r"gte(floor((t+0.0010005)*2/1)\,22)*lt(pts\,1500)*") == 2, js0[:300])
    cmdp = fsx.build_ffmpeg_cmd("v.mp4", window=window2(0, 100), axis=TB, block=(None, 1200), preroll_ticks=512)
    check("build_ffmpeg_cmd 的第一块在文件头：前摇平移照做，-t 加上前摇的秒数",
          "-ignore_editlist" in cmdp and float(cmdp[cmdp.index("-t") + 1]) > 20.0 + 512 / 60)
    check("build_ffmpeg_cmd：从关键帧起解的块不带前摇平移",
          raises(lambda: fsx.build_ffmpeg_cmd("v.mp4", window=window2(0, 100), axis=TB, block=(60, 1200), preroll_ticks=512),
                 ValueError))
    check("ShardedSource：路只认 hw / sw；有 hw 路要给 hwaccel；转发辅助流要给辅助桶",
          raises(lambda: dsh.ShardedSource("v", lanes=["gpu"], blocks=bl, stream=fake_stream(), window=window2(0, 100), width=4, height=4), ValueError)
          and raises(lambda: dsh.ShardedSource("v", lanes=["hw", "hw"], blocks=bl, stream=fake_stream(), window=window2(0, 100), width=4, height=4), ValueError)
          and raises(lambda: dsh.ShardedSource("v", lanes=["sw", "sw"], blocks=bl, stream=fake_stream(), window=window2(0, 100), width=4, height=4,
                                               aux_remote=object()), ValueError))
    with contextlib.redirect_stdout(_io.StringIO()):
        c1 = oa.parse_args(["v.mp4", "--out", "a", "--decode-shards", "3"])
        u1 = oa.resolve_split(c1)
        c2 = oa.parse_args(["v.mp4", "--out", "a", "--decode-shards", "3", "--workers", "2"])
        u2 = oa.resolve_split(c2)
        c3 = oa.parse_args(["v.mp4", "--out", "a", "--decode-shards", "2", "--no-edge-proc"])
        u3 = oa.resolve_split(c3)
    check("--decode-shards：默认组合按请求生效；撞上 --workers > 1 / 回抠开着却没 --edge-proc **安静让路**（不进 why、原因记 decode_shards_off）",
          c1.decode_shards == 3 and u1 == [] and c2.decode_shards == 0 and u2 == [] and c3.decode_shards == 0
          and "--workers" in c2.decode_shards_off and "edge-proc" in c3.decode_shards_off, (u1, u2, u3))
    with on_platform("Windows", "AMD64"):         # Apple silicon 上走 GPU 时默认 2 路（defaults-log 1.104，见 t_coreml_backend）
        _ds_default = oa.parse_args(["v.mp4", "--out", "a"]).decode_shards
    check("--decode-shards 默认 1 = 不分片（2026-09-24 起默认 2 路，2026-12-10 owner 改回默认关，defaults-log.md §1.18）",
          _ds_default == 1)
    _hw = [oa.config_of(["v.mp4", "--out", "a", "--decode-shards", n, "--decode-block", b]) for n, b in (("2", "10"), ("3", "20"))]
    check("decode_shards / decode_block 在 SCHEDULING：路数 / 块长不触发重建（全硬解逐字节相同）",
          {"decode_shards", "decode_block"} <= oa.SCHEDULING and oa.config_differs(*_hw) == [], oa.config_differs(*_hw))
    from flowocr.extract import ocr_parallel as opx
    with contextlib.redirect_stdout(_io.StringIO()):
        _child = oa.parse_args(["v.mp4", "--out", "a", "--workers", "3", *opx.CHILD_ARGS])
        oa.resolve_split(_child)
    check("--workers 的子进程显式关掉解码分片（子进程只看得见 --workers 1，父进程显式给的 --decode-shards N 会原样传下去；2026-09-24 审计）",
          _child.workers == 1 and _child.decode_shards == 0
          and "*ocr_parallel.CHILD_ARGS]" in (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8"))
    _pe = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    check("run_ocr2：分片因硬解开不了而关掉时，`_meta.proc_split.decode` 改记 0 + 原因（原来仍记请求的 3）",
          'meta["proc_split"]["decode"] = 0' in _pe)

    # 模块顶层不 import 推理库（最早为 `--front-proc` 立的、查的是 paddle / paddleocr，那个旋钮已删；2026-10 运行时去掉 Paddle 之后
    # 改查 onnxruntime：推理在 ORT 服务进程里，管线进程只有 `gpu_blocker` 用到它、各自 import，不白付 import 和一份 CUDA 上下文）
    # （decode-buffer §8.16）。静态查：模块顶层（含 if / try 块）不许出现这些 import
    import ast

    def top_imports(nodes):                              # 模块顶层语句，钻进 if / try / with，不进函数和类
        for n in nodes:
            if isinstance(n, ast.Import):
                yield from (a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom):
                yield (n.module or "").split(".")[0]
            elif not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for field in ("body", "orelse", "finalbody", "handlers"):
                    yield from top_imports(getattr(n, field, []) or [])

    mods = set(top_imports(ast.parse((ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")).body))
    _heavy = {m for m in mods if m == "onnxruntime" or m.startswith("paddle")}
    check("run_ocr2 顶层不 import onnxruntime / paddle*（要的地方各自 import）", not _heavy, sorted(_heavy))

    # 只解码进程的出错那条路（真起一个子进程，不碰 GPU）：有 hw 路却没给 hwaccel，子进程建取帧层就抛——回溯要在 start 里抛出来，close 要很快返回、子进程已退
    import time as _time

    from flowocr.extract import decode_proc as dpx
    dp = dpx.DecodeProxy()
    err = None
    try:
        dp.start({"video": "no-such-video.mp4", "lanes": ["hw", "hw"], "block_sec": 20.0, "H": 4, "W": 4, "slots": 2,
                  "aux": None, "source_kw": {"stream": fake_stream(duration=10.0), "window": window2(0, 20), "width": 4, "height": 4,
                                             "pix": "nv12", "hwaccel": None, "hw_threads": None}})
        for _ in dp:
            pass
    except RuntimeError as exc:
        err = str(exc)
    t0 = _time.perf_counter()
    dp.close()
    dt = _time.perf_counter() - t0
    check("decode_proc 出错：子进程的回溯在管线进程这边抛出来", err is not None and "Traceback" in err, (err or "")[-300:])
    check("decode_proc 出错：close 很快返回、子进程已退", dt < 10 and dp.child.proc.poll() is not None,
          (round(dt, 1), dp.child.proc.poll()))
    # 契约（效率分支复审）：serve 遇到取帧层里的 HwaccelMismatch、收摊又出错时，hello 之后**第一条**必须是 `hw`
    # （管线进程见到它才整段改软解重跑）；清理错误排在后面发 `err`，并且打到 stderr（管线已按 hw 退出、不会读那条 err）
    import contextlib as _cl
    import io as _io
    import threading as _thd
    from unittest import mock as _mock

    from flowocr.extract import framesource as _fsm
    _sent: list = []
    _faulted = _thd.Event()

    class _Conn:
        n = 0

        def recv(self):
            _Conn.n += 1
            if _Conn.n == 1:
                return ("go", {"H": 2, "W": 2, "slots": 1, "aux": None})
            _faulted.wait(10)                       # 收消息的线程：故障发出去之后管线进程才断开
            raise EOFError

        def close(self):
            pass

    def _send(msg):
        _sent.append(msg)
        if msg[0] in ("hw", "err"):
            _faulted.set()

    class _Src:
        def describe(self):
            return "假的取帧层"

        def __iter__(self):
            raise _fsm.HwaccelMismatch("假的：块内硬解交付错")

        def close(self):
            raise RuntimeError("假的：辅助流取消后读线程未退出")

    _err_buf = _io.StringIO()
    with _mock.patch.object(dpx.childproc, "connect", lambda: (_Conn(), _send)), \
            _mock.patch.object(dpx, "make_source", lambda cfg, remote: _Src()), _cl.redirect_stderr(_err_buf):
        _rc = dpx.serve()
    _kinds = [m[0] for m in _sent]
    check("契约：decode_proc.serve 块内硬解失败 + 收摊出错 -> hello 之后第一条是 hw，清理错误排在后面发 err、并打到 stderr",
          _rc == 0 and _kinds[:2] == ["hello", "hw"] and "err" in _kinds[2:] and "取帧层收摊失败" in _err_buf.getvalue()
          and "读线程未退出" in _err_buf.getvalue(), (_kinds, _err_buf.getvalue()[-200:]))
    # OwnedSocket.connect：abort 在 check() 和 select() 之间把 socket 分离（fd = -1），select 抛 ValueError——在根因处转成 OSError，
    # 调用方（`ShardedSource._forward`）只接 OSError（效率分支复审）
    from flowocr.extract import aux_transport as _at

    class _PendingSock:
        def setblocking(self, flag):
            pass

        def connect_ex(self, addr):
            return 10035                            # 连接还在进行（WSAEWOULDBLOCK）

    def _select_after_abort(r, w, x, t):
        _own.abort()                                # 另一个线程恰在这时 abort：socket 已分离
        raise ValueError("file descriptor cannot be a negative integer (-1)")

    _own = _at.OwnedSocket()
    _own.abort = lambda: _own.cancelled.set()       # 替身 socket 没有 shutdown / detach：只置取消
    with _mock.patch.object(_at.socket, "socket", lambda *a, **k: _PendingSock()), \
            _mock.patch.object(_at.select, "select", _select_after_abort):
        _conn_err = None
        try:
            _own.connect(("127.0.0.1", 9))
        except Exception as exc:                    # noqa: BLE001
            _conn_err = exc
    check("OwnedSocket.connect：连接中途被 abort、select 抛 ValueError -> 转成 OSError（调用方只接 OSError）",
          isinstance(_conn_err, OSError), repr(_conn_err))
    from flowocr.extract import childproc
    _ep = (ROOT / "src/flowocr/extract/edge_proc.py").read_text(encoding="utf-8")
    check("拆进程的胶水只有一份：回抠进程和只解码进程都走 childproc（起子进程 / 口令 / 收尾）",
          "childproc.Child(" in _ep and "childproc.connect()" in _ep and "subprocess.Popen" not in _ep
          and childproc.AUTH_ENV == "FLOWOCR_CHILD_KEY")


def t_audit_0923() -> None:
    """2026-09-23 Codex 审计 + 接手自查的四个状态 / 口径缺陷（最小复现改成守卫，`tmp/audit-nightly-repro.py` 同形状）。"""
    print("审计 09-23：在途读数、切点切链、带孔可观察、截短 run 的占用、子框遮罩重排")
    import io
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.analyze import uigate
    from flowocr.extract import ocr_args
    from flowocr.extract import regions as RG
    from flowocr.extract.reuse_v2 import ReuseV2

    box = [[10, 10, 70, 28]]
    poly = [[[10, 10], [70, 10], [70, 28], [10, 28]]]
    gray = np.zeros((100, 100), np.uint8)

    def fresh():
        args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused"])
        st = {"corr": 1.0}
        return ReuseV2(args, lambda a, b: st["corr"], lambda a, b: (0, 0), lambda c: ("BACKFILL", 0.99)), st

    def stage1(v, st, seq, corr):
        st["corr"] = corr
        dec, todo, assign = v.decide(seq, gray.copy(), box)
        s = v.commit_stage1(seq, seq * 500_000, box, poly, list(dec) + [(i, "", 0.0, 0) for i in todo],
                            set(todo), assign, lambda i: np.zeros((18, 60, 3), np.uint8), {}, False)
        return s, todo

    # 1. 窗口 4、rec 慢到主线程顶在领先上限（第 k 帧在第 k+3 帧 stage1 之后才结算）：同一条链连续几帧真读，结算最老的一个**不许**清掉在途标记
    v, st = fresh()
    win, reads, pend_before = [], [], []
    for seq in range(6):
        pend_before.append((v.live[0].text_pending, v.live[0].inflight) if v.live else None)
        s, todo = stage1(v, st, seq, 0.94 if seq == 5 else 0.5)
        reads.append(bool(todo))
        win.append((s, {i: ("AAA" if seq < 2 else "BBB", 0.99) for i in todo}))
        if len(win) > 3:
            old, tx = win.pop(0)
            v.commit_stage2(old, tx, io.StringIO())
    check("W=4：第 5 帧判决时第 2~4 帧的真读还在途 -> 链仍是待定（在途 3 个），相关系数 0.94 走严门、真读",
          pend_before[5] == (True, 3) and reads[5], (pend_before, reads))

    # 1b. 链断时交给在线回抠的 `ended` 要带**结算后**的文本（2026-09-23 接手自查）：原来在 stage1 抄 `c.text`，
    #     异步窗口下链最后几次真读还在途，抄到的是旧句 / 空串——回抠的"长字续接"（is_growth）于是认不出，
    #     段被拆开、全字锚到后半段上偏早（gi-s2 全字代价 22 -> 75，relinked 184 -> 51）
    class Sink:
        def __init__(self):
            self.ended = []

        def sample(self, seq, t_us, items, ended, stale):
            self.ended += [(seq, e[3]) for e in ended]

    v, st = fresh()
    v.edge = Sink()
    win = []
    for seq in range(6):
        bx = box if seq < 3 else []
        st["corr"] = 0.5                                   # 每帧都真读
        dec, todo, assign = v.decide(seq, gray.copy(), bx)
        s = v.commit_stage1(seq, seq * 500_000, bx, poly if bx else [],
                            list(dec) + [(i, "", 0.0, 0) for i in todo], set(todo), assign,
                            lambda i: np.zeros((18, 60, 3), np.uint8), {}, False)
        win.append((s, {i: (["A", "AB", "ABC"][seq], 0.99) for i in todo}))
        if len(win) > 3:
            old, tx = win.pop(0)
            v.commit_stage2(old, tx, io.StringIO())
    for old, tx in win:
        v.commit_stage2(old, tx, io.StringIO())
    check("异步窗口下链断时交给回抠的文本是**最后一次真读结算后**的（不是 stage1 那一刻的旧文本）",
          v.edge.ended == [(3, "ABC")], v.edge.ended)

    # 2. 自选范围的时间切点：切到的链不许续（两次采样之间关了又开，两帧都看得见）
    v, st = fresh()
    s, todo = stage1(v, st, 0, 1.0)
    v.commit_stage2(s, {i: ("BEFORE", 0.99) for i in todo}, io.StringIO())
    uid0 = v.live[0].uid
    v.sever(np.ones((100, 100), bool))
    s, todo = stage1(v, st, 1, 1.0)
    check("切点切到的链：相关系数 1.0 也不续，按新链真读", todo == [0] and v.live[0].uid != uid0, (todo, v.live[0].uid, uid0))
    v, st = fresh()
    s, todo = stage1(v, st, 0, 1.0)
    v.commit_stage2(s, {i: ("X", 0.99) for i in todo}, io.StringIO())
    far = np.zeros((100, 100), bool)
    far[80:, 80:] = True
    v.sever(far)
    s, todo = stage1(v, st, 1, 1.0)
    check("切点没切到的链照常沿用", todo == [] and not v.live[0].severed, todo)

    # 3. 可观察时长看框里有没有有效像素，不是看中心（带孔的连通框、有孔不拆）
    g = RG.RegionGroup("hole", [RG.Rect(40, 40, 60, 60, neg=True)], 100, 100)
    b = [10, 10, 90, 90]
    check("带孔的框：中心在孔里也算全程看得见（原来是 0，占比被放大到上百万）",
          [x for x, _ in RG.split_box(b, g.mask_at(0))] == [b] and g.observable_us(b, 0, 10_000_000) == 10_000_000,
          g.observable_us(b, 0, 10_000_000))
    check("框全在孔里：看不见", g.observable_us([45, 45, 55, 55], 0, 10_000_000) == 0)

    # 4. 被切点截到不足一格的 run：占用原样算，不补回一个采样间隔；点观测照旧补一格
    it_run = uigate.Item((0, 0, 10, 10), 0, 100_000, "x")
    it_pt = uigate.Item((0, 0, 10, 10), 0, 0, "x")
    check("截短的 run 占 0.1 s（原来补成 0.5 s，占比能超过 1）、点观测补满一格",
          uigate.occupancy([it_run], 500_000) == 100_000 and uigate.occupancy([it_pt], 500_000) == 500_000,
          (uigate.occupancy([it_run], 500_000), uigate.occupancy([it_pt], 500_000)))

    # 5. split_polys 之后按下标过滤：多边形 / 框 / 子框遮罩要一起重排（原来 own_of 留着旧下标 -> IndexError）
    m = np.zeros((100, 100), bool)
    m[0:5, 0:5] = True
    m[10:40, 10:15] = True
    m[10:40, 35:40] = True
    m[35:40, 10:40] = True
    m[15:25, 20:30] = True
    polys = [[[0, 0], [5, 0], [5, 5], [0, 5]], [[10, 10], [40, 10], [40, 40], [10, 40]]]
    p, sc, bxs, own = RG.split_polys(polys, [0.9, 0.7], m)
    keep = [i for i in range(len(bxs)) if i != 0]
    p2, s2, b2, own2 = RG.take(p, sc, bxs, own, keep)
    frame = np.full((100, 100, 3), 7, np.uint8)
    ok = all(RG.masked_crop(frame, b2[j], own2.get(j)).shape[:2] == (b2[j][3] - b2[j][1], b2[j][2] - b2[j][0])
             for j in range(len(b2)))
    check("take：删掉前面的框后子框遮罩跟着重排，每个遮罩和自己的框同形状",
          ok and all(own2[j].shape == (b2[j][3] - b2[j][1], b2[j][2] - b2[j][0]) for j in own2), (b2, list(own2)))
    check("split_polys / take：检测分数和框平行，拆出的子框沿用原框的分，按下标过滤时跟着走",
          len(sc) == len(bxs) and sc[0] == 0.9 and set(sc[1:]) == {0.7} and len(s2) == len(b2) and set(s2) == {0.7}, (sc, s2))


def t_regions() -> None:
    """自选 OCR 范围（`flowocr.extract.regions`，ocr-regions 计划 §1–§2、§7 第 1–2 条）：范围语义与 det 框拆分。"""
    print("ocr-regions：范围与拆框")
    import json
    import tempfile

    import numpy as np

    from flowocr.extract import regions as RG

    W, H = 100, 100
    R = RG.Rect
    full = RG.RegionGroup("g", [], W, H)
    check("没配矩形的组：整段全屏（mask None、unrestricted）", full.unrestricted and full.mask_at(3.0) is None)
    neg_only = RG.RegionGroup("n", [R(40, 0, 60, 100, neg=True, t0=10, t1=20)], W, H)
    check("只有负矩形：负矩形生效时扣掉、过期后恢复全屏",
          neg_only.mask_at(5) is None and int(neg_only.mask_at(15).sum()) == 8000 and neg_only.mask_at(25) is None,
          (neg_only.mask_at(5), neg_only.mask_at(15) is None))
    pos_late = RG.RegionGroup("p", [R(0, 0, 50, 50, t0=5)], W, H)
    check("配了正矩形但此刻一个都不生效：范围为空，不退回全屏", int(pos_late.mask_at(1).sum()) == 0)
    check("切点只列遮罩真变了的时刻", neg_only.boundaries() == [10.0, 20.0] and pos_late.boundaries() == [5.0],
          (neg_only.boundaries(), pos_late.boundaries()))
    same = RG.RegionGroup("s", [R(0, 0, 50, 100), R(50, 0, 100, 100), R(0, 0, 10, 10, t0=3)], W, H)
    check("等价范围（拆成两块的全屏、再叠一块盖在里面的）不产生切点、也不算受限",
          same.boundaries() == [] and same.mask_at(4) is None, (same.boundaries(),))

    m = neg_only.mask_at(15)
    check("负矩形纵贯一个框：拆成左右两个子框、各自裁到有效部分",
          [b for b, _ in RG.split_box([10, 10, 90, 20], m)] == [[10, 10, 40, 20], [60, 10, 90, 20]],
          RG.split_box([10, 10, 90, 20], m))
    check("框整个被遮：丢掉", RG.split_box([45, 10, 55, 20], m) == [])
    check("框略出画面（负坐标）且画面内全在范围里：原样返回，不绕回另一头切",
          RG.split_box([-3, 10, 20, 20], m) == [([-3, 10, 20, 20], None)], RG.split_box([-3, 10, 20, 20], m))
    check("框一部分被遮、剩下仍连通：一个框、裁到有效部分",
          [b for b, _ in RG.split_box([30, 10, 50, 20], m)] == [[30, 10, 40, 20]])
    hole = RG.RegionGroup("h", [R(50, 50, 55, 55, neg=True)], W, H).mask_at(0)
    check("框里只挖一个孔、周围仍连通：不拆（孔里是灰的）",
          [b for b, _ in RG.split_box([40, 40, 70, 70], hole)] == [[40, 40, 70, 70]])
    # 两块只在一个角上相碰：按 4 邻接算两块
    corner = np.zeros((H, W), bool)
    corner[10:20, 10:20] = True
    corner[20:30, 20:30] = True
    check("只在角上相碰的两块按 4 邻接算两块", len(RG.split_box([10, 10, 30, 30], corner)) == 2)
    # 一块 U 形包住另一块：内块的外接矩形里没有外人，U 形那块的外接矩形里有内块 -> 要 own 遮罩
    u = np.zeros((H, W), bool)
    u[10:40, 10:15] = u[10:40, 35:40] = u[35:40, 10:40] = True       # U
    u[15:25, 20:30] = True                                             # 被 U 包住的内块
    subs = RG.split_box([10, 10, 40, 40], u)
    own = [o for b, o in subs if b == [10, 10, 40, 40]]
    check("外接矩形里有另一块的有效像素时给 own 遮罩（rec / 复用裁剪要把它涂灰）",
          len(subs) == 2 and own and own[0] is not None and not own[0][10, 15], [(b, o is None) for b, o in subs])
    frame = np.full((H, W, 3), 7, np.uint8)
    c = RG.masked_crop(frame, [10, 10, 40, 40], own[0])
    check("子框裁剪：非本块像素涂 FILL、源帧不被写坏",
          int(c[10, 15, 0]) == RG.FILL and int(c[0, 0, 0]) == 7 and int(frame[20, 25, 0]) == 7)
    f2 = np.zeros((H, W, 3), np.uint8)
    RG.apply_mask(f2, m)
    check("范围外涂 FILL（rec padding 的 127.5 取整），范围内不动",
          int(f2[50, 50, 0]) == RG.FILL and int(f2[50, 10, 0]) == 0)

    spec = {"groups": [{"name": "subs", "rects": [{"box": [0, 70, 100, 100]}, {"box": [40, 70, 60, 100], "neg": True, "t": [10, 20]}]},
                       {"name": "ui", "rects": [{"box": [0, 0, 30, 20]}]}]}
    with tempfile.TemporaryDirectory() as td:
        p = f"{td}/r.json"
        open(p, "w", encoding="utf-8").write(json.dumps(spec))
        sp = RG.group_spec(p, "subs")
        g2 = RG.from_spec(sp, 1920, 1080)
        check("按组名挑一个组、规格往返不变", sp["name"] == "subs" and len(g2.rects) == 2 and g2.boundaries() == [10.0, 20.0],
              sp)
        try:
            RG.group_spec(p)
            need_name = False
        except ValueError:
            need_name = True
        check("多个组却没给 --region-group：报错（每组一条独立 OCR 线）", need_name)
        open(p, "w", encoding="utf-8").write(json.dumps({"groups": [{"name": "a"}, {"name": "a"}]}))
        try:
            RG.group_spec(p, "a")
            dup = False
        except ValueError:
            dup = True
        check("组名重复直接报错（产物按组名分文件）", dup)
        for bad in ({"box": [10, 0, 5, 10]}, {"box": [0, 0, 10, 10], "t": [5, 5]}):
            open(p, "w", encoding="utf-8").write(json.dumps({"groups": [{"name": "a", "rects": [bad]}]}))
            try:
                RG.group_spec(p)
                ok = False
            except ValueError:
                ok = True
            check(f"坏矩形报错：{bad}", ok)


def t_regions_cuts() -> None:
    """自选范围的**时间关闭段**（ocr-regions 计划 §2、§7 第 3 条）：build_runs 不让事件跨过切到它的切点，
    被截的一端标 clipped；切点没切到的框照常连着；回抠不动被截的那一端。"""
    print("ocr-regions：时间切点")
    import numpy as np

    from flowocr.analyze import build_tracks as bt
    from flowocr.extract import regions as RG

    W, H = 1000, 500
    g = RG.RegionGroup("g", [RG.Rect(0, 0, 50, 100, neg=True, t0=1.25, t1=2.25)], W, H)
    cuts = RG.cuts_us(g)
    check("切点：负矩形的起止两个", [t for t, _ in cuts] == [1_250_000, 2_250_000], [t for t, _ in cuts])
    fu = 500_000
    obs = []
    for k in range(8):                       # 0 ~ 3.5 s，每 0.5 s 一票
        t = k * fu
        if not (1_250_000 <= t < 2_250_000):  # 关闭段里左半边看不见
            obs.append({"t_us": t, "box": [100, 100, 300, 130], "text": "左边的字", "conf": 0.99})
        obs.append({"t_us": t, "box": [700, 100, 900, 130], "text": "右边的字", "conf": 0.99})
    runs = bt.build_runs(obs, fu, 0.5, 0.6, gap_frames=4, cuts=cuts)
    left = sorted((r for r in runs if r.text == "左边的字"), key=lambda r: r.t_start)
    right = [r for r in runs if r.text == "右边的字"]
    check("关闭段两侧的同一段字拆成两个事件（gap_frames 4 本来能跨过 1 s 的空档）",
          len(left) == 2, [(r.t_start, r.t_end) for r in left])
    check("前一段终点截到切点、标 clip_end；后一段起点标 clip_start",
          left[0].t_end == 1_250_000 and left[0].clip_end == 1_250_000 and left[0].clip_start is None
          and left[1].clip_start == 2_250_000 and left[1].t_start == 2_500_000,
          [(r.t_start, r.t_end, r.clip_start, r.clip_end) for r in left])
    check("切点没切到的框（右半边）照常一个事件、不标 clipped",
          len(right) == 1 and right[0].clip_start is None and right[0].clip_end is None,
          [(r.t_start, r.t_end) for r in right])
    obs_left = g.observable_us([100, 100, 300, 130], 0, 3_000_000)
    obs_right = g.observable_us([700, 100, 900, 130], 0, 3_000_000)
    check("可观察时长：左边的框扣掉 1.25–2.25 s 的关闭段（UI 占比 / fill 的分母，方案 §4），右边的全程看得见",
          obs_left == 2_000_000 and obs_right == 3_000_000, (obs_left, obs_right))
    check("不受限的组：可观察时长就是整段",
          RG.RegionGroup("all", [], W, H).observable_us([0, 0, 10, 10], 0, 5_000_000) == 5_000_000)
    ev = bt.event_dict(left[0], 0, 0)
    check("事件 flags 里写 clipped_end", "clipped_end" in ev["flags"] and "clipped_start" not in ev["flags"], ev["flags"])
    no_cut = bt.build_runs(obs, fu, 0.5, 0.6, gap_frames=4)
    check("不给切点就是原来的行为（左边那段跨过空档连成一个）",
          len([r for r in no_cut if r.text == "左边的字"]) == 1)

    import json
    from flowocr.analyze import refine_boundaries as RB
    run = {"t_start": 2_500_000, "t_end": 3_000_000, "flags": ["clipped_start"]}
    job = {"run": run, "frame_us": fu, "ocr": None,
           "measured": (3_200_000, True, None, None, "")}
    RB.apply(job, None, None)
    check("回抠：被截的起点不动、没被截的终点照常挪", run["t_start"] == 2_500_000 and run["t_end"] == 3_200_000,
          (run["t_start"], run["t_end"]))

    # 涂遮罩按矩形切片赋值（2026-09-24：布尔索引一帧 48 ms，一组自选范围整体比全屏慢 59%）：和布尔索引逐位相同
    import numpy as _np
    from flowocr.extract import regions as RGm
    rng = _np.random.default_rng(7)
    same = True
    for _ in range(200):
        Hh, Ww = (int(v) for v in rng.integers(4, 40, 2))
        mm = _np.zeros((Hh, Ww), bool)
        for _ in range(int(rng.integers(1, 5))):
            y0, x0 = int(rng.integers(0, Hh)), int(rng.integers(0, Ww))
            mm[y0:int(rng.integers(y0, Hh + 1)), x0:int(rng.integers(x0, Ww + 1))] = bool(rng.random() < 0.7)
        fr = rng.integers(0, 255, (Hh, Ww, 3)).astype(_np.uint8)
        ref = fr.copy()
        ref[~mm] = RGm.FILL
        same &= _np.array_equal(RGm.apply_mask(fr.copy(), mm), ref)
    check("apply_mask：按矩形切片涂和布尔索引逐位相同（200 个随机遮罩）", same)
    # --region-crop（方案 §3.3 的对照臂）：静态外接矩形盖住每一刻的有效范围；框平移回原片坐标
    gc = RGm.from_spec({"name": "g", "rects": [{"box": [0, 70, 100, 88]}, {"box": [10, 10, 20, 20], "t": [5, 9]}]}, 100, 100)
    bb = gc.union_bbox()
    full = RGm.from_spec({"name": "g", "rects": [{"box": [0, 0, 50, 50], "neg": True, "t": [0, 3]}]}, 100, 100)

    class _D:
        def predict(self, im):
            return [_np.array([[0, 0], [2, 0], [2, 1], [0, 1]])], [0.9]

        def predict_batch(self, ims):
            return [self.predict(im) for im in ims]
    cd = RGm.CroppedDet(_D(), bb)
    p1 = cd.predict(_np.zeros((100, 100, 3), _np.uint8))[0][0]
    check("CroppedDet：外接矩形 = 各时段有效范围的并（时变的小矩形也盖住）、没得裁（某时刻全屏）返回 None；多边形平移回原片坐标",
          bb == (0, 10, 100, 88) and full.union_bbox() is None and p1.tolist() == [[0, 10], [2, 10], [2, 11], [0, 11]], (bb, p1))
    from flowocr.extract import ocr_args as _oa
    check("--region-crop 默认关、ADDED_NOOP 兜旧产物（没这个键的旧 obs 不重建）",
          _oa.parse_args(["v.mp4", "--out", "a"]).region_crop is False and _oa.ADDED_NOOP.get("region_crop") is False)

    # run_groups（多组同时跑）：组名、时间线按组分文件、拒掉会让进程数相乘的参数
    from flowocr.extract import run_groups as RGp
    with tempfile.TemporaryDirectory() as _d:
        _sp = Path(_d) / "r.json"
        _sp.write_text('{"groups": [{"name": "game", "rects": []}, {"name": "stream", "rects": []}]}', encoding="utf-8")
        _names = RGp.group_names(str(_sp))
        _sp.write_text('{}', encoding="utf-8")
        _names0 = RGp.group_names(str(_sp))
    check("run_groups.group_names：按配置取组名；没有 groups = 一个默认组", _names == ["game", "stream"] and _names0 == ["all"],
          (_names, _names0))
    check("run_groups.per_group：--timeline P / --timeline=P 按组改名（几组写同一份会互相覆盖），别的参数不动",
          RGp.per_group(["v", "--timeline", "t.jsonl", "--x"], "g") == ["v", "--timeline", "t.jsonl.g", "--x"]
          and RGp.per_group(["--timeline=t.jsonl"], "g") == ["--timeline=t.jsonl.g"])
    import contextlib
    import io as _io
    with contextlib.redirect_stdout(_io.StringIO()):
        _hw_default = RGp.hub_wanted(_oa.parse_args(["v.mp4", "--out", "a", *RGp.group_rest([], True)]))
        _hw_off = RGp.hub_wanted(_oa.parse_args(["v.mp4", "--out", "a", "--decode-shards", "0"]))
        _hw_one = RGp.hub_wanted(_oa.parse_args(["v.mp4", "--out", "a", "--decode-shards", "1"]))
        _hw_noep = RGp.hub_wanted(_oa.parse_args(["v.mp4", "--out", "a", "--no-edge-proc", *RGp.group_rest([], True)]))
    check("run_groups.hub_wanted：看 resolve_split 之后的值——不分片 / 分片被别的组合关掉时不起广播解码（各组根本不会去接，它会等满订阅数挂到超时）",
          _hw_default == "" and _hw_off and _hw_one and "edge-proc" in _hw_noep, (_hw_default, _hw_off, _hw_one, _hw_noep))
    check("run_groups.group_rest：共用解码且没给 --decode-shards 时补 GROUP_DECODE_SHARDS 路（单组默认 2026-12-10 改成不分片，多组的广播解码仍分片）；"
          "给了（含 = 写法）或 --no-share-decode 时原样",
          RGp.group_rest(["--x"], True) == ["--x", "--decode-shards", str(RGp.GROUP_DECODE_SHARDS)] and RGp.GROUP_DECODE_SHARDS > 1
          and RGp.group_rest(["--decode-shards", "1"], True) == ["--decode-shards", "1"]
          and RGp.group_rest(["--decode-shards=3"], True) == ["--decode-shards=3"]
          and RGp.group_rest(["--x"], False) == ["--x"]
          and "rest = group_rest(rest, ns.share_decode)" in (ROOT / "src/flowocr/extract/run_groups.py").read_text(encoding="utf-8"))
    check("run_groups.check_rest：拒掉 --workers（组数 × 段数个进程）/ --out / --regions / --region-group",
          all(raises(lambda a=a: RGp.check_rest(a), SystemExit)
              for a in (["--workers", "3"], ["--workers=2"], ["--out", "x"], ["--region-group", "g"]))
          and not raises(lambda: RGp.check_rest(["--decode-shards", "2"]), SystemExit))

    # 广播解码的辅助流扇出（decode_proc.AuxFanout）：每个订阅者一条有界队列；某个订阅者的回抠进程断了，别的组照常收全
    from unittest import mock as _mock

    from flowocr.extract import decode_proc as DPm
    from flowocr.extract import aux_transport as ATm

    class _W:
        def __init__(self, remote):
            self.remote = remote

        def open(self):
            if self.remote.bad:
                raise ConnectionRefusedError("假的：这一组的回抠进程没了")
            return self

        def send(self, frame, n, t):
            self.remote.got.append(n)

        def close(self):
            self.remote.closed = True

        def abort(self):
            pass
    from types import SimpleNamespace as _NS
    rems = [_NS(bad=False, got=[], closed=False, pts_put=lambda x: None), _NS(bad=True, got=[], closed=False, pts_put=lambda x: None)]
    with _mock.patch.object(ATm, "TcpAux", _W):
        fan = DPm.AuxFanout(rems, depth=4).open()
        for k in range(20):
            fan.send(_np.zeros(3, _np.uint8), k, k / 60)
        fan.close()
    check("AuxFanout：一份辅助流按订阅者各一条有界队列转出；一个订阅者连不上不堵别的组（队列满 4、送 20 帧也不卡）",
          rems[0].got == list(range(20)) and rems[0].closed and fan.dead == [False, True] and fan.errors, (rems[0].got, fan.dead))
    _sv = (ROOT / "src/flowocr/extract/supervisor.py").read_text(encoding="utf-8")
    check("supervisor：广播解码（FLOWOCR_DECODE_HUB）下硬解中途出错不各自改软解（N 路软解同时起），退出码交给 run_groups 整批重跑",
          'rc == EXIT_HW_MISMATCH and os.environ.get("FLOWOCR_DECODE_HUB")' in _sv
          and DPm.HUB_ENV == "FLOWOCR_DECODE_HUB")

    # 名牌判据的两边比较按可观察时间折算（方案 §4）：名牌那个框位一半时间被关掉，它的 run 被切点截短——
    # 截过的时长是配置截的，不能拿去和正文的自然时长比。正文 12 条各 3 s（y 800），名牌 12 条（y 700，名字轮着出）
    # 其中 8 条被截成 0.5 s 且标了 clipped，4 条是自然的 3 s
    from flowocr.analyze import uigate as UG
    S = 1_000_000
    items = []
    for k in range(12):
        items.append(UG.Item((100, 800, 900, 840), k * 5 * S, k * 5 * S + 3 * S, f"台词第{k}句的内容", key=("b", k), w=6))
        clipped = k < 8
        items.append(UG.Item((100, 740, 260, 780), k * 5 * S, k * 5 * S + (S // 2 if clipped else 3 * S),
                             ["エマ", "ノア"][k % 2], key=("n", k), w=6, clipped=clipped))
    main = {("b", k) for k in range(12)}
    got_np = {it.key for it in UG.pick_nameplates(items, win_us=120 * S, step_us=S // 2, body=main)}
    stripped = [UG.Item(it.box, it.t0, it.t1, it.text, key=it.key, w=it.w) for it in items]   # 同样的时长、不带截断标记
    got_old = {it.key for it in UG.pick_nameplates(stripped, win_us=120 * S, step_us=S // 2, body=main)}
    check("名牌判据：被配置截短的 run 不拿去比时长（截短 8 条时，不折算就漏掉整个名牌框位、折算后挑中）",
          {("n", k) for k in range(12)} <= got_np and not any(k[0] == "n" for k in got_old)
          and not any(k[0] == "b" for k in got_np), (sorted(got_np), sorted(got_old)))


def t_rec_window() -> None:
    """组批（`--rec-window` / `--rec-async`）的**状态转移**守卫（2026-09-19 审计第 1 条）。

    为什么非要单独一份：`--rec-window 1` 的逐字节自检**一条 W>1 的路都走不到**——
    `text_pending` 的严格门、`inherit`（沿用行的文本在 stage2 从链上取）、`_drop_pending(upto=)`、
    回补只看 `before` 这四条，只有窗口里才会发生。已知的两个洞都在这里：
    ①窗口头几帧的沿用行写出**空文本**（守卫全过、`lost_rec` 是 0、W=1 自检也过，只有逐框对账看得见）；
    ②拆 commit 时手工切 `pending` 没退 `cache_bytes`，**两个记账数一起错**。

    ⚠ 这份守卫用**假后端**测状态机，不测门的数值：`corr` 是可控的桩，每次"真读"发一个独一无二的串
    （**纯字母**——带数字会让 `hasdigit` 走严格门，那样两条臂都一直真读，守卫就什么都分不出来了）。
    """
    print("组批：--rec-window / --rec-async 的状态转移")
    import io
    import json
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.extract import ocr_args
    from flowocr.extract.reuse_v2 import ReuseV2

    # 相关系数落在两道门**之间**（--reuse-corr 0.8 < 0.9 < --reuse-corr-digit 0.98）的那几帧，
    # 就是"判决依赖手里的文本"的地方——策略 B 在这里把文本待定的链改判成真读。
    CORR = [1.0, 1.0, 0.9, 0.9, 1.0, 0.9, 1.0, 1.0, 0.9, 0.9, 1.0, 0.9] * 3
    BOXES = [[0, 0, 40, 18], [60, 0, 96, 18], [120, 0, 152, 18]]
    ABC = "abcdefghijklmnopqrstuvwxyz"

    def run(window: int, lag: int, delays: list[int] | None = None):
        """跑一遍。`window <= 1` 走老路（`commit`）；否则 stage1 排队、**按帧序** stage2。

        `lag` = 结果滞后几帧才回来（0 = 整窗一起回 = 同步窗口；1 = 边跑边回 = 异步消费者）；
        给了 `delays` 时它是领先上限，单给 `lag` = rec 慢到主线程每帧都顶在上限（异步路径结算最晚的情形）。
        `delays`（异步路径的"回来就结算"，`run_ocr2.Loop.settle_ready`）：第 seq 帧的读在第 seq+delays[seq] 帧判决前回来；
        每帧判决前按帧序结算已回来的最老几帧、遇到没回来的就停，领先超过 `lag` 帧时阻塞结算最老的。
        返回值最后一项是每帧在第几帧判决前 / 后结算（和"顶在上限"比结算时刻用）。
        """
        # `--no-reuse-confirm`：这组验的是策略 B（文本待定走严门）本身。假 rec 每次都返回新串、链永远证实不了，
        # 开着 `--reuse-confirm` 时所有链都走严门，策略 B 的效果被它盖住、测不出来（证实门另有守卫，见 t_reuse_confirm）
        args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused",
                                    "--reuse-cache-mb", "8", "--no-reuse-confirm"])
        state = {"corr": 1.0}
        tick = {"n": 0}

        def read() -> tuple[str, float]:
            tick["n"] += 1
            n = tick["n"]
            return ABC[n // 26 % 26] + ABC[n % 26] + ABC[n * 7 % 26], 0.99

        v = ReuseV2(args, lambda a, b: state["corr"], lambda a, b: (0, 0), lambda crop: read())
        fh = io.StringIO()
        win: list[tuple] = []
        n_read = n_pend = 0
        bad_cache = [0]
        settled_at: dict[int, float] = {}

        def settle(items: list[tuple], at: float = 0.0) -> None:
            for st_, texts in items:                      # **按帧序**提交
                v.commit_stage2(st_, texts, fh)
                settled_at[st_["seq"]] = at

        for seq, c in enumerate(CORR):
            if delays is not None:                        # 回来就结算：判决前收已经回来的（按帧序，没回来就停）
                while win and win[0][0]["seq"] + delays[win[0][0]["seq"]] <= seq:
                    settle(win[:1], seq - 0.5)
                    win = win[1:]
            state["corr"] = c
            polys = [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]] for b in BOXES]

            def crop(i):
                return np.full((18, 40, 3), (i + 1) * 7, np.uint8)

            n_pend += sum(ch.text_pending for ch in v.live)
            dec, todo, assign = v.decide(seq, np.zeros((40, 200), np.uint8), BOXES)
            n_read += len(todo)
            texts = {i: read() for i in todo}
            if window <= 1:
                dec2 = list(dec) + [(i, t, s_, 0) for i, (t, s_) in texts.items()]
                v.commit(seq, seq * 500_000, BOXES, polys, dec2, set(todo), assign,
                         crop, {}, False, fh)
                continue
            dec2 = list(dec) + [(i, "", 0.0, 0) for i in todo]
            st = v.commit_stage1(seq, seq * 500_000, BOXES, polys, dec2, set(todo),
                                 assign, crop, {}, False)
            win.append((st, texts))
            if len(win) >= window:                        # 窗口满了：整窗结算（同步那条路）
                settle(win, seq)
                win = []
            elif lag and len(win) > lag:                  # 异步那条路：滞后 lag 帧就结算最老的一帧
                settle(win[:1], seq)
                win = win[1:]
            real = sum(int(pnd[2].nbytes) for c in (*v.live, *v.held) for pnd in c.pending)
            book = sum(c.cache_bytes for c in (*v.live, *v.held))
            bad_cache[0] += (book != real or v.cache != book + sum(v.reserved.values())
                             or v.cache > v.cache_cap)
        settle(win, len(CORR))
        v.flush_all(fh)
        rows = [json.loads(x) for x in fh.getvalue().splitlines()]
        return rows, n_read, n_pend, v, bad_cache[0], settled_at

    r0, read0, _p0, _v0, _c0, _s0 = run(0, 0)
    r8, read8, pend8, v8, bad_cache, _s8 = run(8, 0)
    r8b, read8b, _p8b, _v8b, _c8b, _s8b = run(8, 0)
    ra, reada, penda, _va, _ca, sat_lag = run(8, 3)
    _r1, read1, pend1, _v1, _c1, _s1 = run(8, 1)
    # 回来就结算（rec-batching 计划）：同一个领先上限（3 帧）、结果在 0~3 帧内随机回来
    import random as _rnd
    ready_ok = []
    for seed in range(20):
        rng = _rnd.Random(seed)
        dl = [rng.randint(0, 3) for _ in CORR]
        rr, readr, pendr, _vr, bad_r, sat_r = run(8, 3, dl)
        ready_ok.append((all(sat_r[k] <= sat_lag[k] for k in sat_lag), readr <= reada, pendr <= penda, bad_r == 0,
                         [(r["t_us"], tuple(r["box"])) for r in rr] == [(r["t_us"], tuple(r["box"])) for r in ra]))
    _rz, readz, _pz, _vz, _cz, _sz = run(8, 3, [99] * len(CORR))     # 结果一直不回来：只剩领先上限的阻塞结算

    reused8 = [r for r in r8 if r.get("reused")]
    tokens = {r["text"] for r in r0} | {r["text"] for r in r8} | {r["text"] for r in ra}
    check("窗口里**没有空文本的沿用行**（§11.6 那个洞：只回填 pending 盖不住新链）",
          len(reused8) > 10 and all(r["text"] for r in reused8),
          (len(reused8), [r for r in reused8 if not r["text"]][:3]))
    check("沿用行的文本一定是**某次真读发出来的**那个串（不是占位、也不是串台）",
          all(r["text"] in tokens and len(r["text"]) == 3 for r in reused8),
          [r["text"] for r in reused8 if len(r["text"]) != 3][:3])
    check("窗口和逐帧**产出的行数、框、时刻一致**（只有文本可能因为多读而不同）",
          [(r["t_us"], tuple(r["box"])) for r in r0] == [(r["t_us"], tuple(r["box"])) for r in r8],
          (len(r0), len(r8)))
    check("同一条路跑两遍**逐行相同**（状态机本身是确定的；产物的抖动只来自后端）", r8 == r8b,
          next(((a, b) for a, b in zip(r8, r8b) if a != b), None))
    check("策略 B 真的生效了：歧义带上文本待定的链**改判成真读**，所以窗口里读得更多",
          pend8 > 0 and read8 > read0, (read0, read8, pend8))
    # ⚠ **同步和异步的产物本来就不一样**，不是 bug：结果回得早，链的文本就早一步填上，
    # 后面几帧的 `text_pending` 跟着少——滞后（固定滞后结算的 W）越长，待定越多、真读越多。
    # 2026-09-23 改口：原来比的是"滞后 3 对同步整窗 8"、断言前者待定更少——那只在**结算最老的一个就清掉待定**的旧代码里成立
    # （Codex 审计 P1：还有更晚的读在途时不许清）。按在途计数之后，模糊带（0.8~0.98）上读过一次的链每帧都走严门、
    # 一路读下去，而整窗同步在窗口边界一次清空——两者不单调可比。单调可比的是同一个窗口下的滞后长短
    check("同一个窗口，结果回得越早（滞后 1 对 3），文本待定的链越少、真读也越少",
          pend1 <= penda and read1 <= reada and penda > 0, (pend1, penda, read1, reada))
    check("回来就结算：20 组随机回包时刻下，每帧结算不晚于顶在上限时、真读和待定不多于它、缓存记账逐帧对得上、行和框一致",
          all(all(x) for x in ready_ok), [i for i, x in enumerate(ready_ok) if not all(x)])
    check("回来就结算：结果一直不回来时只剩领先上限的阻塞结算，真读和顶在上限时相同", readz == reada, (readz, reada))
    check("窗口路径上**缓存记账逐帧对着真字节核**（拆 commit 那次就是这里错的；"
          "跑完才核一次会放过中途虚高——`t_reuse_v2` 那条本来就是逐帧的）",
          bad_cache == 0 and v8.stats["cache_overrun"] == 0, (bad_cache, v8.stats["cache_overrun"]))


def t_rec_settle_ready() -> None:
    """异步路径的"回来就结算"（`run_ocr2.Loop.settle_ready`，rec-batching 计划）在主循环这一层：不阻塞结算按帧序、
    遇到第一帧没齐就停，不取走部分结果、不往池子的优先集里加东西（每帧都标优先的话挑批退回"一来就发"）；
    以及它带来的复用口径（owner 2026-10-11：`rec_settle` 键进 `NOISE_EQUIV`，异步路径上的窗口大小进 `NOISE_EQUIV_IF`）。"""
    print("结算时机：读数回来就结算")
    from flowocr.extract import ocr_args as OA
    from flowocr.extract.run_ocr2 import Loop

    class Pool:
        def __init__(self, done):
            self.done, self.calls = set(done), []

        def collect(self, rids, block=True, prio=False):
            self.calls.append((tuple(rids), block, prio))
            if all(r in self.done for r in rids):
                return {r: ("t", 0.9) for r in rids}
            return None

    class V2:
        def __init__(self):
            self.seqs = []

        def commit_stage2(self, st, texts, fh):
            self.seqs.append(st["seq"])
            return 0

    class N:
        frames, lost, rec, settled = 5, 0, 0, 0

    lp = Loop.__new__(Loop)
    lp.pool, lp.v2, lp.n, lp.fh, lp.settle_lag = Pool({0, 1, 2, 4}), V2(), N(), None, {}
    lp.held_probes = []
    lp.win = [{"seq": k, "idx": k} for k in range(4)]
    lp.win_ids = [[(0, 0)], [(1, 0), (2, 1)], [(3, 0)], [(4, 0)]]      # 第 2 帧（请求 3）还没回来
    lp.settle_ready()
    check("不阻塞结算：按帧序收第 0、1 帧，第 2 帧没齐就停（第 3 帧回来了也不跳过去）",
          lp.v2.seqs == [0, 1] and [w["seq"] for w in lp.win] == [2, 3] and lp.n.settled == 2, lp.v2.seqs)
    check("不阻塞结算不标优先、不阻塞（每次 collect 都是 block=False, prio=False）",
          all(not b and not p for _, b, p in lp.pool.calls), lp.pool.calls)
    check("逐帧结算延迟记进 settle_lag（结算时它后面已判决几帧）", lp.settle_lag == {4: 1, 3: 1}, lp.settle_lag)

    # 链文本还在途的补读先不发（`held_probes`），链的在途读结算完、文本定了再按 `probe_wanted` 决定：
    # 够 3 个字的发出去、记进补读那一帧的请求（那一帧结算时等它），不够的丢掉；链的读还没结算的接着等
    from flowocr.extract.reuse_v2 import Chain

    class SubPool(Pool):
        def __init__(self, done):
            super().__init__(done)
            self.nid, self.sent = 100, []

        def new_ids(self, n):
            self.nid += n
            return list(range(self.nid - n, self.nid))

        def submit(self, items):
            self.sent += [r for r, _ in items]

    class V2b(V2):
        def __init__(self, chains):
            super().__init__()
            self.chains, self.stats = chains, {"probe_dropped": 0}

        def commit_stage2(self, st, texts, fh):
            for c, txt in self.chains.get(st["seq"], ()):          # 这一帧结算时这些链的在途读回来
                c.text, c.inflight = txt, c.inflight - 1
            return super().commit_stage2(st, texts, fh)

    long_c, short_c, late_c = (Chain([0, 0, 10, 10], "", 0.0, 0) for _ in range(3))
    long_c.inflight = short_c.inflight = late_c.inflight = 1
    late_c.last_seq = 1
    long_c.inflight += 1     # 补读之后链被跨空档接回、在补读帧之后又真读：这次读等不得，照样按第 0 帧结算后的文本定

    class N2:
        frames, lost, rec, settled, probe = 3, 0, 0, 0, 0

    lp = Loop.__new__(Loop)
    lp.pool, lp.n, lp.fh, lp.settle_lag = SubPool({0, 1, 2}), N2(), None, {}
    lp.v2 = V2b({0: [(long_c, "Ammo 30"), (short_c, "A")], 1: [(late_c, "Return")]})
    lp.win = [{"seq": k, "idx": k} for k in range(3)]
    lp.win_ids = [[(0, 0)], [(1, 0)], [(2, 0)]]
    e2 = lp.win_ids[2]
    lp.held_probes = [(e2, 7, long_c, "crop-l", 0), (e2, 8, short_c, "crop-s", 0), (e2, 9, late_c, "crop-x", 1)]
    lp.settle_one(block=False)                                  # 第 0 帧结算：long_c、short_c 在补读前的读定了
    check("补读延后：结算推进过链当时的 last_seq 就定——够 3 个字的发出去并记进补读帧的请求（链后来又加了在途读也不等），"
          "1 个字的丢掉，last_seq 还没结算的接着等",
          lp.pool.sent == [100] and e2 == [(2, 0), (100, 7)] and lp.v2.stats["probe_dropped"] == 1
          and [h[1] for h in lp.held_probes] == [9] and lp.n.probe == 1 and lp.n.rec == 1,
          (lp.pool.sent, e2, lp.v2.stats, lp.held_probes))
    lp.pool.done.add(101)
    lp.settle_one(block=False)                                  # 第 1 帧结算：late_c 定了（6 个字）
    check("补读延后：后一帧结算时定下来的照样发，补读帧结算时等这两个请求",
          lp.pool.sent == [100, 101] and e2 == [(2, 0), (100, 7), (101, 9)] and not lp.held_probes, (lp.pool.sent, e2))

    base = ["v.mp4", "--out", "x.jsonl"]
    cur = OA.config_of(base)
    no_key = {k: v for k, v in cur.items() if k != "rec_settle"}
    check("`--rec-settle` 删了、键不再写；本分支记着 lag / ready 的 obs 和没这个键的旧 obs 都对上默认不重建",
          "rec_settle" not in cur
          and all(OA.config_differs({**no_key, "rec_settle": v}, cur) == [] for v in ("lag", "ready"))
          and OA.config_differs(no_key, cur) == [], cur.get("rec_settle"))

    def diff(a: list[str], b: list[str]) -> list[str]:
        return OA.config_differs(OA.config_of(base + a), OA.config_of(base + b))
    no_ra = {k: v for k, v in cur.items() if k != "recover_async"}
    check("异步回补（--recover-async）过了两道门、进 NOISE_EQUIV：开 / 关 / 没这个键的旧 obs 互相复用",
          diff(["--recover-async"], []) == [] and OA.config_differs(no_ra, OA.config_of(base + ["--recover-async"])) == []
          and "recover_async" in OA.NOISE_EQUIV, diff(["--recover-async"], []))
    check("两边都异步时窗口大小不同照样复用（4 对 8 / 32、1 对 4）",
          diff(["--rec-window", "8"], []) == [] and diff(["--rec-window", "32"], []) == []
          and diff(["--rec-window", "1"], []) == [], (diff(["--rec-window", "8"], []), diff(["--rec-window", "1"], [])))
    check("同步和异步之间照旧判不同：窗口 0 对 4、同步窗口 4 对异步 4、两个同步窗口 4 对 8",
          diff(["--rec-window", "0"], []) == ["rec_async", "rec_window"]
          and diff(["--no-rec-async"], []) == ["rec_async"]
          and diff(["--no-rec-async"], ["--no-rec-async", "--rec-window", "8"]) == ["rec_window"],
          (diff(["--rec-window", "0"], []), diff(["--no-rec-async"], []),
           diff(["--no-rec-async"], ["--no-rec-async", "--rec-window", "8"])))
    old = {k: v for k, v in cur.items() if k not in ("rec_async", "rec_window")}
    check("加窗口旋钮之前的旧 obs（缺键 = 同步逐帧）对上异步默认照旧判不同",
          OA.config_differs(old, cur) == ["rec_async", "rec_window"], OA.config_differs(old, cur))
    det = OA.parse_args(base + ["--device", "cpu", "--hwaccel=", "--rec-window", "0"])
    check("确定性对账路径（--device cpu --hwaccel= --rec-window 0）不走异步池", not det.rec_async, det.rec_async)


def t_reads_existing_gaps() -> None:
    """rec-reads 计划第 1 阶段修的两个现有漏洞。

    1. 读完就断链：第 s 帧真读（延续链）、读数还在途，第 s+1 帧链没接上——原来结束那一刻就把回补缓存丢了，
       s 读回来发现文本变了也回补不了，前面的沿用行留着旧文本。现在还有读在途的结束链先留着缓存（`ReuseV2.held`），
       最后一次读结算完再整条丢；读还在途时又被接回的不丢。
    2. 换句时旧段漏标作废：回抠遇到同一条链换句、旧段还开着时，先 `_settle` 旧段再并作废标记，
       于是回补改过的旧句照样写出 `on` 证据（hsr-s2 frame 13500 的实物）。"""
    print("现有漏洞：读完就断链的回补、换句时旧段的作废")
    import io
    import json

    import numpy as np

    from flowocr.extract import edge_refine as ER
    from flowocr.extract import ocr_args
    from flowocr.extract.reuse_v2 import ReuseV2

    box = [[10, 10, 70, 28]]
    poly = [[[10, 10], [70, 10], [70, 28], [10, 28]]]
    gray = np.zeros((100, 100), np.uint8)

    change = {"at": 99}                                    # 真实文本在这一帧从 AAA 变成 BBB；回补读按裁剪里记的帧号给文本

    def fresh():
        args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused"])
        st = {"corr": 1.0}
        return ReuseV2(args, lambda a, b: st["corr"], lambda a, b: (0, 0),
                       lambda c: ("BBB" if int(c[0, 0, 0]) >= change["at"] else "AAA", 0.99)), st

    def stage1(v, st, seq, corr, present=True):
        st["corr"] = corr
        bx = box if present else []
        dec, todo, assign = v.decide(seq, gray.copy(), bx)
        s = v.commit_stage1(seq, seq * 500_000, bx, poly if present else [],
                            list(dec) + [(i, "", 0.0, 0) for i in todo], set(todo), assign,
                            lambda i: np.full((18, 60, 3), seq, np.uint8), {}, False)
        return s, todo

    def books_ok(v):
        real = sum(int(pnd[2].nbytes) for c in (*v.live, *v.held) for pnd in c.pending)
        book = sum(c.cache_bytes for c in (*v.live, *v.held))
        return v.cache == book + sum(v.reserved.values()) and book == real

    # 1. 帧 0 读 AAA（当场结算）；帧 1、2 沿用；帧 3 真读（在途）；帧 4 链没了；再按帧序结算 1~4，帧 3 读出 BBB。
    #    真实文本在帧 2 就变了：回补要把帧 1 留成 AAA、帧 2 改成 BBB（变化点改对，不只是"回补过"）
    change["at"] = 2
    v, st = fresh()
    fh = io.StringIO()
    s0, t0 = stage1(v, st, 0, 1.0)
    v.commit_stage2(s0, {i: ("AAA", 0.99) for i in t0}, fh)
    win = [stage1(v, st, 1, 1.0), stage1(v, st, 2, 1.0), stage1(v, st, 3, 0.5), stage1(v, st, 4, 1.0, present=False)]
    held_mid = len(v.held)
    ok_mid = books_ok(v)
    for (s_, todo), txt in zip(win, ["", "", "BBB", ""]):
        v.commit_stage2(s_, {i: (txt, 0.99) for i in todo}, fh)
    v.flush_all(fh)
    rows = [json.loads(x) for x in fh.getvalue().splitlines()]
    rec = [r for r in rows if r.get("recovered")]
    check("读完就断链：读数还在途时链结束，缓存先留着（held 1 条、账对得上），读回来文本变了照常回补前面的沿用行",
          [t0 == [0], [len(t) for _, t in win]] == [True, [0, 0, 1, 0]] and held_mid == 1 and ok_mid
          and v.stats["recover_reads"] > 0 and [r["text"] for r in rows] == ["AAA", "AAA", "BBB", "BBB"],
          (held_mid, ok_mid, v.stats["recover_reads"], [(r["t_us"], r["text"]) for r in rows]))
    check("读完就断链：最后一次读结算完，结束链的缓存整条丢掉，计数归零", v.held == [] and v.cache == 0 and books_ok(v),
          (v.held, v.cache))

    # 1b. 读在途时链在 s+2 才断（中间又沿用一帧）：照样回补，结束后沿用的那一帧也随整条释放
    change["at"] = 3
    v, st = fresh()
    fh = io.StringIO()
    s0, t0 = stage1(v, st, 0, 1.0)
    v.commit_stage2(s0, {i: ("AAA", 0.99) for i in t0}, fh)
    win = [stage1(v, st, 1, 1.0), stage1(v, st, 2, 1.0), stage1(v, st, 3, 0.5), stage1(v, st, 4, 1.0),
           stage1(v, st, 5, 1.0, present=False)]
    held_mid = len(v.held)
    for (s_, todo), txt in zip(win, ["", "", "BBB", "", ""]):
        v.commit_stage2(s_, {i: (txt, 0.99) for i in todo}, fh)
    v.flush_all(fh)
    rows = [json.loads(x) for x in fh.getvalue().splitlines()]
    check("读在途时链在 s+2 才断：照样回补（帧 1、2 留 AAA，帧 3 起 BBB），最后整条释放、计数归零",
          held_mid == 1 and [r["text"] for r in rows] == ["AAA", "AAA", "AAA", "BBB", "BBB"]
          and v.held == [] and v.cache == 0 and books_ok(v),
          (held_mid, [r["text"] for r in rows], v.cache))

    # 2. 读还在途时链又被跨空档接回：不整条丢，接回之后攒的沿用行留着
    v, st = fresh()
    s0, t0 = stage1(v, st, 0, 1.0)
    v.commit_stage2(s0, {i: ("AAA", 0.99) for i in t0}, io.StringIO())
    win = [stage1(v, st, 1, 1.0), stage1(v, st, 2, 0.5), stage1(v, st, 3, 1.0, present=False)]
    held_gap = len(v.held)
    win.append(stage1(v, st, 4, 1.0))                     # 跨一帧空档接回（gap1）、沿用
    relinked = v.held == [] and len(v.live) == 1 and [len(t) for _, t in win] == [0, 1, 0, 0]
    for (s_, todo), txt in zip(win, ["", "BBB", "", ""]):
        v.commit_stage2(s_, {i: (txt, 0.99) for i in todo}, io.StringIO())
    ch = v.live[0] if v.live else None
    check("读还在途时被跨空档接回：不算结束链（held 清空）、读回来照常回补，接回之后那一帧的缓存还在",
          held_gap == 1 and relinked and ch is not None and [p[0] for p in ch.pending] == [4] and books_ok(v),
          (held_gap, relinked, ch and [p[0] for p in ch.pending], v.cache))

    # 3. 换句时旧段还开着：`_settle` 之前作废标记已经并进旧段
    er = ER.EdgeRefiner(start_us=0, width=64, height=32, scale=1.0, clock=[60, 1, 10, 1], ref_fps=60, thr=.8)
    er.abort()
    seen = []
    er._capture = lambda seg, lo, hi: None
    er._end = lambda *a, **k: None
    er._settle = lambda seg, hi, b: seen.append(seg.stale)
    b = [4, 4, 40, 20]
    er._batch(0, 200_000, None, [(7, {}, b, "AAA", "new")], [], set())
    er._batch(1, 300_000, 200_000, [(7, {}, b, "XYZ", "changed")], [], {7})
    check("换句时旧段还开着：停变时旧段已经带上作废标记（不然回补改过的旧句照样写出 on 证据）",
          seen == [True], seen)


def t_reuse_cache_budget() -> None:
    """回补缓存预算 8 -> 32 MB（rec-reads 计划的 A）：量过的这两个值的 obs 互相复用（`EQUIV_VALUES`），别的预算照常判不同。"""
    print("回补缓存预算：8 / 32 MB 互相复用")
    from flowocr.extract import ocr_args as OA
    base = ["v.mp4", "--out", "x.jsonl"]

    def diff(mb):
        return OA.config_differs(OA.config_of(base + ["--reuse-cache-mb", mb]), OA.config_of(base))
    check("默认 32 MB；8 MB 的旧 obs 对上默认不重建，4 / 64 MB 照常判不同",
          OA.parse_args(base).reuse_cache_mb == 32.0 and diff("8") == [] and diff("32") == []
          and diff("4") == ["reuse_cache_mb"] and diff("64") == ["reuse_cache_mb"], (diff("8"), diff("4")))


def t_recpool() -> None:
    """`RecPool`（`--rec-async` 的后台消费者）本身的守卫（2026-09-19 复审第 4 条）。

    上面那条窗口守卫是拿"滞后几帧"模拟异步的，**没经过线程**；而池子这一层能静默出错的地方
    恰恰都不在判决里：结果错位、少返回、线程里的异常、插队、收工排空。用假 rec 几行就能钉住。
    """
    print("RecPool（异步消费者）")
    import threading
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.extract.recpool import RecPool

    class FakeRec:
        """每个裁剪的"文本"= 它第一个像素的值，于是**错位一眼看得出来**。"""

        def __init__(self, drop=0):
            self.drop, self.batches = drop, []

        def predict(self, crops, batch_size=1):
            self.batches.append(len(crops))
            out = [{"rec_text": f"v{int(c[0, 0, 0])}", "rec_score": 0.5} for c in crops]
            return out[:len(out) - self.drop] if self.drop else out

    def crop(v, w=320):
        return np.full((48, w, 3), v, np.uint8)

    rec = FakeRec()
    pool = RecPool([rec], cap=8, knee=4)
    ids = pool.new_ids(12)
    pool.submit([(r, crop(i + 1)) for i, r in enumerate(ids)])
    got = pool.collect(ids)
    check("结果**按请求号对回去**，不会错位（假 rec 把像素值当文本）",
          [got[r][0] for r in ids] == [f"v{i + 1}" for i in range(12)],
          [got[r][0] for r in ids])
    check("**真的攒成了批**（膝点 4、上限 8）", max(rec.batches) >= 4, rec.batches)
    check("池子的账：调用数和送进去的裁剪数都对得上",
          pool.stats()["sent"] == 12 and pool.stats()["calls"] == len(rec.batches),
          pool.stats())
    pool.close()

    # 后端少返回：**缺的位置必须是 None**，绝不能把后面的结果顶上来
    pool = RecPool([FakeRec(drop=1)], cap=8, knee=1)
    ids = pool.new_ids(3)
    pool.submit([(r, crop(9)) for r in ids])
    got = pool.collect(ids)
    check("后端少返回时**补 None、不错位**（主线程据此记 n_lost）",
          sum(v is None for v in got.values()) >= 1, got)
    pool.close()

    # 插队：优先项所在的那一组先走
    pool = RecPool([FakeRec()], cap=8, knee=99)     # 膝点高到永远不自发
    slow = pool.new_ids(2)
    pool.submit([(r, crop(1, 320)) for r in slow])
    fast = pool.new_ids(1)
    pool.submit([(r, crop(2, 640)) for r in fast])
    got = pool.collect(fast, prio=True)                       # 只等插队那一个
    check("**插队**：膝点再高，被标成优先的请求也会被发出去", got[fast[0]][0] == "v2", got)
    pool.close()

    # 线程里的异常要带回主线程，而不是把主线程挂死
    class Boom:
        def predict(self, crops, batch_size=1):
            raise RuntimeError("后端炸了")

    pool = RecPool([Boom()], cap=4, knee=1)
    ids = pool.new_ids(1)
    pool.submit([(ids[0], crop(3))])
    try:
        pool.collect(ids)
        boom = "没抛"
    except RuntimeError as exc:
        boom = str(exc)
    check("后台线程的异常**带回主线程**（不然主线程等到 stall_sec 才知道）", boom == "后端炸了", boom)

    # 收工：关了之后要把排着的排空
    rec = FakeRec()
    pool = RecPool([rec], cap=8, knee=99)
    ids = pool.new_ids(5)
    pool.submit([(r, crop(4)) for r in ids])
    pool.close()
    check("`close()` 把排着的**排空**（膝点没到也要发），而且线程真的退了",
          not pool.pend and pool.stats()["sent"] == 5 and not any(th.is_alive() for th in pool.ths), pool.stats())

    # 分组键是**形状宽**（同 predict_bucketed）：后端报了 shape_w 时，330/340/600/640 都是 (n, 640)，该一批（decode-buffer §8.15）
    class ShapeRec(FakeRec):
        def shape_w(self, tw):
            from flowocr.extract import recprep
            return recprep.grid_w(tw, 320)

    for R, want in ((FakeRec, 4), (ShapeRec, 1)):
        rec = R()
        pool = RecPool([rec], cap=8, knee=99)
        ids = pool.new_ids(4)
        pool.submit([(r, crop(i + 1, w)) for i, (r, w) in enumerate(zip(ids, (330, 340, 600, 640)))])
        pool.close()
        check(f"异步池按{'形状宽' if R is ShapeRec else '精确宽'}分组：4 个裁剪 → {want} 次调用",
              len(rec.batches) == want, rec.batches)
    check("池子按分组宽记批大小（shape_hist）", pool.stats()["shape_hist"] == {"640": {"4": 1}}, pool.stats())

    # 几个在途（--rec-inflight，decode-buffer §8.18）：两个后端各一个线程、从同一个队列挑；结果照样按请求号对回去，
    # 两个后端真的**同时**在推理（慢后端 + 屏障：两个线程都进了 predict 才放行，只有一个线程时会超时）
    class SlowRec(FakeRec):
        gate = threading.Barrier(2, timeout=5)

        def predict(self, crops, batch_size=1):
            try:
                self.gate.wait()
                self.met = True
            except threading.BrokenBarrierError:
                pass
            return super().predict(crops, batch_size)

    a, b = SlowRec(), SlowRec()
    pool = RecPool([a, b], cap=1, knee=1)
    ids = pool.new_ids(6)
    pool.submit([(r, crop(i + 1)) for i, r in enumerate(ids)])
    got = pool.collect(ids)
    pool.close()
    check("两个后端同时在途：结果按请求号对回去、两个都用上了、确实有过两个同时在 predict 里",
          [got[r][0] for r in ids] == [f"v{i + 1}" for i in range(6)] and a.batches and b.batches
          and getattr(a, "met", False) and pool.stats()["inflight"] == 2 and pool.stats()["sent"] == 6,
          (a.batches, b.batches, pool.stats()))


def t_recpack() -> None:
    """rec 打包的纯函数（09-10）：按宽分组、异步池挑批、CTC 贪心解码。"""
    print("recpack")
    import numpy as np

    from flowocr.extract import ocr_args as _oa
    from flowocr.extract import recort as _rc
    _ws = _rc.warm_shapes(16)
    check("rec 预热表（recort.warm_shapes）：宽都在分桶网格上、批都是 2 的幂且不超 max_batch；窄的批到 16、宽的只到 2；"
          "--ort-warm 在 NOISE_EQUIV（不改读数）；默认值按平台定，见 t_coreml_backend",
          all(w % _rc.GRID == 0 and b & (b - 1) == 0 and b <= 16 for b, w in _ws)
          and (16, 320) in _ws and (4, 960) in _ws and (4, 1280) not in _ws and (2, 2560) in _ws
          and all(b <= 4 for b, w in _rc.warm_shapes(4))
          and "ort_warm" in _oa.NOISE_EQUIV, _ws)
    from flowocr.extract import recpack as rp

    g = rp.group_width([320, 320, 336, 400, 320, 800], 32)
    check("同宽的一组、不同宽的分开", sorted(map(sorted, g)) == [[0, 1, 4], [2], [3], [5]])
    check("每组至多 cap 个", max(map(len, rp.group_width([320] * 70, 32))) == 32)
    check("每个下标恰好出现一次",
          sorted(i for grp in rp.group_width([5, 3, 9, 3, 7], 2) for i in grp) == [0, 1, 2, 3, 4])

    # pick_batch：异步消费者"有多少取多少"的判据（09-19，组批第二步）
    check("pick_batch 空表返回空", rp.pick_batch([], 32) == [])
    check("没有优先项就取**最大的那一组**（两个桶 2 条和 5 条 -> 取 5 条，不等谁长满）",
          rp.pick_batch([320, 320, 800, 800, 800, 800, 800], 32) == [2, 3, 4, 5, 6])
    check("有优先项就取**含优先项最多**的那一组（哪怕它更小）",
          rp.pick_batch([320, 320, 800, 800, 800, 800, 800], 32, {0, 1}) == [0, 1])
    check("优先项那一组仍然按宽 + cap 组好——插队不等于把批打小",
          rp.pick_batch([320, 320, 320, 800], 32, {0}) == [0, 1, 2])
    check("pick_batch 也守 cap", len(rp.pick_batch([320] * 70, 32)) == 32)
    # **反复取最大组 = 一次性分桶的同一批批**（静态集合下）。这是
    # `--rec-window 1 --rec-async` 能和同步路径逐字节相同的前提：一帧的裁剪一次到齐、中途没有新请求，
    # 于是后台线程一组一组地取，取出来的**批的集合**和 `predict_bucketed` 一次分好的完全一样（只是顺序不同）。
    import random as _rnd
    _rng = _rnd.Random(7)
    same = True
    for _ in range(200):
        ws = [_rng.choice([320, 320, 320, 336, 352, 400, 480, 640, 960]) for _ in range(_rng.randint(1, 40))]
        cap = _rng.choice([2, 8, 32])
        one = sorted(sorted(g) for g in rp.group_width(ws, cap))
        left, got = list(range(len(ws))), []
        while left:
            pick = rp.pick_batch([ws[i] for i in left], cap)
            got.append(sorted(left[k] for k in pick))
            left = [i for k, i in enumerate(left) if k not in set(pick)]
        same &= sorted(got) == one
    check("反复取最大组 = 一次性分桶的同一批批（200 组随机宽度）", same)

    chars = ["blank", "a", "b", "c"]
    idx = np.array([1, 1, 0, 2, 2, 0, 1])
    prob = np.array([0.9, 0.8, 0.99, 0.7, 0.6, 0.99, 0.5])
    t, sc = rp.ctc_greedy(idx, prob, chars)
    check("CTC 贪心：相邻重复合并、去 blank", t == "aba")
    check("分数 = 留下的时间步的最大概率均值（和 PaddleX 同口径）", abs(sc - (0.9 + 0.7 + 0.5) / 3) < 1e-9)
    check("一个字都没留下时分数为 0", rp.ctc_greedy(np.array([0, 0]), np.array([0.9, 0.9]), chars)
          == ("", 0.0))

    check("张量宽：短行补到 320，长行按比例，超过 3200 的封顶（PaddleX 会压扁）",
          rp.rec_target_w(48, 100) == 320 and rp.rec_target_w(48, 960) == 960
          and rp.rec_target_w(10, 5000) == 3200)

    class FakeRec:
        def __init__(self, drop_last=False):
            self.calls, self.drop_last = [], drop_last

        def predict(self, crops, batch_size):
            self.calls.append(batch_size)
            out = [{"rec_text": f"w{c.shape[1]}"} for c in crops]
            return out[:-1] if self.drop_last and len(out) > 1 else out

    crops = [np.zeros((48, w, 3), np.uint8) for w in (100, 960, 100, 200, 960)]
    fr = FakeRec()
    res, ncall = rp.predict_bucketed(fr, crops, 32)
    check("分桶：结果按原顺序回填", [r["rec_text"] for r in res] == ["w100", "w960", "w100", "w200", "w960"])
    check("分桶：320 宽的三个（100/200 都补到 320）一批、960 两个一批 → 2 次调用",
          ncall == 2 and sorted(fr.calls) == [2, 3])
    res, _ = rp.predict_bucketed(FakeRec(drop_last=True), crops, 32)
    check("**某批少返回一条时按下标回填 None，绝不压缩**（压缩会让后面的框配到前一个框的文本）",
          sum(r is None for r in res) == 2 and res[0] is not None)
    _, ncall = rp.predict_bucketed(FakeRec(), [np.zeros((48, 100, 3), np.uint8)] * 70, 32)
    check("分桶：每批至多 cap 个（70 个 → 32+32+6）", ncall == 3)

    class ShapeRec(FakeRec):
        """后端自己收形状的（OrtRec）：上游要按**形状宽**分桶，不是精确宽。"""
        def shape_w(self, tw):
            from flowocr.extract import recdecode
            return recdecode.grid_w(tw, 320)
    near = [np.zeros((48, w, 3), np.uint8) for w in (330, 340, 600, 640)]      # 都落在 640 这个形状上
    _, n_exact = rp.predict_bucketed(FakeRec(), near, 32)
    sr = ShapeRec()
    _, n_shape = rp.predict_bucketed(sr, near, 32)
    check("(batch, width) 只由一处决定：后端报了 `shape_w` 就按形状宽分桶（4 个精确宽 → 1 批）",
          n_exact == 4 and n_shape == 1 and sr.calls == [4])
    from flowocr.extract import recdecode as _rd
    check("`grid_w`：向上取整到网格、封顶 REC_MAX_W、grid=0 原样",
          (_rd.grid_w(330, 320), _rd.grid_w(640, 320), _rd.grid_w(3300, 320), _rd.grid_w(500, 0))
          == (640, 640, rp.REC_MAX_W, 500))


def t_ocr_parallel() -> None:
    """`run_ocr2 --workers N` 的切段 / 改参数 / 拼 _meta（09-10）。"""
    print("ocr_parallel")
    from flowocr.extract import ocr_parallel as op

    _w = window2(29686, 30286)                           # 14843 s – 15143 s，2 fps
    cuts = _w.split(3, 0)
    check("切点按桶号等分（切点就是目标点）、严格递增、落在窗口内部", cuts == [29886, 30086], cuts)
    check("workers=1 不切", _w.split(1, 0) == [])
    check("窗口太短切不开时抛，不静默给出空段", raises(lambda: window2(0, 2).split(3, 0), ValueError))
    check("漂移门删了（切点不经帧号换算，没有漂移可言；frame-pts 计划）",
          not hasattr(op, "seam_drift_sec") and not hasattr(op, "DRIFT_MAX_FRAMES") and not hasattr(op, "split_frames"))

    argv = ["v.mp4", "--out", "o.jsonl", "--start=10", "--end", "20", "--rec-bucket", "16",
            "--workers", "3", "--det-batch", "4"]
    check("去掉 --out/--start/--end/--workers（含 --x=v 写法），其余旋钮原样保留",
          op.strip_opts(argv, {"--out", "--start", "--end", "--workers"})
          == ["v.mp4", "--rec-bucket", "16", "--det-batch", "4"])

    def part(first, last, **kw):
        return {"complete": True, "bad_pts": None, "stopped_early": False,
                "advanced_us": 5_000_000, "requested_us": 5_000_000, "sampled_frames": 10,
                "boxes": 50, "rec_calls": 20, "reused_boxes": 30, "dropped_dense": 0,
                "dropped_tiny": 1, "lost_rec": 0, "wall_sec": 5.0, "start_sec": first,
                "end_sec": last, "pts_first_sec": first, "pts_last_sec": last,
                "cell_first": round(first * 2), "cell_last": round(last * 2), **kw}

    base = {"config": {"workers": 2}, "video": "v"}
    m = op.merge_metas([part(0.0, 4.5), part(5.0, 9.5)], base, wall=6.0, cuts_sec=[5.0])
    check("计数相加", m["boxes"] == 100 and m["rec_calls"] == 40 and m["sampled_frames"] == 20)
    check("复用率按合计重算", m["reuse_rate"] == round(60 / 100, 4))
    check("时间轴取首段起点、末段终点；首末采样帧的桶号同理", m["pts_first_sec"] == 0.0 and m["pts_last_sec"] == 9.5
          and (m["cell_first"], m["cell_last"]) == (0, 19))
    check("墙钟是外层的，不是各段相加", m["wall_sec"] == 6.0 and m["part_wall_sec"] == [5.0, 5.0])
    check("配置来自父进程（workers=2 进 config）", m["config"] == {"workers": 2} and m["complete"])
    m_db = op.merge_metas([part(0.0, 4.5, det_batch=1), part(5.0, 9.5, det_batch=1)], {**base, "det_batch": "auto"},
                          wall=6.0, cuts_sec=[5.0])
    check("合并后的 _meta.det_batch 是各段解析出的生效值，不是父进程的 auto", m_db["det_batch"] == 1, m_db.get("det_batch"))
    _be = {"requested": "auto", "models": {"det": {"backend": "trt"}, "rec": {"backend": "trt"}}}
    m_be = op.merge_metas([part(0.0, 4.5, backend=_be), part(5.0, 9.5, backend=_be)], base, wall=6.0, cuts_sec=[5.0])
    check("--workers 合并后 _meta.backend 还在（父进程不建模型，从各段 meta 抄）", m_be.get("backend") == _be, m_be.get("backend"))
    m_oop = op.merge_metas([part(0.0, 4.5, ort={"det": {"trt_oop": 3, "built": 2, "server": "127.0.0.1:9"}, "rec_side": [{"x": 1}]}),
                            part(5.0, 9.5, ort={"det": {"trt_oop": 5, "trt_err": 1, "trt_err_first": "boom", "server": "127.0.0.1:9"}})],
                           base, wall=6.0, cuts_sec=[5.0])
    m_sep = op.merge_metas([part(0.0, 4.5, ort={"det": {"trt_oop": 3, "server": "pid:11"}}),
                            part(5.0, 9.5, ort={"det": {"trt_oop": 5, "server": "pid:12"}}),
                            part(10.0, 14.5, ort={"det": {"trt_oop": 6, "server": "pid:12"}})],
                           base, wall=6.0, cuts_sec=[5.0, 10.0])
    m_none = op.merge_metas([part(0.0, 4.5, ort={"det": {"built": 2}}), part(5.0, 9.5)], base, wall=6.0, cuts_sec=[5.0])
    check("--workers 合并保留 TRT 按次退回的计数：按各段实际连的服务分组，同一服务取最大（回信是累计数）、不同服务相加；没有退回时不写",
          m_oop.get("ort") == {"det": {"trt_oop": 5, "trt_err": 1, "trt_err_first": "boom"}} and "ort" not in m_none
          and m_sep["ort"]["det"]["trt_oop"] == 9, (m_oop.get("ort"), m_sep.get("ort")))
    bad = op.merge_metas([part(0.0, 5.0), part(5.0, 9.5)], base, wall=6.0, cuts_sec=[5.0])
    check("**下一段首帧的桶号不大于上一段末帧的 → 重叠，不算完成**（每段内部的门管不到接缝）",
          not bad["complete"] and "段间" in bad["bad_pts"] and "重叠" in bad["seam_problems"][0])
    # 中间段不逐段要求覆盖（验收 review 2026-11-23）：末尾紧跟素材缺口时它自己不到 98%，单进程跑同一窗口却算完成；
    # 真断了靠切点核对问源文件拦
    _mid = part(0.0, 2.0, complete=False, advanced_us=2_500_000)        # 段 [0, 5 s)，2.0 s 之后到切点是缺口
    check("**中间段末尾紧跟素材缺口**（自己没过覆盖率、切点处源里没帧）→ 整窗口算完成，推进到的 = 切点之前整段 + 末段",
          (lambda mm: mm["complete"] and mm["advanced_us"] == 10_000_000)(
              op.merge_metas([_mid, part(5.0, 9.5)], base, wall=6.0, cuts_sec=[5.0], gap_has_frames=lambda a, b: False)))
    check("**中间段真断了**（末尾之后到切点源里有帧）→ 漏帧，不算完成",
          not op.merge_metas([_mid, part(5.0, 9.5)], base, wall=6.0, cuts_sec=[5.0], gap_has_frames=lambda a, b: True)["complete"])
    check("任一段辅助流没交够（含末段）→ 整体没跑完、原因带上来",
          (lambda mm: not mm["complete"] and mm["aux_incomplete"] == "x")(
              op.merge_metas([part(0.0, 4.5), part(5.0, 9.5, complete=False, aux_incomplete="x")], base, wall=6.0, cuts_sec=[5.0])))
    # 审查 2026-09-10：`end=0` 时容器虚报的那一截全压在末段上
    tail = part(10.0, 14.5, complete=False, requested_us=5_180_500, advanced_us=5_000_000)
    three = [part(0.0, 4.5), part(5.0, 9.5), tail]
    check("**末段自己没过覆盖率、整窗口过了 → 算完成**（和单进程同一把尺）",
          op.merge_metas(three, base, wall=6.0, cuts_sec=[5.0, 10.0])["complete"])
    short = [*three[:2], part(10.0, 14.5, complete=False, requested_us=5_180_500, advanced_us=2_500_000)]
    check("末段真的断了（整窗口 < 98%）→ 不算完成",
          not op.merge_metas(short, base, wall=6.0, cuts_sec=[5.0, 10.0])["complete"])
    _asked = []

    def gap(has):
        def f(a, b):
            _asked.append((a, b))
            return has
        return f
    hole = op.merge_metas([part(0.0, 4.5), part(8.0, 12.5)], base, wall=6.0, cuts_sec=[5.0], gap_has_frames=gap(True))
    check("**切点处隔了空桶、源里有帧（PTS 仍递增）→ 漏帧，不算完成**——段间递增判据拦不住的那种；问的是两段首末桶之间",
          not hole["complete"] and hole["bad_pts"] is None and "漏帧" in hole["seam_problems"][0] and _asked == [(9, 16)])
    gapok = op.merge_metas([part(0.0, 4.5), part(8.0, 12.5)], base, wall=6.0, cuts_sec=[5.0], gap_has_frames=gap(False))
    check("切点处隔了空桶、源里也没有帧（素材缺口 / VFR 的稀处）→ 放行（原来「间隔恰好一个采样间隔」的判法在 VFR 上会误报）",
          gapok["complete"] and gapok["seam_problems"] == [])
    check("空桶探不出来 / 没给探测函数 → 照样报",
          op.merge_metas([part(0.0, 4.5), part(8.0, 12.5)], base, wall=6.0, cuts_sec=[5.0], gap_has_frames=gap(None))["seam_problems"]
          and op.merge_metas([part(0.0, 4.5), part(8.0, 12.5)], base, wall=6.0, cuts_sec=[5.0])["seam_problems"])
    check("正常切点（首末桶相邻）没有报警", m["seam_problems"] == [])
    from flowocr.extract import ocr_args
    check("workers / det-batch 进 config（workers 复用判据会比；det_batch owner 10-04 定为噪音级，NOISE_EQUIV 不比）",
          {"workers", "det_batch"} <= set(ocr_args.config_of(["v.mp4", "--out", "x"]))
          and not ({"workers", "det_batch"} & ocr_args.NON_PRODUCT)
          and "det_batch" in ocr_args.NOISE_EQUIV and "workers" not in ocr_args.NOISE_EQUIV)


def t_ptsclock() -> None:
    """时间戳只认真实 PTS（hw-decode 计划 §0）。

    为什么要守：坏时间轴**不会让任何下游报错**，只会让所有时间都错一点。
    旧口径 `idx / src_fps` 用的是容器平均帧率，f3 在 7.2 h 处晚 9.5 s——
    整整半年没人发现，就是因为它不抛异常。
    """
    print("ptsclock")
    import json
    import tempfile
    import types

    from flowocr.extract import ptsclock as pc

    c = pc.PtsClock()
    check("正常路径没坏：0.5 s 一格换出微秒整数",
          [c.push(t) for t in (0.0, 0.5, 1.0)] == [0, 500_000, 1_000_000])
    check("跨 pts 缺口不拦——缺口是素材的事实，不是错误",
          c.push(6.2) == 6_200_000)
    check("覆盖到的跨度按首末算", abs(c.span_sec - 6.2) < 1e-9)
    check("数了几帧", c.n == 4)

    m = c.meta()
    check("`timebase` 是下游认时间轴的唯一凭据", m["timebase"] == "pts")
    check("首末 pts 一起写进 _meta",
          (m["pts_first_sec"], m["pts_last_sec"]) == (0.0, 6.2))

    c2 = pc.PtsClock(); c2.push(1.0)
    check("守卫会响：pts 倒退", raises(lambda: c2.push(0.9), pc.BadPts))
    c3 = pc.PtsClock(); c3.push(1.0)
    check("**守卫会响：两帧同一个时刻**（不响的话下游把两次观测叠成一个时刻，"
          "既不报错也数不出来）", raises(lambda: c3.push(1.0), pc.BadPts))
    check("守卫会响：NaN", raises(lambda: pc.PtsClock().push(float("nan")), pc.BadPts))
    check("守卫会响：inf", raises(lambda: pc.PtsClock().push(float("inf")), pc.BadPts))
    check("守卫会响：负数", raises(lambda: pc.PtsClock().push(-0.001), pc.BadPts))
    check("BadPts 是 ValueError 的子类，老式 except 也接得住",
          issubclass(pc.BadPts, ValueError))
    # **这两条以前嵌在 `except` 里**：不抛就一条都不执行，而"不抛"恰恰是要抓的失败，
    # 于是守卫会静默地什么都不测。改成先把消息取出来再断言（取不到就是空串，必挂）。
    def bad_msg(**kw) -> str:
        c = pc.PtsClock(); c.push(1.0)
        try:
            c.push(0.5, **kw)
        except pc.BadPts as exc:
            return str(exc)
        return ""                                     # 没抛 = 下面两条必然不过

    check("没给 where 就不编一个位置出来", bad_msg() and "：" not in bad_msg().split("PTS")[0])
    check("给了 where 就要带上", "12.345000 s" in bad_msg(where="12.345000 s"))

    empty = pc.PtsClock()
    check("一帧都没有时跨度是 0，不抛也不除零", empty.span_sec == 0.0)
    check("一帧都没有时首末是 None",
          empty.meta()["pts_first_sec"] is None
          and empty.meta()["pts_last_sec"] is None)
    check("PtsClock 的 t_us 和取帧层的帧身份是同一个换算（framegrid.frame_key）；IndexClock 删了（离线回抠那一支，frame-pts 计划）",
          pc.PtsClock().push(0.123456789) == __import__("flowocr.extract.framegrid", fromlist=["x"]).frame_key(0.123456789)
          and not hasattr(pc, "IndexClock") and not hasattr(pc, "index_clock_from_obs"))


def t_framesource() -> None:
    """采样帧从哪来（hw-decode 计划 B / C）。

    只测**纯逻辑**：命令长什么样、pts 怎么解析、预取保不保序、结束标记。
    真解码的等价性靠端到端 obs 对账（hw-decode-results 报告 §3）。
    """
    print("framesource")
    from flowocr.extract import framesource as fs

    from flowocr.extract.framegrid import Axis, frame_key
    TB = Axis((1, 60))
    cmd = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 120), axis=TB)
    s = " ".join(cmd)
    check("**用 select 不用 fps**（fps 是补帧滤镜，pts 缺口处会复制帧填上）",
          "select=" in s and "-vf fps" not in s and ",fps=" not in s)
    check("**给了 -fps_mode passthrough**（否则 muxer 那层还会再补一次帧）",
          "-fps_mode" in cmd and cmd[cmd.index("-fps_mode") + 1] == "passthrough")
    check("挂了 showinfo（管道里是裸像素，pts 只能从 stderr 读）", "showinfo" in s)
    check("默认 nv12（带宽减半）", cmd[cmd.index("-pix_fmt") + 1] == "nv12")
    check("**选帧 = 负 pts 挡掉 × 窗口的桶号范围 × 采样桶换了（比上一个输入帧）**；读到 EOF、不写死帧数（VFR 上预计不了）",
          r"select='gte(t\,0)*gte(floor((t+0.0010005)*2/1)\,0)*lt(floor((t+0.0010005)*2/1)\,120)"
          r"*not(eq(floor((t+0.0010005)*2/1)\,floor((prev_t+0.0010005)*2/1)))'" in s and "-frames:v" not in cmd, s)
    check("窗口尾靠输入端 -t 收口：读到 T_b − δ 再多 1 s；起点是 0 时不加 -ss；--end 0 不加 -t",
          abs(float(cmd[cmd.index("-t") + 1]) - (60.0 - 0.0010005 + 1.0)) < 1e-6 and "-ss" not in cmd
          and "-t" not in fs.build_ffmpeg_cmd("a.mp4", window=window2(0, None), axis=TB))
    seek = fs.build_ffmpeg_cmd("a.mp4", window=window2(25, 120), axis=TB)
    check("窗口起点 > 0 时 -ss 在 -i **前面**（快速且精确 seek），落在 T_a − δ − 1 ms（起点之前）",
          "-ss" in seek and seek.index("-ss") < seek.index("-i")
          and abs(float(seek[seek.index("-ss") + 1]) - (12.5 - 0.0020005)) < 1e-6)
    check("**一律 -copyts**（`-ss` 默认把时间戳归零，窗口产物的时间轴会整体平移几个小时，而没有任何一层会报错；"
          "不 seek 时也会减去容器的 start_time，和 ffprobe 读的包 pts 对不上）",
          "-copyts" in seek and seek.index("-copyts") < seek.index("-i") and "-copyts" in cmd)
    _org = fs.build_ffmpeg_cmd("a.mp4", window=window2(25, 120), axis=Axis((1, 60), 2_000_000))
    _os = " ".join(_org)
    check("**容器 start_time = S ≠ 0**：桶号、负时刻的门都在 t − S 上（S 写成整数 µs / 1e6）；-ss 给相对秒（ffmpeg 自己加上 S），和 S = 0 时同一个值",
          abs(float(_org[_org.index("-ss") + 1]) - (12.5 - 0.0020005)) < 1e-6
          and r"select='gte((t-2000000/1000000)\,0)*gte(floor(((t-2000000/1000000)+0.0010005)*2/1)\,25)" in _os
          and r"floor(((prev_t-2000000/1000000)+0.0010005)*2/1)" in _os, _os)
    check("bgr24 时要挂一层 format=bgr24",
          "format=bgr24" in " ".join(fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 2), axis=TB, pix="bgr24")))
    check("守卫会响：不认识的像素格式",
          raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 2), axis=TB, pix="rgb48"), ValueError))
    check("cv2 解码、--frame-select、单独一路的硬解辅助流删了（frame-pts 计划）",
          not any(hasattr(fs, n) for n in ("Cv2Source", "DEFAULT_DECODER", "FfmpegFullRate", "FfmpegWindows",
                                            "build_ffmpeg_window_cmd", "id_rate", "pts_frame", "grid_skew_of", "SEEK_REV")))

    hw = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 2), axis=TB, hwaccel="cuda")
    hs = " ".join(hw)
    check("**hwaccel 要带 -hwaccel_output_format**（不带的话每帧解完都下载回内存，"
          "『跳过的帧不过 PCIe』就不成立）", "-hwaccel_output_format" in hw)
    check("**hwdownload 在 select 之后**（丢弃发生在下载之前才省得下 PCIe）",
          hs.index("select=") < hs.index("hwdownload"))
    check("不给 hwaccel 就一个字都不提", "hwaccel" not in " ".join(fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 2), axis=TB)))
    # 有前摇的 av1 的平移修法（decode-buffer §8.6）：两路都要平移，而且平移必须在 select / split 之前
    pr = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hwaccel="cuda", preroll_ticks=82944)
    ps = " ".join(pr)
    check("前摇平移：-ignore_editlist 在 -i 之前、setpts 在 select 之前（按整数刻度）；-t 加上前摇的秒数",
          pr.index("-ignore_editlist") < pr.index("-i") and ps.index("setpts=PTS-82944") < ps.index("select=")
          and abs(float(pr[pr.index("-t") + 1]) - (4.0 - 0.0010005 + 1.0 + 82944 / 60)) < 1e-6)
    pd = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hwaccel="cuda", preroll_ticks=82944,
                             aux={"clock": [60, 1, 2, 1], "scale": 0.35, "url": "tcp://x", "w": 672, "h": 378})
    pds = " ".join(pd)
    check("前摇平移：双路时平移在 split 之前（辅路和采样路看同一条时间轴）",
          "[0:v]setpts=PTS-82944,split=2" in pds)
    check("辅路：同一个范围、辅助桶或采样桶换了就选（采样帧一定在辅助流里）、自己挂 showinfo@aux",
          r"select='gte(t\,0)*gte(floor((t+0.0010005)*2/1)\,0)*lt(floor((t+0.0010005)*2/1)\,8)"
          r"*not(eq(floor((t+0.0010005)*60/1)\,floor((prev_t+0.0010005)*60/1))*eq(floor((t+0.0010005)*2/1)\,floor((prev_t+0.0010005)*2/1)))'" in pds
          and "showinfo@aux" in pds and "-frames:v" not in pd)
    check("守卫会响：辅助桶的采样那一半和窗口的不同",
          raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB,
                                             aux={"clock": [60, 1, 1, 1], "scale": 0.35, "url": "tcp://x"}), ValueError))
    check("前摇平移不给就一个字都不提", "ignore_editlist" not in hs and "setpts" not in hs)
    check("守卫会响：前摇平移配非零起点（seek 本来就不少交付，平移反而错）",
          raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(25, 120), axis=TB, hwaccel="cuda", preroll_ticks=10),
                 ValueError))

    check("解析 showinfo：哪一路、n、**整数 pts**、pts_time（ffmpeg 8 的格式，pts 右对齐、pts_time 左对齐）",
          fs.parse_showinfo("[showinfo@main @ 0000016] n:   3 pts:    600 pts_time:10      duration:    256 x")
          == ("main", 3, 600, 10.0)
          and fs.parse_showinfo("[showinfo@aux @ 0x1] n:  12 pts: -82944 pts_time:-5.4 duration:1") == ("aux", 12, -82944, -5.4)
          and fs.parse_showinfo("frame=  60 fps=45 [showinfo@main @ 0x1] n:   0 pts:      0 pts_time:0       d") == ("main", 0, 0, 0.0))
    check("**不是那种行就返回 None**（别把普通日志当时间戳）",
          fs.parse_showinfo("frame= 60 fps=45 speed=22.1x") is None
          and fs.parse_showinfo("[Parsed_showinfo_1 @ 0x1] n:3 pts:600 pts_time:10.5 x") is None)
    check("开流核对：pts × 时间基与 pts_time 到 µs 一致就过；链路里换了时间基（差出整帧）就报",
          fs.check_tb(512, 1.0, Axis((1, 512))) is None and fs.check_tb(1001, 0.016683, Axis((1, 60000))) is None
          and fs.check_tb(600, 10.0, Axis((1, 60))) is None and fs.check_tb(600, 10.0, Axis((1, 90000))) is not None
          and fs.check_tb(600, 10.0, Axis((1, 60), 2_000_000)) is None)
    check("帧身份 = round(pts_time × 1e6) − S（唯一换算处；取帧层经 Axis.key 减容器的 start_time）",
          frame_key("3.525") == 3_525_000 and frame_key(0.0166667) == 16_667 and frame_key("0") == 0
          and Axis((1, 60), 2_000_000).key("3.525") == 1_525_000 and Axis((1, 60), -21_333).key("0") == 21_333)

    # 预取：保序 + 生产者的异常必须冒出来
    class Fake:
        def __init__(self, items, boom=False):
            self.items, self.boom = items, boom
            self.stopped_early, self.advanced_us, self.closed = False, len(items), False
            self.produced = 0            # 真正被生产者取走了几个

        def describe(self):
            return "fake"

        def __iter__(self):
            for it in self.items:
                self.produced += 1
                yield it
            if self.boom:
                raise RuntimeError("解码炸了")

        def close(self):
            self.closed = True

    want = [(i, i / 60, i) for i in range(50)]
    check("**预取严格保序**（复用判断依赖『上一帧』，乱序就全错）",
          list(fs.PrefetchSource(Fake(list(want)), depth=3)) == want)
    check("深度 1 也能跑完", list(fs.PrefetchSource(Fake(list(want)), 1)) == want)
    check("空来源不挂起", list(fs.PrefetchSource(Fake([]), 4)) == [])

    def boom():
        return list(fs.PrefetchSource(Fake(list(want), boom=True), 4))

    check("**生产者线程的异常要冒出来**（吞了就变成『提前没帧了』，"
          "而那和『正常读到头』在下游看起来一模一样）", raises(boom, RuntimeError))
    check("守卫会响：队列深度 < 1",
          raises(lambda: fs.PrefetchSource(Fake([]), 0), ValueError))
    inner = Fake(list(want))
    p = fs.PrefetchSource(inner, 2)
    check("stopped_early / advanced_us 透传到里层", (p.stopped_early, p.advanced_us) ==
          (inner.stopped_early, inner.advanced_us))
    p.close()
    check("close 传到里层（子进程不能漏）", inner.closed)

    # 中途 break：生产者多半正卡在满队列的 q.put 上。close 要先解开它再关里层，
    # 否则**长任务里会漏一个 ffmpeg 在后台读几个小时的素材**。
    inner2 = Fake(list(want))
    p2 = fs.PrefetchSource(inner2, 2)
    for k, _item in enumerate(p2):
        if k == 3:
            break
    p2.close()
    check("**中途 break 之后 close 不挂起**（生产者卡在满队列上也要能收掉）",
          inner2.closed)
    # 2026-09-10：close 以前只排空队列、**不 join**。生产者线程还活着的时候 `inner.close()` 就下去了
    # （当时的 cv2 解码那条是主线程 `cap.release()` 撞上生产者 `cap.grab()`，可能直接把进程带走）。
    check("**close 之后生产者线程必须已经退干净**（不能和 inner.close 抢同一个解码器）",
          p2._th is not None and not p2._th.is_alive())
    big = [(i, i / 60, i) for i in range(5000)]
    inner3 = Fake(big)
    p3 = fs.PrefetchSource(inner3, 2)
    for k, _item in enumerate(p3):
        if k == 3:
            break
    p3.close()
    check("**中途 break 之后生产者立刻停，不会一路解码到片尾**"
          f"（取了 {inner3.produced}/5000 个）", inner3.produced < 500)
    check("迭代两次不会吐出上一轮的残渣（每次换新队列）",
          list(fs.PrefetchSource(Fake(list(want)), 2)) ==
          list(fs.PrefetchSource(Fake(list(want)), 2)))
    check("结束标记不是 None（None 是合法的『这一帧没解出来』）",
          fs.QUEUE_SENTINEL is not None)


def t_obs_diff_grid() -> None:
    """`obs_diff` 第 1 层判的是**采样格子**，不是"有框的时刻"（2026-09-10 修）。

    来历：`--decoder` 的 A/B 里，f5 两臂采样格子都是 2,400 帧，只因为 ffmpeg 那边
    多两帧**一个框都没检出**，第 1 层就报"⚠ 采样时刻对不上"并宣布
    **下面两层的数没有意义**——而那两层恰恰是这次要看的东西。
    空帧不写观测行，所以"观测行里出现过的 t_us"天生少于采样帧数。
    """
    print("obs_diff 的采样格子判据")
    import obs_diff as od

    full = {"sampled_frames": 2400}
    ts = list(range(0, 2400 * 500_000, 500_000))          # 每 0.5 s 一帧
    same, lines = od.grid_verdict(full, dict(full), ts, ts)
    check("格子相同、时刻也相同 -> 过", same and "**完全相同**" in lines[0])

    # 乙少两帧"有框的时刻"，但采样格子一样 —— **这一层必须过**
    ts_b = ts[:100] + ts[102:]
    same, lines = od.grid_verdict(full, dict(full), ts, ts_b)
    joined = "\n".join(lines)
    check("**空帧不算格子对不上**（这一层要过，否则下面两层被误判成没意义）", same)
    check("空帧数要报出来", "空帧" in joined)
    check("差异归到第 2 层，而不是宣布下面没意义",
          "第 2 层的检测差异" in joined and "没有意义" not in joined)

    # 真正的格子不同：这才该拦
    same, lines = od.grid_verdict(full, {"sampled_frames": 2398}, ts, ts_b)
    check("**采样帧数不同才算格子对不上**", not same)
    check("拦下来时要说下面两层没意义", "没有意义" in "\n".join(lines))

    # 旧产物没有 sampled_frames：退回旧判据，但要明说是退化的
    same, lines = od.grid_verdict({}, {}, ts, ts_b)
    check("旧产物退回比时刻集合", not same)
    check("**退化判据要自报家门**（别让人以为格子真的不同）",
          "退回" in "\n".join(lines) and "也可能只是空帧不同" in "\n".join(lines))


def t_predet_stable() -> None:
    """predet 的提前停止：**区域集合缩水不算稳定**（methodology-audit-4 报告 C8）。"""
    print("predet.stable")
    # 判据抽到了 `dev_tools/predet_stop.py`——`predet_scan` 顶层 import cv2 和
    # paddleocr，共享层的自检够不着它，而**够不着就等于测不了**。
    import predet_stop as ps

    def r(x0, y0, x1, y1):
        return {"rect": [x0, y0, x1, y1]}

    five = [r(0, 0, 10, 10), r(20, 0, 30, 10), r(40, 0, 50, 10),
            r(60, 0, 70, 10), r(80, 0, 90, 10)]
    check("同一批区域判稳定", ps.stable(five, list(five)) is True)
    check("**五个缩成一个不算稳定**", ps.stable(five, [five[0]]) is False)
    check("凭空多出一批也不算稳定",
          ps.stable([five[0]], five) is False)
    check("上一轮为空时不算稳定", ps.stable([], five) is False)


def t_same_frame_dedup() -> None:
    """**同一帧里的两个框不能变成两帧的时间支持**（methodology-audit-4 报告 C4）。

    旧写法：新建 run 之后没把它记进 `used`，于是同一帧后面那个重叠/相似的框
    又匹配上它、`n_obs += 1`——一个时刻被记成两次观测。下游拿 `n_obs` 当时间
    支持度，还用它推代表观测时刻去抠模板，会抠到根本没观测过的帧上。
    """
    print("同帧去重")
    from flowocr.analyze import build_tracks as bt

    o = [{"t_us": 0, "box": [100, 100, 200, 130], "text": "hello", "conf": 0.99},
         {"t_us": 0, "box": [102, 101, 203, 131], "text": "hello", "conf": 0.98}]
    runs = bt.build_runs(o, 500_000, 0.35, 0.55, 1)
    check("同帧的两个重叠框不给同一条 run 记两次观测",
          all(r.n_obs == 1 for r in runs), [r.n_obs for r in runs])
    # 跨帧再次看到**才是**真的时间支持
    o2 = [dict(o[0]), dict(o[0], t_us=500_000)]
    runs2 = bt.build_runs(o2, 500_000, 0.35, 0.55, 1)
    check("跨帧再看到照常累加", len(runs2) == 1 and runs2[0].n_obs == 2,
          [(len(runs2), runs2[0].n_obs)])


def t_frame_grid() -> None:
    """帧身份与选帧（frame-pts 计划，2026-11-23）：身份 = 这一帧自己的 pts（`t_us`），按时间桶取第一帧；数错了谁来喊。

    来历：帧身份曾是 `round(t × 某个帧率)`——按交付顺序数（NVDEC 少交付就整条平移）、按平均帧率（缺口处撞号）、按名义帧率
    （VFR 上帧号稀疏、2 fps 只取到 1 帧）依次被击穿。只要身份还依赖一个帧率，总有素材让它错。
    """
    print("帧身份 / 时间桶")
    import inspect as _insp

    from flowocr.extract import framesource as fs
    from flowocr.extract.framegrid import AuxClock, Axis, Clock, SampleClock

    check("parse_showinfo 按命名实例分流，带上 showinfo 自己的帧计数 n 和整数 pts",
          fs.parse_showinfo("[showinfo@aux @ 0000] n:   3 pts:  3 pts_time:0.3 dur") == ("aux", 3, 3, 0.3)
          and fs.parse_showinfo("[showinfo@main @ 0000] n: 0 pts: 0 pts_time:14843.5 x") == ("main", 0, 0, 14843.5)
          and fs.parse_showinfo("[Parsed_scale_1 @ 0000] w:960") is None)
    # 2026-09-20 晚实测的病：进度行 `frame=… \r` 不换行，下一行 showinfo 粘在它后面
    check("被进度行粘住的 showinfo 行照样认得出（第一版锚行首，丢行 -> 之后整体错开一格）",
          fs.parse_showinfo("frame=   15 fps=0.0 q=-0.0 elapsed=0:00:00.51    \r"
                            "[showinfo@aux @ 0000012e] n: 478 pts: 7 pts_time:7.9667 x") == ("aux", 478, 7, 7.9667))
    check("ffmpeg 命令带 -nostats（从源头关掉进度行）",
          "-nostats" in fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60))))
    check("采样流和辅路都拿 showinfo 的 n 逐帧核对（丢行当场报，不静默错位）",
          "if sn != n:" in _insp.getsource(fs.FfmpegSource) and "if sn != k:" in _insp.getsource(fs.AuxReader))
    _cmd = " ".join(fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)),
                                        aux={"clock": [60, 1, 2, 1], "scale": 0.5, "url": "tcp://x"}))
    check("两路各挂一个命名 showinfo（校验和关掉）",
          "showinfo@main=checksum=0" in _cmd and "showinfo@aux=checksum=0" in _cmd)
    check("碰撞守卫：采样流、辅路、帧环、分片合流都要求键严格递增（同一 pts 出现两次的坏文件当场报）",
          "key <= prev_key" in _insp.getsource(fs.FfmpegSource) and "key <= prev_key" in _insp.getsource(fs.AuxReader)
          and "f.key <= last.key" in (ROOT / "src/flowocr/extract/decode_shards.py").read_text(encoding="utf-8")
          and "key <= self.highest" in (ROOT / "src/flowocr/extract/edge_refine.py").read_text(encoding="utf-8"))
    check("采样流和辅路都核桶号前进（ffmpeg 每格只交第一帧：不前进 = Python 复刻和 ffmpeg 的选帧不一致）",
          "cell <= prev[1]" in _insp.getsource(fs.FfmpegSource) and "(sc, ac) == prev_cells" in _insp.getsource(fs.AuxReader))
    check("开流时核对前几帧 pts × 时间基 = pts_time（不一致报错）",
          "check_tb(pts, t, axis)" in _insp.getsource(fs.FfmpegSource) and fs.TB_CHECK_FRAMES >= 1)
    # 参考帧率：只作"一个源帧多长"的容差，不决定任何帧的身份（取值规则同原来的 id_rate）
    check("ref_rate：名义帧率合理就用它（f3：60 vs 平均 59.978）", fs.ref_rate(60.0, 59.978) == 60.0)
    check("ref_rate：合成缺口视频（名义 10 / 平均 8.83）", fs.ref_rate(10.0, 53 / 6) == 10.0)
    check("ref_rate：名义帧率比平均高出一倍以上（片段 4：47.952 对 23.907；把时间基当帧率报的）就用平均",
          fs.ref_rate(47.952, 23.907) == 23.907 and fs.ref_rate(90000.0, 59.94) == 59.94)
    check("ref_rate：探不到名义帧率时退回平均；探不到平均时用名义",
          fs.ref_rate(None, 29.97) == 29.97 and fs.ref_rate(60.0, None) == 60.0)
    from flowocr.artifacts import textdir as _td
    check("竖排读法：转过去读出两个字以上、有假名汉字、分数更高才取（「行って！」对「行」）",
          _td.prefer_rotated(("行", 0.984), ("行って！", 0.939)) and not _td.prefer_rotated(("8", 0.9), ("do", 0.95)))
    check("竖排读法：中点、长音不算中日韩字（竖装饰线转过去读成「ーー」「・ー」不取）",
          not _td.prefer_rotated(("", 0.0), ("ーー", 0.9)) and not _td.prefer_rotated(("", 0.0), ("・ー", 0.9))
          and _td.prefer_rotated(("", 0.0), ("ラー", 0.9)))
    _ro3 = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    check("run_ocr2：_meta 记 frame_key = t_us、nominal_fps、sample_clock、aux_clock、cell_tol_us；不再记 sample_grid / stride / aux_grid / seek_rev / decoder",
          '"frame_key": "t_us"' in _ro3 and '"nominal_fps"' in _ro3 and '"sample_clock": vp.clock.as_list()' in _ro3
          and '"aux_clock": aux_clock.as_list()' in _ro3 and '"cell_tol_us": DELTA_US' in _ro3
          and not any(k in _ro3 for k in ('"sample_grid"', '"stride"', '"aux_grid"', '"seek_rev"', '"decoder":')))
    check("obs 行没有 `frame` 字段（两处写 obs 的地方：run_ocr2 主路 + reuse_v2 延迟落盘）",
          '"frame":' not in _ro3 and '"frame":' not in (ROOT / "src/flowocr/extract/reuse_v2.py").read_text(encoding="utf-8"))
    from flowocr.extract import framegrid as _fg
    check("δ = 1000.5 µs：表达式里的字面和 meta 里记的是同一个数", _fg.DELTA == "0.0010005" and _fg.DELTA_US == 1000.5)
    # 硬解核对（frame-pts 计划第 6 节）：被吞的帧会由同一桶的下一帧顶上，"偏离"查不出来 -> 问源文件
    c2, TB = SampleClock(2), Axis((1, 60))
    w = window2(0, 8)
    _pk = list(range(0, 480))
    check("eaten：跳过的桶（①）里源有包 -> 吞帧；比交出的帧更早、同桶的包（②）-> 吞帧；上一帧那个桶里的不算",
          fs.eaten(_pk, c2, TB, after_pts=30, before_pts=90, after_cell=1, window=w) == list(range(60, 90))
          and fs.eaten(_pk, c2, TB, after_pts=30, before_pts=61, after_cell=1, window=w) == [60]
          and fs.eaten(_pk, c2, TB, after_pts=30, before_pts=60, after_cell=1, window=w) == [])
    check("eaten：窗口起点之前（after_cell = a − 1）、窗口外的不算；探不出来原样返回 None",
          fs.eaten(_pk, c2, TB, after_pts=None, before_pts=30, after_cell=-1, window=window2(0, 1)) == list(range(0, 30))
          and fs.eaten([500], c2, TB, after_pts=None, before_pts=None, after_cell=-1, window=w) == []
          and fs.eaten(None, c2, TB, after_pts=1, before_pts=2, after_cell=0) is None)
    check("FfmpegSource 的硬解核对：① 隔了空桶、② 晚过 1.5 个参考帧间隔才问源；块的第一帧不在这里核（合流那边核）",
          "cell <= after_cell + 1 and not late" in _insp.getsource(fs.FfmpegSource._check_hw)
          and "1.5 / max(self.stream.ref_fps" in _insp.getsource(fs.FfmpegSource._check_hw)
          and "self.block[0] is not None" in _insp.getsource(fs.FfmpegSource._check_hw))
    check("硬解试解：不管有没有前摇，都比硬解和软解交出的 pts 列表；有前摇的再比像素",
          "if a != b_:" in _insp.getsource(fs.hwaccel_blocker) and "if preroll:" in _insp.getsource(fs.hwaccel_blocker))
    # 复审第三轮 P2：重试由外层进程监督，第一趟退出之后才起第二趟
    # 2026-09-22 监督者搬进 extract/supervisor.py（console script `flowocr-ocr` 要不 import run_ocr2 就能起它）
    _sv = (ROOT / "src/flowocr/extract/supervisor.py").read_text(encoding="utf-8")
    check("监督者在 import 推理库之前就分出去（它自己不占显存）",
          _ro3.index("raise SystemExit(supervisor.supervise())") < _ro3.index("import cv2")
          and not __import__("re").search(r"^\s*(import|from) (cv2|paddle\w*|onnxruntime|numpy)\b", _sv, __import__("re").M))
    check("worker 不再在 except 里同步起子进程（第一版那样两套推理资源同时在卡上）",
          "subprocess.call([sys.executable, *sys.argv" not in _ro3 and "return EXIT_HW_MISMATCH" in _ro3)
    _ro3 = _sv                                 # 下面几条看的都是监督者的代码
    check("每趟结束都终止整个 Job 并等它清零、再关句柄（复审第四轮：原来要等监督者退出才触发）",
          "TerminateJobObject" in _ro3 and "ActiveProcesses" in _ro3 and "CloseHandle" in _ro3)
    check("清不空就不起第二趟（宁可失败，不同时占两套卡）", "if not clean:" in _ro3)
    check("Job 不可用时有进程树兜底（psutil，按 create_time 防 pid 复用）",
          "_track_tree(" in _ro3 and "_drain_tree(" in _ro3 and "create_time" in _ro3)
    # 兜底收尾按 ppid 求闭包（worker 退出前一瞬间起的子进程，轮询记不到）——**行为上核**：子进程起一个孙进程就退，
    # 轮询记录留空，`_drain_tree` 必须顺着 ppid 找到孙进程并杀掉。2026-09-23 起 ppid 全表一次拿（冷扫 1.07 s -> 0.01 s），
    # 原来那条字面匹配 `info["ppid"] in roots` 跟着实现走了，换成这个
    try:
        import psutil as _ps
    except ImportError:
        _ps = None
    if _ps is None:
        print("  （跳过 ppid 闭包的行为核对：这个解释器没有 psutil）")
    elif sys.platform.startswith("linux"):
        # Linux 上孤儿被收养、ppid 指不回这棵树：监督者设成 subreaper，孤儿归到它名下（2026-10-17 WSL 上的 Linux 试跑后补）。
        # subreaper 是整个进程的属性，放进子解释器里核，不改守卫进程自己。顺带核 worker 随监督者死（PR_SET_PDEATHSIG）
        _code = (
            "import os, signal, subprocess, sys, time\n"
            "import psutil\n"
            "from flowocr.extract import supervisor as S\n"
            "t0 = time.time()\n"
            "sub = S._become_subreaper()\n"
            "pp = subprocess.Popen([sys.executable, '-c', \"import subprocess, sys; q = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(30)']); print(q.pid, flush=True)\"], stdout=subprocess.PIPE, text=True)\n"
            "gc = int(pp.stdout.readline()); pp.wait()\n"
            "clean = S._drain_tree({}, pp.pid, t0)\n"
            "sup = subprocess.Popen([sys.executable, '-c', \"import subprocess, sys, time; from flowocr.extract import supervisor as S; "
            "w = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], preexec_fn=S._die_with_parent()); "
            "print(w.pid, flush=True); time.sleep(30)\"], stdout=subprocess.PIPE, text=True)\n"
            "w = int(sup.stdout.readline()); sup.send_signal(signal.SIGKILL); sup.wait()\n"
            "gone = psutil.wait_procs([psutil.Process(w)], timeout=5)[1] == []\n"
            "print(sub, clean, psutil.pid_exists(gc), gone)\n")
        _r = subprocess.run([sys.executable, "-c", _code], capture_output=True, text=True, timeout=60)
        check("Linux：监督者是 subreaper，父进程已退、轮询没记到的孙进程也找得到、杀得掉；监督者被强杀时 worker 跟着死",
              _r.stdout.split() == ["True", "True", "False", "True"], (_r.stdout, _r.stderr[-500:]))
    elif sys.platform == "darwin":
        # macOS 上孤儿归 launchd（2026-12-15，mac-accel M1 的 hw_retry_check 跑出来的）：按这一趟的环境标记认。
        # 子进程带着标记起一个孙进程就退（孙进程被 launchd 收养、轮询没记到），`_drain_tree` 要认出它、杀掉；
        # 标记不对的孤儿（别的一趟 / 别的程序）不许碰
        import os as _os
        import time

        from flowocr.extract import supervisor as _sup
        _spawn = ("import subprocess, sys; q = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']);"
                  " print(q.pid, flush=True)")
        _t0 = time.time()
        _mine = subprocess.Popen([sys.executable, "-c", _spawn], stdout=subprocess.PIPE, text=True,
                                 env=dict(_os.environ, **{_sup.TRIP_ENV: "trip-a"}))
        _other = subprocess.Popen([sys.executable, "-c", _spawn], stdout=subprocess.PIPE, text=True,
                                  env=dict(_os.environ, **{_sup.TRIP_ENV: "trip-b"}))
        _gc, _go = int(_mine.stdout.readline()), int(_other.stdout.readline())
        _mine.wait()
        _other.wait()
        _orphaned = all(_ps.Process(x).ppid() == 1 for x in (_gc, _go))
        _clean = _sup._drain_tree({}, _mine.pid, _t0, trip="trip-a")
        _left = _ps.pid_exists(_go)
        _ps.Process(_go).kill()
        check("macOS：父进程已退、被 launchd 收养的孙进程按这一趟的环境标记找得到、杀得掉；别的标记的孤儿不碰",
              _orphaned and _clean and not _ps.pid_exists(_gc) and _left, (_orphaned, _clean, _gc, _left))
    elif sys.platform != "win32":
        print("  （跳过 ppid 闭包的行为核对：Job Object 只有 Windows 有，subreaper 只有 Linux 有，环境标记只在 macOS 上用）")
    else:
        import time

        from flowocr.extract import supervisor as _sup
        _t0 = time.time()
        # 用**基础解释器**起：venv 的 `Scripts\python.exe` 是启动器，会在中间多一层"真 python"，它退了之后 ppid 就接不上了——
        # 这正是"轮询没记到"的情形，生产上靠轮询记下那一层（worker 活得远比 0.5 s 久）。拿 venv 解释器跑守卫时这一条原来必挂
        _py = getattr(sys, "_base_executable", "") or sys.executable
        _pp = subprocess.Popen([_py, "-c",
                                "import subprocess, sys; q = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']);"
                                " print(q.pid, flush=True)"], stdout=subprocess.PIPE, text=True)
        _gc = int(_pp.stdout.readline())
        _pp.wait()
        _clean = _sup._drain_tree({}, _pp.pid, _t0)
        check("兜底收尾按 ppid 求闭包：父进程已退、轮询没记到的孙进程也找得到、杀得掉",
              _clean and not _ps.pid_exists(_gc), (_clean, _gc))
    check("Job 在也按进程树收尾（venv 启动器会让孙进程静默逃出 Job，契约测试跑出来的）",
          "clean = _drain_tree(seen, p.pid, t_start, trip=trip) and clean_job" in _ro3)
    check("监督者用 Job Object 绑住 worker（被杀时连 ffmpeg / ORT 服务一起收；不用 stdin 看门狗——Windows 上会死锁）",
          "_kill_on_close_job()" in _ro3 and "AssignProcessToJobObject" in _ro3
          and "sys.stdin.buffer.read()" not in _ro3)
    check("probe_interval：起点 ≤ 0 时从头读（首包 pts 为负的文件上 `0%1` 一个包都读不出来）；不设终点读到文件尾",
          fs.probe_interval(-1.0, 1.0) == "%1.000000" and fs.probe_interval(0.0, 1.0) == "%1.000000"
          and fs.probe_interval(58.0, 61.0) == "58.000000%61.000000" and fs.probe_interval(58.0, None) == "58.000000%")
    _pi = fs.PacketIndex("不存在的文件.mp4", Axis((1, 60)))
    check("PacketIndex：探不出来返回 None（不许读成「源里没有」= 合法缺口）", _pi.between(1.0, 2.0) is None)
    _ro2 = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    _sv2 = (ROOT / "src/flowocr/extract/supervisor.py").read_text(encoding="utf-8")
    check("硬解中途交付不对：worker 退出码 75，外层监督者等它退出后再起软解那一趟",
          "except framesource.HwaccelMismatch" in _ro2 and '"--hwaccel", ""' in _sv2
          and "rc == EXIT_HW_MISMATCH" in _sv2 and "raise SystemExit(worker_main())" in _ro2)
    check("HwaccelMismatch 是 RuntimeError（hwaccel_blocker 的 except 接得住，开头试解才退得回软解）",
          issubclass(fs.HwaccelMismatch, RuntimeError))
    # 辅助流跟着硬解一起走（2026-09-20）：辅路在显存里缩完再下传，不再拒绝这个组合
    _aux = {"clock": [60, 1, 2, 1], "scale": 0.5, "url": "tcp://x", "w": 960, "h": 540}
    hw_aux = " ".join(fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)), hwaccel="cuda", aux=_aux))
    check("硬解的辅路在 GPU 上缩（scale_cuda），不是 CPU 的 scale",
          "scale_cuda=960:540" in hw_aux and "scale=trunc" not in hw_aux)
    check("硬解的辅路缩完才 hwdownload（过 PCIe 的是 540p 不是 1080p）",
          hw_aux.index("scale_cuda=960:540") < hw_aux.index("hwdownload,format=nv12,format=gray"))
    sw_aux = " ".join(fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)), aux=_aux))
    check("软解那条还是 CPU 的 scale（没被带跑）",
          "scale=trunc" in sw_aux and "scale_cuda" not in sw_aux)
    from flowocr.extract import ocr_args as _oa
    from flowocr import hwdecode as _hd
    check("`--hwaccel` 不再自动关掉两遍合一遍",
          _oa.config_of(["v.mp4", "--out", "x.jsonl", "--hwaccel", _hd.platform_default()]).get("refine_fused") is True)
    # 2026-09-20 owner 定翻默认：**理由是 CPU 不是墙钟**（319 -> 189 CPU 秒 = −41%，墙钟只 −4%）；
    # 2026-12-15 默认写成 auto、按平台解析（各平台的分支用假平台测，见 t_hwaccel_platform）
    _base = ["v.mp4", "--out", "x.jsonl"]
    check("`--hwaccel` 默认按这台机器的平台解析（Apple silicon 上 videotoolbox，其余 cuda）",
          _oa.config_of(_base).get("hwaccel") == _hd.platform_default(), _oa.config_of(_base).get("hwaccel"))
    # ⚠ 当天放进 SCHEDULING、又拿出来了（Codex 复审 P2 #3）：等价只在 nv12 采样帧上证过，
    # bgr24 下像素本来就不同、辅路缩放器不同时 `edge` 也没逐条比过
    check("`--hwaccel` 不在 SCHEDULING：软硬解的 obs 互相不复用",
          "hwaccel" not in _oa.SCHEDULING
          and _oa.config_differs(_oa.config_of(_base + ["--hwaccel", ""]), _oa.config_of(_base)) == ["hwaccel"])
    check("bgr24 下切软硬解同样不复用（复审的反例）",
          _oa.config_differs(_oa.config_of(_base + ["--pipe-pix", "bgr24", "--hwaccel", ""]),
                             _oa.config_of(_base + ["--pipe-pix", "bgr24"])) == ["hwaccel"])
    check("但软解臂仍分得开（arm_check 拦得住）",
          not _oa.same_arm(_base, _base + ["--hwaccel", ""]))
    # 并行拼 `_meta` 从父进程那份起步，而父进程不做试解——子进程的生效值和格子核对不能丢
    from flowocr.extract import ocr_parallel as _op
    _ms = [{"hwaccel_effective": "", "cells_skipped": 1, "cell_first": 0, "cell_last": 1}, {"hwaccel_effective": "cuda", "cell_first": 2, "cell_last": 3},
           {"hwaccel_effective": "cuda", "cells_skipped": 2, "cell_first": 4, "cell_last": 5}]
    for _x in _ms:
        _x.update(advanced_us=10, requested_us=10, complete=True, start_sec=0, end_sec=1)
    _m = _op.merge_metas(_ms, {}, wall=1.0, cuts_sec=[0.3, 0.6])
    check("并行拼接：各段硬解生效值不一致时如实写 mixed", _m.get("hwaccel_effective") == "mixed:soft,cuda,cuda",
          _m.get("hwaccel_effective"))
    check("并行拼接：cells_skipped 各段相加", _m.get("cells_skipped") == 3, _m.get("cells_skipped"))
    # 开不了的素材要**退回去**，不是整段跑不了（同 `--workers` 的老规矩）
    check("有试解这道预检", callable(getattr(fs, "hwaccel_blocker", None)))
    _ro = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    check("run_ocr2 真的接了预检（2026-09-23 起在后台和建模型并行跑、建取帧层之前取结论）+ 记生效值",
          "framesource.hwaccel_blocker" in _ro and "hw_probe.result()" in _ro and 'meta["hwaccel_effective"]' in _ro)

    check("预取包在外面时 cells_skipped / cell_first / cell_last 透得出来",
          fs.PrefetchSource.cells_skipped.fget(type("X", (), {"inner": type("Y", (), {"cells_skipped": 4})()})()) == 4
          and fs.PrefetchSource.cell_last.fget(type("X", (), {"inner": type("Y", (), {"cell_last": 9})()})()) == 9)
    # 广播解码的 hub 拿各组经连接 pickle 过来的取帧参数互相比（`decode_proc` 的 `same`）：两份独立反序列化的配置要相等，
    # 否则 2 组以上必然判"取帧参数不一致"（Window 曾只按身份比）
    import pickle as _pk
    _kw = {"stream": fake_stream(duration=10.0), "window": window2(0, 20), "width": 4, "height": 4, "pix": "nv12", "hwaccel": None}
    _aux = {"clock": AuxClock.for_video(60, 60.0, SampleClock(2)), "scale": (32, 18)}
    check("广播解码：两组 pickle 往返的 source_kw / 辅助桶相等，窗口不同就不等",
          _pk.loads(_pk.dumps(_kw)) == _pk.loads(_pk.dumps(_kw)) and _pk.loads(_pk.dumps(_aux)) == _pk.loads(_pk.dumps(_aux))
          and _pk.loads(_pk.dumps(_kw)) != dict(_kw, window=window2(0, 21)))


def t_hwaccel_platform() -> None:
    """`--hwaccel auto` 按平台解析、各平台的 ffmpeg 写法（mac-accel 计划 D4 / M1）。平台用假的 `platform.system` / `machine` 换，
    所以这台机器是什么都测得到每个分支：Windows / Linux 上 config 照旧是 `cuda`（现成 obs 照旧复用）、Apple silicon 上是 `videotoolbox`、
    Apple silicon 上显式给 `cuda` 在解析参数时报错。"""
    print("--hwaccel 按平台")
    import contextlib
    from unittest import mock

    from flowocr import hwdecode as hd
    from flowocr.extract import framesource as fs
    from flowocr.extract import ocr_args as oa
    from flowocr.extract.framegrid import Axis
    from flowocr.typeset import platecolor as PC

    on = on_platform

    base = ["v.mp4", "--out", "x.jsonl"]
    for system, machine, want in (("Windows", "AMD64", "cuda"), ("Linux", "x86_64", "cuda"), ("Linux", "aarch64", "cuda"),
                                  ("Darwin", "x86_64", "cuda"), ("Darwin", "arm64", "videotoolbox")):
        with on(system, machine):
            cfg = oa.config_of(base)
            auto = oa.config_of(base + ["--hwaccel", "auto"])
            explicit = oa.config_of(base + ["--hwaccel", want])
            check(f"{system}/{machine}：默认 = auto，config 记解析后的 {want}（不记 auto）",
                  cfg.get("hwaccel") == auto.get("hwaccel") == want, (cfg.get("hwaccel"), auto.get("hwaccel")))
            check(f"{system}/{machine}：auto 和显式 {want} 是同一组生效参数（复用判据、arm_check 都认）",
                  oa.config_differs(auto, explicit) == [] and oa.config_differs(cfg, explicit) == []
                  and oa.same_arm(base, base + ["--hwaccel", want]) and oa.same_arm(base + ["--hwaccel", "auto"], base))
            check(f"{system}/{machine}：软解照旧不进 config、和硬解互不复用",
                  "hwaccel" not in oa.config_of(base + ["--hwaccel", ""])
                  and oa.config_differs(oa.config_of(base + ["--hwaccel", ""]), cfg) == ["hwaccel"])
            check(f"{system}/{machine}：resolve 幂等（run_ocr2 和 config_of 各过一道）",
                  oa.resolve(oa.parse_args(base)).hwaccel == want)
    with on("Windows", "AMD64"):
        # 加 auto 之前的 Windows obs：config 里记的是 cuda（当时的默认）——现在的默认要对得上它
        old = dict(oa.config_of(base), hwaccel="cuda")
        check("Windows：加 auto 之前的默认产物（config 记 cuda）对现在的默认不算配置不同（不重建）",
              oa.config_differs(old, oa.config_of(base)) == [])
    with on("Darwin", "arm64"):
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            bad = raises(lambda: oa.parse_args(base + ["--hwaccel", "cuda"]), SystemExit)
        check("Apple silicon 上 `--hwaccel cuda` 在解析参数时报错退出（config_of 也一样，复用判据那步就炸）",
              bad and raises(lambda: oa.config_of(base + ["--hwaccel", "cuda"]), SystemExit))
    with mock.patch.object(hd.platform, "system", lambda: "Darwin"), mock.patch.object(hd.platform, "machine", lambda: "arm64"):
        check("hwdecode.resolve：auto -> 平台值；空串原样；不认识的值报错", hd.resolve("auto") == "videotoolbox"
              and hd.resolve("") == "" and hd.resolve("videotoolbox") == "videotoolbox" and raises(lambda: hd.resolve("qsv"), ValueError))
    check("argparse 只认 auto / 空串 / cuda / videotoolbox，默认 auto",
          oa.build_parser().parse_args(base).hwaccel == "auto" and set(hd.CHOICES) == {"auto", "", "cuda", "videotoolbox"})

    # build_ffmpeg_cmd 的 videotoolbox 分支：解码面格式另有名字；主路下载成 nv12；辅路解码面上缩（scale_vt）
    TB = Axis((1, 60))
    aux = {"clock": [60, 1, 2, 1], "scale": 0.5, "url": "tcp://x", "w": 960, "h": 540}
    vt = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hwaccel="videotoolbox")
    vs = " ".join(vt)
    check("videotoolbox 主路：-hwaccel videotoolbox -hwaccel_output_format videotoolbox_vld（在 -i 之前），select 之后 hwdownload,format=nv12",
          vt[vt.index("-hwaccel") + 1] == "videotoolbox" and vt[vt.index("-hwaccel_output_format") + 1] == "videotoolbox_vld"
          and vt.index("-hwaccel") < vt.index("-i") and vs.index("select=") < vs.index("hwdownload,format=nv12"), vs)
    cu = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hwaccel="cuda")
    check("cuda 主路的命令和加 videotoolbox 之前逐字相同（-hwaccel cuda -hwaccel_output_format cuda）",
          cu[cu.index("-hwaccel"):cu.index("-hwaccel") + 4] == ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
          and [x.replace("videotoolbox_vld", "cuda").replace("videotoolbox", "cuda") for x in vt] == cu)
    va = " ".join(fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hwaccel="videotoolbox", aux=aux))
    check("videotoolbox 辅路：scale_vt=宽:高 在 hwdownload 之前，不出现 scale_cuda / CPU 的 scale",
          "scale_vt=960:540" in va and va.index("scale_vt=960:540") < va.index("hwdownload,format=nv12,format=gray")
          and "scale_cuda" not in va and "scale=trunc" not in va, va)
    check("videotoolbox 辅路同样要调用方给宽高（scale_vt 也不吃表达式）",
          raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hwaccel="videotoolbox",
                                             aux={k: v for k, v in aux.items() if k not in ("w", "h")}), ValueError))
    vth = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hwaccel="videotoolbox", hw_threads=4)
    check("hw_threads 照旧只配硬解：videotoolbox 给了就写 -threads:v，不给不写；软解给了报错",
          vth[vth.index("-threads:v") + 1] == "4" and "-threads:v" not in vt
          and raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB, hw_threads=4), ValueError))
    check("build_ffmpeg_cmd 不认 auto（要先解析）", raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=TB,
                                                                                    hwaccel="auto"), ValueError))

    # 阶段 4 底板取色：只用 NVDEC，Apple silicon 上只走软解（owner 2026-12-15：VideoToolbox 单会话慢，墙钟慢 1.6–4.3 倍）
    check("platecolor.HWACCEL：Apple silicon 上是空串（只走软解），其余是 cuda",
          PC.HWACCEL == ("" if hd.apple_silicon() else "cuda"), PC.HWACCEL)
    with mock.patch.object(PC, "HWACCEL", ""):
        check("platecolor：HWACCEL 是空串时不试解、直接判开不了", PC.hw_works("不存在.mp4", 0.0, 640, 360) is False)
    with mock.patch.object(PC, "origin", lambda v: 0.0), mock.patch.object(PC, "HWACCEL", "cuda"):
        c = PC.decode_cmd("a.mp4", 1.0, 1.0, 3.0, 640, 360, True)
        check("platecolor 硬解（cuda）：-hwaccel cuda -hwaccel_output_format cuda；scale_cuda 后 hwdownload,format=nv12,format=yuv420p",
              c[c.index("-hwaccel") + 1] == "cuda" and c[c.index("-hwaccel_output_format") + 1] == "cuda"
              and c[c.index("-vf") + 1].endswith(",fps=5,scale_cuda=640:360,hwdownload,format=nv12,format=yuv420p,showinfo"), " ".join(c))
        sw = " ".join(PC.decode_cmd("a.mp4", 1.0, 1.0, 3.0, 640, 360, False))
        check("platecolor 软解：不提硬解，CPU 的 scale", "hwaccel" not in sw and "hwdownload" not in sw and "scale=640:360" in sw, sw)
    got = {}
    for apple in (True, False):
        with mock.patch.object(PC.subprocess, "Popen") as po, mock.patch.object(PC, "decode_cmd", lambda *a: ["ffmpeg"]), \
                mock.patch.object(PC.priority, "child_kwargs", lambda: {"marker": 1}), mock.patch.object(PC.hwdecode, "apple_silicon", lambda: apple):
            for hw in (False, True):              # 替身的 stdout / stderr 读出来是空的：读线程立刻收尾
                PC._Decode("a.mp4", 0.0, 0.0, 1.0, 64, 36, hw, True).close()
            got[apple] = ["marker" in c.kwargs for c in po.call_args_list]
    check("platecolor：Apple silicon 上软解的 ffmpeg 降优先级（priority.child_kwargs）、硬解的不降；别的平台都不降（Windows 照旧）",
          got == {True: [True, False], False: [False, False]}, got)

def t_hw_probe_verdict() -> None:
    """硬解试解的结论（2026-12-09，硬解建不起解码器那条后续）：两路都要正常结束才比 pts；NVDEC 解码面超限只减线程重试一次。
    用替身顶掉 `FfmpegSource`，不起 ffmpeg、不碰 GPU。"""
    print("硬解试解的结论")
    from flowocr.extract import framesource as fs
    from flowocr.extract import ocr_parallel as _op
    from flowocr.extract.framegrid import Axis

    # ffmpeg 8.0 在 z-shuigong 切片上的原话（地址每次不同）
    _lines = ["[h264 @ 000001a66d54c580] decoder->cvdl->cuvidCreateDecoder(&decoder->decoder, params) failed -> "
              "CUDA_ERROR_INVALID_VALUE: invalid argument",
              "[h264 @ 000001a66d54c580] Using more than 32 (33) decode surfaces might cause nvdec to fail.",
              "[h264 @ 000001a66d54c580] Try lowering the amount of threads. Using 16 right now.",
              "[h264 @ 000001a66d54c580] Failed setup for format cuda: hwaccel initialisation returned error."]
    _s = fs.FfmpegSource.__new__(fs.FfmpegSource)
    _s.stderr_tail, _s.first_error, _s.surfaces = [], "", None
    # 输入头和缩进的元数据行里碰巧有 error 之类的字（路径、标题），不能抢先占住首个错误
    _head = ["Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'C:/clips/error-cases/a.mp4':", "  Metadata:",
             "    title           : Invalid Ending"]
    for _ln in _head + _lines + [f"收尾的连锁报错 {i}" for i in range(10)]:
        _s._note_stderr(_ln)
    check("stderr：首个错误行留下（去掉每次不同的地址、有长度上限），面数和线程数拆出来；最后 8 行照旧只留 8 行",
          _s.first_error.startswith("[h264] decoder->cvdl->cuvidCreateDecoder") and _s.surfaces == (33, 16)
          and len(_s.stderr_tail) == 8 and len(_s.first_error) <= fs.FIRST_ERROR_MAX, (_s.first_error, _s.surfaces))
    check("超限重试的线程数：减掉超出的张数正好卡在上限（33 张 / 16 线程 -> 15）；没超、减完不到 1、没报面数都不重试",
          fs.surface_retry_threads(33, 16) == 15 and fs.surface_retry_threads(40, 16) == 8
          and fs.surface_retry_threads(32, 16) is None and fs.surface_retry_threads(48, 16) is None
          and fs.surface_retry_threads(None, None) is None and fs.surface_retry_threads(33, None) is None)
    _hw = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)), hwaccel="cuda", hw_threads=15)
    check("重试选中的线程数是输入端选项（`-threads:v N` 在 `-i` 前）；不给就一个字都不写（健康素材的命令不变）",
          _hw[_hw.index("-threads:v") + 1] == "15" and _hw.index("-threads:v") < _hw.index("-i")
          and "-threads:v" not in fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)), hwaccel="cuda"))
    check("hw_threads 只配硬解",
          raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)), hw_threads=8), ValueError))

    class Fake:
        """按 `(hwaccel, hw_threads)` 查剧本：交哪些 pts、是否正常结束、报没报解码面超限。"""
        script: dict = {}
        calls: list = []

        def __init__(self, video, *, hwaccel=None, hw_threads=None, **_kw) -> None:
            Fake.calls.append((hwaccel, hw_threads))
            keys, ok, surf = Fake.script[(hwaccel, hw_threads)]
            self._keys, self.stopped_early, self.surfaces = keys, not ok, surf
            self.exit_code, self.first_error, self.preroll_ticks = (0 if ok else 4294967256), ("" if ok else "x failed"), 0

        def __iter__(self):
            for k in self._keys:
                yield fs.Frame(k, k / 1e6, None, 0, 0)

        def close(self) -> None:
            pass

    def verdict(script: dict) -> fs.HwVerdict:
        Fake.script, Fake.calls = script, []
        real, fs.FfmpegSource = fs.FfmpegSource, Fake
        try:
            return fs.hwaccel_blocker("v.mp4", stream=fake_stream(duration=10.0), window=window2(0, 20), width=4, height=4,
                                      hwaccel="cuda")
        finally:
            fs.FfmpegSource = real

    ok4 = ([0, 500_000, 1_000_000, 1_500_000], True, None)
    v = verdict({("cuda", None): ([], False, None), (None, None): ([], False, None)})
    check("① 两路都异常退出、都交 0 帧（pts 列表碰巧相同）：不放行", bool(v.blocked) and v.threads is None, v)
    v = verdict({("cuda", None): ([], False, None), (None, None): ok4})
    check("硬解异常退出、没报解码面超限：不重试，原因带退出码（有符号）和首个错误",
          "退出码 -40" in v.blocked and "x failed" in v.blocked and Fake.calls == [("cuda", None)], (v, Fake.calls))
    v = verdict({("cuda", None): ok4, (None, None): ([0, 500_000], False, None)})
    check("软解试解没正常结束：没有对照，不放行硬解", "软解试解没正常结束" in v.blocked, v)
    v = verdict({("cuda", None): ([], False, (33, 16)), ("cuda", 15): ok4, (None, None): ok4})
    check("② 解码面超限：减到 15 线程重试一次，过了就用它、第一次的原因记下来",
          not v.blocked and v.threads == 15 and "33 张解码面" in v.retry
          and Fake.calls == [("cuda", None), ("cuda", 15), (None, None)], (v, Fake.calls))
    v = verdict({("cuda", None): ([], False, (33, 16)), ("cuda", 15): ([], False, (33, 16)), (None, None): ok4})
    check("② 重试也没过：只重试一次，整段改软解、原因里两次都有",
          "重试" in v.blocked and v.threads is None and Fake.calls == [("cuda", None), ("cuda", 15)], (v, Fake.calls))
    v = verdict({("cuda", None): ([], False, (33, 16)), ("cuda", 15): (ok4[0][:3], True, None), (None, None): ok4})
    check("② 重试跑通了但 pts 和软解对不上：照样不放行", "对不上" in v.blocked and "重试之后" in v.blocked, v)
    check("健康素材：一次硬解、一次软解，结论是什么都不改", verdict({("cuda", None): ok4, (None, None): ok4}) == fs.HwVerdict()
          and Fake.calls == [("cuda", None), (None, None)])

    _ro = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    _ds = (ROOT / "src/flowocr/extract/decode_shards.py").read_text(encoding="utf-8")
    _dp = (ROOT / "src/flowocr/extract/decode_proc.py").read_text(encoding="utf-8")
    check("选中的线程数传给一路解码、分片和广播解码（同一份 source_kw）；分片只给硬解那几路",
          "hw_threads=args.hw_threads" in _ro and 'hw_threads=kw["hw_threads"]' in _dp
          and 'hw_threads=self.hw_threads if kind == "hw" else None' in _ds)
    check("试解回退记 `_meta.hwaccel_blocked`、超限重试记 `_meta.hwaccel_retry`",
          'meta["hwaccel_blocked"] = v.blocked' in _ro and 'meta["hwaccel_retry"]' in _ro)
    _ms = [{"hwaccel_blocked": "甲"}, {}, {"hwaccel_retry": {"threads": 15, "why": "乙"}}]
    for _x in _ms:
        _x.update(advanced_us=10, requested_us=10, complete=True, start_sec=0, end_sec=1, cell_first=0, cell_last=1)
    _m = _op.merge_metas(_ms, {}, wall=1.0, cuts_sec=[0.3, 0.6])
    _same = [dict(x, hwaccel_retry={"threads": 15, "why": "乙"}) for x in _ms[1:]]
    check("`--workers` 拼接：试解回退 / 超限重试按段列（没有的段记 None），各段都一样时记一份，都没有就不写",
          _m.get("hwaccel_blocked") == ["甲", None, None] and _m.get("hwaccel_retry") == [None, None, {"threads": 15, "why": "乙"}]
          and _op.merge_metas(_same, {}, wall=1.0, cuts_sec=[0.3]).get("hwaccel_retry") == {"threads": 15, "why": "乙"}
          and "hwaccel_fallback" not in _m, (_m.get("hwaccel_blocked"), _m.get("hwaccel_retry")))


def t_select_contracts() -> None:
    """**要 ffmpeg 的选帧契约**（frame-pts 计划的契约测试）：合成小视频在这里现造（64×48、几十帧，整组几秒）。

    * 桶号的 Python 复刻和 ffmpeg `select` 选出同一批（采样流 + 辅助流）：毫秒时间基的 VFR（正好早 1 ms 的帧离桶边界 0.5 µs；
      容器 start_time = 2 s）；1/10⁷ 时间基、帧正好落在桶边界 T_k − δ 上（旁边 ±1 µs 各一帧）。
    * 容器 start_time ≠ 0：整片 / `--start` 窗口 / 两段拼交出同一批 t_us，t_us 从 0 起。
    * 开放 GOP（x264 `open-gop`、B 帧）：前导帧（pts < kf、解码序在 kf 之后）在 kf 那一块里不被选中；按块的范围直接跑 select（不 seek）时
      它们仍算"上一帧"（被范围挡掉的帧照样参与换桶判断）；按这些 kf 切块的分片合流和整片同一批。"""
    print("选帧契约（ffmpeg）：桶号对 select、容器 start_time、开放 GOP")
    import re

    from flowocr.extract import decode_shards as dsh
    from flowocr.extract import framesource as fs
    from flowocr.extract.framegrid import AuxClock, SampleClock, Window

    def make(out: Path, pts: list[int], den: int, *extra: str) -> None:
        """时间基 1/den 上给定 pts 的小视频（libx264、B 帧、12 帧一个 GOP）。"""
        terms = "+".join(rf"eq(N\,{i})*{p}" for i, p in enumerate(pts))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=64x48:rate=120",
                        "-frames:v", str(len(pts)), "-vf", f"settb=1/{den},setpts={terms}", "-fps_mode", "passthrough",
                        "-enc_time_base", f"1/{den}", "-c:v", "libx264", "-g", "12", "-bf", "2", "-pix_fmt", "yuv420p",
                        *extra, str(out)], check=True)

    def decoded(video: Path, axis) -> list[tuple[int, int]]:
        """整片解一遍、不选帧：交付顺序（= 显示顺序）里每一帧的 (整数 pts, t_us)。t_us 拿 showinfo 打的串经 `Axis.key` 算，
        和取帧层同一个换算（正好落在半微秒上的帧，身份取决于 showinfo 怎么打印，这里不另算）。"""
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-copyts", "-i", str(video), "-vf", "showinfo",
                            "-f", "null", "-"], capture_output=True, text=True)
        return [(int(p), axis.key(t)) for p, t in re.findall(r"\] n: *\d+ +pts: *(-?\d+) +pts_time:(-?[0-9.]+(?:e[-+]?\d+)?)",
                                                              r.stderr)]

    def want(frames, axis, sc, ac, win):
        """Python 按时间桶模拟两路该选的帧（t_us）：每格的第一帧；"上一帧"是上一个**输入**帧（范围外的也算）。"""
        s_keys, a_keys, ps, pa = [], [], None, None
        for p, k in frames:
            c, pair = sc.cell(p, axis), ac.cells(p, axis)
            if axis.sec(p) >= 0 and win.contains(c):
                if c != ps:
                    s_keys.append(k)
                if pair != pa:
                    a_keys.append(k)
            ps, pa = c, pair
        return s_keys, a_keys

    class Sink:
        def __init__(self) -> None:
            self.keys: list[int] = []

        def push(self, key, frame, cells=None) -> None:
            self.keys.append(key)

        def close(self) -> None:
            pass

    def run(video: Path, st, win, ac=None, block=None):
        """取帧层交出的 [(t_us, 采样桶号, 整数 pts)] 和辅助流的 t_us（`ac` 给了才有）。"""
        sink = Sink() if ac is not None else None
        src = fs.FfmpegSource(str(video), stream=st, window=win, width=st.width, height=st.height, block=block,
                              aux={"sink": sink, "clock": ac.as_list(), "scale": 1.0} if ac is not None else None)
        got = [(f.key, f.cell, f.pts) for f in src]
        if src.aux is not None:
            src.aux.join()
        return got, (sink.keys if sink is not None else None)

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        # 毫秒时间基：采样 2 fps 的桶边界在 0.5k s − 1.0005 ms，499 / 999 / 1499 … 正好早 1 ms（离边界 0.5 µs，算进目标点那一桶），498 / 998 早 2 ms
        ms = [0, 40, 120, 498, 499, 500, 560, 998, 999, 1000, 1001, 1200, 1499, 1501, 1700, 1998, 1999, 2000, 2300, 2499,
              2700, 2998, 3001, 3300, 3499, 3500, 3800, 3999]
        make(d / "ms.mkv", ms, 1000, "-output_ts_offset", "2")
        # 1/10⁷ 时间基：桶边界 T_k − δ = 5,000,000 k − 10,005 刻正好表示得出来；每个边界上一帧，前后 ±1 µs 各一帧
        e7 = [0] + [b + o for k in range(1, 8) for b in [5_000_000 * k - 10_005] for o in (-10, 0, 10)]
        make(d / "e7.mp4", e7, 10_000_000, "-video_track_timescale", "10000000")
        for name, n_min in (("ms.mkv", 8), ("e7.mp4", 8)):
            v = d / name
            st = fs.probe_stream(str(v))
            ax = st.axis
            sc = SampleClock.for_rate(st.nominal, 2.0)
            ac = AuxClock.for_video(st.nominal, 60.0, sc)
            win = Window(sc, 0, None)
            frames = decoded(v, ax)
            ws, wa = want(frames, ax, sc, ac, win)
            got, got_aux = run(v, st, win, ac)
            gs = [k for k, _, _ in got]
            edge = sum(sc.cell(p, ax) != sc.cell_exact(p, ax) for p, _ in frames)
            check(f"{name}（时间基 {ax.tb[0]}/{ax.tb[1]}、start_time {ax.origin_us} µs）：Python 复刻的桶号和 ffmpeg select 选出同一批"
                  f"（采样 {len(gs)} 帧、辅助 {len(got_aux)} 帧）",
                  gs == ws and got_aux == wa and len(ws) >= n_min and set(gs) <= set(got_aux), (gs, ws, got_aux, wa))
            if name == "ms.mkv":
                check("ms.mkv：容器 start_time = 2 s、t_us 从 0 起；正好早 1 ms 的帧算进目标点那一桶（499 / 999 / 1499 / 2499 ms 被选中）",
                      ax.origin_us == 2_000_000 and gs[0] == 0 and {499_000, 999_000, 1_499_000, 2_499_000} <= set(gs), gs)
                # mkv 的流没有自己的时长，`format=duration` 报的是结束的绝对时刻（S + 长度）；`--end 0` 的要求按它算就多出 S、跑完也判未完成
                check("ms.mkv：start_time = 2 s 时 StreamInfo.duration 是相对长度（尾包 pts + 时长 − S），不是 format=duration 的 S + 长度",
                      st.duration is not None and 3.999 <= st.duration < 4.2, st.duration)
                # 长于 10 s 才走"从结尾前 10 s 读起"那一支（4 s 的 ms.mkv 是从文件头读）
                _long = d / "long.mkv"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=64x48:rate=10", "-frames:v", "200",
                                "-c:v", "libx264", "-output_ts_offset", "2", str(_long)], check=True)
                _ls = fs.probe_stream(str(_long))
                check("20 s 的 mkv、start_time = 2 s：从结尾前 10 s 读尾包，duration = 20 s（format=duration 报 22 s）",
                      _ls.duration is not None and abs(_ls.duration - 20.0) < 1e-3, _ls.duration)
                cut = 3
                whole = [(k, c) for k, c, _ in got]
                p1, _ = run(v, st, Window(sc, 0, cut))
                p2, _ = run(v, st, Window(sc, cut, None))
                wl = Window.of(sc, 1.3, 0)
                late, _ = run(v, st, wl)
                check("start_time ≠ 0：整片 / --start 窗口 / 两段拼交出同一批 t_us（-ss 给相对秒，ffmpeg 自己加 S）",
                      [(k, c) for k, c, _ in p1 + p2] == whole and [(k, c) for k, c, _ in late] == [x for x in whole if x[1] >= wl.a]
                      and len(late) >= 3, (whole, p1, p2, late))
            else:
                check("e7.mp4：真有帧落在桶边界上（双精度复刻和精确有理数分到不同桶的帧），两边仍选同一批", edge >= 1, edge)

        # 开放 GOP：x264 open-gop、3 个 B 帧、12 帧一个 GOP、30 fps；非 IDR 的关键帧之后、解码序紧跟着 pts 更早的前导帧
        og = d / "og.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=64x48:rate=30", "-frames:v", "60",
                        "-c:v", "libx264", "-bf", "3", "-x264-params", "open-gop=1:keyint=12:min-keyint=12:scenecut=0",
                        "-pix_fmt", "yuv420p", str(og)], check=True)
        pk = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts,flags",
                             "-of", "csv=p=0", str(og)], capture_output=True, text=True).stdout.split()
        pk = [(int(a), "K" in b) for a, b in (x.split(",")[:2] for x in pk)]
        kfs = [p for i, (p, k) in enumerate(pk) if k and i + 1 < len(pk) and pk[i + 1][0] < p]
        check("造出了开放 GOP：有关键帧解码序后面紧跟 pts 更早的前导帧", len(kfs) >= 2, pk)
        if len(kfs) >= 2:
            st = fs.probe_stream(str(og))
            ax = st.axis
            frames = decoded(og, ax)
            k1, k2 = kfs[:2]
            for fps in (2.0, 2.5):                  # 2 fps：kf（0.4 s）在桶中间、和前导帧同桶；2.5 fps：kf 正好在目标点上
                sc = SampleClock.for_rate(st.nominal, fps)
                win = Window(sc, 0, None)
                whole, _ = run(og, st, win)
                blk, _ = run(og, st, win, block=(k1, k2))
                check(f"开放 GOP、{fps:g} fps：kf 那一块不选 pts < kf 的前导帧（它们由上一块交）",
                      bool(blk) and all(p >= k1 for _, _, p in blk) and (blk[0][2] == k1), blk)
                sh = dsh.ShardedSource(str(og), lanes=["sw", "sw"], blocks=[(None, k1), (k1, k2), (k2, None)], stream=st,
                                       window=win, width=st.width, height=st.height)
                got = [(f.key, f.cell) for f in sh]
                check(f"开放 GOP、{fps:g} fps：按 kf 切三块的分片合流和整片同一批",
                      got == [(k, c) for k, c, _ in whole] and len(got) >= 4, (got, whole))
            # 被块范围挡掉的前导帧照样是 select 的"上一帧"：不 seek、整片解，范围从 k1 起；2 fps 时 k1 和前导帧同桶，所以 k1 不选
            sc = SampleClock.for_rate(st.nominal, 2.0)
            win = Window(sc, 0, None)
            sel = f"select='{fs.select_range(win, ax, (k1, None))}*{sc.changed(ax)}',showinfo"
            r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-copyts", "-i", str(og), "-vf", sel, "-f", "null", "-"],
                               capture_output=True, text=True)
            got = [int(p) for p in re.findall(r"\] n: *\d+ +pts: *(-?\d+)", r.stderr)]
            sim, prev = [], None
            for p, _ in frames:
                c = sc.cell(p, ax)
                if p >= k1 and c != prev:
                    sim.append(p)
                prev = c
            lead = max(p for p, _ in frames if p < k1)
            check("开放 GOP：被块范围挡掉的前导帧仍算 select 的上一帧（kf 和它同桶时 kf 不选），和 Python 模拟同一批",
                  got == sim and bool(got) and k1 not in got and sc.cell(lead, ax) == sc.cell(k1, ax), (got, sim))


def t_window_seek_mpegts() -> None:
    """`--start` 窗口在 seek 不准的容器上（`framesource.window_seek`）：mpegts 上 seek 会落到窗口起点之后的下一个关键帧，
    起点在最后一个关键帧之后时一帧都解不出；往前退之后，一路解码和解码分片交出的采样帧（t_us、桶号、画面上的帧号）
    和起点为 0 的 mp4、start_time 2 s 的 mkv 逐帧相同。"""
    print("取帧：mpegts 上的 --start 窗口")
    from unittest.mock import patch

    from flowocr.extract import decode_shards as dsh
    from flowocr.extract import framesource as fs
    from flowocr.extract.framegrid import SampleClock, Window

    def run(v, win, shard):
        st = fs.probe_stream(v)
        if shard:
            src = dsh.ShardedSource(v, lanes=["sw", "sw"], blocks=dsh.plan_blocks(v, win, st.axis, 1.0, t1=st.duration, lanes=2),
                                    stream=st, window=win, width=st.width, height=st.height, pix="bgr24")
        else:
            src = fs.FfmpegSource(v, stream=st, window=win, width=st.width, height=st.height, pix="bgr24")
        try:
            return [(f.key, f.cell, frame_no(f.image)) for f in src]
        except RuntimeError as e:
            return str(e)[:80]
        finally:
            src.close()

    with tempfile.TemporaryDirectory() as td:
        src = offset_sources(Path(td))
        sc = SampleClock(2)
        wins = [Window.of(sc, 1.5, 0), Window.of(sc, 0.5, 3.0), Window.of(sc, 3.5, 0)]   # 1.5、0.5：关键帧之间；3.5：最后一个关键帧（3 s）之后
        bad = {}
        for win in wins:
            for shard in (False, True):
                ref = run(src["mp4"], win, shard)
                for k in ("mkv", "ts"):
                    if (x := run(src[k], win, shard)) != ref:
                        bad[win.start_sec, shard, k] = (x, ref)
        check("mpegts、mkv 上窗口跑（一路 / 两路分片）交出的采样帧和起点为 0 的 mp4 逐帧相同（t_us、桶号、画面帧号 = t_us × 30）",
              not bad, bad)
        refs = [run(src["mp4"], w, False) for w in wins]
        check("前提：mp4 上每个窗口都交出了帧、画面帧号对得上 t_us", all(r and all(n == round(k * 30 / 1e6) for k, _, n in r) for r in refs), refs)
        with patch.object(fs, "window_seek", lambda v, w, st: w.seek_sec()):
            late = [run(src["ts"], w, False) for w in wins]
        check("守卫会响：不往前退时 mpegts 上 1.5 s 起的窗口交错了帧（1.5 s 那一格空掉）、3.5 s 起的窗口一帧都没有",
              late[0] != refs[0] and late[2] == [], late)


@as_windows                 # 核的是 NVIDIA / CPU 机器上的复用判据（Apple silicon 上批梯子默认 4,16、老产物该重建，见 t_coreml_backend）
def t_accel_defaults() -> None:
    """加速开关翻默认之后的三条不变量（2026-09-20，acceleration-rollout 计划步 1）。

    翻的是两个：`--rec-engine ort`（**改产物**）和 `--det-prefetch 2`（**产物逐字节相同**）。
    这两件事对"要不要重建现成 obs"的答案**相反**，所以要分别钉住：

    1. 改产物的那个**必须**让老产物重建——否则两条路的观测会混进同一个文件；
    2. 不改产物的那个**必须不**触发重建——`--det-prefetch` 09-20 之前在复用判据里，
       默认一翻就会让磁盘上所有现成 obs（含整片）白白重跑一遍；
    3. 但它**仍要能分出两条臂**——它是这一轮最大的一笔加速（−15%~−25%），
       量不了就等于没有。`NON_PRODUCT` 做不到第 3 条，所以才有 `SCHEDULING`。
    """
    print("加速默认值")
    from flowocr.extract import ocr_args as oa

    base = ["v.mp4", "--out", "x.jsonl"]
    cur = oa.config_of(base)
    # 2026-10 运行时去掉 Paddle：rec / det 引擎不再是选项，config 里固定写身份串 "ort"（复用判据靠它拦旧的 Paddle 产物）
    check("rec / det 引擎是固定的身份串 ort（不随任何参数变）",
          cur["rec_engine"] == cur["det_engine"] == "ort"
          and oa.config_of(base + ["--det-onnx", "m.onnx", "--device", "cpu"])["det_engine"] == "ort", (cur["rec_engine"], cur["det_engine"]))
    import contextlib as _cl
    import io as _io
    _gone = []
    for _opt in (["--det-engine", "ort"], ["--rec-engine", "ort"], ["--no-fast-det"], ["--rec-batch-size", "8"],
                 ["--rec-model", "PP-OCRv6_medium_rec"], ["--det-model", "PP-OCRv6_medium_det"]):
        try:
            with _cl.redirect_stderr(_io.StringIO()):
                oa.parse_args(base + _opt)
        except SystemExit:
            _gone.append(_opt[0])
    check("删掉的 6 个选项给了就报 argparse 未知参数（不另做兼容）", len(_gone) == 6, _gone)
    # 换了 det 模型（2026-09-24 Codex 审计 P1）：复用判据不许把两种后端当噪音级——旧产物里记着 det_model
    _mob = dict(cur, det_engine="paddle", det_model="PP-OCRv5_mobile_det")
    check("**两种 det 的产物只在验证过的模型对上按噪音级复用**：默认模型可以、换了模型的不行",
          "det_engine" not in oa.NOISE_EQUIV
          and oa.config_differs(dict(cur, det_engine="paddle"), cur) == []
          and oa.config_differs(_mob, cur) == ["det_engine", "det_model"]
          and oa.config_differs(dict(cur, det_engine="paddle", det_onnx="my.onnx"), dict(cur, det_onnx="my.onnx")) == ["det_engine"],
          oa.config_differs(_mob, cur))
    check("det 预取默认 2", cur["det_prefetch"] == 2, cur["det_prefetch"])

    # 2：调度类旋钮不进复用判据
    off = oa.config_of(base + ["--det-prefetch", "0"])
    check("换 det 预取不算配置对不上", oa.config_differs(cur, off) == [],
          oa.config_differs(cur, off))
    # 3：但它分得开两条臂（否则 ocr_ab.sh 的 arm_check 会把 B / D 判成同一条）
    check("换 det 预取仍是两条臂", not oa.same_arm(base, base + ["--det-prefetch", "0"]))

    # 1：改产物的那个照旧拦（老产物 = 09-18 之前的 Paddle-rec 产物，没有这些键）
    old = {k: v for k, v in oa.config_of(base).items()
           if k not in ("rec_engine", "det_engine", "rec_onnx", "det_onnx", "det_prefetch",
                        "ort_share", "ort_max_sessions", "ort_share_mem", "ort_batch_ladder", "pregate",
                        "rec_async", "rec_knee", "rec_window")}
    # 2026-09-23 翻的两批默认：`--ort-share-mem`（池子跟着到 64；文本 0 行改动 -> owner 定噪音级，进 NOISE_EQUIV、不重建）
    # 和异步 rec（`--rec-window 4 --rec-async --rec-knee 1`，改读哪一帧，照规矩重建）
    want_diff = ["rec_async", "rec_engine", "rec_knee", "rec_window"]
    check("老产物对上现默认 -> rec_engine、异步 rec 这几个键不同（要重建），ORT 资源类的不算",
          oa.config_differs(old, cur) == want_diff, oa.config_differs(old, cur))
    check("老产物对上其余几个的回退臂 -> 只剩 rec_engine（Paddle rec 的回退臂 2026-10 随 Paddle 一起去掉，这批旧产物该重建）",
          oa.config_differs(old, oa.config_of(base + ["--no-ort-share-mem", "--rec-window", "0", "--rec-knee", "16"])) == ["rec_engine"])

    # SCHEDULING 的门槛：只放"取任何值都不改产物"的键，别当成第二个 ADDED_NOOP
    check("SCHEDULING 的成员是白名单，不许随手加",
          oa.SCHEDULING == frozenset({"det_prefetch", "edge_proc", "decode_shards", "decode_block", "front_proc", "det_proc",
                                      "det_lookahead", "flush_lag"}),
          sorted(oa.SCHEDULING))   # det_proc / decode_shards：gi-s1 60 s 确定性路径 obs_identical 逐字节相同（decode-buffer §8.22 / §8.24）；
                                   # det_lookahead：同一段同一路径 0 / 1 两趟 obs_identical（2026-09-25，tmp/tl/detlook0925）；
                                   # flush_lag：gi-s2 60 s CPU 软解，窗口 0 和同步窗口 32 各 0 / 非 0 两趟 obs_identical，后者推迟写 109 次（2026-10-12，tmp/meas/s6）
    check("SCHEDULING 和 NON_PRODUCT 不重叠（重叠了就分不出臂）",
          not (oa.SCHEDULING & oa.NON_PRODUCT))
    check("det_prefetch 已从 ADDED_NOOP 挪走（留着会让人以为只有 0 才赦免）",
          "det_prefetch" not in oa.ADDED_NOOP)


def t_model_paths() -> None:
    """模型 / 缓存 / ORT 解释器怎么找（正规化阶段 D：一个 venv 的 CPU 路径，发行包里没有 `explore/`）。"""
    print("模型路径与 ORT 解释器")
    import os

    import flowocr.paths as fp
    from flowocr.extract import ortclient

    saved = {k: os.environ.get(k) for k in ("FLOWOCR_MODELS", "FLOWOCR_DATA_ROOT")}
    saved_cwd = os.getcwd()
    # 旧布局的相对路径（老 obs 的 config 里记的就是这种），拿来测"按文件名找"。拆开写是给发布检查看的：这不是指向私有目录的指针
    _LEGACY = "explore" + "/"
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        try:
            # 下面几条都假设"相对路径在当前目录下不存在"——在一个空目录里跑（在主 checkout = 数据根里跑时，
            # 那些相对路径可能真的在，resolve_model 原样返回，这条就假失败了；2026-09-22 合并后实测）
            (d / "cwd").mkdir()
            os.chdir(d / "cwd")
            os.environ["FLOWOCR_MODELS"] = str(d / "m")
            (d / "m").mkdir()
            (d / "m" / "x.onnx").write_bytes(b"0")
            check("FLOWOCR_MODELS 覆盖模型根", fp.models_root() == (d / "m").resolve())
            check("resolve_model：相对路径当前目录找不到 -> 按文件名到模型根找",
                  fp.resolve_model(_LEGACY + "onnxrt/models/x.onnx") == str((d / "m").resolve() / "x.onnx"))
            check("resolve_model：存在的路径原样返回；都找不到也原样返回（让打开它的那步报清楚）",
                  fp.resolve_model(str(d / "m" / "x.onnx")) == str(d / "m" / "x.onnx")
                  and fp.resolve_model(_LEGACY + "onnxrt/models/nope.onnx") == _LEGACY + "onnxrt/models/nope.onnx")
        finally:
            os.chdir(saved_cwd)
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    check("源码态：模型根是数据根的 models/（和安装态同一个位置，不依赖随时可删的 `explore/`）",
          fp.models_root() == fp.data_root() / "models")
    # 官方 ONNX 模型（owner 2026-09-22：全用官方的）：钉提交号 + sha256，rec 融 argmax 只加节点
    from flowocr import models as FM
    check("官方模型表：提交号是 40 位、每个文件都钉了 sha256、rec 融 argmax、det 不融",
          all(len(m.rev) == 40 and all(len(s) == 64 for s in m.files.values()) for m in FM.MODELS.values())
          and FM.MODELS["rec"].fuse_argmax and not FM.MODELS["det"].fuse_argmax
          and FM.MODELS["rec"].repo == "PaddlePaddle/PP-OCRv6_medium_rec_onnx")
    check("默认配置要的模型是 rec + det（D1 翻默认后 det 也走 ORT；断网时 fetch 过默认就够跑默认配置）",
          FM.DEFAULT == ("rec", "det"))
    from flowocr.extract import ocr_args as _oa_m
    _win = _contextlib.ExitStack()                 # 半精度 det 只在 NVIDIA 那条路上（Apple silicon 上解析参数就拦掉），这一段按 Windows 测
    _win.enter_context(on_platform("Windows", "AMD64"))
    _mc = _oa_m.config_of(["v.mp4", "--out", "o"])
    check("--rec-onnx / --det-onnx 默认空 = 官方默认，不再指 onnxrt 实验目录下的 models/",
          _mc["rec_onnx"] == "" and _mc["det_onnx"] == "")
    check("owner 认可的那一批新旧模型互相复用（旧自转默认 <-> 官方默认），不写这两个键的老产物也算",
          _oa_m.config_differs({**_mc, "rec_onnx": _oa_m.OLD_REC_ONNX, "det_onnx": _oa_m.OLD_DET_ONNX}, _mc) == []
          and _oa_m.config_differs({k: v for k, v in _mc.items() if k not in ("rec_onnx", "det_onnx")}, _mc) == [])
    check("**换成别的自定义模型必须重建**（Codex 复审 P2：原来整个键豁免，换任意模型都照样复用）",
          _oa_m.config_differs({**_mc, "rec_onnx": "recognizer-a.onnx"}, {**_mc, "rec_onnx": "completely-different-b.onnx"})
          == ["rec_onnx"]
          and _oa_m.config_differs(_mc, {**_mc, "det_onnx": "mine.onnx"}) == ["det_onnx"]
          and "rec_onnx" not in _oa_m.NOISE_EQUIV and "det_onnx" not in _oa_m.NOISE_EQUIV
          and not _oa_m.same_arm(["v.mp4", "--out", "a"], ["v.mp4", "--out", "b", "--rec-onnx", "x.onnx"]))
    # --det-precision（defaults-log.md 1.58）：默认 fp16、只在 GPU 上换；CPU / 设备不明取 fp32；给了 --det-onnx 默认取 fp32、显式 fp16 才报错；噪音级互相复用
    from flowocr.extract import run_ocr2 as _r2m
    _dp = _oa_m.resolve(_oa_m.build_parser().parse_args(["v.mp4", "--out", "o", "--det-precision", "fp16"]))
    _fp16_called = []
    _orig_fp16 = FM.fp16_path
    FM.fp16_path = lambda name: _fp16_called.append(name) or "det_fp16.onnx"
    _orig_path = FM.path
    FM.path = lambda name: f"{name}_fp32.onnx"
    try:
        check("--det-precision fp16：GPU 上取半精度派生图，CPU 和设备不明（判语言探测）取 fp32",
              _r2m.onnx_path(_dp, "det", "gpu:0") == "det_fp16.onnx" and _r2m.onnx_path(_dp, "det", "cpu") == "det_fp32.onnx"
              and _r2m.onnx_path(_dp, "det") == "det_fp32.onnx" and _r2m.onnx_path(_dp, "rec", "gpu:0") != "det_fp16.onnx"
              and _fp16_called == ["det"])
    finally:
        FM.fp16_path, FM.path = _orig_fp16, _orig_path
    check("--det-precision：没给 = fp16，给了 --det-onnx 没给精度 = fp32；fp16 / fp32 / 老产物没这个键的互相复用（NOISE_EQUIV，owner 2026-10-16）",
          _mc["det_precision"] == "fp16"
          and _oa_m.config_of(["v.mp4", "--out", "o", "--det-onnx", "x.onnx"])["det_precision"] == "fp32"
          and _oa_m.config_differs({k: v for k, v in _mc.items() if k != "det_precision"}, _mc) == []
          and _oa_m.config_differs(_mc, {**_mc, "det_precision": "fp32"}) == []
          and "det_precision" in _oa_m.NOISE_EQUIV and "det_precision" not in _oa_m.ADDED_NOOP)
    try:
        _oa_m.resolve(_oa_m.build_parser().parse_args(["v.mp4", "--out", "o", "--det-precision", "fp16", "--det-onnx", "x.onnx"]))
        _both = False
    except SystemExit:
        _both = True
    check("显式 --det-precision fp16 和 --det-onnx 同给直接报错（半精度只从默认 det 派生）", _both)
    _win.close()
    # 源文件换了（表里换提交号 / 重新下载），派生的 argmax 图必须重做（Codex 复审：原来只看派生文件在不在）——全离线造一个小模型走 ensure
    _saved_mr = os.environ.get("FLOWOCR_MODELS")
    try:
        import onnx  # noqa: F401
        from onnx import TensorProto, helper
        with tempfile.TemporaryDirectory() as _td:
            os.environ["FLOWOCR_MODELS"] = _td
            def _tiny(op: str, p: Path) -> str:
                g = helper.make_graph([helper.make_node(op, ["x"], ["y"])], "g",
                                      [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["b", "t", 5])],
                                      [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["b", "t", 5])])
                onnx.save(helper.make_model(g), str(p))
                return FM.sha256(p)
            _m1 = FM.Model("t/fake_rec", "0" * 40, {}, fuse_argmax=True)
            _m1.dir.mkdir(parents=True)
            _s1 = _tiny("Identity", _m1.dir / "inference.onnx")
            _m1 = FM.Model("t/fake_rec", "0" * 40, {"inference.onnx": _s1}, fuse_argmax=True)
            FM.ensure(_m1)
            _first = [n.op_type for n in onnx.load(str(_m1.onnx)).graph.node]
            _s2 = _tiny("Relu", _m1.dir / "inference.onnx")               # "上游更新了"：源文件换了，表里钉的 sha 跟着换
            _m2 = FM.Model("t/fake_rec", "1" * 40, {"inference.onnx": _s2}, fuse_argmax=True)
            _stale = FM.derived_stale(_m2)
            FM.ensure(_m2)
            _second = [n.op_type for n in onnx.load(str(_m2.onnx)).graph.node]
            check("源文件换了派生的 argmax 图就重做（按来源 sha 判，不按文件在不在）",
                  _first == ["Identity", "ArgMax", "ReduceMax"] and _stale and not FM.derived_stale(_m2)
                  and _second == ["Relu", "ArgMax", "ReduceMax"], (_first, _stale, _second))
            FM._src_mark(_m2).write_text(_s2 + "\n", encoding="utf-8")       # 旧版标记：只有源文件 sha、没有融合做法的版本
            check("融合做法换了版本（来源标记里没有 / 不是现在的 FUSE_VERSION）派生图也算过期；派生文件名带版本",
                  FM.derived_stale(_m2) and _m2.onnx.name == f"inference_argmax{FM.FUSE_VERSION}.onnx")
    except ImportError:
        print("  SKIP  派生图过期（这个解释器没装 onnx）")
    finally:
        if _saved_mr is None:
            os.environ.pop("FLOWOCR_MODELS", None)
        else:
            os.environ["FLOWOCR_MODELS"] = _saved_mr
    try:
        import onnx  # noqa: F401
        from onnx import TensorProto, helper
        with tempfile.TemporaryDirectory() as _td:
            _td = Path(_td)
            _g = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g",
                                   [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["b", "t", 5])],
                                   [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["b", "t", 5])])
            onnx.save(helper.make_model(_g), str(_td / "a.onnx"))
            FM.fuse_argmax(_td / "a.onnx", _td / "b.onnx")
            _m = onnx.load(str(_td / "b.onnx"))
            # 改名失败（Windows 上目标正被别人开着）：标记已是这次要写的才接受别人那份，过期的旧图照旧抛、不标成新的
            from unittest import mock as _mk
            _dst, _mark = _td / "b.onnx", _td / "b.onnx.src-sha256"
            _mark.write_text("old\n", encoding="utf-8")
            with _mk.patch.object(FM.os, "replace", side_effect=PermissionError("in use")):
                _stale_raised = raises(lambda: FM.fuse_argmax(_td / "a.onnx", _dst, mark=_mark, want="new"), PermissionError)
                _mark_after_stale = _mark.read_text(encoding="utf-8").strip()
                _mark.write_text("new\n", encoding="utf-8")
                FM.fuse_argmax(_td / "a.onnx", _dst, mark=_mark, want="new")      # 别的进程已发布同一版：不抛
            FM.fuse_argmax(_td / "a.onnx", _dst, mark=_mark, want="v3")
            check("派生图改名失败时：目标是过期旧图（标记不对）就抛、标记不改；标记已是这一版才接受别人那份；改名成功才写标记；不留 .part-<pid>",
                  _stale_raised and _mark_after_stale == "old" and _mark.read_text(encoding="utf-8").strip() == "v3"
                  and not list(_td.glob("*.part-*")), (_stale_raised, _mark_after_stale))
            check("fuse_argmax：输出换成 cls(int64) + prob，原有节点一个不动、只多两个",
                  [o.name for o in _m.graph.output] == ["cls", "prob"]
                  and _m.graph.output[0].type.tensor_type.elem_type == TensorProto.INT64
                  and [n.op_type for n in _m.graph.node] == ["Identity", "ArgMax", "ReduceMax"])
            # 两级归约：C = 37 分 4 段（每段 10，补 3 个 0）；并列最大（同段 / 跨段 / 末段）、整段为 0、最大值在最后一个类别
            _g = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g",
                                   [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["b", "t", 37])],
                                   [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["b", "t", 37])])
            import numpy as _np
            import onnxruntime as _ort
            _outs = []
            for _ops in (11, 13, 18):                # Squeeze / ReduceMax 的 axes 在 13 / 18 从属性改成输入；PP-OCRv6 的 rec 是 11
                onnx.save(helper.make_model(_g, opset_imports=[helper.make_opsetid("", _ops)]), str(_td / f"c{_ops}.onnx"))
                FM.fuse_argmax(_td / f"c{_ops}.onnx", _td / f"d{_ops}.onnx", split=4)
            _x = _np.random.default_rng(0).random((3, 6, 37)).astype(_np.float32)
            _x[0, 0, [3, 7]] = 2.0                  # 同段并列
            _x[0, 1, [9, 10]] = 2.0                 # 跨段边界并列
            _x[0, 2, [31, 36]] = 2.0                # 末段并列
            _x[1, 0, :] = 0.0                       # 整行为 0：第一个最大是下标 0
            _x[1, 1, :10] = 0.0                     # 整段为 0
            _x[1, 2, 36] = 5.0                      # 最大值在最后一个类别（补齐段之前）
            for _ops in (11, 13, 18):
                _cls, _prob = _ort.InferenceSession(str(_td / f"d{_ops}.onnx"), providers=["CPUExecutionProvider"]).run(None, {"x": _x})
                _m = onnx.load(str(_td / f"d{_ops}.onnx"))
                _outs.append(_np.array_equal(_cls, _x.argmax(-1)) and _np.array_equal(_prob, _x.max(-1))
                             and _m.graph.node[0].op_type == "Identity" and [o.name for o in _m.graph.output] == ["cls", "prob"])
            _g5 = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g",       # C 太小、退回一级：opset 18 的 ReduceMax 也得合法
                                    [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["b", "t", 5])],
                                    [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["b", "t", 5])])
            onnx.save(helper.make_model(_g5, opset_imports=[helper.make_opsetid("", 18)]), str(_td / "g.onnx"))
            FM.fuse_argmax(_td / "g.onnx", _td / "h.onnx")
            _x5 = _x[:, :, :5].copy()
            _c5, _p5 = _ort.InferenceSession(str(_td / "h.onnx"), providers=["CPUExecutionProvider"]).run(None, {"x": _x5})
            _outs.append(_np.array_equal(_c5, _x5.argmax(-1)) and _np.array_equal(_p5, _x5.max(-1)))
            _m7 = helper.make_model(_g, opset_imports=[helper.make_opsetid("", 7)])          # 韩 / 俄 / 泰的 rec：IR 3 / opset 7，退回一级
            _m7.ir_version = 3
            onnx.save(_m7, str(_td / "o7.onnx"))
            FM.fuse_argmax(_td / "o7.onnx", _td / "p7.onnx", split=4)
            _c7, _p7 = _ort.InferenceSession(str(_td / "p7.onnx"), providers=["CPUExecutionProvider"]).run(None, {"x": _x})
            _outs.append(_np.array_equal(_c7, _x.argmax(-1)) and _np.array_equal(_p7, _x.max(-1))
                         and not onnx.load(str(_td / "p7.onnx")).graph.initializer)
            _g40 = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g",
                                     [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["b", "t", 40])],
                                     [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["b", "t", 40])])
            onnx.save(helper.make_model(_g40, opset_imports=[helper.make_opsetid("", 11)]), str(_td / "e.onnx"))
            FM.fuse_argmax(_td / "e.onnx", _td / "f.onnx", split=4)          # 40 能被 4 整除：不补齐
            _x40 = _np.random.default_rng(1).random((2, 5, 40)).astype(_np.float32)
            _x40[0, 0, [9, 10, 39]] = 3.0
            _c40, _p40 = _ort.InferenceSession(str(_td / "f.onnx"), providers=["CPUExecutionProvider"]).run(None, {"x": _x40})
            _outs.append(_np.array_equal(_c40, _x40.argmax(-1)) and _np.array_equal(_p40, _x40.max(-1))
                         and "Pad" not in [n.op_type for n in onnx.load(str(_td / "f.onnx")).graph.node])
            check("fuse_argmax 两级归约（opset 11 / 13 / 18；C 除得尽时不补齐；C 太小退回一级时 opset 18 也合法；IR 3 / opset 7 的老图退回一级、不加 initializer、ORT 加载得了）：和整行的第一个最大逐位相同（并列取低下标、整段为 0、末段、补齐段选不中），原有节点不动",
                  all(_outs), _outs)
            # 融合产物的结构指纹（节点、属性、initializer 的值）钉在 FUSE_VERSION 上：改了融合做法就得升版本，
            # 不然已经生成过派生图的模型根不会重做（来源标记只认版本号）。三份：真实的 C = 18710 / opset 11、opset 18 补齐、IR 3 / opset 7 退回一级
            import hashlib
            from onnx import numpy_helper

            def _fp(m) -> str:
                parts = [(n.op_type, list(n.input), list(n.output), sorted((at.name, repr(helper.get_attribute_value(at))) for at in n.attribute))
                         for n in m.graph.node] + [(t.name, numpy_helper.to_array(t).tolist()) for t in m.graph.initializer]
                return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]
            _fps = []
            for _c, _ops, _ir in ((18710, 11, None), (37, 18, None), (37, 7, 3)):
                _gf = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g",
                                        [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["b", "t", _c])],
                                        [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["b", "t", _c])])
                _mf = helper.make_model(_gf, opset_imports=[helper.make_opsetid("", _ops)])
                if _ir:
                    _mf.ir_version = _ir
                onnx.save(_mf, str(_td / "fp.onnx"))
                FM.fuse_argmax(_td / "fp.onnx", _td / "fp2.onnx", **({} if _c > 1000 else {"split": 4}))
                _fps.append(_fp(onnx.load(str(_td / "fp2.onnx"))))
            _pinned = {2: ["30203670d939b452", "55179ea9c5fd54bf", "819d6fab79a64250"]}
            check("fuse_argmax 的产物结构钉在 FUSE_VERSION 上（改了融合做法就升版本，再在这里登记新指纹）",
                  _pinned.get(FM.FUSE_VERSION) == _fps, (FM.FUSE_VERSION, _fps))
    except ImportError:
        print("  SKIP  fuse_argmax（这个解释器没装 onnx）")
    # ORT worker 的解释器：当前解释器装了 onnxruntime 就用自己，否则 onnxrt 实验目录 那个 venv（生产 venv 故意不装）
    orig = ortclient._has_onnxruntime
    try:
        ortclient._has_onnxruntime = lambda: True
        check("装了 onnxruntime -> ORT worker 用当前解释器", ortclient.server_python() == sys.executable)
        ortclient._has_onnxruntime = lambda: False
        check("没装 -> 明确报错（不再退回 onnxrt 实验目录 的 venv：生产代码不依赖可整目录删的 `explore/`）",
              raises(ortclient.server_python, SystemExit))
        os.environ["FLOWOCR_ORT_PYTHON"] = "X:/other/python.exe"
        ortclient._has_onnxruntime = lambda: True
        check("FLOWOCR_ORT_PYTHON 覆盖一切（A/B 换 ORT 版本时一次只变一件事）", ortclient.server_python() == "X:/other/python.exe")
    finally:
        ortclient._has_onnxruntime = orig
        os.environ.pop("FLOWOCR_ORT_PYTHON", None)
    src = (ROOT / "src" / "flowocr" / "extract" / "ort_server.py").read_text(encoding="utf-8")
    check("ort_server：有 CUDA EP 却回落到 CPU 仍然退出码 3（不静默跑 CPU），只有 CPU 包才走 CPU",
          '"CUDA" not in s.get_providers()[0]' in src and "provider 回落" in src and "return 3" in src and '"CPUExecutionProvider"' in src)
    # 2026-09-22 ORT 1.26 + cuDNN 9.9 在 sm_120 上：EXHAUSTIVE 搜索对 fp16 卷积没有可用引擎，ORT 的 python 封装会静默重建成 CPU session；
    # DEFAULT 能跑但慢 25 倍，所以默认**不能**是 DEFAULT
    check("ort_server：cuDNN 卷积搜索可开臂、默认仍是 EXHAUSTIVE（DEFAULT 慢 25 倍），且建 session 时就关掉 ORT 的静默 CPU 回落（建失败时它还往 stdout 打字）",
          'default="EXHAUSTIVE"' in src and '"cudnn_conv_algo_search": a.cudnn_conv_search' in src and "enable_fallback=0" in src)
    check("ort_server：stdin 模式下推理抛错回 error 行给调用方，不带着 traceback 死在 DEVNULL 里",
          '{"error": repr(e)[:2000]}' in src)
    src3 = (ROOT / "src" / "flowocr" / "extract" / "ortclient.py").read_text(encoding="utf-8")
    check("ortclient：worker 起不来时报错带它的 stderr 尾部（stderr 落临时文件，不再 DEVNULL）",
          "stderr=self._err" in src3 and "def _stderr_tail" in src3 and "stderr=subprocess.DEVNULL" not in src3)
    # --rec-inflight 的旁路连接（decode-buffer §8.18）：**行为上核**——CPU 上起一个真服务（管道模式 + --side-listen），
    # 从旁路再接一条，两条连接同时跑同一个形状（服务端普通 session 不加锁），结果和串行相同
    _nc = ortclient.OrtClient.__new__(ortclient.OrtClient)
    _nc.side_addr = ""
    try:
        _nc.side_channel()
        _err = "没抛"
    except RuntimeError as exc:
        _err = str(exc)
    check("没开旁路端口时 side_channel() 直接抛（不退回自己起一个 worker——那是一整份模型和显存）", "--side-listen" in _err, _err)
    from flowocr import models as _fm
    if not _fm.MODELS["rec"].onnx.is_file() or not ortclient._has_onnxruntime():
        print("  （跳过旁路连接的行为核对：没有 rec 模型或 onnxruntime）")
    else:
        import threading as _th

        import numpy as _np
        _cli = ortclient.OrtClient({"rec": str(_fm.MODELS["rec"].onnx)}, device="cpu",
                                   extra_args=["--side-listen", "--admit", "rec=640:bw"])
        try:
            _side = _cli.side_channel()
            _x = [_np.random.default_rng(k).standard_normal((2, 3, 48, 320)).astype(_np.float32) for k in (0, 1)]
            _ref = [_cli.run("rec", x) for x in _x]
            _got: list = [None, None]

            def _go(k, c):
                _got[k] = c.run("rec", _x[k])
            _ts = [_th.Thread(target=_go, args=(0, _cli)), _th.Thread(target=_go, args=(1, _side))]
            [t.start() for t in _ts]
            [t.join() for t in _ts]
            _same = all(_got[k] is not None and _np.array_equal(_ref[k][0], _got[k][0])
                        and _np.allclose(_ref[k][1], _got[k][1], atol=1e-5) for k in (0, 1))
            _st = [c.stats() for c in (_cli, _side)]
            _side.close()
        finally:
            _cli.close()
        check("旁路连接：同一个服务上两条连接同时推理，结果和串行相同（cls 逐位、prob 1e-5 内）", _same)
        check("开了准入时 stats() 带准入等待（`server_admit_sec` ≤ 等回信的总时长、单次最长 ≤ 总和）",
              all(0 <= st["server_admit_sec"] <= st["wait_sec"] + 0.01
                  and st["server_admit_max_ms"] <= st["server_admit_sec"] * 1000 + 0.1 for st in _st), _st)
    src2 = (ROOT / "src" / "flowocr" / "extract" / "run_ocr2.py").read_text(encoding="utf-8")
    # child_env：源码态把 src/ 放进 PYTHONPATH 最前面；安装态什么都不加（site-packages 进 PYTHONPATH 会泄漏给别的解释器起的子进程，
    # 2026-09-22 nightly：FLOWOCR_ORT_PYTHON 钉到 1.29 的 venv，worker 却 import 到了本 venv 的 ORT 1.26 + cu12 库）
    check("child_env：源码态 src/ 在 PYTHONPATH 最前面",
          fp.child_env({"PYTHONPATH": "x"})["PYTHONPATH"].split(os.pathsep)[:2] == [str(fp.PACKAGE_ROOT.parent), "x"])
    _ic = fp.is_checkout
    try:
        fp.is_checkout = lambda root=None: False
        check("child_env：安装态不动 PYTHONPATH", fp.child_env({"PYTHONPATH": "x"}) == {"PYTHONPATH": "x"})
    finally:
        fp.is_checkout = _ic
    # ---- 设备：`--device` 必须管住**两个**后端（Codex 审计 P1：原来只有 Paddle 听它，ORT rec 照样上 GPU）----
    import importlib
    ro = importlib.import_module("flowocr.extract.ocr_args")   # 设备映射在共享层（这里不 import run_ocr2：它顶层拉 cv2 和整个提取包）
    check("--device -> ORT worker 的设备：gpu -> gpu:0，**gpu:N 的卡号带过去**（复审 P2），cpu -> cpu",
          (ro.ort_device("gpu"), ro.ort_device("gpu:0"), ro.ort_device("gpu:2"), ro.ort_device("cpu"))
          == ("gpu:0", "gpu:0", "gpu:2", "cpu"))
    import ast as _ast
    _srv_src = (ROOT / "src" / "flowocr" / "extract" / "ort_server.py").read_text(encoding="utf-8")
    _fn = next(n for n in _ast.parse(_srv_src).body if isinstance(n, _ast.FunctionDef) and n.name == "norm_device")
    _ns: dict = {}
    exec(compile(_ast.Module([_fn], []), "ort_server.norm_device", "exec"), _ns)   # 不 import ort_server：它顶层拉 onnxruntime
    check("ort_server 的设备口径和 ocr_args.ort_device 逐个一致（握手按字符串比，两份必须同口径）",
          all(_ns["norm_device"](x) == ro.ort_device(x) for x in ("cpu", "gpu", "gpu:0", "gpu:3", "GPU:1")))
    check("ORT 的 CUDA EP 按卡号建（device_id 跟着 --device），握手按归一后的设备比",
          'cuda_opts["device_id"] = int(a.device.split(":")[1])' in _srv_src
          and 'norm_device(h["device"]) != hello.get("device")' in _srv_src)
    check("要的卡不在就在便宜检查里拦（gpu:N 超出可见卡数）", "只看得到" in src2 and "gpu_blocker(args.device" in src2)
    check("认不出的 --device 解析时就报错（别静默按 GPU 跑）",
          raises(lambda: ro.config_of(["v.mp4", "--out", "o", "--device", "cuda"]), SystemExit)
          and raises(lambda: ro.check_device("gpu:x"), SystemExit))
    check("`auto` 不许直接喂给 ORT worker（要先试推理解析）", raises(lambda: ro.ort_device("auto"), ValueError))
    _cfg_auto = ro.config_of(["v.mp4", "--out", "o"])
    check("--device 默认 auto（计划 §7.1：不支持的卡回退 CPU），config 记请求的值",
          _cfg_auto["device"] == "auto" and ro.config_of(["v.mp4", "--out", "o", "--device", "GPU"])["device"] == "gpu")
    check("GPU / CPU 的产物互相复用（owner 2026-09-22 定噪音级，NOISE_EQUIV）：device 不同不算对不上",
          ro.config_differs({**_cfg_auto, "device": "gpu"}, _cfg_auto) == []
          and ro.config_differs({**_cfg_auto, "device": "cpu"}, {**_cfg_auto, "device": "gpu"}) == [])
    _res = {"ort_share_mem": False, "ort_max_sessions": 12, "rec_pre": "client", "ort_share": False}
    check("ORT 资源类旋钮互相复用（owner 2026-09-23：噪音级都复用）；改读法的 dw-anchor 照旧拦",
          ro.config_differs({**_cfg_auto, **_res}, _cfg_auto) == []
          and ro.config_differs({**_cfg_auto, "reuse_dw_anchor": False}, _cfg_auto) == ["reuse_dw_anchor"]
          and not (set(_res) & set(ro.ADDED_NOOP))
          and ro.config_differs({**_cfg_auto, "ort_cuda_graph": 4}, _cfg_auto) == ["ort_cuda_graph"])
    check("……但分得开 A/B 臂（写进 config，same_arm 不把 CPU 臂当成默认臂）",
          not ro.same_arm(["v.mp4", "--out", "a"], ["v.mp4", "--out", "b", "--device", "cpu"])
          and "device" not in ro.NON_PRODUCT and "device" not in ro.SCHEDULING)
    check("三处起 ORT 的地方都把**解析过的**设备传下去（rec / det 的 client + 多 worker 的共享服务）",
          src2.count("device=ort_device(device)") == 2 and '"--device", srv_dev' in src2
          and "srv_dev = ort_device(args.device if args.device != \"auto\"" in src2)   # 共享服务那处先判过 auto
    check("auto：便宜检查 -> GPU 上建模型 + 试推理；只有『GPU 不可用』那几类才退回 CPU，其余报错（release-plan F5）；参数错（SystemExit）不当成 GPU 不可用",
          "def resolve_device" in src2 and "trial_infer(models[0]" in src2 and 'build_models(args, "cpu")' in src2
          and "except Exception as exc:" in src2 and "if not ocr_args.gpu_unavailable(" in src2)
    _unavail = ["RuntimeError: CUDA error: no kernel image is available for execution on the device",
                "RuntimeError: ORT worker 起不来：…；它的 stderr 尾部：LoadLibrary failed with error 126 when trying to load onnxruntime_providers_cuda.dll",
                "RuntimeError: ORT worker 起不来：{'error': 'rec 的 provider 回落到 CPUExecutionProvider（这份 onnxruntime 有 CUDA EP 却没用上）'}",
                "OSError: CUDA driver version is insufficient for CUDA runtime version",
                'OSError: [WinError 126] Error loading "C:\\x\\cudnn64_9.dll" or one of its dependencies.',
                "RuntimeError: Failed to load library libonnxruntime_providers_cuda.so with error: libcuda.so.1: cannot open shared object file: No such file or directory"]
    _err = ["RuntimeError: ORT worker 报错：operation not permitted when stream is capturing",
            "RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB",
            "ValueError: 输入 120 MB 超过共享内存的输入区",
            "RuntimeError: ORT worker 报错：Error loading model from inference.onnx: invalid protobuf"]
    check("GPU 试推理的异常分类：架构不支持 / 库加载不了 / CUDA EP 没用上 / 驱动太旧 = 不可用（退回 CPU）；捕图失败、显存不够、别的错 = 报错",
          all(ro.gpu_unavailable(m) for m in _unavail) and not any(ro.gpu_unavailable(m) for m in _err),
          str([m for m in _unavail if not ro.gpu_unavailable(m)] + [m for m in _err if ro.gpu_unavailable(m)]))
    check("实际设备和回退原因写进 _meta（计划 §7.1：不用 auto 代替结果）",
          'meta["device_effective"]' in src2
          and 'meta["device_resolved"]' in src2 and 'meta["device_fallback"]' in src2)
    from flowocr.extract import ocr_parallel as _op2
    _dm = [{"device_resolved": "gpu", "device_fallback": None, "device_effective": {"det": "ort:CUDAExecutionProvider", "rec": "ort:CUDAExecutionProvider"},
            "advanced_us": 10, "requested_us": 10, "complete": True, "start_sec": 0, "end_sec": 1} for _ in range(2)]
    _dm2 = [dict(_dm[0]), {**_dm[1], "device_resolved": "cpu", "device_fallback": "x"}]
    _mm = _op2.merge_metas(_dm, {}, wall=1.0, cuts_sec=[0.5])
    _mm2 = _op2.merge_metas(_dm2, {}, wall=1.0, cuts_sec=[0.5])
    check("并行拼接带上各段的实际设备（父进程不建模型，不抄就丢）；各段不一致时逐段列出",
          _mm.get("device_effective") == _dm[0]["device_effective"] and _mm.get("device_resolved") == "gpu"
          and _mm2.get("device_resolved") == {"mixed": ["gpu", "cpu"]}, (_mm.get("device_effective"), _mm2.get("device_resolved")))
    import inspect
    check("OrtClient 收 device 并交给 worker", "device" in inspect.signature(ortclient.OrtClient.__init__).parameters)
    srv = (ROOT / "src" / "flowocr" / "extract" / "ort_server.py").read_text(encoding="utf-8")
    check("ort_server 按 --device 决定 provider（不再按『装没装 CUDA EP』自己挑）",
          '"--device"' in srv and 'cuda_ok = a.device != "cpu"' in srv)
    # ---- 阶段 2 只凭提取产物就能结算（计划 §3.1）：obs 那条路的帧率取 obs 的 src_fps，不开视频 ----
    # 回抠的命令行 09-26 去掉了：obs 那条路只在建轨末尾结算（settle_refine），开视频的路只在开发探针里
    import inspect as _inspect
    from flowocr.analyze import build_tracks as _bt
    settle_src = _inspect.getsource(_bt.settle_refine)
    check("阶段 2 按 obs 证据结算时参考帧率取 obs 的 _meta.src_fps、不开视频；obs 没记 src_fps 就不结算；"
          "**帧身份是旧的帧号（没有 frame_key）的 obs 要回抠时报错**（frame-pts 计划：重跑阶段 1；--refine off 照读）",
          'fps = float(meta["src_fps"])' in settle_src and 'not meta.get("src_fps")' in settle_src
          and 'meta.get("frame_key") != "t_us"' in settle_src)
    from flowocr.analyze import refine_boundaries as _rb
    check("开视频的离线回抠那一支删了（refine_ffmpeg / refine_sequential / measure、开发探针 refine_offline_probe）",
          not any(hasattr(_rb, n) for n in ("refine_ffmpeg", "refine_sequential", "measure", "obs_sample_grid"))
          and not (ROOT / "dev_tools" / "refine_offline_probe.py").exists())


@high_quality_default
def t_extract_debts() -> None:
    """提取层代码欠账（2026-09-26，followups「提取与推理」）：看得见几张卡、多组先取模型、裁不了的 region_crop 复用、
    回抠进程的等待与收尾、精确 seek 退半帧。"""
    print("\n## 提取层代码欠账")
    import threading
    from types import SimpleNamespace as _NS
    import time as _time
    from flowocr.extract import edge_proc as EP

    def proxy(stall: float):
        p = EP.EdgeProxy.__new__(EP.EdgeProxy)      # 不起子进程，只测等待判据
        p.cv, p.done_seq, p.error, p.stats, p.stall_sec = threading.Condition(), 0, None, None, stall
        p.work_progress = 0
        return p
    slow = proxy(0.4)

    def tick():                                      # 每 0.15 s 做完一批：总共等 1.2 s（> 0.4 s）但一直在前进
        for _ in range(8):
            _time.sleep(0.15)
            with slow.cv:
                slow.done_seq += 1
                slow.cv.notify_all()
    threading.Thread(target=tick, daemon=True).start()
    slow._wait(lambda: slow.done_seq >= 8, "等")
    stuck = proxy(0.4)
    t0 = _time.perf_counter()
    stuck._wait(lambda: stuck.done_seq >= 1, "等")
    stuck_dt = _time.perf_counter() - t0             # 只量这一步：判卡要等满 stall_sec、又不能一直等下去
    import os as _os
    from flowocr.extract import ocr_args as _OA
    saved = _os.environ.pop("CUDA_VISIBLE_DEVICES", None)
    try:
        smi = "GPU 0: NVIDIA GeForce RTX 5070 Ti (UUID: GPU-x)\n"
        got_n = [_OA.visible_gpu_count(smi), _OA.visible_gpu_count(smi * 2), _OA.visible_gpu_count("")]
        for v in ("1", "0,1", "", "-1"):
            _os.environ["CUDA_VISIBLE_DEVICES"] = v
            got_n.append(_OA.visible_gpu_count(smi * 4))
    finally:
        _os.environ.pop("CUDA_VISIBLE_DEVICES", None)
        if saved is not None:
            _os.environ["CUDA_VISIBLE_DEVICES"] = saved
    check("看得见几张卡：数 nvidia-smi -L 的 GPU 行；设了 CUDA_VISIBLE_DEVICES 按它数（nvidia-smi 不认它），空串 / -1 = 0 张",
          got_n == [1, 2, 0, 1, 2, 0, 0], got_n)
    import inspect as _insp
    from flowocr.extract import run_groups as _RG
    _ro2s = (ROOT / "src/flowocr/extract/run_ocr2.py").read_text(encoding="utf-8")
    # 2026-10 去掉 Paddle：原来这里还要先取 Paddle 的官方模型（prefetch_paddle_models）；ORT 的模型由共享服务在父进程里取
    check("run_groups 并行起多组之前在父进程起共享服务、det / rec 两个模型都先取好（首跑时几组子进程同时取同一份模型会整批失败）",
          "R.start_ort_services(args" in _insp.getsource(_RG.main)
          and 'want = [("rec", onnx_path(args, "rec")), ("det", onnx_path(args, "det", srv_dev))]' in _ro2s)
    import json as _json
    from flowocr.extract import ocr_complete as _OC
    with tempfile.TemporaryDirectory() as rd:
        rj = Path(rd) / "r.json"
        rj.write_text(_json.dumps({"groups": [{"name": "g", "rects": [{"box": [0, 50, 100, 100], "neg": False}]}]}),
                      encoding="utf-8")
        rargv = ["x.mp4", "--out", "y.jsonl", "--regions", str(rj)]

        def crop_reusable(meta_extra: dict, argv_extra=()) -> bool:
            p = Path(rd) / "o.jsonl"
            cfg = _OA.config_of(rargv)                   # 默认 --region-crop（给了 --regions 就开）
            p.write_text(_json.dumps({"_meta": {"complete": True, "timebase": "pts", "frame_key": "t_us",
                                                "config": cfg, "src_fps": 60.0, "nominal_fps": 60.0, "sample_clock": [2, 1],
                                                "aux_clock": [60, 1, 2, 1], **meta_extra}}) + "\n",
                         encoding="utf-8")
            return _OC.obs_reusable(p, [*rargv, *argv_extra])[0]
        off = {"region_crop_off": "组范围的外接矩形就是全屏（或某一时段全屏），没得裁"}
        check("--region-crop 裁不了（_meta.region_crop_off）的产物按实际比：--no-region-crop 复用它；真裁了的照旧不混用",
              crop_reusable(off, ["--no-region-crop"]) and crop_reusable(off)
              and not crop_reusable({"region_crop": [0, 0, 100, 50]}, ["--no-region-crop"])
              and crop_reusable({"region_crop": [0, 0, 100, 50]}))
    fin = proxy(0.3)
    fin.last_seq, fin.wait_sec = 4, 0.0
    fin._send = lambda msg: None
    fin.child = _NS(close=lambda wait=0: None)

    def backlog_then_finalize():                     # 积压的 4 批按进度做完，再"算结尾窗"0.8 s（> stall_sec）才交统计
        for _ in range(4):
            _time.sleep(0.1)
            with fin.cv:
                fin.done_seq += 1
                fin.cv.notify_all()
        _time.sleep(0.8)
        with fin.cv:
            fin.stats = {"segments": 1}
            fin.cv.notify_all()
    fin.th = threading.Thread(target=backlog_then_finalize, daemon=True)
    fin.th.start()
    fin_stats = fin.finish(99)
    check("回抠进程收尾分两段：积压按进度等，批号到头之后的结尾窗 / 汇总给固定宽限（没有进度信号，按 stall_sec 判会误伤）",
          fin.error is None and fin_stats.get("segments") == 1, fin.error)
    check("回抠进程的等待按进度判卡（同解码分片）：一直在前进就不判，批号不动 stall_sec 才判",
          slow.error is None and slow.done_seq == 8 and stuck.error is not None and 0.35 <= stuck_dt < 2.0,
          (slow.error, stuck.error, round(stuck_dt, 3)))

    from flowocr.extract import framesource as fsx
    from flowocr.extract.framegrid import Axis, SampleClock, Window
    # 精确 seek 落在起点之前：毫秒量化 pts 的帧（比目标点早零点几毫秒）不能被 seek 丢掉（yuka-f5 14843 s，--fps 2.2）。
    # 现在窗口起点是桶边界 T_a − δ，seek 再退 1 ms：桶的第一帧要么被 seek 剪掉前一帧、算新桶，要么前一帧进了 select 被范围挡掉
    _w22 = Window.of(SampleClock(2.2), 14843.183, 0)
    ms = fsx.build_ffmpeg_cmd("v.mp4", window=_w22, axis=Axis((1, 16000)))
    blk = fsx.build_ffmpeg_cmd("v.mp4", window=_w22, axis=Axis((1, 16000)), block=(None, 14843 * 16000 + 20000))
    ss = float(ms[ms.index("-ss") + 1])
    check("窗口起点吸附到目标点、精确 seek 落在 T_a − δ − 1 ms：盖得住早了不到 1 ms 的起点帧；第一块同一个 seek",
          _w22.a == 32655 and abs(ss - (float(SampleClock(2.2).start_sec(32655)) - 0.0020005)) < 1e-6
          and float(blk[blk.index("-ss") + 1]) == ss, (ss, _w22))


def t_recover_batch() -> None:
    """回补跨链并批（2026-09-26）：同一帧里几条链一起按层二分，读的框、写回的文本和逐链做完全一样，只是每层合成一次发。"""
    print("\n## 回补跨链并批")
    from flowocr.extract import reuse_v2 as RV

    truth = {f"c1-{j}": ("A" if j < 4 else "B") for j in range(7)}
    truth.update({"c2-0": "X", "c2-1": "Y", "c2-2": "Y"})

    def setup():
        v = RV.ReuseV2.__new__(RV.ReuseV2)
        v.calls = []
        v.rec_one = None
        v.rec_many = lambda crops: (v.calls.append(list(crops)), [(truth[c], 0.9) for c in crops])[1]
        p1 = [[j, {"text": "A", "conf": 0.9, "reused": True}, f"c1-{j}"] for j in range(7)]
        p2 = [[j, {"text": "X", "conf": 0.9, "reused": True}, f"c2-{j}"] for j in range(3)]
        return v, [RV.RecoverTask(("A", 0.9), ("B", 0.9), p1), RV.RecoverTask(("X", 0.9), ("Y", 0.9), p2)], (p1, p2)

    def run(v, groups):
        for g in groups:
            v._run_tasks(g)
            for t in g:
                t.apply()

    vs, ts, ps = setup()
    run(vs, [ts[:1], ts[1:]])
    vj, tj, pj = setup()
    run(vj, [tj])
    rows = lambda pp: [[r[1]["text"] for r in p] for p in pp]      # noqa: E731
    res = lambda tt: [(t.reads, t.changed) for t in tt]             # noqa: E731
    check("回补跨链并批：两条链一起二分，读的框、写回的文本、读数和改没改历史都和逐链做一样；每层只发一次（调用数 = 最深那条链的层数）",
          res(tj) == res(ts) and rows(pj) == rows(ps) == [["A"] * 4 + ["B"] * 3, ["X", "Y", "Y"]]
          and sorted(c for call in vj.calls for c in call) == sorted(c for call in vs.calls for c in call)
          and len(vj.calls) == max(sum(1 for call in vs.calls if call[0].startswith(p)) for p in ("c1", "c2")),
          (res(tj), res(ts), vj.calls, vs.calls))
    # 改没改历史对着发起时的文本比（不是对着中途被覆盖过的行）：只差标点的读数不算改
    pp = [[j, {"text": "AB。", "conf": 0.9, "reused": True}, j] for j in range(4)]
    t = RV.RecoverTask(("AB。", 0.9), ("XY", 0.9), pp)
    reads = {0: "AB", 1: "AB、", 2: "XY", 3: "XY"}
    while (cs := t.next_layer()):
        t.feed([(reads[c], 0.9) for c in cs])
    t.apply()
    check("二分只差标点不算改历史：changed 只因真变了的行成立；中点行换成这次的读数并标 recovered",
          t.changed and [r[1]["text"] for r in pp] == ["AB。", "AB、", "XY", "XY"]
          and pp[1][1].get("recovered") and "reused" not in pp[1][1], [r[1] for r in pp])


def t_recover_async() -> None:
    """回补异步（`--recover-async`，rec-reads 计划的 B）：二分交给池子逐层推进，主线程不等；
    没做完之前那一帧和之后的回抠批次扣着不送（最多 `hold_max` 个），落盘不越过任务会改的行、
    要等的回抠批还扣着时先送出去。rec 的读数只由裁剪决定时，产物、回抠收到的批次（含作废标记）和回补计数都要和同步回补逐项相同。"""
    print("回补异步")
    import io
    import json
    import random as _rnd

    import numpy as np

    from flowocr.extract import edge_refine as ER
    from flowocr.extract import ocr_args
    from flowocr.extract.reuse_v2 import ReuseV2

    NB, NF = 3, 160
    boxes = [[10, 10 + 30 * k, 90, 28 + 30 * k] for k in range(NB)]
    polys = [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]] for b in boxes]
    gray = np.zeros((120, 120), np.uint8)
    rng0 = _rnd.Random(11)
    change = [sorted(rng0.sample(range(1, NF), 9)) for _ in range(NB)]

    def truth(k, seq):
        return "T%d-%d" % (k, sum(seq >= c for c in change[k]))

    def read(crop):
        return truth(int(crop[0, 0, 1]), int(crop[0, 0, 0]) + 256 * int(crop[0, 0, 2])), 0.9

    class Sink:
        def __init__(self, v):
            self.v, self.seen, self.bad_wait, self.sent, self.uid = v, [], 0, -1, {}

        def u(self, k):                                  # 链 uid 是全局计数，两趟之间按出现顺序重新编号
            return self.uid.setdefault(k, len(self.uid))

        def sample(self, seq, t_us, items, ended, stale=()):
            self.seen.append((seq, [(self.u(it[0]), it[3], it[4]) for it in items], [(self.u(e[0]), e[3]) for e in ended],
                              sorted(self.u(k) for k in stale)))
            self.sent = seq

        def settled_by(self, seq):
            return seq + ER.MAX_OPEN_SAMPLES + 1

        def ready(self, k):                              # 假回抠收到就做完
            return k <= self.sent

        def wait_batch(self, k):
            # 要等的批还扣在主线程这边 = 互等（真回抠会一直等下去）
            self.bad_wait += any(b["st"]["seq"] <= k for b in self.v.held_batches)

    class Tasks:
        """假池子：任务每帧以概率 p 推进一层；`wait` 把要等的推完。"""
        def __init__(self, rng, p):
            self.rng, self.p, self.live, self.cs = rng, p, [], {}

        def submit(self, t):
            self.cs[id(t)] = t.next_layer()
            self.live.append(t)

        def step(self, t):
            t.feed([read(c) for c in self.cs[id(t)]])
            self.cs[id(t)] = t.next_layer()

        def tick(self):
            for t in list(self.live):
                if self.rng.random() < self.p:
                    self.step(t)
            self.live = [t for t in self.live if not t.done]

        def wait(self, ts):
            for t in ts:
                while not t.done:
                    self.step(t)
            self.live = [t for t in self.live if not t.done]

    def run(mode, seed, lag=3, p=0.3, flush_lag=0):
        args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--no-refine-fused", "--reuse-cache-mb", "64",
                                    "--flush-lag", str(flush_lag)])
        rng = _rnd.Random(seed)
        corr = {"v": 1.0}
        v = ReuseV2(args, lambda a, b: corr["v"], lambda a, b: (0, 0), read)
        v.rec_many = lambda cs: [read(c) for c in cs]
        sink = Sink(v)
        v.edge = sink
        pool = None
        if mode == "async":
            pool = Tasks(_rnd.Random(seed + 1), p)
            v.submit_task, v.wait_tasks = pool.submit, pool.wait
        fh = io.StringIO()
        win, bad_books, held_max, n_rec = [], 0, 0, 0
        for seq in range(NF):
            corr["v"] = 1.0 if rng.random() < 0.85 else 0.5
            dec, todo, assign = v.decide(seq, gray.copy(), boxes)

            def crop(i, _s=seq):
                return np.dstack([np.full((18, 60), _s % 256, np.uint8), np.full((18, 60), i, np.uint8),
                                  np.full((18, 60), _s // 256, np.uint8)])
            st = v.commit_stage1(seq, seq * 500_000, boxes, polys, list(dec) + [(i, "", 0.0, 0) for i in todo],
                                 set(todo), assign, crop, {}, False)
            win.append((st, {i: read(crop(i)) for i in todo}))
            if pool is not None:
                pool.tick()
            while len(win) > lag:
                s_, tx = win.pop(0)
                n_rec += v.commit_stage2(s_, tx, fh)
            held_max = max(held_max, len(v.held_batches))
            real = sum(int(pnd[2].nbytes) for c in (*v.live, *v.held) for pnd in c.pending)
            lent = sum(t.cache_bytes for b in v.held_batches for _, t in b["jobs"])
            book = sum(c.cache_bytes for c in (*v.live, *v.held))
            bad_books += book != real or v.cache != book + lent + sum(v.reserved.values())
        for s_, tx in win:
            n_rec += v.commit_stage2(s_, tx, fh)
        n_rec += v.finish_recover()
        v.flush_all(fh)
        rows = [json.loads(x) for x in fh.getvalue().splitlines()]
        return dict(rows=rows, seen=sink.seen, stats={k: v.stats[k] for k in ("recover_reads", "recover_events", "edge_stale")},
                    n_rec=n_rec, bad_books=bad_books, held_max=held_max, bad_wait=sink.bad_wait, cache=v.cache,
                    waits=v.stats["recover_waits"], hold=v.hold_max)

    details, base = [], run("sync", 0)
    for seed in range(12):
        a, b = run("sync", seed), run("async", seed)
        ok = (a["rows"] == b["rows"] and a["seen"] == b["seen"] and a["stats"] == b["stats"]
              and a["n_rec"] == b["n_rec"] == a["stats"]["recover_reads"] and a["cache"] == b["cache"])
        details.append(dict(seed=seed, ok=ok, held=b["held_max"], waits=b["waits"], books=b["bad_books"],
                            wait=b["bad_wait"], cache=b["cache"], hold=b["hold"]))
    still = run("async", 3, p=0.0)                     # 任务自己从不推进：只靠扣满了 / 落盘 / 收尾时主线程等
    check("回补异步：12 组随机序列下产物逐行、回抠收到的批次（帧序、事件、作废标记）、回补计数都和同步回补相同",
          all(d["ok"] for d in details) and base["stats"]["recover_events"] > 5,
          ([d for d in details if not d["ok"]], base["stats"]))
    check("回补异步：扣住的回抠批次从不超过 hold_max（默认 8，小于落盘等回抠的距离 9）；缓存的账逐帧对得上（任务借走的也算）、"
          "收尾时和同步回补剩的一样（任务借走的都还回来了）",
          all(d["held"] <= d["hold"] == 8 and d["books"] == 0 for d in details)
          and max(d["held"] for d in details) >= 2 and still["held_max"] <= 8 and still["bad_books"] == 0,
          (details, still["held_max"]))
    check("回补异步：任务从不自己推进时也不卡死（扣满了主线程等最老的那批、插队），产物照旧和同步相同；"
          "落盘等回抠时要等的批从来不扣在这边",
          still["rows"] == run("sync", 3)["rows"] and still["waits"] > 0 and still["bad_wait"] == 0
          and all(d["wait"] == 0 for d in details), (still["waits"], still["bad_wait"]))
    fl = [(run("sync", s_), run("async", s_, flush_lag=8), run("async", s_, lag=20, flush_lag=8)) for s_ in range(4)]
    check("回补异步 + 推迟落盘（--flush-lag 8）、窗口 4 / 21：产物、回抠批次都和同步相同，推迟时等的批也从不扣在这边",
          all(a["rows"] == b["rows"] == c["rows"] and a["seen"] == b["seen"] == c["seen"] and b["bad_wait"] == c["bad_wait"] == 0
              for a, b, c in fl), [(b["bad_wait"], c["bad_wait"]) for _, b, c in fl])
    args = ocr_args.parse_args(["dummy.mp4", "--out", "x.jsonl", "--refresh-every", "4"])
    check("hold_max 跟着落盘的距离走：horizon 变小时扣得更少，最小 0（= 当场就等，退回同步的节奏）",
          ReuseV2(args, None, None, None).hold_max == max(0, min(ER.RECOVER_HOLD, 4 + 16 + 2 - ER.MAX_OPEN_SAMPLES - 2)))


def t_recpool_tasks() -> None:
    """`RecPool.submit_task` / `wait_tasks`（回补异步）：任务各层和普通读一起排队、由发批线程逐层推进到做完，
    结果和同步二分一样；`wait_tasks` 让剩下的层插队（膝点再高也发）；任务里的异常带回主线程。"""
    print("RecPool 回补任务")
    import numpy as np

    from flowocr.extract.recpool import RecPool
    from flowocr.extract.reuse_v2 import RecoverTask

    class Rec:
        grid = 320

        def predict(self, crops, batch_size=1):
            return [{"rec_text": "A" if int(c[0, 0, 0]) < 5 else "B", "rec_score": 0.9} for c in crops]

    def task():
        pend = [[j, {"text": "A", "conf": 0.9, "reused": True}, np.full((20, 60, 3), j, np.uint8)] for j in range(9)]
        return RecoverTask(("A", 0.9), ("B", 0.9), pend), pend

    pool = RecPool([Rec()], 16, 1)
    t1, p1 = task()
    t2, _p2 = task()
    pool.submit_task(t1)
    pool.submit_task(t2)
    ids = pool.new_ids(1)
    pool.submit([(ids[0], np.full((20, 60, 3), 7, np.uint8))])
    got = pool.collect(ids)
    pool.wait_tasks([t1, t2])
    t1.apply()
    t2.apply()
    ref, pr = task()
    while (cs := ref.next_layer()):
        ref.feed([("A" if int(c[0, 0, 0]) < 5 else "B", 0.9) for c in cs])
    ref.apply()
    pool.close()
    check("池子逐层推进回补任务到做完：读数、改没改历史、写回的文本和同步二分一样；普通读照常对回去；请求号表清干净",
          t1.done and t2.done and (t1.reads, t1.changed) == (t2.reads, t2.changed) == (ref.reads, ref.changed)
          and [r[1]["text"] for r in p1] == [r[1]["text"] for r in pr] == ["A"] * 5 + ["B"] * 4
          and got[ids[0]][0] == "B" and not pool.owner and not pool.task_ids and not pool.prio,
          (t1.reads, ref.reads, [r[1]["text"] for r in p1], pool.owner, pool.prio))
    pool = RecPool([Rec()], 16, 99)                          # 膝点高到永远不自发：只有插队才发
    t3, _ = task()
    pool.submit_task(t3)
    pool.wait_tasks([t3])
    pool.close()
    check("wait_tasks：剩下的请求和以后各层都插队，膝点再高也推进到做完", t3.done and t3.reads == ref.reads, t3.reads)

    class Bad(RecoverTask):
        def feed(self, got):
            raise ValueError("任务炸了")

    pool = RecPool([Rec()], 16, 1)
    t4 = Bad(("A", 0.9), ("B", 0.9), [[0, {"text": "A"}, np.zeros((20, 60, 3), np.uint8)],
                                      [1, {"text": "A"}, np.zeros((20, 60, 3), np.uint8)]])
    pool.submit_task(t4)
    try:
        pool.wait_tasks([t4])
        err = "没抛"
    except ValueError as exc:
        err = str(exc)
    check("发批线程里推进任务时的异常带回主线程（wait_tasks 抛出来，不是等到 stall_sec）", err == "任务炸了", err)


def t_quality_tiers() -> None:
    """精度档位 `--quality`（overlay-quality-lang 计划第 2 件）：只填三个参数的默认值、显式给的优先；档位名不进 config
    （现成产物照旧复用）；`_meta.quality` 按生效值反推；开发驱动都显式带 `--quality high` 且在臂参数之前。"""
    print("精度档位")
    import re

    from flowocr.extract import ocr_args as OA
    base = ["v.mp4", "--out", "x.jsonl"]
    cfg = OA.config_of(base)
    check("不给 --quality 就是 DEFAULT_QUALITY；档位名不进 config（没有这个键的旧产物照旧对得上）",
          "quality" not in cfg and cfg == OA.config_of(base + ["--quality", OA.DEFAULT_QUALITY]))
    hi, de, fa = (OA.config_of(base + ["--quality", q]) for q in ("high", "default", "fast"))
    check("三档：high = 采样 2 / 辅助流 60 / 缩放 0.35；default 辅助流 30；fast 采样 1、辅助流 15、缩放 0.25",
          (hi["fps"], hi["aux_max_fps"], hi["refine_scale"]) == (2.0, 60.0, 0.35)
          and (de["fps"], de["aux_max_fps"], de["refine_scale"]) == (2.0, 30.0, 0.35)
          and (fa["fps"], fa["aux_max_fps"], fa["refine_scale"]) == (1.0, 15.0, 0.25)
          and {k for k in hi if hi[k] != de[k]} == {"aux_max_fps"})
    check("显式给的参数优先于档位；后给的 --quality 盖掉先给的（驱动把 high 放在臂参数前面靠的就是这个）",
          OA.config_of(base + ["--quality", "default", "--aux-max-fps", "60"]) == hi
          and OA.config_of(base + ["--quality", "high", "--quality", "default"]) == de)
    qa = lambda *a: OA.quality_of(OA.parse_args(base + list(a)))           # noqa: E731
    check("_meta.quality 按生效值反推：正好是哪档记哪档；显式改了某个参数对不上任何档记 custom；关了回抠记 custom",
          qa() == OA.DEFAULT_QUALITY and qa("--quality", "fast") == "fast"
          and qa("--quality", "high", "--aux-max-fps", "30") == "default"
          and qa("--quality", "high", "--aux-max-fps", "45") == "custom"
          and qa("--no-refine-fused") == "custom")
    check("辅助桶：60 fps 素材上 high 和 default 不同（不互相复用）；30 fps 素材上一样",
          OA.aux_clock(60.0, 2.0, 60.0) != OA.aux_clock(60.0, 2.0, 30.0)
          and OA.aux_clock(30.0, 2.0, 60.0) == OA.aux_clock(30.0, 2.0, 30.0))
    drivers = {"sampleset.sh": 2, "run_full_ocr.sh": 1, "run_gamestream_ocr.sh": 1, "regions_run.sh": 1, "ocr_ab.sh": 1, "nsys_server.sh": 1}
    bad = []
    for name, n in drivers.items():
        txt = (ROOT / "dev_tools" / name).read_text(encoding="utf-8")
        hits = [ln for ln in txt.splitlines() if "--quality high" in ln and not ln.lstrip().startswith("#")]
        if len(hits) != n or any(re.search(r"OCR_ARGS[^\n]*--quality high", ln) for ln in hits):
            bad.append(name)
    calls = [p.name for p in (ROOT / "dev_tools").glob("*.sh")
             if re.search(r"flowocr\.extract\.(run_ocr2|run_groups)", p.read_text(encoding="utf-8"))]
    check("开发驱动：调阶段 1 的每个都显式带 --quality high，放在 $OCR_ARGS / 臂参数之前；ocr_ab 加在臂参数串的源头"
          "（arm_check、ocr_complete --argv 和真正的调用是同一份）",
          not bad and set(calls) <= set(drivers), (bad, calls))


def t_ocr_lang() -> None:
    """识别语言 `--ocr-lang`（overlay-quality-lang 计划第 3 件）：语言 -> 模型表齐全、钉了提交号和 sha256；`ocr_lang` 进复用判据
    （旧产物按 zh 算）；和 `--rec-onnx` 冲突当场报错；auto 只在监督者 / run_groups 判一次，worker 没拿到结果就报错；判的规则。"""
    print("识别语言")
    import os
    from flowocr import models
    from flowocr.extract import langprobe as LP
    from flowocr.extract import ocr_args as OA
    from flowocr.extract import supervisor as SV
    from flowocr.extract.run_ocr2 import lang_probe, ocr_lang
    base = ["v.mp4", "--out", "x.jsonl"]
    check("语言表：--ocr-lang 的每个具体语言都有模型，另下的三个钉了 40 位提交号、onnx 和 yml 的 sha256、融 argmax",
          set(OA.OCR_LANGS) - {"auto"} == set(models.LANG_REC)
          and all(len(models.MODELS[n].rev) == 40 and len(models.MODELS[n].files.get("inference.onnx", "")) == 64
                  and len(models.MODELS[n].files.get("inference.yml", "")) == 64 and models.MODELS[n].fuse_argmax
                  for n in ("rec-ko", "rec-ru", "rec-th")) and models.DEFAULT == ("rec", "det"))
    cz, ck = OA.config_of(base), OA.config_of(base + ["--ocr-lang", "ko"])
    check("ocr_lang 进 config、按字面记（auto 就是 auto）；加键之前的旧产物按 zh 算（ADDED_NOOP），换语言不复用",
          cz["ocr_lang"] == "zh" and OA.config_of(base + ["--ocr-lang", "auto"])["ocr_lang"] == "auto"
          and OA.ADDED_NOOP.get("ocr_lang") == "zh" and OA.config_differs({k: v for k, v in cz.items() if k != "ocr_lang"}, cz) == []
          and OA.config_differs(cz, ck) == ["ocr_lang"])
    check("--rec-onnx 和非 zh 的 --ocr-lang 一起给：当场报错（谁优先说不清）",
          raises(lambda: OA.parse_args(base + ["--rec-onnx", "my.onnx", "--ocr-lang", "ko"]), SystemExit)
          and not raises(lambda: OA.parse_args(base + ["--rec-onnx", "my.onnx"])))
    check("监督者认命令行里最后一个 --ocr-lang（同 argparse），两种写法都认",
          SV.wants_auto(["v", "--ocr-lang", "auto"]) and SV.wants_auto(["v", "--ocr-lang=auto"])
          and not SV.wants_auto(["v", "--ocr-lang", "auto", "--ocr-lang", "ko"]) and not SV.wants_auto(["v"]))
    old = os.environ.pop(SV.OCR_LANG_ENV, None)
    try:
        a_auto = OA.parse_args(base + ["--ocr-lang", "auto"])
        no_env = raises(lambda: lang_probe(a_auto), SystemExit)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.json"
            f.write_text('{"lang": "ko", "why": "x"}', encoding="utf-8")
            os.environ[SV.OCR_LANG_ENV] = str(f)
            got = ocr_lang(a_auto), lang_probe(a_auto)["lang"], ocr_lang(OA.parse_args(base + ["--ocr-lang", "th"]))
    finally:
        os.environ.pop(SV.OCR_LANG_ENV, None)
        if old is not None:
            os.environ[SV.OCR_LANG_ENV] = old
    check("worker：auto 读监督者探好的结果文件选语言；没有结果（没经监督者）就报错，不自己探；点名的语言不看它",
          no_env and got == ("ko", "ko", "th"), got)
    check("判语言：非默认要比默认高出 MARGIN 才选它；纯英文这类差不多的留在 zh；读出的字太少判不出用 zh；打分只算置信度 ≥ CONF_MIN 的框、字数不算空白",
          LP.decide({"zh": (100.0, 120), "ko": (400.0, 420), "ru": (90.0, 110)})[0] == "ko"
          and LP.decide({"zh": (100.0, 120), "ko": (110.0, 125)})[0] == "zh"
          and LP.decide({"zh": (5.0, 6), "ko": (9.0, 10)})[0] == "zh"
          and LP.frame_times(0, 30, 3) == [5.0, 15.0, 25.0]
          and LP.score([{"rec_text": "ab c", "rec_score": 0.9}, {"rec_text": "乱码乱码", "rec_score": LP.CONF_MIN - 0.01}]) == (0.9 * 3, 3))


@as_windows
def t_trt_backend() -> None:
    """TensorRT 后端接进推理服务（TRT 后端计划第 4 步）：session 池的回退计数、启动自检、池子大小、`--backend` 在客户端的判定、复用判据。
    全离线：假 session、假参考输出；真引擎的部分（缓存在时起服务 `engines/` 不多文件）在第 5 步的验证里跑。"""
    print("TensorRT 后端")
    import ast as _ast
    import contextlib
    import io
    import threading
    import types
    from unittest import mock

    import numpy as np

    from flowocr.extract import ocr_args as oa
    from flowocr.extract import trt_engine as E

    class Sess:
        def __init__(self, fn, fail=False):
            self.fn, self.fail, self.calls = fn, fail, 0

        def get_inputs(self):
            return [type("I", (), {"name": "x"})()]

        def run(self, _out, feed):
            self.calls += 1
            if self.fail:
                raise RuntimeError("enqueue failed")
            return self.fn(feed["x"])

    fb_calls = []

    def fallback(x):
        fb_calls.append(x.shape)
        return ["cuda"]

    p = E.Pool("rec", [Sess(lambda x: ["trt"])])
    ok = p.run(np.zeros((4, 3, 48, 320), np.float32), fallback)[0] == ["trt"]
    oop = p.run(np.zeros((32, 3, 48, 320), np.float32), fallback)[0] == ["cuda"]
    bad = E.Pool("det", [Sess(None, fail=True)])
    err = bad.run(np.zeros((1, 3, 544, 960), np.float32), fallback)[0] == ["cuda"]
    again = bad.run(np.zeros((1, 3, 544, 960), np.float32), fallback)[0] == ["cuda"]
    check("TRT 池子：profile 里的形状走 TRT；超 profile（批 32）退回 CUDA EP 记 oop；TRT 报错退回、记 err 和第一次的错，session 放回池子（下一次还能领）",
          ok and oop and err and again and (p.oop, p.err, bad.oop, bad.err) == (1, 0, 0, 2) and "enqueue failed" in bad.first_err
          and bad.free.qsize() == 1 and len(fb_calls) == 3, (p.oop, p.err, bad.err, fb_calls))
    check("profile 边界：det 32×32 / 4×960×960 在里面，31 宽、批 5（--det-batch 超过默认 4）、rec 宽 3520 在外面",
          E.Pool("det", [Sess(None)]).fits((1, 3, 32, 32)) and E.Pool("det", [Sess(None)]).fits((4, 3, 960, 960))
          and not E.Pool("det", [Sess(None)]).fits((1, 3, 31, 64)) and not E.Pool("det", [Sess(None)]).fits((5, 3, 544, 960))
          and not p.fits((1, 3, 48, 3520)))
    gate, inside = threading.Event(), []

    def slow(x):
        inside.append(1)
        gate.wait(5)
        return ["trt"]

    two = E.Pool("rec", [Sess(slow), Sess(slow)])
    th = [threading.Thread(target=two.run, args=(np.zeros((1, 3, 48, 320), np.float32), fallback)) for _ in range(2)]
    for t in th:
        t.start()
    for _ in range(100):
        if len(inside) == 2:
            break
        threading.Event().wait(0.02)
    both = len(inside) == 2
    gate.set()
    for t in th:
        t.join()
    check("池子里两个 session 时两个调用线程同时在跑（同一个 TRT session 上是串行的，所以要池子）", both)

    # 自检：参考输出只存不同的那几张（批里第 i 张 = 第 i % 3 张），对得上返回空串，算错的引擎报出哪个形状
    def fake_model(x):
        m = x.mean(axis=1, keepdims=True)
        return [1 / (1 + np.exp(-m))]

    with tempfile.TemporaryDirectory() as d:
        ref = Path(d) / "det.ref.npz"
        ins = E.check_inputs("det")
        np.savez_compressed(ref, **{f"s{j}_o0": fake_model(x[: min(len(x), 3)])[0] for j, x in enumerate(ins)})
        good = E.selfcheck(Sess(fake_model), "det", ref)
        broken = E.selfcheck(Sess(lambda x: [fake_model(x)[0] * 0 + 1.0]), "det", ref)
        jitter = E.selfcheck(Sess(lambda x: [fake_model(x)[0] + 0.03]), "det", ref)
    check("启动自检：输出对得上 CPU 参考时过；抖动级（全图差 0.03）照样过；算错的引擎（概率图全是 1）不过、说出哪个形状",
          good == "" and jitter == "" and "(1, 3, 32, 32)" in broken and "CPU 参考" in broken, (good, jitter, broken))
    with tempfile.TemporaryDirectory() as d:
        r0 = E.ref_path(Path(d), "rec", E.CHECK)
        with mock.patch.dict(E.PROFILES, {"rec": ("x:1x3x48x320", "x:4x3x48x320", "x:16x3x48x2560")}):
            r1 = E.ref_path(Path(d), "rec", E.CHECK)
    check("自检参考的文件名随 profile 变（改了 profile 不会拿旧参考判自检不过、永久退回 CUDA EP）", r0 != r1 and r0.name.startswith("rec_"), (r0.name, r1.name))
    check("自检输入是 profile 的 min / opt / max 三个形状（按形状挑核的错只查一个查不出）",
          [x.shape for x in E.check_inputs("rec")] == [s for spec in E.PROFILES["rec"] for s in E.profile_shapes(spec)]
          and E.CHECK.is_file())

    # 池子大小：不 import ort_server（顶层拉 onnxruntime），从源码里取常量和解析函数
    srv = (ROOT / "src" / "flowocr" / "extract" / "ort_server.py").read_text(encoding="utf-8")
    nodes = [n for n in _ast.parse(srv).body if (isinstance(n, _ast.Assign) and any(getattr(t, "id", "") == "TRT_SESSIONS" for t in n.targets))
             or (isinstance(n, _ast.FunctionDef) and n.name == "parse_sizes")]
    ns: dict = {}
    exec(compile(_ast.Module(nodes, []), "ort_server", "exec"), ns)
    check("TRT session 池子：det、rec 默认各 1 个（owner 2026-10-16：rec 2 个墙钟持平、多 1 GB 显存）；--trt-sessions 能改",
          ns["TRT_SESSIONS"] == {"det": 1, "rec": 1}
          and ns["parse_sizes"]("rec=2") == {"det": 1, "rec": 2} and ns["parse_sizes"]("") == ns["TRT_SESSIONS"])

    # 客户端这一侧的判定（run_ocr2.trt_plan）：模型路径换成假的，不碰网络
    from flowocr.extract import run_ocr2 as R
    from flowocr import trt as T

    def plan(argv, have=True, ort_why="", old=""):
        R._trt_plan.cache_clear()
        args = oa.parse_args(["v.mp4", "--out", "o.jsonl", *argv])
        with mock.patch("flowocr.models.path", lambda k: f"M/{k}.onnx"), mock.patch.object(T, "have", lambda m, deep=False: have), \
                mock.patch.object(T, "ort_compatible", lambda: ort_why), mock.patch("flowocr.models.fp16_path", lambda k: f"M/{k}16.onnx"), \
                mock.patch.object(T, "stale_install", lambda: old):
            return R.trt_plan(args), R.ort_server_args(args, "gpu"), R.ort_server_args(args, "cpu"), R.onnx_path(args, "det", "gpu:0")

    (got, gpu_args, cpu_args, det_cuda) = plan([])
    models_ = [gpu_args[i + 1] for i, a in enumerate(gpu_args) if a == "--trt-model"]
    check("--backend auto、装了库：det / rec 都走 TRT，引擎从官方 fp32 图建（det 的 CUDA EP 那份仍是半精度派生图，退回时用）；CPU 上不给 TRT 参数",
          got["why"] == "" and models_ == ["det=M/det.onnx", "rec=M/rec.onnx"] and det_cuda == "M/det16.onnx"
          and "--trt-precision" in gpu_args and gpu_args[gpu_args.index("--trt-precision") + 1] == "fp32"
          and not any(a.startswith("--trt") for a in cpu_args), (got, gpu_args))
    check("没装库 / ORT 对不上 / --backend cuda / 全是自带模型：不给 TRT 参数，原因留着进 _meta.backend",
          "没装" in plan([], have=False)[0]["why"] and plan([], ort_why="onnxruntime 9.9 不对")[0]["why"].startswith("onnxruntime")
          and plan(["--backend", "cuda"])[0]["why"] == "--backend cuda"
          and "自带" in plan(["--det-onnx", "a.onnx", "--rec-onnx", "b.onnx"])[0]["why"]
          and not plan(["--backend", "cuda"])[1].count("--trt-model"))
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        stale = plan([], have=False, old="10.9.0.1")[0]["why"]
        quiet = plan([], have=False)[0]["why"]
    check("--backend auto、只装着别的 TensorRT 版本（升级 flowocr 后）：原因写明要重装，并打警告；什么都没装时不打",
          "10.9.0.1" in stale and "remove" in stale and err.getvalue().count("⚠") == 1 and "没装" in quiet, err.getvalue())
    one = plan(["--rec-onnx", "b.onnx", "--trt-precision", "fp16"])[1]
    check("只有 rec 自带：det 照样走 TRT、rec 走 CUDA EP；--trt-precision 传到服务",
          [one[i + 1] for i, a in enumerate(one) if a == "--trt-model"] == ["det=M/det.onnx"] and one[one.index("--trt-precision") + 1] == "fp16")
    R._trt_plan.cache_clear()

    meta: dict = {}
    fake = type("C", (), {"trt": {"version": "10.16.1.11", "models": {"det": {"backend": "trt", "engine": "det_x", "onnx": "M/det.onnx"}}}})()
    with mock.patch.object(R, "trt_plan", lambda args: {"server_args": ["--trt-model", "det=M/det.onnx"], "why": ""}):
        R.record_backend(oa.parse_args(["v.mp4", "--out", "o", "--rec-onnx", "b.onnx"]), meta, "gpu:0", fake, fake)
    check("_meta.backend：每个模型实际走哪个后端、TRT 版本；服务要了 TRT 而这个模型不在里面的记成自带模型走 CUDA EP",
          meta["backend"]["models"]["det"]["backend"] == "trt" and meta["backend"]["trt_version"] == "10.16.1.11"
          and meta["backend"]["models"]["rec"] == {"backend": "cuda", "fallback": "custom: 自带的 ONNX 走 CUDA EP"}, meta)

    meta, meta2 = {}, {}
    nil = type("C", (), {"trt": None})()
    with mock.patch.object(R, "trt_plan", lambda args: {"server_args": ["--trt-model", "det=M/det.onnx", "--trt-model", "rec=M/rec.onnx"], "why": ""}):
        R.record_backend(oa.parse_args(["v.mp4", "--out", "o"]), meta, "gpu:0", nil, nil)
    with mock.patch.object(R, "trt_plan", lambda args: {"server_args": ["--trt-model", "det=M/det.onnx"], "why": ""}):
        R.record_backend(oa.parse_args(["v.mp4", "--out", "o", "--rec-onnx", "b.onnx"]), meta2, "gpu:0", nil, nil)
    check("_meta.backend：要了 TRT、服务却没回说明（外部服务没带 TRT 参数）时也写原因；没要 TRT 的自带模型照旧记 custom",
          all(v.get("fallback", "").startswith("server:") for v in meta["backend"]["models"].values())
          and meta2["backend"]["models"]["det"]["fallback"].startswith("server:")
          and meta2["backend"]["models"]["rec"]["fallback"].startswith("custom:"), (meta, meta2))

    # 推理服务这一侧的分阶段回退（ort_server.start_trt）：抠出源码，换上假的 onnxruntime 和假的 trt_engine
    st_nodes = [n for n in _ast.parse(srv).body if isinstance(n, _ast.FunctionDef) and n.name in ("start_trt", "parse_sizes")]

    import weakref

    class FakeSess:
        pass

    class FakeE:
        PROFILES = {"det": (), "rec": ()}
        fail: dict = {}
        made: list = []
        alive_at_build: dict = {}

        @staticmethod
        def compute_cap(dev): return (12, 0)

        @classmethod
        def _maybe(cls, stage, name):
            if cls.fail.get(name) == stage:
                raise RuntimeError(f"{stage} 坏了")

        @classmethod
        def build(cls, name, src, prec, eng, cap, ver, dev, log):
            cls.alive_at_build[name] = sum(w() is not None for w in cls.made)
            cls._maybe("build", name)
            return f"{name}_pfx"

        @classmethod
        def ensure_ref(cls, name, src, eng, log): cls._maybe("ref", name); return Path("ref")

        @classmethod
        def make_session(cls, name, *a, **k):
            cls._maybe("load", name)
            s_ = FakeSess()
            cls.made.append(weakref.ref(s_))
            return s_

        @classmethod
        def selfcheck(cls, sess, name, ref): return "差太多" if cls.fail.get(name) == "selfcheck" else ""

        Pool = staticmethod(lambda name, sessions: ("pool", name, len(sessions)))

        @staticmethod
        def engine_sha(eng, prefix): return "sha-" + prefix

    def start(fail=None, ver="1.29.0", trt_ep=True):
        FakeE.fail, FakeE.made, FakeE.alive_at_build = fail or {}, [], {}
        fort = types.SimpleNamespace(__version__=ver, get_available_providers=lambda: ["TensorrtExecutionProvider"] * trt_ep + ["CUDAExecutionProvider"])
        ns_ = {"ort": fort, "load_trt_engine": lambda: FakeE, "TRT_SESSIONS": {"det": 1, "rec": 1}}
        exec(compile(_ast.Module(st_nodes, []), "ort_server", "exec"), ns_)
        a_ = types.SimpleNamespace(trt_model=["det=d.onnx", "rec=r.onnx"], trt_version="10.16.1.11", trt_precision="fp32", trt_ort="1.29",
                                   trt_engines="E", trt_sessions="")
        notes = []
        pools, info = ns_["start_trt"](a_, {"det": 0, "rec": 0}, {"device_id": 0}, lambda: None, notes.append)
        return pools, {k: v.get("fallback", "trt") for k, v in info["models"].items()}, info, notes

    ok_pools, ok_fb, ok_info, _ = start()
    vers = start(ver="1.30.0")[1]
    noep = start(trt_ep=False)[1]
    stages = {st: start({"det": st}) for st in ("build", "ref", "load", "selfcheck")}
    start({"det": "selfcheck"})
    freed = FakeE.alive_at_build.get("rec")
    check("start_trt：det 自检不过时，它的 TRT session 在建 rec 引擎之前就放掉了（不占着显存）", freed == 0, FakeE.alive_at_build)
    check("start_trt：ORT 版本对不上 / 没带 TRT EP 时所有模型记 ort_version；build / ref / load / selfcheck 各自出错只退回那个模型、原因带阶段前缀并打提示；"
          "都过时池子齐、说明带引擎指纹和 session 数",
          set(ok_pools) == {"det", "rec"} and ok_fb == {"det": "trt", "rec": "trt"}
          and ok_info["models"]["det"]["engine_sha256"] == "sha-det_pfx" and ok_info["models"]["rec"]["sessions"] == 1
          and all(v.startswith("ort_version:") for v in vers.values()) and all(v.startswith("ort_version:") for v in noep.values())
          and all(set(p_) == {"rec"} and fb["det"].startswith(f"{st}:") and fb["rec"] == "trt" and any("det 退回" in n for n in nt)
                  for st, (p_, fb, _i, nt) in stages.items()),
          (ok_fb, vers, {k: v[1] for k, v in stages.items()}))

    # 只装着别的 TensorRT 版本（升级 flowocr 后）
    with tempfile.TemporaryDirectory() as td:
        r_ = Path(td)
        with mock.patch("flowocr.paths.trt_root", lambda: r_):
            (r_ / T.TRT_VERSION / "lib").mkdir(parents=True)
            only_cur = T.stale_install()
            (r_ / "10.9.0.1" / "engines").mkdir(parents=True)
            engines_only = T.stale_install()
            (r_ / "10.9.0.1" / "lib").mkdir()
            old_lib = T.stale_install()
    check("stale_install：别的版本目录里有 lib/ 才算装着旧版本；只有当前版本、或旧版本只剩引擎缓存时是空串",
          only_cur == "" and engines_only == "" and old_lib == "10.9.0.1", (only_cur, engines_only, old_lib))

    base = oa.config_of(["v.mp4", "--out", "o"])
    check("--backend / --trt-precision 进 NOISE_EQUIV（owner 2026-10-16：后端和精度的差异是抖动级，互相复用）",
          {"backend", "trt_precision"} <= oa.NOISE_EQUIV
          and not oa.config_differs(oa.config_of(["v.mp4", "--out", "o", "--backend", "cuda", "--trt-precision", "fp16"]), base))


def t_coreml_backend() -> None:
    """Apple silicon 的 CoreML 后端（mac-accel 计划 M2）：按平台的选择与参数解析、给推理服务的参数、便宜检查、
    编译缓存的键、防静默降级的门、定死形状的上限与动态兜底、`_meta.backend`。平台用 `on_platform` 换，所以哪台机器都测得到每一支；
    推理服务的工厂用假的 onnxruntime（假 session 往 fd 2 写一行和真 ORT 同格式的分区日志）。真 CoreML 的那份在 `t_coreml_real`。"""
    print("CoreML 后端")
    import io
    import os
    import threading
    from types import SimpleNamespace as NS
    from unittest import mock

    import onnxruntime as _ort                     # 先 import：假平台下第一次 import 会把错的系统信息缓存下来

    from flowocr import paths
    from flowocr.extract import coreml_ep as CE
    from flowocr.extract import ocr_args as oa
    from flowocr.extract import ocr_parallel as op
    from flowocr.extract import run_ocr2 as R

    base = ["v.mp4", "--out", "o.jsonl"]
    # —— 选择与参数解析 ——
    for system, machine in (("Windows", "AMD64"), ("Linux", "x86_64")):
        with on_platform(system, machine):
            cfg = oa.config_of(base)
            check(f"{system}：GPU 是 CUDA EP；config 不多 ort_coreml_static_max 这个键，backend / det_precision / device 照旧（auto / fp16 / auto）",
                  oa.gpu_ep() == "cuda" and "ort_coreml_static_max" not in cfg
                  and (cfg["backend"], cfg["det_precision"], cfg["device"]) == ("auto", "fp16", "auto"), cfg.get("ort_coreml_static_max"))
            check(f"{system}：--backend coreml 在解析参数时报错；trt / cuda / gpu:1 / --det-precision fp16 照旧能给",
                  raises(lambda: oa.parse_args(base + ["--backend", "coreml"]), SystemExit)
                  and not raises(lambda: oa.parse_args(base + ["--backend", "trt", "--device", "gpu:1", "--det-precision", "fp16"]), SystemExit))
            check(f"{system}：--ort-warm 没给照旧开（config 记 True），显式 --no-ort-warm 照给的",
                  oa.parse_args(base).ort_warm is True and cfg["ort_warm"] is True
                  and oa.parse_args(base + ["--no-ort-warm"]).ort_warm is False)
            check(f"{system}：--ort-batch-ladder 没给照旧取空（2 的幂梯子，config 记空串）",
                  oa.parse_args(base).ort_batch_ladder == "" and cfg["ort_batch_ladder"] == "", cfg["ort_batch_ladder"])
            check(f"{system}：--decode-shards 没给照旧取 1（不分片，defaults-log 1.18）",
                  oa.parse_args(base).decode_shards == 1 and oa.parse_args(base + ["--decode-shards", "2"]).decode_shards == 2)
            check(f"{system}：CoreML 那几个旋钮不影响 CUDA 那边的便宜检查和报错特征（gpu_unavailable 的老特征照旧认）",
                  oa.gpu_unavailable("RuntimeError: ORT worker 起不来：{'error': '要 GPU，但这份 onnxruntime（1.29.0）没有 CUDAExecutionProvider'}"))
    with on_platform("Darwin", "arm64"):
        cfg = oa.config_of(base)
        check("Apple silicon：GPU 是 CoreML；det 喂 fp32 图（det_precision 没给 = fp32）；定死形状上限默认 32、进 config",
              oa.gpu_ep() == "coreml" and cfg["det_precision"] == "fp32" and cfg["ort_coreml_static_max"] == 32
              and oa.config_of(base + ["--ort-coreml-static-max", "8"])["ort_coreml_static_max"] == 8, cfg)
        with _contextlib.redirect_stderr(io.StringIO()):
            bad = {opt: raises(lambda o=opt: oa.parse_args(base + list(o)), SystemExit)
                   for opt in (("--backend", "trt"), ("--backend", "cuda"), ("--device", "gpu:1"), ("--det-precision", "fp16"))}
        check("Apple silicon：--backend trt / cuda、--device gpu:N（N > 0）、--det-precision fp16 在解析参数时报错（config_of 也一样）",
              all(bad.values()) and raises(lambda: oa.config_of(base + ["--backend", "trt"]), SystemExit), bad)
        check("Apple silicon：--ort-warm 没给就关（CoreML 建 session 持 GIL，预热和推理抢；defaults-log 1.102），显式 --ort-warm 照给的；resolve 幂等",
              oa.parse_args(base).ort_warm is False and cfg["ort_warm"] is False
              and oa.parse_args(base + ["--ort-warm"]).ort_warm is True and oa.resolve(oa.parse_args(base)).ort_warm is False)
        check("Apple silicon：--ort-batch-ladder 没给、走 GPU 时取 4,16（defaults-log 1.103），--device cpu 时取空；显式给的照给的（含空串）；resolve 幂等；"
              "空串与 4,16 之间互相复用（含没这个键的旧产物、默认对 --device cpu），别的梯子照常判不同",
              cfg["ort_batch_ladder"] == oa.COREML_BATCH_LADDER == "4,16"
              and oa.config_of(base + ["--device", "cpu"])["ort_batch_ladder"] == ""
              and oa.config_of(base + ["--ort-batch-ladder", ""])["ort_batch_ladder"] == ""
              and oa.config_of(base + ["--ort-batch-ladder", "1,8"])["ort_batch_ladder"] == "1,8"
              and oa.resolve(oa.parse_args(base)).ort_batch_ladder == "4,16"
              and oa.config_differs(cfg, oa.config_of(base + ["--ort-batch-ladder", ""])) == []
              and oa.config_differs(cfg, oa.config_of(base + ["--device", "cpu"])) == []
              and oa.config_differs(cfg, oa.config_of(base + ["--ort-batch-ladder", "1,8"])) == ["ort_batch_ladder"]
              and oa.config_differs({k: v for k, v in cfg.items() if k != "ort_batch_ladder"}, cfg) == [], cfg["ort_batch_ladder"])
        check("Apple silicon：--decode-shards 没给、走 GPU 时取 2（defaults-log 1.104），--device cpu 或选了软解（--hwaccel=）时取 1；显式给的照给的；分片是调度旋钮、不改复用判据",
              oa.parse_args(base).decode_shards == oa.COREML_DECODE_SHARDS == 2
              and oa.parse_args(base + ["--device", "cpu"]).decode_shards == 1
              and oa.parse_args(base + ["--hwaccel="]).decode_shards == 1
              and oa.parse_args(base + ["--decode-shards", "1"]).decode_shards == 1
              and oa.resolve(oa.parse_args(base)).decode_shards == 2
              and "decode_shards" in oa.SCHEDULING
              and oa.config_differs(cfg, oa.config_of(base + ["--decode-shards", "1"])) == [])
        check("Apple silicon：auto / coreml、gpu / gpu:0 / cpu 都能给；resolve 幂等",
              not any(raises(lambda o=o: oa.parse_args(base + o), SystemExit)
                      for o in (["--backend", "coreml"], ["--device", "gpu"], ["--device", "gpu:0"], ["--device", "cpu"]))
              and oa.resolve(oa.parse_args(base)).ort_coreml_static_max == 32)
        check("ort_coreml_static_max 在 NOISE_EQUIV（同 ort_max_sessions：只改哪些形状走定死 / 动态的 session）；没这个键的产物照样复用",
              "ort_coreml_static_max" in oa.NOISE_EQUIV
              and oa.config_differs(cfg, oa.config_of(base + ["--ort-coreml-static-max", "4"])) == []
              and oa.config_differs({k: v for k, v in cfg.items() if k != "ort_coreml_static_max"}, cfg) == [])
    from flowocr import hwdecode as _hd
    plats = [("Darwin", "arm64"), ("Darwin", "x86_64"), ("Linux", "aarch64"), ("Windows", "AMD64")]
    same = []
    for sy, ma in plats:
        with on_platform(sy, ma):
            same.append(CE.apple_silicon() == _hd.apple_silicon())
    check("coreml_ep.apple_silicon（推理服务那边不 import flowocr，另写的一份）和 hwdecode.apple_silicon 在各平台上一致；"
          "coreml_ep.py 进 obs 的代码指纹", all(same) and "src/flowocr/extract/coreml_ep.py" in oa.CODE_FP_FILES, same)
    check("GPU_UNAVAILABLE_MARKS 认推理服务报的『没有 CoreMLExecutionProvider』（auto 退回 CPU），不认 CoreML 上别的错",
          oa.gpu_unavailable("RuntimeError: ORT worker 起不来：{'error': '要 GPU，但这份 onnxruntime（1.29.0）没有 CoreMLExecutionProvider（有的是 [...]）'}")
          and not oa.gpu_unavailable("RuntimeError: ORT worker 报错：{'error': \"RuntimeError('CoreML 编译失败')\"}"))

    # —— 给推理服务的参数：Windows 一字不变，Apple silicon 换成 CoreML 的 ——
    from flowocr.extract import recort
    warm = ",".join(f"{b}x{w}" for b, w in recort.warm_shapes(16))
    trt_args = ["--trt-model", "det=M/det.onnx"]
    with on_platform("Windows", "AMD64"), mock.patch.object(R, "trt_plan", lambda a: {"server_args": trt_args, "why": ""}):
        a = oa.parse_args(base)
        g, c = R.ort_server_args(a, "gpu"), R.ort_server_args(a, "cpu")
    want_gpu = ["--share-mem", "1", "--warm", f"rec={warm}", "--spin", "0", "--arena-extend", "same", "--cublas-ws", ":4096:1", *trt_args]
    want_cpu = ["--share-mem", "1", "--per-shape", "0", "--spin", "0"]
    check("Windows：给推理服务的参数和加 CoreML 之前逐项相同（GPU：共用 arena、预热、不自旋、arena / cuBLAS、TRT；CPU：不按形状、不自旋）",
          g == want_gpu and c == want_cpu, (g, c))

    def no_trt(a):
        raise AssertionError("Apple silicon 上不该问 TensorRT")
    with on_platform("Darwin", "arm64"), mock.patch.object(R, "trt_plan", no_trt):
        a = oa.parse_args(base + ["--ort-coreml-static-max", "7"])
        mg, mc = R.ort_server_args(a, "gpu"), R.ort_server_args(a, "cpu")
        mw = R.ort_server_args(oa.parse_args(base + ["--ort-warm"]), "gpu")
        lp = R.coreml_server_args(oa.build_parser().parse_args(base))      # 判语言的探测：参数表没过 resolve
    check("Apple silicon：GPU 给 --gpu-ep coreml、编译缓存的根（paths.coreml_root）、定死上限；默认不预热、不自旋（显式 --ort-warm 才预热）；"
          "不给共用 arena / cuBLAS / TRT；CPU 那份不变",
          mg == ["--spin", "0", "--gpu-ep", "coreml", "--coreml-cache", str(paths.coreml_root()), "--coreml-static-max", "7"]
          and mw[:2] == ["--warm", f"rec={warm}"] and mc == want_cpu
          and lp[lp.index("--coreml-static-max") + 1] == "32", (mg, mw, mc))
    with mock.patch.dict(os.environ, {"FLOWOCR_COREML": "/x/cm"}):
        check("paths.coreml_root：FLOWOCR_COREML 优先，否则数据根的 coreml/",
              paths.coreml_root() == Path("/x/cm").resolve())
    check("没设 FLOWOCR_COREML 时是数据根的 coreml/", os.environ.get("FLOWOCR_COREML") or paths.coreml_root() == paths.data_root() / "coreml")

    # —— 便宜检查（不建模型）——
    with on_platform("Darwin", "arm64"):
        with mock.patch.object(_ort, "get_available_providers", lambda: ["CPUExecutionProvider"]):
            miss = R.gpu_blocker()
        with mock.patch.object(_ort, "get_available_providers", lambda: ["CoreMLExecutionProvider", "CPUExecutionProvider"]):
            ok, one = R.gpu_blocker(), R.gpu_blocker("gpu:1")
    with on_platform("Windows", "AMD64"), mock.patch.object(_ort, "get_available_providers", lambda: ["CPUExecutionProvider"]):
        win = R.gpu_blocker()
    check("gpu_blocker：Apple silicon 上只问 CoreML EP 在不在（不问 nvidia-smi）、只认 0 号；Windows 上照旧问 CUDA EP",
          "CoreMLExecutionProvider" in (miss or "") and ok is None and "只有一个 GPU" in (one or "")
          and "CUDAExecutionProvider" in (win or "") and oa.gpu_unavailable(f"x: {miss}"), (miss, one, win))

    # —— 编译缓存的键 ——
    opts = dict(CE.OPTIONS, RequireStaticInputShapes="1")
    k0 = CE.cache_key("a" * 64, (1, 3, 48, 320), opts, "1.29.0", "26.5")
    with tempfile.TemporaryDirectory() as td:
        m = Path(td) / "m.onnx"
        m.write_bytes(b"weights-v1")
        s1 = CE.file_sha256(str(m))
        m.write_bytes(b"weights-v2")                # 同一路径换了内容（ModelCacheDirectory 只看路径时会静默用旧编译结果）
        s2 = CE.file_sha256(str(m))
    keys = {CE.cache_key(*x) for x in [("a" * 64, (1, 3, 48, 320), opts, "1.29.0", "26.5"), ("a" * 64, (16, 3, 48, 320), opts, "1.29.0", "26.5"),
                                       ("b" * 64, (1, 3, 48, 320), opts, "1.29.0", "26.5"), ("a" * 64, None, dict(CE.OPTIONS), "1.29.0", "26.5"),
                                       ("a" * 64, (1, 3, 48, 320), dict(opts, MLComputeUnits="ALL"), "1.29.0", "26.5"),
                                       ("a" * 64, (1, 3, 48, 320), opts, "1.30.0", "26.5"), ("a" * 64, (1, 3, 48, 320), opts, "1.29.0", "26.6")]}
    check("缓存键：形状、模型内容、动态 / 定死、EP 选项、ORT 版本、macOS 版本任一不同都不撞；同一组输入同一个键；同路径换内容哈希就变",
          len(keys) == 7 and k0 == CE.cache_key("a" * 64, (1, 3, 48, 320), dict(reversed(list(opts.items()))), "1.29.0", "26.5")
          and s1 != s2, len(keys))
    d = CE.cache_dir(Path("/c"), "rec", "a" * 64, (1, 3, 48, 320), opts, "1.29.0", "26.5")
    check("缓存子目录：<根>/ort<版本>-macos<版本>/<模型>-<形状或 dyn>-<键>", d == Path("/c") / "ort1.29.0-macos26.5" / f"rec-1x3x48x320-{k0}"
          and CE.cache_dir(Path("/c"), "det", "a" * 64, None, CE.OPTIONS, "1", "2").name.startswith("det-dyn-"), d)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        keep = CE.version_dir(root, "1.29.0", "26.5")
        import os
        import time
        now = time.time()
        for name, days in (("ort1.29.0-macos26.5", 30), ("ort1.28.0-macos26.5", 30), ("ort1.29.0-macos26.4", 8), ("ort1.30.0-macos26.5", 1)):
            (root / name / "rec-1x3x48x320-" f"{k0}").mkdir(parents=True)
            os.utime(root / name, (now - days * 86400, now - days * 86400))
        flat = f"det-1x3x544x960-{k0}"
        (root / flat).mkdir()
        (root / f"{flat}.lock").write_text("")
        (root / "notes").mkdir()
        (root / "rec-dyn-xyz").mkdir()                # 名字不合平铺子目录的样式（键不是 24 位十六进制）：不碰
        gone = sorted(CE.prune_stale(root, keep, now))
        left = sorted(p.name for p in root.iterdir())
        fresh = now - keep.stat().st_mtime < 60
    check(f"prune_stale：刷新自己那层；删 {CE.STALE_DAYS} 天没用过的别的版本那层和分层之前的平铺子目录与锁，"
          "最近用过的别的版本（另一个 ORT 在做 A/B）留着；别的名字不碰",
          gone == sorted(["ort1.28.0-macos26.5", "ort1.29.0-macos26.4", flat, f"{flat}.lock"]) and fresh
          and left == sorted(["ort1.29.0-macos26.5", "ort1.30.0-macos26.5", "notes", "rec-dyn-xyz"]), (gone, left, fresh))

    # —— 防静默降级：分区日志与门 ——
    def line(logid, parts, total, sup, lvl="I"):
        return (f"2026-12-15 21:43:49.034 python[1:2] 2026-12-15 21:43:49.034586 [{lvl}:onnxruntime:{logid}, coreml_execution_provider.cc:137 "
                f"GetCapability] CoreMLExecutionProvider::GetCapability, number of partitions supported by CoreML: {parts} "
                f"number of nodes in the graph: {total} number of nodes supported by CoreML: {sup}")
    log = "\n".join([line("coreml-rec-1", 13, 310, 291, "W"), line("coreml-rec-2", 2, 310, 309, "W"), "其他行"])
    check("分区日志：按 logid 取这个 session 的那一行（INFO / WARNING 两级都认），没有就是 None",
          CE.parse_partitions(log, "coreml-rec-2") == (2, 310, 309) and CE.parse_partitions(log, "coreml-rec-1") == (13, 310, 291)
          and CE.parse_partitions(log, "coreml-rec-3") is None)
    check("门：定死的要节点 ≥ 99% 且分区 ≤ 2（微基准 det 276/276·1、rec 309/310·2 过；动态的 270/276·5 不过）",
          CE.gate((1, 276, 276), True) == "" and CE.gate((2, 310, 309), True) == "" and CE.gate((5, 276, 270), True) != ""
          and CE.gate((3, 310, 310), True) != "" and CE.gate((1, 310, 0), True) != "" and CE.gate(None, True) != "")
    check("门：动态的另一道（节点 ≥ 90%、分区 ≤ 16）：微基准的 270/276·5、291/310·13 过，大幅退化不过",
          CE.gate((5, 276, 270), False) == "" and CE.gate((13, 310, 291), False) == "" and CE.gate((20, 310, 300), False) != ""
          and CE.gate((5, 310, 200), False) != "")
    check("定死维度：命名的动态维按名字定死，定死的维要对上；没命名的动态维、维数不对报错",
          CE.static_overrides(["DynamicDimension.0", 3, "DynamicDimension.1", "DynamicDimension.2"], (4, 3, 544, 960))
          == [("DynamicDimension.0", 4), ("DynamicDimension.1", 544), ("DynamicDimension.2", 960)]
          and raises(lambda: CE.static_overrides(["b", 3, 48, "w"], (1, 3, 32, 320)), ValueError)
          and raises(lambda: CE.static_overrides(["b", 3, None, "w"], (1, 3, 48, 320)), ValueError)
          and raises(lambda: CE.static_overrides(["b", 3, 48], (1, 3, 48, 320)), ValueError))

    # —— 工厂：定死上限、动态兜底、过不了门退回 CPU、计数 ——
    plan = {"static": (2, 310, 309), "dyn": (13, 310, 291)}
    built: list = []
    gate_lock = threading.Event()

    class SO:
        def __init__(self):
            self.over, self.log_severity_level, self.logid = {}, 2, ""

        def add_free_dimension_override_by_name(self, n, v):
            self.over[n] = v

    class Sess:
        def __init__(self, path, sess_options=None, providers=None, enable_fallback=1):
            ep, opts = providers[0]
            static = opts.get("RequireStaticInputShapes") == "1"
            self.kind, self.over, self.opts, self.fb = ("static" if static else "dyn"), dict(sess_options.over), opts, enable_fallback
            built.append(self)
            if gate_lock.is_set():
                import time as _t
                _t.sleep(0.2)                          # 慢一点建：两个线程同时要同一个形状时看后到的等不等
            p = plan["static" if static else "dyn"]
            os.write(2, (line("someone-else", 1, 310, 310) + "\n" + line(sess_options.logid, *p) + "\n"
                         + "[I:onnxruntime:x, inference_session.cc:1] 吵的 INFO\n[W:onnxruntime:x, graph.cc:1] 要转出去的警告\n").encode())

    fake_ort = NS(__version__="1.29.0", InferenceSession=Sess)
    cpu = {"rec": NS(get_inputs=lambda: [NS(shape=["DynamicDimension.0", 3, 48, "DynamicDimension.1"])])}
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "rec.onnx").write_bytes(b"x")
        notes: list = []
        F = CE.Factory(fake_ort, {"rec": str(Path(td) / "rec.onnx")}, cpu, str(Path(td) / "cache"), 2, SO, notes.append)
        err = io.StringIO()
        with _contextlib.redirect_stderr(err):
            r1 = F.session_for("rec", (1, 3, 48, 320))
            r1b = F.session_for("rec", (1, 3, 48, 320))
            r2 = F.session_for("rec", (2, 3, 48, 320))
            r3 = F.session_for("rec", (4, 3, 48, 320))
            r3b = F.session_for("rec", (4, 3, 48, 320))
        check("工厂：前 static_max 个形状各建一个定死的 session（按名字定死、RequireStaticInputShapes=1、每个形状一个缓存子目录、enable_fallback=0）；"
              "同一形状再要不重建",
              r1[1:] == ("static", True) and r1b == (r1[0], "static", False) and r2[1] == "static"
              and r1[0].over == {"DynamicDimension.0": 1, "DynamicDimension.1": 320} and r1[0].opts["RequireStaticInputShapes"] == "1"
              and r1[0].opts["ModelCacheDirectory"] != r2[0].opts["ModelCacheDirectory"] and Path(r1[0].opts["ModelCacheDirectory"]).is_dir()
              and r1[0].fb == 0 and r1[0].opts["MLComputeUnits"] == "CPUAndGPU" and r1[0].opts["ModelFormat"] == "MLProgram",
              [(x[1], x[2]) for x in (r1, r1b, r2)])
        check("工厂：超出上限的形状走一个动态形状的 CoreML session（每个模型一个、只建一次，不定死维度）",
              r3[1] == "dyn" and r3[2] and r3b == (r3[0], "dyn", False) and r3[0].over == {}
              and "RequireStaticInputShapes" not in r3[0].opts and sum(1 for b in built if b.kind == "dyn") == 1)
        check("取分区日志：只认这个 session 的那一行；INFO 和分区行不转出去，别的（警告）照原样写回 stderr，fd 2 用完还回去",
              "要转出去的警告" in err.getvalue() and "吵的 INFO" not in err.getvalue() and "number of partitions" not in err.getvalue()
              and F.counters("rec")["static_parts"] == 2 and F.counters("rec")["dyn_parts"] == 13, err.getvalue())
        F.count("rec", "dyn")
        F.count("rec", "static")
        c = F.counters("rec")
        check("计数：定死几个、动态调用几次、节点占比（定死的最低、动态的）；没退回 CPU 时没有 why",
              c["static"] == 2 and c["dyn_calls"] == 1 and c["cpu_calls"] == 0 and c["static_nodes"] == round(309 / 310, 4)
              and c["dyn_nodes"] == round(291 / 310, 4) and "why" not in c, c)
        check("预热只占空着的名额：上限满了不再发", not F.reserve("rec", (8, 3, 48, 320)))
        info = F.info()
        check("握手说明：EP 选项、上限、缓存根、ORT / macOS 版本、两道门",
              info["options"] == CE.OPTIONS and info["static_max"] == 2 and info["cache"] == str(Path(td) / "cache")
              and info["gate"] == {"static": [0.99, 2], "dyn": [0.9, 16]})

        # 过不了门：定死的那个形状退回 CPU；动态的过不了门，超出上限的形状都走 CPU
        plan.update(static=(5, 310, 280), dyn=(30, 310, 150))
        G = CE.Factory(fake_ort, {"rec": str(Path(td) / "rec.onnx")}, cpu, "", 1, SO, notes.append)
        with _contextlib.redirect_stderr(io.StringIO()):
            g1, g2 = G.session_for("rec", (1, 3, 48, 320)), G.session_for("rec", (2, 3, 48, 640))
            g1b = G.session_for("rec", (1, 3, 48, 320))
        G.count("rec", g1[1])
        G.count("rec", g2[1])
        gc = G.counters("rec")
        check("过不了门：定死的那个形状退回 CPU EP（记 rejected 和原因、不重编）；动态的也过不了门时超出上限的形状走 CPU；没给缓存根就不设 ModelCacheDirectory",
              g1[:2] == (cpu["rec"], "cpu") and g1b == (cpu["rec"], "cpu", False) and g2[:2] == (cpu["rec"], "cpu")
              and gc["rejected"] == 1 and gc["static"] == 0 and gc["cpu_calls"] == 2 and "280/310" in gc["why"]
              and "ModelCacheDirectory" not in built[-1].opts and any("退回 CPU" in n for n in notes), gc)

        # 两个线程同时要同一个新形状：只建一次，后到的用同一个
        plan.update(static=(1, 310, 310))
        H = CE.Factory(fake_ort, {"rec": str(Path(td) / "rec.onnx")}, cpu, "", 4, SO)
        gate_lock.set()
        n0 = len(built)
        got: list = []
        with _contextlib.redirect_stderr(io.StringIO()):
            ths = [threading.Thread(target=lambda: got.append(H.session_for("rec", (16, 3, 48, 320)))) for _ in range(3)]
            for t in ths:
                t.start()
            for t in ths:
                t.join()
        gate_lock.clear()
        check("同一个新形状三个线程同时要：只编译一次，三个拿到同一个定死的 session",
              len(built) - n0 == 1 and len({id(x[0]) for x in got}) == 1 and sum(x[2] for x in got) == 1, (len(built) - n0, got))

    # —— 缓存子目录的文件锁：另一个拿着时等到它放（同一进程里两次 open 各一个描述符，flock 照样互斥，所以拿线程就能核）——
    if os.name != "nt":
        with tempfile.TemporaryDirectory() as td:
            lk = Path(td) / "x.lock"
            order: list = []

            def holder():
                with CE.DirLock(lk):
                    order.append("a-in")
                    import time as _t
                    _t.sleep(0.4)
                    order.append("a-out")
            th = threading.Thread(target=holder)
            th.start()
            while not order:
                pass
            with CE.DirLock(lk, poll=0.05):
                order.append("b-in")
            th.join()
            check("缓存子目录的锁：一个进程（描述符）拿着时，另一个等它放了才进（编译、试跑、瘦身都在锁里做）",
                  order == ["a-in", "a-out", "b-in"], order)
            try:
                with CE.DirLock(lk):
                    with CE.DirLock(lk, timeout=0.3, poll=0.05):
                        pass
                timed_out = False
            except TimeoutError:
                timed_out = True
            check("缓存子目录的锁：等过 timeout 报 TimeoutError（不无限等）", timed_out)

    # —— 每个形状的调用次数（定 --ort-coreml-static-max 用）——
    from flowocr.extract.ortclient import OrtClient
    oc = OrtClient.__new__(OrtClient)
    oc.shapes = {("rec", (16, 3, 48, 320)): 3, ("rec", (1, 3, 48, 320)): 7, ("det", (4, 3, 544, 960)): 2}
    check("shape_calls：按模型、按形状数调用次数，次数多的在前",
          oc.shape_calls() == {"rec": {"1x3x48x320": 7, "16x3x48x320": 3}, "det": {"4x3x544x960": 2}}
          and list(oc.shape_calls()["rec"]) == ["1x3x48x320", "16x3x48x320"])
    check("add_counts：主连接、旁路连接、各段逐形状相加", op.add_counts([{"a": 1, "b": 2}, {}, {"b": 5}]) == {"b": 7, "a": 1})

    # —— _meta.backend 与 --workers 合并 ——
    meta: dict = {}
    cm_info = {"options": dict(CE.OPTIONS), "static_max": 32, "cache": "/c", "ort_version": "1.29.0", "macos": "26.5",
               "gate": {"static": [0.99, 2], "dyn": [0.9, 16]}}
    cli = NS(coreml=cm_info, trt=None)
    with on_platform("Darwin", "arm64"), mock.patch.object(R, "trt_plan", no_trt), _contextlib.redirect_stdout(io.StringIO()):
        R.record_backend(oa.parse_args(base), meta, "gpu", cli, cli)
        meta_cpu: dict = {}
        R.record_backend(oa.parse_args(base), meta_cpu, "cpu", cli, cli)
        meta_nil: dict = {}
        R.record_backend(oa.parse_args(base), meta_nil, "gpu", NS(coreml=None), NS(coreml=None))
    check("_meta.backend（Apple silicon GPU）：每个模型 coreml、计算单元、格式；服务的说明整份记在 coreml；不问 TensorRT",
          meta["backend"]["models"] == {k: {"backend": "coreml", "compute_units": "CPUAndGPU", "format": "MLProgram"} for k in ("det", "rec")}
          and meta["backend"]["coreml"] == cm_info and meta["backend"]["requested"] == "auto", meta)
    check("_meta.backend：CPU 上照旧记 cpu；服务没回 CoreML 的说明时写原因",
          meta_cpu["backend"]["models"]["det"] == {"backend": "cpu"} and meta_cpu["backend"]["why"] == "--device cpu"
          and meta_nil["backend"]["models"]["rec"]["fallback"].startswith("server:"), (meta_cpu, meta_nil))

    def part(t0, t1, cm, server):
        return {"_meta": None, "complete": True, "requested_us": int((t1 - t0) * 1e6), "advanced_us": int((t1 - t0) * 1e6),
                "ort": {"rec": {"server": server, "coreml": cm, "shape_calls": {"1x3x48x320": 2, "2x3x48x320": 1}}}}
    cm_a = {"static": 5, "rejected": 0, "dyn_calls": 3, "cpu_calls": 0}
    cm_b = {"static": 6, "rejected": 0, "dyn_calls": 9, "cpu_calls": 0}
    try:
        merged = op.merge_metas([{**part(0, 5, cm_a, "127.0.0.1:1")}, {**part(5, 10, cm_b, "127.0.0.1:1")}],
                                {"sample_clock": None}, wall=1.0, cuts_sec=[5.0])
        got_cm = (merged.get("ort") or {}).get("rec", {}).get("coreml")
        got_sc = (merged.get("ort") or {}).get("rec", {}).get("shape_calls")
    except Exception as e:                                                  # noqa: BLE001
        got_cm = got_sc = repr(e)
    check("--workers 合并：各段接同一个共享服务时 CoreML 计数取最新（计数最大）的那份，不相加", got_cm == cm_b, got_cm)
    check("--workers 合并：每个形状的调用次数各段相加", got_sc == {"1x3x48x320": 4, "2x3x48x320": 2}, got_sc)


def t_coreml_real() -> None:
    """真 CoreML EP 上的工厂（只在 Apple silicon、带 CoreML EP 的 onnxruntime 上跑；别处打一行跳过）：
    小卷积模型上定死形状的 session 全部节点进 CoreML、过门；输出对得上 CPU EP；同一个 session 上两个在途和串行逐位相同；
    同一路径换了权重，新的工厂（同一个缓存根）给的是新权重的输出（只按路径作键时会静默用旧编译结果）；建完 fd 2 还回来了。"""
    print("CoreML 后端（真 EP）")
    import threading

    import numpy as np
    import onnxruntime as ort

    from flowocr.extract import coreml_ep as CE
    if not CE.apple_silicon() or CE.EP not in ort.get_available_providers():
        print("  跳过：不是 Apple silicon，或这份 onnxruntime 没有 CoreML EP")
        return
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    def model(path: Path, scale: float) -> None:
        w = (np.arange(4 * 3 * 3 * 3, dtype=np.float32).reshape(4, 3, 3, 3) / 50.0 - 1.0) * scale
        g = helper.make_graph([helper.make_node("Conv", ["x", "w"], ["c"], pads=[1, 1, 1, 1]), helper.make_node("Relu", ["c"], ["y"])], "g",
                              [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["N", 3, "H", "W"])],
                              [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["N", 4, "H", "W"])],
                              [numpy_helper.from_array(w, "w")])
        onnx.save(helper.make_model(g, opset_imports=[helper.make_opsetid("", 13)]), str(path))

    def so():
        s = ort.SessionOptions()
        s.log_severity_level = 3
        return s

    import os
    fd2 = os.fstat(2)
    x = np.random.default_rng(0).standard_normal((2, 3, 16, 32)).astype(np.float32)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "m.onnx"
        model(p, 1.0)

        def factory(cap):
            cpu = {"m": ort.InferenceSession(str(p), so(), providers=["CPUExecutionProvider"])}
            return CE.Factory(ort, {"m": str(p)}, cpu, str(Path(td) / "cache"), cap, so), cpu["m"]
        F, cpu = factory(1)
        s1, kind, _ = F.session_for("m", x.shape)
        ref = cpu.run(None, {"x": x})[0]
        y1 = s1.run(None, {"x": x})[0]
        c = F.counters("m")
        check("真 CoreML：定死形状的 session 全部节点进 CoreML、1 个分区、过门；输出对得上 CPU EP（fp32 量级）",
              kind == "static" and c.get("static_nodes") == 1.0 and c.get("static_parts") == 1 and np.abs(y1 - ref).max() < 1e-3,
              (kind, c, float(np.abs(y1 - ref).max())))
        x2 = np.random.default_rng(1).standard_normal((1, 3, 32, 64)).astype(np.float32)
        s2, kind2, _ = F.session_for("m", x2.shape)
        check("真 CoreML：超出上限的形状走动态形状的 CoreML session（或过不了门时 CPU），输出对得上 CPU EP",
              kind2 in ("dyn", "cpu") and np.abs(s2.run(None, {"x": x2})[0] - cpu.run(None, {"x": x2})[0]).max() < 1e-3, (kind2, F.counters("m")))
        serial = [s1.run(None, {"x": x * (i + 1)})[0] for i in range(8)]
        par: dict = {}
        ths = [threading.Thread(target=lambda i=i: par.__setitem__(i, s1.run(None, {"x": x * (i + 1)})[0])) for i in range(8)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        check("真 CoreML：同一个 session 上几个推理同时在途，结果和串行逐位相同",
              all(np.array_equal(par[i], serial[i]) for i in range(8)))
        model(p, 0.5)                                 # 同一路径、同样的输入输出签名，只换权重
        F2, cpu2 = factory(1)
        s3, _, _ = F2.session_for("m", x.shape)
        y3, ref3 = s3.run(None, {"x": x})[0], cpu2.run(None, {"x": x})[0]
        vroot = CE.version_dir(Path(td) / "cache", ort.__version__, CE.macos_version())   # 一套版本的缓存都在这一层下
        subdirs = sorted(d.name for d in vroot.iterdir() if d.is_dir())
        check("真 CoreML：同一路径换了权重，新工厂（同一个缓存根）给新权重的输出，不读旧编译结果；每个 session 一个缓存子目录",
              np.abs(y3 - ref3).max() < 1e-3 and np.abs(y3 - y1).max() > 0.1 and len(subdirs) == 3,
              (float(np.abs(y3 - ref3).max()), subdirs))

        # —— 缓存瘦身：编完删各分区的源模型（model/Data/）；瘦完能命中、输出逐位相同；已建好的 session 照常跑 ——
        model(p, 0.5)
        root = vroot
        sd = max((d for d in root.iterdir() if d.is_dir() and d.name.startswith("m-2x3x16x32-") and CE.cached(d)), key=lambda d: d.stat().st_mtime)
        cc = F2.counters("m")["cache"]
        check("真 CoreML：冷编译之后瘦身——各分区的 model/Data 删掉、没有别的改动（不压缩、不换目录）；已建好的 session 照常跑、输出逐位不变",
              cc["cold"] >= 1 and cc["slimmed"] >= 1 and not list(sd.glob("*/*/model/Data")) and list(sd.glob("*/*/model/compiled_model.mlmodelc"))
              and np.array_equal(s3.run(None, {"x": x})[0], y3) and sorted(e.name for e in root.iterdir() if not e.is_dir()) == sorted(
                  e.name + ".lock" for e in root.iterdir() if e.is_dir()), (cc, sd.name))
        scratch = Path(td) / "slim-check"
        scratch.mkdir()
        (scratch / "h" / "0_p" / "model" / "Data").mkdir(parents=True)
        (scratch / "h" / "0_p" / "model" / "Data" / "w.bin").write_bytes(b"x" * 200_000)
        (scratch / "h" / "0_p" / "model" / "keep.bin").write_bytes(b"y" * 1000)
        got_slim, again = CE.slim(scratch), CE.slim(scratch)
        check("slim：删掉 model/Data、留下别的，返回瘦前瘦后的盘；没东西可删返回 None（再瘦一次不动）",
              got_slim["after"] < got_slim["before"] and again is None and (scratch / "h" / "0_p" / "model" / "keep.bin").is_file(), (got_slim, again))
        F3, _ = factory(1)
        s4, k4, _ = F3.session_for("m", x.shape)
        c3 = F3.counters("m")["cache"]
        check("真 CoreML：瘦过的缓存能命中（hit、不重编、不再瘦），输出和冷编出来的那个 session 逐位相同",
              k4 == "static" and c3["hit"] == 1 and c3["cold"] == 0 and c3["slimmed"] == 0 and np.array_equal(s4.run(None, {"x": x})[0], y3), c3)
        mil = next(sd.glob("*/*/model/compiled_model.mlmodelc/model.mil"))
        mil.write_bytes(mil.read_bytes()[:200])     # 读坏的编译结果：ORT 建 session 时报 MIL 解析错
        notes4: list = []
        cpu4 = {"m": ort.InferenceSession(str(p), so(), providers=["CPUExecutionProvider"])}
        F4 = CE.Factory(ort, {"m": str(p)}, cpu4, str(Path(td) / "cache"), 1, so, notes4.append)
        s5, k5, _ = F4.session_for("m", x.shape)
        c4 = F4.counters("m")["cache"]
        check("真 CoreML：读不了的缓存删掉重编一次（不报错退出），原因进 cache.why，重编完再瘦，输出照样对",
              k5 == "static" and c4["rebuilt"] == 1 and c4["cold"] == 1 and "读不了" in c4.get("why", "") and not list(sd.glob("*/*/model/Data"))
              and np.abs(s5.run(None, {"x": x})[0] - ref3).max() < 1e-3 and any("编译缓存" in n for n in notes4), c4)
    after = os.fstat(2)
    check("建完 fd 2 还回来了（还是原来那个文件，不是取日志的临时文件）", (after.st_dev, after.st_ino) == (fd2.st_dev, fd2.st_ino))
