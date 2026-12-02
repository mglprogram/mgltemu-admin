# -*- coding: utf-8 -*-
"""发货总链的库存刷新必须走 temu-stock-track-panel skill（2026-12-02 用户令）。

背景
----
`step_refresh_stock` 原来是**自己拼三条命令**再单独发布：

    fetch_pw_stock.py → fetch_linxing_stock.py → fetch_stock_track.py
    → _publish_panel()

而 skill `temu-stock-track-panel` 里已经有同一条编排（`run_stock_track_panel.py`），
还比这份副本多做了几件事：发布前体检（发布锁 + 可用内存 <1.5GB 时 `pnpm build` 会崩）、
`--skip-pw` / `--skip-linxing` / `--ledger-daily` 三个开关、每步 rc 与行数回显。

两份编排并存 = 必然漂移：skill 改了，发货链那份不知道。
用户 2026-12-02 明确要求「发货总链中更新库存面板改用这个 skill」。
⇒ 这里锁死三件事：
  ① 只调 skill 的单一入口，不再逐个调底层脚本；
  ② 默认带 `--no-publish`（五店并发时五个 build/deploy 会互相覆盖，发布交给 `_publish_panel`）；
  ③ 降级/跳过必须翻译成 skill 的 `--skip-pw`，语义不变。
"""
from __future__ import annotations

import os
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.join(os.path.dirname(_HERE), "power")
if _POWER not in sys.path:
    sys.path.insert(0, _POWER)

_SRC = os.path.join(_POWER, "run_temu_fulfill.py")


def _src() -> str:
    with open(_SRC, encoding="utf-8") as f:
        return f.read()


def _fn_body(name: str) -> str:
    src = _src()
    m = re.search(r"^def %s\(.*?(?=^def )" % re.escape(name), src, re.S | re.M)
    assert m, "找不到函数 %s" % name
    return m.group(0)


def test_uses_skill_entrypoint():
    """必须调 run_stock_track_panel.py（skill 的一条命令）。"""
    body = _fn_body("step_refresh_stock")
    assert "run_stock_track_panel.py" in body, \
        "没走 temu-stock-track-panel skill 的入口"


def test_does_not_call_low_level_scripts_anymore():
    """不再逐个调底层抓取脚本 —— 那是 skill 内部的事，重复调用会双重抓数。"""
    body = _fn_body("step_refresh_stock")
    for legacy in ("fetch_pw_stock.py", "fetch_linxing_stock.py", "fetch_stock_track.py"):
        assert legacy not in body, \
            "又在手拼底层脚本 %s（应交给 skill）" % legacy


def test_passes_no_publish_by_default():
    """默认必须带 --no-publish。

    五店并发时每店都会进这一步；若每个都 `pnpm build + wrangler deploy`，
    五个部署互相覆盖（实测过）。发布统一由 `_publish_panel` 决定。
    """
    body = _fn_body("step_refresh_stock")
    assert '"--no-publish"' in body, "--no-publish 丢了：五店会同时发布互相覆盖"
    # 它必须出现在统一拼参数的地方，而不是某个分支里
    assert re.search(r"args\s*=\s*\[panel,\s*\"--no-publish\"\]", body), \
        "--no-publish 应当是 base 参数，不要只在某个分支里加"


def test_skip_pw_maps_to_skill_flag():
    """降级/跳过帕沃尔时必须翻译成 skill 的 `--skip-pw`（不是本函数自己少跑一步）。"""
    body = _fn_body("step_refresh_stock")
    assert '"--skip-pw"' in body, "没有把跳过条件翻译成 --skip-pw"
    assert "TEMU_SKIP_PW_STOCK" in body, "丢了 TEMU_SKIP_PW_STOCK 环境开关"
    assert "TEMU_STRICT_STOCK" in body, "丢了 TEMU_STRICT_STOCK 严格模式开关"


def test_publish_still_goes_through_publish_panel():
    """发布仍然交给 `_publish_panel`（它有跨店「今天已发布过」判据）。"""
    body = _fn_body("step_refresh_stock")
    assert "_publish_panel(" in body, "发布没走 _publish_panel"


def test_panel_entry_actually_exists():
    """skill 入口文件必须真实存在（路径别写错成别的目录）。"""
    ws = os.path.dirname(os.path.dirname(_POWER))   # D:\AI-workplace\TEMU
    p = os.path.join(ws, "scripts", "goods", "run_stock_track_panel.py")
    assert os.path.exists(p), "skill 入口不存在：%s" % p


def test_failure_is_structural():
    """三份数据一份都没落成时，必须抛错停链（拆仓没有输入）。

    注意：**只有帕沃尔一个源**失败已被降级吸收，不算结构性失败；
    这里锁的是「skill 整体 rc!=0 且降级重跑也失败」这条路径。
    """
    body = _fn_body("step_refresh_stock")
    assert "raise RuntimeError(" in body, "不再抛错 → 拆仓会拿空/旧数据假装跑完"
    assert "库存面板刷新失败" in body
