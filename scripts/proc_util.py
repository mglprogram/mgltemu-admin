# -*- coding: utf-8 -*-
"""子进程硬超时工具 —— Windows 上**唯一**可靠的 run-with-timeout 实现。

为什么需要它（2026-12-13 / 12-14 连踩两次，用户令「抽成共享工具避免第四处」）
--------------------------------------------------------------------------
`subprocess.run(cmd, capture_output=True, timeout=N)` 在本机**timeout 形同虚设**：

  · `capture_output=True` 走**管道**；
  · 我们跑的子进程（`run_temu_auth.py` / `build_presale_data.py`）会驱动紫鸟/CDP，
    **孙进程继承了管道写端**；
  · `communicate()` 必须等所有写端关闭才拿到 EOF；
  · timeout 到期后 `run` 只 kill **直接子进程**，孙进程仍握着写端
    ⇒ 父进程永远等不到 EOF ⇒ 无限挂起（直到被外部 Ctrl+C 或 Windows 任务上限强杀）。

已踩过的两个坑：

  · 2026-12-13 `auth_guard.ensure_auth`：300s timeout 无效，预售提醒卡到 30 分钟被杀（267014）；
  · 2026-12-14 `publish_admin.run`：900s timeout 无效，流量加速周更白跑 70 分钟（rc=2）。

统一修法（本模块）：

  ① **不用管道**：stdout/stderr 重定向到 `tempfile.TemporaryFile()`，没有句柄可被继承；
  ② 用 `Popen` + 轮询 `poll()`，超时就 `kill_tree()`（`taskkill /F /T` 杀整棵树）；
  ③ 返回标准 `subprocess.CompletedProcess`，调用方按常规取 returncode/stdout/stderr。

所有需要「带超时的子进程调用」（尤其会驱动浏览器/CDP 的）都应走这里，
不要再写 `subprocess.run(..., capture_output=True, timeout=...)`。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time

#: Windows 下给子进程：CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
#: 不开可见黑窗、不与父控制台共享 Ctrl+C 信号。
_CREATE_FLAGS = 0x08000000 | 0x00000200 if os.name == "nt" else 0

#: 轮询间隔（秒）——足够细，又不烧 CPU
_POLL_INTERVAL = 0.2


class CompletedProcess:
    """`subprocess.CompletedProcess` 的最小实现（只需 4 个字段）。"""

    def __init__(self, args, returncode, stdout, stderr):
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return "CompletedProcess(args=%r, returncode=%r)" % (self.args, self.returncode)


def kill_tree(p: subprocess.Popen) -> None:
    """连**孙进程**一起杀（Windows 用 taskkill /T）。杀不掉也不抛。

    只 kill 直接子进程是不够的：孙进程仍握着管道/窗口，会变成孤儿继续跑。
    """
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                           capture_output=True, timeout=20)
        else:
            p.kill()
    except Exception:  # noqa: BLE001 - 尽力而为
        pass
    try:
        p.wait(timeout=10)
    except Exception:  # noqa: BLE001
        pass


def run_hard(cmd: list, timeout: float, cwd: str = "", env: dict | None = None,
             text: bool = True, encoding: str = "utf-8") -> CompletedProcess:
    """跑子进程并保证 timeout 是**硬上限**。

    Args:
        cmd: 命令与参数列表（不要用字符串+shell=True）。
        timeout: 硬超时秒数。
        cwd: 工作目录，为空则继承。
        env: 环境变量，为 None 则继承。
        text: 仅影响返回值的解码（始终按文本读回）。
        encoding: 输出解码编码，默认 utf-8。

    Returns:
        CompletedProcess（returncode / stdout / stderr）。

    Raises:
        subprocess.TimeoutExpired: 超时（已杀整棵树），由调用方决定怎么处理。
    """
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = _CREATE_FLAGS

    fout = tempfile.TemporaryFile()
    ferr = tempfile.TemporaryFile()
    try:
        p = subprocess.Popen(cmd, cwd=(cwd or None), env=env,
                             stdout=fout, stderr=ferr, stdin=subprocess.DEVNULL, **kw)
        deadline = time.time() + float(timeout)
        while True:
            rc = p.poll()
            if rc is not None:
                break
            if time.time() >= deadline:
                kill_tree(p)
                raise subprocess.TimeoutExpired(cmd, timeout)
            time.sleep(_POLL_INTERVAL)
        fout.seek(0)
        ferr.seek(0)
        return CompletedProcess(
            cmd, rc,
            fout.read().decode(encoding, "replace"),
            ferr.read().decode(encoding, "replace"))
    finally:
        for f in (fout, ferr):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass


def run_hard_text(cmd: list, timeout: float, **kw) -> tuple:
    """`run_hard()` 的精简版：直接返回 `(stdout+stderr, returncode)`。

    给 auth_guard 那种「只要合并输出 + rc」的调用方用。
    """
    r = run_hard(cmd, timeout, **kw)
    return (r.stdout + r.stderr), r.returncode
