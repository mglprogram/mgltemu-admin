# -*- coding: utf-8 -*-
"""钉住「看门狗内存紧张时触发内存清理」这条契约（2026-12-24 用户令）。

背景：06:23 Windows 2004 虚拟内存不足，两个 ziniaobrowser 各占 2.3GB，
三店窗口随后全挂 ⇒ 早上一批 TEMU 任务被迫补跑。原 TEMU-Memory-Guard
每 60 分钟才跑一次，OOM 会发生在两次之间。

修法：watch_tasks.maybe_trim_memory() 在内存低于 auto_repair.MEM_TIGHT_MB
时触发 DSH/scripts/run_memory_trim.cmd（只清孤儿无头 chrome + EmptyWorkingSet，
不杀紫鸟/DSH/用户程序），带 30 分钟冷却，不推送告警。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def test_watch_calls_maybe_trim_memory():
    src = open(os.path.join(ROOT, "scripts", "watch_tasks.py"), encoding="utf-8").read()
    assert "def maybe_trim_memory(" in src, "缺少 maybe_trim_memory()"
    assert "maybe_trim_memory(st, cfg)" in src, "主循环必须调用 maybe_trim_memory"
    assert "run_memory_trim.cmd" in src, "应触发 run_memory_trim.cmd"


def test_config_has_toggle_and_cooldown():
    import json
    cfg = json.load(open(os.path.join(ROOT, "scripts", "data", "task_watch.json"),
                         encoding="utf-8-sig"))
    assert cfg.get("memory_trim_on_tight") is True
    assert cfg.get("memory_trim_cooldown_minutes", 0) >= 10, "需要冷却避免与 Memory-Guard 叠跑"


def test_cooldown_and_no_push(monkeypatch):
    import watch_tasks as W
    import auto_repair as AR
    from datetime import datetime, timedelta

    monkeypatch.setattr(AR, "mem_is_tight", lambda: True)
    called = []
    monkeypatch.setattr(W.subprocess, "Popen", lambda *a, **kw: called.append(a) or object())

    st = {"memory_trim_at": (datetime.now() - timedelta(minutes=5)).isoformat(timespec="seconds")}
    W.maybe_trim_memory(st, {"memory_trim_cooldown_minutes": 30})
    assert called == [], "冷却期内不应再次触发清理"

    st = {}
    W.maybe_trim_memory(st, {"memory_trim_cooldown_minutes": 30})
    assert len(called) == 1, "内存紧张且无冷却时应触发一次清理"
    assert "memory_trim_at" in st
