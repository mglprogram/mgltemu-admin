# -*- coding: utf-8 -*-
"""钉住「紫鸟窗口在但没有 CDP 端口 → 自动重挂载（ziniao-cli store open）」这条自愈契约。

事故（2026-12-15 14:00 TEMU-Today-Sales rc=1）：
    三店（BHY/BEL/KLS）窗口进程都在，但探不到 CDP 端口
    （日志：「跳过补页（窗口还在但端口未就绪）」「未探测到窗口 TM-… 的 CDP 端口」）。
    根因：紫鸟是用户手动点 UI 开的，那次开窗不带 `--remote-debugging-port` ⇒
    所有依赖 CDP 的 TEMU 任务同时全挂（Today-Sales 三分支 rc=2 → 整轮 rc=1）。
    旧逻辑 `probe_port_by_window` 探不到就 return 0 / return 2，没人再救回来。

修法（2026-12-15）：`probe_port_by_window(window, heal=True)` 内置自愈：
    端口 0 且**窗口进程还在** → `ziniao-cli store open --id <storeId>` 重新挂载一次 →
    每 2s 重探端口（最多 40s），同一窗口 90s 防抖（`_REMOUNT_AT`）。
    实测重开恢复：BEL 50706 / BHY 55906 / KLS 53027。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for _p in (os.path.join(_POWER, "lib"), _POWER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

import ziniao_store as zs  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_state():
    zs._REMOUNT_AT.clear()
    yield
    zs._REMOUNT_AT.clear()


def test_heals_when_window_running_but_port_zero(monkeypatch):
    """端口 0 + 窗口进程在 → 应调用 open_store（ziniao-cli store open）并重探到端口。"""
    calls = {"open": [], "port": 0}

    def fake_probe_raw(window_name):
        return calls["port"]

    def fake_open(store_id):
        calls["open"].append(store_id)
        calls["port"] = 55555          # 重挂载后端口出现
        return True

    monkeypatch.setattr(zs, "_probe_port_raw", fake_probe_raw)
    monkeypatch.setattr(zs, "_window_running_raw", lambda w: True)
    monkeypatch.setattr(zs, "_store_id_by_window", lambda w: "27677489075954")
    monkeypatch.setattr(zs, "open_store", fake_open)
    monkeypatch.setattr(zs.time, "sleep", lambda s: None)

    port = zs.probe_port_by_window("TM-BEL-MGL")
    assert port == 55555, "自动重挂载后应返回恢复的端口"
    assert calls["open"] == ["27677489075954"], "应调用 open_store(storeId) 重新挂载"


def test_no_heal_when_window_not_running(monkeypatch):
    """窗口进程不在 → 不自动重挂载（那是 open 另一条路，不该在这里乱开窗）。"""
    called = []
    monkeypatch.setattr(zs, "_probe_port_raw", lambda w: 0)
    monkeypatch.setattr(zs, "_window_running_raw", lambda w: False)
    monkeypatch.setattr(zs, "open_store", lambda sid: called.append(sid) or True)
    monkeypatch.setattr(zs.time, "sleep", lambda s: None)

    assert zs.probe_port_by_window("TM-BEL-MGL") == 0
    assert called == [], "窗口进程不在时不该自动 open_store"


def test_cooldown_prevents_remount_loop(monkeypatch):
    """同一窗口 90s 内最多自动重挂载一次（防抖），避免高频调用反复开窗。"""
    called = []
    monkeypatch.setattr(zs, "_probe_port_raw", lambda w: 0)
    monkeypatch.setattr(zs, "_window_running_raw", lambda w: True)
    monkeypatch.setattr(zs, "_store_id_by_window", lambda w: "27677489075954")
    monkeypatch.setattr(zs, "open_store", lambda sid: called.append(sid) or True)
    monkeypatch.setattr(zs.time, "sleep", lambda s: None)

    zs.probe_port_by_window("TM-BEL-MGL")     # 第一次：触发重挂载
    zs.probe_port_by_window("TM-BEL-MGL")     # 第二次：冷却中，不再触发
    assert len(called) == 1, "冷却期内不应重复 open_store"


def test_heal_false_is_pure_probe(monkeypatch):
    """heal=False 只纯探测，不触发重挂载。"""
    called = []
    monkeypatch.setattr(zs, "_probe_port_raw", lambda w: 0)
    monkeypatch.setattr(zs, "_window_running_raw", lambda w: True)
    monkeypatch.setattr(zs, "open_store", lambda sid: called.append(sid) or True)

    assert zs.probe_port_by_window("TM-BEL-MGL", heal=False) == 0
    assert called == []
