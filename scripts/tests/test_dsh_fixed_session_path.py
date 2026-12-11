# -*- coding: utf-8 -*-
"""固定会话的路径与自愈行为（2026-12-05），2026-12-07 补充上游 bug 说明。

⚠ 默认 **关**（`DSH_FIXED_SESSION` 未设/0）—— headless profile 下第 2 轮 resume
必然 `TRANSPORT: Connection error`，是上游 bug：
  https://dshdocs.com/troubleshooting/headless-transport-error-after-tool-call/
所以这里的用例都显式打开功能来验证**实现本身**是对的。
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

_ON = mock.patch.dict(os.environ, {"DSH_FIXED_SESSION": "1"})


def test_session_file_lives_in_sessions_subdir():
    """会话 id 必须在 <root>/sessions/<task>.json —— 不在哨兵目录里。"""
    with tempfile.TemporaryDirectory() as td:
        p = D._session_id_file("TEMU-X", td)
        assert os.path.dirname(p) == os.path.join(td, "sessions")
        assert p.endswith("TEMU-X.json")


def test_reset_sentinel_does_not_delete_session_id():
    """每轮 reset_sentinel 清空哨兵目录后，下一轮仍要能读到会话 id。"""
    with _ON, tempfile.TemporaryDirectory() as td:
        D._write_session_id("TEMU-X", "session-keep", td)
        sentinel = os.path.join(td, "TEMU-X")
        os.makedirs(sentinel, exist_ok=True)
        with open(os.path.join(sentinel, "attempts.jsonl"), "w") as fh:
            fh.write("junk")

        D.reset_sentinel(sentinel)

        assert not os.path.exists(os.path.join(sentinel, "attempts.jsonl")), "哨兵应被清空"
        assert D._read_session_id("TEMU-X", td) == "session-keep", "会话 id 不能被清掉"


def test_workspace_root_is_honoured():
    """哨兵被搬进 cwd 工作区时，会话 id 也必须跟着搬到那个 root。"""
    with _ON, tempfile.TemporaryDirectory() as td:
        other = os.path.join(td, "workspace")
        os.makedirs(other, exist_ok=True)
        D._write_session_id("TEMU-X", "session-ws", other)
        assert D._read_session_id("TEMU-X", other) == "session-ws"
        # 另一个 root 不应串
        assert D._read_session_id("TEMU-X", os.path.join(td, "other")) == ""


def test_turn_cap_forces_new_session():
    """跑到轮次上限就返回空（下轮自动建新会话），防历史无限膨胀。"""
    with _ON, tempfile.TemporaryDirectory() as td:
        D._write_session_id("TEMU-X", "session-old", td, turns=10)
        with mock.patch.dict(os.environ, {"DSH_SESSION_MAX_TURNS": "10"}):
            assert D._read_session_id("TEMU-X", td) == ""
        with mock.patch.dict(os.environ, {"DSH_SESSION_MAX_TURNS": "11"}):
            assert D._read_session_id("TEMU-X", td) == "session-old"


def test_turn_is_extracted_from_events():
    """从 dsh --json 事件里读 turn（轮次上限靠它）。"""
    raw = "\n".join([
        '{"type":"status","phase":"turn_start","turn":1}',
        '{"type":"status","phase":"turn_end","turn":1}',
        '{"type":"session","sessionId":"session-x"}',
    ])
    assert D._turn_from_events(raw) == 1


def test_broken_session_markers_are_recognised():
    """两种「这个 id 用不了」的报错都必须能被识别并触发重建。

    2026-12-06 实测：AutomationPanel-Refresh 连 4 轮 rc=71，agent.log 是
    `is already owned by an active write handle`（上一轮进程被强杀留下的写句柄登记）。
    """
    src = open(os.path.join(_SCRIPTS, "dsh_task.py"), encoding="utf-8").read()
    assert "does not exist" in src
    assert "already owned by an active write handle" in src
    seg = src.split("_sid_broken")[1][:600]
    assert "does not exist" in seg
    assert "active write handle" in seg


def test_transport_error_is_retried():
    """模型接口抖动（TRANSPORT）不能一次就把任务判死 —— 必须重试一次。

    2026-12-07：12-06 晚一波任务集体 rc=71，全是 TRANSPORT，当时 API 本身是好的。
    """
    src = open(os.path.join(_SCRIPTS, "dsh_task.py"), encoding="utf-8").read()
    assert "TRANSPORT" in src
    assert "模型接口连接抖动" in src, "缺 TRANSPORT 重试分支"
