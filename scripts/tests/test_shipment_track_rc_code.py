# -*- coding: utf-8 -*-
"""帕沃尔抓取失败必须用独立退出码 7，不能撞全局跳过码 5（2026-12-23）。

事故：用户手机收到「货件跟踪运行失败，结果码 5，原因 urllib.error.URLError
10061，自动修复：rc=5 是锁被占（按设计跳过）→ 延迟 15 分钟补跑」——
自相矛盾。根因是 11-20 加防呆时随手 `return 5`，而全局 5/6 已被
auto_repair.SKIP_CODES / 面板 RC_MAP / 注册表 ok_results 三方约定为
「紫鸟窗口锁/发布锁被占，按设计跳过」。真失败被伪装成跳过，告警文案还
把上一轮残留的 URLError 当成原因。
"""
from __future__ import annotations

import ast
import importlib.util
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "scripts" / "goods" / "fetch_shipment_track.py"
src = SRC.read_text(encoding="utf-8")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_pw_failure_uses_code_7_not_5():
    i = src.index("[FAIL] 帕沃尔头程抓取失败")
    j = src.index("if pw:", i)
    block = src[i:j]
    assert "return 7" in block
    assert "return 5" not in block


def test_failure_line_has_fail_marker():
    """log_cause._STRONG 优先抓 [FAIL]，避免告警把原因说成上一轮的 URLError。"""
    i = src.index("[FAIL] 帕沃尔头程抓取失败")
    j = src.index("if pw:", i)
    assert "[FAIL]" in src[i:j]


def test_rc7_is_not_global_skip_code():
    AR = _load("auto_repair", ROOT / "scripts" / "auto_repair.py")
    assert 5 in AR.SKIP_CODES and 6 in AR.SKIP_CODES
    assert 7 not in AR.SKIP_CODES

    cfg = {"自动重试": True}
    entry = {"自动重试": True}
    st = {"autorepair_done": {}, "by_day": {}, "attempts": {}}
    now = datetime(2026, 12, 23, 12, 27)
    ok5, why5 = AR.decide("TEMU-Shipment-Track-Daily", 5, cfg, entry, st, now,
                          minutes_to_next=1430, last_run_key="k")
    ok7, why7 = AR.decide("TEMU-Shipment-Track-Daily", 7, cfg, entry, st, now,
                          minutes_to_next=1430, last_run_key="k")
    assert ok5 and "锁被占" in why5 and "延迟" in why5
    assert ok7 and "锁被占" not in why7


def test_syntax():
    ast.parse(src, filename=str(SRC))


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
