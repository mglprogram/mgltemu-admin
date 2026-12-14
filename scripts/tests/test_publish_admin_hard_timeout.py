# -*- coding: utf-8 -*-
"""钉住「publish_admin.run() 的 timeout 必须硬生效」——2026-12-14 流量加速周更 rc=2 的本质。

报障（2026-12-14 06:00 → 07:10，飞书告警）：
    TEMU流量加速周更  结果码 2
    原因：Command '[...\\build_presale_data.py]' timed out after 900 seconds

本质：`publish_admin.run()` 用 `subprocess.run(capture_output=True, timeout=900)`。
`build_presale_data.py` 驱动紫鸟/CDP，**孙进程继承了管道写端**；
communicate() 永远等不到 EOF，timeout 到期后只 kill 直接子进程，孙进程仍握着写端
⇒ 白白耗满 900 秒才抛错，整轮 06:00→07:10 白跑。
这与 2026-12-13 在 auth_guard.ensure_auth 修掉的是同一个 Windows 陷阱。

修法：① 不用管道（临时文件）；② Popen + poll() + taskkill /T 杀整棵树。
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


def test_run_does_not_use_pipe():
    src = _src()
    m = re.search(r"def run\((.{0,2500}?)\n(?=class |def )", src, re.S)
    assert m, "找不到 run() 定义"
    body = m.group(1)
    # 去掉 docstring 与注释，只看真正的代码行
    body = re.sub(r'""".*?"""', "", body, flags=re.S)
    code = "\n".join(ln for ln in body.splitlines() if not ln.strip().startswith("#"))
    assert "capture_output=True" not in code, (
        "run() 不能用 capture_output（孙进程继承管道 ⇒ timeout 失效、白等 900s）")
    assert "Popen" in code, "run() 必须用 Popen + 轮询"
    assert "taskkill" in code or "_kill_tree" in code, "超时必须杀整棵树"


def test_run_returns_compat_object():
    """调用方只用 returncode/stdout/stderr，替身必须都有。"""
    src = _src()
    assert "_CompletedProcess" in src
    m = re.search(r"class _CompletedProcess\b(.{0,600})", src, re.S)
    assert m, "找不到 _CompletedProcess 类定义"
    for attr in ("returncode", "stdout", "stderr"):
        assert attr in m.group(1), "_CompletedProcess 缺 %s" % attr


def test_timeout_is_enforced_for_grandchild():
    """行为测试：子进程 spawn 一个挂住的孙进程，必须在 timeout 附近返回。"""
    sys.path.insert(0, os.path.dirname(PUB))
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import importlib.util  # noqa: PLC0415
    spec = importlib.util.spec_from_file_location("_pa_probe", PUB)
    mod = importlib.util.module_from_spec(spec)
    # 只加载模块级定义，不执行 main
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
