# -*- coding: utf-8 -*-
"""V3.4 零销量尺码基础库存 —— 纯计算 / 边界 / 台账缺失标记回归。"""
from __future__ import annotations

import random
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "goods"))
sys.path.insert(0, str(ROOT / "scripts"))

import shein_pool as pool          # noqa: E402
import shein_stock_sync as sync    # noqa: E402


def _rows(**kw):
    out = {}
    for st, val in kw.items():
        out[st] = val
    return out


def _targets(res):
    return {s: r["target"] for s, r in res["rows"].items()}


# ---------------------------------------------------------------- budget/税
def test_budget_decimal_and_ceil():
    b = pool.v34_budget(180, 60, 0)
    assert (b["R"], b["E"], b["B"]) == (60, 120, 60)
    b = pool.v34_budget(50, 20, 0)
    assert (b["R"], b["E"], b["B"]) == (20, 30, 15)
    b = pool.v34_budget(60, 60, 0)       # D=1 -> B=0
    assert (b["R"], b["E"], b["B"]) == (60, 0, 0)
    b = pool.v34_budget(63, 62.1, 0)     # ceil(62.1)=63, E=0
    assert (b["R"], b["E"], b["B"]) == (63, 0, 0)
    b = pool.v34_budget(65, 62.1, 0)     # E=2 -> floor(1.0)=1
    assert (b["R"], b["E"], b["B"]) == (63, 2, 1)
    b = pool.v34_budget(20, 10, 15)      # U> P-R -> E=0
    assert (b["R"], b["E"], b["B"]) == (10, 0, 0)
    with pytest.raises(ValueError):
        pool.v34_budget(None, 10, 0)
    with pytest.raises(ValueError):
        pool.v34_budget(10, 0, 0)


def test_foundation_boundaries_exact():
    assert pool.v34_foundation(Decimal("1")) == 0
    assert pool.v34_foundation(Decimal("1.0001")) == 1
    assert pool.v34_foundation(Decimal("1.5")) == 1
    assert pool.v34_foundation(Decimal("1.5001")) == 3
    assert pool.v34_foundation(Decimal("2")) == 3
    assert pool.v34_foundation(Decimal("2.0001")) == 5
    assert pool.v34_foundation(Decimal("3")) == 5
    with pytest.raises(ValueError):
        pool.v34_foundation(Decimal("0.9999"))


# ---------------------------------------------------------------- example A
def test_example_A_zero_skc_basic_stock():
    """BD 整 SKC 零销量；其余店正销量已分件数按表，BD 得剩余基础库存。"""
    cases = [
        ("s", 50, 20, 15, 10, 5),    # P,G,B,正销量已分,BD目标
        ("m", 100, 50, 25, 22, 3),
        ("l", 60, 40, 10, 9, 1),
        ("xl", 30, 25, 2, 2, 0),
    ]
    for sz, P, G, B, pos_total, want_bd in cases:
        rows = {
            "BD": dict(now=0, own=100, d=0, skc_status="skc_zero"),
            "BAN": dict(now=pos_total, own=100, d=Decimal(pos_total)),
        }
        r = pool.allocate_v34_key(("demo", "seta", sz), rows, P, G, 0)
        assert r["mode"] == "store_demand"
        assert r["B"] == B
        assert r["positive_total"] == pos_total
        # BAN 拿走正销量已分；剩余 L 给确认零销量的店，但 BD 不超过 F/own
        assert r["rows"]["BAN"]["target"] == pos_total
        assert r["rows"]["BD"]["target"] == want_bd
        assert sum(_targets(r).values()) <= B
    # XXL P=0：硬清零，零销量基础库存不能补
    r = pool.allocate_v34_key(("demo", "seta", "xxl"), {"BD": dict(now=2, own=10, d=0)}, 0, 10, 0)
    assert r["mode"] == "stockout"
    assert r["rows"]["BD"]["target"] == 0
    assert r["rows"]["BD"]["action"] == "清零"


