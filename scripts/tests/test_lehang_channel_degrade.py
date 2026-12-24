# -*- coding: utf-8 -*-
"""乐航渠道刷新在 CDP 9333 连不上时只降级（2026-12-24 用户要求）。

fetch_lehang_channel.py 是 12:05 入口里的非致命步骤（缺渠道由发货申请表兜底）。
以前 CDP 连不上就整段 traceback + rc=1，日志一大片红字被误判成货件跟踪真故障。
现在：打一行 [skip]、返回 0、**不覆盖现有 channel_map.json**、不打印 traceback。
"""
from __future__ import annotations

import importlib.util
import sys
import urllib.error
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "pw_orders" / "fetch_lehang_channel.py"


def _load():
    spec = importlib.util.spec_from_file_location("fetch_lehang_channel_probe", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _BoomCDP:
    def __init__(self, port: int = 9333):
        self.port = port

    def new_tab(self, url: str):
        raise urllib.error.URLError(
            "[WinError 10061] 由于目标计算机积极拒绝，无法连接。")


def test_cdp_down_degrades_gracefully(tmp_path, capsys, monkeypatch):
    mod = _load()
    out = tmp_path / "channel_map.json"
    old = '{"LH1001": "以星卡派-包税"}'
    out.write_text(old, encoding="utf-8")
    monkeypatch.setattr(mod, "OUT", out)
    monkeypatch.setattr(mod, "login_token", lambda: "abcdef0123456789")
    monkeypatch.setattr(mod, "CDP", _BoomCDP)
    monkeypatch.setattr(sys, "argv", ["fetch_lehang_channel.py", "--lh", "LH10061065"])

    rc = mod.main()
    text = capsys.readouterr().out

    assert rc == 0, "CDP 不可用应降级为 rc=0，而不是把整轮当失败"
    assert "[skip]" in text and "CDP 9333" in text
    assert "Traceback" not in text
    assert out.read_text(encoding="utf-8") == old, "降级不得覆盖现有渠道表"


def test_login_api_down_also_degrades(tmp_path, capsys, monkeypatch):
    mod = _load()
    out = tmp_path / "channel_map.json"
    out.write_text('{"LH1001": "美森限时达-卡派包税"}', encoding="utf-8")
    monkeypatch.setattr(mod, "OUT", out)

    def _boom():
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(mod, "login_token", _boom)
    monkeypatch.setattr(sys, "argv", ["fetch_lehang_channel.py", "--lh", "LH10061065"])

    rc = mod.main()
    text = capsys.readouterr().out
    assert rc == 0
    assert "[skip]" in text and "登录接口" in text
    assert "Traceback" not in text


def test_source_has_degrade_path():
    src = SRC.read_text(encoding="utf-8")
    assert "def _degrade(" in src
    assert "[skip]" in src
    # 成功路径才写 OUT；降级早退在写之前
    assert src.index("def _degrade(") < src.index("OUT.write_text(")


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
