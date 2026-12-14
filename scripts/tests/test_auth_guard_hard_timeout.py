# -*- coding: utf-8 -*-
"""钉住「授权兜底的 timeout 必须硬生效」——这是 2026-12-13 预售提醒卡死 30 分钟的本质。

报障（2026-12-13 08:50 → 09:27 被杀）：
    TEMU-Presale-Notify  rc=267014（超时强杀）
    日志：[授权兜底] BHY 登录态已失效 → 触发授权 → 然后卡住，
          栈停在 subprocess.py _wait → WaitForSingleObject，最后被 ^C 打断。

本质：`subprocess.run(..., capture_output=True, timeout=300)` 在 Windows 上
**timeout 不生效**。`capture_output` 走管道，而 `run_temu_auth.py` 驱动紫鸟/CDP，
**孙进程继承了管道写端**；`communicate()` 等管道 EOF，timeout 到期后 run 只 kill
直接子进程，孙进程仍握着写端 ⇒ 父进程永远等不到 EOF，无限挂起。
结果：本该 300s 上限的授权，把整轮任务拖到 Windows 30 分钟上限被强杀。

修法：① 不用管道，stdout/stderr 重定向到临时文件（无句柄可继承）；
      ② Popen + 轮询 poll()，超时 taskkill /T /F 杀整棵树。
"""
import os
import re
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                   "scripts", "power", "lib")
GUARD = os.path.join(LIB, "auth_guard.py")


def _src():
    with open(GUARD, encoding="utf-8") as fh:
        return fh.read()


def test_ensure_auth_does_not_use_pipe_run():
    """ensure_auth 不许再用 subprocess.run(capture_output=True, timeout=...) 跑授权。"""
    src = _src()
    m = re.search(r"def ensure_auth\((.{0,4000}?)\ndef ", src, re.S)
    assert m, "找不到 ensure_auth 定义"
    body = m.group(1)
    assert "capture_output=True" not in body, (
        "ensure_auth 不能用 capture_output（管道句柄会被孙进程继承 ⇒ timeout 失效、无限挂起）")
    assert "_run_with_hard_timeout" in body, "ensure_auth 必须走 _run_with_hard_timeout"


def test_hard_timeout_delegates_to_proc_util():
    """2026-12-14：本地实现已抽到 scripts/proc_util.py，此处只保留薄封装。"""
    src = _src()
    m = re.search(r"def _run_with_hard_timeout\((.{0,700}?)\n(?=def )", src, re.S)
    assert m, "找不到 _run_with_hard_timeout 定义"
    assert "proc_util.run_hard_text" in m.group(1), (
        "_run_with_hard_timeout 必须委托共享的 proc_util.run_hard_text")
    assert "subprocess.Popen" not in m.group(1), "不应再自带本地 Popen 实现"
    assert "def _kill_tree" not in src, "杀树逻辑已统一到 proc_util，不应再有本地副本"


def test_hard_timeout_actually_enforced():
    """行为测试：一个必然挂住的子进程，必须在 timeout 附近返回而不是无限等。"""
    sys.path.insert(0, LIB)
    import auth_guard  # noqa: PLC0415
    import time as _t

    # 一个自己挂住、并 spawn 一个也挂住的孙进程的场景（用 python -c 模拟）
    code = (
        "import subprocess,sys,time;"
        "subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);"
        "time.sleep(120)"
    )
    t0 = _t.time()
    try:
        auth_guard._run_with_hard_timeout([sys.executable, "-c", code], timeout=3)
        raised = False
    except Exception as e:  # noqa: BLE001
        raised = type(e).__name__ == "TimeoutExpired"
    dt = _t.time() - t0
    assert raised, "必须抛 TimeoutExpired"
    assert dt < 30, "timeout=3 却用了 %.1fs —— 说明仍在等管道 EOF（孙进程握着句柄）" % dt
