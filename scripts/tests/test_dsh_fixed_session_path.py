# -*- coding: utf-8 -*-
"""追加钉住：固定会话 id 存在 sessions/ 子目录（不受 reset_sentinel rmtree 影响）。"""

import os
import sys
import tempfile
from unittest import mock

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.dirname(_TESTS)
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import dsh_task as D  # noqa: E402


def test_session_file_lives_in_sessions_subdir():
    """会话 id 必须在 <root>/sessions/<task>.json —— 不在哨兵目录里。"""
    with tempfile.TemporaryDirectory() as td:
        p = D._session_id_file("TEMU-X", td)
        assert os.path.dirname(p) == os.path.join(td, "sessions")
        assert p.endswith("TEMU-X.json")


def test_reset_sentinel_does_not_delete_session_id():
    """每轮 reset_sentinel 清空哨兵目录后，下一轮仍要能读到会话 id。"""
    with tempfile.TemporaryDirectory() as td:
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
    with tempfile.TemporaryDirectory() as td:
        other = os.path.join(td, "workspace")
        os.makedirs(other, exist_ok=True)
        D._write_session_id("TEMU-X", "session-ws", other)
        assert D._read_session_id("TEMU-X", other) == "session-ws"
        # 默认 root 不应串到别的 root
        assert D._read_session_id("TEMU-X", os.path.join(td, "other")) == ""


def test_turn_cap_forces_new_session():
    """跑到轮次上限就返回空（下轮自动建新会话），防历史无限膨胀。"""
    with tempfile.TemporaryDirectory() as td:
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
