"""`jobcpu.py` 的 macOS 后端（mac-accel 计划 M0）：没有 Job Object，按进程树采样，旁注字段和 Windows 同名。

* **CPU 秒**：命令结束后取 `getrusage(RUSAGE_CHILDREN)` 的增量（已被各自父进程回收的子孙都在里面），
  减掉本进程为读 GPU 起的 `ioreg`（`os.wait4` 拿到各自的账），再加上采样见过、到结束都没被回收进账的进程（成了孤儿还活着的）最后一次的读数。
  父进程没等就先退了的子孙（被 launchd 收养后退出）两头都漏，读数偏低；flowocr 的进程都由父进程等，正常跑不该有。
* **内存**：每个进程的 `phys_footprint`（`proc_pid_rusage`，活动监视器"内存"那一栏的口径；同用户的进程不用提权），
  0.25 s 一拍按树求和，`peak_commit_mb` 记和的峰值。和 Windows 的 `PeakJobMemoryUsed`（提交量、内核记的真峰值）不是一个口径：
  这里是采样峰值，会漏掉两拍之间的尖峰；只宜比同一台机器上的臂。
* **GPU**：`ioreg` 的 `IOAccelerator` 统计，整颗 GPU 的读数（别的程序也在里面）：`Device Utilization %` 累成 `gpu_busy_sec`，
  `In use system memory` 记成 `gpu_mem_*`（统一内存，这块也算在上面的物理占用里，不要两头相加）。神经引擎的占用不提权看不到，不记。
* **内存闸**照搬 `resmon.py`：树的物理占用之和超过 `RESMON_PRIV_LIMIT_MB`（默认 10000）就杀掉整棵树，`res.killed` 记原因。

开销：每拍一次进程表扫描、每个进程一次 `proc_pid_rusage`、一次 `ioreg`（约 16 ms，大部分是等子进程），都在 jobcpu 自己的账上、不进 CPU 秒。
"""
from __future__ import annotations

import ctypes
import json
import os
import resource
import subprocess
import threading
import time
from pathlib import Path

import resmon

_libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
_RUSAGE_INFO_V2 = 2


class _RusageV2(ctypes.Structure):
    _fields_ = [("ri_uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
        "ri_user_time", "ri_system_time", "ri_pkg_idle_wkups", "ri_interrupt_wkups", "ri_pageins", "ri_wired_size",
        "ri_resident_size", "ri_phys_footprint", "ri_proc_start_abstime", "ri_proc_exit_abstime", "ri_child_user_time",
        "ri_child_system_time", "ri_child_pkg_idle_wkups", "ri_child_interrupt_wkups", "ri_child_pageins",
        "ri_child_elapsed_abstime", "ri_diskio_bytesread", "ri_diskio_byteswritten")]


class _Timebase(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


_libc.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(_RusageV2)]
_tb = _Timebase()
_libc.mach_timebase_info(ctypes.byref(_tb))
_TICK_SEC = _tb.numer / _tb.denom / 1e9
"""`ri_user_time` / `ri_system_time` 是 mach 时钟的 tick，不是纳秒：Apple silicon 上 1 tick = 125/3 ns。"""


def pid_usage(pid: int) -> tuple[float, float, int, int] | None:
    """(用户秒, 内核秒, phys_footprint 字节, 常驻字节)；进程没了或读不到是 None。"""
    ri = _RusageV2()
    if _libc.proc_pid_rusage(pid, _RUSAGE_INFO_V2, ctypes.byref(ri)) != 0:
        return None
    return ri.ri_user_time * _TICK_SEC, ri.ri_system_time * _TICK_SEC, ri.ri_phys_footprint, ri.ri_resident_size


