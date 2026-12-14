# -*- coding: utf-8 -*-
"""scripts/proc_util.py —— 统一的子进程硬超时（避免 Windows timeout 陷阱第四处）。

钉住的契约：
  1. run_hard 不用管道（capture_output），改用临时文件；
  2. 超时 kill_tree 用 taskkill /T 杀整棵树；
  3. 行为：孙进程继承句柄时，timeout 仍必须硬生效（这是修 bug 的关键证据）；
  4. 正常完成返回 CompletedProcess，字段与 subprocess 兼容。
"""
import importlib.util
import os
import subprocess
import sys
import time as _t

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MOD_PATH = os.path.join(ROOT, "scripts", "proc_util.py")


def _mod():
    spec = importlib.util.spec_from_file_location("_proc_util_probe", MOD_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_pipe_capture():
    with open(MOD_PATH, encoding="utf-8") as fh:
        src = fh.read()
    # 去掉 docstring 再看代码，避免注释里的说明文字干扰
    import re
    code = re.sub(r'""".*?"""', "", src, flags=re.S)
    code = "\n".join(ln for ln in code.splitlines() if not ln.strip().startswith("#"))
    assert "capture_output=True" not in code.split("def run_hard")[1].split("def run_hard_text")[0], (
        "run_hard 不能用管道（孙进程继承写端 ⇒ timeout 失效）")
    assert "TemporaryFile" in code, "必须用临时文件重定向 stdout/stderr"


def test_kill_tree_uses_taskkill_t():
    mod = _mod()
    # 用一个真起的子进程验证 kill_tree 走 taskkill（不真的检查它杀谁，只验证调用路径存在）
    assert "taskkill" in open(MOD_PATH, encoding="utf-8").read()
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    try:
        mod.kill_tree(p)
        assert p.poll() is not None, "kill_tree 后进程应已退出"
    finally:
        if p.poll() is None:
            p.kill()


def test_timeout_hard_even_with_grandchild():
    """核心回归：子进程 spawn 挂住的孙进程，timeout 仍必须在秒级返回。"""
    mod = _mod()
    code = (
        "import subprocess,sys,time;"
        "subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);"
        "time.sleep(120)"
    )
    t0 = _t.time()
    try:
        mod.run_hard([sys.executable, "-c", code], timeout=3)
        raised = False
    except Exception as e:  # noqa: BLE001
        raised = type(e).__name__ == "TimeoutExpired"
    dt = _t.time() - t0
    assert raised, "必须抛 TimeoutExpired"
    assert dt < 30, "timeout=3 却用了 %.1fs —— 说明仍在等孙进程握着的管道 EOF" % dt


def test_normal_completion_fields():
    mod = _mod()
    r = mod.run_hard([sys.executable, "-c", "print('hello'); import sys; sys.stderr.write('err')"],
                     timeout=10)
    assert r.returncode == 0
    assert "hello" in r.stdout
    assert "err" in r.stderr
