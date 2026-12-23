#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pw_fail_fix.py — 帕沃尔「下单失败」自动修复：扫描 → 定方案 → 改单 → 重新下单 → 回读。

用户口径（2026-11-06）
---------------------
    「自动扫描 + 自动改能确定的（同仓有代发库存、Fnsku 不同）；
      还有一种情况：这个失败订单本在来 xx 仓，但是 Fnsku 在另一个仓库有货，
      那你就可以先修改成那个仓的 Fnsku，然后再修改成有货的仓，再去重新下单」

⇒ 每单只落四种方案之一（判不了的**绝不动**）：
    SAME_WH  同仓换 Fnsku：该仓有代发库存、Fnsku 与订单当前那个不同 → 只改 ck_sku[]
    CROSS_WH 跨仓：原仓没有可用 Fnsku、另一个仓有 → **先改仓（页面下拉提交）再改 Fnsku → 再下单**
    RETRY    当前 Fnsku 就是该仓唯一有货的 → **不改 SKU、直接重新下单**（2026-12-09 用户令）
    MANUAL   都换不了 / 不是「下单失败」→ 交人工，脚本不碰
    判定唯一依据＝帕沃尔库存页（逐仓读取含合并单元格的续行，代发库存 > 0，库龄高者优先）。

用法
----
    python scripts/power/pw_fail_fix.py --store BHY (--split <split.json> | --pos PO-1 PO-2 | --pos-file <file>) [--commit]
        [--round 1] [--out <dir>] [--max-fix 80] [--max-per-sku 0]

产物（默认与 pipeline 其他步骤同目录）
    hwc_fail_round<N>.json      本轮扫描 + 方案（po / 方案 / 现仓 / 新仓 / 现Fn / 新Fn / 原因）
    hwc_fail_fix_round<N>.json  本轮执行结果（改单→改仓→下单→回读 逐步留痕）

退出码
    0 跑完（无论有没有可修的单）；2 参数/文件问题；42 有改动但回读不通过

真机坑（已在 `pw_hwc_flow` 里处理，别绕开它自己写 JS）
  1. 「查询」连点会被原生 alert 阻塞 JS —— 一律走 `pw_hwc_flow.do_query`（已打桩）。
  2. 改 sku 要 JS focus()+select() 再 insertText，提交后**必须回读**（`fix_one_sku` 已做）。
  3. 仓库没改上**不许下单**：否则按缺货的旧仓再失败一次，白耗一轮。
  4. 只动**本次拆给帕沃尔**的单：恒信那份在帕沃尔页面必然显示「未下单」，动它等于乱下单。
