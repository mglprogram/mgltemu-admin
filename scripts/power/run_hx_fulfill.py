#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_hx_fulfill.py — 恒信（HX）领星 OMS 发货**独立流水线**。

用户 2026-11-11：「把 hx-lingxing-fulfill 这个 skill pipeline 化」。

步骤顺序的唯一定义在 `data/hx_fulfill_pipeline.json → steps`（8 步），本文件只负责
「怎么跑」。页面动作实现全部在 `hx_oms_ship.py`（skill 的可执行版），这里只做编排。

用法
----
    python scripts/power/run_hx_fulfill.py --pos-file <txt>                 # 只看计划（dry）
    python scripts/power/run_hx_fulfill.py --pos-file <txt> --confirm       # 真跑
    python scripts/power/run_hx_fulfill.py --split <split.json> --confirm   # 直接吃拆仓结果
    python scripts/power/run_hx_fulfill.py --pos A,B,C --only search,verify
    python scripts/power/run_hx_fulfill.py --pos-file <txt> --stage ship    # 整链调用用

退出码：0=全部有终态（处理中/已发货）；42=有失败或未查到的单；2=参数/文件问题。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hx_oms_ship as D  # noqa: E402

#: ★ 2026-11-12 用户令：「把昨天去领星发货的 skill 替代成 api 接口」。
#:   页面那条路（D）保留作兜底（`--stage ship-ui`），**默认走 OpenAPI**：
#:   `scripts/oms/hx_ship_api.py`（建出库单 = 分配仓库&物流 + 审核）。
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "oms"))
try:
    import hx_ship_api as A  # noqa: E402
except Exception as _ex:                                     # noqa: BLE001
    A = None
    print("[WARN] hx_ship_api 不可用（%s）—— 只能用 UI 兜底" % str(_ex)[:120],
          file=sys.stderr)

SPEC_DEFAULT = os.path.join(HERE, "data", "hx_fulfill_pipeline.json")
#: 写操作（改平台状态），不给 --confirm 一律跳过
WRITE_STEPS = ("allocate", "fetch_track", "api_create", "gw_assign", "gw_approve")

#: 内部网关脚本（`scripts/oms/hx_ship_gw.js`）：**真发货**走这条
GW_JS = os.path.join(os.path.dirname(HERE), "oms", "hx_ship_gw.js")

#: 整链（`run_temu_fulfill.step_hx_ship`）用的**段**映射：段名 → 本文件 steps 子序列。
#: 子序列顺序仍由 `data/hx_fulfill_pipeline.json` 决定；这里只是「取哪几段」。
STAGES = {
    # ★ 2026-11-12 用户令「接进去」：默认＝**内部网关 5 步**（真发货，实测 86 单到「处理中」）。
    #   公开 OpenAPI 只能出 status=0 草稿、没有审核接口 ⇒ 降为 `precheck` 只做对码预检。
    "ship": ("gw_plan", "gw_carriers", "gw_assign", "gw_approve", "gw_verify"),
    # 只做对码预检（公开 API，不写任何单据）
    "precheck": ("api_sku_map", "api_prepare", "api_summary"),
    # 旧默认（公开 API 5 步）：**只剩预检意义**，`api_create` 现在默认拒绝建草稿
    "ship-api": ("api_sku_map", "api_prepare", "api_create", "api_verify", "api_summary"),
    # 只回读（API）
    "verify": ("gw_verify",),
    # 兜底：昨天的页面自动化（OMS 改版后不稳，仅急用）
    "ship-ui": ("open", "pending_tab", "page_size", "search", "select_all",
                "allocate", "fetch_track", "verify", "summary"),
    "ui-verify": ("open", "verify", "summary"),
    "ui-search": ("open", "pending_tab", "page_size", "search", "verify"),
}