# ---------------------------------------------------------------- example B
def test_example_B_size_zero_variants_and_own_cap():
    """BS 只有 M 零销量；D=2.5 B=30，第一轮 15/8，剩 7，BS 目标 min(5,own)=5。"""
    for now_bs, own_bs, want_bs, want_act in [
        (0, 100, 5, "补货"),
        (2, 100, 5, "补货"),
        (5, 100, 5, "不动"),
        (8, 100, 5, "降量"),
        (0, 2, 2, "补货"),
    ]:
        rows = {
            "BD": dict(now=15, own=100, d=15),
            "BAN": dict(now=8, own=100, d=8),
            "BS": dict(now=now_bs, own=own_bs, d=0, skc_status="size_zero"),
        }
        r = pool.allocate_v34_key(("demo", "setb", "m"), rows, 100, 40, 0)
        assert r["mode"] == "store_demand"
        assert r["B"] == 30
        assert r["positive_total"] == 23
        assert r["L"] == 7
        assert r["F"] == 5
        assert r["rows"]["BD"]["target"] == 15
        assert r["rows"]["BAN"]["target"] == 8
        assert r["rows"]["BS"]["target"] == want_bs
        assert r["rows"]["BS"]["action"] == want_act
        assert sum(_targets(r).values()) == 23 + want_bs
        assert r["rows"]["BS"]["target"] <= r["rows"]["BS"]["own"]


def test_example_B_blank_daily_degrades_trim_only():
    rows = {
        "BD": dict(now=15, own=100, d=15),
        "BAN": dict(now=8, own=100, d=8),
        "BS": dict(now=2, own=100, d=None, d_error="blank"),
    }
    r = pool.allocate_v34_key(("demo", "setb", "m"), rows, 100, 40, 0)
    assert r["mode"] == "trim_only"
    assert r["reason"].startswith("d_invalid:BS")
    # 只减不补，绝不新增
    for s in ("BD", "BAN", "BS"):
        assert r["rows"][s]["target"] <= r["rows"][s]["now"]
        assert r["rows"][s]["target"] <= r["rows"][s]["own"]
    assert sum(_targets(r).values()) <= r["B"]


# ---------------------------------------------------------------- example C
def test_example_C_two_zero_stores_layer_order():
    base = {
        "BAN": dict(now=2, own=100, d=0),
        "BS": dict(now=0, own=100, d=0),
    }
    rows = dict(base, BD=dict(now=0, own=100, d=12))
    r = pool.allocate_v34_key(("demo", "setc", "m"), rows, 50, 20, 0)
    assert _targets(r) == {"BD": 12, "BAN": 2, "BS": 1}
    rows = dict(base, BD=dict(now=0, own=100, d=14))
    r = pool.allocate_v34_key(("demo", "setc", "m"), rows, 50, 20, 0)
    assert _targets(r) == {"BD": 14, "BAN": 1, "BS": 0}
    rows = dict(base, BD=dict(now=0, own=100, d=15))
    r = pool.allocate_v34_key(("demo", "setc", "m"), rows, 50, 20, 0)
    assert _targets(r) == {"BD": 15, "BAN": 0, "BS": 0}


# ---------------------------------------------------------------- boundaries
@pytest.mark.parametrize("P,G,want_mode,want_B", [
    (9999, 10000, "out_of_range", None),        # D=0.9999
    (10000, 10000, "store_demand", 0),          # D=1 -> B=0
    (10001, 10000, "store_demand", None),       # D=1.0001
    (15000, 10000, "store_demand", None),       # D=1.5
    (15001, 10000, "store_demand", None),       # D=1.5001
    (20000, 10000, "store_demand", None),       # D=2
    (20001, 10000, "store_demand", None),       # D=2.0001
    (30000, 10000, "store_demand", None),       # D=3
    (30001, 10000, "out_of_range", None),       # D=3.0001
])
def test_D_boundaries_no_rounding(P, G, want_mode, want_B):
    r = pool.allocate_v34_key(("demo", "setd", "m"),
                              {"BD": dict(now=0, own=10 ** 6, d=0)}, P, G, 0)
    assert r["mode"] == want_mode
    if want_B is not None:
        assert r["B"] == want_B
    if want_mode == "out_of_range":
        assert r["rows"]["BD"]["target"] is None   # 不套 V3.4，旧路径只对照
        assert r["rows"]["BD"]["action"] == "blocked"


