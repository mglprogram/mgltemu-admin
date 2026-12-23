# -*- coding: utf-8 -*-
"""钉住「去订单页后无认证页 + 探针 LOGIN_OK → 视为已登录，不误报 FAIL」。

事故（2026-12-23 03:30 TEMU-Auth-Keepalive rc=1 / KLS 授权 rc=42）：
    内存紧张（可用 296 MB < 800 MB）时 CDP 视图读不到店铺页，find_auth_page
    和 _page_is_seller 都落空，但探针明确返回 LOGIN_OK（落在 orders.html）。
    旧代码直接返回 "FAIL: 去订单页后仍无认证页" ⇒ 已登录的 KLS 被误判授权失败，
    触发告警并让下游任务误以为 KLS 掉登录。

修法：判 FAIL 前用 probe_login_state 复核；LOGIN_OK 则返回 "OK: 已登录，无需授权"。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DRV = os.path.join(ROOT, "scripts", "power", "lib", "auth_temu_driver.py")


def test_fail_branch_rechecks_probe_login_state():
    src = open(DRV, encoding="utf-8").read()
    marker = 'return "FAIL: 去订单页后仍无认证页"'
    i = src.find(marker)
    assert i > 0, "找不到 FAIL 分支"
    before = src[max(0, i - 1200):i]
    assert "probe_login_state(" in before, (
        "判 FAIL 前必须用 probe_login_state 复核真实登录态，"
        "避免 CDP 视图读不到时把已登录误判为授权失败")
    assert "LOGIN_OK" in before, "探针 LOGIN_OK 时应视为已登录"
    assert 'return "OK: 已登录，无需授权"' in before, "探针确认已登录应返回 OK"
