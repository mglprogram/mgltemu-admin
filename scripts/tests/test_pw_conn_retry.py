# -*- coding: utf-8 -*-
"""帕沃尔连接重试韧性（2026-12-24）。

帕沃尔服务器是**间歇性超时**而非全断（实测 4 次请求 2 次 200、2 次 20s timeout）。
旧默认 4 次 / 退避 (1,3,8,20)=32s 撑不过一段抖动，导致 12:05 首跑 rc=7，
要等 15 分钟后自动补跑才成功。把默认重试提到 8 次 + 更长退避，
并在 run_temu_shipment_track.cmd 里显式设环境变量。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "scripts" / "pw_orders" / "lib" / "pw_session.py"
CMD = ROOT / "scripts" / "tasks" / "run_temu_shipment_track.cmd"


def _load():
    spec = importlib.util.spec_from_file_location("pw_session_probe", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_default_tries_is_8():
    import os
    old = os.environ.pop("PW_CONN_TRIES", None)
    try:
        assert _load()._conn_tries() == 8
    finally:
        if old is not None:
            os.environ["PW_CONN_TRIES"] = old


def test_env_override_works():
    import os
    old = os.environ.get("PW_CONN_TRIES")
    try:
        os.environ["PW_CONN_TRIES"] = "3"
        assert _load()._conn_tries() == 3
    finally:
        if old is None:
            os.environ.pop("PW_CONN_TRIES", None)
        else:
            os.environ["PW_CONN_TRIES"] = old


def test_default_backoff_long_enough():
    b = _load()._backoff()
    assert len(b) >= 8 and sum(b) >= 100


def test_cmd_sets_retry_env():
    s = CMD.read_text(encoding="utf-8")
    assert "PW_CONN_TRIES=8" in s
    assert "PW_CONN_BACKOFF=" in s


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