#: 会碰紫鸟 OMS 窗口（`TK-Savonire-YJF`）的步骤 —— 只有这些需要拿 `HX-OMS` 锁。
#: ★ 2026-11-12 用户令：「把 hx-oms 串行下沉到 run_hx_fulfill.py 的窗口锁，手跑也安全」。
#:   以前串行只存在于 `run_fulfill_daily_inner.EXCLUSIVE_GROUPS["hx-oms"]`（BANGL/BSGL/BD），
#:   手跑、或别的会话/脚本同时动 OMS 时完全没保护 ⇒ 两路 CDP 互相改单、attach 还可能连错窗口。
BROWSER_STEPS = ("gw_assign", "gw_approve", "gw_verify",
                 "open", "pending_tab", "page_size", "search", "select_all",
                 "allocate", "fetch_track", "verify", "summary")

#: ★★ 2026-12-08 修（用户令「修复领星下单没跑」）：默认等锁时间 900s→10800s（3h）。
#:   真机 12-08：6 店共用同一扇 OMS 窗口串行，BAN 持锁 2250s、BHY 2127s、BS 1082s，
#:   排在后面的 BEL(902.7s)/KLS(905.3s) 刚好卡在 900s 上限就放弃 → 整店没发货。
#:   等锁上限必须 >= 全店排队总时长（与 STORE_TIMEOUT=3h 对齐），否则后到的店必挂。
#:   等不到仍只是本店 skip（WindowBusy），不会误操作，所以长等待是安全的。
HX_LOCK_WAIT_DEFAULT = 10800.0


def _hx_lock(store: str, log=print):
    """领星 OMS 单窗口锁（跨店 / 跨进程串行，键 `HX-OMS`）。

    `HX_LOCK_WAIT`（默认 10800s = 3h，见 HX_LOCK_WAIT_DEFAULT）内等锁；等不到抛 `WindowBusy`。
    2026-12-08 前默认 900s，导致多店排队时后到的店必挂（见 HX_LOCK_WAIT_DEFAULT 注释）。
    没拿到窗口锁模块时**不拦人**（退化成原来的行为），只在日志里说明。
    """
    try:
        pp = os.path.dirname(HERE)
        if pp not in sys.path:
            sys.path.insert(0, pp)
        from window_lock import window_lock  # noqa: PLC0415
    except Exception as ex:                       # noqa: BLE001
        log("[锁] 拿不到窗口锁模块（%s）→ 不加锁继续跑" % str(ex)[:120])
        import contextlib  # noqa: PLC0415
        return contextlib.nullcontext()
    return window_lock(os.environ.get("HX_LOCK_KEY", "HX-OMS"),
                       "hx-fulfill-%s" % (store or "all"),
                       wait_seconds=float(os.environ.get("HX_LOCK_WAIT",
                                                         str(HX_LOCK_WAIT_DEFAULT))),
                       log=lambda m: log("   [锁] %s" % m))


def _read_json(p: str) -> dict:
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def load_pos(split: str, pos_file: str, pos: str) -> list:
    out = []
    if pos:
        out += [x.strip() for x in pos.replace("\n", ",").split(",") if x.strip()]
    if pos_file and os.path.exists(pos_file):
        with open(pos_file, encoding="utf-8") as f:
            out += [x.strip() for x in f if x.strip()]
    if split and os.path.exists(split):
        d = _read_json(split)
        for r in ((d.get("groups") or {}).get("HX") or []):
            o = str(r.get("ord") or "").strip()
            if o:
                out.append(o)
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- 各步

def step_open(ctx: dict, log=print) -> dict:
    D.ensure_page(dry=ctx["dry"])
    return {"open": "ok"}


def step_pending_tab(ctx: dict, log=print) -> dict:
    return {"pending_tab": D.step_tab_pending()}


def step_page_size(ctx: dict, log=print) -> dict:
    D.step_page_size()
    return {"page_size": 200}


def step_search(ctx: dict, log=print) -> dict:
    n = D.step_search(ctx["pos"])
    ctx["found"] = n
    return {"search": n}


def step_select_all(ctx: dict, log=print) -> dict:
    D.step_select_all()
    return {"select_all": "ok"}


def step_allocate(ctx: dict, log=print) -> dict:
    r = D.step_allocate(dry=ctx["dry"])
    ctx["alloc"] = r
    return r


def step_fetch_track(ctx: dict, log=print) -> dict:
    r = D.step_wait_track(ctx["pos"])
    ctx["retry"] = r
    return r


