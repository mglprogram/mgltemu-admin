# -*- coding: utf-8 -*-
"""钉住「帕沃尔滑动验证 → cookie.txt 兜底 + 自动从浏览器 profile 刷新」。

事故（2026-12-30 16:05 起）：
  TEMU 帕沃尔库存抓取失败：登录失败：没拿到 ECS[user_id] cookie（账号/密码不对？）
  → SHEIN-Stock-Sync rc=3、TEMU_Bottom_DailyStockSync rc=1、Powerwarehouse-SKU-Migrate-Daily rc=2

本质：
  · 帕沃尔 login.php 新增滑动验证（页面提示「请先完成滑动验证」）→ HTTP 账密登录不可用；
  · cookie.txt 是 12-29 用 document.cookie 写的 5 个键（缺 HttpOnly/ECS[remember]），已过期；
  · pw_session 的 cookie 兜底失败后没有自动续期；temu-bottom-stock-sync 的 sync.py 完全没有兜底。

修法：
  · 从 pw_browser 的 Chrome profile 用 CDP Network.getAllCookies 导出全量 cookie（9 键/1858 字符）写回 cookie.txt；
  · pw_cookie_sync.refresh_cookie_file() 可自动刷新；pw_session._load_cookie_fallback 失败时会调用它重试一次；
  · temu-bottom-stock-sync/scripts/sync.py 的 fetch_export 在账密登录没拿到 ECS[user_id] 时用 cookie.txt 兜底。
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts", "power", "lib"))
sys.path.insert(0, os.path.join(ROOT, "scripts", "pw_orders", "lib"))


def test_pw_cookie_sync_exists_and_uses_getallcookies():
    p = os.path.join(ROOT, "scripts", "power", "lib", "pw_cookie_sync.py")
    assert os.path.isfile(p), "缺少 pw_cookie_sync.py"
    src = open(p, encoding="utf-8").read()
    assert "Network.getAllCookies" in src
    assert "result" in src and "cookies" in src, "要从 res['result']['cookies'] 取（send 返回整条消息）"
    assert "ECS[user_id]" in src


def test_pw_session_fallback_refreshes_cookie():
    p = os.path.join(ROOT, "scripts", "pw_orders", "lib", "pw_session.py")
    src = open(p, encoding="utf-8").read()
    assert "def _load_cookie_fallback(self, allow_refresh: bool = True)" in src
    assert "pw_cookie_sync.refresh_cookie_file" in src, (
        "cookie.txt 兜底失败后应调用 pw_cookie_sync 自动刷新")


def test_bottom_sync_has_cookie_fallback():
    p = os.path.expanduser(r"~\.agents\skills\temu-bottom-stock-sync\scripts\sync.py")
    if not os.path.isfile(p):
        return
    src = open(p, encoding="utf-8").read()
    assert "def _load_pw_cookie_fallback" in src
    assert "_load_pw_cookie_fallback(s, base)" in src, "fetch_export 账密登录拿不到 user_id 时要用 cookie 兜底"
    assert "user_id" in src and "cookie.txt" in src
