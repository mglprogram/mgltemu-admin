# -*- coding: utf-8 -*-
"""失败单「换 Fnsku 重下」——**完整正确版**（2026-11-25 定稿）。

用户口径：失败单 → 库存页查有货的 Fnsku → 编辑页把原 sku 覆盖成有货的那个 → 再下单代发

★ 已查清的三套字段（曾经搞混，导致「SKU:状态异常无法下单」）：
    订单编辑页 `ck_sku[]` = **平台SKU**      （如 BHY-YOGA-4SetA-L）
    选品器     `ck_sku[]` = **Fnsku**        （如 D14450HD6AL）
    选品器     `pname[]`  = 产品名/Seller sku（如 BS2-YOGA-4SetA-L）
    选品器     `checkboxes value` = **产品 id**（= 编辑页的 `huan_id[]`）

★ 正确替换三件套（必须同时换，只换一个会「状态异常」）：
    huan_id[] = 选品器 pid
    ck_sku[]  = Fnsku
    pname[]   = 选品器 pname

流程：
  ① 库存页 keywords=<Seller sku> 找有货 Fnsku
  ② 选品器 keywords=<Fnsku> 拿 pid/pname/ck_sku
  ③ 编辑页整表单提交（地址原样，只换产品行三件套）
  ④ xiadan_df 下单代发 → 回读状态
"""
from __future__ import annotations

import html as _html
import json
import re
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\pw_orders\lib")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import pw_session as SS  # noqa: E402

BASE = "https://www.powerwarehouse.net/"
STATUSES = ("下单失败", "已下单", "未下单", "已取消")
#: ★★ 2026-12-15 同 `pw_api.py` 的根因修复：这里也写死了 `("2026-11-01","2026-11-25")`。
#:   `query()` 用它过滤 → 11-25 之后的单永远查不到（换 Fnsku 重下那步会判「未查到」）。
#:   改为**调用时**动态算窗口（往前 90 天 ~ 明天）。
DATE = ("2026-11-01", "2026-11-25")     # 保留旧名，下面 date_range() 才是实际用的


def date_range(days: int = 90, today=None):
    """查单日期窗口（动态，不写死）。2026-12-15 修。"""
    import datetime as _dt  # noqa: PLC0415
    t = today or _dt.date.today()
    return ((t - _dt.timedelta(days=days)).isoformat(), (t + _dt.timedelta(days=1)).isoformat())


DATE = date_range()        # 兼容旧引用：导入时按当天算（别再写死）


def clean(c: str) -> str:
    c = re.sub(r"<[^>]+>", " ", c)
    return re.sub(r"\s+", " ", c.replace("&nbsp;", " ")).strip()


# ------------------------------------------------------------------ 查订单
def query(pw, po: str) -> str:
    _s, _e = date_range()
    body = {"act": "query_shop_order", "deliver_no": po, "shop_id": "", "ck_id": "",
            "status": "", "start_date": _s, "end_date": _e,
            "country": "", "shop_types": "", "pb_str": "", "page": "1"}
    d = json.loads(pw.post("hwc_shop.php?is_ajax=1", body))
    return d.get("content") or ""


def state(pw, po: str) -> dict:
    c = query(pw, po)
    for oid, tr in re.findall(r'<tr class="tr_html_(\d+)[^"]*">(.*?)</tr>', c, re.S):
        if po not in tr:
            continue
        txt = clean(tr)
        st = next((s for s in STATUSES if s in tr), "")
        err = ""
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S):
            cc = clean(cell)
            if "条" in cc and "下单" in cc:
                err = cc
        sku = re.search(r"平台SKU\s*[:：]\s*(\S+)", txt)
        wh = re.search(r"发货仓库\s*[:：]\s*(\S+)", txt)
        return {"id": oid, "status": st, "err": err[:130],
                "sku": sku.group(1) if sku else "", "wh": wh.group(1) if wh else ""}
    return {"id": "", "status": "查不到", "err": "", "sku": "", "wh": ""}