def test_D1_all_zero_and_positive_cleared():
    rows = {"BD": dict(now=5, own=50, d=2), "BAN": dict(now=0, own=50, d=0)}
    r = pool.allocate_v34_key(("demo", "setd", "m"), rows, 60, 60, 0)
    assert r["mode"] == "store_demand"
    assert r["B"] == 0 and r["F"] == 0
    assert _targets(r) == {"BD": 0, "BAN": 0}
    assert r["rows"]["BD"]["action"] == "清零"
    assert r["rows"]["BAN"]["action"] == "不动"


def test_missing_G_or_P_blocked_not_zero_target():
    # G missing/0：不能套公式、不能当 0 需求，不写普通调整
    for G in (None, 0, "NaN"):
        r = pool.allocate_v34_key(("demo", "sete", "m"),
                                  {"BD": dict(now=3, own=10, d=1)}, 10, G, 0)
        assert r["mode"] == "blocked"
        assert r["rows"]["BD"]["target"] is None
    # P missing：即使 G>0 也不能猜 0/全池
    r = pool.allocate_v34_key(("demo", "sete", "m"),
                              {"BD": dict(now=3, own=10, d=1)}, None, 10, 0)
    assert r["mode"] == "blocked"
    assert r["rows"]["BD"]["target"] is None


# ---------------------------------------------------------------- lists / BE
def test_hold_always_zero_even_positive():
    rows = {
        "BD": dict(now=50, own=100, d=5, forced_zero=True),
        "BAN": dict(now=0, own=100, d=2),
    }
    r = pool.allocate_v34_key(("demo", "hold", "m"), rows, 60, 40, 0)
    assert r["mode"] == "store_demand"
    assert r["rows"]["BD"]["target"] == 0
    assert r["rows"]["BD"]["action"] == "清零"
    assert r["rows"]["BAN"]["target"] <= r["B"] <= r["rows"]["BAN"]["own"]


def test_skip_not_written():
    rows = {
        "BD": dict(now=10, own=100, d=1, skip=True),
        "BAN": dict(now=0, own=100, d=1),
    }
    r = pool.allocate_v34_key(("demo", "skip", "m"), rows, 60, 40, 0)
    assert r["rows"]["BD"]["target"] is None
    assert r["rows"]["BD"]["action"] == "blocked"
    assert "BD" not in r["active"]
    # skip 行不占预算/不给补货；BAN 仍正常参与
    assert r["rows"]["BAN"]["target"] >= 0


def test_BE_single_store_direct_min():
    # L=5 时单店零销量直接 min(L,F,own)
    rows = {"BE": dict(now=0, own=100, d=0, skc_status="skc_zero")}
    # P=100,G=50 -> D=2,B=25,F=3; 单店 positive 0 so L=25 -> min(25,3,100)=3
    r = pool.allocate_v34_key(("3038", "1b", "m"), rows, 100, 50, 0)
    assert r["mode"] == "store_demand" and r["F"] == 3
    assert r["rows"]["BE"]["target"] == 3
    # own 限制
    rows = {"BE": dict(now=0, own=2, d=0)}
    r = pool.allocate_v34_key(("3038", "1b", "m"), rows, 100, 50, 0)
    assert r["rows"]["BE"]["target"] == 2
    # 单店有销量：第一轮 cap=ceil(d*1) ≤ own
    rows = {"BE": dict(now=0, own=100, d=Decimal("2.1"))}
    r = pool.allocate_v34_key(("3038", "1b", "m"), rows, 100, 50, 0)
    assert r["rows"]["BE"]["target"] == 3


def test_BE_3star_no_sales_uses_own_ratio():
    """2026-12-19 用户口径：BE 3 开头款不看销量/日均/台账，有仓内可发量就按 own×0.8。"""
    for d, g, lv in [(0, 0, True), (None, None, False), (2.1, 50, True)]:
        r = pool.allocate_v34_key(
            ("3040a", "3b", "xs"), {"BE": dict(now=66, own=101, d=d)},
            101, g, 0, ledger_valid=lv, be_ratio=Decimal("0.8"))
        assert r["mode"] == "be_inventory"
        assert r["rows"]["BE"]["target"] == 80
    # own=0 -> 清零；现量为 0 -> 不动
    r = pool.allocate_v34_key(("3040a", "3b", "xl"), {"BE": dict(now=5, own=0, d=0)},
                              0, 0, 0, be_ratio=Decimal("0.8"))
    assert r["rows"]["BE"]["target"] == 0 and r["rows"]["BE"]["action"] == "清零"
    # 非 3 开头或非 BE：不走该分支
    r = pool.allocate_v34_key(("2040a", "3b", "xs"), {"BE": dict(now=2, own=10, d=0)},
                              10, 0, 0, be_ratio=Decimal("0.8"))
    assert r["mode"] != "be_inventory"
    r = pool.allocate_v34_key(("3040a", "3b", "xs"), {"BD": dict(now=2, own=10, d=0)},
                              10, 0, 0, be_ratio=Decimal("0.8"))
    assert r["mode"] != "be_inventory"
    # 未启用 be_ratio：保持原有 blocked 行为
    r = pool.allocate_v34_key(("3040a", "3b", "xs"), {"BE": dict(now=66, own=101, d=0)},
                              101, 0, 0)
    assert r["mode"] == "blocked"


