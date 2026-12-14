# -*- coding: utf-8 -*-
"""钉住「publish_admin.run() 委托共享硬超时工具」——2026-12-14 流量加速周更 rc=2 的本质。

报障（2026-12-14 06:00 → 07:10）：
    TEMU流量加速周更 rc=2，发布阶段 build_presale_data.py timed out after 900s
本质：Windows 上 subprocess.run(capture_output=True, timeout=N) 的 timeout
形同虚设（孙进程继承管道写端 → communicate 永远等不到 EOF）。
2026-12-14 已把 auth_guard / publish_admin 两处统一抽到 scripts/proc_util.py。
本测试钉住 publish_admin.run 必须走共享实现，不再自带一份。
"""
import os
import re
import sys
import time as _t

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PUB = os.path.join(ROOT, "scripts", "bel_goods", "publish_admin.py")


def _src():
    with open(PUB, encoding="utf-8") as fh:
        return fh.read()


def test_run_delegates_to_proc_util():
    src = _src()
    m = re.search(r"def run\((.{0,700}?)\n(?=def |class |\Z)", src, re.S)
    assert m, "找不到 run() 定义"
    body = re.sub(r'""".*?"""', "", m.group(1), flags=re.S)
    code = "\n".join(ln for ln in body.splitlines() if not ln.strip().startswith("#"))
    assert "proc_util.run_hard" in code, "run() 必须委托 scripts.proc_util.run_hard"
    assert "capture_output=True" not in code, "不能再用会挂死的管道 timeout"
    # 不应再自带本地实现
    assert "_kill_tree" not in src and "_CompletedProcess" not in src, (
        "本地重复实现已移除，统一走 proc_util")


def test_timeout_is_enforced_for_grandchild():
    """行为测试：经 run() 跑一个 spawn 挂住孙进程的命令，timeout 必须硬生效。"""
    sys.path.insert(0, os.path.dirname(PUB))
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import importlib.util  # noqa: PLC0415
    spec = importlib.util.spec_from_file_location("_pa_probe", PUB)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # noqa: F401

    code = (
        "import subprocess,sys,time;"
        "subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);"
        "time.sleep(120)"
    )
    t0 = _t.time()
    try:
        mod.run([sys.executable, "-c", code], timeout=3)
        raised = False
    except Exception as e:  # noqa: BLE001
        raised = type(e).__name__ == "TimeoutExpired"
    dt = _t.time() - t0
    assert raised, "必须抛 TimeoutExpired"
    assert dt < 30, "timeout=3 却用了 %.1fs —— 仍在等管道 EOF" % dt