# ------------------------------------------------------------------ 找产品
def picker_lookup(pw, fnsku: str, ck: str = "22") -> dict:
    """选品器里按 Fnsku 搜，返回 `{pid, pname, ck_sku, fh_weight}`。"""
    u = ("deliver.php?act=add_products&type=view&user_id=14450&user_name=&ck=%s"
         "&keywords=%s" % (ck, fnsku))
    t = pw.get(u)
    t = t if isinstance(t, str) else str(t)
    blocks = re.split(r'(?=<input type="checkbox" name="checkboxes")', t)
    for b in blocks:
        m = re.match(r'<input type="checkbox" name="checkboxes"\s+class="checkboxes"\s+'
                     r'value="(\d+)"', b)
        if not m:
            continue
        head = b[:1600]

        def g(name):
            mm = re.search(r'name="%s" class="[^"]*" value="([^"]*)"' % re.escape(name),
                           head)
            return mm.group(1) if mm else ""

        if g("ck_sku[]").upper() == fnsku.upper():
            return {"pid": m.group(1), "pname": g("pname[]"),
                    "ck_sku": g("ck_sku[]"), "fh_weight": g("fh_weight[]")}
    return {}


# ------------------------------------------------------------------ 读/写表单
def read_form(pw, oid: str) -> list:
    """同名字段 **input 优先**（city 的隐藏 input 优先于级联 select）。"""
    r = pw.get("hwc_shop.php?act=edit_order&id=%s" % oid)
    t = r if isinstance(r, str) else str(r)
    m = re.search(r'<form[^>]*name="myform"[^>]*>(.*?)</form>', t, re.S | re.I)
    body = m.group(1) if m else t
    inputs, selects = [], []
    for tag in re.findall(r"<input[^>]*>", body, re.I):
        nm = re.search(r'name="([^"]*)"', tag)
        if not nm:
            continue
        n = nm.group(1)
        typ = (re.search(r'type="([^"]*)"', tag) or [None, "text"])[1].lower()
        if typ in ("button", "submit", "reset", "file", "image"):
            continue
        if typ in ("checkbox", "radio") and "checked" not in tag.lower():
            continue
        val = re.search(r'value="([^"]*)"', tag)
        v = _html.unescape(val.group(1)) if val else ""
        if v.startswith("'+") or v.startswith('"+'):
            v = ""
        inputs.append((n, v))
    for n, inner in re.findall(
            r'<select[^>]*name="([^"]*)"[^>]*>(.*?)</select>', body, re.S | re.I):
        s = re.search(r'<option[^>]*value="([^"]*)"[^>]*selected', inner, re.I)
        selects.append((n, _html.unescape(s.group(1)) if s else ""))
    have = {n for n, _v in inputs}
    return list(inputs) + [(n, v) for n, v in selects if n not in have]


def post_edit(pw, pairs: list) -> dict:
    data = urllib.parse.urlencode(pairs, doseq=True).encode()
    req = urllib.request.Request(BASE + "hwc_shop.php", data=data, method="POST")
    req.add_header("User-Agent", "Mozilla/5.0")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    req.add_header("X-Requested-With", "XMLHttpRequest")
    req.add_header("Referer", BASE + "hwc_shop.php?act=edit_order")
    with pw.op.open(req, timeout=pw.timeout) as r:
        txt = r.read().decode("utf-8", "replace")
    try:
        return json.loads(txt)
    except Exception:  # noqa: BLE001
        return {"error": -1, "msg": txt[:200]}


def reship(pw, oid: str) -> dict:
    r = pw.post("hwc_shop.php?act=xiadan_df&id=%s&is_ajax=1" % oid, {})
    try:
        return json.loads(r if isinstance(r, str) else json.dumps(r))
    except Exception:  # noqa: BLE001
        return {"error": -1, "msg": str(r)[:150]}