def gpu_stats() -> tuple[dict, tuple[float, float]]:
    """整颗 GPU 的 `PerformanceStatistics`（读不到是空 dict），和这次 `ioreg` 自己花的（用户秒，内核秒）。"""
    p = subprocess.Popen(["ioreg", "-r", "-d", "1", "-c", "IOAccelerator", "-w0"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    out = p.stdout.read()
    p.stdout.close()
    _, _, ru = os.wait4(p.pid, 0)
    p.returncode = 0                                      # 已经 wait4 过：别让 Popen 再等一次
    cost = (ru.ru_utime, ru.ru_stime)
    i = out.find('"PerformanceStatistics" = {')
    if i < 0:
        return {}, cost
    body = out[i + len('"PerformanceStatistics" = {'):out.find("}", i)]
    stats = {}
    for kv in body.split(","):
        k, _, v = kv.partition("=")
        try:
            stats[k.strip().strip('"')] = int(v)
        except ValueError:
            pass
    return stats, cost


class MacTree:
    """后台线程按本进程的子孙树采样；`stop()` 在命令结束（已回收）之后调，返回（CPU 与 GPU 的账，`res` 汇总）。"""

    def __init__(self, series: Path | None, every: float = 0.25) -> None:
        import psutil
        self.psutil = psutil
        self.me = psutil.Process()
        self.every = every
        self.ru0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        self.ioreg_cpu = [0.0, 0.0]
        self.last: dict[int, tuple[float, float]] = {}    # pid -> 最后一次的（用户秒，内核秒）
        self.ever: set[int] = set()
        self.gpu_util: list[int] = []
        self.gpu_mem: list[int] = []
        self.gpu_t: list[float] = []
        self.s = {"samples": 0, "priv_peak_mb": 0.0, "gpu_peak_mb": 0.0, "gpu_nonff_peak_mb": 0.0, "gpu_shared_peak_mb": 0.0,
                  "ffmpeg_max_n": 0, "ffmpeg_unit_mb": 0.0, "roles": {}}
        self.procs: dict[int, list] = {}
        self.roles: dict[int, str] = {}
        self.error = self.killed = ""
        self.priv_limit = float(os.environ.get("RESMON_PRIV_LIMIT_MB") or 10000)
        self.fh = series.open("w", encoding="utf-8") if series else None
        self.stop_ev = threading.Event()
        self._gpu_sample()                                # 命令起之前的一拍：`gpu_mem_base_mb`
        self.t0 = time.perf_counter()
        self.th = threading.Thread(target=self._loop, daemon=True, name="macres")
        self.th.start()

    def _gpu_sample(self) -> None:
        stats, cost = gpu_stats()
        self.ioreg_cpu[0] += cost[0]
        self.ioreg_cpu[1] += cost[1]
        if "Device Utilization %" in stats:
            self.gpu_util.append(stats["Device Utilization %"])
            self.gpu_mem.append(stats.get("In use system memory", 0) >> 20)
            self.gpu_t.append(time.monotonic())

    def _loop(self) -> None:
        try:
            while not self.stop_ev.wait(self.every):
                self._sample()
                self._gpu_sample()
        except Exception as exc:                          # 采样出错不拖垮被测命令，但汇总里要看得出它半路停了
            self.error = f"{type(exc).__name__}: {exc}"

    def _role(self, p) -> str:
        if p.pid not in self.roles:
            try:
                self.roles[p.pid] = resmon.role_of(" ".join(p.cmdline()))
            except Exception:
                self.roles[p.pid] = "py"
        return self.roles[p.pid]

    def _brief(self, p) -> str:
        try:
            cmd = p.cmdline()
        except Exception:
            return ""
        return " ".join(a for a in cmd if a.startswith(("rec=", "det=")) or a.endswith(".jsonl"))[:120]

    def _sample(self) -> None:
        mb = 1 / (1 << 20)
        s = self.s
        kids = [p for p in self.me.children(recursive=True) if p.name() != "ioreg"] if self.me.is_running() else []
        live = {p.pid for p in kids}
        self.roles = {k: v for k, v in self.roles.items() if k in live}   # pid 会被复用
        agg: dict[str, list[float]] = {}
        tot = 0.0
        nff = 0
        for p in kids:
            u = pid_usage(p.pid)
            if u is None:
                continue
            self.last[p.pid] = (u[0], u[1])
            self.ever.add(p.pid)
            foot, res = u[2] * mb, u[3] * mb
            r = self._role(p)
            pp = self.procs.get(p.pid)
            if pp is None:
                pp = self.procs[p.pid] = [r, self._brief(p), 0.0, 0.0]
            pp[2] = max(pp[2], foot)
            a = agg.setdefault(r, [0.0, 0.0, 0.0, 0.0, 0])
            a[0] += foot
            a[1] += res
            a[4] += 1
            tot += foot
            nff += r == "ffmpeg"
        s["samples"] += 1
        if self.killed:
            self._kill(kids)
        elif tot > self.priv_limit:
            self.killed = f"物理占用 {tot:.0f} MB 超过 {self.priv_limit:.0f} MB"
            import sys
            print(f"[macres] **内存闸**：{self.killed}，已杀掉被测的进程树", file=sys.stderr, flush=True)
            self._kill(kids)
        s["priv_peak_mb"] = max(s["priv_peak_mb"], tot)
        s["ffmpeg_max_n"] = max(s["ffmpeg_max_n"], nff)
        for r, a in agg.items():
            pk = s["roles"].setdefault(r, {"priv_mb": 0.0, "ws_mb": 0.0, "gpu_mb": 0.0, "gpu_shared_mb": 0.0, "n": 0})
            for i, k in enumerate(("priv_mb", "ws_mb", "gpu_mb", "gpu_shared_mb", "n")):
                pk[k] = max(pk[k], a[i])
        if self.fh:
            self.fh.write(json.dumps({"t": round(time.perf_counter() - self.t0, 2), "priv": round(tot),
                                      "gpu": self.gpu_mem[-1] if self.gpu_mem else None,
                                      "roles": {r: [round(x) for x in a] for r, a in agg.items()}}) + "\n")

    def _kill(self, kids) -> None:
        for p in kids:
            try:
                p.kill()
            except Exception:
                pass

    def stop(self) -> tuple[dict, dict]:
        self.stop_ev.set()
        self.th.join(5)
        if self.th.is_alive():
            self.error = self.error or "采样线程 5 s 内没停"
        if self.fh:
            self.fh.close()
        ru = resource.getrusage(resource.RUSAGE_CHILDREN)
        user = ru.ru_utime - self.ru0.ru_utime - self.ioreg_cpu[0]
        sys_ = ru.ru_stime - self.ru0.ru_stime - self.ioreg_cpu[1]
        orphans = [pid for pid in self.ever if self.psutil.pid_exists(pid) and pid in self.last]
        for pid in orphans:                               # 还活着 = 没被回收进账：按最后一次读数补上
            user += self.last[pid][0]
            sys_ += self.last[pid][1]
        acct = {"user_sec": round(user, 2), "kernel_sec": round(sys_, 2), "cpu_sec": round(user + sys_, 2),
                "processes": len(self.ever), "peak_commit_mb": round(self.s["priv_peak_mb"], 1),
                "mem_metric": "phys_footprint 采样和的峰值（0.25 s）"}
        if orphans:
            acct["orphans_alive"] = len(orphans)
        if len(self.gpu_util) >= 2:
            span = max(self.every, self.gpu_t[-1] - self.gpu_t[1]) if len(self.gpu_t) > 2 else self.every
            util = self.gpu_util[1:]
            base, peak = self.gpu_mem[0], max(self.gpu_mem)
            acct.update(gpu_mem_base_mb=base, gpu_mem_peak_mb=peak, gpu_mem_delta_mb=peak - base,
                        gpu_busy_sec=round(sum(util) / len(util) / 100 * span, 2), gpu_samples=len(util),
                        gpu_sample_span_sec=round(span, 2), gpu_index=0)
        s = self.s
        s["gpu_bound_mb"] = 0.0
        top = sorted(self.procs.items(), key=lambda kv: -kv[1][2])[:12]
        s["procs"] = [{"pid": p, "role": v[0], "what": v[1], "priv_mb": round(v[2], 1), "gpu_mb": 0.0} for p, v in top]
        s["metric"] = "priv_mb = phys_footprint，ws_mb = 常驻；gpu_* 不分进程（统一内存），见旁注的 gpu_mem_*"
        if self.error:
            s["error"] = self.error
        if self.killed:
            s["killed"] = self.killed
        rnd = lambda v: round(v, 1) if isinstance(v, float) else v  # noqa: E731
        res = {k: ({r: {kk: rnd(vv) for kk, vv in d.items()} for r, d in v.items()} if k == "roles" else v if k in ("procs", "metric") else rnd(v))
               for k, v in s.items()}
        return acct, res
