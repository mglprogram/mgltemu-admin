# -*- coding: utf-8 -*-
"""钉住「定时任务固定在同一会话跑」（2026-12-05 用户令）。

⚠ 2026-12-07：上游 DSH 在 headless profile 下无法 resume（第 2 轮必 TRANSPORT），
所以**默认关闭**。下面这些用例都显式 `DSH_FIXED_SESSION=1` 打开功能来验证实现本身，
另有一条专门钉住"默认必须是关"。

实现口径（见 dsh_task.py 顶部注释）：
  · 每个任务一个固定 session id（不是全部任务共用一个，避免上下文串味/并发互写）；
  · id 落盘在哨兵目录**上一级**的 sessions/ 里，首轮建、后续复用；
  · `DSH_FIXED_SESSION=0/未设` 时一律不启用（当前默认）；
  · 会话失效（does not exist / 被写句柄占用）自动删旧 id 重建，任务不丢。
"""

import os
import sys
import tempfile
from unittest import mock

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.dirname(_TESTS)
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import dsh_task as D  # noqa: E402

#: 打开固定会话功能（验证实现用；生产默认是关的）
_ON = mock.patch.dict(os.environ, {"DSH_FIXED_SESSION": "1"})


def _sid(payload):
    with _ON, tempfile.TemporaryDirectory() as td:
        with mock.patch.object(D, "SENTINEL_ROOT", td):
            D._write_session_id("TEMU-X", payload)
            return D._read_session_id("TEMU-X")


def test_default_is_enabled():
    """默认必须**开启**固定会话 —— 用户 2026-12-09 令：「固定在一个会话，
    禁止执行一次开一个会话」。

    ⚠ 历史上这里曾经是"默认关"（2026-12-07：headless 恢复会话必 TRANSPORT）。
    现在改为默认开，靠 main() 里的自愈兜底：恢复失败 → 删旧 id 重建。
    """
    env = {k: v for k, v in os.environ.items() if k != "DSH_FIXED_SESSION"}
    with mock.patch.dict(os.environ, env, clear=True):
        assert D._fixed_session_enabled() is True


def test_can_still_disable():
    """仍保留关闭开关（DSH_FIXED_SESSION=0），出问题时可一键回退。"""
    with mock.patch.dict(os.environ, {"DSH_FIXED_SESSION": "0"}):
        assert D._fixed_session_enabled() is False


def test_session_id_roundtrip():
    """写进去的 id 必须原样读回来（下一轮靠它恢复会话）。"""
    assert _sid("session-abc-123") == "session-abc-123"


def test_invalid_session_id_ignored():
    """不是 session- 开头的脏 id 一律当没有，避免把垃圾传给 dsh。"""
    assert _sid("garbage") == ""
    assert _sid("") == ""


def test_kill_switch_disables_fixed_session():
    """DSH_FIXED_SESSION=0 时必须读不到 id（回到每次新建）。"""
    with mock.patch.dict(os.environ, {"DSH_FIXED_SESSION": "0"}), \
         tempfile.TemporaryDirectory() as td, \
         mock.patch.object(D, "SENTINEL_ROOT", td):
        D._write_session_id("TEMU-X", "session-abc")
        assert D._read_session_id("TEMU-X") == ""

def test_extract_session_id_from_json_events():
    """从 dsh --json 输出里抓 sessionId（首轮落盘用）。"""
    raw = "\n".join([
        '{"type":"session","sessionId":"session-2e1e2a77","cwd":"D:\\\\x"}',
        '{"type":"status","phase":"turn_start","turn":1}',
        '{"type":"final","text":"ok"}',
    ])
    assert D._session_id_from_events(raw) == "session-2e1e2a77"


def test_extract_returns_empty_when_no_session_event():
    raw = '{"type":"final","text":"ok"}'
    assert D._session_id_from_events(raw) == ""


def test_cmd_includes_session_id_when_given():
    """带 session id 时 dsh 命令行必须有 --session-id（且放在 stdin 占位前）。"""
    import subprocess
    seen = {}

    def fake_popen(cmd, **kw):
        seen["cmd"] = cmd
        raise OSError("stop here")

    with mock.patch.object(subprocess, "Popen", side_effect=fake_popen):
        D.run_agent("hi", 30, {}, session_id="session-fixed-1")

    cmd = seen["cmd"]
    assert "--session-id" in cmd
    i_sid, i_dash = cmd.index("--session-id"), cmd.index("-")
    assert i_sid < i_dash, "--session-id 必须在 stdin 占位 '-' 之前"


def test_cmd_omits_session_id_when_empty():
    """没有 id（首轮/开关关）时命令行不许出现 --session-id。"""
    import subprocess
    seen = {}

    def fake_popen(cmd, **kw):
        seen["cmd"] = cmd
        raise OSError("stop here")

    with mock.patch.object(subprocess, "Popen", side_effect=fake_popen):
        D.run_agent("hi", 30, {}, session_id="")

    assert "--session-id" not in seen["cmd"]

# ---------------------------------------------------------------------------
# 2026-12-11 补的自愈缺口：复用会话「什么都没执行」时必须换新会话重跑
# ---------------------------------------------------------------------------

def test_resume_without_any_work_rebuilds_session():
    """复用固定会话、但本轮**一条 attempts 都没有**（挂起/429）⇒ 换新会话重跑。

    真机证据（_logs\\dsh-runner\\TEMU-Fulfill-Daily.log）：
        12-10 turn=2 → rc=124 TIMEOUT after 10740s and nothing was executed
        12-11 turn=3 → rc=71  tools=[] turn=error（恢复后立刻 429）
    新会话（turn=1）从没出现这个现象：12-06 / 12-08 / 12-09 全成功。
    这条钉住「用固定会话 + 没执行任何东西 + 还有时间」三个条件同时成立时，
    必须删掉旧 id 并用 session_id="" 再跑一次，而不是直接把整天判死。
    """
    src = D.__dict__.get("main")
    import inspect
    code = inspect.getsource(src)
    assert "什么都没执行" in code, "缺少「复用会话但没执行」的自愈分支"
    assert "_no_work" in code
    assert 'session_id=""' in code, "自愈时必须用空 session_id 重建"
    assert "_left > 300" in code, "时间不够时不该起个头又超时"


def test_heal_happens_before_timeout_verdict():
    """自愈分支必须在 TIMEOUT 判定**之前** —— 否则先返回 124 就再没机会自愈。"""
    import inspect
    code = inspect.getsource(D.main)
    i_heal = code.find("什么都没执行")
    i_timeout = code.find("if dsh_rc == TIMEOUT:")
    assert i_heal > 0 and i_timeout > 0
    assert i_heal < i_timeout, "自愈必须在 TIMEOUT 分支之前"