def step_verify(ctx: dict, log=print) -> dict:
    # ★ 2026-11-12 修：`fetch_track` 会把页面切到「待获取平台面单」页签 ⇒ 那时再 dump_rows 读到的是
    #   另一个页签（现象：明明搜到了 6 单，回读却「未查到 6」/ 全判失败）。回读前先切回「待处理」并重贴单号。
    try:
        D.step_tab_pending()
        D.step_search(ctx["pos"])
    except Exception as ex:                             # noqa: BLE001
        log("   ⚠ 回读前重建筛选失败（继续读当前页）：%s" % str(ex)[:150])
    rows = D.dump_rows(ctx["pos"])
    ok, bad = [], []
    for r in rows:
        po = str(r.get("platformOrderNo") or "").strip()
        st = str(r.get("status") or "").strip()
        if any(s in st for s in D.OK_STATUS):
            ok.append({"po": po, "status": st, "wh": r.get("sendWhName"),
                       "channel": r.get("logisticsChannelName"),
                       "track": r.get("trackNo")})
        else:
            bad.append({"po": po, "status": st,
                        "err": str(r.get("auditCause") or "")[:200]})
    found = {str(r.get("platformOrderNo") or "").strip() for r in rows}
    missing = [p for p in ctx["pos"] if p not in found]
    ctx["ok"], ctx["bad"], ctx["missing"] = ok, bad, missing
    path = os.path.join(ctx["out_dir"], "hx_oms_ship.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"store": "HX", "total": len(ctx["pos"]), "found": len(found),
                   "ok": ok, "fail": bad, "missing": missing,
                   "retry": ctx.get("retry") or {}}, f, ensure_ascii=False, indent=1)
    log("   回读：处理中/已发货 %d｜失败 %d｜未查到 %d"
        % (len(ok), len(bad), len(missing)))
    return {"ok": len(ok), "fail": len(bad), "missing": len(missing), "path": path}


def step_summary(ctx: dict, log=print) -> dict:
    ok = ctx.get("ok") or []
    bad = ctx.get("bad") or []
    miss = ctx.get("missing") or []
    c = {}
    for x in ok:
        c[x.get("status") or "?"] = c.get(x.get("status") or "?", 0) + 1
    log("   [汇总] 共 %d 单：成功 %s｜失败 %d｜未查到 %d"
        % (len(ctx["pos"]), c or "-", len(bad), len(miss)))
    for b in bad[:10]:
        log("     ✗ %-24s %-10s %s" % (b.get("po"), b.get("status"),
                                       str(b.get("err") or "")[:80]))
    for m in miss[:10]:
        log("     ? %-24s 未查到（可能不在待处理页签/尚未同步）" % m)
    res = {"total": len(ctx["pos"]), "ok": len(ok), "fail": len(bad),
           "missing": len(miss), "counts": c}
    ctx["result"] = res
    return res


# ---------------------------------------------------------------- API 版（默认）
#
# 2026-11-12 用户令：用 OpenAPI 替代页面自动化。真正的实现在 `scripts/oms/hx_ship_api.py`
# （建出库单 = UI 的「分配仓库&物流 + 确定并审核」），这里只把它拆成流水线步骤。

# ---------------------------------------------------------------- 内部网关（真发货）