# ------------------------------------------------------------------ 主流程
def fix_order(pw, po: str, new_fnsku: str, ck: str = "", apply=False, log=print) -> dict:
    st0 = state(pw, po)
    oid = st0.get("id")
    log("   单号 %s id=%s 状态=%s 仓库=%s 平台SKU=%s"
        % (po, oid, st0["status"], st0.get("wh"), st0["sku"]))
    if not oid:
        return {"ok": False, "why": "查不到订单"}

    # ★ 2026-11-25：选品器的 ck 必须与**订单当前仓**一致，否则选不到该仓的产品
    if not ck:
        ck = {"加州3仓": "22", "加州三仓": "22",
              "kansas仓": "10", "kansas": "10"}.get(st0.get("wh") or "", "22")
        log("   选品器 ck=%s（订单仓 %s）" % (ck, st0.get("wh") or "?"))

    # ★ 2026-11-25 用户令：「去库存链接，通过关键词查拿到 sku 即可」
    #   ⇒ 库存页 keywords 已给出 Fnsku + Seller sku + 仓，直接用；
    #     选品器只在拿不到 pid 时兜底（部分场景 huan_id 需要它）。
    prod = {"pid": "", "pname": "", "ck_sku": new_fnsku}
    try:
        from pw_fix_with_wh import stock_candidates  # noqa: PLC0415
        cands = stock_candidates(pw, new_fnsku)
        hit = next((c for c in cands
                    if c["fnsku"].upper() == new_fnsku.upper()), None)
        if hit:
            prod = {"pid": "", "pname": hit["seller"], "ck_sku": hit["fnsku"],
                    "wh": hit["wh"], "stock": hit["stock"]}
            log("   库存页 → %s / %s / %s（库存 %s）"
                % (hit["fnsku"], hit["seller"], hit["wh"], hit["stock"]))
    except Exception as ex:  # noqa: BLE001
        log("   库存页查询失败（%s）→ 试选品器" % str(ex)[:60])

    if not prod.get("pname"):
        got = picker_lookup(pw, new_fnsku, ck)
        log("   选品器 → pid=%s pname=%s ck_sku=%s"
            % (got.get("pid"), got.get("pname"), got.get("ck_sku")))
        if got.get("pid"):
            prod = got
    if not prod.get("pname") and not prod.get("pid"):
        return {"ok": False, "why": "库存页与选品器都查不到 Fnsku %s" % new_fnsku}

    fields = read_form(pw, oid)
    addr = {n: v for n, v in fields if n in ("country", "city_name", "city", "district")}
    log("   地址: %s" % json.dumps(addr, ensure_ascii=False))
    if any(not v or v == "0" for v in addr.values()):
        return {"ok": False, "why": "地址字段不完整，拒绝提交（会写坏地址）: %s" % addr}

    if not apply:
        return {"ok": True, "dry": True, "oid": oid, "prod": prod, "addr": addr}

    pairs = []
    for n, v in fields:
        if n == "huan_id[]" and prod.get("pid"):
            v = prod["pid"]
        elif n == "ck_sku[]":
            v = prod.get("ck_sku") or new_fnsku
        elif n == "pname[]" and prod.get("pname"):
            v = prod["pname"]
        pairs.append((n, v))
    r = post_edit(pw, pairs)
    log("   edit_update → error=%s msg=%s" % (r.get("error"), str(r.get("msg"))[:60]))

    st1 = state(pw, po)
    log("   回读 平台SKU=%s 状态=%s" % (st1["sku"], st1["status"]))

    d = reship(pw, oid)
    log("   下单代发 → %s" % str(d.get("msg"))[:90])
    import time  # noqa: PLC0415
    time.sleep(3)
    st2 = state(pw, po)
    log("   最终 状态=%s｜%s" % (st2["status"], st2["err"][:90]))
    return {"ok": st2["status"] not in ("下单失败", "未下单", "?", ""),
            "before": st0["status"], "after": st2["status"],
            "err": st2["err"], "api": str(d.get("msg"))[:100]}


if __name__ == "__main__":
    po = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = sys.argv[2] if len(sys.argv) > 2 else ""
    do = "--apply" in sys.argv
    p = SS.PW()
    p.login()
    print(json.dumps(fix_order(p, po, fn, apply=do), ensure_ascii=False)[:700])
