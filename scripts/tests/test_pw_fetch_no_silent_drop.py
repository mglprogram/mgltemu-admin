# -*- coding: utf-8 -*-
"""帕沃尔抓取失败必须炸出去，不能 return [],{} 静默写一份缺帕沃尔的快照（2026-12-22）。

11-20 / 12-21 两次事故：pw_rows() 内部 except 后 `return [], {}`，
上层 pw_rows 调用包了 try/except 本想拦，但异常早被吞掉 ⇒ 照常写盘，
快照只剩 LM739，帕沃尔整批消失，且 rc=0 不告警。
"""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "goods" / "fetch_shipment_track.py"
src = SRC.read_text(encoding="utf-8")


def test_pw_rows_does_not_swallow_fetch_error():
    """pw_rows 里帕沃尔模块加载/抓取失败必须 raise，不能 return [],{}。"""
    segment = src[src.index("def pw_rows"):src.index("def prune_rows")]
    assert "return [], {}" not in segment, "pw_rows 里还有静默吞异常的 return [],{}"
    assert "raise RuntimeError" in segment


def test_main_aborts_before_write():
    """main() 里 pw_rows 外包 try/except，异常时 return 7（非跳过码 5）且不写 JSON。"""
    i_catch = src.index("[FAIL] 帕沃尔头程抓取失败")
    i_write = src.index('payload["summary"]')
    assert i_catch < i_write
    assert "return 7" in src[i_catch - 300:i_catch + 900]


def test_syntax():
    ast.parse(src, filename=str(SRC))


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
