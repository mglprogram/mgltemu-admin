# -*- coding: utf-8 -*-
"""授权入口页守卫（2026-12-02 KLS 整店卡死 900s 事故）。

事故经过
--------
KLS 当天 10:29 起跑整链，`split` 一路卡到 15 分钟上限被杀（`rc=124`），
接下来整店当天一单不发。现场查窗口：里面那页的 URL 是

    https://agentseller.temu.com/auth/authentication?redirectUrl=…%2Fmain%2Fdata-center%2Fgoods-data

即**授权入口页**。而 `temu_buylabel_api._page_ws` 是按 URL 关键字挑页的
（`orders.html` / `online-ship`），目标路径就藏在 `redirectUrl` 参数里 ⇒ 关键字照样命中，
拿到一张授权页回去抄 `x-phan-data` 签名。

签名是页面现算的，授权页永远算不出来 ⇒ `fresh_headers` 里
`Page.reload` + 20 轮 × 2s 全空，上层只能等到超时（900s）。
`run_temu_auth.py` 跑一次（它会清掉入口页、重开会话）之后，同一个接口
**5.8 秒**就返回了 434 单 —— 证明问题不在网络、不在账号，就在「挑了错误的页」。

现在两处兜底：
  ① `fresh_headers` 发现页面是授权页就**不 reload**（reload 只会继续钉在那页），直接返回 {}；
  ② `fetch_page` 发现是授权页就**立刻**返回 `ok=False` 并带上原因，
     让整店这一步「快而清楚」地失败，而不是拖满 900 秒。

这两条都是**便宜且确定**的判据，值得单测钉住。
"""
from __future__ import annotations

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.join(os.path.dirname(_HERE), "power")
if _POWER not in sys.path:
    sys.path.insert(0, _POWER)

import order_list_api as OL  # noqa: E402


#: 真机抓到的授权入口页（KLS 2026-12-02）
_AUTH_KLS = ("https://agentseller.temu.com/auth/authentication"
             "?redirectUrl=https%3A%2F%2Fagentseller.temu.com%2Fmain%2Fdata-center%2Fgoods-data")


@pytest.mark.parametrize("url", [
    _AUTH_KLS,
    "https://agentseller.temu.com/auth/authentication",
    "https://seller.kuajingmaihuo.com/login",
    "https://seller.kuajingmaihuo.com/settle/seller-login",
    "https://agentseller.temu.com/seller-login",
    "HTTPS://AGENTSELLER.TEMU.COM/AUTH/AUTHENTICATION",   # 大小写不敏感
])
def test_auth_pages_detected(url):
    """授权/登录入口页必须被认出来。"""
    assert OL._is_auth_url(url) is True


def test_empty_url_is_not_classified_as_auth():
    """空串**不**算授权页。

    空 URL 本身没有信息量，这里判 True 会把"读不到 URL"也变成"整店不发"；
    交给调用方按各自口径处理（`fetch_page` 拿到空 URL 仍会按原路径尝试）。
    宁可漏判成"去试一下"，也不要凭空把整店判死。
    """
    assert OL._is_auth_url("") is False


@pytest.mark.parametrize("url", [
    "https://agentseller-us.temu.com/mmsos/orders.html",
    "https://agentseller-us.temu.com/mmsos/orders.html?fulfillmentMode=0&queryType=2",
    "https://agentseller-us.temu.com/mmsos/online-ship.html",
    "https://agentseller.temu.com/goods/list",
    "https://agentseller.temu.com/main/data-center/goods-data",
])
def test_real_work_pages_not_blocked(url):
    """真正能抄签名的页（订单/发货/商品）**不许**被误判成授权页。

    误判的代价很大：`fetch_page` 会立刻报 ok=False，整店当天不发。
    """
    assert OL._is_auth_url(url) is False


def test_fetch_page_short_circuits_on_auth_page(monkeypatch):
    """`fetch_page` 命中授权页时立刻失败，**不去连 CDP、不 reload**（也就不会卡 900s）。"""
    monkeypatch.setattr(OL.A, "_page_ws", lambda store: ("ws://x", _AUTH_KLS))

    called = {"fresh": 0}

    def _boom(*a, **k):
        called["fresh"] += 1
        return {}

    monkeypatch.setattr(OL, "fresh_headers", _boom)

    r = OL.fetch_page("KinglamanSport", page=1, size=100)

    assert r["ok"] is False
    assert r["items"] == [] and r["total"] == 0
    assert "授权" in r["raw"]
    assert called["fresh"] == 0, "命中授权页时不该再走取签名（那才是卡死点）"


def test_fresh_headers_skips_reload_on_auth_page(monkeypatch):
    """`fresh_headers` 命中授权页返回 {}，且**不 reload**（reload 会把页面继续钉在授权页）。"""
    monkeypatch.setattr(OL.A, "_page_ws", lambda store: ("ws://x", _AUTH_KLS))
    monkeypatch.setattr(OL, "_HDR_CACHE", {})   # 绕开缓存

    reloaded = {"n": 0}

    class _FakeWs:                                # 任何连接尝试都记账（不该发生）
        def __init__(self, *a, **k):
            reloaded["n"] += 1
            raise AssertionError("命中授权页不该去连 CDP")

    monkeypatch.setattr("websockets.connect", _FakeWs)

    assert OL.fresh_headers("KinglamanSport") == {}
    assert reloaded["n"] == 0
