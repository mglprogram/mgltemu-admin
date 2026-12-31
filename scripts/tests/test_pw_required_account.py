# -*- coding: utf-8 -*-
"""帕沃尔只认 博盈通豪2（14450），非豪2 直接切号重登（2026-12-31 用户口径）。

「货件跟踪：非豪2账号的单，直接切号：账号：博盈通豪2 密码：…」

pw_session.login() 以前只验证"拿到了 user_id cookie / 能打开库存页"，
不核对登录后的账号名 —— cookie.txt 兜底若是别的账号（如豪4），会拿错账号的单。
现在：登录后读 user.php 的账号名；不是博盈通豪2 → 登出清 cookie →
用 resolve_account()（force_14450=True）的豪2 凭证重登一次；仍不对就抛 PWError。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "pw_orders" / "lib" / "pw_session.py"


def _load():
    spec = importlib.util.spec_from_file_location("pw_session_req_probe", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pw(monkeypatch, names: list[str]):
    mod = _load()
    pw = mod.PW()
    calls: list[str] = []
    seq = iter(names)

    monkeypatch.setattr(pw, "_login_once", lambda: calls.append("login"))
    monkeypatch.setattr(pw, "_account_name", lambda: next(seq))
    monkeypatch.setattr(pw, "_logout_and_clear", lambda: calls.append("logout"))
    monkeypatch.setattr(pw, "_load_cookie_fallback", lambda *a, **k: False)
    monkeypatch.setattr(mod, "resolve_account", lambda *a, **k: ("博盈通豪2", "pwd2"))
    return mod, pw, calls


def test_wrong_account_switches_and_relogs(monkeypatch):
    mod, pw, calls = _pw(monkeypatch, ["博盈通豪4", "博盈通豪2"])
    assert pw.login() is True
    assert calls == ["login", "logout", "login"], "发现非豪2 → 必须登出并用豪2重登"
    assert pw.user == "博盈通豪2"


def test_correct_account_no_extra_login(monkeypatch):
    mod, pw, calls = _pw(monkeypatch, ["博盈通豪2"])
    assert pw.login() is True
    assert calls == ["login"]


def test_unknown_account_name_does_not_block(monkeypatch):
    """user.php 读不到账号名（空）→ 不误判，保持原行为。"""
    mod, pw, calls = _pw(monkeypatch, [""])
    assert pw.login() is True
    assert calls == ["login"]


def test_switch_fails_raises(monkeypatch):
    import pytest
    mod, pw, calls = _pw(monkeypatch, ["博盈通豪4", "博盈通豪4"])
    with pytest.raises(mod.PWError):
        pw.login()


def test_required_constants():
    mod = _load()
    assert mod.PW_REQUIRED_USER == "博盈通豪2"
    assert mod.PW_REQUIRED_KEY == "14450"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
