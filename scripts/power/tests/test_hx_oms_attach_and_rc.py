# -*- coding: utf-8 -*-
"""test_hx_oms_attach_and_rc.py — 钉住领星 OMS 两天没下单的两个根因（2026-12-21）。

真机：12-20 / 12-21 六店领星连续两天一单没下，根因两处：
  ① `hx_ship_gw.js` 的 attach / openOmsTabInLiveWindow / reviveOmsWindow 全都只调
     `L.U.findCdpPorts()` 现场扫描；窗口冷启/重启瞬间扫不到 ⇒ “没有任何 CDP 端口” FATAL。
     12-21 第一版误用 `TEMU_CDP_PORT`（那是当前店铺窗口端口，不是 OMS 窗口）；
     12-23 修正为按窗口名 `TK-Savonire-YJF` 现场探测 OMS 真实端口。
  ② `run_hx_fulfill.py` 主循环吞掉步骤异常（gw_verify attach 失败 → steps.fail），
     但 `res` 为空时 `bad=0` ⇒ 返回 rc=0；上游看到 rc=0 却没产出 json，
     报「没产出结果 json」——真正原因（attach 失败）被 rc=0 掩盖。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
_SCRIPTS = os.path.dirname(_POWER)
for p in (_POWER, os.path.join(_POWER, "lib"), _SCRIPTS):
    if p not in sys.path:
        sys.path.insert(0, p)


def test_gateway_probes_oms_window_port():
    """hx_ship_gw.js 必须在 attach 失败时按窗口名探测 OMS 真实端口（不是 TEMU_CDP_PORT）。"""
    p = os.path.join(_SCRIPTS, "oms", "hx_ship_gw.js")
    src = open(p, encoding="utf-8").read()
    assert "attachPinned" in src, "缺 OMS 端口直连兜底"
    assert "TK-Savonire-YJF" in src, "缺按窗口名探测 OMS 端口"
    assert "ziniao_store" in src
    assert "let att = await L.attach();" in src
    # 必须在 L.attach 之后、三级自愈之前调用
    i_scan = src.find("let att = await L.attach();")
    i_pin = src.find("if (!att) att = await attachPinned();")
    assert i_scan > 0 and i_pin > i_scan
    # attachPinned 内必须校验 oms 页 + oms-token（不能乱连）
    seg = src[src.find("async function attachPinned"):src.find("async function openOmsTabInLiveWindow")]
    assert "oms.xlwms.com" in seg and "oms-token" in seg


def test_failed_steps_without_result_return_nonzero():
    """run_hx_fulfill 主循环：有失败步骤且没有结果汇总时不能返回 0。"""
    import inspect
    import run_hx_fulfill as H
    src = inspect.getsource(H.main)
    assert "_failed_steps" in src, "缺失败步骤检测"
    assert "return 0 if bad == 0 else 42" in src
    # 失败步骤检测必须放在最终 return 之前
    i_failed = src.find("_failed_steps")
    i_ret = src.rfind("return 0 if bad == 0 else 42")
    assert 0 < i_failed < i_ret