# ---------------------------------------------------------------- properties
def _sample_rows(seed=0):
    rng = random.Random(seed)
    out = {}
    for st in ("BD", "BAN", "BS"):
        d = rng.choice([0, 0, Decimal("0.2"), Decimal("1.3"), Decimal("7")])
        now = rng.choice([0, 1, 2, 5, 10, 30])
        own = rng.choice([0, 2, 5, 10, 30, 100])
        out[st] = dict(now=now, own=own, d=d)
    return out


def test_properties_total_own_zero_F_and_no_positive_reduction():
    rng = random.Random(42)
    for i in range(120):
        rows = _sample_rows(i)
        P = rng.choice([10, 30, 60, 100, 180])
        G = rng.choice([8, 20, 40, 60, 80])
        U = rng.choice([0, 0, 2, 15])
        r = pool.allocate_v34_key(("demo", "prop", "m"), rows, P, G, U)
        if r["mode"] != "store_demand":
            assert r["mode"] in ("trim_only", "out_of_range", "blocked", "stockout")
            continue
        B = r["B"]
        F = r["F"]
        tg = _targets(r)
        assert all(isinstance(v, int) and v >= 0 for v in tg.values())
        assert sum(tg.values()) <= B
        for s, v in tg.items():
            rr = rows[s]
            assert v <= rr["own"]
            if rr["d"] == 0:
                assert v <= F
            # 正销量第一轮配额不受第二轮零销量分配削减
            assert v >= r["rows"][s]["round1"]
        # 第一轮正销量合计保持
        assert sum(r["rows"][s]["round1"] for s in tg) == r["positive_total"]
        # 同输入打乱顺序结果不变
        rev = dict(reversed(list(rows.items())))
        r2 = pool.allocate_v34_key(("demo", "prop", "m"), rev, P, G, U)
        assert _targets(r2) == tg


def test_shuffle_order_same_and_refeed_stable():
    rows = {
        "BD": dict(now=0, own=100, d=Decimal("2.1")),
        "BAN": dict(now=2, own=100, d=0),
        "BS": dict(now=1, own=100, d=0),
    }
    r = pool.allocate_v34_key(("demo", "shake", "m"), rows, 50, 20, 0)
    tg = _targets(r)
    r2 = pool.allocate_v34_key(("demo", "shake", "m"),
                               {"BS": rows["BS"], "BD": rows["BD"], "BAN": rows["BAN"]}, 50, 20, 0)
    assert _targets(r2) == tg
    # 把目标回填为下一轮 now：同快照不应再改动（无反向增减）
    rows2 = {s: dict(v, now=tg[s]) for s, v in rows.items()}
    r3 = pool.allocate_v34_key(("demo", "shake", "m"), rows2, 50, 20, 0)
    assert _targets(r3) == tg
    for s in tg:
        assert r3["rows"][s]["delta"] == 0


def test_zero_hash_deterministic_and_store_tie_break():
    # 两个零销量店、now 都 0，同层按 SHA256 排序，结果与输入顺序无关
    rows = {"BAN": dict(now=0, own=100, d=0), "BS": dict(now=0, own=100, d=0)}
    r = pool.allocate_v34_key(("x", "set", "s"), rows, 50, 20, 0)  # B15 F5
    # BD 缺席 → 第一轮0，L15；两店各拿5（F），同一层无法区分
    assert _targets(r) == {"BAN": 5, "BS": 5}
    # 只够 1 件时，由哈希决定固定的那一家（同输入重复一致）
    q1 = pool.v34_zero_allocate(("x", "set", "s"), {"BAN": 5, "BS": 5}, {"BAN": 0, "BS": 0}, 1)
    q2 = pool.v34_zero_allocate(("x", "set", "s"), {"BS": 5, "BAN": 5}, {"BS": 0, "BAN": 0}, 1)
    assert q1 == q2 and sum(q1.values()) == 1
    # 哈希输入按文档固定为小写
    import hashlib
    assert pool._v34_zero_hash(("X", "Set", "S"), "BD") == hashlib.sha256(b"x|set|s|bd").hexdigest()


