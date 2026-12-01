# -*- coding: utf-8 -*-
"""test_hx_ship_no_python_oms_heal.py — 不许在 Python 侧碰 OMS 窗口。

★★ 2026-12-01 排查出来的坑（差点白改）：

    现象：`hx_ship` 报 `[FATAL] 连不上 OMS 页面` 并白跑 30 分钟，
          四店（BS/BD/BAN/BE）全部卡住；而同一批单手动跑 70 秒全成功。

    错误修法（我先写又删掉的）：在 `run_temu_fulfill.step_hx_ship` 里
      `ziniao_store.open_store(...)` + 自己 `create_target('oms.xlwms.com')`。
      结果更糟：`hx_ship_gw.js` 的 `attach()` 判活规则是「页面上必须有
      `oms-token` 且能 eval 出 title」——我刚开的页还没登录完，被判死；
      它随即走 `reviveOmsWindow()` 做 **close → open 整窗重启**，
      把我开的页冲掉 ⇒ 双方互踢，永远连不上。

    正确修法：**什么都不做**。`hx_ship_gw.js` 自带 `autoOpenOms()`：
        ziniao-cli store open --id 27663658415319 \
          --url https://oms.xlwms.com/platform/order/list
      实测一次就救回来：
        [attach] 连不上 → 自动打开 OMS 店铺窗口（TK-Savonire-YJF）并重试
        [attach] 第 1 次重试连上了（port=59316）
        [gw_verify] 130/130 成功

    端到端复测（关窗后跑 step_hx_ship）：130 单全部进「处理中」，699 秒。
"""
from __future__ import annotations

import inspect
import io
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for _p in (_POWER, os.path.join(_POWER, "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import run_temu_fulfill as F  # noqa: E402


def _hx_ship_src() -> str:
    return inspect.getsource(F.step_hx_ship)


def _code_only(src: str) -> str:
    """去掉整行注释（说明注释里会提到 oms.xlwms.com，不能当证据）。"""
    return "\n".join(ln for ln in src.splitlines()
                     if not ln.strip().startswith("#"))


def test_no_open_store_inside_hx_ship():
    """`step_hx_ship` 里不许出现 open_store（与 JS 自愈互踢）。"""
    src = _code_only(_hx_ship_src())
    assert "open_store" not in src, (
        "step_hx_ship 里又加回了 open_store —— 会和 hx_ship_gw.js 的 "
        "autoOpenOms/reviveOmsWindow 互踢，永远连不上 OMS")


def test_no_manual_oms_target_creation():
    """也不许自己 create_target 开 oms.xlwms.com 页（同样被判死）。

    ⚠ 只看**代码行**：注释里专门写了这条坑，会提到地址。
    """
    src = _code_only(_hx_ship_src())
    assert "create_target" not in src, (
        "step_hx_ship 里自己开 OMS 页会被 attach 的 oms-token 判活规则判死")
    assert "oms.xlwms.com" not in src, (
        "Python 侧不许硬编码 OMS 地址去开页（开窗交给 JS）")


def test_comment_explains_why_not():
    """必须留一段说明，否则后人还会再加一次。"""
    src = _hx_ship_src()
    assert "autoOpenOms" in src, "没写清楚 JS 自带自愈"
    assert "不要在 Python 侧碰 OMS 窗口" in src or "不要在 Python 侧碰" in src, \
        "没写「不要在 Python 侧碰」的结论"


def test_js_side_still_has_auto_open():
    """反过来守：JS 那边的自愈不能被误删。"""
    js = os.path.join(_POWER, "..", "oms", "hx_ship_gw.js")
    js = os.path.abspath(js)
    if not os.path.exists(js):
        import pytest  # noqa: PLC0415
        pytest.skip("找不到 hx_ship_gw.js")
    src = io.open(js, encoding="utf-8", errors="replace").read()
    assert "autoOpenOms" in src, "JS 的 autoOpenOms 没了，关窗就跑不了"
    assert "store', 'open'" in src or 'store", "open"' in src or "store open" in src, \
        "autoOpenOms 里没有 store open 调用"


def test_carrier_build_happens_before_gw_call():
    """承运商表必须在调 run_hx_fulfill **之前**生成（gw_carriers 要读它）。"""
    src = _hx_ship_src()
    i_build = src.find("label_carriers")
    i_run = src.find("run_hx_fulfill")
    assert 0 < i_build < i_run, "承运商表没有在 run_hx_fulfill 之前生成"


# ---------------------------------------------------------------- pipeline 写进去了


_PIPE = os.path.join(_POWER, "data", "temu_fulfill_pipeline.json")


def _pipe_blob() -> str:
    import json as _json  # noqa: PLC0415
    d = _json.load(io.open(_PIPE, encoding="utf-8"))
    return " ".join("%s %s" % (k, d[k]) for k in d if k.startswith("_"))


def test_pipeline_records_carrier_paging():
    """承运商翻页那条事故必须留档（否则下次又只取一页）。"""
    blob = _pipe_blob()
    assert "承运商翻页" in blob, "pipeline 没记录承运商翻页口径"
    assert "total=264" in blob or "264" in blob, "没记下真实数据（total=264 只取 100）"
    assert "10 → 181" in blob or ("181" in blob and "10" in blob), \
        "没记下修复效果（10 → 181 个承运商）"


def test_pipeline_records_no_python_oms_heal():
    """「不许在 Python 侧碰 OMS 窗口」这条必须留档（我踩过，差点白改）。"""
    blob = _pipe_blob()
    assert "不许在Python侧碰OMS窗口" in blob or "不要在 Python 侧碰" in blob, \
        "没记「不要碰 OMS 窗口」的结论"
    assert "autoOpenOms" in blob, "没写清 JS 自带自愈"
    assert "互踢" in blob, "没写清两边会互踢"


def test_pipeline_records_which_stores_verified():
    """必须写清哪些店**实测**下发成功、哪些还没验（别把"能跑"说成"都跑过"）。"""
    blob = _pipe_blob()
    assert "BHY" in blob and "188" in blob, "没记 BHY 实测 188 成功"
    assert "BS" in blob and "130" in blob, "没记 BS 实测 130 成功"
    assert "尚未补跑" in blob or "无产物" in blob, \
        "没写清 BEL/BD/BAN/BE 还没验证（不许模糊成『都实现了』）"


def test_pipeline_version_is_v14_or_later():
    import json as _json  # noqa: PLC0415
    import re as _re  # noqa: PLC0415
    d = _json.load(io.open(_PIPE, encoding="utf-8"))
    m = _re.search(r"v(\d+)", str(d.get("_版本") or ""))
    assert m and int(m.group(1)) >= 14, "版本没升到 v14+：%r" % d.get("_版本")
