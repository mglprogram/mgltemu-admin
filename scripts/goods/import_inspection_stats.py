# -*- coding: utf-8 -*-
"""LM739 美国到港【进口查验】→【待预约送仓】耗时统计。

数据源：领星 OMS 全量单号 + 历史 Excel + 历史轨迹目录 → 恒信 tracking/app（免登录）。

口径
----
  查验日   = 【进口查验】节点正文「查验日期 MM/DD」（取不到用节点时间）
  送仓日   = 【提柜】…待预约送仓 节点（货代开始预约送仓 = 用户说的"带预约送仓"）
  只统计两条都齐全、且送仓日 >= 查验日的完整样本；按渠道分组 + 全体。

  ★ 2026-12-11 实跑结论：**进口查验没有走完的样本** —— 16 张美国进口查验单
    全部卡在「卸柜 / 等待提柜中」，已等 11~16 天，还没一张转成待预约送仓。
    因此本脚本同时输出三组口径，方便定预测规则：
      A. 查验 → 待预约送仓（区分进口 / 出口）
      B. 到港 → 待预约送仓（全部单，正常基线）
      C. 进口查验单的现状（是否已送仓、已等多少天）

用法： python scripts/goods/import_inspection_stats.py
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_shipment_track as F  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
URL = "http://hengxe.nextsls.com/tracking/app?inajax=1&tracking_number="
IMPORT_RE = re.compile(r"进口查验")
EXPORT_RE = re.compile(r"出口查验")
PICK_RE = re.compile(r"待预约送仓")
ARRIVE_RE = re.compile(r"【到港】|已到港")
NM_RE = re.compile(r"IB\d{9,}[A-Z0-9]*")


def _d(s) -> date | None:
    t = str(s or "")[:10]
    try:
        return datetime.strptime(t, "%Y-%m-%d").date()
    except ValueError:
        return None


def fetch(no: str) -> dict:
    try:
        raw = DIRECT.open(URL + urllib.parse.quote(no), timeout=20).read()
        o = json.loads(raw.decode("utf-8"))
        sh = (o.get("data") or {}).get("shipment") or {}
        return {"no": no, "traces": sh.get("traces") or []}
    except Exception:  # noqa: BLE001
        return {"no": no, "traces": []}


def node_date(traces: list, pattern: re.Pattern, from_info: bool = False) -> date | None:
    for t in traces:
        info = t.get("info") or ""
        if pattern.search(info):
            if from_info:
                m = re.search(r"(\d{1,2})/(\d{1,2})", info)
                if m:
                    when = _d(t.get("time"))
                    year = when.year if when else date.today().year
                    try:
                        d = date(year, int(m.group(1)), int(m.group(2)))
                        if when and (when - d).days > 180:
                            d = date(year - 1, d.month, d.day)
                        return d
                    except ValueError:
                        pass
            return _d(t.get("time"))
    return None


def stat(vals: list[int], label: str) -> None:
    vals = sorted(vals)
    if not vals:
        print(f"{label}: 无样本")
        return
    n = len(vals)
    med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    print(f"{label}: n={n} 中位={med}天 平均={sum(vals)/n:.1f}天 范围={vals[0]}~{vals[-1]}天")
    print("   ", vals)


def collect_nos() -> tuple[set[str], dict[str, str]]:
    rows = F.fetch_inbound("LM739")
    nos = {str(r.get("inboundOrderNo")) for r in rows if r.get("inboundOrderNo")}
    ch = {str(r.get("inboundOrderNo")): F.channel_of(r.get("remark") or "") for r in rows}
    xroot = Path(r"D:\together\head_mile\货件跟踪")
    if xroot.exists():
        import openpyxl
        for f in xroot.glob("*.xlsx"):
            try:
                wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
                for ws in wb.worksheets:
                    for row in ws.iter_rows(values_only=True):
                        for v in row:
                            if v:
                                nos.update(NM_RE.findall(str(v)))
            except Exception:  # noqa: BLE001
                pass
    droot = Path(r"D:\together\head_mile\单号-物流渠道\恒信")
    if droot.exists():
        for f in droot.rglob("*"):
            nos.update(NM_RE.findall(f.name))
    return nos, ch


def main() -> int:
    nos, ch_map = collect_nos()
    print(f"候选单号 {len(nos)} 个，开始查恒信轨迹…", flush=True)
    with ThreadPoolExecutor(max_workers=14) as ex:
        data = list(ex.map(fetch, sorted(nos)))
    ok = [x for x in data if x["traces"]]
    print(f"查到轨迹 {len(ok)}/{len(nos)}", flush=True)

    imp_samples: list[int] = []
    exp_samples: list[int] = []
    all_chk: list[int] = []
    baseline: list[int] = []
    by_ch: dict[str, list[int]] = {}
    imp_rows = []

    for x in ok:
        tr = x["traces"]
        ch = ch_map.get(x["no"]) or "未知"
        pick = node_date(tr, PICK_RE)
        imp = node_date(tr, IMPORT_RE, from_info=True)
        exp = node_date(tr, EXPORT_RE, from_info=True)
        arr = node_date(tr, ARRIVE_RE, from_info=True)

        if arr and pick and pick >= arr:
            baseline.append((pick - arr).days)
            by_ch.setdefault(ch, []).append((pick - arr).days)
        if imp or exp:
            chk = imp or exp
            if pick and pick >= chk:
                d = (pick - chk).days
                all_chk.append(d)
                (imp_samples if imp else exp_samples).append(d)
        if imp:
            imp_rows.append({"no": x["no"], "ch": ch, "imp": imp,
                             "pick": pick, "arr": arr, "latest": tr[0].get("info", "")[:34] if tr else ""})

    print("\n=== A. 查验 → 待预约送仓 ===")
    stat(imp_samples, "进口查验→送仓")
    stat(exp_samples, "出口查验→送仓")
    stat(all_chk, "所有查验→送仓")

    print("\n=== B. 到港 → 待预约送仓（正常基线） ===")
    stat(baseline, "全体")
    for ch, v in sorted(by_ch.items()):
        stat(v, ch)

    print("\n=== C. 进口查验单现状 ===")
    for r in imp_rows:
        status = (f"已送仓 +{(r['pick'] - r['imp']).days}天" if r["pick"]
                  else f"未送仓（已等 {(date.today() - r['imp']).days} 天）")
        print(f"  {r['no']} {r['ch']:<4} 到港 {r['arr']} 查验 {r['imp']} "
              f"提柜 {r['pick']} | {status} | 最新：{r['latest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
