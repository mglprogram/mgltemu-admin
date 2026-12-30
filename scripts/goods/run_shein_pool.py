# -*- coding: utf-8 -*-
"""run_shein_pool.py — SHEIN 四店「池子分配」pipeline（用户 2026-11-14 口径）

和 `run_shein_stock.py`（单店）的区别：**先把四家店的计划都算出来，再统一分池子，
最后逐店下发** —— 避免「同一款在四家店同时被清零」，也避免「四家各按仓内全量挂」的超卖。

    ① refresh  刷库存源（跟单店同一个函数）
    ② plan     逐店 build()（v1/v2 照旧算法，只取「需求」）
    ③ alloc    分池：在途豁免 → 保活分摊 / 降到配额 / 单款优先（见 shein_pool.py）
    ④ apply    逐店下发：OVERWRITE 0（清零）/ SUB（降到配额）/ ADD（补货）
    ⑤ report   回读校验 + 清零台账 + 补货预警 + 可选推飞书

用法：
    python scripts\\goods\\run_shein_pool.py --stores BD,BAN,BS,BE            # 只看
    python scripts\\goods\\run_shein_pool.py --stores BD,BAN,BS,BE --apply    # 真下发
    ... --skip-pw-refresh --push
    ... --pool-config config\\shein_pool.json
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "goods"))
sys.path.insert(0, str(ROOT / "scripts"))

import shein_stock_api as api        # noqa: E402
import shein_stock_sync as sync      # noqa: E402
import shein_pool as pool            # noqa: E402
import run_shein_stock as rs         # noqa: E402

OUT_DIR = Path(r"D:\together\全托管\SHEIN")
BANDS = "3:1,7:2,inf:3"


def _disp(store: str, seller: str) -> str:
    """飞书推送里显示带店铺前缀的商家SKU（2026-11-27 用户要求）。

    新上架的组合款在 SHEIN 后台就叫 102105-6SetA-S（没带 BS-），而老款是
    BS-102303-6SetA1.1-XL —— 同一条消息里两种写法看着像漏了前缀。
    这里只影响**显示**，下发用的是平台SKU（skuCode），不受影响。
    """
    s = str(seller or "")
    pre = str(store or "").upper() + "-"
    return s if s.upper().startswith(pre) else (pre + s if s else s)


def write_xlsx(acts: list, pool_rows: list, path: Path) -> Path:
    import openpyxl
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "分配"
    ws.append(["店", "动作", "商家SKU", "平台SKU", "可售天数", "日均", "本店日均",
               "仓内池子", "线上现有", "目标", "增量", "模式", "说明"])
    for x in acts:
        d = (x["target"] or 0) - (x["now"] or 0)
        ws.append([x["store"], x["action"], x["seller"], x["sku"], x.get("days"),
                   round(x.get("daily") or 0, 2), round(x.get("store_daily") or 0, 2),
                   x.get("total"), x["now"], x["target"], d, x.get("mode"), x.get("note")])
    for w, col in zip((7, 8, 26, 18, 10, 9, 10, 10, 10, 8, 8, 11, 66),
                      ws.iter_cols(min_row=1, max_row=1)):
        ws.column_dimensions[col[0].column_letter].width = w

    ws2 = wb.create_sheet("池子")
    ws2.append(["款-变体-尺码", "域", "参与店(优先级)", "池子", "在途", "全渠道日均",
                "ETA(天)", "可售天数", "模式", "说明"])
    for r in pool_rows:
        k = r["key"]
        ws2.append(["-".join(str(x).upper() for x in k), r["domain"], r["stores"],
                    r["pool"], r["transit"], r["daily_all"], r.get("eta"),
                    r["days"], r["mode"], r["note"]])
    for col in ws2.columns:
        ws2.column_dimensions[col[0].column_letter].width = 16
    ws2.column_dimensions["A"].width = 30
    ws2.column_dimensions["J"].width = 70
    for w in (ws, ws2):
        for c in w[1]:
            c.font = Font(bold=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _v34_link_targets(rr: dict) -> dict:
    """把 V3.4 的店铺级目标 q 拆到该店同码的多条链接（共享一个店铺配额）。"""
    links = [l for l in (rr.get("links") or []) if not l.get("skip") and not l.get("downlisted")]
    if not links:
        return {}
    q = rr.get("target")
    if q is None:
        return {}
    q = max(0, int(q))
    if len(links) == 1:
        return {links[0]["seller"]: q}
    # 多链接：强制 zero 的链接 0；其余按现量比例最大余数法，权重全 0 则给排序第一的链接
    active = [l for l in links if not l.get("forced_zero")]
    out = {l["seller"]: 0 for l in links}
    if not active or q <= 0:
        return out
    if len(active) == 1:
        out[active[0]["seller"]] = q
        return out
    nows = {l["seller"]: max(0, int(l.get("now") or 0)) for l in active}
    total_now = sum(nows.values())
    if total_now <= 0:
        out[sorted(active, key=lambda l: l["seller"])[0]["seller"]] = q
        return out
    raw = {s: q * nows[s] / total_now for s in nows}
    for s in nows:
        out[s] = int(math.floor(raw[s]))
    rem = q - sum(out[s] for s in nows)
    for s in sorted(nows, key=lambda x: (-(raw[x] - math.floor(raw[x])), x))[:max(0, rem)]:
        out[s] += 1
    return out


def apply_v34_overlay(acts: list, key_results: dict, verbose: bool = True) -> list:
    """把 V3.4 的 Key 结果合并进旧计划行。

    · store_demand / trim_only：V3.4 目标覆盖旧目标（含旧计划漏掉的零销量行）
    · be_inventory：BE 3 开头款「有库存就加」（own×be_ratio），同样覆盖/补行
    · stockout / forced_zero：目标 0（hold/pin0 依然强制零）
    · blocked：只读离线认定的数据缺失 → 撤掉旧动作，target=now/不动，不写库
    · out_of_range / skip_only：保留旧路径结果（skip/下架仍不写）
    """
    _overlay_modes = ("store_demand", "trim_only", "be_inventory", "zero_exploration", "new_skc_ratio")
    idx = {}
    for st, a in enumerate(acts):
        k = a.get("key") or sync.norm_key(a.get("seller") or "")
        a["key"] = tuple(k) if k else None
        idx[(a["store"], a.get("seller"))] = a
    seen = set(idx)
    changed = 0
    for x in acts:
        k = x.get("key")
        res = key_results.get(tuple(k)) if k else None
        if not res:
            continue
        mode = res.get("mode")
        rr = (res.get("rows") or {}).get(x["store"])
        if not rr:
            continue
        if mode in _overlay_modes:
            tmap = _v34_link_targets(rr)
            if x["seller"] not in tmap:
                continue
            tgt = int(tmap[x["seller"]])
            now_v = int((next((l for l in rr.get("links") or [] if l["seller"] == x["seller"]), {}) or {}).get("now") or x["now"])
            x.update(now=now_v, target=tgt, action=pool._action(tgt, now_v),
                     mode="v34_" + mode,
                     note="V3.4 %s：%s；P=%s D=%s B=%s F=%s L=%s d=%s" % (
                         mode, res.get("reason"), res.get("P"),
                         ("%.4f" % res["D"]) if res.get("D") is not None else "-",
                         res.get("B"), res.get("F"), res.get("L"), rr.get("d")))
            changed += 1
        elif mode == "blocked":
            x.update(target=x["now"], action="不动", mode="v34_blocked",
                     note="V3.4 blocked：%s（不自动写入）" % res.get("reason"))
        elif mode in ("stockout", "forced_zero"):
            ln = next((l for l in (rr.get("links") or []) if l.get("seller") == x["seller"]), {}) or {}
            now_v = int(ln.get("now") if ln.get("now") is not None else (rr.get("now") if rr.get("now") is not None else x["now"]))
            x.update(now=now_v, target=0, action=pool._action(0, now_v),
                     mode="v34_" + mode, note="V3.4 %s：%s" % (mode, res.get("reason")))
            changed += 1
        # out_of_range / skip_only：保留旧计划行

    # 补上旧 build 没产出的行：V3.4 主模式恢复的零销量行、以及 hold/stockout 需要写的行
    for k, res in key_results.items():
        mode = res.get("mode")
        if mode not in ("store_demand", "trim_only", "be_inventory", "zero_exploration", "new_skc_ratio", "stockout", "forced_zero"):
            continue
        for st, rr in (res.get("rows") or {}).items():
            tmap = _v34_link_targets(rr) if mode in ("store_demand", "trim_only", "be_inventory", "zero_exploration", "new_skc_ratio", "stockout", "forced_zero") else {}
            for l in rr.get("links") or []:
                if l.get("skip") or l.get("downlisted"):
                    continue
                s = l["seller"]
                if (st, s) in seen:
                    continue
                if mode == "forced_zero":
                    tgt = 0
                elif mode == "stockout":
                    tgt = 0
                else:
                    if s not in tmap:
                        continue
                    tgt = int(tmap[s])
                now_v = int(l.get("now") or 0)
                act = pool._action(tgt, now_v)
                if act == "不动":
                    continue
                try:
                    sd = float(rr.get("d")) if rr.get("d") not in (None, "") else None
                except (TypeError, ValueError):
                    sd = None
                acts.append(dict(
                    store=st, seller=s, sku=l.get("sku") or "", wh=l.get("wh") or l.get("whcode") or "",
                    now=now_v, target=tgt, action=act, mode="v34_" + mode,
                    note="V3.4 补入旧计划未含行：%s P=%s D=%s B=%s F=%s" % (
                        res.get("reason"), res.get("P"),
                        ("%.4f" % res["D"]) if res.get("D") is not None else "-",
                        res.get("B"), res.get("F")),
                    days=("" if res.get("D") is None else "%.4f" % res["D"]),
                    total=res.get("P"), daily=0, store_daily=sd, key=tuple(k)))
                seen.add((st, s))
                changed += 1
    if verbose:
        print("[v34] 叠加到生产计划：改动/新增 %d 行" % changed, flush=True)
    return acts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SHEIN 四店池子分配（refresh → plan → alloc → apply → report）")
    ap.add_argument("--stores", default="BD,BAN,BS,BE")
    ap.add_argument("--export", default="api",
                    help="名单来源：api（默认，用 OpenAPI 生成的导出等价表，新上架自动纳入）"
                         " / auto（Downloads 里最新官方导出） / 具体 xlsx 路径")
    ap.add_argument("--policy", default="v2", choices=["v1", "v2"])
    ap.add_argument("--store-daily", default="auto")
    ap.add_argument("--pool-config", default="", help="池子配置（默认 config/shein_pool.json）")
    ap.add_argument("--force-zero", default="", help="手工点名清零（逗号分隔）")
    ap.add_argument("--min-listing", type=float, default=5.0)
    ap.add_argument("--z-abc", default="1.88,1.65,1.28",
                    help="按本店 ABC 分档的服务水平系数 z（A,B,C），默认 1.88/1.65/1.28")
    ap.add_argument("--lead-days", type=float, default=45.0,
                    help="没有头程 ETA 时的交期兜底（天）")
    ap.add_argument("--share", type=float, default=1.0)
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--skip-pw-refresh", action="store_true")
    ap.add_argument("--out", default="", help="产出目录（默认 D:\\together\\全托管\\SHEIN\\池子分配）")
    ap.add_argument("--apply", action="store_true", help="真下发（不给就是 dry-run）")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--strategy", default="v34", choices=["old", "v34"],
                    help="v34（默认，正式口径）= 旧路径 + V3.4 叠加；old = 完全旧策略回退")
    ap.add_argument("--v34-offline", action="store_true",
                    help="V3.4 只读离线对照（不刷新/不下发/不推送；不可与 --apply/--push 同用）")
    ap.add_argument("--v34-max-age-days", type=int, default=3,
                    help="V3.4 台账业务日期最大有效期（天），默认 3")
    ap.add_argument("--v34-max-snapshot-hours", type=float, default=8.0,
                    help="V3.4 快照最大时效（小时），默认 8")
    ap.add_argument("--v34-max-snapshot-diff-minutes", type=float, default=360.0,
                    help="V3.4 最大快照时差（分钟），默认 360")
    a = ap.parse_args(argv)

    cfg = pool.load_config(a.pool_config)
    if not cfg.get("enabled", True):
        print("[pool] 配置 enabled=false —— 请改用 run_shein_stock.py 逐店跑")
        return 0
    stores = [s.strip().upper() for s in a.stores.split(",") if s.strip()]
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    out_dir = Path(a.out) if a.out else OUT_DIR / "池子分配"
    if a.v34_offline:
        if a.apply or a.push:
            print("[v34] --v34-offline 是只读离线对照，不能与 --apply/--push 同用", flush=True)
            return 2
        import shein_v34_shadow as v34  # noqa: PLC0415
        v34.run_offline(stores, ledger=a.store_daily,
                        out_dir=(str(out_dir) if a.out else None),
                        pool_config=(a.pool_config or ""),
                        ledger_max_age_days=a.v34_max_age_days,
                        max_snapshot_age_hours=a.v34_max_snapshot_hours,
                        max_snapshot_diff_minutes=a.v34_max_snapshot_diff_minutes)
        return 0
    print("[pool] stores=%s policy=%s apply=%s min_keep=%s 保活线 ETA<=%s天"
          % (",".join(stores), a.policy, a.apply, cfg.get("min_keep"),
             cfg.get("eta_keep_days")), flush=True)

    # ---- ① refresh ----
    if a.no_refresh:
        print("[① refresh] 跳过（--no-refresh）")
    else:
        st = sync.refresh(skip_pw=a.skip_pw_refresh)
        print("[① refresh] done: %s" % sync.data_ages())
        # 用户 2026-11-24：帕沃尔只允许抓 博盈通豪2（14450）；账号不对/抓取失败时
        # 脚本已推飞书告警。这里**直接终止本轮**，不再用旧快照去改线上库存
        # （拿过期仓内去清零/补货是最危险的失败方式）。
        if (st or {}).get("帕沃尔", 0) != 0:
            print("[① refresh] ✗ 帕沃尔刷新失败 → 本轮不改库存（已推飞书告警）", flush=True)
            return 3

    ledger = a.store_daily
    if ledger == "auto":
        p = rs.find_ledger()
        ledger = str(p) if p else ""
        print("[台账] 自动选用 %s" % (p.name if p else "(没找到)"))
    if a.policy == "v2" and not ledger:
        print("[② plan] ⚠ v2 需要库存管理表，本次退回 v1")

    panel = sync.load_panel()
    comps = pool.component_styles()
    forced = [x.strip() for x in a.force_zero.split(",") if x.strip()]

    # ---- ② plan（逐店）----
    plans: dict[str, dict] = {}
    # 用 OpenAPI 生成的「导出等价表」时，最多允许 shein-goods.json 旧 30 小时；
    # 超龄（比如 OnSale 任务挂了）就回落到官方导出的 xlsx，绝不拿隔夜甚至隔天的名单硬跑。
    api_fallback = False
    for st in stores:
        export = a.export
        if export == "api":
            try:
                import build_export_api as bea   # noqa: PLC0415
                rc_gen = bea.main(["--store", st, "--max-age-hours", "30"])
            except Exception as e:               # noqa: BLE001
                print("[② plan %s] ⚠ 生成 API 导出表失败：%s" % (st, str(e)[:120]))
                rc_gen = 1
            ep = ROOT / "data" / "shein-export" / ("merchant-stock-export-%s-api.xlsx" % st)
            if rc_gen != 0 or not ep.exists():
                print("[② plan %s] API 名单不可用 → 回落到官方导出" % st, flush=True)
                api_fallback = True
                export = "auto"
            else:
                export = str(ep)
        if export == "auto":
            try:
                ep = rs.find_export(st)
            except BaseException:      # noqa: BLE001  主体不匹配时 find_export 内部已兜
                ep = None
            if not ep:
                print("[② plan %s] ⚠ Downloads 里没有该店的 merchant-stock-export，跳过" % st)
                continue
            export = str(ep)
        print("[② plan %s] 导出 %s" % (st, Path(export).name), flush=True)
        res = sync.build(export, st, 1.0, 50.0, 1.0, sync.parse_bands(BANDS),
                         1.0, 5.0, True, a.share, 2.0, ledger, "总销售表", a.policy,
                         a.lead_days, 3.0, 1.65, (7.0, 3.0, 1.0), (0.2, 0.5),
                         a.min_listing, True, 1.3, 0.7, 1.4, 0.7, True, "",
                         True, forced, True,
                         tuple(float(x) for x in a.z_abc.split(",")))
        plans[st] = dict(zero=res[0], topup=res[1], ok=res[2], noinfo=res[3],
                         decisions=res[4], alerts=res[5])
        print("[② plan %s] 清零候选 %d / 补货 %d / 达标 %d / 无数据 %d / 预警 %d"
              % (st, len(res[0]), len(res[1]), len(res[2]), len(res[3]), len(res[5])), flush=True)
    if not plans:
        print("[pool] 没有任何店铺跑出计划，结束")
        return 0

    # ---- ③ alloc（分池）----
    rows_by_store = {st: p["decisions"] for st, p in plans.items()}
    eta = sync.load_eta()
    # TEMU 三店日均（≤1天时先给 TEMU 留量，SHEIN 让货）
    prio = {}
    if ledger:
        for tier in cfg.get("priority_tiers") or []:
            name = str(tier.get("name") or "?")
            sts = tuple(tier.get("stores") or ())
            try:
                d = sync.load_temu_daily(ledger, sts)
            except Exception as e:  # noqa: BLE001
                print("[pool] ⚠ 读 %s 日均失败（按 0 处理）：%s" % (name, e))
                d = {}
            prio[name] = d
            print("[pool] 优先级 %s：%d 个「款-尺码」（%s）"
                  % (name, len(d), ",".join(sts)), flush=True)
    alloc, pool_rows = pool.allocate(rows_by_store, panel, cfg, comps, eta=eta, prio=prio)
    modes = defaultdict(int)
    for r in pool_rows:
        modes[r["mode"]] += 1
    print("[③ alloc] 池子 %d 个：%s" % (len(pool_rows), dict(modes)), flush=True)

    # 组装动作：优先用池子分配结果，面板查不到的（无库存兜底）沿用单店结论
    acts: list[dict] = []
    for st, plan in plans.items():
        seen = set()
        for r in plan["decisions"]:
            sku = r["sku"]
            if sku in seen:
                continue
            seen.add(sku)
            got = alloc.get((st, sku))
            if not got:
                continue
            acts.append(dict(store=st, seller=r["seller"], sku=sku,
                             wh=got.get("wh") or r.get("wh"), now=int(r.get("now") or 0),
                             target=got["target"], action=got["action"], mode=got["mode"],
                             note=got["note"], days=r.get("days"), total=r.get("total"),
                             daily=r.get("daily"), store_daily=r.get("store_daily")))
        legacy = {}
        for z in plan["zero"]:
            legacy[z["sku"]] = dict(target=0, action="清零", mode="legacy",
                                    note=z.get("rule") or "可售<=1天（池子外兜底）")
        for t in plan["topup"]:
            legacy[t["sku"]] = dict(target=t["target"], action="补货", mode="legacy",
                                    note=t.get("rule") or "池子外兜底")
        for r in list(plan["zero"]) + list(plan["topup"]):
            sku = r["sku"]
            if sku in seen:
                continue
            seen.add(sku)
            f = legacy[sku]
            acts.append(dict(store=st, seller=r["seller"], sku=sku, wh=r.get("wh"),
                             now=int(r.get("now") or 0), target=f["target"],
                             action=f["action"], mode=f["mode"], note=f["note"],
                             days=r.get("days"), total=r.get("total"),
                             daily=r.get("daily"), store_daily=r.get("store_daily")))

    if a.strategy == "v34":
        import shein_v34_shadow as v34  # noqa: PLC0415
        print("[③ V3.4] 刷新后实时线上可用重算 V3.4（只读快照，不写库存）", flush=True)
        vres = v34.run_offline(stores, ledger=ledger, pool_config=a.pool_config or "",
                               live_now=True, snapshot_suffix="_live", verbose=True)
        if vres.get("live_error"):
            print("[③ V3.4] ✗ 实时线上库存查询失败：%s → 本轮不写库存" % vres["live_error"], flush=True)
            return 3
        acts = apply_v34_overlay(acts, vres["_key_results"], verbose=True)
        # 零销量探索台账：plan 前做 7 天复核（有销量转 V3.4 / 无销量有曝光保留50% / 无曝光降到1件）
        # 复核结果在下一轮重算里体现；本轮先记录探索起始/更新目标。
        try:
            import shein_zero_explore_ledger as zel  # noqa: PLC0415
            zsales, zexpo = zel.build_review_inputs()
            zrev = zel.review_exploration(sales_by_key=zsales, exposure_by_key=zexpo)
            if zrev:
                print("[③ 零销量探索] 7天复核 %d 条：%s"
                      % (len(zrev), dict(__import__("collections").Counter(zrev.values()))), flush=True)
            zrows = [dict(store=x["store"], key=x.get("key"), seller=x["seller"], sku=x["sku"],
                          target=x["target"], now=x["now"])
                     for x in acts if str(x.get("mode", "")).startswith("v34_zero_exploration")]
            if zrows:
                zrec = zel.record_exploration(zrows)
                print("[③ 零销量探索] 台账记录：新增 %d / 更新 %d / 共 %d"
                      % (zrec["added"], zrec["updated"], zrec["total"]), flush=True)
        except Exception as e:  # noqa: BLE001
            print("[③ 零销量探索] ⚠ 台账处理失败：%s" % str(e)[:140], flush=True)
    else:
        print("[③ alloc] --strategy old：完全沿用旧策略，不叠加 V3.4", flush=True)

    cnt = defaultdict(int)
    for x in acts:
        cnt[x["action"]] += 1
    print("[③ alloc] 待执行 %d 条：%s" % (len(acts), dict(cnt)), flush=True)
    for x in sorted(acts, key=lambda y: (y["store"], y["action"], y["seller"])):
        if x["action"] == "不动":
            continue
        print("   %-3s %-4s %-24s %4d → %4d  [%s] %s"
              % (x["store"], x["action"], x["seller"], x["now"], x["target"],
                 x["mode"], (x["note"] or "")[:60]), flush=True)
    plan_file = write_xlsx(acts, pool_rows, out_dir / ("池子分配_%s.xlsx" % ts))
    print("[③ alloc] 计划表 → %s" % plan_file)

    results: dict[tuple, list] = {}
    live: dict[str, dict] = {}

    # ---- ④ apply ----
    if not a.apply:
        print("[④ apply] dry-run（加 --apply 才提交）")
    else:
        todo = defaultdict(lambda: defaultdict(list))
        for x in acts:
            if x["action"] == "清零":
                todo[x["store"]]["OVERWRITE"].append(
                    dict(sku=x["sku"], warehouse=x["wh"], quantity=0, reason="池子分配：清零"))
            elif x["action"] == "降量":
                todo[x["store"]]["SUB"].append(
                    dict(sku=x["sku"], warehouse=x["wh"], quantity=x["now"] - x["target"],
                         reason="池子分配：降到配额"))
            elif x["action"] == "补货":
                todo[x["store"]]["ADD"].append(
                    dict(sku=x["sku"], warehouse=x["wh"], quantity=x["target"] - x["now"],
                         reason="池子分配：补货"))
        for st in [s for s in stores if s in todo]:
            for typ, rows in todo[st].items():
                if not rows:
                    continue
                r = api.change(rows, st, typ, apply=True,
                               expand_wh=(typ in ("OVERWRITE", "SUB")))
                results[(st, typ)] = r
                ok_n = sum(1 for x in r if x["ok"])
                print("[④ apply %s] %s 提交 %d 成功 %d 失败 %d"
                      % (st, typ, len(r), ok_n, len(r) - ok_n), flush=True)
                for x in r:
                    if not x["ok"]:
                        print("   FAIL %s %s %s" % (x["sku"], x["code"], x["msg"]))

    # ---- ⑤ report：回读 + 台账 + 预警 ----
    def _hit(u, x) -> bool:
        """回读是否达标 —— 按「动作方向」判，别用严格相等（2026-11-17）。

        SHEIN 可用会被新订单即时锁定，挂上 1 件下一秒就可能变 0；ADD 是异步的，
        两次 ADD 还可能叠加成比目标多 1。所以：
          · target=0 → 必须 0
          · 补货（target>now）→ 可用 >= target，或缺口 <= max(2, 5%)
          · 降量（target<now）→ 可用 <= target，或超出 <= max(2, 5%)
        """
        t, nowv = int(x.get("target") or 0), int(x.get("now") or 0)
        u = int(u or 0)
        tol = max(2, int(abs(t) * 0.05))
        if t == 0:
            return u == 0
        if t > nowv:
            return u >= t or (t - u) <= tol
        return u <= t + tol

    touched = [x for x in acts if x["action"] != "不动"]
    bad = 0
    if touched:
        for attempt in range(1, 4):
            bad = 0
            for st in {x["store"] for x in touched}:
                rows = [x for x in touched if x["store"] == st]
                got = api.query([x["sku"] for x in rows], st) if a.apply else {}
                live.update({"%s|%s" % (st, k): v for k, v in (got or {}).items()})
                if not a.apply:
                    continue
                for x in rows:
                    u = (got.get(x["sku"]) or {}).get("usable")
                    if not _hit(u, x):
                        bad += 1
            print("[⑤ report] 回读第 %d 轮：未达标 %d" % (attempt, bad), flush=True)
            if bad == 0 or not a.apply or attempt == 3:
                break
            time.sleep(20)
        if a.apply:
            for st in {x["store"] for x in touched}:
                rows = [x for x in touched if x["store"] == st]
                print("[⑤ report %s] 逐行：" % st)
                for x in rows:
                    u = (live.get("%s|%s" % (st, x["sku"])) or {}).get("usable")
                    print("   %-24s 可用%-5s 期望%-6s %s"
                          % (x["seller"], u, x["target"], "✓" if _hit(u, x) else "✗"))

    if a.apply:
        for st in plans:
            zs = [x for x in acts if x["store"] == st and x["action"] == "清零"
                  and (x["now"] or 0) > 0 and (results.get((st, "OVERWRITE")) or [])]
            if not zs:
                continue
            ok_skus = {x["sku"] for x in (results.get((st, "OVERWRITE")) or []) if x["ok"]}
            rows_ok = [dict(seller=x["seller"], sku=x["sku"], wh=x["wh"],
                            now=x["now"], days=x.get("days"), daily=x.get("daily"),
                            total=x.get("total"), rule=x.get("note"))
                       for x in zs if x["sku"] in ok_skus]
            conf = {x["sku"] for x in rows_ok
                    if (live.get("%s|%s" % (st, x["sku"])) or {}).get("usable") == 0}
            if rows_ok:
                ad, up, tot = sync.record_clear(st, rows_ok, confirmed=conf)
                print("[⑤ report %s] 清零台账：新增 %d / 更新 %d / 共 %d（回读确认 %d）"
                      % (st, ad, up, tot, len(conf)))
        try:
            import subprocess
            subprocess.call([sys.executable,
                             str(ROOT / "scripts" / "goods" / "build_presale_watch.py")])
        except Exception as e:  # noqa: BLE001
            print("[⑤ report] ⚠ 面板 JSON 重建失败：%s" % e)

    alerts = []
    for st, p in plans.items():
        for x in p["alerts"]:
            alerts.append(dict(x, seller="%s:%s" % (st, x["seller"])))
    out = sync.save_alerts(alerts, str(out_dir / ("补货预警_%s.xlsx" % ts)))
    if out:
        print("[⑤ report] 补货预警 %d 条 → %s" % (len(alerts), out))

    # 只有「真的改动了线上」才推送：清零候选里大量是线上本来就 0 的行（不动）
    changed = [x for x in acts if x["action"] in ("补货", "降量")
               or (x["action"] == "清零" and (x["now"] or 0) > 0)]
    if a.push and changed:
        ns = argparse.Namespace(store="+".join(stores), alert_days=2.0)
        zero = [x for x in acts if x["action"] == "清零"]
        topup = [x for x in acts if x["action"] == "补货"]
        trim = [x for x in acts if x["action"] == "降量"]
        zero_p = [dict(seller=_disp(x["store"], x["seller"]), days=x.get("days"), now=x["now"])
                  for x in zero]
        topup_p = [dict(seller=_disp(x["store"], x["seller"]), delta=x["target"] - x["now"],
                         target=x["target"], now=x["now"]) for x in topup + trim]
        ok, why = sync.push_summary(ns, zero_p, topup_p, alerts, a.apply)
        print("[⑤ report] 推送 %s %s" % ("OK" if ok else "FAIL", why))
    elif a.push:
        print("[⑤ report] 无改动，跳过推送（预警 %d 条已落表）" % len(alerts))

    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
