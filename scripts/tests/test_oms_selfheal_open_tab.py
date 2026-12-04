# -*- coding: utf-8 -*-
"""OMS 自愈：窗口活着但没有 OMS 页时，直接 CDP 新开一张（2026-12-04 事故）。

事故
----
2026-12-04 七店 `hx_ship` 全灭，六店 423 单恒信货没进领星：

    [FATAL] 连不上 OMS 页面（紫鸟窗口里要开着 oms.xlwms.com 且已登录）

现场：`TK-Savonire-YJF` 窗口**一直开着**（端口在、进程活），但窗口里**没有
oms.xlwms.com 页** —— 只剩 `seller-us.tiktok.com/homepage`。

为什么原有三级自愈全部落空
--------------------------
① `autoOpenOms()` → `ziniao-cli store open` 对**已开**窗口回 `reused:true`，
   **不会开新页**（2026-11-25 注释就记过）；
② `reviveOmsWindow()` → 它只在「找到了 OMS 页但页卡死」时才动手；
   当前一页都没有 ⇒ `dead=[]` ⇒ 直接 return false；
③ 重试 N 次 → 仍然没页。

代价：BHY 卡 1374s、BEL 卡 1878s。

修复
----
新增「第 1.5 级」自愈 `openOmsTabInLiveWindow()`：
窗口活着但没有 OMS 页时，直接在该窗口的 CDP 端口 `PUT /json/new?<url>`
开一张（Chromium 新版 GET /json/new 会 405），**不关窗、不重启**
（关窗会杀掉用户自己开的标签页，见 `ziniao-tab-safety`）。

顺带修掉的一个真 bug
--------------------
`reviveOmsWindow()` 里原本写的是 `L.findCdpPorts()` / `L.connect()` / `L.evaluate()`，
而 `L`（`lingxing-oms-order-edit-api/scripts/lib.js`）只导出
`{U, sleep, attach, prepare, run, ...}` —— **没有**这三个函数。
⇒ 每次调用都抛 TypeError，被外层 try/catch 吞掉，第三级自愈**从来没生效过**
（日志显示"没有任何 CDP 端口"，是假象）。
正确写法是 `L.U.findCdpPorts()` / `L.U.connect()` / `L.U.evaluate()`。
"""
from __future__ import annotations

import os
import re

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.dirname(_HERE)
_GW = os.path.join(_SCRIPTS, "oms", "hx_ship_gw.js")


def _src() -> str:
    with open(_GW, encoding="utf-8") as f:
        return f.read()


def _fn_body(name: str) -> str:
    src = _src()
    m = re.search(r"async function %s\([\s\S]*?\n}\n" % re.escape(name), src)
    assert m, "找不到函数 %s" % name
    return m.group(0)


# ---------------------------------------------------------------- 新增自愈

def test_tab_opener_exists():
    """必须有 `openOmsTabInLiveWindow`（第 1.5 级自愈）。"""
    assert "async function openOmsTabInLiveWindow" in _src()


def test_tab_opener_uses_put():
    """Chromium 新版 `GET /json/new` 会 405，必须用 PUT。"""
    body = _fn_body("openOmsTabInLiveWindow")
    assert "'PUT'" in body or '"PUT"' in body, "没走 PUT → 新版 Chromium 开不了页"
    assert "/json/new?" in body


def test_tab_opener_skips_when_oms_page_present():
    """已经有 OMS 页时不该重复开（那是 reviveOmsWindow 的活）。"""
    body = _fn_body("openOmsTabInLiveWindow")
    assert "oms.xlwms.com" in body
    assert "continue" in body


def test_tab_opener_never_closes_window():
    """这个自愈**不许**关窗/重启 —— 关窗会杀掉用户自己的标签页。"""
    body = _fn_body("openOmsTabInLiveWindow")
    for bad in ("store', 'close'", 'store", "close"', "/json/close/"):
        assert bad not in body, "第 1.5 级自愈不许关窗/关页（发现：%s）" % bad


def test_tab_opener_is_wired_into_main():
    """必须真的接进 main() 的自愈链，且在 reviveOmsWindow 之前。"""
    src = _src()
    i_tab = src.find("await openOmsTabInLiveWindow()")
    i_rev = src.find("await reviveOmsWindow()")
    assert i_tab > 0, "openOmsTabInLiveWindow 没被调用"
    assert i_rev > 0
    assert i_tab < i_rev, "顺序错了：应当先试「开一张页」（轻），再试「重启窗口」（重）"


# ---------------------------------------------------------------- 修掉的旧 bug

def test_no_bare_L_helpers():
    """`L` 上没有 findCdpPorts/connect/evaluate —— 必须走 `L.U`。

    这条是 2026-12-04 查出来的真 bug：写成 `L.xxx()` 会抛 TypeError，
    被 try/catch 吞成空数组，日志显示"没有任何 CDP 端口"，
    第三级自愈因此**从来没生效过**。
    """
    src = _src()
    # 去掉注释行再检查，避免历史说明误报
    code = "\n".join(ln for ln in src.splitlines()
                     if not ln.lstrip().startswith("//") and not ln.lstrip().startswith("*"))
    for fn in ("findCdpPorts", "connect", "evaluate"):
        bad = re.findall(r"\bL\.%s\(" % fn, code)
        assert not bad, "还在用 L.%s() —— 应当 L.U.%s()" % (fn, fn)


def test_revive_uses_correct_helpers():
    """`reviveOmsWindow` 必须用 L.U.* 才能真的探活。"""
    body = _fn_body("reviveOmsWindow")
    assert "L.U.findCdpPorts" in body
    assert "L.U.connect" in body
    assert "L.U.evaluate" in body


def test_syntax_is_valid():
    """整个文件能被 node 解析（避免编辑时漏掉括号）。"""
    import subprocess
    import shutil
    node = shutil.which("node")
    if not node:
        pytest.skip("本机没有 node")
    r = subprocess.run([node, "--check", _GW], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[:600]
