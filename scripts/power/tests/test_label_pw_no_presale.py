# -*- coding: utf-8 -*-
"""test_label_pw_no_presale.py — 钉住「买面单只认帕沃尔真实发货仓」。

2026-12-16 真机事故（用户令：`H103903-2B-M` 明摆着没货）：
    · 拆仓把 `H103903-2B-M` 8 单判进 `PRESALE`（恒信可用 0，正确，不发）；
    · 但 `step_label_pw` 的筛选是**黑名单**（只排除 PW/HX/MISS）⇒
      `ctx["files"]` 里的 `PRESALE`（还有 `PRESALE15` / `HOLD_SKU`）全被当成
      「一个帕沃尔仓」去买 TEMU 面单；
    · 产物实证：`label_pw.out.by_warehouse = {"PRESALE": 11, 加州3仓: 21, kansas仓: 2}`
      + `buylabel_api_pw_PRESALE.json`（apply=true，11 单真花钱出号）。
修法：改**白名单** —— 只买 `PW_SHIP_WH` 里的仓（加州3仓 / kansas仓）。
"""
from __future__ import annotations

import inspect
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
_SCRIPTS = os.path.dirname(_POWER)
for p in (_POWER, os.path.join(_POWER, "lib"), _SCRIPTS):
    if p not in sys.path:
        sys.path.insert(0, p)


def _norm(x: str) -> str:
    s = str(x or "").replace(" ", "")
    if "kansas" in s.lower():
        return "kansas仓"
    if "加州" in s and ("三" in s or "3" in s):
        return "加州3仓"
    return s


def _runners_of(files: dict) -> list:
    """复刻 step_label_pw 的白名单筛选（纯逻辑，不碰网络）。"""
    wh = {"加州3仓", "kansas仓"}
    return [k for k in files if _norm(k) in wh]


def test_presale_never_runs_through_pw_label():
    """PRESALE / PRESALE15 / HOLD_SKU 绝不能被当帕沃尔仓买面单。"""
    files = {"PW": "a", "HX": "b", "MISS": "c", "PRESALE": "d",
             "PRESALE15": "e", "HOLD_SKU": "f", "加州3仓": "g", "kansas仓": "h"}
    got = _runners_of(files)
    assert "PRESALE" not in got and "PRESALE15" not in got and "HOLD_SKU" not in got
    assert sorted(got) == ["kansas仓", "加州3仓"]


def test_label_pw_uses_whitelist_not_blacklist():
    """源码必须是白名单（按发货仓），不能再出现 `k not in ("PW","HX","MISS")` 黑名单。"""
    import run_temu_fulfill as T
    src = inspect.getsource(T.step_label_pw)
    assert 'k not in ("PW", "HX", "MISS")' not in src, "又回到黑名单了 → PRESALE 会漏买面单"
    assert "PW_SHIP_WH" in src, "没按帕沃尔真实发货仓做白名单"
    assert "_pw_wh_norm" in src or "_norm_wh" in src


def test_label_hx_only_reads_hx_group():
    """恒信那份只从 HX 组取单（不受本次修复影响，钉住）。"""
    import run_temu_fulfill as T
    src = inspect.getsource(T.step_label_hx)
    assert 'ctx["files"].get("HX")' in src or "ctx['files'].get('HX')" in src
