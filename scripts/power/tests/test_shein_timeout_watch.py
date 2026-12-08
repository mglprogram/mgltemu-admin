# -*- coding: utf-8 -*-
"""SHEIN「即将发货超时取消」清单（2026-12-04 用户令）。

用户口径
--------
「SHEIN 的 api 知道即将发货超时取消的功能吗」→ 知道；
落地方式：**只在发货链的 report 里多出一个「即将超时」sheet**，
不额外加定时任务。

平台事实（[官方 FAQ](https://open.sheincorp.com/documents/faq-detail/250)）
-----------------------------------------------------------------------
商家没在时限内处理订单，平台**自动取消**。`order-detail` 的 `timeOutList`：

    timeOutType=1    待处理超时（newGoodsStatus 1→2 没及时流转）
    timeOutType=2    待发货超时（performanceType=2 商家自发货）
    timeOutType=7    待发货超时（performanceType=1 SHEIN 揽收）
    timeOutType=100  全链路（没在时限内流到 5 已签收）

★ 两个实测坑（2026-12-04）
---------------------------
1. **`timeOutList` 经常是 `null`** —— 当天拉 20 单待处理，一个都没有。
   所以必须有兜底：`needDeliveryTime`（最晚发货，实测一直有值）
   → `requestDeliveryTime`。行里要标 `来源`，免得人工以为有两个口径。
2. **`order-list` 只返回 4 个字段**，拿超时必须 `order-detail` 批量（≤30 单/次）。
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
if _POWER not in sys.path:
    sys.path.insert(0, _POWER)

import shein_timeout_watch as W  # noqa: E402
import gen_shortage_fail_xlsx as G  # noqa: E402


# ---------------------------------------------------------------- 时间解析

@pytest.mark.parametrize("raw,want", [
    ("2026-12-08T05:10:05.000+0800", dt.datetime(2026, 12, 8, 5, 10, 5)),
    ("2026-12-08 05:10:05", dt.datetime(2026, 12, 8, 5, 10, 5)),
    ("2026-12-08T05:10:05.000Z", dt.datetime(2026, 12, 8, 5, 10, 5)),
    ("2026-12-08", dt.datetime(2026, 12, 8, 0, 0, 0)),
])
def test_parse_known_formats(raw, want):
    assert W._parse_dt(raw) == want


@pytest.mark.parametrize("raw", ["", None, "None", "null", "0", "不是时间", "-"])
def test_parse_rejects_garbage(raw):
    """解析不了必须返回 None —— **不猜**，宁可少一行也别给错的截止时间。"""
    assert W._parse_dt(raw) is None


# ---------------------------------------------------------------- 截止时间选取

def test_prefers_earliest_timeout_entry():
    """`timeOutList` 会同时给 1/2/100 三条，取**最早**那条。

    取错（比如取"签收期限"）会把 3 天后的期限当成发货期限，
    人工就会以为还早、结果被平台取消。
    """
    o = {"timeOutList": [
        {"timeOutTime": "2026-12-16T15:59:59.000+0800", "timeOutType": 100},
        {"timeOutTime": "2026-12-05T23:59:59.000+0800", "timeOutType": 1},
        {"timeOutTime": "2026-12-08T15:59:59.000+0800", "timeOutType": 2},
    ]}
    d, src, tt = W.pick_deadline(o)
    assert src == "timeOutList"
    assert tt == 1, "应当选中最早那条（type=1），不是签收期限"
    assert d.day == 5


def test_falls_back_to_need_delivery_time():
    """`timeOutList` 为 null 时用 `needDeliveryTime`（实测这是常态）。"""
    o = {"timeOutList": None, "needDeliveryTime": "2026-12-08T15:59:59.000+0800"}
    d, src, tt = W.pick_deadline(o)
    assert src == "最晚发货"
    assert tt is None
    assert d.day == 8


def test_falls_back_to_request_delivery_time():
    o = {"requestDeliveryTime": "2026-12-08T05:10:05.000+0800"}
    d, src, _ = W.pick_deadline(o)
    assert src == "要求发货"


def test_no_deadline_returns_none():
    assert W.pick_deadline({}) == (None, "", None)


# ---------------------------------------------------------------- 分级

def _row(no, deadline, status="待处理"):
    return {"参考单号": no, "平台SKU": "X-1", "件数": 1, "状态": status,
            "截止时间": deadline, "来源": "timeOutList", "timeOutType": 1}


def test_levels():
    """已超时 / 紧急(≤24h) / 提醒(24~72h) / 正常(>72h) / 未知。

    2026-12-08 阈值对齐平台「即将发货超时取消」：URGENT_H=24 / WARN_H=72。
    """
    now = dt.datetime(2026, 12, 4, 15, 0, 0)
    rows = [
        _row("EXPIRED", "2026-12-04 14:00:00"),   # -1h
        _row("URGENT", "2026-12-05 14:00:00"),    # +23h
        _row("WARN", "2026-12-06 14:00:00"),      # +47h（实测 26~50h 落这里）
        _row("OK", "2026-12-10 10:00:00"),        # +139h
        _row("UNKNOWN", ""),
    ]
    got = {r["参考单号"]: r["级别"] for r in W.classify(rows, now=now)}
    assert got["EXPIRED"] == "已超时"
    assert got["URGENT"] == "紧急"
    assert got["WARN"] == "提醒"
    assert got["OK"] == "正常"
    assert got["UNKNOWN"] == "未知"


def test_sorted_by_remaining_hours():
    """最危险的排最前；未知的排最后。"""
    now = dt.datetime(2026, 12, 4, 15, 0, 0)
    rows = [_row("OK", "2026-12-10 10:00:00"),
            _row("EXP", "2026-12-04 14:00:00"),
            _row("UNK", ""),
            _row("URG", "2026-12-04 18:00:00")]
    order = [r["参考单号"] for r in W.classify(rows, now=now)]
    assert order[:2] == ["EXP", "URG"]
    assert order[-1] == "UNK"


def test_expired_is_not_hidden():
    """已超时的**必须**列出来（平台可能已取消，人工要去核对）。

    藏掉会让人以为没事，其实单子已经没了。
    """
    now = dt.datetime(2026, 12, 4, 15, 0, 0)
    out = W.classify([_row("E", "2026-12-04 10:00:00")], now=now)
    assert out[0]["级别"] == "已超时"
    assert out[0]["剩余小时"] < 0


# ---------------------------------------------------------------- 接进 xlsx

def test_sheet_only_has_urgent_levels():
    """只有 已超时/紧急/提醒 进表 —— 「正常」的几千单是噪音。"""
    now = dt.datetime.now()
    rows = W.classify([
        _row("A", (now + dt.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")),
        _row("B", (now + dt.timedelta(hours=100)).strftime("%Y-%m-%d %H:%M:%S")),
    ], now=now)
    sheets = G.group_sheets([], {"groups": {}}, "BS", timeout_rows=rows)
    blk = sheets.get("BS 即将超时")
    assert blk is not None
    nos = [r["参考单号"] for r in blk["rows"]]
    assert "A" in nos and "B" not in nos, "正常档不该进表"


def test_no_sheet_when_nothing_urgent():
    """全都正常时**不出**这张 sheet（别给一张空表）。"""
    now = dt.datetime.now()
    rows = W.classify([_row("B", (now + dt.timedelta(hours=99))
                            .strftime("%Y-%m-%d %H:%M:%S"))], now=now)
    sheets = G.group_sheets([], {"groups": {}}, "BS", timeout_rows=rows)
    assert "BS 即将超时" not in sheets


def test_no_sheet_when_no_data():
    """抓不到数据时不出 sheet，也不许抛（报表不能因此挂掉）。"""
    sheets = G.group_sheets([], {"groups": {}}, "BS", timeout_rows=None)
    assert not any("即将超时" in k for k in sheets)


def test_only_shein_stores_attempt():
    """TEMU 店不抓（TEMU 是另一套取消机制）。"""
    assert G._fetch_timeouts("BHY", log=lambda *_: None) == []
    assert G._fetch_timeouts("BEL", log=lambda *_: None) == []


def test_subject_mapping():
    """主体推断：BS→TELALEO、BANGL→BAN，其余同名。"""
    # 用不联网的方式验证映射逻辑：把 fetch_timeouts 打桩
    import shein_timeout_watch as _W
    seen = {}
    orig = _W.fetch_timeouts

    def fake(store, subj, log=print, **_):
        seen[store] = subj
        return []

    _W.fetch_timeouts = fake
    try:
        G._fetch_timeouts("BS", log=lambda *_: None)
        G._fetch_timeouts("BANGL", log=lambda *_: None)
        G._fetch_timeouts("BD", log=lambda *_: None)
    finally:
        _W.fetch_timeouts = orig
    assert seen["BS"] == "TELALEO"
    assert seen["BANGL"] == "BAN"
    assert seen["BD"] == "BD"


# ---------------------------------------------------------------- 待揽收过滤（2026-12-08）

def test_excludes_pending_pickup_orders():
    """`orderStatus=7`（待揽收）的订单**不进**即将超时表。

    用户 2026-12-08 贴图定稿：「即将发货超时违规下，非待揽收状态的全是超时
    没有买面单的订单，才要统计」。判据是**订单状态**，不是面单字段。
    ⚠ 12-08 踩过坑：误用 `packageWaybillList` 过滤，把 45 单全排除了。
    """
    import shein_timeout_watch as _W

    def fake_post(base, path, kid, sec, payload):
        if path.endswith("order-list"):
            return {"code": "0", "info": {"orderList": [
                {"orderNo": "PENDING", "orderStatus": 2},
                {"orderNo": "PICKUP", "orderStatus": 7},
            ]}}
        # order-detail：一单待发货(status=2)、一单待揽收(status=7)，都有面单
        return {"code": "0", "info": [
            {"orderNo": "PENDING", "orderStatus": 2,
             "packageWaybillList": [{"waybillNo": "9234"}],
             "needDeliveryTime": "2026-12-09T15:59:59.000+0800",
             "orderGoodsInfoList": []},
            {"orderNo": "PICKUP", "orderStatus": 7,
             "packageWaybillList": [{"waybillNo": "9235"}],
             "needDeliveryTime": "2026-12-09T15:59:59.000+0800",
             "orderGoodsInfoList": []},
        ]}

    sc = _W._client()
    orig_post, orig_client, orig_cfg = sc.signed_post, _W._client, _W._cfg
    sc.signed_post = fake_post
    _W._client = lambda: sc
    _W._cfg = lambda: {"stores": {"BAN": {
        "openKeyId": "fake", "secretKey": "fake",
    }}}
    try:
        rows = _W.fetch_timeouts("BAN", "BAN")
    finally:
        sc.signed_post = orig_post
        _W._client = orig_client
        _W._cfg = orig_cfg

    nos = [r["参考单号"] for r in rows]
    assert "PENDING" in nos, "非待揽收的超时单必须进表"
    assert "PICKUP" not in nos, "待揽收(status=7)的订单必须排除"
