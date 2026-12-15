# -*- coding: utf-8 -*-
"""test_pw_api_date_window.py — 钉住帕沃尔查单的日期窗口不能写死。

2026-12-15 真机事故：
    `pw_api.DATE` / `pw_fix_by_fnsku.DATE` 被硬编码成 ("2026-11-01","2026-11-25")。
    查单接口按 start_date/end_date 过滤 ⇒ **11-25 之后的新单一律查不到**
    （页面实况 {"rows":0,"cb":1,"cnt":"0"}），于是当天 6 店
    `pw_update_orders` / `hwc_order` 全 rc=42，帕沃尔一单没下。
修法：默认窗口按**调用时刻**动态算（往前 90 天 ~ 明天）。
"""
from __future__ import annotations

import datetime as dt
import inspect
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for p in (_POWER, os.path.join(_POWER, "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)


def test_pw_api_date_range_is_dynamic():
    import pw_api as A
    today = dt.date(2026, 12, 15)
    s, e = A.date_range(today=today)
    assert s == "2026-09-16" and e == "2026-12-16", (s, e)


def test_pw_api_query_uses_dynamic_range_not_constant():
    import pw_api as A
    src = inspect.getsource(A.PWApi.query)
    assert "date_range()" in src, "query 必须按调用时刻算窗口，不能用写死的 DATE"
    assert "or _s" in src and "or _e" in src


def test_pw_api_date_constant_not_stale():
    """模块级 DATE 也不该还是 2026-11-25 —— 有旧调用方会直接读它。"""
    import pw_api as A
    _s, _e = A.DATE
    assert _e > "2026-11-25", "DATE 还是过期的：%s" % (A.DATE,)


def test_fix_by_fnsku_date_range_is_dynamic():
    import pw_fix_by_fnsku as FX
    today = dt.date(2026, 12, 15)
    s, e = FX.date_range(today=today)
    assert s == "2026-09-16" and e == "2026-12-16", (s, e)
    src = inspect.getsource(FX.query)
    assert "date_range()" in src
    assert "DATE[0]" not in src, "query 不能再读写死的 DATE"


def test_fix_by_fnsku_constant_not_stale():
    import pw_fix_by_fnsku as FX
    assert FX.DATE[1] > "2026-11-25", FX.DATE
