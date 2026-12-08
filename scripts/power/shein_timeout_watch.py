# -*- coding: utf-8 -*-
"""shein_timeout_watch.py — SHEIN 订单「即将发货超时取消」清单（2026-12-04 用户令）。

用户口径
--------
「SHEIN 的 api 知道即将发货超时取消的功能吗」→ 知道，但 `order-list` 不返回，
必须逐批调 `order-detail` 拿 `timeOutList`；而且**只在发货链的 report 里多出
一个「即将超时」sheet**，不另外加定时任务。

★★ 2026-12-08 用户贴图定稿（最关键的一条，别漏）
------------------------------------------------
「即将发货超时违规下，**非待揽收状态**的全是超时没有买面单的订单，
才要统计到即将超时的 sheet」。
⇒ 判据是**订单状态**：排除 `orderStatus=7`（待揽收），其余待处理/待发货
  里即将超时的进表。
⚠ 别用 `packageWaybillList` 过滤：实测 API 里 status=1/2 的单几乎都有面单，
  用面单判据会把全部单误杀（12-08 踩过：45 单全被排除）。"没买面单"是
  用户对这类单**成因**的描述，不是让我按面单字段筛。

平台规则（[官方 FAQ](https://open.sheincorp.com/documents/faq-detail/250)）
-----------------------------------------------------------------------
商家没在时限内处理订单，平台**自动取消**。判据是 `order-detail` 的 `timeOutList`：

    timeOutType=1    待处理超时：没从 newGoodsStatus 1（待处理）流到 2（待发货）
    timeOutType=2    待发货超时（performanceType=2，商家自发货）
    timeOutType=7    待发货超时（performanceType=1，SHEIN 集成物流揽收）
    timeOutType=100  全链路：没在时限内流到 5（已签收）

商家自发货会同时返回 `1, 2, 100`；SHEIN 揽收返回 `1, 7, 100`。

★ 2026-12-04 实测的两个坑（别以为字段永远有值）
------------------------------------------------
1. **`timeOutList` 经常是 `null`**：当天拉 20 单待处理，一个都没有。
   ⇒ 不能只靠它。详情里还有几个**一直有值**的时间字段：
        requestDeliveryTime  要求发货时间
        needDeliveryTime     最晚发货时间
        requestSignTime      最晚签收时间
   本模块把它们作为兜底判据（`来源=needDeliveryTime`），并在行里标出来源，
   免得人工以为「有两个口径」。

2. **`order-list` 只给 4 个字段**（orderNo / orderStatus / 两个时间），
   拿超时必须 `order-detail` 批量（一次最多 30 单，平台硬限制）。

设计边界
--------
· 纯计算（`classify` / `pick_deadline`）不碰网络，可单测；
· 抓数（`fetch_timeouts`）失败**绝不阻塞发货链** —— 它只是报表里多一个 sheet，
  拿不到就少一张表，不能把 report 拖挂。
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))

#: 详情接口单次最多 30 单（平台硬限制，超过直接报错）
DETAIL_BATCH = 30

#: 分级阈值（小时）。
#: ★★ 2026-12-08 修（用户令「每个 SHEIN 店都要把即将超时汇总到发货汇总表」）：
#:   平台卖家中心有官方筛选「即将发货超时取消」（用户截图 187 单），是**宽口径**。
#:   实测四店 `order-detail` 的截止时间集中在 26~50h（最早 26h、中位 50h），
#:   原来的 WARN_H=24h 永远筛不出单 ⇒ 单店表和汇总表都没有「即将超时」sheet，功能形同虚设。
#:   对齐平台口径：24h 内=紧急（平台标红），24~72h=提醒，>72h=正常。
#:   这样 26~50h 的真实待办全部进表（级别「提醒」）。
URGENT_H = 24.0
WARN_H = 72.0


def _parse_dt(s: str):
    """解析 SHEIN 的时间串 → naive datetime（UTC+8 墙钟）。

    实测格式（两种都见过）：
        "2026-12-08T05:10:05.000+0800"
        "2026-12-08 05:10:05"
        "2026-12-08T05:10:05.000Z"        （个别接口给 Z）
    解析不了返回 None（**不猜**，宁可少一行也不给错的截止时间）。
    """
    raw = str(s or "").strip()
    if not raw or raw.lower() in ("none", "null", "0"):
        return None
    t = raw.replace("T", " ")
    # 去掉时区尾巴：+0800 / Z / +08:00
    for sep in ("+", "Z", "z"):
        i = t.find(sep)
        if i > 10:              # 只在日期之后才截，避免把 '-' 日期里的符号当分隔
            t = t[:i]
            break
    t = t.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return _dt.datetime.strptime(t, fmt)
        except ValueError:
            continue
    return None


def pick_deadline(o: dict) -> tuple:
    """从一个 `order-detail` 订单里取「最可能害人取消」的截止时间。

    返回 `(deadline_dt|None, 来源说明, timeOutType|None)`。

    优先级：`timeOutList` 里**最早**的那个（平台算好的、最权威）
         → `needDeliveryTime`（最晚发货，实测一直有值）
         → `requestDeliveryTime`（要求发货）
    取「最早」而不是「第一条」：`timeOutList` 会同时给 1/2/100 三条，
    真正先到期的是最早那条；取错会把「3 天后的签收期限」当成发货期限。
    """
    best = None
    best_type = None
    for it in (o.get("timeOutList") or []):
        if not isinstance(it, dict):
            continue
        d = _parse_dt(it.get("timeOutTime"))
        if d and (best is None or d < best):
            best, best_type = d, it.get("timeOutType")
    if best is not None:
        return best, "timeOutList", best_type

    for k, label in (("needDeliveryTime", "最晚发货"),
                     ("requestDeliveryTime", "要求发货")):
        d = _parse_dt(o.get(k))
        if d:
            return d, label, None
    return None, "", None


def classify(rows: list, now=None, urgent_h: float = URGENT_H,
             warn_h: float = WARN_H) -> list:
    """按「距截止还有多久」分级（纯函数）。

    rows: `[{"参考单号","平台SKU"(可空),"状态","截止时间"(str),"来源","timeOutType"}]`
    返回：同一批行 + `剩余小时` / `级别`（已超时 / 紧急 / 提醒 / 正常 / 未知），
    并按「剩余小时」升序排（最危险的排最前）。

    ★ 已超时的也给出来：平台可能已经取消了，人工要去核对状态，不能藏起来。
    """
    now = now or _dt.datetime.now()
    out = []
    for r in rows or []:
        d = _parse_dt(r.get("截止时间"))
        if d is None:
            out.append(dict(r, 剩余小时=None, 级别="未知"))
            continue
        h = (d - now).total_seconds() / 3600.0
        if h < 0:
            lvl = "已超时"
        elif h <= urgent_h:
            lvl = "紧急"
        elif h <= warn_h:
            lvl = "提醒"
        else:
            lvl = "正常"
        out.append(dict(r, 剩余小时=round(h, 1), 级别=lvl))
    # 排序：有数的按小时升序在前，未知的排最后
    out.sort(key=lambda x: (x["剩余小时"] is None, x["剩余小时"] if x["剩余小时"] is not None else 0))
    return out


def _skill_scripts() -> str:
    return os.path.expanduser("~/.agents/skills/shein-buylabel/scripts")


def _client():
    """延迟导入 shein_client（它依赖 skill 目录，import 失败不该影响本模块可测）。"""
    p = _skill_scripts()
    if p not in sys.path:
        sys.path.insert(0, p)
    import shein_client as sc  # noqa: PLC0415
    return sc


def _cfg():
    p = os.path.expanduser("~/.agents/skills/shein-buylabel/config.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)["shein_openapi"]


def fetch_timeouts(store_key: str, subject: str, hours: int = 48, log=print) -> list:
    """拉该主体近 `hours` 小时的**待处理 + 待发货**订单，取截止时间。

    `store_key` 用来日志/落盘标识（BS/BD/BAN/BE），`subject` 是 SHEIN 主体
    （找密钥用，见 config.json → shein_openapi.stores）。

    ⚠ 48 小时是平台上限；超了会报错。这里固定用 48 并把结果按订单去重。
    ⚠ 任何一步失败都**只返回空**并打日志 —— 报表少一个 sheet 可以接受，
      把整条 report 拖挂不行。
    """
    try:
        sc = _client()
        cfg = _cfg()
        kid, sec, _ = sc.get_keys(cfg, subject)
        if not kid:
            log("   [超时] 主体 %s 没有可用密钥 → 跳过" % subject)
            return []
    except Exception as e:  # noqa: BLE001
        log("   [超时] 初始化失败（%s）→ 跳过" % str(e)[:120])
        return []

    now = _dt.datetime.now()
    start = (now - _dt.timedelta(hours=min(int(hours), 48))).strftime("%Y-%m-%d %H:%M:%S")
    end = now.strftime("%Y-%m-%d %H:%M:%S")

    pos = []
    # 1=待处理 2=待发货 7=待揽收。多拉 7 是为了在详情段按用户口径排除待揽收单
    # （「即将发货超时违规下，非待揽收状态才统计」）——不拉进来就无从排除。
    for status in (1, 2, 7):
        page = 1
        while page <= 40:                       # 每页最多 30，40 页 ≈ 1200 单，够用
            try:
                r = sc.signed_post(sc.API_BASE, "/open-api/order/order-list", kid, sec,
                                   {"queryType": 1, "startTime": start, "endTime": end,
                                    "page": page, "pageSize": 30, "orderStatus": status})
            except Exception as e:  # noqa: BLE001
                log("   [超时] order-list 异常（%s）→ 停止翻页" % str(e)[:120])
                break
            if str(r.get("code")) != "0":
                log("   [超时] order-list code=%s msg=%s"
                    % (r.get("code"), str(r.get("msg"))[:80]))
                break
            items = ((r.get("info") or {}).get("orderList")) or []
            if not items:
                break
            for it in items:
                no = str(it.get("orderNo") or "").strip()
                if no and no not in pos:
                    pos.append(no)
            if len(items) < 30:
                break
            page += 1

    if not pos:
        log("   [超时] 近 %dh 没有待处理/待发货订单" % hours)
        return []

    rows = []
    n_labeled = 0                       # 已买面单（在待揽收/发货流程里）→ 不当超时待办
    for i in range(0, len(pos), DETAIL_BATCH):
        chunk = pos[i:i + DETAIL_BATCH]
        try:
            d = sc.signed_post(sc.API_BASE, "/open-api/order/order-detail", kid, sec,
                               {"orderNoList": chunk})
        except Exception as e:  # noqa: BLE001
            log("   [超时] order-detail 异常（%s）→ 跳过本批" % str(e)[:120])
            continue
        if str(d.get("code")) != "0":
            log("   [超时] order-detail code=%s → 跳过本批" % d.get("code"))
            continue
        for o in (d.get("info") or []):
            if not isinstance(o, dict):
                continue
            no = str(o.get("orderNo") or "").strip()
            if not no:
                continue
            # ★★ 2026-12-08 用户口径（贴图定稿）：「即将发货超时违规下，非待揽收状态的
            #   全是超时没有买面单的订单，才要统计到即将超时的 sheet」。
            #   ⇒ 判据是**订单状态**：排除 status=7（待揽收）；其余待处理/待发货里
            #     即将超时的进表。
            #   ⚠ 不要用 `packageWaybillList` 过滤：实测 API 里 status=1/2 的单几乎都有面单，
            #     用面单判据会把全部单排除（12-08 踩过：45 单全被误杀）。"没买面单"是
            #     用户对这类单成因的描述，不是让我按面单字段筛。
            st = int(o.get("orderStatus") or 0)
            if st == 7:               # 待揽收 → 排除
                n_labeled += 1
                continue
            dl, src, tt = pick_deadline(o)
            skus = []
            for g in (o.get("orderGoodsInfoList") or []):
                sk = str(g.get("skuCode") or g.get("supplierSku") or "").strip()
                if sk and sk not in skus:
                    skus.append(sk)
            rows.append({
                "参考单号": no,
                "平台SKU": "、".join(skus[:3]) if skus else "",
                "件数": sum(int(g.get("quantity") or 1)
                           for g in (o.get("orderGoodsInfoList") or [])),
                "状态": {1: "待处理", 2: "待发货"}.get(
                    int(o.get("orderStatus") or 0), str(o.get("orderStatus"))),
                "截止时间": dl.strftime("%Y-%m-%d %H:%M:%S") if dl else "",
                "来源": src,
                "timeOutType": tt,
            })
    log("   [超时] %s：%d 单待处理/待发货/待揽收，排除待揽收 %d 单，"
        "剩 %d 单非待揽收（取到截止时间 %d 单）"
        % (store_key, len(pos), n_labeled, len(rows),
           len([x for x in rows if x["截止时间"]])))
    return rows
