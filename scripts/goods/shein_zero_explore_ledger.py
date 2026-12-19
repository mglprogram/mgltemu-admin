# -*- coding: utf-8 -*-
"""零销量探索台账 + 7 天复核（2026-12-19 零销量探索版 §10.5）。

记录每个 BD/BAN/BS 款-套系-尺码首次进入探索的日期与目标库存；
7 天后按「有销量 / 无销量有曝光 / 无销量无曝光」决定去留。
本模块只读写本地 JSON，不调用线上接口。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "data" / "shein-zero-explore-ledger.json"


def _load() -> dict:
    if not LEDGER.exists():
        return {"updatedAt": "", "items": []}
    try:
        d = json.loads(LEDGER.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {"updatedAt": "", "items": []}
        d.setdefault("items", [])
        return d
    except Exception:  # noqa: BLE001
        return {"updatedAt": "", "items": []}


def _save(d: dict) -> None:
    d["updatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _key_of(store: str, key) -> str:
    return "%s|%s" % (str(store).upper(), "|".join(str(x).lower() for x in key))


def record_exploration(rows: list, target_by_key: dict | None = None,
                       observe_days: int = 7) -> dict:
    """记录探索起始（幂等：同 store+key 只记首次），返回 {新增, 更新, 总数}。

    rows: [{store, key(tuple), seller, sku, target, now}]
    target_by_key: {(store,key): target}，可选（不传用 rows 里的 target）
    """
    d = _load()
    items = {x["id"]: x for x in d["items"] if isinstance(x, dict) and x.get("id")}
    stamp = datetime.now().date().isoformat()
    added = updated = 0
    for r in rows or []:
        st = str(r.get("store") or "").upper()
        key = tuple(r.get("key") or ())
        if not st or not key:
            continue
        ident = _key_of(st, key)
        tgt = (target_by_key or {}).get((st, key), r.get("target", 0))
        try:
            tgt = int(tgt or 0)
        except (TypeError, ValueError):
            tgt = 0
        rec = items.get(ident)
        if rec is None:
            items[ident] = dict(
                id=ident, store=st, key=list(key), seller=r.get("seller", ""),
                sku=r.get("sku", ""), exploration_start_at=stamp,
                last_target=tgt, last_now=int(r.get("now") or 0),
                status="exploring", review_at=(datetime.now().date() + timedelta(days=observe_days)).isoformat(),
            )
            added += 1
        else:
            rec["last_target"] = tgt
            rec["last_now"] = int(r.get("now") or 0)
            updated += 1
    d["items"] = list(items.values())
    _save(d)
    return dict(added=added, updated=updated, total=len(items))


def review_exploration(sales_by_key: dict | None = None,
                       exposure_by_key: dict | None = None,
                       observe_days: int = 7, retain_ratio: float = 0.5) -> dict:
    """7 天复核：返回 {store:key: action}。

    sales_by_key:   {(store,key): 7天销量件数}（>0=有销量）
    exposure_by_key:{(store,key): 曝光/访问数}（>0=有流量）
    action: normal（有销量→转 V3.4）/ retain50（无销量有曝光→保留50%）/
            minimal（无销量无曝光→保留1件或0）/ remove（违规/异常退货/下架→清零+hold）
    """
    sales_by_key = sales_by_key or {}
    exposure_by_key = exposure_by_key or {}
    d = _load()
    today = datetime.now().date()
    actions = {}
    for r in d["items"]:
        if not isinstance(r, dict):
            continue
        start = r.get("exploration_start_at")
        try:
            start_d = datetime.strptime(str(start), "%Y-%m-%d").date()
        except ValueError:
            continue
        if (today - start_d).days < int(observe_days):
            continue
        st = str(r.get("store") or "").upper()
        key = tuple(r.get("key") or ())
        ident = (st, key)
        sales = sales_by_key.get(ident, 0) or 0
        exposure = exposure_by_key.get(ident, 0) or 0
        try:
            sales, exposure = float(sales), float(exposure)
        except (TypeError, ValueError):
            sales = exposure = 0
        if sales > 0:
            actions[ident] = "normal"
            r["status"] = "converted"
        elif exposure > 0:
            actions[ident] = "retain50"
            r["status"] = "exploring"
            r["last_target"] = max(0, int(int(r.get("last_target") or 0) * float(retain_ratio)))
            r["exploration_start_at"] = today.isoformat()   # 再观察 7 天
            r["review_at"] = (today + timedelta(days=observe_days)).isoformat()
        else:
            actions[ident] = "minimal"
            r["status"] = "minimal"
            r["last_target"] = min(1, int(r.get("last_target") or 0))
    _save(d)
    return actions


def current_targets() -> dict:
    """返回 {(store,key): last_target}，供生产下发时叠加 7 天复核后的目标。"""
    d = _load()
    out = {}
    for r in d["items"]:
        if not isinstance(r, dict) or r.get("status") in ("converted", "removed"):
            continue
        st = str(r.get("store") or "").upper()
        key = tuple(r.get("key") or ())
        if st and key:
            out[(st, key)] = int(r.get("last_target") or 0)
    return out


def build_review_inputs(goods_path: Path | None = None) -> tuple:
    """从 shein-goods.json 构建 7 天复核的 (sales_by_key, exposure_by_key)。

    sales_by_key: {(store, (code,variant,size)): sales7} —— SHEIN 每店每 SKU 7 天销量；
    exposure_by_key: 暂无 SHEIN 曝光/访问数据源 → 返回 {}。
      复核时 exposure=0 ⇒ 无销量款按「无销量无曝光」降到 1 件（文档 §10.5 默认）。
      若后续接入曝光数据，可在此函数合成。
    """
    import sys  # noqa: PLC0415
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import shein_stock_sync as sync  # noqa: PLC0415

    p = goods_path or (ROOT / "temu-admin" / "public" / "data" / "shein-goods.json")
    sales = {}
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            for store, sv in (data.get("stores") or {}).items():
                st = str(store).upper()
                for item in sv.get("items") or []:
                    for sz in item.get("sizes") or []:
                        supplier = str(sz.get("supplierSku") or sz.get("skuName") or "")
                        k = sync.norm_key(supplier)
                        if not k:
                            continue
                        try:
                            v = float(sz.get("sales7") or 0)
                        except (TypeError, ValueError):
                            v = 0
                        ident = (st, k)
                        sales[ident] = sales.get(ident, 0) + v
        except Exception:  # noqa: BLE001
            pass
    return sales, {}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="零销量探索台账与 7 天复核")
    ap.add_argument("--review", action="store_true", help="执行 7 天复核")
    ap.add_argument("--list", action="store_true", help="列出当前台账")
    a = ap.parse_args()
    if a.review:
        print(json.dumps(review_exploration(), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(_load(), ensure_ascii=False, indent=1))
