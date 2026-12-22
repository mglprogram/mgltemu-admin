# -*- coding: utf-8 -*-
"""快照完整性守卫单测（2026-12-22）。

钉死三条：
  ① 账号从有到无要告警（11-20/12-21 事故的形状：帕沃尔 300→0）
  ② 正常 prune 导致的行数小波动不告警（避免天天狼来了）
  ③ 首次抓取（无旧快照）不告警
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "goods" / "snapshot_guard.py"
spec = importlib.util.spec_from_file_location("snapshot_guard", SRC)
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)


def doc(accounts: dict[str, int]) -> dict:
    rows = []
    for acc, n in accounts.items():
        rows.extend({"account": acc} for _ in range(n))
    return {"rows": rows}


def test_account_disappears_alerts():
    old = doc({"LM739": 160, "14450": 130})
    new = doc({"LM739": 160})
    alerts = G.check(old, new)
    assert alerts and any("14450" in a for a in alerts)


def test_normal_prune_does_not_alert():
    old = doc({"LM739": 160, "14450": 130})
    new = doc({"LM739": 155, "14450": 125})     # prune 删了几票
    assert G.check(old, new) == []


def test_halved_rows_alerts():
    old = doc({"LM739": 200, "14450": 100})
    new = doc({"LM739": 100, "14450": 20})      # 总数 300→120
    alerts = G.check(old, new)
    assert alerts and any("骤降" in a for a in alerts)


def test_first_run_no_baseline():
    assert G.check(None, doc({"LM739": 160})) == []


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
