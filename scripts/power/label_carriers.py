# -*- coding: utf-8 -*-
"""自动生成 `shein_label_<店>.json`（领星发货要的承运商来源）。

★ 2026-11-25 真机（用户原话 + 实测）：
    用户：「你首先要在 temu 店铺买面单，才能拉到物流面单，然后才去领星下单才能拉到面单」
    实测：`confirmShippingList` 里这单有
        packageSn=PK-2562745313525893163
        trackingNumber=1Z1969JFYW00225794
        interlineInfoForAggregationList=[{shippingCompanyName:"UPS", trackingNumber:"1Z..."}]
    ⇒ **承运商就在 TEMU 面单数据里**，不用手填。
    而缺这个文件时领星报「please fill in the logistics carrier!」。

本模块：给一批 PO，从 `confirmShippingList` 抽出 `{order_no, carrier, tracking}`，
        写成 `shein_label_<店>.json`（`gw_carriers` 只读 `order_no` / `carrier`）。
"""
from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import temu_confirm_api as TC  # noqa: E402


def _carrier_of(item: dict) -> str:
    """从 confirmShippingList 条目里取承运商名（优先 interline 的 shippingCompanyName）。"""
    for x in (item.get("interlineInfoForAggregationList") or []):
        n = str((x or {}).get("shippingCompanyName") or "").strip()
        if n:
            return n
    for k in ("shippingCompanyName", "carrier", "logisticsCarrier"):
        n = str(item.get(k) or "").strip()
        if n:
            return n
    return ""


def _iter_pending_all(store: str, pos: list, page_size: int = 100,
                      max_pages: int = 40, log=print) -> list:
    """**翻页**取全部待确认包裹（按本批 PO 过滤），返回条目列表。

    ★★ 2026-12-01 实测事故（用户问「为什么所有店铺都没有去领星下单发货」）：
      原实现只调了**一次** `TC.list_pending(store, page_size=100)`，**没有翻页**。
      BHY 当天待确认 `total=264`，一页最多 100 个包裹 ⇒ 172 单已买面单里
      **只认出 10 个承运商**，`gw_carriers` 返回 0 单有承运商 ⇒
      `gw_assign/gw_approve` 被跳过 ⇒ 领星一张单都没下。
      用户的期望是「TEMU 买面单成功、拿到面单，直接就能在领星下单」——
      所以这里必须把**所有**相关包裹都捞出来，一页都不许漏。

    做法：按 `parentOrderSnList` 分批（100/批）查 + 每批内部按 `totalItemNum`
    继续翻 `pageNumber`，直到取全或用完 `max_pages`。
    """
    want = {str(x).strip() for x in pos if str(x).strip()}
    if not want:
        return []
    out: list = []
    seen_pkg: set = set()
    chunks = [sorted(want)[i:i + 100] for i in range(0, len(sorted(want)), 100)]
    for chunk in chunks:
        page = 1
        got_total = None
        while page <= max_pages:
            d = TC.list_pending(store, pos=chunk, page_size=page_size)
            items = d.get("items") or []
            total = int(d.get("total") or 0)
            if got_total is None:
                got_total = total
            for it in items:
                pkg = str(it.get("packageSn") or "")
                if pkg and pkg in seen_pkg:
                    continue
                if pkg:
                    seen_pkg.add(pkg)
                out.append(it)
            # 这一批取全了（或接口不给我们更多）就退出
            if not items or len(items) < page_size or (got_total and len(items) >= got_total):
                break
            page += 1
    if log:
        try:
            log("   [承运商] 翻页取到 %d 个包裹（覆盖 %d 个批次）" % (len(out), len(chunks)))
        except Exception:  # noqa: BLE001
            pass
    return out


def build(store: str, pos: list, out_path: str, log=print) -> dict:
    """按 PO 列表从 TEMU 面单数据生成 `shein_label_<店>.json`。

    返回 `{written, missing, rows}`；`missing` = 没有运单号/承运商的单（面单没买到）。
    """
    want = {str(x).strip() for x in pos if str(x).strip()}
    items = _iter_pending_all(store, pos, log=log)
    rows, got = [], set()
    for it in items:
        pos_in = [p.get("parentOrderSn") for p in TC._po_list(it)]
        hit = [p for p in pos_in if p in want]
        if not hit:
            continue
        carrier = _carrier_of(it)
        tn = str(it.get("trackingNumber") or "").strip()
        for po in hit:
            got.add(po)
            rows.append({"order_no": po, "carrier": carrier,
                         "tracking_number": tn,
                         "package_sn": it.get("packageSn")})
    missing = sorted(want - got)
    doc = {"store": store, "rows": rows, "missing": missing}
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    log("   [承运商] %d 单有面单（承运商 %d 种）｜%d 单没买到面单"
        % (len(rows), len({r["carrier"] for r in rows if r["carrier"]}), len(missing)))
    if missing:
        log("   [承运商] 缺面单：%s" % ", ".join(missing[:5]))
    return {"written": len(rows), "missing": missing, "rows": rows}


if __name__ == "__main__":
    st = sys.argv[1] if len(sys.argv) > 1 else "BHY"
    fs = sys.argv[2] if len(sys.argv) > 2 else ""
    pos = [x.strip() for x in open(fs, encoding="utf-8").read().splitlines() if x.strip()] if fs else []
    p = os.path.join(_HERE, "out", "shein_label_%s.json" % st)
    print(build(st, pos, p))
