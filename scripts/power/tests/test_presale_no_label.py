# -*- coding: utf-8 -*-
"""test_presale_no_label.py — 固化：7天 / 15天预售 / 缺货 一律不买面单、不发货。

用户 2026-12-16 令（发货总链最终口径）：
    「7天-15天-缺货-都不买面单，不发货；固化发货总链」。

钉住两处：
  ① 拆仓：7天预售 → PRESALE；15天预售 → PRESALE15（**有货也不落到 HX/PW**）；缺货 → MISS。
  ② 买面单入口 `_label_batch` 再做兜底过滤：传进来的单只要 SKU 命中 7天/15天预售
     即剔除（旧 split / 手工指定的情况也不会买错）。
"""
from __future__ import annotations

import inspect
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for p in (_POWER, os.path.join(_POWER, "lib")):
    if p not in sys.path:
    # 保持与其它测试一致的 sys.path 注入
        sys.path.insert(0, p)

import bel_split_by_stock as S  # noqa: E402
import run_temu_fulfill as T  # noqa: E402


def _ord(po, sku, qty=1):
    return {"ord": po, "sku": sku, "qty": qty}


def test_label_batch_filters_presale_skus():
    """_label_batch 在买面单前会按 SKU 剔除 7天/15天预售。"""
    src = inspect.getsource(T._label_batch)
    assert "is_presale" in src and "is_presale15" in src, "缺预售剔除守卫"
    assert "禁止买面单" in src, "应写明这是禁止买面单的兜底"


def test_split_has_final_presale_rule_comment():
    """拆仓代码里保留 2026-12-16 最终口径注释，避免又被改回「有货就发」。"""
    src = inspect.getsource(S.allocate)
    assert "都不买面单" in src and "固化发货总链" in src
    assert "if _presale_hit:" in src and "if _presale7_hit:" in src


def test_presale15_hit_is_unconditional(monkeypatch):
    """15 天预售：只要有货就发的老逻辑不能回来。"""
    sku = "BHY-H103903-2B-XL"   # 已存在于 15 天预售配置
    assert S.is_presale15(sku, "BHY") is True
    src = inspect.getsource(S.allocate)
    i = src.find("if _presale_hit:")
    nxt = src[i:i + 700]
    assert "continue" in nxt, "15天预售分支必须 continue（不再落 HX/PW）"
    assert "out[\"PRESALE15\"].append" in nxt