def test_trim_only_never_adds_and_uses_integer_allocator():
    rows = {
        "BD": dict(now=8, own=10, d=0, d_error="missing"),
        "BAN": dict(now=12, own=100, d=5),
        "BS": dict(now=4, own=5, d=3),
    }
    r = pool.allocate_v34_key(("demo", "trim", "m"), rows, 120, 60, 0)
    assert r["mode"] == "trim_only"
    assert r["B"] == 30
    for s, v in _targets(r).items():
        assert v <= min(rows[s]["now"], rows[s]["own"])
    assert sum(_targets(r).values()) <= 30
    # 权重和上限都是 c_i；允许降到配额，但绝不补零库存
    c = {s: min(rows[s]["now"], rows[s]["own"]) for s in rows}
    assert _targets(r) == pool.v34_integer_allocate(c, c, 30)


def test_trim_only_trigger_sum_d_gt_G_and_ledger_invalid():
    rows = {"BD": dict(now=5, own=100, d=4), "BAN": dict(now=5, own=100, d=4)}
    r = pool.allocate_v34_key(("demo", "gt", "m"), rows, 100, 40, 0)  # sum8 <= 40 ok
    assert r["mode"] == "store_demand"
    rows = {"BD": dict(now=5, own=100, d=25), "BAN": dict(now=5, own=100, d=20)}
    r = pool.allocate_v34_key(("demo", "gt", "m"), rows, 100, 40, 0)  # sum45 > 40
    assert r["mode"] == "trim_only"
    assert r["reason"].startswith("sum_d_gt_G")
    # 全局台账失效 -> 整码 trim_only，即使行上有数字也不能补
    rows = {"BD": dict(now=0, own=100, d=2)}
    r = pool.allocate_v34_key(("demo", "lt", "m"), rows, 100, 40, 0,
                              ledger_valid=False, ledger_reason="expired")
    assert r["mode"] == "trim_only"
    assert r["rows"]["BD"]["target"] == 0


def test_data_recovers_returns_to_store_demand():
    rows = {"BD": dict(now=0, own=100, d=None, d_error="blank"),
            "BAN": dict(now=8, own=100, d=8)}
    bad = pool.allocate_v34_key(("demo", "recover", "m"), rows, 100, 40, 0)
    assert bad["mode"] == "trim_only"
    rows["BD"]["d"] = 0
    rows["BD"]["d_error"] = ""
    good = pool.allocate_v34_key(("demo", "recover", "m"), rows, 100, 40, 0)
    assert good["mode"] == "store_demand"
    # 100/40=2.5 -> B30 F5，BAN 正销量8，剩余给 BD 基础5
    assert good["rows"]["BAN"]["target"] == 8
    assert good["rows"]["BD"]["target"] == 5


