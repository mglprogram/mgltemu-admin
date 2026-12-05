# -*- coding: utf-8 -*-
"""钉住「定时任务固定在同一会话跑」（2026-12-05 用户令）。

用户原话：「我不想它每执行一个定时任务就重新开启一个新会话，
而是固定在一个会话跑定时任务」。

实现口径（见 dsh_task.py 顶部注释）：
  · 每个任务一个固定 session id（不是全部任务共用一个，避免上下文串味/并发互写）；
  · id 落盘在哨兵目录的 session_id.json，首轮建、后续复用；
  · `DSH_FIXED_SESSION=0` 可一键回到每次新建（回滚开关）；
  · 会话失效（dsh 报 does not exist）自动删旧 id 重建，任务不丢。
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


def _sid(payload):
    with tempfile.TemporaryDirectory() as td:
        with mock.patch.object(D, "SENTINEL_ROOT", td):
            D._write_session_id("TEMU-X", payload)
            return D._read_session_id("TEMU-X")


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