def _gw(stage: str, ctx: dict, log=print, extra: list | None = None) -> tuple:
    """跑 `hx_ship_gw.js --stage <stage>`（内部网关 HTTP API，走已登录的 OMS 页面）。

    返回 `(rc, tail)`。**写阶段**（gw_assign / gw_approve）只有 `--confirm` 才带 `--apply`。
    """
    if not os.path.exists(GW_JS):
        raise RuntimeError("找不到网关脚本 %s" % GW_JS)
    args = [GW_JS, "--stage", stage, "--out", os.path.abspath(ctx["out_dir"])]
    if ctx.get("store"):
        args += ["--store", ctx["store"]]
    if ctx.get("split"):
        args += ["--split", os.path.abspath(ctx["split"])]
    if ctx.get("pos_file"):
        args += ["--pos-file", os.path.abspath(ctx["pos_file"])]
    if stage in ("gw_assign", "gw_approve") and ctx.get("confirm") and not ctx.get("dry"):
        args += ["--apply"]
    args += list(extra or [])
    log("   $ node %s" % " ".join(os.path.basename(a) if i == 0 else a
                                 for i, a in enumerate(args)))
    try:
        p = subprocess.run(["node"] + args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=7200,
                           cwd=os.path.dirname(os.path.dirname(HERE)))
    except FileNotFoundError:
        raise RuntimeError("本机没有 node，跑不了 `hx_ship_gw.js`") from None
    except subprocess.TimeoutExpired:
        return 124, "超时（7200s）"
    tail = (p.stdout or "")[-4000:]
    if p.returncode != 0:
        tail += "\n[stderr]\n" + (p.stderr or "")[-1500:]
    return p.returncode, tail


def _gw_art(ctx: dict, name: str, default=None):
    p = os.path.join(ctx["out_dir"], name)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                        # noqa: BLE001
        return default


def step_gw_plan(ctx: dict, log=print) -> dict:
    """① 从拆仓结果取本批 HX 单号 → `gw_plan.json`（只读）。"""
    rc, tail = _gw("gw_plan", ctx, log)
    for ln in (tail or "").strip().splitlines()[-4:]:
        log("   " + ln[:200])
    if rc != 0:
        raise RuntimeError("gw_plan 失败（rc=%s）" % rc)
    doc = _gw_art(ctx, "gw_plan.json", {})
    return {"gw_plan": doc.get("count", 0)}


def step_gw_carriers(ctx: dict, log=print) -> dict:
    """② 从 `shein_label_<店>.json` 取每单承运商 → `gw_carriers.json`（只读）。

    没带承运商审核后会先落「生成出库单失败」，靠 OMS 自己重试才补——带上就一次到位。
    """
    rc, tail = _gw("gw_carriers", ctx, log)
    for ln in (tail or "").strip().splitlines()[-3:]:
        log("   " + ln[:200])
    if rc != 0:
        raise RuntimeError("gw_carriers 失败（rc=%s）" % rc)
    doc = _gw_art(ctx, "gw_carriers.json", {})
    return {"gw_carriers": len(doc or {})}


def step_gw_assign(ctx: dict, log=print) -> dict:
    """③ 逐单「分配仓库&物流」（写）：USW01 + 上传物流面单 + 承运商。"""
    rc, tail = _gw("gw_assign", ctx, log)
    for ln in (tail or "").strip().splitlines()[-8:]:
        log("   " + ln[:200])
    if rc != 0:
        raise RuntimeError("gw_assign 失败（rc=%s）" % rc)
    rows = _gw_art(ctx, "gw_assign.json", []) or []
    ok = len([x for x in rows if x.get("ok")])
    unpair = [x for x in rows if x.get("why") == "未做产品配对"]
    if unpair:
        log("   ⚠ %d 单未做产品配对（`productInfoList[].sku` 为空）：%s"
            % (len(unpair), ", ".join(x.get("po", "") for x in unpair[:5])))
    return {"gw_assign": ok, "total": len(rows), "unpaired": len(unpair)}


def step_gw_approve(ctx: dict, log=print) -> dict:
    """④ 「确认并审核」（写）：分批 batchApprove；失败自动转待处理带承运商重试一轮。"""
    rc, tail = _gw("gw_approve", ctx, log)
    for ln in (tail or "").strip().splitlines()[-10:]:
        log("   " + ln[:200])
    if rc != 0:
        raise RuntimeError("gw_approve 失败（rc=%s）" % rc)
    rows = _gw_art(ctx, "gw_approve.json", []) or []
    ok = len([x for x in rows if x.get("ok")])
    bad = [x for x in rows if not x.get("ok") and not x.get("dry")]
    # ★ 2026-11-23：审核没通过要**当场报出来**（以前只数 ok 数量，103 单失败也只写个 0，
    #   日志里看不出原因，直到 gw_verify 回读才发现全在「待处理」）。
    if bad:
        log("   ⚠ %d 单审核未通过（首批原因）：" % len(bad))
        for x in bad[:5]:
            log("      %s  %s" % (x.get("po"), str(x.get("why") or "")[:180]))
    return {"gw_approve": ok, "total": len(rows), "fail": len(bad),
            "fail_sample": [{"po": x.get("po"), "why": str(x.get("why") or "")[:200]}
                            for x in bad[:5]]}


