# -*- coding: utf-8 -*-
"""箱唛别名：OMS 单号被误取消时，用 remark 里标注的真实查件单号（2026-12-16）。

实例：IB106261210RS 的 remark = 「以星（箱唛贴的是这个入库单IB106261209RX，
被不小心取消了）」—— 恒信 API 查 IB106261210RS 返回 status=0（没轨迹），
查 IB106261209RX 才拿到真实路由。页面主键仍是 OMS 单号，查询/外链用别名。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "goods" / "fetch_shipment_track.py"
spec = importlib.util.spec_from_file_location("fetch_shipment_track", SRC)
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)


def test_alias_from_remark():
    d = {"inboundOrderNo": "IB106261210RS",
         "remark": "以星（箱唛贴的是这个入库单IB106261209RX，被不小心取消了）"}
    assert F.track_no_of(d) == "IB106261209RX"


def test_no_alias_uses_inbound():
    d = {"inboundOrderNo": "IB106261210RT", "remark": "以星"}
    assert F.track_no_of(d) == "IB106261210RT"


def test_empty_remark():
    assert F.track_no_of({"inboundOrderNo": "IB106261209RX"}) == "IB106261209RX"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