def test_d_duplicate_rows_are_marked_not_silently_overwritten(tmp_path):
    # 同店同码两条链接：有效行相加并标记 duplicate；任一行非法 -> 整组失效
    from openpyxl import Workbook

    def make(rows):
        wb = Workbook()
        ws = wb.active
        ws.title = "总销售表"
        ws.append(["MSKU", "最近3天日均", "最近7天日均", "最近14天日均"])
        for m, v in rows:
            ws.append([m, 0, v, 0])
        p = tmp_path / "十部半托管-库存管理表2026.12.17.xlsx"
        wb.save(p)
        return p

    p = make([
        ("SHEIN-BD-1040-5SetA-S", 2),
        ("SHEIN-BD-N1040-5SetA-S", 1),
        ("SHEIN-BS-1040-5SetA-S", 0),
        ("SHEIN-BAN-1040-5SetA-S", ""),
    ])
    data, meta = sync.load_ledger_v34(str(p))
    assert meta["ok"] and meta["business_date"] == "2026-12-17"
    rec = data["BD"][("1040", "5seta", "s")]
    assert rec["status"] == "ok" and rec["value"] == 3 and rec["duplicate"] is True
    assert data["BS"][("1040", "5seta", "s")]["value"] == 0
    assert data["BAN"][("1040", "5seta", "s")]["status"] == "blank"
    assert data["BAN"][("1040", "5seta", "s")]["value"] is None
    assert ("1040", "5seta", "m") not in data["BD"]
    # 空白含公式未缓存 -> uncached，不当 0
    p2 = make([("SHEIN-BD-1040-5SetA-S", "=1+1")])
    data2, _ = sync.load_ledger_v34(str(p2))
    assert data2["BD"][("1040", "5seta", "s")]["status"] == "uncached"
    # 缺表不读首表替代
    wb = Workbook(); ws = wb.active; ws.title = "别的表"; ws.append(["MSKU", "最近7天日均"])
    p3 = tmp_path / "missing_sheet.xlsx"; wb.save(p3)
    data3, meta3 = sync.load_ledger_v34(str(p3))
    assert meta3["ok"] is False and meta3["error"].startswith("sheet_missing")


