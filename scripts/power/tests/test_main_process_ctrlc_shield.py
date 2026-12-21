# -*- coding: utf-8 -*-
"""test_main_process_ctrlc_shield.py — 钉住「主进程也屏蔽控制台 Ctrl+C」。

2026-12-21 真机：04:00 那班 04:16 被外部 console CTRL_C 打断，主线程 `t.join()`
抛 KeyboardInterrupt，整条发货链直接退出：7 店只跑完 BE 与部分 BHY，其余
BEL/BANGL/BSGL/BD/KinglamanSport 一行日志都没有（LastTaskResult=267014=0x41306）。
历史上 12-01/03/04/05/06/08 都是同一处 `t.join()`。

之前 `ctrlc_shield/sitecustomize.py` 只通过 PYTHONPATH 护住了**子进程**；
主进程 `run_fulfill_daily_inner.py` 与 `.cmd` 第一个 Python 进程
`run_with_window_lock.py` 都没屏蔽 ⇒ 一记 CTRL_C 就能打断整条链。
"""
from __future__ import annotations

import inspect
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))          # scripts/power/tests
_SCRIPTS = os.path.dirname(os.path.dirname(_HERE))           # scripts
_TASKS = os.path.join(_SCRIPTS, "tasks")
for _p in (_SCRIPTS, _TASKS):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def test_inner_runner_shields_console_signals():
    """run_fulfill_daily_inner 主进程必须 SIG_IGN SIGINT/SIGBREAK。"""
    import run_fulfill_daily_inner as I
    src = inspect.getsource(I._shield_console_signals)
    assert "SIGINT" in src and "SIGBREAK" in src
    assert "signal.SIG_IGN" in src
    main_src = inspect.getsource(I.main)
    assert "_shield_console_signals()" in main_src, "main() 启动时必须先屏蔽"
    # 必须在 run_all() 之前
    assert main_src.index("_shield_console_signals()") < main_src.index("run_all()")


def test_window_lock_wrapper_shields_console_signals():
    """run_with_window_lock.py 是 .cmd 起的第一个 Python 进程，也要屏蔽。"""
    import importlib.util
    p = os.path.join(_SCRIPTS, "run_with_window_lock.py")
    spec = importlib.util.spec_from_file_location("_rwl_probe", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    src = inspect.getsource(m._shield_console_signals)
    assert "SIGINT" in src and "SIGBREAK" in src and "signal.SIG_IGN" in src
    assert "_shield_console_signals()" in inspect.getsource(m.main)


def test_shield_function_actually_installs_ign():
    """真调用一次：装上后 signal.getsignal 必须返回 SIG_IGN。"""
    import signal
    import run_fulfill_daily_inner as I
    old = signal.getsignal(signal.SIGINT)
    try:
        I._shield_console_signals()
        assert signal.getsignal(signal.SIGINT) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGINT, old)
