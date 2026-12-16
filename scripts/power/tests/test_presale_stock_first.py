# -*- coding: utf-8 -*-
"""test_presale_stock_first.py — 7 天预售的单**一律不买面单、不发货**（2026-12-16 用户令）。

★ 用户 2026-12-16（推翻 2026-11-23 的「有货就发」）：
    「撤销 7天预售已买面单 sheet 的做法，**以后 7 天预售的 sheet 禁止买面单**」
    追问口径：「**所有 7 天预售单都不买面单 / 不发货**」。

⇒ 拆仓时 7 天预售单**不再因"有货"落到 HX / PW**，一律进 PRESALE 组：
   · 进 PRESALE ⇒ 不进任何发货组 ⇒ **不会买面单、不会下单**（label_hx/label_pw 只看 HX/PW/仓名）；
   · 缺货只是等补货，有货也一样不发（跟库存无关）。
（15 天预售 PRESALE15 的规则本次不动。）
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for p in (_POWER, os.path.join(_POWER, "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

import bel_split_by_stock as S  # noqa: E402

SKU = "BHY-YOGA-4SetA-XXL"          # 手工名单里确定算预售的款（仅 XXL）


def _ord(po, qty=1):
    return {"ord": po, "sku": SKU, "qty": qty}


def _n(g, key):
    return len(g.get(key) or [])


def _no_panel(monkeypatch):
    """把面板缓存置空 ⇒ 只按手工名单判预售（不依赖线上/本地面板，测试稳定）。"""
    monkeypatch.setattr(S, "PANEL_CACHE", {}, raising=True)
    monkeypatch.setattr(S, "PANEL_META", {}, raising=True)


def test_sku_is_presale():
    assert S.is_presale(SKU, "BHY"), "前提：这个 SKU 必须被判成预售"


def test_presale_with_hx_stock_still_presale(monkeypatch):
    """7天预售：**恒信有货也不发** —— 进 PRESALE，不进 HX。"""
    _no_panel(monkeypatch)
    lx_idx = {S.brand_tail(S.norm_sku(SKU)): [{"avail": 5}]}
    g = S.allocate([_ord("PO-1")], {}, lx_idx, store="BHY")
    assert _n(g, "PRESALE") == 1, g
    assert _n(g, "HX") == 0, g


def test_presale_with_pw_stock_still_presale(monkeypatch):
    """7天预售：**帕沃尔有货也不发** —— 进 PRESALE，不进 PW。"""
    _no_panel(monkeypatch)
    pw_idx = {S.brand_tail(S.norm_sku(SKU)): [{"stock": 3, "wh": "加州3仓"}]}
    g = S.allocate([_ord("PO-3")], pw_idx, {}, store="BHY")
    assert _n(g, "PRESALE") == 1, g
    assert _n(g, "PW") == 0, g


def test_presale_without_stock_goes_to_presale(monkeypatch):
    """没货同样进 PRESALE（等补货）。"""
    _no_panel(monkeypatch)
    g = S.allocate([_ord("PO-2")], {}, {}, store="BHY")
    assert _n(g, "PRESALE") == 1, g
    assert _n(g, "HX") == 0 and _n(g, "PW") == 0, g


def test_presale_partial_stock_stays_in_presale(monkeypatch):
    """整单要 3 件、只有 1 件 ⇒ 仍进预售。"""
    _no_panel(monkeypatch)
    lx_idx = {S.brand_tail(S.norm_sku(SKU)): [{"avail": 1}]}
    g = S.allocate([_ord("PO-4", 3)], {}, lx_idx, store="BHY")
    assert _n(g, "PRESALE") == 1, g
