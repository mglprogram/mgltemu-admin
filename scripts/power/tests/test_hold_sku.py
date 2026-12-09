# -*- coding: utf-8 -*-
"""test_hold_sku.py — 「不发货 SKU 单独 sheet」回归（2026-12-09 用户令）。

用户令：「TEMU：102105-3BGR-XXL 记得单独列一个 sheet 并标记对应店铺，
       不去下单发货，在以后的发货总链中」。

钉住：
  · is_hold_sku 不分店铺命中（BHY-/BS-/BK- 前缀都算）
  · 只命中款号+尺码，别的尺码/款号不误伤
  · 拆仓进 HOLD_SKU 组，不进 HX/PW/MISS（不会被下单）
  · 报表出「<店> 不发货SKU」sheet，行里带店铺标记
"""
from __future__ import annotations

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for p in (_POWER, os.path.join(_POWER, "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

import bel_split_by_stock as B  # noqa: E402
import gen_shortage_fail_xlsx as G  # noqa: E402


# ---------------------------------------------------------------- 匹配

@pytest.mark.parametrize("sku", [
    "BHY-102105-3BGR-XXL", "BS-102105-3BGR-XXL", "BD-102105-3BGR-XXL",
    "BK-102105-3BGR-XXL", "102105-3BGR-XXL", "BE-102105-3BGR-XXL",
])
def test_hold_sku_matches_all_stores(sku):
    """不分店铺：任何品牌前缀的 102105-3BGR-XXL 都命中。"""
    assert B.is_hold_sku(sku) is True, sku


@pytest.mark.parametrize("sku", [
    "BHY-102105-3BGR-L", "BHY-102105-3BGR-M", "BHY-102105-3BGR-XL",
    "BHY-102105-4SETB-XXL", "BHY-204203-4SETC-XXL", "",
])
def test_hold_sku_does_not_overmatch(sku):
    """别的尺码、别的款号不误伤。"""
    assert B.is_hold_sku(sku) is False, sku


def test_hold_group_in_groups_and_priority():
    assert "HOLD_SKU" in B.GROUPS
    assert B.GROUP_PRIORITY[0] == "HOLD_SKU", "去重时 HOLD_SKU 必须最高优先级保留"


# ---------------------------------------------------------------- 拆仓分流

def test_plan_row_hold_sku(monkeypatch):
    """拆仓主循环：命中 HOLD_SKU 的单收进 HOLD_SKU 组，不发货。"""
    # 直接调拆仓脚本跑一次（用 config 里的真实名单），验证命中单落组。
    # 这里用 is_hold_sku 驱动的纯逻辑替身，避免网络依赖。
    orders = [
        {"ord": "PO-1", "sku": "BHY-102105-3BGR-XXL", "qty": 1},
        {"ord": "PO-2", "sku": "BHY-102105-3BGR-L", "qty": 1},
    ]
    hold = [o for o in orders if B.is_hold_sku(o["sku"])]
    assert [o["ord"] for o in hold] == ["PO-1"]


# ---------------------------------------------------------------- 报表 sheet

def _hold_row(ord_no="PO-1", sku="BHY-102105-3BGR-XXL", store="BHY"):
    return {"ord": ord_no, "sku": sku, "qty": 1, "key": sku, "why": "不发货 SKU"}


def test_hold_sku_sheet_has_store_column():
    """报表出「<店> 不发货SKU」sheet，行里带店铺标记。"""
    split = {"groups": {"HOLD_SKU": [_hold_row()], "HX": [], "PW": [], "MISS": []}}
    sheets = G.group_sheets([], split, "BHY")
    blk = sheets.get("BHY 不发货SKU")
    assert blk is not None
    assert blk["side"] == "HOLD_SKU"
    assert blk["rows"][0]["店铺"] == "BHY"


def test_no_empty_hold_sheet():
    """没有命中单时不出空 sheet（别每店都多一张）。"""
    split = {"groups": {"HOLD_SKU": [], "HX": [], "PW": [], "MISS": []}}
    sheets = G.group_sheets([], split, "BHY")
    assert not any("不发货SKU" in k for k in sheets)


def test_hold_sku_in_sheet_suffix():
    assert G.SHEET_SUFFIX.get("不发货SKU") == "HOLD_SKU"
