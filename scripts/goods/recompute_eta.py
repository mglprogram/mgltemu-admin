# -*- coding: utf-8 -*-
"""recompute_eta.py —— 用**新的头程口径**重算 shipment-track.json 的「预测/上架」，不重新抓数。

为什么要这个脚本
----------------
`fetch_shipment_track.py` 要连领星 OMS + 恒信/乐航查件，跑一次几分钟且依赖网络。
改了「到港 → 送仓上架」口径之后，只想把**已有快照**按新口径重算一遍，
不重抓（也免得抓数过程中接口抖动导致整份文件缺行）。

口径（用户 2026-11-18，见 config/headmile_eta.json + headmile_eta.py）
--------------------------------------------------------------------
    上架日 = 到港日所在周的**下一周**、该渠道固定送仓星期那一天
             美森 → 周六 · 以星 → 周二 · 盐田 → 周五
    被查验（海关/国内）→ 至少 14 天放行，从查验日（或放行日）起算再排送仓
    没有到港节点 → 保持原值（OMS 预计到货 / 帕沃尔下单 + 渠道天数）
    已上架（shelfTime 有值）→ 保持原值

用法
----
    python scripts/goods/recompute_eta.py            # 只看会变多少（dry-run）
    python scripts/goods/recompute_eta.py --apply    # 写回 JSON
    python scripts/goods/recompute_eta.py --apply --limit-print 20
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_JSON = ROOT / "temu-admin" / "public" / "data" / "shipment-track.json"
sys.path.insert(0, str(Path(__file__).resolve().parent))

import headmile_eta as HE  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

ON_SHELF = (3, 4, 5)          # 已收货 / 已上架 / 已取消：不再算超期


def _d(s) -> date | None:
    t = str(s or "").strip()[:10]
    if not t:
        return None
    try:
        return datetime.strptime(t, "%Y-%m-%d").date()
    except ValueError:
        return None


def samples_from_doc(doc: dict, cfg: dict) -> list[dict]:
    """从快照里挑「到港 → 送仓」的实测样本：真的到港 + 已入库 + 轨迹里没有查验。

    ⚠ 快照只留「在途/待催」，已上架满 3 天的早被 prune 清掉，所以这里样本通常很少；
    真正的样本量要靠 fetch_shipment_track.py 那次全量抓取（180 天窗口）。
    """
    out = []
    for r in doc.get("rows") or []:
        if str(r.get("source") or "") != "帕沃尔头程":
            continue
        arrive = _d(r.get("arriveDate"))
        if not arrive or "forecast" in str(r.get("arriveSource") or ""):
            continue
        wh = _d(r.get("shelfTime"))
        traces = ((r.get("logistics") or {}).get("traces")) or []
        days = HE.lead_days_of(arrive, wh, traces, cfg)
        if days is None:
            continue
        out.append({"channel": str(r.get("channel") or ""), "days": days})
    return out


def refresh_arrive(doc: dict) -> list[dict]:
    """用**快照里已有的轨迹**重算每行的到港日 / 预报作废标记，不重新抓数。

    ★ 2026-11-19 加：`arrive_of` 的规则变了（查验作废、ETA 节点也算预报、连字符日期），
      只想把这些修正套到现有快照上，不值得为它跑一次 25 分钟的全量抓取
      （还要连领星 + 恒信 + 乐航，接口本来就爱抖）。

    只改到港相关的三个字段：
      arriveDate / arriveSource / arriveVoided
    以及因为到港日变化而失效的 predictedShelf（交给 recompute 重算）。
    真实到港（kind == "track"）**不覆盖** —— 那是事实，不是预测。
    """
    import fetch_shipment_track as FST   # 同目录，规则只维护一份

    touched: list[dict] = []
    for r in doc.get("rows") or []:
        if _d(r.get("shelfTime")):
            continue                       # 已上架的不动
        traces = ((r.get("logistics") or {}).get("traces")) or []
        if not traces:
            continue
        old_arrive = str(r.get("arriveDate") or "")[:10]
        old_voided = bool(r.get("arriveVoided"))
        arrive, kind = FST.arrive_of(traces)
        if kind == "track":
            new_arrive, new_src, new_voided = arrive.isoformat(), _src_of(r, "track"), False
        else:
            voided = (not arrive) and FST.forecast_voided(traces)
            new_voided = bool(voided)
            new_arrive = arrive.isoformat() if arrive else ""
            new_src = _src_of(r, "forecast") if arrive else ""
        # Excel 兜底只在真的什么都没有、也没被作废时保留
        if not new_arrive and not new_voided and old_arrive and r.get("arriveSource") == "excel":
            continue
        if old_arrive == new_arrive and old_voided == new_voided:
            continue
        r["arriveDate"] = new_arrive
        r["arriveSource"] = new_src
        r["arriveVoided"] = new_voided
        touched.append({"no": r.get("inboundNo"), "old": old_arrive,
                        "new": new_arrive, "voided": new_voided})
    return touched


def _src_of(row: dict, kind: str) -> str:
    """沿用该行原本的轨迹来源前缀（hengxe / lehang），只换 track / forecast 后缀。"""
    base = "lehang" if str(row.get("source") or "") == "帕沃尔头程" else "hengxe"
    return base if kind == "track" else "%s-forecast" % base


def refresh_channel(doc: dict) -> list[dict]:
    """用行里的 remark 重算渠道（2026-12-16：带括号补充说明的 remark 以前判成未知）。

    只改 channel / channelText；预测日由后续 recompute 按新渠道重算。
    """
    import fetch_shipment_track as FST

    touched = []
    for r in doc.get("rows") or []:
        new = FST.channel_of(r.get("remark") or "")
        old = str(r.get("channel") or "")
        if new and new != old:
            r["channel"] = new
            r["channelText"] = FST.CHANNEL_LABEL.get(new, new)
            r["predictedShelf"] = ""     # 让 recompute 用新渠道重算
            r["predictedBasis"] = ""
            touched.append({"no": r.get("inboundNo"), "old": old, "new": new})
    return touched


def recompute(doc: dict, cfg: dict, today: date) -> tuple[list[dict], dict]:
    """就地改 rows，返回 ([{no, channel, arrive, old, new, basis, days}], 送仓样本统计)。

    ★ 2026-11-19 口径：**两个账号按各自的渠道/星期规则**——
      · 乐航/帕沃尔（14450）：只看到港星期（周一→下周二 / 周二→下周五 / 其余→下周六）
      · 恒信（LM739）：按渠道（美森当周周六 / 以星 +13 天 / 盐田 +14 天）
      美国海关查验的整体后移两周。
      统一走 HE.eta_from_row（内部就是 shelf_eta，按 account 分支）。
      已上架（shelfTime 有值）→ 原值不动。
    """
    stats = HE.lead_stats(samples_from_doc(doc, cfg), cfg)   # 仅用于「偏差参考」，不参与计算
    pw_lead = stats
    changes = []
    for r in doc.get("rows") or []:
        # 已上架的票不重算：页面这一列显示的是 shelfTime（实际上架），
        # 把 predictedShelf 也改成同一天只会白刷一堆行。
        if _d(r.get("shelfTime")):
            continue
        e = HE.eta_from_row(r, cfg)
        new = e.get("eta")
        if not new:
            continue
        old = _d(r.get("predictedShelf"))
        old_basis = r.get("predictedBasis") or ""
        arrive = _d(r.get("arriveDate"))
        # 日期或口径变了都要写（口径文字改了也得刷新，否则页面还是老说明）
        if old == new and old_basis == (e.get("basis") or ""):
            continue
        r["predictedShelf"] = new.isoformat()
        r["predictedBasis"] = e.get("basis") or old_basis
        if arrive:
            r["leadDays"] = (new - arrive).days
        # 超期 / 已到港未上架：按新日期重算（口径与 fetch 一致）
        st = r.get("status")
        # ⚠ 2026-11-19：到港日换了就必须同步这两个派生字段，否则页面还挂着旧值
        #   （实测：IB106261013RT 到港从 11-03 改成 11-22 后，「已等 16 天」还在）。
        #   口径与 fetch 一致：只有**真的到港**（arriveSource 不带 forecast）才计「已等」。
        real_arrive = arrive if arrive and not str(r.get("arriveSource") or "").endswith("forecast") else None
        r["waitDays"] = (today - real_arrive).days if real_arrive else None
        issues = [x for x in (r.get("issues") or [])
                  if not (x.startswith("超期") or x == "已到港未上架")]
        overdue = (today - new).days if (real_arrive and st not in ON_SHELF) else 0
        if real_arrive and st in (1, 2):
            issues.append("超期 +%d天" % overdue if overdue > 0 else "已到港未上架")
        r["issues"] = issues
        r["overdueDays"] = overdue if overdue > 0 else 0
        changes.append({"no": r.get("inboundNo"), "channel": r.get("channel"),
                        "arrive": r.get("arriveDate") or "",
                        "old": old.isoformat() if old else "",
                        "new": new.isoformat(), "basis": r["predictedBasis"],
                        "days": r.get("leadDays")})

    # summary 的「超期」计数跟着重算
    sm = doc.get("summary")
    if isinstance(sm, dict):
        waiting = [x for x in (doc.get("rows") or []) if x.get("status") in (1, 2)]
        sm["overdue"] = sum(1 for x in waiting if int(x.get("overdueDays") or 0) > 0)
        sm["issues"] = sum(1 for x in (doc.get("rows") or []) if x.get("issues"))
    return changes, pw_lead


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="写回 public/data/shipment-track.json")
    ap.add_argument("--limit-print", type=int, default=12)
    ap.add_argument("--refresh-arrive", action="store_true",
                    help="先用快照里的轨迹重算到港日/预报作废标记（不重新抓数）")
    ap.add_argument("--refresh-channel", action="store_true",
                    help="用 remark 重算渠道（带括号的 remark 以前判成未知）")
    a = ap.parse_args()

    doc = json.loads(PUBLIC_JSON.read_text(encoding="utf-8"))
    cfg = HE.load_config()
    today = date.today()
    channel_changed = refresh_channel(doc) if a.refresh_channel else []
    if channel_changed:
        print("渠道重算：%d 行：%s"
              % (len(channel_changed),
                 " ".join(f"{c['no']} {c['old'] or '未知'}→{c['new']}" for c in channel_changed[:8])))
    arrive_changed = refresh_arrive(doc) if a.refresh_arrive else []
    if a.refresh_arrive:
        print("到港重算：%d 行（其中作废 %d 行）"
              % (len(arrive_changed), sum(1 for x in arrive_changed if x["voided"])))
        for c in arrive_changed[: a.limit_print]:
            print("  %-16s 到港 %-11s → %-11s%s"
                  % (c["no"], c["old"] or "—", c["new"] or "（清空）",
                     "  ← 查验作废" if c["voided"] else ""))
        if len(arrive_changed) > a.limit_print:
            print("  … 另有 %d 行" % (len(arrive_changed) - a.limit_print))
    ch_out, stats = recompute(doc, cfg, today)

    print("口径（乐航/帕沃尔 14450，只看到港星期，跟渠道无关）：%s"
          % " · ".join(f"周{k}到→下周{'一二三四五六日'[int(v)-1]}"
                       for k, v in cfg["arrive_weekday_shelf_weekday"].items()))
    print("口径（恒信 LM739，按渠道）：%s"
          % " · ".join(f"{k or '未知'}→{'当/下周周六' if r.get('mode') == 'weekday' else '+' + str(r.get('days')) + '天'}"
                       for k, r in cfg["hengxin"].items()))
    print("查验：只有美国海关查验才推后，未放行按 +%d 天起算（出口/国内查验不算）"
          % cfg["inspection_release_days"])
    print("行数 %d，会变 %d 行" % (len(doc.get("rows") or []), len(ch_out)))
    for c in ch_out[: a.limit_print]:
        print("  %-16s %-4s 到港 %-11s %-11s → %-11s  %s"
              % (c["no"], c["channel"] or "—", c["arrive"][:10], c["old"] or "—",
                 c["new"], c["basis"]))
    if len(ch_out) > a.limit_print:
        print("  … 另有 %d 行" % (len(ch_out) - a.limit_print))

    if a.apply:
        if not ch_out and not arrive_changed and not channel_changed:
            print("没有变化，不写文件")
            return 0
        doc["pwLead"] = stats
        doc["etaRule"] = {
            "note": "乐航/帕沃尔(14450) 只看**周几到港**（与渠道无关）：周一到→下周二，周二到→下周五，"
                    "周三~周日到→下周六；恒信(LM739) 按**渠道**：美森周一~周三到当周周六、"
                    "周四~周日到下周六，以星到港+13天，盐田到港+14天；"
                    "只有美国海关（国外）查验才推后两周，已放行从放行日起算；"
                    "出口/国内查验不算（船期已含）",
            "pwLead": stats,
            "arriveWeekdayShelfWeekday": cfg["arrive_weekday_shelf_weekday"],
            "hengxin": cfg["hengxin"],
            "inspectionReleaseDays": cfg["inspection_release_days"],
            "recomputedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        tmp = PUBLIC_JSON.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        tmp.replace(PUBLIC_JSON)
        print("已写回 %s" % PUBLIC_JSON)
    else:
        print("（dry-run，加 --apply 写回）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
