# -*- coding: utf-8 -*-
"""钉住「KLS 回读 0 行 rc=4」的本质修复（2026-12-18 18:00 事故）。

现象：TEMU-Presale-Panel-Sync 18:00 rc=1 告警，KLS 回读 0 行连续两天（12-17/12-18）。
日志：
  $ 回读 KLS → mallid=634418220317839 anti=776 → 20/99 …0 行 → !! 0 行，不覆盖 → rc=4

本质（两层）：
  ① 页面 cookie 的 mallid 偶尔不是这家店（KLS 预期 634418220469472；
     12-18 那刻页面变成 634418220317839）。
  ② `api_switch_mode.load_headers(mallid)` 找不到该 mallid 的 header 文件时
     **回退通用 `edit_headers.json`** —— 那份实际是 BHY 的（mallid=634418228526171）。
     拿错店签名发请求 → 403 {"error_code":400020037,"error_msg":"No Permission to Access"}
     → fetch_one 静默跳过 → 0 行 → rc=4（静默白跑）。
  实测：用旧 KLS header（mallid=634418220469472）→ 200，items=2。

修法：
  · load_headers：传了 mallid 但该店 header 文件缺失 → 返回无签名头（不再借别店 header）；
  · fetch_live_oneshot：页面 mallid ≠ 该店预期 mallid 时，改用预期 mallid（映射表）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GOODS = os.path.join(ROOT, "scripts", "goods")
sys.path.insert(0, GOODS)
sys.path.insert(0, os.path.join(ROOT, "scripts", "power", "lib"))


def test_load_headers_does_not_borrow_other_store_header():
    import api_switch_mode as api  # noqa: PLC0415
    h = api.load_headers("999999999999999")       # 不存在的 mallid
    assert "Anti-Content" not in h, (
        "该 mallid 无 header 时不得回退通用 edit_headers.json（那是 BHY 的签名 → 403）")
    assert h.get("content-type") == "application/json"


def test_load_headers_known_mallid_still_works():
    import api_switch_mode as api  # noqa: PLC0415
    h = api.load_headers("634418220469472")       # KLS 真实 mallid
    assert h.get("Anti-Content"), "已知店的 header 应正常返回"
    assert h.get("mallid") == "634418220469472"


def test_fetch_live_oneshot_validates_mallid_against_map():
    src = open(os.path.join(GOODS, "fetch_live_oneshot.py"), encoding="utf-8").read()
    assert "ziniao_power_map.json" in src, "fetch_live_oneshot 必须按映射表校验 mallid"
    assert "页面 mallid" in src or "warn" in src, "mallid 不一致时要显式日志"