def test_strict_ledger_negative_nonfinite_invalid(tmp_path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "总销售表"
    ws.append(["MSKU", "最近7天日均"])
    ws.append(["SHEIN-BD-1040-5SetA-S", -1])
    ws.append(["SHEIN-BD-1040-5SetA-M", "NaN"])
    ws.append(["SHEIN-BD-1040-5SetA-L", "abc"])
    ws.append(["SHEIN-BD-1040-5SetA-XL", 0])
    p = tmp_path / "strict.xlsx"; wb.save(p)
    d, m = sync.load_ledger_v34(str(p))
    assert d["BD"][("1040", "5seta", "s")]["status"] == "negative"
    assert d["BD"][("1040", "5seta", "m")]["status"] == "nonfinite"
    assert d["BD"][("1040", "5seta", "l")]["status"] == "invalid"
    assert d["BD"][("1040", "5seta", "xl")]["status"] == "ok"
    assert d["BD"][("1040", "5seta", "xl")]["value"] == 0


# ---------------------------------------------------------------- 零销量探索池
def test_zero_sales_exploration_basic_and_caps():
    """文档 §4.2A：G=0 款按统一探索池，先每店保底5件，单店不超 cap，合计不超 pool。"""
    rows = {
        "BD": dict(now=0, own=100),
        "BAN": dict(now=0, own=100),
        "BS": dict(now=0, own=100),
    }
    ex = pool.zero_sales_exploration(("102105", "6seta", "s"), 100, 0, rows)
    assert ex["mode"] == "zero_exploration"
    # safety=max(ceil(100*0.1),5)=10; pool=min(floor(100*0.2)=20, 100-0-10=90)=20
    assert ex["safety"] == 10 and ex["pool"] == 20
    assert sum(ex["target"].values()) <= 20
    assert all(0 <= v <= 100 for v in ex["target"].values())
    # 每店都有保底 5
    assert all(v >= 5 for v in ex["target"].values())


def test_zero_sales_exploration_existing_online_lower_cap():
    """已有线上库存 → 探索池上限 30%；目标不低于 min(now,cap)（不强清）。"""
    rows = {"BD": dict(now=20, own=100), "BAN": dict(now=0, own=100), "BS": dict(now=0, own=100)}
    ex = pool.zero_sales_exploration(("102105", "6seta", "s"), 100, 0, rows)
    assert ex["pool"] <= 30
    assert ex["target"]["BD"] >= min(20, ex["caps"]["BD"])
    assert sum(ex["target"].values()) <= ex["pool"] + 20  # BD 保留现量不占新增池


def test_zero_sales_exploration_no_own_blocked():
    rows = {"BD": dict(now=0, own=0), "BAN": dict(now=0, own=0)}
    ex = pool.zero_sales_exploration(("x", "y", "s"), 100, 0, rows)
    assert ex["mode"] == "blocked" or all(v == 0 for v in ex["target"].values())


def test_allocate_v34_key_zero_sales_routes_to_exploration():
    """G=0 的成人店 Key 走 explore 分支，不再 blocked；G>0 仍走 V3.4。"""
    zcfg = dict(pool.V34_ZERO_DEFAULT)
    rows = {"BD": dict(now=0, own=100, d=0), "BAN": dict(now=0, own=100, d=0), "BS": dict(now=0, own=100, d=0)}
    r = pool.allocate_v34_key(("102105", "6seta", "s"), rows, 100, 0, 0,
                              zero_cfg=zcfg)
    assert r["mode"] == "zero_exploration"
    assert all(r["rows"][s]["target"] >= 5 for s in rows)
    # 未启用 zero_cfg：仍 blocked
    r2 = pool.allocate_v34_key(("102105", "6seta", "s"), rows, 100, 0, 0)
    assert r2["mode"] == "blocked"
    # G>0 且 1<=D<=3：仍走 V3.4
    r3 = pool.allocate_v34_key(("102105", "6seta", "s"), rows, 60, 30, 0, zero_cfg=zcfg)
    assert r3["mode"] == "store_demand"


def test_zero_exploration_pool_never_exceeds_safety_and_own():
    import random
    rng = random.Random(7)
    for i in range(60):
        P = rng.choice([10, 30, 60, 100, 200, 500])
        U = rng.choice([0, 0, 5, int(P * 0.2)])
        rows = {s: dict(now=rng.choice([0, 5, 20]), own=rng.choice([0, 5, 30, 100]))
                for s in ("BD", "BAN", "BS")}
        ex = pool.zero_sales_exploration(("x", "y", "z"), P, U, rows)
        if ex["mode"] == "zero_exploration":
            assert sum(ex["target"].values()) <= ex["pool"] + sum(
                min(rows[s]["now"], ex["caps"].get(s, 0)) for s in rows)
            for s, v in ex["target"].items():
                assert 0 <= v <= rows[s]["own"]
                assert v <= ex["caps"].get(s, 0)


def test_shared_source_reconcile_no_double_allocation():
    """同源组件：6setA/B/C 都拆自 3BHL，组件只有 30 件时不能各挂 20。"""
    panel = {}
    comp = ("102105", "3bhl")
    for sz in ("s", "m", "l", "xl", "xxl"):
        panel[(comp[0], comp[1], sz)] = dict(total=6.0)   # 合计 30
    recipes = {
        ("102105", "6seta"): [[(comp, 1)]],
        ("102105", "6setb"): [[(comp, 1)]],
        ("102105", "6setc"): [[(comp, 1)]],
    }
    kr = {}
    for style in ("6seta", "6setb", "6setc"):
        k = ("102105", style, "s")
        kr[k] = dict(mode="zero_exploration", rows={
            "BD": dict(target=20, now=0, own=100),
            "BS": dict(target=10, now=0, own=100),
        })
    adj = pool.reconcile_shared_sources(kr, recipes, panel)
    # 三个目标款共挂 90 件，组件只有 30 → 应削减到合计 ≤ 30
    after = sum(sum(v["target"] for v in kr[k]["rows"].values()) for k in kr)
    assert after <= 30
    assert adj  # 有调整


def test_zero_explore_ledger_record_review(tmp_path):
    """台账记录幂等 + 7 天复核降级（无销量无曝光 → 1件）。"""
    import json
    import shein_zero_explore_ledger as zel
    old = zel.LEDGER
    zel.LEDGER = tmp_path / "explore.json"
    try:
        rows = [dict(store="BD", key=("102105", "6seta", "s"), seller="BD-102105-6SetA-S",
                     sku="s1", target=20, now=0)]
        r1 = zel.record_exploration(rows)
        r2 = zel.record_exploration(rows)
        assert r1["added"] == 1 and r2["added"] == 0 and r2["updated"] == 1
        # 未到 7 天：不复核
        assert zel.review_exploration() == {}
        # 手动把起始日改成 8 天前
        d = json.loads(zel.LEDGER.read_text(encoding="utf-8"))
        d["items"][0]["exploration_start_at"] = "2026-01-01"
        zel.LEDGER.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        acts = zel.review_exploration()   # sales/exposure 全空 → minimal
        assert acts.get(("BD", ("102105", "6seta", "s"))) == "minimal"
        cur = zel.current_targets()
        assert cur.get(("BD", ("102105", "6seta", "s"))) <= 1
    finally:
        zel.LEDGER = old
