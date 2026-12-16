# -*- coding: utf-8 -*-
"""test_presale_labeled_sheet.py — 钉住「7天预售已买面单」sheet 的口径。

用户 2026-12-16 口径：
  · 7天预售单「有货才买面单」——拆仓时分到 HX/PW 的预售单，如果当天买了面单，
    必须单独列一张「<店> 7天预售已买面单」sheet（每店各自一张、标店铺）；
  · 「没分配到库存」的订单（PRESALE 组）**不许买面单**，绝不进这张 sheet。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for p in (_POWER, os.path.join(_POWER, "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

import gen_shortage_fail_xlsx as G  # noqa: E402


def _row(po, sku, qty=1):
    return {"ord": po, "sku": sku, "qty": qty}


def _split():
    return {"groups": {
        # 有库存、已买面单的预售单
        "HX": [_row("PO-HX1", "BHY-204207-4SetA-XL"), _row("PO-HX2", "BHY-YOGA-4SetA-XXL")],
        "PW": [_row("PO-PW1", "BHY-204207-4SetA-XL")],
        # 没分到库存、不该买面单的预售单
        "PRESALE": [_row("PO-PRE1", "BHY-H103903-2B-M")],
        "MISS": [], "PRESALE15": [], "HOLD_SKU": [],
    }}


def test_only_labeled_presale_orders_in_sheet(monkeypatch):
    """只有「分到库存(HX/PW) + 是预售款 + 已买面单」才进 sheet。"""
    import bel_split_by_stock as B
    monkeypatch.setattr(B, "is_presale", lambda sku, store: "-4SETA" in str(sku).upper()
                        or "YOGA" in str(sku).upper())
    monkeypatch.setattr(G, "group_sheets", G.group_sheets)  # noqa: F841  (保明确)
    # 已买面单集合只包含 PO-HX1 / PO-PW1，不含 PO-HX2、PO-PRE1
    sheets = G.group_sheets([], _split(), "BHY", label_ords={"PO-HX1", "PO-PW1"})
    blk = sheets.get("BHY 7天预售已买面单")
    assert blk is not None
    nos = {r["参考单号"] for r in blk["rows"]}
    assert nos == {"PO-HX1", "PO-PW1"}, nos
    assert blk["side"] == "PRESALE_LABELED"
    assert all(r["店铺"] == "BHY" for r in blk["rows"])


def test_no_sheet_without_labels():
    """没有任何已买面单记录时不该出这张 sheet。"""
    sheets = G.group_sheets([], _split(), "BHY", label_ords=None)
    assert not any("7天预售已买面单" in k for k in sheets)
    sheets2 = G.group_sheets([], _split(), "BHY", label_ords=set())
    assert not any("7天预售已买面单" in k for k in sheets2)


def test_presale_group_orders_never_in_labeled_sheet(monkeypatch):
    """PRESALE（没分到库存）的单即使出现在已买集合里也绝不入表。"""
    import bel_split_by_stock as B
    monkeypatch.setattr(B, "is_presale", lambda sku, store: True)
    sheets = G.group_sheets([], _split(), "BHY", label_ords={"PO-PRE1"})
    blk = sheets.get("BHY 7天预售已买面单")
    assert blk is None, "没分到库存的预售单不该有面单 sheet"


def test_sheet_in_write_order():
    """write_xlsx 的 sheet 顺序里包含这张表。"""
    import inspect
    src = inspect.getsource(G.write_xlsx)
    assert "7天预售已买面单" in src