def step_gw_verify(ctx: dict, log=print) -> dict:
    """⑤ 回读判定 → `hx_oms_ship.json`（report 直接吃这个文件）。

    判据（用户 2026-11-12 口径）：处理中/已发货/已签收 = 成功；
    `获取异常` = 没买到面单；`生成出库单失败` = 无库存；后两者进失败订单。
    """
    rc, tail = _gw("gw_verify", ctx, log)
    for ln in (tail or "").strip().splitlines()[-6:]:
        log("   " + ln[:200])
    if rc != 0:
        raise RuntimeError("gw_verify 失败（rc=%s）" % rc)
    doc = _gw_art(ctx, "hx_oms_ship.json", {}) or {}
    ok = doc.get("ok") or []
    bad = doc.get("fail") or []
    ctx.setdefault("hx_shipped_ords", set()).update(
        [str(x.get("po")) for x in ok] + [str(x.get("po")) for x in bad])
    res = {"hx_ship": len(doc.get("rows") or []), "ok": len(ok), "fail": len(bad),
           "report": os.path.join(ctx["out_dir"], "hx_oms_ship.json")}
    ctx["result"] = res
    return res


# ---------------------------------------------------------------- API 预检（公开 OpenAPI）

def _api():
    if A is None:
        raise RuntimeError("hx_ship_api 不可用（脚本缺失或导入失败）")
    return A


def step_api_sku_map(ctx: dict, log=print) -> dict:
    """① 拉库存清单建「平台产品名 → 系统SKU」映射（只读，落 oms_sku_map.json）。"""
    a = _api()
    ctx["api"] = a.client()
    ctx["sku_map"] = a.refresh_sku_map(ctx["api"])
    return {"sku_map": len(ctx["sku_map"])}


def step_api_prepare(ctx: dict, log=print) -> dict:
    """② 本批 → 可建单 / 已存在 / SKU 未配对 三类（只读）。"""
    a = _api()
    c = ctx.get("api") or a.client()
    ctx["api"] = c
    mp = ctx.get("sku_map") or a.load_sku_map()
    agg = a.load_orders(ctx.get("split") or "", ctx.get("pos_file") or "")
    if not agg:
        agg = {p: [] for p in ctx["pos"]}
    ctx["agg"] = agg
    # ★ 2026-11-12：查重窗口默认 2 天（当天+昨天）。原来写 7 天要翻 ~180 页、单这一项
    #   就 4~5 分钟；2 天足够挡住「同一批重跑重复建单」。
    exist = a.existing_orders(c, days=int(ctx.get("dedupe_days") or 2))
    # ★ 2026-11-12 真机：`create` 必须带 `countryRegionCode`，否则逐单回
    #   「无对应的国家代码: 」（32 单全灭）。国家从导出订单表取（split.json 没有地址列）。
    countries = a.load_countries(ctx.get("orders_xlsx") or "", log=log)
    if countries:
        log("   国家码：导出表命中 %d 单（其余按 %s）" % (len(countries), a.DEFAULT_COUNTRY))
    ready, dup, unmapped, nosku = a.prepare(agg, mp, exist, countries)
    ctx.update({"ready": ready, "dup": dup, "unmapped": unmapped, "nosku": nosku})
    log("   可建单 %d｜已存在 %d｜SKU 未配对 %d｜无 SKU %d"
        % (len(ready), len(dup), len(unmapped), len(nosku)))
    for u in unmapped[:10]:
        log("     ✗ 未配对 %-22s %s" % (u["po"], ",".join(u["skus"])[:60]))
    return {"ready": len(ready), "existing": len(dup),
            "unmapped": len(unmapped), "no_sku": len(nosku)}


