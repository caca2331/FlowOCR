"""守卫的 pytest 适配。`python dev_tools/pyrun.py -m pytest` 跑全套（pyrun 挑的是项目的 venv：系统 python 的依赖版本不同会带出假报错）。

为什么有守卫（methodology-audit 报告建议 2 / 4）：
项目此前**一行自动化验证都没有**，所有等价性检查都是手搓的一次性脚本，跑完就散。
而"守卫没弄坏正常路径"和"守卫真的会响"是两回事——
上一次口径事故正是**该报错的地方静默返回了 0**，退出码还是 0。

守卫按领域分在 `tests/guards/` 下（extract / smalltext / analyze / gametext / output / burn / infra，评测工具的尺在 fxeval），共用的在 `_common.py`；
新守卫写成对应模块里的 `t_*` 函数就会被 pytest 收到（`pyproject.toml` 的 `python_files` / `python_functions`），不用登记。
守卫里用 `check()` 记检查：一处挂了接着往下查，一个守卫报全它所有的失败；这里在每个守卫跑完后看 `FAILED` 有没有变长，变长就判这个用例失败。
"""
from __future__ import annotations

import importlib
import os

import pytest

try:            # 有的守卫在 cv2 缺席时塞一个空的桩模块（`sys.modules.setdefault`）；先 import 真的，挑着跑时结果才和全量一致
    importlib.import_module("cv2")
except ImportError:
    pass

from guards._common import FAILED

if not os.environ.get("CI"):    # 本机：整套守卫（含 xdist 的 worker 和 ffmpeg 子进程，都继承）降到低于正常，CPU 被争用时给前台让路；
    from flowocr import priority  # CI 的托管机是专用的，留在默认优先级，`t_priority` 才测得到默认那一支
    priority.lower()

MAX_WORKERS = 4
"""`-n auto` 的上限（默认并行，`pyproject.toml` 的 `addopts`）。2026-12-13 在维护者的机器上（16 逻辑核，有别的负载，
`dev_tools/jobcpu.py` 量整组进程，内存是同一时刻提交之和的峰值）全套 209 例，2 / 4 / 6 / 8 个 worker 墙钟 107 / 72 / 61 / 56 s、
内存峰值 3.2 / 4.5 / 5.8 / 7.2 GB。取 4（owner 2026-12-13）：这是日常主力机，比 6 慢约 10 s，给前台和别的任务多留一个多 GB。核数或内存不同的机器用环境变量
`PYTEST_XDIST_AUTO_NUM_WORKERS` 调。"""


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    before = len(FAILED)
    try:
        result = yield
    finally:                         # 抛了异常也清掉：每个用例只报自己的
        names = FAILED[before:]
        del FAILED[before:]
    if names:
        pytest.fail(f"{len(names)} 项检查未通过：" + "、".join(names), pytrace=False)
    return result


def pytest_pycollect_makeitem(collector, name, obj):
    """只收定义在这个模块里的函数：守卫模块 `from guards._common import *`，别处的 `t_*` / `test*` 被 import 进来不当用例跑。"""
    if isinstance(collector, pytest.Module) and callable(obj) \
            and getattr(obj, "__module__", None) not in (None, collector.obj.__name__):
        return []
    return None


@pytest.hookimpl(optionalhook=True)         # 没装 xdist（`-p no:xdist`）时照样能跑
def pytest_xdist_auto_num_workers(config):
    if env := os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS"):     # 别的机器（核数、内存不同）不改代码就能调
        return int(env)
    return min(os.cpu_count() or 1, MAX_WORKERS)
