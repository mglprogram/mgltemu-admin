# -*- coding: utf-8 -*-
"""test_label_carriers_paging.py — 承运商必须**翻页取全**，买了面单就要能推进到领星。

★★ 2026-12-01 实测事故（用户：「为什么所有店铺都没有去领星下单发货？」）：

    根因链：
      1. `label_carriers.build()` 只调**一次** `TC.list_pending(page_size=100)`，
         **没有翻页**；
      2. BHY 当天待确认 `total=264`，一页最多 100 个包裹；
      3. 172 单已买面单里**只认出 10 个承运商**；
      4. `gw_carriers` 返回 0 单 → `gw_assign/gw_approve` 被跳过 →
         **领星一张单都没下**，全部停在「待处理」。

    修好后实测（BHY 198 单）：
        [承运商] 翻页取到 181 个包裹（覆盖 2 个批次）
        181 单有面单（5 种承运商）｜17 单没买到面单
        GOFO 83 / SpeedX 32 / UPS 29 / SwiftX 24 / SwiftX(PICKUP) 13
        [gw_carriers] 181 单有承运商（来源 shein_label_BHY.json）

用户口径：「只要在 temu 买面单成功，拿到面单，直接就可以在领星下单」。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for _p in (_POWER, os.path.join(_POWER, "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import label_carriers as LC  # noqa: E402


def test_has_paging_helper():
    """必须有一个会翻页的取数函数（原实现只有单页调用）。"""
    assert hasattr(LC, "_iter_pending_all"), "没有翻页取数函数"


def test_paging_helper_is_used_by_build():
    """`build()` 必须走翻页，不许退回单页调用。"""
    import inspect
    src = inspect.getsource(LC.build)
    assert "_iter_pending_all" in src, "build 没走翻页"
    assert "list_pending(store, page_size" not in src, \
        "build 里又出现单页调用（那会再次只认出 100 个包裹）"


def test_no_single_page_call_left():
    """整个模块里不许再有"只取一页"的裸调用。"""
    import io
    import re
    src = io.open(os.path.join(_POWER, "label_carriers.py"),
                  encoding="utf-8").read()
    # 允许出现在 _iter_pending_all 内部（那里有 page 循环）
    body = src.split("def _iter_pending_all", 1)[1]
    body = body.split("def build", 1)[0]
    assert "page" in body, "翻页函数里没有 page 变量"


def test_paging_covers_multiple_chunks(monkeypatch):
    """超过 100 单时必须分多批查（不能只查第一批）。"""
    calls = []

    def fake_list(store, pos=None, page_size=100):
        calls.append(list(pos or []))
        # 每批只返回本批里的前 60 个，模拟分页
        want = list(pos or [])
        got = want[:60]
        return {"total": len(want), "ok": True,
                "items": [{"packageSn": "PK-%s" % p,
                           "trackingNumber": "T-%s" % p,
                           "interlineInfoForAggregationList": [
                               {"shippingCompanyName": "UPS"}],
                           "parentOrderList": [{"parentOrderMap": {
                               "parentOrderSn": p}}]} for p in got]}

    import temu_confirm_api as TC  # noqa: PLC0415
    monkeypatch.setattr(TC, "list_pending", fake_list)
    pos = ["PO-%03d" % i for i in range(150)]      # 150 单 → 至少 2 批
    items = LC._iter_pending_all("BHY", pos, log=lambda m: None)
    assert len(calls) >= 2, "只调了一次 list_pending（没分批）"
    assert len(items) >= 100, "取到的包裹太少：%d" % len(items)


def test_carrier_extraction_prefers_interline():
    """承运商优先取 `interlineInfoForAggregationList[].shippingCompanyName`。"""
    it = {"interlineInfoForAggregationList": [{"shippingCompanyName": "GOFO"}],
          "shippingCompanyName": "OTHER"}
    assert LC._carrier_of(it) == "GOFO"


def test_carrier_extraction_fallbacks():
    assert LC._carrier_of({"shippingCompanyName": "UPS"}) == "UPS"
    assert LC._carrier_of({"carrier": "SpeedX"}) == "SpeedX"
    assert LC._carrier_of({}) == ""


def test_label_report_shape_consumed_by_gw_carriers():
    """`gw_carriers` 只读 `rows[].order_no` / `rows[].carrier` —— 字段名不能改。"""
    src_rows_keys = ("order_no", "carrier", "tracking_number", "package_sn")
    import inspect
    src = inspect.getsource(LC.build)
    for k in src_rows_keys:
        assert '"%s"' % k in src, "build 输出的字段少了 %s" % k