def step_api_create(ctx: dict, log=print) -> dict:
    """③ 分批建出库单（写）。等价 UI 的「分配全部数据 + 确定并审核」。"""
    a = _api()
    ready = ctx.get("ready") or []
    if not ready:
        log("   没有可建单的（全部已存在或 SKU 未配对）")
        ctx["created"] = []
        return {"created": 0}
    ctx["created"] = a.create(ctx["api"], ready)
    okn = len([x for x in ctx["created"] if x.get("ok")])
    log("   建单回执：成功 %d / 失败 %d" % (okn, len(ctx["created"]) - okn))
    for x in ctx["created"][:10]:
        if not x.get("ok"):
            log("     ✗ %-22s %s" % (x["po"], x.get("msg")))
    return {"created": okn, "failed": len(ctx["created"]) - okn}


def step_api_verify(ctx: dict, log=print) -> dict:
    """④ 按单号回读：status 2 仓库处理中 / 3 已出库 = 成功，顺带取运单号（只读）。"""
    a = _api()
    pos = list((ctx.get("agg") or {}).keys()) or ctx["pos"]
    v = a.verify(ctx["api"], pos, days=int(ctx.get("dedupe_days") or 2))
    ctx["api_verify"] = v
    ok = [p for p, x in v.items() if x.get("ok")]
    bad = [p for p, x in v.items() if not x.get("ok")]
    log("   回读：处理中/已出库 %d｜未成 %d" % (len(ok), len(bad)))
    return {"ok": len(ok), "bad": len(bad)}


def step_api_summary(ctx: dict, log=print) -> dict:
    """⑤ 汇总 + 落 `hx_oms_ship.json`（整链 report 读这个文件）。"""
    a = _api()
    v = ctx.get("api_verify") or {}
    ok = [{"po": p, "status": x.get("statusText"), "track": x.get("track"),
           "outboundOrderNo": x.get("outboundOrderNo")}
          for p, x in v.items() if x.get("ok")]
    bad = [{"po": p, "status": x.get("statusText"), "why": x.get("why")}
           for p, x in v.items() if not x.get("ok")]
    rep = {"store": "HX", "mode": "api", "total": len(ctx.get("agg") or {}),
           "applied": bool(ctx.get("confirm")),
           "ready": len(ctx.get("ready") or []),
           "existing": ctx.get("dup") or [], "unmapped": ctx.get("unmapped") or [],
           "no_sku": ctx.get("nosku") or [], "created": ctx.get("created") or [],
           "ok": ok, "fail": bad,
           "missing": [x["po"] for x in bad if not x.get("status")]}
    path = os.path.join(ctx["out_dir"], "hx_oms_ship.json")
    io_open = __import__("io")
    io_open.open(path, "w", encoding="utf-8").write(
        json.dumps(rep, ensure_ascii=False, indent=1))
    log("   [汇总] 共 %d 单：成功 %d｜失败 %d｜未配对 %d｜已存在 %d → %s"
        % (rep["total"], len(ok), len(bad), len(rep["unmapped"]), len(rep["existing"]), path))
    ctx["ok"], ctx["bad"] = ok, bad
    ctx["result"] = {"total": rep["total"], "ok": len(ok), "fail": len(bad),
                     "missing": len(rep["missing"]), "unmapped": len(rep["unmapped"])}
    return ctx["result"]


