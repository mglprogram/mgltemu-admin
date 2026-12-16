# -*- coding: utf-8 -*-
"""test_pw_browser_account.py — 钉住「帕沃尔浏览器会话的账号必须对」。

2026-12-16 真机事故：
    · 帕沃尔账号文件顶层是 **博盈通豪4**，但它的密码已失效；
      有效账号在 `accounts["14450"] = 博盈通豪2`（HTTP 实测 login OK，豪4 失败）。
    · `pw_session.PW` 会 `resolve_account(force_14450=True)` 自动切到豪2，
      但 `pw_browser.ensure_logged_in` **直接读顶层** ⇒ 浏览器自动登录永远用豪4。
    · 更隐蔽的是 `is_logged_in()` 只看「有没有登录表单」——浏览器挂着过期的豪4
      也算已登录 ⇒ 不再重登 ⇒ 查询恒 `{"rows":0,"cb":1,"cnt":"0"}` ⇒
      BHY/BAN/BS/BD/BE/KLS 六店 `hwc_order` 全部失败。
修法：
    ① ensure_logged_in 用同一个 `resolve_account()` 拿账号（豪2）；
    ② is_logged_in 还要核对页面上的登录账号 == 应登录账号；
    ③ 账号不对时先「安全退出」再登（否则 goto(login.php) 会被已登录 cookie 弹回）。
"""
from __future__ import annotations

import inspect
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_LIB = os.path.dirname(_HERE)
for p in (_LIB, _HERE):
    if p not in sys.path:
        sys.path.insert(0, p)


def test_ensure_logged_in_uses_resolve_account_not_raw_file():
    """自动登录账号必须走 resolve_account（会切到豪2），不能直接读文件顶层。"""
    import pw_browser as B
    src = inspect.getsource(B.ensure_logged_in)
    assert "resolve_account" in src, "没走 resolve_account → 会拿失效的豪4 去登录"
    assert 'd["user"]' not in src.split("resolve_account")[0], (
        "resolve_account 之前不该直接读文件顶层的 user")


def test_is_logged_in_checks_account_identity():
    """已登录还不够：账号不是应登录的（豪2）时必须判未登录。"""
    import pw_browser as B
    src = inspect.getsource(B.is_logged_in)
    assert "resolve_account" in src, "is_logged_in 没核对账号"
    assert "need_user" in src or "who" in src


def test_ensure_logged_in_logs_out_first_when_wrong_account():
    """账号不对时先退出再登录（否则会被已登录 cookie 弹回 user.php）。"""
    import pw_browser as B
    src = inspect.getsource(B.ensure_logged_in)
    assert "act=logout" in src, "缺「先退出」这一步"
    assert "login.php" in src