"""
from __future__ import annotations

import argparse
import json
from html import unescape
from pathlib import Path
from datetime import date
from threading import RLock
from contextlib import contextmanager
import os
import re
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pw_orders", "lib"))

import pw_hwc_parse as P  # noqa: E402
import pw_hwc_stock as ST  # noqa: E402
import pw_session as S  # noqa: E402

#: 帕沃尔发货仓（与 `bel_split_by_stock.PW_SHIP_WH` 同口径；顺序即改仓时的优先顺序）
WH_ORDER = ("加州3仓", "kansas仓")
#: 只有这两种状态才能自动修。`已下单` 绝不能再「下单代发」（会重复下单）
FIXABLE = ("下单失败", "未下单")
#: 「订单当前那个 Fnsku」在「下单错误提醒」里长这样：`…-sku:D14450IAA5H库存不足发货`
CUR = re.compile(r"sku\s*[:：]\s*([A-Z0-9]{8,})", re.I)


# ---------------------------------------------------------------- 纯函数（可单测）


def norm_wh(wh: str) -> str:
    """把库存页/订单页上的仓名归一到拆仓口径（`加州3仓` / `kansas仓`），**仅用于比对**。

    ★ 真机：库存在 `加州3仓`，BHY 订单页可能写 `加州三仓`；kansas 有 `kansas仓`/`kansas` 两种。
      写页面时仍用 `WH_ORDER` 的原值（`pw_hwc_flow.CK` 只认这两个键）。
    """
    s = str(wh or "").replace(" ", "")
    if not s:
        return ""
    if "kansas" in s.lower():
        return "kansas仓"
    if "加州" in s and ("三" in s or "3" in s):
        return "加州3仓"
    return s


def detect_cur_fn(status: str, err: str) -> str:
    """从「下单错误提醒」取订单**当前**的 Fnsku（同仓换 Fnsku 时必须排除它）。"""
    m = CUR.search(str(err or ""))
    return m.group(1).upper() if m else ""


def _num(x) -> float:
    m = re.match(r"-?\d+(?:\.\d+)?", str(x or "").strip())
    return float(m.group(0)) if m else -1.0


def _why(pick: dict, cur_fn: str) -> str:
    return "库龄 %s 天 / 代发 %s 件%s" % (
        pick.get("age") or "-", pick.get("avail") or "-",
        "（≠ 订单当前 %s）" % cur_fn if cur_fn else "")


def _stock_rows(pw, seller_sku: str) -> list:
    """兼容之前调用独立脚本的工具，解析仅由公共模块负责。"""
    return ST.stock_rows(pw, seller_sku)


def plan_row(order: dict, rows: list, left: dict) -> dict:
    """给**一个**失败单定方案（纯函数，不碰网络）。

    order: `{"po","id","status","sku","wh","err"}`（hwc_shop 行）
    rows : 该 SKU 在库存页的全部仓库行
    left : `{(仓库, fnsku): 剩余可分配代发库存}`，兼容旧调用方的 fnsku 键

    返回 `{"po","plan","from_wh","to_wh","cur_fn","fnsku","avail","age","why"}`
    """
    po = str(order.get("po") or "")
    wh0 = norm_wh(order.get("wh"))
    cur_fn = detect_cur_fn(order.get("status") or "", order.get("err") or "")
    out = {"po": po, "plan": "MANUAL", "from_wh": wh0, "to_wh": wh0,
           "cur_fn": cur_fn, "fnsku": "", "avail": "", "age": "", "why": ""}

    if order.get("manual_reason"):
        out["why"] = order["manual_reason"]
        return out
    if str(order.get("status") or "") not in FIXABLE:
        out["why"] = "状态「%s」不是下单失败 → 不自动改" % (order.get("status") or "")
        return out
    if re.search(r"\s+/\s+|[,，\r\n]", str(order.get("sku") or "")):
        out["why"] = "多产品或异常 SKU，需逐行人工确认"
        return out
    if wh0 not in WH_ORDER:
        out["why"] = "发货仓为空或不在支持范围"
        return out
    if not rows:
        out["why"] = "库存页查无此 Seller sku（命名可能不对，需人工核对）"
        return out

    def pool(wh: str) -> list:
        """该仓有代发库存、且还剩余量的 Fnsku → 库龄高优先、再看库存多的。"""
        got = []
        for r in rows:
            if norm_wh(r.get("wh")) != wh:
                continue
            fn = str(r.get("fnsku") or "").strip().upper()
            avail = _num(r.get("avail"))
            if not fn or avail < 1:
                continue
            if left.get((wh, fn), left.get(fn, avail)) < 1:
                continue                       # 已被前面几单分完
            got.append(dict(r, fnsku=fn, age=r.get("age", ""), avail_n=avail, age_n=_num(r.get("age"))))
        got.sort(key=lambda r: (-r["age_n"], -r["avail_n"]))
        return got

    # ① 同仓换 Fnsku（用户口径：同一仓、有代发库存、Fnsku 不同）
    same = [r for r in pool(wh0) if str(r["fnsku"]) != cur_fn]
    if same:
        pick = same[0]
        out.update({"plan": "SAME_WH", "fnsku": pick["fnsku"], "avail": pick["avail"],
                    "age": pick["age"], "why": _why(pick, cur_fn)})
        return out

    # ② 跨仓：原仓没可用 → 另一个仓有货 ⇒ 先改仓、再换成那个仓的 Fnsku、再下单
    for wh in WH_ORDER:
        if wh == wh0:
            continue
        cand = pool(wh)
        if cand:
            pick = cand[0]
            out.update({"plan": "CROSS_WH", "to_wh": wh, "fnsku": pick["fnsku"],
                        "avail": pick["avail"], "age": pick["age"],
                        "why": "%s 无可用 Fnsku → 改 %s：%s"
                               % (wh0, wh, _why(pick, cur_fn))})
            return out

    # ③ 都换不了
    only_cur = [r for r in pool(wh0) if str(r["fnsku"]) == cur_fn]
    if only_cur:
        # ★★ 2026-12-09 用户令「继续重新下单」：该仓只有订单当前那个 Fnsku 有货时，
        #   不改 SKU、直接重试下单。以前判 MANUAL 交人工，用户要求直接重下。
        #   取货最多的那条记 avail/age 供日志看；fnsku 留 cur_fn（apply_one 会跳过改单）。
        pick = only_cur[0]
        out.update({"plan": "RETRY", "fnsku": str(pick["fnsku"]),
                    "avail": pick["avail"], "age": pick["age"],
                    "why": "该仓只有订单当前 Fnsku（%s）有货 → 不改 SKU，直接重新下单"
                           % (cur_fn or "-")})
    else:
        out["why"] = "两个发货仓都没有可分配的代发库存 Fnsku → 补货/人工"
    return out


def build_plan(orders: list, stock_by_sku: dict, per_sku_limit: int = 0, stock_errors=None) -> list:
    """批量定方案（纯函数）：**同一 SKU 的多单共享同一份库存余量**，防超分。

    stock_by_sku: `{seller_sku: rows}`（库存按 Seller sku 查一次、多单复用）
    per_sku_limit: 0=不限；>0 时一个 SKU 本轮最多动几单
    """
    # 同仓同批次的别名共享余量，不同仓独立计数。
    left = {}
    for records in stock_by_sku.values():
        for row in records or []:
            fn = str(row.get("fnsku") or "").strip().upper()
            avail = _num(row.get("avail"))
            key = (norm_wh(row.get("wh")), fn)
            left[key] = min(left.get(key, avail), avail)
    counts = Counter(o.get("po") for o in orders)
    cnt: Counter = Counter()
    out = []
    for o in orders:
        sku_q = str(o.get("seller_sku") or "")
        rows = stock_by_sku.get(sku_q) or []
        if not o.get("po") or counts[o["po"]] != 1:
            o = dict(o, manual_reason="单号为空或重复")
        elif sku_q in (stock_errors or {}):
            o = dict(o, manual_reason="库存查询失败，不能判断是否有货")
        if per_sku_limit and cnt[sku_q] >= per_sku_limit:
            out.append({"po": o.get("po") or "", "plan": "MANUAL",
                        "from_wh": norm_wh(o.get("wh")), "to_wh": "",
                        "cur_fn": detect_cur_fn(o.get("status"), o.get("err")),
                        "fnsku": "", "avail": "", "age": "",
                        "why": "本 SKU 本轮已达上限 %d 单（--max-per-sku）" % per_sku_limit})
            continue
        p = plan_row(o, rows, left)
        if p["plan"] in ("SAME_WH", "CROSS_WH", "RETRY"):
            left[(p["to_wh"], p["fnsku"])] -= 1
            cnt[sku_q] += 1
        out.append(p)
    return out


def revalidate_plan(pw, plan, log=print):
    """跨进程执行时只允许原方案仍成立的订单，不自动切换到新的仓库或批次。"""
    orders, stocks, errors = [], {}, set()
    for p in plan:
        sku = str(p.get("sku") or "").strip()
        q = ST.relax(sku)
        order = dict(po=p["po"], sku=sku, seller_sku=q, wh=p.get("from_wh"),
                     status=p.get("status"), err=p.get("err", ""))
        orders.append(order)
        if not q or not p.get("id") or p.get("status") != "下单失败":
            order["manual_reason"] = "旧方案缺少原单信息，需重新扫描"
            continue
        if q not in stocks and q not in errors:
            try:
                stocks[q] = ST.stock_rows(pw, q)
            except (Exception, SystemExit):
                errors.add(q)
    verified = []
    for p, fresh in zip(plan, build_plan(orders, stocks, stock_errors=errors)):
        if all(fresh[k] == p.get(k) for k in ("plan", "from_wh", "to_wh", "fnsku")):
            verified.append(p)
        else:
            log("   %s 方案复核不通过，跳过：%s" % (p["po"], fresh["why"]))
    return verified


def cap_plan(plan: list, max_fix: int) -> list:
    """本轮最多动 `max_fix` 单；超出的改成 MANUAL 并**写明原因**（不许静默丢单）。"""
    if max_fix <= 0:
        return plan
    n = 0
    for p in plan:
        if p["plan"] in ("SAME_WH", "CROSS_WH", "RETRY"):
            if n >= max_fix:
                p["plan"] = "MANUAL"
                p["why"] = "超过本轮上限 --max-fix=%d，下一轮再修" % max_fix
            else:
                n += 1
    return plan


def summarize(plan: list, fixed_ok: list | None = None) -> dict:
    """给 pipeline / 报告用的小结（纯函数）。"""
    c = Counter(p.get("plan") for p in plan)
    todo = c.get("SAME_WH", 0) + c.get("CROSS_WH", 0) + c.get("RETRY", 0)
    ok = len(fixed_ok or [])
    return {"total": len(plan), "same_wh": c.get("SAME_WH", 0),
            "cross_wh": c.get("CROSS_WH", 0), "retry": c.get("RETRY", 0),
            "manual": c.get("MANUAL", 0),
            "fixed_ok": ok, "left": max(0, todo - ok)}


# ---------------------------------------------------------------- 网络部分


def scan(pos: list, start: str, end: str, log=print, pw=None) -> list:
    """按参考单号批量查 hwc_shop 当前状态（只读，走接口不开浏览器）。"""
    if pw is None:
        pw = S.PW()
        pw.login()
    rows: list = []
    for i in range(0, len(pos), 60):
        rows += P.query(pw, pos[i:i + 60], start=start, end=end)["rows"]
        log("   扫描 %d/%d" % (min(i + 60, len(pos)), len(pos)))
    return rows


#: 本店在帕沃尔里的店铺 ID（BEL / BHY 不同；由 `--store` 决定，见 main）
STORE_SHOP_ID = "634418227477419"

_EDIT_LOCK = RLock()


def _open_split(pos: list, tag: str, log=print) -> "object":
    """把这批单号**直接查进页面**（文本框逐行输入 + 点查询），返回可操作的页面对象。

    ★ 2026-11-07 修：① `log` 没传进来（NameError）；② 店铺 ID 必须按**本店**传 ——
      `pw_hwc_flow` 原来写死 BHY 的 234...171，BEL 的单在 BHY 店铺下查永远是 0 行。
    """
    import pw_hwc_flow as FL  # noqa: PLC0415
    import pw_browser  # noqa: PLC0415
    # ★ 2026-11-17 修 BUG：这里原来用模块级 `PORT`，而它在本文件里**根本没定义**
    #   （2026-11-13 帕沃尔改多实例后端口由 `pw_hwc_flow.PORT` 从环境 `PW_PORT` 取）
    #   ⇒ `NameError: name 'PORT' is not defined`，自动修失败单一到这一步就崩。
    port = FL.PORT
    pg, _ = pw_browser.ensure(port)
    if not pg:
        raise RuntimeError("帕沃尔浏览器起不来（端口 %d）" % port)
    if not pw_browser.ensure_logged_in(pg):
        raise RuntimeError("帕沃尔实例登录失效，且自动登录失败")
    # ★★ 2026-12-10 修（真机：BSGL fail_fix 每次首查都 0 行，手动跑却成功）：
    #   冷启动 Chrome 后立刻查询，页面列表还没初始化 ⇒ listCallback 回来了
    #   但 `record_count=0`（实况 {"rows":0,"cb":1,"cnt":"0"}），do_query 重试 3 次
    #   全是同一个瞬时状态，整步判死。手动跑能成是因为页面已经是热的。
    #   ⇒ 查询前先 ensure_page 并等列表就绪，给冷启动留出时间。
    FL.ensure_page(pg)
    time.sleep(float(os.environ.get("PW_WARM_S", "3")))
    rows = FL.do_query(pg, list(pos), shop_id=STORE_SHOP_ID, wait=40)
    FL.arm(pg)
    log("   页面就绪：%d 行（本批 %d 单）" % (len(rows), len(pos)))
    return pg


class _Blocked(Exception):
    """只包含可写入报告的本地校验原因。"""


def _product(pw, oid):
    import pw_fix_by_fnsku as FX
    pairs = FX.read_form(pw, oid)
    fields = {}
    for key, value in pairs:
        fields.setdefault(key, []).append(str(value or "").strip())
    keys = ("huan_id[]", "ck_sku[]", "pname[]", "products_nums[]")
    if any(len(fields.get(k, [])) != 1 for k in keys):
        raise _Blocked("产品多行或字段不全")
    pid, sku, name, qty = (fields[k][0] for k in keys)
    if not pid or not sku or "," in sku or "," in pid or qty != "1":
        raise _Blocked("产品异常或不是单件订单，需人工核对")
    address = tuple(fields.get(k, [""])[0] for k in ("country", "city", "city_name", "district"))
    if not address[0]:
        raise _Blocked("收件国家为空，禁止改单")
    return (pid, sku, name), address


def _template_line_id(pw, oid, line_id):
    """部分编辑页给新增空行也写入固定 huan_id，它不是选品器 pid。"""
    if not line_id.isdecimal():
        return False
    html = pw.get("hwc_shop.php?act=edit_order&id=%s" % oid)
    for line in html.splitlines():
        if ("str_html" in line and 'type="hidden"' in line and 'name="huan_id[]"' in line
                and f'value="{line_id}"' in line):
            return True
    return False


@contextmanager
def _selected_product(flow, picker, pw, pick):
    """旧版流程只接受默认仓选品；仅为本次会话和目标商品复用预检结果。"""
    with _EDIT_LOCK:
        lookup, old_commit = picker.picker_lookup, flow.COMMIT

        def selected(session, fnsku, *args, **kwargs):
            if session is pw and fnsku == pick["ck_sku"]:
                return pick
            return lookup(session, fnsku, *args, **kwargs)

        try:
            picker.picker_lookup = selected
            flow.COMMIT = True
            yield
        finally:
            flow.COMMIT = old_commit
            picker.picker_lookup = lookup


def _current(pg, po, oid, wh, sku=None):
    import pw_hwc_flow as FL
    rows = FL.do_query(pg, [po], shop_id=STORE_SHOP_ID, wait=40)
    if len(rows) != 1 or rows[0].get("po") != po:
        raise _Blocked("订单缺失或不唯一")
    row = rows[0]
    actual = str(row.get("id") or "").strip()
    if not actual or (oid and actual != str(oid)) or row.get("status") not in FIXABLE:
        raise _Blocked("订单 ID 或状态不符")
    if norm_wh(row.get("wh")) != wh:
        raise _Blocked("仓库回读不符，不改 Fnsku")
    if sku and str(row.get("sku") or "").strip() != sku:
        raise _Blocked("订单商品已变化，请重新扫描")
    return actual


def apply_one(pg, item: dict, commit: bool, log=print, pw=None) -> dict:
    """逐单预检；改仓 → 回读 → 成套换货 → 独立回读。下单由 place 负责。"""
    po, plan = item.get("po"), item.get("plan")
    r = dict(po=po, plan=plan, ok=False, why="", steps=[], dry=not commit,
             warehouse_changed=False, sku_changed=False, partial=False,
             commit_uncertain=False, would_apply=False)
    if plan == "RETRY":
        r.update(ok=True, would_apply=True, why="直接重试，不改单")
        return r
    fn = str(item.get("fnsku") or "").strip()
    src, dst = norm_wh(item.get("from_wh")), norm_wh(item.get("to_wh"))
    cross = plan == "CROSS_WH"
    if (not po or not fn or plan not in ("SAME_WH", "CROSS_WH")
            or src not in WH_ORDER or dst not in WH_ORDER or cross != (src != dst)):
        r["why"] = "方案无效或缺少目标商品"
        return r
    stage = "改单预检"
    try:
        import pw_hwc_flow as FL
        import pw_fix_by_fnsku as FX
        FL.ensure_page(pg)
        FL.arm(pg)
        oid = _current(pg, po, item.get("id"), src, item.get("sku"))
        if pw is None:
            pw = S.PW()
            pw.login()
        before, address = _product(pw, oid)
        pick = dict(FX.picker_lookup(pw, fn, ck=FL.CK[dst]) or {})
        target = tuple(unescape(str(pick.get(k) or "")).strip() for k in ("pid", "ck_sku", "pname"))
        if not all(target) or target[1].upper() != fn.upper():
            raise _Blocked("目标仓选品信息不完整或 Fnsku 不符")
        pick.update(pid=target[0], ck_sku=target[1], pname=target[2])
        if not commit:
            r.update(would_apply=True, why="预检通过，未提交")
            return r
        if cross:
            stage = "改仓"
            _current(pg, po, oid, src, item.get("sku"))
            if FL.set_checks(pg, [oid]) != 1:
                raise _Blocked("勾选数量异常，不改仓")
            FL.goto_batch_zone(pg)
            store = next((s for s, sid in FL.SHOP_IDS.items() if sid == STORE_SHOP_ID), "")
            info = FL.set_selects(pg, dst, platform=FL.platform_of_store(store))
            if not info.get("chqd"):
                raise _Blocked("未确认出货渠道")
            r["commit_uncertain"] = True
            FL.click_submit(pg)
            time.sleep(8)
            FL.arm(pg)
            _current(pg, po, oid, dst)
            r.update(warehouse_changed=True, commit_uncertain=False)
            r["steps"].append({"readback_wh": dst, "ok": True})
            if _product(pw, oid) != (before, address):
                raise _Blocked("改仓后商品或地址发生变化")

        stage = "换货"
        changed = before != target
        if changed:
            # 旧 helper 默认查加州仓且使用模块级开关；限本次调用并自动恢复。
            with _selected_product(FL, FX, pw, pick):
                r["commit_uncertain"] = True
                fx = FL.fix_one_sku(pg, oid, target[1], pw=pw)
            if fx.get("dry") or not fx.get("three"):
                raise _Blocked("未确认成套提交")
        actual, current_address = _product(pw, oid)
        if actual[1:] != target[1:] or current_address != address:
            raise _Blocked("SKU、品名或地址回读不符")
        if actual[0] != target[0]:
            if not _template_line_id(pw, oid, actual[0]):
                raise _Blocked("商品 ID 回读不符且未确认是页面行号")
            r["steps"].append({"id_type": "template_line", "ok": True})
        r["steps"].append({"fix_sku": {"old": before[1], "new": target[1]}, "ok": True})
        r.update(ok=True, sku_changed=changed, commit_uncertain=False)
    except (Exception, SystemExit) as exc:
        r["partial"] = r["warehouse_changed"]
        r["why"] = stage + "：" + (str(exc) if isinstance(exc, _Blocked) else type(exc).__name__)
    return r


def place(pg, pos: list, commit: bool, log=print, expected=None) -> dict:
    """重新下单代发 + 回读状态（只对**已改成功**的单做）。"""
    import pw_hwc_flow as FL  # noqa: PLC0415
    if not pos:
        return {"place": "none"}
    # ★★ 2026-12-10 根因修复（真机 BSGL `GSU1AP204001B6A`：换完 SKU 后 place 恒 0 行）：
    #   ① 页面可能停在 `edit_order` 编辑页 ⇒ 先 ensure_page 回列表；
    #   ② **必须传 shop_id**！原来这里 `do_query(pg, pos, wait=40)` 漏了它，
    #      `do_query` 就用默认 `SHOP_ID`（BEL 的 634418227477419）去筛 ——
    #      SHEIN 店（BS/BD/BAN/BE）的单在 BEL 店铺下查永远 0 行，
    #      实况恒为 {"rows":0,"cb":1,"cnt":"0"}，重试几次都没用。
    try:
        FL.ensure_page(pg)
        FL.arm(pg)
        if len(set(pos)) != len(pos) or not all(pos):
            raise _Blocked("单号为空或重复")
        rows = FL.do_query(pg, pos, shop_id=STORE_SHOP_ID, wait=40)
        if Counter(x.get("po") for x in rows) != Counter(pos):
            raise _Blocked("查询结果缺单、重复或含其他订单")
        ids = {x["po"]: str(x.get("id") or "").strip() for x in rows}
        if not all(ids.values()) or len(set(ids.values())) != len(pos):
            raise _Blocked("订单 ID 为空或重复")
        if any(x.get("status") not in (*FIXABLE, "已下单") for x in rows):
            raise _Blocked("存在不可下单状态")
        if any(re.search(r"\s+/\s+|[,，\r\n]", str(x.get("sku") or ""))
               for x in rows if x["status"] in FIXABLE):
            raise _Blocked("下单前发现多产品订单")
        if commit and expected is not None:
            store = next((s for s, sid in FL.SHOP_IDS.items() if sid == STORE_SHOP_ID), None)
            if not store:
                raise _Blocked("无店铺映射")
            channel = FL.PLATFORM_ROUTE[FL.platform_of_store(store)][1]
            for row in rows:
                if row["status"] == "已下单":
                    continue
                p = expected[row["po"]]
                sku = p["sku"] if p["plan"] == "RETRY" else p["fnsku"]
                if (not p.get("id") or str(p["id"]) != ids[row["po"]]
                        or norm_wh(row.get("wh")) != p["to_wh"]
                        or str(row.get("qd") or "").strip().casefold() != channel.casefold()
                        or not sku or row.get("sku") != sku):
                    raise _Blocked("下单前 ID、仓库、渠道或 SKU 与方案不符：" + row["po"])
        pending = [ids[x["po"]] for x in rows if x["status"] in FIXABLE]
        if not commit:
            return {"place": "dry-run", "queried": len(rows), "pending": len(pending), "ok_po": []}
        if not pending:
            return {"place": "ok", "checked": 0, "ok_po": list(pos)}
        n = FL.set_checks(pg, pending)
        if n != len(pending):
            raise _Blocked("实际勾选数与待下单数不符")
    except (Exception, SystemExit) as exc:
        return {"place": "blocked", "ok_po": [],
                "why": str(exc) if isinstance(exc, _Blocked) else type(exc).__name__}
    try:
        FL.click_xiadan(pg)
        st = FL.wait_xiadan(pg, n)
        FL.arm(pg)
        rows2 = FL.do_query(pg, pos, shop_id=STORE_SHOP_ID, wait=40)
        counts = Counter(x.get("po") for x in rows2)
        ok = [x["po"] for x in rows2 if x.get("po") in ids and counts[x["po"]] == 1
              and x.get("status") == "已下单" and str(x.get("id") or "") == ids[x["po"]]]
        return {"place": "ok" if len(ok) == len(pos) else "unconfirmed",
                "checked": n, "wait": st, "ok_po": ok,
                "after": dict(Counter(x.get("status") for x in rows2))}
    except (Exception, SystemExit) as exc:
        return {"place": "unconfirmed", "ok_po": [], "why": type(exc).__name__}


# ---------------------------------------------------------------- main


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="帕沃尔下单失败自动修复（扫描→定方案→改单→下单）")
    ap.add_argument("--store", required=True)
    inputs = ap.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--split", help="split.json（取帕沃尔那份的单号）")
    inputs.add_argument("--pos", nargs="+", action="extend", help="指定失败 PO，可重复")
    inputs.add_argument("--pos-file", help="指定失败 PO 文件，UTF-8")
    ap.add_argument("--out", default="", help="产物目录（默认 split.json 所在目录）")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--commit", action="store_true", help="真改真下单；不给就只出方案")
    ap.add_argument("--max-fix", type=int, default=80, help="本轮最多动几单（默认 80）")
    ap.add_argument("--max-per-sku", type=int, default=0, help="同 SKU 本轮最多动几单（0=不限）")
    ap.add_argument("--start", default="2026-10-01")
    ap.add_argument("--end", default=date.today().isoformat())
    a = ap.parse_args()

    global STORE_SHOP_ID
    import pw_hwc_flow as _F  # noqa: PLC0415
    # ★★ 2026-12-10 修：**不许静默回落到 BEL**。以前查不到就套 BEL 的店铺 ID，
    #   于是 SHEIN 店（BS/BD/BAN/BE）/ KLS 的单永远「查询没刷新出结果」，
    #   重试再多也没用（真机 BSGL fail_fix 连续 3 次 0 行）。现在缺 ID 直接报错停。
    key = a.store.strip().casefold()
    if key == "kls":
        key = "kinglamansport"
    _sid = next((sid for store, sid in _F.SHOP_IDS.items() if store.casefold() == key), None)
    if not _sid:
        print("[FAIL] 店铺 %s 没有帕沃尔店铺 ID（见 pw_hwc_flow.SHOP_IDS / "
              "pw_update_orders.SHOPS）→ 不能查单，先补映射" % a.store,
              file=sys.stderr)
        return 2
    STORE_SHOP_ID = _sid

    try:
        if (min(a.max_fix, a.max_per_sku) < 0 or a.round < 1
                or date.fromisoformat(a.start) > date.fromisoformat(a.end)):
            raise ValueError
        if a.split:
            split = json.loads(Path(a.split).read_text(encoding="utf-8-sig"))
            numbers = [str(r["ord"]).strip() for r in split["groups"].get("PW", [])]
            pattern = r"[A-Za-z0-9_-]+"
        else:
            text = " ".join(a.pos) if a.pos else Path(a.pos_file).read_text(encoding="utf-8-sig")
            numbers = [v.upper() for v in re.split(r"[\s,，]+", text) if v]
            pattern = r"PO-[A-Z0-9]+(?:-[A-Z0-9]+)*"
            if not numbers:
                raise ValueError
        if any(not re.fullmatch(pattern, v) for v in numbers):
            raise ValueError
        pos = list(dict.fromkeys(numbers))
        out_dir = a.out or os.path.dirname(os.path.abspath(a.split or a.pos_file or "orders.txt"))
        os.makedirs(out_dir, exist_ok=True)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        print("[FAIL] 请检查日期、上限、文件和单号格式；单号列表只填 PO", file=sys.stderr)
        return 2
    tag = "round%d" % a.round

    def log(s):
        print(s, flush=True)

    log("[失败修复] %s 第 %d 轮｜帕沃尔 %d 单｜commit=%s" % (a.store, a.round, len(pos), a.commit))
    if not pos:
        log("   帕沃尔 0 单，跳过")
        return 0

    pw = S.PW()
    pw.login()
    rows = scan(pos, a.start, a.end, log=log, pw=pw)
    want = set(pos)
    # ★ 只处理**本次拆给帕沃尔**的单：恒信那份在这里必然「未下单」，动它会乱下单
    mine = [x for x in rows if str(x.get("po")) in want]
    bad = [x for x in mine if str(x.get("status")) in FIXABLE]
    log("   状态分布 %s；可修候选 %d 单"
        % (dict(Counter(str(x.get("status")) for x in mine)), len(bad)))

    stock_by_sku: dict = {}
    stock_errors = set()
    orders = []
    by_number = {po: [] for po in pos}
    for x in mine:
        by_number[x["po"]].append(x)
    for po, hits in by_number.items():
        if len(hits) != 1:
            orders.append(dict(po=po, manual_reason="扫描缺单" if not hits else "扫描重复"))
            continue
        x = hits[0]
        if x.get("status") == "已下单":
            continue
        sku = str(x.get("sku") or "").strip()
        if x.get("status") not in FIXABLE or (not a.split and x["status"] != "下单失败"):
            orders.append(dict(x, manual_reason="非本轮失败订单"))
            continue
        if not x.get("id") or not sku or re.search(r"\s+/\s+|[,，\r\n]", sku):
            orders.append(dict(x, manual_reason="缺少 ID、SKU 或包含多个产品"))
            continue
        q = ST.relax(sku)
        if not q:
            orders.append(dict(x, manual_reason="无法识别 Seller SKU"))
            continue
        orders.append({"po": x.get("po"), "id": x.get("id"), "status": x.get("status"),
                       "sku": sku, "seller_sku": q, "wh": x.get("wh"), "err": x.get("err")})
        if q not in stock_by_sku and q not in stock_errors:
            try:
                stock_by_sku[q] = _stock_rows(pw, q)
            except (Exception, SystemExit):
                stock_errors.add(q)
                log("   [warn] 查库存失败 %s" % q)

    plan = cap_plan(build_plan(orders, stock_by_sku, a.max_per_sku, stock_errors), a.max_fix)
    by_po = {str(o["po"]): o for o in orders}
    fixable = [p for p in plan if p["plan"] in ("SAME_WH", "CROSS_WH", "RETRY")]
    for p in fixable:
        o = by_po.get(p["po"]) or {}
        p["id"] = o.get("id")
        p["sku"] = o.get("sku")
    for p in plan:
        log("  %-8s %-26s %s→%s  Fn:%s→%s  %s"
            % (p["plan"], p["po"], p["from_wh"] or "-", p["to_wh"] or "-",
               p["cur_fn"] or "-", p["fnsku"] or "-", p["why"]))
    plan_p = os.path.join(out_dir, "hwc_fail_%s.json" % tag)
    Path(plan_p).write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    log("   方案落盘 %s" % plan_p)

    res = {"plan": summarize(plan), "items": [], "place": None, "fixed_ok": []}
    if fixable:
        try:
            pg = _open_split([p["po"] for p in fixable], tag, log=log)
        except (Exception, SystemExit) as exc:
            log("页面初始化失败：" + type(exc).__name__)
            return 2
        for p in fixable:
            r = apply_one(pg, p, a.commit, log=log, pw=pw)
            res["items"].append(r)
            label = "预演" if r["would_apply"] and not a.commit else ("OK" if r["ok"] else "FAIL")
            log("   %s %-26s %s" % (label, p["po"], r["why"]))
        eligible = "ok" if a.commit else "would_apply"
        ok_po = [r["po"] for r in res["items"] if r[eligible]]
        res["place"] = place(pg, ok_po, a.commit, log=log, expected={p["po"]: p for p in fixable})
        fixed_ok = list(res["place"].get("ok_po", [])) if a.commit else []
        res["fixed_ok"] = fixed_ok
        res["plan"] = summarize(plan, fixed_ok)
    res_p = os.path.join(out_dir, "hwc_fail_fix_%s.json" % tag)
    Path(res_p).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    log("[失败修复] 小结 %s｜%s" % (json.dumps(res["plan"], ensure_ascii=False), res_p))
    placed = set(res["fixed_ok"])
    stuck = [r["po"] for r in res["items"] if a.commit and (
        r["partial"] or r["commit_uncertain"] or (r["ok"] and r["po"] not in placed))]
    if stuck:
        log("   ⚠ 部分完成或未确认下单，请核对：%s" % ", ".join(stuck[:8]))
        return 42
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