STEPS = {
    # 内部网关（★ 默认：真发货，实测 86 单到「处理中」）
    "gw_plan": step_gw_plan,
    "gw_carriers": step_gw_carriers,
    "gw_assign": step_gw_assign,
    "gw_approve": step_gw_approve,
    "gw_verify": step_gw_verify,
    # 公开 OpenAPI（只能做对码预检；api_create 已禁止建草稿）
    "api_sku_map": step_api_sku_map,
    "api_prepare": step_api_prepare,
    "api_create": step_api_create,
    "api_verify": step_api_verify,
    "api_summary": step_api_summary,
    # UI 兜底（OMS 改版后不稳，急用才走）
    "open": step_open,
    "pending_tab": step_pending_tab,
    "page_size": step_page_size,
    "search": step_search,
    "select_all": step_select_all,
    "allocate": step_allocate,
    "fetch_track": step_fetch_track,
    "verify": step_verify,
    "summary": step_summary,
}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                                    # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="恒信 领星OMS 发货独立流水线")
    ap.add_argument("--pos", default="", help="平台单号，逗号分隔")
    ap.add_argument("--pos-file", default="", help="单号 txt（一行一个）")
    ap.add_argument("--split", default="", help="拆仓 split.json（取 groups.HX）")
    ap.add_argument("--spec", default=SPEC_DEFAULT, help="步骤定义 json")
    ap.add_argument("--only", default="", help="只跑这些步（逗号分隔）")
    ap.add_argument("--frm", default="", help="从这步开始")
    ap.add_argument("--to", default="", help="到这步结束")
    ap.add_argument("--stage", default="", choices=("",) + tuple(STAGES),
                    help="整链调用用：只跑这一段")
    ap.add_argument("--confirm", action="store_true", help="写操作闸门")
    ap.add_argument("--dry", action="store_true", help="只出计划（写步骤一律跳过）")
    ap.add_argument("--out-dir", default="", help="产物目录")
    ap.add_argument("--orders-xlsx", default="",
                    help="导出订单表（取收件人国家 → create 必填的 countryRegionCode）")
    ap.add_argument("--store", default="",
                    help="店铺（BS/BD/BAN…）：网关段用它选 shein_label_<店>.json 与日志前缀")
    a = ap.parse_args()

    spec = _read_json(a.spec)
    steps = spec.get("steps") or []
    names = [str(s.get("name")) for s in steps]
    if a.stage:
        want = list(STAGES[a.stage])
        picked = [s for s in steps if str(s.get("name")) in want]
    elif a.only:
        want = [x.strip() for x in a.only.split(",") if x.strip()]
        bad = [x for x in want if x not in names]
        if bad:
            print("[FAIL] 不存在的步骤：%s（可选 %s）" % (", ".join(bad), ", ".join(names)),
                  file=sys.stderr)
            return 2
        picked = [s for s in steps if str(s.get("name")) in want]
    else:
        # ★ 2026-11-12 用户令「把领星发货替换成 api 接口」⇒ **默认就是 API 那 5 步**，
        #   不再按 spec 顺序把所有步骤（含 UI 兜底）串起来。
        want = list(STAGES["ship"])
        picked = [s for s in steps if str(s.get("name")) in want]
        if not picked:
            print("[FAIL] spec 里没有 API 步骤（api_sku_map/api_prepare/...），"
                  "更新 data/hx_fulfill_pipeline.json", file=sys.stderr)
            return 2

    pos = load_pos(a.split, a.pos_file, a.pos)
    if not pos:
        print("[FAIL] 没有单号：给 --pos / --pos-file / --split", file=sys.stderr)
        return 2

    day = time.strftime("%Y-%m-%d")
    out_dir = a.out_dir or os.path.join(HERE, "out", day, "hx_oms")
    os.makedirs(out_dir, exist_ok=True)

    logs = []

    def log(s):
        print(s, flush=True)
        logs.append(str(s))

    log("[恒信OMS] %d 单｜%d 步：%s" % (len(pos), len(picked),
                                     " → ".join(str(s.get("name")) for s in picked)))
    ctx = {"pos": pos, "out_dir": out_dir, "confirm": a.confirm, "dry": a.dry,
           # ★ 2026-11-12：API 那几步要自己重读 split 拿 SKU（单号清单只有号、没有 SKU），
           #   所以原始路径必须带进 ctx。
           "split": a.split, "pos_file": a.pos_file,
           # ★ 2026-11-12：create 必须带国家码，而 split.json 没有地址列 ⇒ 回导出表取
           "orders_xlsx": a.orders_xlsx,
           # 网关段要店铺名（挑 shein_label_<店>.json）
           "store": (a.store or "").upper(),
           "params": {}, "ok": [], "bad": [], "missing": []}

    runs = []

    def _run_steps():
        for st in picked:
            name = str(st.get("name"))
            fn = STEPS.get(name)
            ctx["params"] = dict(st.get("params") or {})
            if not fn:
                log("[步骤] %s ✗ 没有实现" % name)
                runs.append({"name": name, "status": "fail", "why": "no-impl"})
                continue
            if (name in WRITE_STEPS or st.get("write")) and not (a.confirm and not a.dry):
                log("[步骤] %s ⊘ 跳过（写操作，缺 --confirm 或在 --dry）" % name)
                runs.append({"name": name, "status": "skip"})
                continue
            t0 = time.time()
            log("[步骤] %s …" % name)
            try:
                out = fn(ctx, log=log) or {}
            except Exception as ex:                          # noqa: BLE001
                dt = round(time.time() - t0, 1)
                log("[步骤] %s ⚠ 失败（不阻断）%.1fs %s" % (name, dt, str(ex)[:300]))
                runs.append({"name": name, "status": "fail", "why": str(ex)[:300],
                             "seconds": dt})
                continue
            dt = round(time.time() - t0, 1)
            log("[步骤] %s ✅ %.1fs %s" % (name, dt, json.dumps(out, ensure_ascii=False)[:200]))
            runs.append({"name": name, "status": "ok", "out": out, "seconds": dt})

    # ★ 2026-11-12 用户令：整段（同一店的这条发货车）占住 `HX-OMS` 窗口锁 ——
    #   领星 OMS 只有一扇紫鸟窗口，两路 CDP 同时改单会互相覆盖、还可能连错窗口。
    #   不碰浏览器的段（precheck 的 api_* / gw_plan / gw_carriers）不拿锁，免得白占。
    needs_lock = any(str(s.get("name")) in BROWSER_STEPS for s in picked)
    if not needs_lock:
        _run_steps()
    else:
        try:
            with _hx_lock(ctx.get("store") or "", log=log):
                _run_steps()
        except Exception as ex:                              # noqa: BLE001
            if type(ex).__name__ != "WindowBusy":
                raise
            log("[锁] 领星 OMS 窗口被别的店/作业占着，等不到 HX-OMS 锁 → 本店本次跳过：%s"
                % str(ex)[:200])
            for st in picked:
                runs.append({"name": str(st.get("name")), "status": "skip",
                             "why": "领星 OMS 窗口被占用（HX-OMS 锁）"})

    res = ctx.get("result") or {}
    doc = {"total": len(pos), "steps": runs, "result": res, "logs": logs[-200:]}
    with open(os.path.join(out_dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    log("已存 %s" % os.path.join(out_dir, "run.json"))

    if a.dry or not a.confirm:
        log("[闸门] 未给 --confirm（或 --dry）：写步骤全部跳过，以上只是计划")
        return 0
    # ★ 2026-11-12 修：`step_summary` 放进 ctx["result"] 的是**计数（int）**，
    #   这里却按列表取 len() ⇒ TypeError（现象：整链 hx_ship rc=1 带 traceback，
    #   明明已经出表却把整店判成硬失败）。按计数相加。
    def _n(v):
        return int(v) if isinstance(v, int) else len(v or [])
    bad = _n(res.get("fail")) + _n(res.get("missing"))
    # ★★ 2026-12-21 根因修复（真机：12-20/21 六店领星连续两天一单没下，上游却收到 rc=0）：
    #   主循环把每个步骤的异常吞掉（gw_verify attach OMS 失败 → steps.fail），
    #   但 `res` 从来没被设置（只有 step_summary / step_gw_verify 成功才写），
    #   于是 bad=0 → **返回 rc=0**。上游 step_hx_ship 看到 rc=0 但没产出 json，
    #   报「没产出结果 json」——真正的原因（OMS attach 失败）被 rc=0 掩盖了。
    #   ⇒ 只要任一选中步骤 fail/skip 且没有成功的结果汇总，就返回非零，让错误暴露。
    _failed_steps = [s for s in runs if s.get("status") in ("fail", "skip")]
    if _failed_steps and not res:
        log("[结果] %d 个步骤失败且没有汇总结果 → 返回 42（不再假报 0）"
            % len(_failed_steps))
        return 42
    return 0 if bad == 0 else 42


if __name__ == "__main__":
    raise SystemExit(main())
