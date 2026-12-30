# -*- coding: utf-8 -*-
"""SHEIN V3.4 零销量尺码基础库存 —— 只读离线影子/对照。

依据：2026-12-17《SHEIN库存优化-V3.4-零销量尺码基础库存-DSH》。

只读面板/台账/导出快照做计算并落对照报告；不刷新、不发库存、
不写清零台账、不重建面板、不推送。旧生产路径不变。
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import math
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import shein_pool as pool
import shein_stock_sync as sync
import shein_zero_plan as zp
import shein_stock_api as api

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "temu-admin" / "public" / "data"
EXPORT_DIR = ROOT / "data" / "shein-export"
DEFAULT_OUT = Path(r"D:\together\全托管\SHEIN\V34对照")
PLAN_DIR = Path(r"D:\together\全托管\SHEIN\池子分配")

# 可配置的有效期/最大快照时差（小时/天/分钟）
DEFAULT_LEDGER_MAX_AGE_DAYS = 3
DEFAULT_MAX_SNAPSHOT_AGE_HOURS = 8.0
DEFAULT_MAX_SNAPSHOT_DIFF_MINUTES = 360.0


def _parse_dt(text: str):
    if not text:
        return None
    t = str(text).strip().replace("/", "-")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(t[:19], fmt)
        except ValueError:
            continue
    return None


def _snapshot_info() -> dict:
    """读快照生成时间；只读，不刷新任何文件。"""
    out = {}
    for name in ("linxing-stock.json", "pw-stock.json", "shein-goods.json"):
        p = DATA / name
        if not p.exists():
            out[name] = dict(exists=False, generatedAt="", age_hours=None)
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            d = {}
        ts = str(d.get("generatedAt") or "")
        dt = _parse_dt(ts)
        age = (datetime.now() - dt).total_seconds() / 3600.0 if dt else None
        out[name] = dict(exists=True, generatedAt=ts, age_hours=age)
    return out


def _export_path(store: str) -> Path:
    return EXPORT_DIR / ("merchant-stock-export-%s-api.xlsx" % store.upper())


def _read_export_raw(store: str) -> list:
    """读导出表原始行（保留卖家SKU/平台SKU/可用库存/总库存/属性集）。"""
    import openpyxl  # noqa: PLC0415
    p = _export_path(store)
    if not p.exists():
        return []
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        hdr = [str(x or "").strip() for x in next(it)]
        idx = {h: i for i, h in enumerate(hdr)}
        out = []
        for r in it:
            if not r:
                continue
            seller = str(r[idx.get("商家SKU", 3)] or "").strip() if len(r) > idx.get("商家SKU", 3) else ""
            if not seller:
                continue

            def g(col, default=""):
                i = idx.get(col)
                if i is None or i >= len(r):
                    return default
                return r[i]

            av = g("可用库存", None)
            try:
                avail = float(av) if av is not None and str(av).strip() != "" else None
            except (TypeError, ValueError):
                avail = None
            out.append(dict(
                seller=seller,
                sku=str(g("SKU", "") or "").strip(),
                skc=str(g("SKC", "") or "").strip(),
                wh=str(g("仓库名称", "") or "").strip(),
                whcode=str(g("仓库编码", "") or "").strip(),
                attr=str(g("属性集", "") or "").strip(),
                avail=avail,
                stock_total=g("总库存", None),
            ))
        return out
    finally:
        try:
            wb.close()
        except Exception:  # noqa: BLE001
            pass


def _hold_hit(seller: str, ko, hold: dict) -> bool:
    if not hold or not ko:
        return False
    hk = "-".join(ko)
    if hk in hold:
        return True
    raw_code = (seller.split("-", 1)[1].split("-")[0] if "-" in seller else seller).lower()
    for pfx in hold:
        if "-" in pfx:
            continue
        if raw_code.startswith(pfx):
            return True
    return False


def _downlisted(seller: str, skc: str, listed) -> bool:
    if not listed:
        return False
    try:
        return (skc and skc.lower() in listed) or seller.lower() in listed
    except TypeError:
        return False


def _load_rules(rules_path=None) -> dict:
    p = Path(rules_path) if rules_path else pool.RULES_PATH
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _recipes_by_target(rules: dict) -> dict:
    out = defaultdict(list)
    for sec in (rules.get("by_store") or {}).values():
        for r in sec.get("recipes") or []:
            tgt = sync._style_key(r.get("target") or "")
            if not tgt:
                continue
            comps = []
            for c in r.get("components") or []:
                ck = sync._style_key(c.get("style") or "")
                if ck:
                    comps.append((ck, max(1, int(float(c.get("qty") or 1)))))
            if comps:
                out[tgt].append(comps)
    return out


def _load_old_plan(out_dir: Path = PLAN_DIR):
    """读最近一份旧策略计划表（仅用作对照列，不参与 V3.4 计算）。"""
    import openpyxl  # noqa: PLC0415
    files = sorted(Path(out_dir).glob("池子分配_*.xlsx"), key=lambda p: p.stat().st_mtime)
    if not files:
        return {}, ""
    p = files[-1]
    try:
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        hdr = [str(x or "").strip() for x in next(it)]
        idx = {h: i for i, h in enumerate(hdr)}
        out = {}
        for r in it:
            if not r or len(r) <= idx.get("商家SKU", 2):
                continue
            seller = str(r[idx.get("商家SKU", 2)] or "").strip()
            store = str(r[idx.get("店", 0)] or "").strip().upper()
            k = sync.norm_key(seller)
            if not k:
                continue
            tgt = r[idx.get("目标", 9)] if idx.get("目标", 9) < len(r) else None
            now_v = r[idx.get("线上现有", 8)] if idx.get("线上现有", 8) < len(r) else None
            try:
                tgt = int(tgt) if tgt is not None else None
            except (TypeError, ValueError):
                tgt = None
            rec = out.setdefault((store, k), dict(target=0, now=0, has_target=False))
            if tgt is not None:
                rec["target"] += tgt
                rec["has_target"] = True
            try:
                rec["now"] += int(now_v or 0)
            except (TypeError, ValueError):
                pass
        wb.close()
        return out, str(p)
    except Exception:  # noqa: BLE001
        return {}, str(p)


def _ledger_meta_valid(lmeta: dict, ledger_path: str, ledger_max_age_days: int) -> tuple:
    if not ledger_path:
        return False, "ledger_missing"
    if not lmeta.get("ok"):
        return False, lmeta.get("error") or "ledger_unreadable"
    bd = lmeta.get("business_date") or ""
    if not bd:
        return False, "ledger_business_date_unknown"
    try:
        age = (datetime.now().date() - datetime.strptime(bd, "%Y-%m-%d").date()).days
    except ValueError:
        return False, "ledger_business_date_invalid"
    if age < 0:
        return False, "ledger_business_date_future"
    if age > int(ledger_max_age_days):
        return False, "ledger_expired:%dd>%dd" % (age, int(ledger_max_age_days))
    # 面板 dailyFile 必须与本次台账同文件，确认 G 与 d_i 同窗口同单位
    try:
        lx = json.loads((DATA / "linxing-stock.json").read_text(encoding="utf-8"))
        daily_file = str(lx.get("dailyFile") or "")
        if not daily_file or Path(daily_file).name != Path(ledger_path).name:
            return False, "ledger_window_mismatch:panel=%s" % (Path(daily_file).name if daily_file else "?")
    except Exception:  # noqa: BLE001
        return False, "ledger_window_unverified"
    return True, "ok(age=%dd)" % age


def run_offline(stores, ledger="auto", out_dir=None, pool_config="",
                rules_path="", ledger_max_age_days=DEFAULT_LEDGER_MAX_AGE_DAYS,
                max_snapshot_age_hours=DEFAULT_MAX_SNAPSHOT_AGE_HOURS,
                max_snapshot_diff_minutes=DEFAULT_MAX_SNAPSHOT_DIFF_MINUTES,
                compare_plan=True, verbose=True, live_now=False,
                snapshot_suffix="") -> dict:
    """只读计算 V3.4 并输出对照 JSON/XLSX。

    返回 summary dict；不调用任何 apply/push/refresh/record_clear。
    """
    ts = datetime.now()
    ts_s = ts.strftime("%Y%m%d_%H%M") + snapshot_suffix
    out_dir = Path(out_dir) if out_dir else DEFAULT_OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    stores = [str(s).strip().upper() for s in stores if str(s).strip()]
    cfg = pool.load_config(pool_config)
    # 用户 2026-12-19：BE 店铺 3 开头儿童款不看销量，有仓内可用就加（own×80%）
    be_ratio_raw = cfg.get("be_ratio", "0.8") if str(cfg.get("be_ratio", "0.8")) not in ("", None) else "0.8"
    try:
        be_ratio = Decimal(str(be_ratio_raw))
    except Exception:  # noqa: BLE001
        be_ratio = Decimal("0.8")
    # 用户 2026-12-19「零销量探索版」：BD/BAN/BS 的 G=0 款按统一探索池分配
    zcfg = cfg.get("zero_sales") if isinstance(cfg.get("zero_sales"), dict) else None
    zero_on = bool((zcfg or {}).get("enabled", True))

    # ---- 快照时效/时差（只读元数据） ----
    snap = _snapshot_info()
    # live_now=True 时：now_i 已由 stock-query 实时查询，P/own 来自刷新后的领星+帕沃尔；
    # shein-goods.json 只提供在售链接名单（余额列已被实时可用覆盖），
    # 不能拿它 07:30 的生成时间拖垮 12:00 之后的 V3.4 快照时差校验。
    gate_names = [n for n in snap if not (live_now and n == "shein-goods.json")]
    exp_times = []
    for name in gate_names:
        rec = snap[name]
        if rec.get("exists"):
            dt = _parse_dt(rec.get("generatedAt") or "")
            if dt:
                exp_times.append(dt)
    snap_age_bad = []
    for name in gate_names:
        rec = snap[name]
        if not rec.get("exists") or rec.get("age_hours") is None:
            snap_age_bad.append("%s:missing_or_time" % name)
        elif rec["age_hours"] > float(max_snapshot_age_hours):
            snap_age_bad.append("%s:age%.1fh>%.1fh" % (name, rec["age_hours"], float(max_snapshot_age_hours)))
    snap_spread_min = ((max(exp_times) - min(exp_times)).total_seconds() / 60.0) if len(exp_times) >= 2 else None
    snap_diff_bad = snap_spread_min is not None and snap_spread_min > float(max_snapshot_diff_minutes)
    snapshot_ok = not snap_age_bad and not snap_diff_bad
    snapshot_reason = ";".join(snap_age_bad) or ("snapshot_spread=%.1fmin>%.0fmin" % (snap_spread_min or 0, float(max_snapshot_diff_minutes)) if snap_diff_bad else "ok(spread=%.1fmin)" % (snap_spread_min or 0))
    if live_now and snap.get("shein-goods.json", {}).get("exists"):
        snapshot_reason += "; live_now=True(listing_age=%.1fh not gated)" % (snap["shein-goods.json"].get("age_hours") or 0)

    # ---- 台账严格读取（缺表不退出，降级 trim_only） ----
    if ledger == "auto" or not ledger:
        try:
            import ledger_daily as ld  # noqa: PLC0415
            p = ld.latest_file(log=(lambda *a, **k: None))
            ledger_path = str(p) if p else ""
        except Exception:  # noqa: BLE001
            ledger_path = ""
    else:
        ledger_path = str(ledger)
    if ledger_path:
        strict, lmeta = sync.load_ledger_v34(ledger_path)
        ledger_valid, ledger_reason = _ledger_meta_valid(lmeta, ledger_path, ledger_max_age_days)
    else:
        strict, lmeta = {s: {} for s in ("BD", "BAN", "BS", "BE")}, dict(ok=False, error="file_missing", file="", business_date="")
        ledger_valid, ledger_reason = False, "ledger_missing"

    # ---- 面板 + 各店规则后 own_i ----
    with contextlib.redirect_stdout(io.StringIO()):
        raw_panel = sync.load_panel()
        rules = _load_rules(rules_path)
        ruled = {}
        for st in stores:
            _cand = [e.get("seller") for e in _read_export_raw(st) if e.get("seller")]
            ruled[st] = sync.apply_rules(copy.deepcopy(raw_panel), st, rules_path or None,
                                         candidate_styles=_cand)

    rules_ok = _recipes_by_target(rules)

    # ---- 导出快照：按店/Key 汇总多链接；skip/下架/hold 标记 ----
    rows_by_store_key = defaultdict(dict)   # key -> store -> row
    export_all = []
    store_meta = {}
    live_error = ""
    store_rows_for_status = defaultdict(lambda: defaultdict(list))  # store -> style -> [row,..]
    for st in stores:
        exp = _read_export_raw(st)
        if live_now and exp:
            codes = sorted({e["sku"] for e in exp if e.get("sku")})
            try:
                live = api.query(codes, st)
            except BaseException as exc:  # noqa: BLE001
                live = {}
                live_error = "%s:%s" % (st, str(exc)[:160])
            for e in exp:
                lv = live.get(e.get("sku"))
                if lv is None:
                    e["avail"] = None
                    e["live_missing"] = True
                else:
                    try:
                        e["avail"] = int(lv.get("usable") or 0)
                    except (TypeError, ValueError):
                        e["avail"] = None
                    whs = lv.get("warehouses") or {}
                    if whs:
                        with_av = {k: v for k, v in whs.items() if (v.get("usable") or 0) > 0}
                        if with_av:
                            best = max(with_av.items(), key=lambda kv: (kv[1].get("usable") or 0, kv[0]))
                            e["whcode"] = best[0]
                        elif not e.get("whcode"):
                            e["whcode"] = sorted(whs)[0]
                    e["live_warehouses"] = whs
        skip_set = sync.skip_styles(st)
        hold = sync.hold_map(st)
        alias = sync.sku_alias(st)
        listed = sync.goods_status(st)
        store_meta[st] = dict(export_rows=len(exp), skip_styles=sorted(skip_set))
        grouped = {}
        for e in exp:
            ko = sync.norm_key(e["seller"])
            if not ko:
                continue
            if alias:
                ko = alias.get("-".join(ko), ko)
            dstores, _dname = pool.domain_of(ko[0], cfg)
            if dstores is not None and st not in dstores:
                continue
            e = dict(e)
            e["key"] = ko
            style2 = "%s-%s" % (ko[0], ko[1])
            is_skip = style2 in skip_set
            is_down = _downlisted(e["seller"], e["skc"], listed)
            is_hold = _hold_hit(e["seller"], ko, hold)
            e.update(store=st, skip=is_skip, downlisted=is_down, forced_zero=is_hold)
            export_all.append(e)
            if e.get("avail") is None:
                avail = 0
                avail_missing = True
            else:
                avail = int(math.floor(e["avail"] + 1e-9))
                avail_missing = False
            g = grouped.setdefault(ko, dict(
                store=st, key=ko, links=[], now=0, skip=is_skip, downlisted=is_down,
                forced_zero=is_hold, avail_missing=False,
            ))
            g["links"].append(dict(seller=e["seller"], sku=e["sku"], now=avail,
                                   wh=e.get("wh"), whcode=e.get("whcode"),
                                   skip=is_skip, downlisted=is_down, forced_zero=is_hold))
            g["now"] += avail
            g["avail_missing"] = g["avail_missing"] or avail_missing
            # 同店同码同 Key 的链接按同一名单状态；只要一条可卖即可算受管
            g["skip"] = g["skip"] and is_skip
            g["downlisted"] = g["downlisted"] and is_down
            g["forced_zero"] = g["forced_zero"] and is_hold

        # 同店同码的多链接共享一个店铺配额：now=Σ各链接，own=该店规则后可发
        for key, g in grouped.items():
            rp = ruled[st].get(key) or {}
            own = rp.get("total")
            try:
                own_i = int(math.floor(float(own) + 1e-9)) if own is not None else None
            except (TypeError, ValueError):
                own_i = None
            # 用户 2026-12-29：26 个新上架 SKC 全部纳入库存管理。若面板/规则无该款码记录，
            # 按 own=0 纳入（V3.4 stockout→清零），不再走 build 的 alt/noinfo 跳过。
            if own_i is None and ("%s-%s" % (key[0], key[1])).lower() in {
                    str(x).lower() for x in ((cfg.get("manage_missing_styles") or {}).get(st) or [])}:
                own_i = 0
            rec = strict.get(st, {}).get(key)
            if rec is None:
                d_val, d_status, d_error = None, "missing", "missing"
            elif rec.get("status") != "ok":
                d_val, d_status, d_error = None, rec.get("status") or "invalid", rec.get("status") or "invalid"
            else:
                d_val, d_status, d_error = rec.get("value"), "ok", ""
            row = dict(
                listed=True, skip=bool(g["skip"]), downlisted=bool(g["downlisted"]),
                forced_zero=bool(g["forced_zero"]), recovery_forbidden=False,
                now=int(g["now"]), own=own_i, d=d_val, d_status=d_status,
                d_error=d_error, links=g["links"],
                duplicate_links=len(g["links"]) > 1,
                avail_missing=bool(g["avail_missing"]),
            )
            rows_by_store_key[key][st] = row
            store_rows_for_status[st][(key[0], key[1])].append((key, row))

    # ---- U：同源未受管(skip)且仍在线的占用 ----
    U_direct = defaultdict(int)
    U_extra = defaultdict(int)
    U_ambiguous = set()
    for e in export_all:
        if not e.get("skip") or e.get("downlisted"):
            continue
        try:
            av = int(math.floor(float(e.get("avail") or 0) + 1e-9))
        except (TypeError, ValueError):
            av = 0
        if av <= 0:
            continue
        k = e["key"]
        U_direct[k] += av
        # skip 的套装/组合目标也会消耗组件实物：单配方时按组件用量折算占用
        style = (k[0], k[1])
        recs = rules_ok.get(style) or []
        if len(recs) == 1:
            for (ck, qty) in recs[0]:
                ck2 = (ck[0], ck[1], k[2])
                U_extra[ck2] += av * int(qty)
        elif len(recs) > 1:
            U_ambiguous.add(k)
    U_for = lambda key: U_direct.get(key, 0) + U_extra.get(key, 0)  # noqa: E731

    # ---- SKC 零销量状态（看本店，不看别店） ----
    def _skc_status(st, key, row):
        try:
            dv = row.get("d")
            if row.get("d_error") or dv is None or Decimal(str(dv)) != 0:
                return ""
        except Exception:  # noqa: BLE001
            return ""
        style_rows = store_rows_for_status[st].get((key[0], key[1])) or []
        managed = []
        for kk, rr in style_rows:
            if rr.get("skip") or rr.get("downlisted"):
                continue
            managed.append(rr)
        if not managed:
            return "skc_unknown"
        valid_zeros = 0
        positives = 0
        unknown = 0
        for rr in managed:
            if rr.get("d_error") or rr.get("d") is None:
                unknown += 1
                continue
            try:
                val = Decimal(str(rr.get("d")))
            except Exception:  # noqa: BLE001
                unknown += 1
                continue
            if val > 0:
                positives += 1
            elif val == 0:
                valid_zeros += 1
            else:
                unknown += 1
        if positives > 0:
            return "size_zero"
        if unknown == 0 and valid_zeros == len(managed):
            return "skc_zero"
        return "skc_unknown"

    # 先给每行补 skc_status（只对 d==0 的有效行）
    for key, per in rows_by_store_key.items():
        for st, row in per.items():
            if row.get("d_error") or row.get("d") is None:
                continue
            try:
                if Decimal(str(row["d"])) == 0:
                    row["skc_status"] = _skc_status(st, key, row)
            except Exception:  # noqa: BLE001
                pass

    # ---- 逐 Key 计算 ----
    key_results = {}
    flat = []
    for key in sorted(rows_by_store_key, key=lambda k: tuple(k)):
        per = rows_by_store_key[key]
        # P 沿用原池子：各店规则后可发 + 原始面板 total 取最大（不累加各店）
        own_vals = [r.get("own") for r in per.values() if r.get("own") is not None]
        rp_raw = raw_panel.get(key) or {}
        raw_total = rp_raw.get("total")
        try:
            if raw_total is not None:
                own_vals.append(int(math.floor(float(raw_total) + 1e-9)))
        except (TypeError, ValueError):
            pass
        P = max(own_vals) if own_vals else None
        G = rp_raw.get("daily")
        if G is not None:
            try:
                G = Decimal(str(G))
            except Exception:  # noqa: BLE001
                G = None
        U = U_for(key)
        if key in U_ambiguous:
            # 多套配方的 skip 占用无法判定实际消耗哪套组件 → U 未知，整码 blocked
            res = pool.allocate_v34_key(key, per, P, G, None, ledger_valid=ledger_valid,
                                        ledger_reason=ledger_reason)
            res["mode"] = "blocked"
            res["reason"] = "U_ambiguous_recipe"
            for r in res["rows"].values():
                r["target"] = None
                r["delta"] = None
                r["action"] = "blocked"
                r["reason"] = res["reason"]
            res["U"] = None
        elif not snapshot_ok:
            res = pool.allocate_v34_key(key, per, P, G, U, ledger_valid=ledger_valid,
                                        ledger_reason=ledger_reason, be_ratio=be_ratio,
                                        zero_cfg=(zcfg if zero_on else None))
            res["mode"] = "blocked"
            res["reason"] = "snapshot_invalid:" + snapshot_reason
            for r in res["rows"].values():
                r["target"] = None
                r["delta"] = None
                r["action"] = "blocked"
                r["reason"] = res["reason"]
        elif any(r.get("avail_missing") for r in per.values()):
            res = pool.allocate_v34_key(key, per, P, G, U, ledger_valid=ledger_valid,
                                        ledger_reason=ledger_reason, be_ratio=be_ratio,
                                        zero_cfg=(zcfg if zero_on else None))
            res["mode"] = "blocked"
            res["reason"] = "online_now_missing"
            for r in res["rows"].values():
                r["target"] = None
                r["delta"] = None
                r["action"] = "blocked"
                r["reason"] = res["reason"]
        else:
            res = pool.allocate_v34_key(key, per, P, G, U, ledger_valid=ledger_valid,
                                        ledger_reason=ledger_reason, be_ratio=be_ratio,
                                        zero_cfg=(zcfg if zero_on else None))
        # 用户 2026-12-30：新上架 SKC 在库存天数充足（G≤0/缺失，D 视为充足）时，
        # 必须按库存×80% 给量；不进入探索池配额，也不为其它链接让出配额。
        # 仅可售天数 <3 天（有效 G 且 D≤3）才走上面的 V3.4 配额分配。
        _zero_sales_exhausted = (res.get("mode") == "blocked"
                                 and str(res.get("reason") or "").startswith("探索池")
                                 and isinstance(res.get("P"), int) and res.get("P") > 0)
        if res.get("mode") == "zero_exploration" or _zero_sales_exhausted:
            _nr = cfg.get("new_skc_ratio") or {}
            if _nr.get("enabled", False):
                _style_name = "%s-%s" % (key[0], key[1])
                _ratio = Decimal(str(_nr.get("ratio") or "0.8"))
                _hit_stores = [s for s in (res.get("active") or ())
                               if _style_name in {str(x).lower() for x in ((_nr.get("styles") or {}).get(s) or [])}]
                if _hit_stores:
                    res["mode"] = "new_skc_ratio"
                    res["reason"] = "新上架SKC且库存天数充足(G无效) → 库存×80%（不参与探索配额）"
                    for s in _hit_stores:
                        rr = (res.get("rows") or {}).get(s)
                        if not rr or not rr.get("eligible"):
                            continue
                        _own = rr.get("own")
                        _base = int(_own) if _own is not None else int(res.get("P") or 0)
                        tgt = int(Decimal(_base) * _ratio) if _base > 0 else 0
                        rr["target"] = tgt
                        rr["delta"] = tgt - int(rr.get("now") or 0)
                        rr["action"] = pool._v34_action(tgt, int(rr.get("now") or 0))
        res["skc_status"] = {s: per[s].get("skc_status", "") for s in per}
        key_results[key] = res
        for st in sorted(res["rows"]):
            rr = res["rows"][st]
            rr["key"] = key
            rr["mode"] = res["mode"]
            rr["reason"] = res["reason"]
            rr["P"] = res.get("P")
            rr["G"] = str(res.get("G")) if res.get("G") is not None else None
            rr["U"] = str(res.get("U")) if res.get("U") is not None else None
            rr["D"] = str(res.get("D")) if res.get("D") is not None else None
            rr["R"] = res.get("R")
            rr["E"] = res.get("E")
            rr["B"] = res.get("B")
            rr["F"] = res.get("F")
            rr["positive_total"] = res.get("positive_total")
            rr["L"] = res.get("L")
            rr["skc_status_row"] = per[st].get("skc_status") or rr.get("skc_status", "")
            rr["duplicate_links"] = per[st].get("duplicate_links", False)
            rr["links"] = per[st].get("links") or []
            flat.append(rr)

    # ---- 跨 Key 同源实物联合校验（共享组件不重复挂，2026-12-19 上线必需） ----
    if zero_on and rules_ok:
        adjusted = pool.reconcile_shared_sources(key_results, rules_ok, raw_panel)
        if adjusted:
            print("[v34] 同源组件联合校验：调整 %d 个 Key" % len(adjusted), flush=True)
            for k, alloc in adjusted.items():
                # 同步 key_results 的 rows target 与 flat 对应行
                for st, tgt in alloc.items():
                    if st in key_results[k]["rows"]:
                        key_results[k]["rows"][st]["target"] = tgt
                for rr in flat:
                    if tuple(rr.get("key") or ()) == tuple(k) and rr["store"] in alloc:
                        rr["target"] = alloc[rr["store"]]
                        rr["delta"] = alloc[rr["store"]] - rr["now"]
                        rr["action"] = pool._action(alloc[rr["store"]], rr["now"])
                        rr["note"] = (str(rr.get("reason") or "") + "；" +
                                      str(key_results[k].get("shared_source_adjusted") or "同源组件削减"))

    # ---- 2026-12-29：纳管衍生产品共享母款/组件，每轮按尺码扣除其它在售占用 ----
    # 现有 reconcile_shared_sources 只处理 zero_exploration 的配方目标、且按全尺码汇总校验；
    # 这批新衍生产品不能按 own 独立挂量，否则会与母款/在售重复占用同一批实物库存。
    if zero_on:
        _all_rules = rules.get("by_store") or {}
        _cap_cfg = cfg.get("derivative_shared_cap_styles") or {}
        _cap_stores = sorted([st for st, v in _cap_cfg.items() if v])
        _borrow_maps = {}
        _scope_by_store = {}
        for _st in _cap_stores:
            _sr = _all_rules.get(_st) or {}
            _cm = _all_rules.get("COMMON") or {}
            _bm = {}
            for _b in list(_cm.get("borrow") or []) + list(_sr.get("borrow") or []):
                _ts = sync._style_key(_b.get("target") or "")
                _ss = [sync._style_key(x) for x in (_b.get("sources") or [])]
                if _ts and _ss:
                    _bm.setdefault(_ts, _ss[0])
            _borrow_maps[_st] = _bm
            _scope_by_store[_st] = {str(x).lower() for x in (_cap_cfg.get(_st) or [])}
        # 自动衍生匹配（BS）：非显式规则的数字后缀衍生款也纳入共享源约束
        if "BS" in _scope_by_store:
            _bs_rules = _all_rules.get("BS") or {}
            _bs_explicit = set()
            for _b in _bs_rules.get("borrow") or []:
                _t = sync._style_key(_b.get("target") or "")
                if _t:
                    _bs_explicit.add(_t)
            for _r in _bs_rules.get("recipes") or []:
                _t = sync._style_key(_r.get("target") or "")
                if _t:
                    _bs_explicit.add(_t)
            for _pair in _bs_rules.get("equivalents") or []:
                for _x in _pair:
                    _t = sync._style_key(_x or "")
                    if _t:
                        _bs_explicit.add(_t)
            for rr in flat:
                if rr.get("store") != "BS" or rr.get("mode") != "zero_exploration":
                    continue
                k = tuple(rr.get("key") or ())
                style = (k[0], k[1])
                if style in _bs_explicit:
                    continue
                _m = re.search(r"(?<=[a-z])(\d+(?:\.\d+)*)$", k[1], re.I)
                if not _m or _m.start() <= 0:
                    continue
                _base = (k[0], k[1][:_m.start()])
                if any(float(rv.get("total") or 0) > 0 for (cc, vv, ss), rv in raw_panel.items()
                       if (cc, vv) == _base):
                    _scope_by_store["BS"].add("%s-%s" % style)

        def _consume(st, style, qty):
            """一个 style 在 st 店每卖 1 件消耗的源（款,套系）→用量。"""
            rsets = rules_ok.get(style) or []
            if rsets:
                best = min(rsets, key=lambda z: sum(qt for _, qt in z))
                return [(comp, int(qt) * qty) for comp, qt in best]
            bm = _borrow_maps.get(st) or {}
            if style in bm:
                return [(bm[style], qty)]
            return [(style, qty)]

        _new_keys = set()
        for rr in flat:
            st = rr.get("store")
            if st not in _scope_by_store or rr.get("mode") != "zero_exploration":
                continue
            k = tuple(rr.get("key") or ())
            if ("%s-%s" % (k[0], k[1])).lower() in _scope_by_store[st] \
                    and int(rr.get("target") or 0) > 0:
                _new_keys.add(k)
        if _new_keys:
            _fixed = defaultdict(float)
            # 固定占用仍沿用 BS 侧现有在售占用口径（其它店既有在线不纳入本轮重分配）
            for rr in flat:
                if rr.get("store") != "BS":
                    continue
                k = tuple(rr.get("key") or ())
                if k in _new_keys:
                    continue
                nv = int(rr.get("now") or 0)
                if nv <= 0:
                    continue
                for src, q in _consume("BS", (k[0], k[1]), nv):
                    _fixed[(src[0], src[1], k[2])] += q
            _need = defaultdict(float)
            for k in _new_keys:
                for st2, rr in key_results[k]["rows"].items():
                    tv = int(rr.get("target") or 0)
                    if tv <= 0:
                        continue
                    for src, q in _consume(st2, (k[0], k[1]), tv):
                        _need[(src[0], src[1], k[2])] += q
            _ratio_by_key = {}
            for k in _new_keys:
                _rk = 1.0
                for st2, rr in key_results[k]["rows"].items():
                    old = int(rr.get("target") or 0)
                    if old <= 0:
                        continue
                    for src, q in _consume(st2, (k[0], k[1]), old):
                        sk = (src[0], src[1], k[2])
                        av = float((raw_panel.get(sk) or {}).get("total") or 0)
                        free = av - _fixed.get(sk, 0.0)
                        nv = _need.get(sk, 0.0)
                        if free <= 0:
                            _rk = 0.0
                        elif nv > free > 0:
                            _rk = min(_rk, free / nv)
                if _rk < 1.0:
                    _ratio_by_key[k] = max(0.0, _rk)
            if _ratio_by_key:
                print("[v34] 纳管衍生产品共享源库存不足：按尺码剩余可用削减 %d 个 Key（比例 %.2f~%.2f）"
                      % (len(_ratio_by_key), min(_ratio_by_key.values()), max(_ratio_by_key.values())), flush=True)
                for k, _rk in _ratio_by_key.items():
                    for st2, rr in key_results[k]["rows"].items():
                        if rr.get("target") is None:
                            continue
                        old = int(rr.get("target") or 0)
                        new_t = int(math.floor(old * _rk + 1e-9))
                        rr["target"] = new_t
                        rr["delta"] = new_t - int(rr.get("now") or 0)
                        rr["action"] = pool._v34_action(new_t, int(rr.get("now") or 0))
                        rr["shared_source_adjusted"] = "纳管衍生产品：其它在售已占源库存，按剩余比例 %.3f 削减" % _rk
                        rr["target_before_reconcile"] = old
                for fr in flat:
                    k = tuple(fr.get("key") or ())
                    if k in _ratio_by_key and fr.get("target") is not None:
                        rr2 = (key_results[k]["rows"].get(fr["store"]) or {})
                        fr["target"] = rr2.get("target")
                        fr["delta"] = rr2.get("delta")
                        fr["action"] = rr2.get("action")
                        fr["note"] = (str(fr.get("reason") or "") + "；" + str(rr2.get("shared_source_adjusted") or ""))

    # ---- 旧策略对照（仅读最近一份计划表，不改它） ----
    old_map, old_file = ({}, "")
    if compare_plan:
        old_map, old_file = _load_old_plan(PLAN_DIR)
    for rr in flat:
        old = old_map.get((rr["store"], tuple(rr["key"]))) if old_map else None
        rr["old_target"] = old["target"] if old and old.get("has_target") else None
        rr["old_now"] = old["now"] if old else None
        if rr["target"] is not None and rr["old_target"] is not None:
            rr["old_delta"] = rr["target"] - rr["old_target"]
        else:
            rr["old_delta"] = None

    # ---- 汇总 ----
    from collections import Counter  # noqa: PLC0415
    modes = Counter(r["mode"] for r in key_results.values())
    actions = Counter(r["action"] for r in flat)
    reasons = Counter(r["reason"].split(":")[0] for r in key_results.values()
                      if r["mode"] in ("trim_only", "blocked") or r["mode"] in ("out_of_range",))
    summary = dict(
        generatedAt=ts.strftime("%Y-%m-%d %H:%M:%S"),
        version="V3.4",
        stores=stores,
        ledger=ledger_path,
        live_now=bool(live_now),
        live_error=live_error,
        ledger_meta=lmeta,
        ledger_valid=ledger_valid,
        ledger_reason=ledger_reason,
        snapshots=snap,
        snapshot_spread_minutes=snap_spread_min,
        snapshot_ok=snapshot_ok,
        snapshot_reason=snapshot_reason,
        out_dir=str(out_dir),
        old_plan=old_file,
        keys=len(key_results),
        ledger_rows=len(flat),
        modes=dict(modes),
        actions=dict(actions),
        reasons=dict(reasons),
        totals=dict(
            old_target=sum((r["old_target"] or 0) for r in flat),
            new_target=sum((r["target"] or 0) for r in flat if r["target"] is not None),
            old_target_in_range=sum((r["old_target"] or 0) for r in flat
                                    if r["mode"] in ("store_demand", "trim_only")),
            new_target_in_range=sum((r["target"] or 0) for r in flat
                                    if r["mode"] in ("store_demand", "trim_only")),
            changed_rows=sum(1 for r in flat if r["action"] in ("补货", "降量", "清零")),
            now=sum((r["now"] or 0) for r in flat),
            zero_store_rows=sum(1 for r in flat if r.get("skc_status_row") in ("skc_zero", "size_zero", "skc_unknown")),
        ),
        snapshot_params=dict(
            ledger_max_age_days=ledger_max_age_days,
            max_snapshot_age_hours=max_snapshot_age_hours,
            max_snapshot_diff_minutes=max_snapshot_diff_minutes,
        ),
    )

    # ---- 落 JSON + XLSX（只写报告目录，不碰生产数据/配置） ----
    json_path = out_dir / ("v34_shadow_%s.json" % ts_s)
    keys_json = []
    for k, r in key_results.items():
        keys_json.append(dict(
            key="-".join(k),
            mode=r.get("mode"), reason=r.get("reason"),
            P=r.get("P"),
            G=str(r.get("G")) if r.get("G") is not None else None,
            U=str(r.get("U")) if r.get("U") is not None else None,
            D=str(r.get("D")) if r.get("D") is not None else None,
            R=r.get("R"), E=r.get("E"), B=r.get("B"), F=r.get("F"),
            positive_total=r.get("positive_total"), L=r.get("L"),
            rows={s: {kk: (str(vv) if isinstance(vv, Decimal) else vv)
                      for kk, vv in rv.items() if kk != "links"}
                  for s, rv in r.get("rows", {}).items()},
        ))
    json_path.write_text(
        json.dumps(dict(summary=summary, keys=keys_json, rows=flat),
                   ensure_ascii=False, indent=1, default=str),
        encoding="utf-8")

    xlsx_path = out_dir / ("V34对照_%s.xlsx" % ts_s)
    try:
        import openpyxl  # noqa: PLC0415
        from openpyxl.styles import Font  # noqa: PLC0415
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "V34明细"
        hdr = ["时间", "Key", "店铺", "模式", "原因", "SKC状态", "P", "G", "U", "D", "R", "E", "B",
               "F", "正销量已分", "L", "第一轮", "第二轮", "本店日均", "现量now", "可发上限own",
               "V34目标", "差额", "动作", "旧目标", "旧目标对比", "重复链接", "链接数", "卖家SKU"]
        ws.append(hdr)
        for r in flat:
            k = "-".join(str(x).upper() for x in r["key"])
            links = r.get("links") or []
            ws.append([
                summary["generatedAt"], k, r["store"], r["mode"], r["reason"], r.get("skc_status_row") or "",
                r.get("P"), r.get("G"), r.get("U"), r.get("D"), r.get("R"), r.get("E"), r.get("B"),
                r.get("F"), r.get("positive_total"), r.get("L"), r.get("round1"), r.get("round2"),
                r.get("d"), r.get("now"), r.get("own"), r.get("target"), r.get("delta"), r.get("action"),
                r.get("old_target"), r.get("old_delta"), r.get("duplicate_links"), len(links),
                ",".join(x.get("seller", "") for x in links),
            ])
        for c in ws[1]:
            c.font = Font(bold=True)
        ws.freeze_panes = "A2"
        ws2 = wb.create_sheet("池子汇总")
        ws2.append(["时间", "Key", "模式", "原因", "P", "G", "U", "D", "R", "E", "B", "F",
                    "正销量第一轮", "L", "参与店", "旧目标合计"])
        for k in sorted(key_results):
            res = key_results[k]
            oldsum = sum((r.get("old_target") or 0) for r in flat
                         if tuple(r["key"]) == tuple(k) and r.get("old_target") is not None)
            ws2.append([summary["generatedAt"], "-".join(str(x).upper() for x in k), res["mode"], res["reason"],
                        res.get("P"), str(res.get("G")) if res.get("G") is not None else None,
                        str(res.get("U")) if res.get("U") is not None else None,
                        str(res.get("D")) if res.get("D") is not None else None,
                        res.get("R"), res.get("E"), res.get("B"), res.get("F"),
                        res.get("positive_total"), res.get("L"), ",".join(sorted(res["rows"])), oldsum])
        for c in ws2[1]:
            c.font = Font(bold=True)
        # summary sheet
        ws3 = wb.create_sheet("摘要")
        for k, v in summary.items():
            if isinstance(v, dict):
                ws3.append([k, json.dumps(v, ensure_ascii=False, default=str)])
            else:
                ws3.append([k, str(v)])
        wb.save(xlsx_path)
    except Exception as exc:  # noqa: BLE001
        print("[v34] ⚠ 写 xlsx 失败：%s" % str(exc)[:160])
        xlsx_path = None

    summary["json"] = str(json_path)
    summary["xlsx"] = str(xlsx_path) if xlsx_path else ""
    # 把带路径的 summary 更新进 json
    try:
        data_j = json.loads(json_path.read_text(encoding="utf-8"))
        data_j["summary"] = summary
        json_path.write_text(json.dumps(data_j, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    summary["_key_results"] = key_results
    summary["_flat"] = flat

    if verbose:
        print("[v34] %s | 快照: %s" % (summary["generatedAt"], summary["snapshot_reason"]))
        print("[v34] 台账: %s | valid=%s %s | rows=%s" % (Path(ledger_path).name if ledger_path else "(none)",
                                                          ledger_valid, ledger_reason, lmeta.get("rows")))
        print("[v34] Key %d / 行 %d | 模式 %s | 动作 %s" % (summary["keys"], summary["ledger_rows"],
                                                          dict(modes), dict(actions)))
        print("[v34] 目标合计: now=%d 旧=%d 新=%d" % (summary["totals"]["now"],
                                                     summary["totals"]["old_target"],
                                                     summary["totals"]["new_target"]))
        print("[v34] 报告: %s" % xlsx_path)
        print("[v34] JSON: %s" % json_path)
    return summary


def main(argv=None) -> int:
    import argparse  # noqa: PLC0415
    ap = argparse.ArgumentParser(description="SHEIN V3.4 只读离线对照（不刷新/不下发/不推送）")
    ap.add_argument("--stores", default="BD,BAN,BS,BE")
    ap.add_argument("--store-daily", default="auto")
    ap.add_argument("--out", default="")
    ap.add_argument("--pool-config", default="")
    ap.add_argument("--rules", default="")
    ap.add_argument("--ledger-max-age-days", type=int, default=DEFAULT_LEDGER_MAX_AGE_DAYS)
    ap.add_argument("--max-snapshot-age-hours", type=float, default=DEFAULT_MAX_SNAPSHOT_AGE_HOURS)
    ap.add_argument("--max-snapshot-diff-minutes", type=float, default=DEFAULT_MAX_SNAPSHOT_DIFF_MINUTES)
    ap.add_argument("--no-compare-plan", action="store_true")
    a = ap.parse_args(argv)
    stores = [s.strip().upper() for s in a.stores.split(",") if s.strip()]
    s = run_offline(stores, ledger=a.store_daily, out_dir=(a.out or None),
                    pool_config=a.pool_config, rules_path=a.rules,
                    ledger_max_age_days=a.ledger_max_age_days,
                    max_snapshot_age_hours=a.max_snapshot_age_hours,
                    max_snapshot_diff_minutes=a.max_snapshot_diff_minutes,
                    compare_plan=not a.no_compare_plan)
    return 0 if s.get("keys", 0) >= 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
