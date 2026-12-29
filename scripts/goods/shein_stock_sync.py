# -*- coding: utf-8 -*-
"""shein_stock_sync.py — SHEIN 按「领星可售天数」双向同步库存。

规则（用户 2026-11-11 确认）：
    可售天数 = 仓内总库存（恒信可用 + 帕沃尔加州3 + Kansas）÷ 7天日均
    · 可售天数 >= 3  → 目标 = ceil(7天日均 × 3)，只加不减：ADD(目标 - 现有)，现有>=目标则不动
    · 可售天数 <  3  → 清零：OVERWRITE 0
    · 7天日均 = 0 或面板查不到该款-尺码 → 不处理（列进 unreachable）

数据源（先刷再算）：
    fetch_pw_stock.py     → pw-stock.json（帕沃尔加州3 + Kansas）
    fetch_stock_track.py  → stock-track.json（领星 LM739 + 并入帕沃尔）

用法：
    # 预览（默认，不提交）
    python scripts\\goods\\shein_stock_sync.py --export "<商家库存导出.xlsx>" --store BAN

    # 真提交（提交前自动再刷一次数据，提交后自动回读）
    python scripts\\goods\\shein_stock_sync.py --export "..." --store BAN --apply

    # 不刷数据 / 只刷领星
    ... --no-refresh | --skip-pw-refresh
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import time
from decimal import Decimal, InvalidOperation
from datetime import date
from pathlib import Path
from statistics import pstdev

ROOT = Path(__file__).resolve().parents[2]

#: σ 还原成日粒度用的窗口天数（3/7/14 天日均是三档**均值**，被 √n 稀释；乘回 √7）
SIGMA_WINDOW = 7.0
sys.path.insert(0, str(ROOT / "scripts" / "goods"))

import shein_stock_api as api  # noqa: E402
import shein_zero_plan as zp   # noqa: E402

STOCK_TRACK = ROOT / "temu-admin" / "public" / "data" / "stock-track.json"


def refresh(skip_pw: bool = False, refresh_track: bool = False,
            panel: bool = True) -> dict:
    """刷库存源：**直接调 `temu-stock-track-panel` 的入口**（用户 2026-12-02 定）。

        run_stock_track_panel.py            ← ① 帕沃尔 ② 领星 ③（跳过九部/十部）④ 发布面板
              --skip-track                  ← 九部/十部有自己的定时任务，别重复抓
              [--skip-pw]                   ← skip_pw=True 时复用刚抓的帕沃尔
              [--no-publish]                ← panel=False 时只抓不发

    为什么不再自己拼 fetch_pw / fetch_linxing：
    以前是「外面抓 ① ② + 里面 --skip-pw --skip-linxing 只做 ③④」，结果九部/十部被重复抓、
    还容易和 TEMU-Stock-Track-Daily 抢发布锁（2026-12-02 实测 rc=2 三次）。
    现在统一走这一条命令，口径与 skill 完全一致；**失败重试一次**（网络抖动）。

    返回 {"面板": rc}（rc=0 成功；rc=2 表示发布门禁没过；其余为失败）。
    """
    cmd = [sys.executable, str(ROOT / "scripts" / "goods" / "run_stock_track_panel.py"),
           "--skip-track"]
    if skip_pw:
        cmd.append("--skip-pw")
    if not panel:
        cmd.append("--no-publish")
    label = "库存面板（帕沃尔+领星%s）" % ("" if panel else "，不发布")
    out: dict[str, int] = {}
    print("[refresh] %s ← %s" % (label, " ".join(cmd[1:])), flush=True)
    t0 = time.time()
    rc = subprocess.call(cmd)
    if rc != 0:
        # 用户 2026-12-02：失败重试一次（发布锁/网络抖动居多）
        print("[refresh] ⚠ %s 第 1 次失败（rc=%s），20 秒后重试一次" % (label, rc), flush=True)
        time.sleep(20)
        rc = subprocess.call(cmd)
    print("[refresh] %s 退出码 %s，%.0fs" % (label, rc, time.time() - t0), flush=True)
    out["面板"] = rc
    # rc≠0 不一定=抓取失败：run_stock_track_panel 的 rc=2 只表示「发布门禁没过」
    # （例：可用内存 <1.2GB 跳过 pnpm build），**帕沃尔/领星其实已经抓成功并落盘**。
    # 所以帕沃尔成败要看 pw-stock.json 在本次调用期间是否被刷新，而不是看面板 rc。
    # （2026-12-06 19:05 实测：rc=2 但 pw-stock 19:08 已更新，却被误判失败 → 整轮库存跳过）
    if not skip_pw:
        ok = True
        try:
            pw = ROOT / "temu-admin" / "public" / "data" / "pw-stock.json"
            mt = pw.stat().st_mtime
            ok = mt >= t0 - 2  # 文件在本次调用开始后（含 2 秒时钟余量）被写过
        except Exception:  # noqa: BLE001
            ok = False
        out["帕沃尔"] = 0 if ok else (rc if rc else 2)
        if rc == 2 and ok:
            print("[refresh] 面板发布被门禁跳过（内存/锁），但库存数据已刷新 → 继续库存调整",
                  flush=True)
    return out


def data_ages() -> str:
    """打印三个数据文件的生成时间，便于判断口径新旧。"""
    from datetime import datetime
    pub = ROOT / "temu-admin" / "public" / "data"
    out = []
    for name, key in (("linxing-stock.json", "generatedAt"), ("pw-stock.json", "generatedAt"),
                      ("stock-track.json", "generatedAt"),
                      ("shipment-track.json", "generatedAt")):
        try:
            d = json.loads((pub / name).read_text(encoding="utf-8"))
            ts = str(d.get(key) or "?")
            age = ""
            try:
                dt = datetime.strptime(ts[:19].replace("/", "-"), "%Y-%m-%d %H:%M:%S")
                age = "（%.1fh 前）" % ((datetime.now() - dt).total_seconds() / 3600.0)
            except Exception:
                pass
            out.append("%s=%s%s" % (name.replace(".json", ""), ts, age))
        except Exception:
            out.append("%s=缺失" % name)
    return " | ".join(out)


def load_panel(pub_dir: Path = None) -> dict:
    """全部款-尺码，口径与看板「库存跟踪 → 领星明细总库存」完全一致：

        总库存 = 恒信可用（linxing-stock.json，LM739 USW01）
               + 帕沃尔 加州3 + 帕沃尔 Kansas（pw-stock.json）
        7天日均 = linxing-stock.json 的 daily（= 页面「7天日均」列）
        可售天数 = 总库存 ÷ 7天日均

    key = (款号, 套系, 尺码) 全小写；覆盖 38 个款号 / 800+ 个款-尺码，
    **不再局限于 stock-track.json 里那 14 个跟踪款号**（2026-11-11 修）。
    """
    import fetch_stock_track as fst

    pub = Path(pub_dir or (ROOT / "temu-admin" / "public" / "data"))
    lx = json.loads((pub / "linxing-stock.json").read_text(encoding="utf-8"))
    pw = json.loads((pub / "pw-stock.json").read_text(encoding="utf-8"))

    panel: dict[tuple, dict] = {}

    def rec(k):
        return panel.setdefault(k, dict(lxAvail=0.0, lxTotal=0.0, transit=0.0, daily=None,
                                        daily3=None, daily14=None,
                                        pw3=0.0, pwk=0.0, pwTransit=0.0))

    for it in lx.get("items") or []:
        k = (_code_norm(it.get("code")), str(it.get("variant") or "").lower(),
             str(it.get("size") or "").lower())
        if not all(k):
            continue
        r = rec(k)
        r["lxAvail"] += fst.num(it.get("avail"))
        r["lxTotal"] += fst.num(it.get("total"))
        r["transit"] += fst.num(it.get("transit"))
        # 面板「3天/7天/14天日均」三列（2026-11-11 用户在看板加的）
        for fld, name in (("daily3", "daily3"), ("daily", "daily"), ("daily14", "daily14")):
            d = it.get(fld)
            if d is not None:
                r[name] = max(r[name] or 0.0, fst.num(d))

    for it in pw.get("items") or []:
        wh = str(it.get("wh") or "")
        if wh not in ("加州3仓", "kansas仓"):
            continue
        parsed = fst.split_sku_any(str(it.get("sku") or "")) or \
            fst.split_sku(str(it.get("name") or ""))
        if not parsed:
            continue
        code, variant, size = parsed
        k = (_code_norm(code), str(variant or "").lower(), str(size or "").lower())
        r = rec(k)
        stock = fst.num(it.get("stock"))
        r["pwTransit"] += fst.num(it.get("transit"))
        if wh == "加州3仓":
            r["pw3"] += stock
        else:
            r["pwk"] += stock

    for r in panel.values():
        r["total"] = r["lxAvail"] + r["pw3"] + r["pwk"]
        r["daily"] = r["daily"] if (r["daily"] or 0) > 0 else 0.0
        r["days"] = round(r["total"] / r["daily"], 2) if r["daily"] > 0 else None
        r["transitAll"] = r["transit"] + r["pwTransit"]

    # stock-track.json 只做**兜底**：新鲜数据（linxing-stock + pw-stock）里没有的
    # 「款-套系-尺码」才用它。
    #
    # ⚠ 2026-11-12 用户报「203311-4SetA 后两个码没库存 / 数字对不上」后查出的 bug：
    #   原来这里是**无条件覆盖**，把看板「库存跟踪」（14 个跟踪款号，定时任务 05:40 才刷）
    #   的旧快照盖在刚刷新的领星/帕沃尔上 ⇒ 203311-4SetA 的 L/M/S 被写成
    #   68/226/58（= 旧快照 avail×2），而领星实际可用是 0、帕沃尔只有 34/113/27
    #   ⇒ 仓内虚高，既不该清零的没清、也可能多挂货。
    #   现在改成「新鲜优先，只在缺 key 时用快照」。
    try:
        st = json.loads((pub / "stock-track.json").read_text(encoding="utf-8"))
        for _, src in (st.get("sources") or {}).items():
            for style in src.get("styles") or []:
                for v in style.get("variants") or []:
                    for row in v.get("rows") or []:
                        code = str(row.get("code") or "").lower()
                        size = str(row.get("size") or "").lower()
                        var = str(v.get("variant") or "").lower()
                        if not code or not size:
                            continue
                        k = (code, var, size)
                        if k in panel:
                            continue                    # 有新鲜数据 → 不用旧快照
                        lx_total = row.get("lxTotal")
                        total = fst.num(row.get("stock") if lx_total is None else lx_total)
                        daily = fst.num(row.get("daily"))
                        panel[k] = dict(lxAvail=fst.num(row.get("lxAvail")), lxTotal=total,
                                        transit=fst.num(row.get("transit")), daily=daily,
                                        daily3=None, daily14=None,
                                        pw3=0.0, pwk=0.0, pwTransit=0.0, total=total,
                                        transitAll=fst.num(row.get("transit")),
                                        days=round(total / daily, 2) if daily > 0 else None,
                                        src="stock-track")
    except Exception as e:
        print("  [warn] 读 stock-track.json 失败，全部用 linxing+pw 推算：%s" % e)
    return panel


_ETA_CACHE: dict | None = None


def load_eta(pub_dir: Path = None, use_cache: bool = True) -> dict:
    """`{(款号,套系,尺码): 预计上架天数}` —— 按头程真实 ETA 算，替代固定 45 天。

    数据源：`temu-admin/public/data/shipment-track.json`（领星 OMS 入库单 + 头程跟踪，
    `predictedShelf` = 预计上架日；2026-11-14 实测 296 票全有值、中位 17 天）。
    同一个 key 有多票在途时取**最早**那一票（先到的那批先能发）。
    已过期的票按 0 天算（当“随时到”）；没票的 key 不出现在结果里，
    调用方自行回落 `--lead-days`（默认 45 天）。
    """
    global _ETA_CACHE
    if _ETA_CACHE is not None and use_cache:
        return _ETA_CACHE
    from datetime import date, datetime

    pub = Path(pub_dir or (ROOT / "temu-admin" / "public" / "data"))
    out: dict[tuple, float] = {}
    try:
        d = json.loads((pub / "shipment-track.json").read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("  [warn] 读 shipment-track.json 失败，ETA 全部回落固定交期：%s" % e)
        _ETA_CACHE = {}
        return _ETA_CACHE
    today = date.today()
    for r in d.get("rows") or []:
        ps = str(r.get("predictedShelf") or "")[:10]
        if not ps:
            continue
        try:
            days = (date.fromisoformat(ps) - today).days
        except Exception:      # noqa: BLE001
            continue
        days = max(0, days)
        # 已经收完货的票不再算在途
        if r.get("receivedQty") and r.get("totalQty") and r["receivedQty"] >= r["totalQty"]:
            continue
        for s in r.get("skus") or []:
            style = str(s.get("style") or "")
            size = str(s.get("size") or "")
            k = norm_key("%s-%s" % (style, size)) if (style and size) else None
            if not k or not k[2]:
                continue
            if k not in out or days < out[k]:
                out[k] = float(days)
    _ETA_CACHE = out
    if out:
        vals = sorted(out.values())
        print("  [eta] 头程 ETA 覆盖 %d 个「款-套系-尺码」（中位 %.0f 天，范围 %.0f~%.0f）"
              % (len(out), vals[len(vals) // 2], vals[0], vals[-1]))
    return out



def load_ledger(xlsx: str, store: str, sheet: str = "总销售表") -> dict:
    """读库存管理表 总销售表 → 每个「款号-套系-尺码」的三档日均 + 其中该店自己的日均。

    返回 {(code, variant, size): dict(sum3, sum7, sum14, store3, store7, store14)}，
    其中 sum* = 全渠道相加（= 看板口径），store* = 只取 `SHEIN-<store>-` 那一行。
    σ_d 用 (sum3, sum7, sum14) 的离散度估。
    """
    try:
        import openpyxl
    except ImportError:
        return {}
    p = Path(xlsx)
    if not p.exists():
        print("[ledger] 文件不存在：%s" % p)
        return {}
    try:
        from ledger_daily import _PREFIX_RE  # noqa: PLC0415
    except Exception:
        _PREFIX_RE = None
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    ws = wb[sheet] if sheet in wb.sheetnames else wb.worksheets[0]
    it = ws.iter_rows(min_row=1, values_only=True)
    hdr = [str(x or "").strip() for x in next(it)]
    need = ["MSKU", "最近3天日均", "最近7天日均", "最近14天日均"]
    if not all(h in hdr for h in need):
        print("[ledger] 表头缺列，需要 %s；实际 %s" % (need, hdr[:10]))
        return {}
    iM, i3, i7, i14 = (hdr.index(h) for h in need)
    store_pfx = "SHEIN-%s-" % store.upper()

    def num(v):
        try:
            return float(v or 0)
        except (TypeError, ValueError):
            return 0.0

    out: dict[tuple, dict] = {}
    for r in it:
        if not r or not r[iM]:
            continue
        msku = str(r[iM])
        if _PREFIX_RE is not None:
            body = _PREFIX_RE.sub("", msku).strip()
        else:
            body = "-".join(msku.split("-")[2:]) if msku.upper().startswith("SHEIN-") else \
                "-".join(msku.split("-")[1:])
        if not body:
            continue
        # 口径必须与面板一致（N204003 / H103902 这类字母前缀在 norm_key 里归一）
        k = norm_key(msku)
        if not k:
            continue
        rec = out.setdefault(k, dict(sum3=0.0, sum7=0.0, sum14=0.0,
                                     store3=0.0, store7=0.0, store14=0.0))
        d3, d7, d14 = num(r[i3]), num(r[i7]), num(r[i14])
        rec["sum3"] += d3
        rec["sum7"] += d7
        rec["sum14"] += d14
        if msku.upper().startswith(store_pfx):
            rec["store3"] += d3
            rec["store7"] += d7
            rec["store14"] += d14
    print("[ledger] %s → %d 个「款-套系-尺码」，其中该店 SHEIN-%s 有销量的 %d 个"
          % (p.name, len(out), store.upper(),
             sum(1 for v in out.values() if v["store7"] > 0)))
    return out


# ======================================================================
# V3.4 严格台账读取（2026-12-17）：保留「缺失 / 空白 / 无缓存公式 /
# 负数 / 非有限 / 重复记录」标记，绝不把缺失当 0。旧 load_ledger 保留给
# 旧生产线兼容；V3.4 的 store_demand / trim_only 只用下面的结果。
# ======================================================================
_LEDGER_STORES = ("BD", "BAN", "BS", "BE")
_LEDGER_PREFIX = re.compile(r"^SHEIN-(BD|BAN|BS|BE)-", re.I)
_LEDGER_DATE_RE = re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})")


def _v34_ledger_value(v) -> tuple:
    """(Decimal|None, status)。空白/公式/非有限/负数均不算 0。"""
    if v is None:
        return None, "blank"
    if isinstance(v, bool):
        return None, "invalid"
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None, "blank"
        try:
            d = Decimal(s)
        except InvalidOperation:
            return None, "invalid"
    elif isinstance(v, Decimal):
        d = v
    else:
        try:
            d = Decimal(str(v))
        except (InvalidOperation, ValueError, TypeError):
            return None, "invalid"
    if not d.is_finite():
        return None, "nonfinite"
    if d < 0:
        return None, "negative"
    return d, "ok"


def load_ledger_v34(xlsx: str, sheet: str = "总销售表") -> tuple:
    """读 `总销售表` 的同店同码七天日均，严格保留缺失标记。

    返回 (data, meta)：
      data = {store: {key: {value: Decimal|None, status: "ok"|..., rows: [...]}}}
        · 同店同码没有行 → 该 key 不出现在 data[store]
        · 同店同码多行（判重后是不同 MSKU 链接）→ value 为有效行之和，
          `duplicate=True`、`rows` 保留每条链接，不覆盖、盲加
        · 任一行空白 / 无缓存公式 / 负数 / 非有限 / 非法 → status 非 ok，
          value=None（整组数据失效，不能当 0）
      meta = {file, sheet, ok, error, business_date, rows, ...}
    """
    import openpyxl  # noqa: PLC0415

    p = Path(xlsx)
    meta = dict(file=str(p), sheet=sheet, ok=False, error="", business_date="",
                rows=0, invalid_rows=0, duplicate_keys=0)
    data: dict[str, dict] = {s: {} for s in _LEDGER_STORES}
    if not xlsx or not p.exists():
        meta["error"] = "file_missing"
        return data, meta
    m = _LEDGER_DATE_RE.search(p.name)
    if m:
        try:
            meta["business_date"] = date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass
    try:
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        meta["error"] = "open_failed:%s" % str(exc)[:120]
        return data, meta
    try:
        if sheet not in wb.sheetnames:
            # 缺表不读首表替代
            meta["error"] = "sheet_missing:%s" % sheet
            return data, meta
        ws = wb[sheet]
        it = ws.iter_rows(values_only=True)
        try:
            hdr = [str(x or "").strip() for x in next(it)]
        except StopIteration:
            meta["error"] = "empty_sheet"
            return data, meta
        need = ("MSKU", "最近7天日均")
        if not all(h in hdr for h in need):
            meta["error"] = "header_missing:%s" % ",".join(h for h in need if h not in hdr)
            return data, meta
        iM, i7 = hdr.index("MSKU"), hdr.index("最近7天日均")
        max_i = max(iM, i7)
        raw_records = []       # (store, key, row_idx, msku, Decimal|None, status)
        for ridx, r in enumerate(it, start=2):
            if not r or len(r) <= max_i:
                continue
            msku = r[iM]
            if msku is None or str(msku).strip() == "":
                continue
            msku = str(msku).strip()
            pm = _LEDGER_PREFIX.match(msku)
            if not pm:
                continue
            store = pm.group(1).upper()
            k = norm_key(msku)
            if not k:
                continue
            val, status = _v34_ledger_value(r[i7])
            raw_records.append((store, k, ridx, msku, val, status))
        meta["rows"] = len(raw_records)
    finally:
        try:
            wb.close()
        except Exception:  # noqa: BLE001
            pass

    # 第二步只看「None」的格子是否其实是未缓存公式（不能误当空白或 0）
    blank_rows = {rec[2] for rec in raw_records if rec[5] == "blank"}
    if blank_rows:
        try:
            wbf = openpyxl.load_workbook(p, read_only=True, data_only=False)
            try:
                wsf = wbf[sheet]
                formula_rows = set()
                for ridx, r in enumerate(wsf.iter_rows(values_only=False), start=1):
                    if ridx not in blank_rows:
                        continue
                    if i7 < len(r) and getattr(r[i7], "data_type", "") == "f":
                        formula_rows.add(ridx)
                raw_records = [
                    (st, kk, ri, ms, vv, "uncached") if (stt == "blank" and ri in formula_rows)
                    else (st, kk, ri, ms, vv, stt)
                    for st, kk, ri, ms, vv, stt in raw_records
                ]
            finally:
                wbf.close()
        except Exception:  # noqa: BLE001
            pass

    grouped: dict[tuple, list] = {}
    for store, key, ridx, msku, val, status in raw_records:
        grouped.setdefault((store, key), []).append(dict(
            msku=msku, value=(None if val is None else str(val)), status=status))
    invalid_rows = 0
    duplicate_keys = 0
    for (store, key), recs in grouped.items():
        bad = [x for x in recs if x["status"] != "ok"]
        if bad:
            invalid_rows += len(bad)
            status = bad[0]["status"]
            data[store][key] = dict(value=None, status=status, rows=recs,
                                    duplicate=len(recs) > 1)
            continue
        vals = [Decimal(x["value"]) for x in recs]
        dup = len(recs) > 1
        if dup:
            duplicate_keys += 1
        data[store][key] = dict(value=sum(vals, Decimal(0)) if dup else vals[0],
                                status="ok", rows=recs, duplicate=dup)
    meta["invalid_rows"] = invalid_rows
    meta["duplicate_keys"] = duplicate_keys
    meta["ok"] = True
    return data, meta


_TEMU_CACHE: dict = {}


def load_temu_daily(xlsx: str, stores: tuple = ("TM-BEL", "TM-CH", "TM-BH"),
                    sheet: str = "总销售表") -> dict:
    """{(款号,套系,尺码): TEMU 三店「最近7天日均」合计}。

    用途：用户 2026-11-17 定的「TEMU 优先，SHEIN 让货」——可售≤1天时先给 TEMU
    留 N 天的量，剩下的才给 SHEIN 三家保活。
    """
    key_cache = "%s|%s" % (xlsx, ",".join(stores))
    if key_cache in _TEMU_CACHE:
        return _TEMU_CACHE[key_cache]
    try:
        import openpyxl
    except ImportError:
        return {}
    p = Path(xlsx)
    if not p.exists():
        return {}
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    ws = wb[sheet] if sheet in wb.sheetnames else wb.worksheets[0]
    it = ws.iter_rows(min_row=1, values_only=True)
    hdr = [str(x or "").strip() for x in next(it)]
    if "MSKU" not in hdr or "最近7天日均" not in hdr:
        return {}
    iM, i7 = hdr.index("MSKU"), hdr.index("最近7天日均")
    pfxs = tuple("%s-" % s.upper() for s in stores)

    def num(v):
        try:
            return float(v or 0)
        except (TypeError, ValueError):
            return 0.0

    out: dict[tuple, float] = {}
    for r in it:
        if not r or not r[iM]:
            continue
        msku = str(r[iM]).upper()
        if not msku.startswith(pfxs):
            continue
        k = norm_key(str(r[iM]))
        if not k:
            continue
        out[k] = out.get(k, 0.0) + num(r[i7])
    _TEMU_CACHE[key_cache] = out
    return out


RULES_PATH = ROOT / "config" / "shein_stock_rules.json"
HOLD_PATH = ROOT / "config" / "shein_stock_hold.json"
SKIP_PATH = ROOT / "config" / "shein_stock_skip.json"
ALIAS_PATH = ROOT / "config" / "shein_sku_alias.json"
#: 商品上架状态（卖家中心 商品管理 导出后由 import_goods_status.py 生成）
#: {"BAN": {"sz251121000035347401": "已下架", ...}} 或 {商家SKU: "已下架"}
GOODS_STATUS_PATH = ROOT / "data" / "shein_goods_status.json"


def goods_status(store: str) -> dict:
    """读「已下架」名单：{skc 或 商家SKU(小写): '已下架'}。缺失返回 {}。"""
    try:
        if not GOODS_STATUS_PATH.exists():
            return {}
        cfg = json.loads(GOODS_STATUS_PATH.read_text(encoding="utf-8"))
        seg = (cfg.get("by_store") or cfg).get(str(store).upper()) or {}
        return {str(k).strip().lower(): str(v) for k, v in seg.items()
                if str(v).strip() == "已下架"}
    except Exception:  # noqa: BLE001
        return {}


def _by_store_map(path: Path, store: str, default=None):
    """读 {store: ...} 形式的配置段；读不到返回 {}。"""
    try:
        if not path.exists():
            return {}
        cfg = json.loads(path.read_text(encoding="utf-8"))
        seg = (cfg.get("by_store") if "by_store" in cfg else cfg).get(str(store).upper())
        return seg if isinstance(seg, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def skip_styles(store: str) -> set:
    """手工「不管理」名单（用户 2026-11-20）：这些 款-变体 完全不参与库存管理。

    文件 `config/shein_stock_skip.json`：`{"BD": ["103902-4B"], "_说明": "..."}`
    比对走 norm_key（H103902 → 103902，R/N 前缀同样归一），所以写 `103902-4B`
    就能命中 `BD-H103902-4B-*`。命中后该 SKU **不进 build 的决策**：
    不清零、不补货、也不进池子分配（相当于「现阶段不管」）。
    """
    try:
        cfg = json.loads(Path(SKIP_PATH).read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return set()
    raw = cfg.get(str(store).upper()) or []
    if not isinstance(raw, list):
        return set()
    out = set()
    for s in raw:
        # norm_key 认的是「款-套系-尺码」三段；名单里人只写「款-套系」，
        # 补一个占位尺码 -S 才能切出 (款, 套系) 两段（直接用两段会把它当尺码，2026-11-20 踩过）
        k = norm_key("%s-S" % str(s).strip())
        if k:
            out.add("%s-%s" % (k[0], k[1]))
    return out


def hold_map(store: str) -> dict:
    """手工「保持清零」名单。

    key 两种写法：
      · `204605-3BHP-XL`   —— 精确到 款-变体-尺码（norm_key 归一后比）
      · `E*`               —— **前缀通配**，匹配商家SKU 去掉店铺前缀后的款号段
                              （用户 2026-11-13：「BS 店铺 E 开头的款号库存清零」）
    """
    seg = _by_store_map(HOLD_PATH, store)
    out = {}
    for k, v in seg.items():
        if str(k).startswith("_"):
            continue
        kk = str(k).strip().lower()
        if kk.endswith("*"):
            out[kk[:-1]] = str(v or "手工保持 0")
            continue
        kkk = norm_key(kk)
        out["-".join(kkk) if kkk else kk] = str(v or "手工保持 0")
    return out


def sku_alias(store: str) -> dict:
    """商家SKU 尺码写错的临时别名：{"207310-1h-w": "207310-1h-m"}。"""
    seg = _by_store_map(ALIAS_PATH, store)
    out = {}
    for k, v in seg.items():
        if str(k).startswith("_"):
            continue
        ka, kb = norm_key(k), norm_key(v)
        if ka and kb:
            out["-".join(ka)] = kb
    return out


def _style_key(style: str):
    """'2038-4SetA' / 'H103902-8B' / 'BS-102105-6SetA' → (code, variant) 小写。

    2026-11-27：补一个占位尺码 `-S` 走 norm_key，这样规则里写不写店铺前缀
    （`BS-102105-6SetA` 与 `102105-6SetA`）都能对上同一条规则。
    """
    s = str(style).strip().lower()
    if not s or "-" not in s:
        return None
    k = norm_key("%s-S" % s)
    if k:
        return (k[0], k[1])
    code, var = s.split("-", 1)
    return code.lstrip("abcdefghijklmnopqrstuvwxyz"), var


def rule_partners(store: str, rules_path: Path = None) -> dict:
    """替代规则 → {被替代款 key: [对方款 key]}（双向）。key=(code, variant) 小写。"""
    p = Path(rules_path or RULES_PATH)
    if not p.exists():
        return {}
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    seg = (cfg.get("by_store") or {}).get(str(store).upper()) or {}
    out = {}
    for a, b in seg.get("equivalents") or []:
        ka, kb = _style_key(a), _style_key(b)
        if not ka or not kb:
            continue
        out.setdefault(ka, []).append(kb)
        out.setdefault(kb, []).append(ka)
    return out


_RT_CACHE: dict = {}


def _recipe_target_styles(rules_path=None) -> set:
    """「靠别的款供库存」的目标款（归一成 `款-套系` 小写），用于组件为 0 的判定。

    包括两类（2026-12-04 用户：BD 的 H103903-2B1.1 借不到 2B 就该清）：
      · recipes 里的 target（拆解：组件为 0 组不出来）
      · borrow 里的 target（替发：来源款也是 0，借不到）
    """
    p = Path(rules_path or RULES_PATH)
    key = str(p)
    if key in _RT_CACHE:
        return _RT_CACHE[key]
    out: set = set()
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
        for _, seg in (cfg.get("by_store") or {}).items():
            names = [r.get("target") for r in seg.get("recipes") or []]
            names += [b.get("target") for b in seg.get("borrow") or []]
            for t in names:
                t = str(t or "").strip().lower()
                if not t:
                    continue
                k = _style_key(t)
                out.add("%s-%s" % k if k else t)
    except Exception:                                          # noqa: BLE001
        out = set()
    _RT_CACHE[key] = out
    return out


def apply_rules(panel: dict, store: str, rules_path: Path = None,
                candidate_styles=None) -> dict:
    """套用「替代 / 拆解」规则，给缺货的款补出可用库存（只影响仓内 total）。

    · equivalents：本款某尺码仓内 <=0 时，用对方的同尺码库存（**不相加**，避免重复计数）
    · recipes    ：目标款某尺码可得 = floor(min(组件同尺码库存 / 用量))
    · 取 max(本款, 规则推算)，并把来源写进 rule_src，计划表里能看到
    · candidate_styles：当店在售 MSKU 列表（可选）。数字后缀衍生款若在规则里没配，
      会自动找「同款号、去掉尾部数字后的套系」在仓内已有库存的母款并单向借；
      2026-12-29 用户：以后新衍生货号无需逐个人工报映射（如 102104-5SetA1.1←102104-5SetA）。
    """
    p = Path(rules_path or RULES_PATH)
    if not p.exists():
        return panel
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("[rules] 规则文件解析失败：%s" % e)
        return panel
    seg = (cfg.get("by_store") or {}).get(str(store).upper()) or {}
    common = (cfg.get("by_store") or {}).get("COMMON") or {}
    eq = seg.get("equivalents") or []
    rc = seg.get("recipes") or []
    # 用户 2026-11-18：BD/BAN/BS 的**替发规则通用**（写在 by_store.COMMON.borrow），
    # 各店自己的 borrow 仍然叠加（兼容旧写法）。
    brs = list(common.get("borrow") or []) + list(seg.get("borrow") or [])
    # 触发线：目标款该尺码「可售天数 <= borrow_days」就去看替发（旧口径是「本款为 0 才借」）
    borrow_days = float(cfg.get("borrow_days") or 0)
    if not eq and not rc and not brs:
        return panel

    by_style: dict[tuple, dict] = {}
    for (code, var, size), v in panel.items():
        by_style.setdefault((code, var), {})[size] = (v.get("total") or 0.0)

    def style_stock(style):
        k = _style_key(style)
        if not k:
            return {}
        if k in by_style:
            return by_style[k]
        for kk in by_style:
            if kk[1] == k[1] and kk[0].lstrip("abcdefghijklmnopqrstuvwxyz") == k[0]:
                return by_style[kk]
        return {}

    touched = []

    def bump(key, size, qty, src):
        rec = panel.get((key[0], key[1], size))
        if rec is None:
            rec = dict(lxAvail=0.0, lxTotal=0.0, transit=0.0, daily=0.0, daily3=None,
                       daily14=None, pw3=0.0, pwk=0.0, pwTransit=0.0, total=0.0,
                       transitAll=0.0, days=None, src="rule")
            panel[(key[0], key[1], size)] = rec
        if qty > (rec.get("total") or 0):
            rec["total"] = float(qty)
            rec["rule_src"] = src
            if (rec.get("daily") or 0) > 0:
                rec["days"] = round(rec["total"] / rec["daily"], 2)
            touched.append(("%s-%s" % (key[0], key[1]), size, qty, src))

    # ① 替代（双向）
    for a, b in eq:
        ka, kb = _style_key(a), _style_key(b)
        if not ka or not kb:
            continue
        sa, sb = style_stock(a), style_stock(b)
        for size in set(sa) | set(sb):
            ta, tb = sa.get(size, 0.0), sb.get(size, 0.0)
            if ta <= 0 < tb:
                bump(ka, size, tb, "替代 %s→%s" % (b, a))
            elif tb <= 0 < ta:
                bump(kb, size, ta, "替代 %s→%s" % (a, b))

    # ①b 替发（用户 2026-11-18：**三店通用 + 相互错发**）
    #     {"target": "203804-4SetA",
    #      "sources": ["203804-4SetB", "203804R-4SetA", "203804R-4SetB"]}
    #     · 目标款与来源款视为「可互相顶货的一组」（组之间有交集就并成一组）
    #       ⇒ 组内任何一个款的某尺码都能拿「组内最大的那份」来顶（双向，不是单向）
    #     · 触发：本款该尺码 可售 <= borrow_days(默认3天) 或 仓内 <= 0
    #     · **取最大、不相加**（避免同一批货被两个款重复挂）
    #     · 写了 sizes 的老写法仍按单向处理（只给 target 借，且只限这些尺码）
    groups: list[set] = []
    sized_rules = []
    # 禁借组（用户 2026-11-30，BD 的 202504-5SetA/B/E「只能自用」）：
    # 段里写 `no_borrow: [{stores: [款A, 款B, ...]}]`，组内任一款**不许**跟组外互相借。
    # 用归一后的 (code, variant) 比，所以规则里写 5SetA / BS-5SetA 都认。
    no_borrow: list[set] = []
    for grp in seg.get("no_borrow") or []:
        kk = {_style_key(x) for x in (grp.get("stores") or grp.get("styles") or [])}
        kk = {x for x in kk if x}
        if kk:
            no_borrow.append(kk)

    # 「带数字后缀」的变体（用户 2026-12-04）：
    #   套系名形如 `2B1.1` / `5SetB1.1` / `6SetA1.2` / `103903-2B1` —— 这类是**衍生款**，
    #   只能单向「衍生款 ← 母款」，**绝不能反向**（母款不去借衍生款的货，衍生款之间也不互借）。
    #   判据：套系名里含「数字+点+数字」（1.1 / 1.2）或「字母/Set 后面直接跟数字」（2B1、6SetA1.2 已含）。
    _SUFFIX_RE = re.compile(r"(\d+\.\d+$)|([A-Za-z]\d+$)", re.I)

    def _is_derived(style) -> bool:
        k = _style_key(style)
        if not k:
            return False
        return bool(_SUFFIX_RE.search(str(k[1])))

    def _blocked(style) -> bool:
        k = _style_key(style)
        return any(k in grp for grp in no_borrow) if k else False

    # ①a 自动衍生匹配（2026-12-29 用户：以后新衍生产品自动找仓内相似度极高的母款）
    # 仅在同店、同款号、去掉套系尾部数字/点号后完全相同的仓内有货母款时触发。
    # 例：102104-5SetA1.1 → 102104-5SetA；R1026-3BHL1 → R1026-3BHL。
    # 已显式配置在 borrow / recipes / equivalents 或禁借组的款不自动加，避免覆盖人工规则。
    if candidate_styles and cfg.get("auto_derivative_borrow", True):
        _explicit_t = set()
        for _b in brs:
            _t = _style_key(_b.get("target") or "")
            if _t:
                _explicit_t.add(_t)
        for _rc in rc:
            _t = _style_key(_rc.get("target") or "")
            if _t:
                _explicit_t.add(_t)
        for _eq in eq:
            for _x in _eq:
                _t = _style_key(_x or "")
                if _t:
                    _explicit_t.add(_t)
        _auto_seen = set()
        for _cand in candidate_styles:
            _k = norm_key(_cand)
            if not _k:
                continue
            _style = (_k[0], _k[1])
            if _style in _explicit_t or _style in _auto_seen:
                continue
            _m = re.search(r"(?<=[a-z])(\d+(?:\.\d+)*)$", _k[1], re.I)
            if not _m:
                continue
            _base_var = _k[1][:_m.start()]
            if not _base_var:
                continue
            _base = (_k[0], _base_var)
            _base_rows = by_style.get(_base) or {}
            if not _base_rows or not any((v or 0) > 0 for v in _base_rows.values()):
                continue
            _tgt_name = "%s-%s" % (_k[0], _k[1])
            _base_name = "%s-%s" % (_k[0], _base_var)
            if _blocked(_tgt_name) or _blocked(_base_name):
                continue
            brs.append({"target": _tgt_name, "sources": [_base_name]})
            _explicit_t.add(_style)
            _auto_seen.add(_style)
            print("[rules] 自动衍生匹配：%s ← %s（同款号去数字后缀，仓内母款有库存）"
                  % (_tgt_name, _base_name))

    for br in brs:
        if _blocked(br.get("target")) or any(_blocked(s) for s in (br.get("sources") or [])):
            print("[rules] 跳过替发（禁借组）：%s ← %s" % (br.get("target"), br.get("sources")))
            continue
        # 衍生款规则一律按**单向**处理（target 借 sources，不并组、不反向）
        # 但「规则里混了衍生款来源」时只**剔除那些来源**，不把整条规则降级成单向——
        # 例：202504-5SetB ← [5SetA, 5SetE, 5SetB1.1]，母款照常借 5SetA/5SetE，
        #     只是不许借 5SetB1.1（衍生款的货不该回流给母款）。
        _src = [s for s in (br.get("sources") or []) if not _is_derived(s)]
        if _is_derived(br.get("target")):
            sized_rules.append(dict(br, sizes=br.get("sizes") or []))
            print("[rules] 单向替发（数字后缀衍生款）：%s ← %s"
                  % (br.get("target"), br.get("sources")))
            continue
        if len(_src) != len(br.get("sources") or []):
            print("[rules] 剔除衍生款来源：%s ← %s（保留 %s）"
                  % (br.get("target"), br.get("sources"), _src))
            br = dict(br, sources=_src)
            if not _src:
                continue
        if br.get("sizes"):
            sized_rules.append(br)
            continue
        members = {br.get("target")} | set(br.get("sources") or [])
        members = {m for m in members if _style_key(m)}
        if len(members) < 2:
            continue
        merged = set(members)
        rest = []
        for g in groups:
            if g & merged:
                merged |= g
            else:
                rest.append(g)
        rest.append(merged)
        groups = rest

    def _need(size_v, key, size):
        """本款这码要不要借：<=0 或 可售 <= borrow_days。"""
        if size_v <= 0:
            return True
        if borrow_days <= 0:
            return False
        d = (panel.get((key[0], key[1], size)) or {}).get("daily") or 0
        return d > 0 and (size_v / d) <= borrow_days

    for grp in groups:
        stocks = {m: style_stock(m) for m in grp}
        sizes = set()
        for s in stocks.values():
            sizes |= set(s)
        for size in sorted(sizes):
            best, who = 0.0, ""
            for m, s in stocks.items():
                v = s.get(size, 0.0)
                if v > best:
                    best, who = v, m
            for m in grp:
                km = _style_key(m)
                own_v = (stocks[m] or {}).get(size, 0.0)
                if best <= own_v or not _need(own_v, km, size):
                    continue
                bump(km, size, best, "替发 %s→%s" % (who, m))

    for br in sized_rules:
        kt = _style_key(br.get("target"))
        if not kt:
            continue
        own = style_stock(br.get("target"))
        # 面板里的尺码是小写（s/m/l/xl/xxl），规则里人写的是大写 —— 统一转小写再比
        want_sizes = [str(x).strip().lower() for x in (br.get("sizes") or [])]
        srcs = [style_stock(s) for s in (br.get("sources") or [])]
        pool = set()
        for s in srcs:
            pool |= set(s)
        pool = set(want_sizes) & pool if want_sizes else pool
        for size in sorted(pool):
            own_v = own.get(size, 0.0)
            if not _need(own_v, kt, size):
                continue
            best, who = 0.0, ""
            for src_name, s in zip(br.get("sources") or [], srcs):
                v = s.get(size, 0.0)
                if v > best:
                    best, who = v, src_name
            if best > own_v:
                bump(kt, size, best, "替发 %s→%s" % (who, br.get("target")))
            elif best <= 0 and own_v <= 0 and (kt[0], kt[1], size) not in panel:
                # 用户 2026-12-25：已指向的衍生款（母款对应码无货）也要纳入管理。
                # 母款=0 时 apply_rules 原来不生成记录 → own=None → V3.4 blocked（不写库）。
                # 这里补一条 own=0 的记录：让 V3.4 按 stockout 正常管理（无货清零），
                # 不再长期 blocked。仅对「已有 borrow 指向」的衍生款、母款确实为 0 时生效。
                rec = dict(lxAvail=0.0, lxTotal=0.0, transit=0.0, daily=0.0, daily3=None,
                           daily14=None, pw3=0.0, pwk=0.0, pwTransit=0.0, total=0.0,
                           transitAll=0.0, days=None, src="rule")
                panel[(kt[0], kt[1], size)] = rec

    # ③ 求和（用户 2026-12-11）：目标款某尺码可得 = 各来源同尺码库存 **相加**
    #    写法：{"target": "207310-3BHC", "sources": ["207310-1B","207310-1H","207310-1C"]}
    #    与 recipes（取 min/用量）不同：这里是「多款合并成一个款来卖」，数量直接累加。
    for r in seg.get("sums") or []:
        tgt, srcs = r.get("target"), r.get("sources") or []
        kt = _style_key(tgt)
        if not kt or not srcs:
            continue
        stocks = [style_stock(x) for x in srcs]
        sizes = set()
        for s in stocks:
            sizes |= set(s)
        for size in sizes:
            total = sum(s.get(size, 0.0) for s in stocks)
            if total > 0:
                bump(kt, size, total, "求和 " + "+".join(srcs))

    # ② 拆解
    for r in rc:
        tgt, comps = r.get("target"), r.get("components") or []
        kt = _style_key(tgt)
        if not kt or not comps:
            continue
        st = [style_stock(c.get("style")) for c in comps]
        sizes = set()
        for s in st:
            sizes |= set(s)
        for size in sizes:
            avail = []
            for s, c in zip(st, comps):
                q = max(1.0, float(c.get("qty") or 1))
                avail.append(s.get(size, 0.0) / q)
            if not avail:
                continue
            derived = int(min(avail))
            if derived > 0:
                desc = "拆解 " + "+".join("%s×%g" % (c.get("style"), float(c.get("qty") or 1)) for c in comps)
                bump(kt, size, derived, desc)
            elif (kt[0], kt[1], size) not in panel:
                # 用户 2026-12-25：已指向的衍生款（组件对应码无货）也要纳入管理。
                # 组件=0 时原来不生成记录 → own=None → blocked；这里补 own=0 记录，
                # 让 V3.4 按 stockout 正常管理（无货清零），不再长期 blocked。
                rec = dict(lxAvail=0.0, lxTotal=0.0, transit=0.0, daily=0.0, daily3=None,
                           daily14=None, pw3=0.0, pwk=0.0, pwTransit=0.0, total=0.0,
                           transitAll=0.0, days=None, src="rule")
                panel[(kt[0], kt[1], size)] = rec

    if touched:
        print("[rules] %s 替代/拆解：补出 %d 个「款-尺码」的可用库存" % (store.upper(), len(touched)))
        for t in touched[:12]:
            print("        %-18s %-4s → %-6d（%s）" % (t[0], t[1].upper(), t[2], t[3]))
    else:
        print("[rules] %s 有规则，但本轮没有需要补的「款-尺码」" % store.upper())
    return panel


def load_store_daily(xlsx: str, store: str, sheet: str = "总销售表") -> dict:
    """从「十部半托管-库存管理表」的 总销售表 取**该店自己**的 最近7天日均。

    该表每行是一个渠道 MSKU（`TM-BH-…` / `SHEIN-BD-…` / `TK-…`），
    「最近7天日均」是**按渠道**的值；所有渠道相加 = 看板上的汇总日均。
    这里只取 `SHEIN-<store>-<款号-套系-尺码>` 那一行。

    key = (款号, 套系, 尺码) 全小写 → daily（该店口径）。
    """
    try:
        import openpyxl
    except ImportError:
        return {}
    p = Path(xlsx)
    if not p.exists():
        print("[store-daily] 文件不存在：%s" % p)
        return {}
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    ws = wb[sheet] if sheet in wb.sheetnames else wb.worksheets[0]
    it = ws.iter_rows(min_row=1, values_only=True)
    hdr = [str(x or "").strip() for x in next(it)]
    if "MSKU" not in hdr or "最近7天日均" not in hdr:
        print("[store-daily] 表头缺 MSKU/最近7天日均：%s" % hdr[:12])
        return {}
    i_msku, i7 = hdr.index("MSKU"), hdr.index("最近7天日均")
    prefix = "SHEIN-%s-" % store.upper()
    out = {}
    for r in it:
        if not r or not r[i_msku]:
            continue
        m = str(r[i_msku])
        if not m.upper().startswith(prefix):
            continue
        body = m[len(prefix):].lower()      # 204203-4seta-l
        parts = body.split("-")
        if len(parts) < 2:
            continue
        try:
            v = float(r[i7] or 0)
        except (TypeError, ValueError):
            v = 0.0
        k = norm_key(m)
        if not k:
            continue
        out[k] = round(v, 3)
    print("[store-daily] %s 取到 %d 个 SHEIN-%s 渠道的日均" % (p.name, len(out), store.upper()))
    return out


def parse_bands(spec: str):
    """'3:1,7:2,inf:3' → ((3.0,1.0),(7.0,2.0),(inf,3.0))"""
    out = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        hi_s, m_s = part.split(":")
        hi = float("inf") if hi_s.lower() in ("inf", "infinity", "∞") else float(hi_s)
        out.append((hi, float(m_s)))
    out.sort(key=lambda x: x[0])
    return tuple(out)


def build(export: str, store: str, days_target: float, gap: float = 50.0,
          fallback_days: float = 1.0,
          bands=((3.0, 1.0), (7.0, 2.0), (float("inf"), 3.0)),
          safety_days: float = 1.0, min_units: float = 5.0, cap: bool = True,
          share: float = 1.0, alert_days: float = 2.0,
          store_daily_xlsx: str = "", store_daily_sheet: str = "总销售表",
          policy: str = "v1", lead_days: float = 45.0, local_days: float = 3.0,
          z_value: float = 1.65, dos=(7.0, 3.0, 1.0), abc_cuts=(0.2, 0.5),
          min_listing: float = 5.0, trend: bool = True, trend_up: float = 1.3,
          trend_down: float = 0.7, trend_boost: float = 1.4, trend_cut: float = 0.7,
          use_rules: bool = True, rules_path: str = "", fallback: bool = True,
          force_zero=(), use_eta: bool = True, z_by_class=(1.88, 1.65, 1.28)):
    """分档 + 防超卖封顶 + 渠道份额 + 补货预警。

    分档（用户 2026-11-11 口径）：
        可售 <= days_target(1)       → 清零
        1 < 可售 <= 3               → 目标 = ceil(日均 × 1)
        3 < 可售 <= 7               → 目标 = ceil(日均 × 2)
        可售 > 7                    → 目标 = ceil(日均 × 3)
        任一档下「仓内 - N天量 <= gap(50)」 → 目标降成 ceil(日均 × fallback_days(1))

    ★ 防超卖（cap=True，默认开）：
        安全库存 = max(日均 × safety_days(1), min_units(5))
        可支配   = 仓内总库存 × share(1.0)
        上架上限 = 可支配 - 安全库存
        目标 = min(档位目标, 上架上限)   ← 永远不能超过仓里真能发的货

    ★ 渠道份额（share）：
        同一批帕沃尔库存还供 TEMU / TikTok，SHEIN 只该拿一部分。
        share=1.0 → 不分配（默认）；share=0.5 → SHEIN 最多占一半。

    ★ 补货预警（alert_days）：
        可售 < alert_days 且 恒信在途 + 帕沃尔在途 = 0  → 「该补货」
        （无在途 = 断了补给，再怎么改 SHEIN 库存也撑不住）

    背景：204605-3BHP-L 仓内只有 19 件、日均 17.3，档位目标是 17，
    相当于把仓里 90% 的货一次挂到 SHEIN 上 → 封顶后 = 19×1 - max(17.3,5) ≈ 1 件。

    日均 = 面板「7天日均」列（全渠道汇总）。永远只加不减：现有 >= 目标就不动。

    ★ 该店日均（store_daily_xlsx）：
        给了库存管理表的路径时，**目标量改用该店自己的日均**
        （总销售表里 `SHEIN-<store>-<款>-<尺码>` 的「最近7天日均」），
        而「可售天数 / 分档」仍用全渠道汇总日均（那才是仓被卖空的速度）。
        两者分开的理由：仓里的货是所有渠道一起卖的，但 SHEIN 这条链接只按自己的销量卖。
    """
    exp = zp.load_export(export)
    panel = load_panel()
    if use_rules:
        panel = apply_rules(panel, store, rules_path,
                            candidate_styles=[r.get("seller") for r in exp if r.get("seller")])
    sdaily = load_store_daily(store_daily_xlsx, store, store_daily_sheet) if store_daily_xlsx else {}
    ledger = load_ledger(store_daily_xlsx, store, store_daily_sheet) if (store_daily_xlsx and policy == "v2") else {}
    # 头程真实 ETA（按「款-套系-尺码」取最早一票），替代固定 45 天交期
    eta_map = load_eta() if use_eta else {}

    # ABC 分级：**按该店自己的 7 天日均排名**（用户 2026-11-14 定）。
    # 以前按全渠道汇总 sum7 排 —— 那会把「TEMU 卖爆、本店几乎不卖」的款在本店也当 A 类，
    # 按 A 的 z 值占缓冲，与本店真实卖速不符。现在：本店日均 >0 的才参与排名，
    # 本店根本没卖过的（store7 = 0）一律归 C。
    abc: dict[tuple, str] = {}
    if ledger:
        ranked = sorted(((k, v) for k, v in ledger.items() if (v.get("store7") or 0) > 0),
                        key=lambda kv: -kv[1]["store7"])
        n = len(ranked)
        c0, c1 = int(n * abc_cuts[0]), int(n * abc_cuts[1])
        for i, (k, _) in enumerate(ranked):
            abc[k] = "A" if i < c0 else ("B" if i < c1 else "C")
        print("[abc] %s 按本店日均分档：A %d / B %d / C %d（本店无销量归 C）"
              % (store.upper(), c0, max(0, c1 - c0), max(0, n - c1)), flush=True)

    def z_of(cls: str, key: tuple) -> float:
        """按 ABC 取服务水平系数 z（A 1.88 / B 1.65 / C 1.28，用户 2026-11-14 定）。

        z 越大缓冲越厚：A 类缺货代价最高（3% 缺货概率）；C 类是长尾，允许 ~10%，
        少占库存。`z_by_class` 传 None 时全部回落到 `z_value`。
        """
        if not z_by_class:
            return float(z_value)
        idx = {"A": 0, "B": 1, "C": 2}.get(cls or "C", 2)
        try:
            return float(z_by_class[idx])
        except (IndexError, TypeError, ValueError):
            return float(z_value)

    by_seller: dict[str, dict] = {}
    for e in exp:
        by_seller.setdefault(e["seller"], e)     # 同一商家SKU只留一行（平台SKU相同）

    # 手工「不管理」名单：整条 SKU 直接跳过（不清零/不补货/不进池子）
    _skip = skip_styles(store)
    if _skip:
        kept = {}
        for _s, _e in by_seller.items():
            _k = norm_key(_s) or ("", "")
            if "%s-%s" % (_k[0], _k[1]) in _skip:
                continue
            kept[_s] = _e
        if len(kept) != len(by_seller):
            print("[skip] %s 不管理：跳过 %d 个 SKU（%s）"
                  % (store.upper(), len(by_seller) - len(kept), ",".join(sorted(_skip))),
                  flush=True)
        by_seller = kept

    codes = sorted({e["sku"] for e in by_seller.values()})
    live = api.query(codes, store) if codes else {}

    def key_of(seller: str):
        # 与面板（领星/帕沃尔）统一口径：N204003/BS2- 前缀这类差异都在 norm_key 里吃掉
        return norm_key(seller)

    # 替代款：**只在本款该尺码仓内为 0 时才借对方**（apply_rules 里已把对方的量填进来）。
    # 用户 2026-11-12 明确：自己的尺码有货就一定用自己的，不做合并池。
    zero, topup, ok, noinfo, decisions, alerts = [], [], [], [], [], []
    # 手工「保持清零」名单（config/shein_stock_hold.json）：
    # 用户 2026-11-12 —「这个让你清零是因为让给利润高的店铺卖」，属于**经营决策**，
    # 不能靠清台账实现（否则下一轮「本店无销量 → 保底挂 5 件」又加回来）。
    # 默认规则不变：本店无销量照样保底挂 5 件，只有名单里的款强制目标 0。
    hold = hold_map(store)
    alias = sku_alias(store)
    listed = goods_status(store)          # 已下架名单（空=还没有这份数据）
    # (款号, 尺码) → 有库存的其它套系（用来识别「替发/拆解但没配规则」的款）
    alt_stock: dict[tuple, set] = {}
    for (c, v, sz), vv in panel.items():
        if (vv.get("total") or 0) > 0:
            alt_stock.setdefault((c, sz), set()).add(v)

    def store7_of(ko):
        """该店自己的 7 天日均（库存管理表 SHEIN-<store>- 那行）。没台账返回 None。"""
        if not ledger:
            return None
        v = ledger.get(ko or ())
        return None if v is None else float(v.get("store7") or 0)
    # 手工清零名单（--force-zero）：可写 商家SKU / 平台SKU / 「款-变体-尺码」，大小写不敏感。
    # 用户 2026-11-12：「把 BAN 的 204605 后三个码清零」——运营明确点名的不走分档规则。
    forced = {str(x).strip().lower() for x in (force_zero or ()) if str(x).strip()}
    for seller, e in sorted(by_seller.items()):
        ko = key_of(seller)
        # 商家SKU 写错尺码的临时别名（config/shein_sku_alias.json），
        # 例：BAN 的 207310-1H-W 其实是 M（用户 2026-11-12 已在后台改正，
        #     但导出表还是旧值 → 先按别名当 M 算，不然会被判「无库存」清零）
        if alias and ko:
            ko = alias.get("-".join(ko), ko)
        p = panel.get(ko or ())
        lv = live.get(e["sku"]) or {}
        now = lv.get("usable") or 0
        # 仓库码：以线上「真有货」的仓为准（导出表那行可能指向 0 件的仓，改不动）
        whs = {k: v for k, v in (lv.get("warehouses") or {}).items()
               if (v.get("usable") or 0) > 0}
        wh = max(whs.items(), key=lambda kv: kv[1]["usable"])[0] if whs else e["whcode"]
        it = dict(seller=seller, sku=e["sku"], now=now, wh=wh, _key=ko)
        # 已下架的商品一律不动（用户 2026-11-13：改到已下架的 BW-202504-5SetB-M 上去了）。
        # 名单来自卖家中心「商品管理」导出 → data/shein_goods_status.json（见 import_goods_status.py）
        if listed:
            skc = str(e.get("skc") or "").lower()
            if (skc and skc in listed) or seller.lower() in listed:
                ok.append(dict(it, days=(p or {}).get("days"), daily=(p or {}).get("daily") or 0,
                               total=(p or {}).get("total"), target=now,
                               rule="已下架，不动"))
                continue
        if forced:
            cand = {seller.lower(), str(e["sku"]).lower(),
                    "-".join(x for x in (ko or ()) if x).lower()}
            if cand & forced:
                pp = p or {}
                rule_f = ("手工清零（点名 %s）：仓内%g 日均%.2f 可售%s"
                          % (sorted(cand & forced)[0], pp.get("total") or 0,
                             pp.get("daily") or 0,
                             "—" if pp.get("days") is None else pp["days"]))
                decisions.append(dict(it, days=pp.get("days"), daily=pp.get("daily") or 0,
                                      total=pp.get("total"), target=0, rule=rule_f, pin0=True))
                if now > 0:
                    zero.append(dict(it, days=pp.get("days"), daily=pp.get("daily") or 0,
                                     total=pp.get("total"), rule=rule_f, pin0=True))
                else:
                    ok.append(dict(it, days=pp.get("days"), daily=pp.get("daily") or 0,
                                   total=pp.get("total"), target=0, rule=rule_f, pin0=True))
                continue
        # 手工「保持 0」：精确 key（款-变体-尺码）或 前缀通配（如 E* = E 开头的款号）
        held = None
        if hold and ko:
            hk = "-".join(ko)
            if hk in hold:
                held = (hk, hold[hk])
            else:
                raw_code = (seller.split("-", 1)[1].split("-")[0]
                            if "-" in seller else seller).lower()
                for pfx, why in hold.items():
                    if "-" in pfx:          # 带 - 的是精确 key，前缀匹配不参与
                        continue
                    if raw_code.startswith(pfx):
                        held = (pfx + "*", why)
                        break
        if held:
            # 经营决策：这些款线上强制 0（仓里有货也不挂）
            pp = p or {}
            rule_h = "手工保持 0（%s）：仓内%g 现在线上%d" % (held[1], pp.get("total") or 0, now)
            decisions.append(dict(it, days=pp.get("days"), daily=pp.get("daily") or 0,
                                  total=pp.get("total"), target=0, rule=rule_h, pin0=True))
            row = dict(it, days=pp.get("days"), daily=pp.get("daily") or 0,
                       total=pp.get("total"), rule=rule_h, pin0=True)
            (zero if now > 0 else ok).append(row)
            continue
        if not p or p["days"] is None or p["daily"] <= 0:
            # ===== 「无数据」兜底（用户 2026-11-12 定，默认开，--no-fallback 关）=====
            # 背景：BAN 有 105 个 SKU 线上还挂着货（BK-2072-4SetB-L 128 件、
            #       BAN-2039-4SetA-S 113 件…），但领星面板查不到这套「款-套系-尺码」的
            #       日均 ⇒ 既不补也不清，长期裸奔（仓内断货了线上还在卖）。
            # 兜底口径（只看仓内，不看日均，所以叫兜底）：
            #   ① 面板里**根本没有这个款-尺码** → 不动（数据缺失，不猜）
            #   ② 仓内可用 <= 0：
            #        · 线上有货 + 无在途  → 清零（真断货了，不能再卖）
            #        · 线上有货 + 有在途  → 不动，等货到（2038-4SetB 就是货在途被早清零的教训）
            #   ③ 仓内可用 > 0 → 保底挂 min_listing(5) 件（只加不减，扣安全库存/渠道份额）
            total0 = (p or {}).get("total")
            total0 = float(total0 or 0)
            transit0 = float((p or {}).get("transitAll") or 0)
            if not p:
                # 面板里连这个「款-变体-尺码」都没有 = 领星 + 帕沃尔都没有它的库存记录。
                # ⚠ 但**不能直接清零**（用户 2026-11-12 踩过）：203318-2B / 203319-2B 是拿
                #   MATERNITYSETS-2B/3B 替发的；103903-2B1.1 是 2B 拆出来的；102105-6SetF 是
                #   组合款 —— 这些「自己查不到」其实有货，只是套系/组合还没配规则。
                #   判据：**同款号 + 同尺码**的其它套系还有库存 ⇒ 先当替发/拆解，不清零等规则。
                alt = alt_stock.get((ko[0], ko[2])) if ko else None
                # 2026-11-27：**组合款的组件为 0** 时不能拿「同款其它套系有货」来兜
                #（102105-6SetA-S 需要 3BHL-S，而 3BHL-S 是 0；同款号的 3BGR-S 有 1666 件也组不出来）。
                # 拆解规则算不出可组装量 ⇒ 仓内就是 0 ⇒ 线上有货就是超卖，必须清零。
                _style = ("%s-%s" % (ko[0], ko[1])).lower() if ko else ""
                if _style and _style in _recipe_target_styles(rules_path) and now > 0:
                    zero.append(dict(it, days=0.0, daily=0.0, total=0.0,
                                     rule="组合款组件为 0（拆解规则算不出可组装量）→ 清零"))
                    continue
                if alt:
                    noinfo.append(dict(it, days=None, daily=0.0, total=0.0, transitAll=0.0,
                                       alt=",".join(sorted(alt))))
                elif fallback and now > 0:
                    # 本店 7 天日均 = 0 的多半是已下架/停卖链接，不动（用户 2026-11-13）
                    d1 = store7_of(ko)
                    if d1 is not None and d1 <= 0:
                        noinfo.append(dict(it, days=None, daily=0.0, total=0.0,
                                           transitAll=0.0, note="本店无销量（多为已下架）"))
                    else:
                        r = "无库存记录兜底：领星+帕沃尔都查不到该 款-变体-尺码 → 清零"
                        zero.append(dict(it, days=0.0, daily=0.0, total=0.0, rule=r))
                else:
                    noinfo.append(dict(it, days=None, daily=0.0, total=0.0, transitAll=0.0))
                continue
            if total0 <= 0:
                if fallback and now > 0:
                    # 用户 2026-11-16 口径：SHEIN 半托管**没有预售**，出单没货就是超卖，
                    # 在途不能顶线上库存 ⇒ 仓内可用 0 一律清零，在途只进补货预警。
                    # （旧口径「有在途 → 不动等货到」已废弃）
                    r = ("无日均兜底：仓内0件 → 清零（无预售，在途%.0f件只算补货预警）"
                         % transit0)
                    zero.append(dict(it, days=0.0, daily=0.0, total=total0,
                                     transitAll=transit0, rule=r))
                else:
                    noinfo.append(dict(it, days=None, daily=0.0, total=total0,
                                       transitAll=transit0))
                continue
            if not fallback:
                # 老口径：只有「线上为 0 且有货」才保底挂，线上还有货的不动
                if not (min_listing > 0 and now == 0):
                    noinfo.append(dict(it, days=p.get("days"), daily=0.0, total=total0))
                    continue
            lg0 = (ledger or {}).get(ko or ()) or {}
            d0 = lg0.get("store7") or 0.0
            # 无日均时没法算他渠占用：只按「该店日均 × 本地发货天数」估一份占用量。
            # 不扣安全库存 —— 没有卖速就谈不上 σ，扣固定件数只会把长尾款挂单量压成 0。
            avail0b = total0 - max(0.0, d0) * local_days
            base0 = min(min_listing, max(0, int(avail0b * share))) if min_listing > 0 else 0
            if fallback and base0 > now:
                rs = p.get("rule_src") or "无日均"
                rule0 = ("无日均兜底：仓内%g件 → 保底挂 %d 件（扣该店日均占用 %.1f 件；%s）"
                         % (total0, base0, max(0.0, d0) * local_days, rs))
                decisions.append(dict(it, days=p.get("days"), daily=d0, total=total0,
                                      target=base0, rule=rule0, store_daily=d0))
                topup.append(dict(it, days=p.get("days"), daily=d0, total=total0,
                                  target=base0, delta=base0 - now, rule=rule0))
            else:
                row_ok = dict(it, days=p.get("days"), daily=d0, total=total0,
                              target=now, store_daily=d0)
                ok.append(row_ok)
                # 2026-11-27：本店无销量、但线上挂的比仓内能发的还多（新品常被直接挂 50 件）
                # ⇒ 也塞进 decisions，让池子分配那边的「新品超卖保护」把它压下来。
                if total0 > 0 and now > total0:
                    decisions.append(dict(row_ok))
            continue
        if p["days"] <= days_target:
            # 本店 7 天日均 = 0 → 这条链接压根没在卖（多数是已下架），不要清零。
            # 用户 2026-11-13 报的就是这类：BW-202504-5SetB-M 已下架却被清零 126 件。
            d1 = store7_of(ko)
            if now > 0 and d1 is not None and d1 <= 0:
                r1 = dict(it, days=p["days"], daily=p["daily"], total=p["total"],
                          store_daily=d1, target=now,
                          rule="可售<=1天，但本店无销量（多为已下架）→ 不清零")
                ok.append(r1)
                decisions.append(r1)
                continue
            # 清零候选：单店模式直接清；多店模式（run_shein_pool）由池子分配决定
            # ——用户 2026-11-14：四家店不能同时被判死，按池子配额来。
            rc = dict(it, days=p["days"], daily=p["daily"], total=p["total"],
                      store_daily=d1, target=0,
                      rule="清零候选：可售%.2f天<=%g天" % (p["days"], days_target))
            (zero if now > 0 else ok).append(rc)
            decisions.append(rc)
            continue
        # ===== v2：服务水平 + 补货点(ROP) + ABC 的 DOS + 可支配封顶 =====
        if policy == "v2" and ledger:
            lg = ledger.get(ko or ())
            if not lg:
                noinfo.append(dict(it, days=p["days"], daily=p["daily"], total=p["total"]))
                continue
            d_tot = lg["sum7"]
            d_store = lg["store7"]
            # σ：优先用面板「3天/7天/14天日均」三列（和用户在页面上看到的一致），
            #     面板没这三列时回落到库存管理表的三档。
            # ⚠ 2026-11-14（按 docs\库存规划方案.md §3.1 修）：这三个数是**均值的离散度**，
            #   被 √n（窗口天数）稀释了 —— 7 天均值的 σ ≈ 日 σ / √7，直接当 σ_日 用会让
            #   安全库存系统性偏低。这里乘回 √7 还原成日粒度 σ。
            trio = [p.get("daily3"), p.get("daily"), p.get("daily14")]
            if all(v is not None and v >= 0 for v in trio) and (trio[1] or 0) > 0:
                sigma_raw = pstdev([float(v) for v in trio])
                sigma_src = "面板3/7/14"
            else:
                sigma_raw = pstdev([lg["sum3"], lg["sum7"], lg["sum14"]]) if d_tot > 0 else 0.0
                sigma_src = "台账3/7/14"
            sigma = sigma_raw * math.sqrt(SIGMA_WINDOW)
            # z 按本店 ABC 分档（A 1.88 / B 1.65 / C 1.28，用户 2026-11-14 定）
            cls = abc.get(ko or (), "C")
            zr = z_of(cls, ko)
            # 交期 L：优先用头程真实 ETA（shipment-track.predictedShelf），没有才回落 lead_days
            eta_days = eta_map.get(ko) if ko else None
            l_days = float(eta_days) if eta_days is not None else float(lead_days)
            eta_note = ("ETA%.0f天" % l_days) if eta_days is not None else ("兜底%.0f天" % l_days)
            ss_wh = zr * sigma * math.sqrt(max(l_days, 0))
            rop = d_tot * l_days + ss_wh
            on_hand = p["total"] + p.get("transitAll", 0)
            if on_hand < rop:
                alerts.append(dict(it, days=p["days"], daily=d_tot, total=p["total"],
                                   rop=round(rop, 1), on_hand=on_hand, eta=eta_days,
                                   transit=p.get("transitAll", 0), target=0))
            if d_store <= 0:
                # 本店这条链接 7 天内一单没卖 → 没有历史卖速可算 DOS。
                # 但如果仓里明明有货、线上却挂着 0，链接就永远起不来（死循环），
                # 所以给一个「保底挂单量」（--min-listing，默认 5 件），让链接能试卖。
                other0 = max(0.0, d_tot) * local_days
                avail0 = p["total"] - other0
                base = min(min_listing, max(0, int(avail0 * share)))
                if min_listing > 0 and now < base:
                    rule0 = "本店无销量 → 保底挂 %d 件（仓内%g − 他渠%.1f；可支配%.1f）" % (
                        base, p["total"], other0, avail0)
                    decisions.append(dict(it, days=p["days"], daily=d_tot, total=p["total"],
                                          target=base, rule=rule0, store_daily=0.0))
                    topup.append(dict(it, days=p["days"], daily=d_tot, total=p["total"],
                                      target=base, delta=base - now, rule=rule0))
                else:
                    ok.append(dict(it, days=p["days"], daily=d_tot, total=p["total"],
                                   target=now, store_daily=0.0))
                continue
            dos_days = {"A": dos[0], "B": dos[1], "C": dos[2]}[cls]
            # ★ 趋势：3天日均 vs 14天日均（面板三列），起量加档、降温降档
            trend_note, trend_mult = "", 1.0
            d3, d14 = p.get("daily3"), p.get("daily14")
            if trend and d3 is not None and d14 and d14 > 0:
                ratio_t = float(d3) / float(d14)
                if ratio_t >= trend_up:
                    trend_mult = trend_boost
                    trend_note = "；起量 3天%.1f/14天%.1f=%.2f→DOS×%.1f" % (d3, d14, ratio_t, trend_boost)
                elif ratio_t <= trend_down:
                    trend_mult = trend_cut
                    trend_note = "；降温 3天%.1f/14天%.1f=%.2f→DOS×%.1f" % (d3, d14, ratio_t, trend_cut)
            dos_eff = dos_days * trend_mult
            ratio = (d_store / d_tot) if d_tot > 0 else 1.0
            ss_store = zr * sigma * ratio * math.sqrt(max(local_days, 0))
            other = max(0.0, d_tot - d_store) * local_days
            avail = p["total"] - other - ss_store
            s_target = int(-(-d_store * dos_eff // 1))            # S = ceil(本店日均 × DOS_eff)
            target = min(s_target, max(0, int(avail * share)))
            rule = "v2 %s类(z=%.2f) DOS%g天 → S=%d；可支配 %.1f（仓内%g − 他渠%.1f − SS%.1f）；" \
                   "ROP=%.0f(在库+在途 %.0f, σ=%.2f %s×√%g, L=%s)%s" % (
                       cls, zr, dos_eff, s_target, avail, p["total"], other, ss_store,
                       rop, on_hand, sigma, sigma_src, SIGMA_WINDOW, eta_note, trend_note)
            if cap and now < target and target > now:
                pass
            decisions.append(dict(it, days=p["days"], daily=d_tot, total=p["total"],
                                  target=target, rule=rule, store_daily=d_store,
                                  eta=eta_days, rop=round(rop, 1)))
            if target > now:
                topup.append(dict(it, days=p["days"], daily=d_tot, total=p["total"],
                                  target=target, delta=target - now, rule=rule))
            else:
                ok.append(dict(it, days=p["days"], daily=d_tot, total=p["total"],
                               target=target, rule=rule))
            continue

        # ===== v1：可售天数分档 + 仓余降档 + 封顶 =====
        # 分档：挑第一个 days <= 上界的档
        lo = days_target
        mult, tier = bands[-1][1], "可售>%g天→%g天量" % (bands[-2][0], bands[-1][1])
        for hi, m in bands:
            if p["days"] <= hi:
                mult = m
                tier = "可售%g~%g天→%g天量" % (lo, hi, m)
                break
            lo = hi
        # 目标量用的日均：给了库存管理表就用该店自己的，否则用全渠道汇总
        d_tgt = sdaily.get(ko or (), p["daily"]) if sdaily else p["daily"]
        if d_tgt <= 0 and sdaily:
            # 该店这条链接没销量 → 不该再往上加库存
            ok.append(dict(it, days=p["days"], daily=p["daily"], total=p["total"],
                           target=now, store_daily=0.0))
            continue
        tn = int(-(-d_tgt * mult // 1))
        remain = p["total"] - tn
        if remain <= gap:
            target = int(-(-d_tgt * fallback_days // 1))
            rule = "%s, 但仓内只余%g件<=%g → %g天量" % (tier, remain, gap, fallback_days)
        else:
            target = tn
            rule = "%s(仓内余%g件)" % (tier, remain)
        if d_tgt != p["daily"]:
            rule += " | 目标用该店日均 %.2f（汇总 %.2f）" % (d_tgt, p["daily"])
        # ★ 防超卖封顶（含渠道份额）
        safety = max(p["daily"] * safety_days, min_units)
        limit = max(0, int(p["total"] * share - safety))
        if cap and target > limit:
            rule += " | 封顶 %d 件（仓内 %g×%.2f - 安全 %g）" % (limit, p["total"], share, safety)
            target = limit
        # ★ 补货预警：可售不足且完全没有在途
        if p["days"] < alert_days and p.get("transitAll", 0) <= 0:
            alerts.append(dict(it, days=p["days"], daily=p["daily"], total=p["total"],
                               target=target))
        decisions.append(dict(it, days=p["days"], daily=p["daily"], total=p["total"],
                              target=target, tn=tn, remain=remain, limit=limit, rule=rule,
                              store_daily=d_tgt))
        if target > now:
            topup.append(dict(it, days=p["days"], daily=p["daily"], total=p["total"],
                              target=target, delta=target - now, rule=rule))
        else:
            ok.append(dict(it, days=p["days"], daily=p["daily"], total=p["total"],
                           target=target, rule=rule))
    return zero, topup, ok, noinfo, decisions, alerts


def save_alerts(alerts: list, out_path: str = "") -> str:
    """把补货预警写成 xlsx，返回路径（没有预警则不写）。"""
    if not alerts:
        return ""
    try:
        import openpyxl
    except ImportError:
        return ""
    from datetime import datetime
    p = Path(out_path) if out_path else Path(
        r"D:\together\全托管\SHEIN\BD-库存\补货预警_%s.xlsx" % datetime.now().strftime("%Y%m%d"))
    p.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "补货预警"
    ws.append(["商家SKU", "平台SKU", "可售天数", "7天日均", "仓内可用", "在途", "SHEIN现有", "建议"])
    for x in alerts:
        ws.append([x["seller"], x["sku"], x["days"], round(x["daily"], 2), x["total"],
                   x.get("transitAll", 0), x["now"], "补货（无在途，靠改 SHEIN 库存撑不住）"])
    for i, w in enumerate([24, 18, 11, 11, 12, 8, 12, 40], 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    wb.save(p)
    return str(p)


#: SHEIN「清零台账」（面板「修改库存 · 清零」的数据源）。
#: 用户 2026-11-12：SHEIN 半托管**没有预售**，只有「可售<=1天 → 线上清零」，
#: 所以 SHEIN 页签不给「预售中/已过预售」，只列清零记录。
#: 结构：{ "updatedAt": "...", "items": [ {store, code, variant, size, seller, sku, wh,
#:         before, total, daily, days, clearedAt, firstClearedAt, times, confirmed, source} ] }
CLEAR_LEDGER = ROOT / "data" / "shein-clear-ledger.json"
CLEAR_KEEP_DAYS = 60


def _code_norm(code: str) -> str:
    """款号归一：去掉字母前缀（N202201→202201、R1040→1040、E1040→1040、H103903→103903）。

    ⚠ 2026-11-13 用户报「202201-5SetA 是替发的、不该清零」查出的根因：
      领星明细里的 code 字段是 `N202201`（带字母），而商家SKU `BW-202201-5SetA-M`
      经 split_sku_any 出来是 `202201` ⇒ 两边 key 对不上 ⇒ 判「无库存记录」清零。
      纯字母款号（CARDIGAN / YOGA）保持原样。
    """
    s = str(code or "").strip().lower()
    if not s:
        return s
    rest = s.lstrip("abcdefghijklmnopqrstuvwxyz")
    return rest or s


def norm_key(text: str):
    """商家SKU / MSKU / 领星产品名 → (款号, 变体, 尺码) 小写三元组；拆不出返回 None。

    ⚠ 2026-11-12 用户报「BAN 在售款对不上领星总库存」查出的 bug：
      两边用的**不是同一个拆法**。领星那一侧把 `BS2-N204003-2B-S` 拆成
      code=204003（N 前缀被吃掉），而商家SKU 那侧 `BW-N204003-2B-S` 被手工
      split 成 code=n204003 ⇒ 同一个 SKU 变成两个 key ⇒ 面板查不到 → 判「无数据」
      → 既不补也不清（BW-N204003-* 五条一直裸奔）。
      这里统一走 `fetch_stock_track.split_sku_any()`（能吃 BS2-/BH-/BW- 前缀、
      吃掉款号字母前缀、归一 1XL 这类尺码），两边口径就一致了。
    """
    import fetch_stock_track as fst          # noqa: PLC0415

    s = str(text or "").strip()
    if not s:
        return None
    try:
        got = fst.split_sku_any(s)
    except Exception:                        # noqa: BLE001
        got = None
    if got and got[0] and got[2]:
        return (_code_norm(got[0]), str(got[1] or "").lower(), str(got[2]).lower())
    # 兜底：老的手工拆法（前缀-款-变体-尺码）。
    # ⚠ 只有「看起来像品牌前缀」的首段才剥（BAN/BD/BS2…，纯字母且 ≤4 位），
    #   否则 `207310-1H-W` 会被剥成 ('1h','','w')。
    parts = [p for p in s.split("-") if p]
    if len(parts) >= 4 and parts[0].isalpha() and len(parts[0]) <= 4:
        parts = parts[1:]
    if len(parts) >= 3:
        return (parts[0].lower(), "-".join(parts[1:-1]).lower(), parts[-1].lower())
    if len(parts) == 2:
        return (parts[0].lower(), "", parts[1].lower())
    return None


def split_seller(seller: str) -> tuple:
    """'BD-202504-5SetE-XL' → ('202504', '5SetE', 'XL')（与 build() 的 key_of 同口径）。"""
    k = norm_key(seller)
    if k:
        return k
    body = seller.split("-", 1)[1] if "-" in seller else seller
    return (body, "", "")


def load_clear_ledger() -> list:
    try:
        if CLEAR_LEDGER.exists():
            d = json.loads(CLEAR_LEDGER.read_text(encoding="utf-8"))
            return list(d.get("items") or [])
    except Exception:  # noqa: BLE001
        pass
    return []


def record_clear(store: str, rows: list, confirmed: set | None = None,
                 when: str = "", source: str = "pipeline") -> tuple:
    """把本轮「清零」记进台账（按 店+款+变体+尺码 去重，重复清零只累加次数）。

    rows 直接吃 build() 的 zero 列表（含 seller/sku/wh/now/days/daily/total）。
    confirmed 里是回读确认线上已=0 的平台SKU；when 不给就用现在。
    记录只保留 CLEAR_KEEP_DAYS 天内的（按最近清零时间），避免无限长。
    返回 (新增, 更新, 台账总数)。
    """
    from datetime import datetime, timedelta

    now = datetime.now()
    stamp = when or now.strftime("%Y-%m-%d %H:%M:%S")
    items = load_clear_ledger()
    idx = {(x.get("store"), x.get("code"), x.get("variant"), x.get("size")): x for x in items}
    conf = set(confirmed or ())
    added = upd = 0
    for z in rows:
        code, variant, size = split_seller(z["seller"])
        key = (store.upper(), code, variant, size)
        cur = idx.get(key)
        rec = {
            "platform": "SHEIN",
            "store": store.upper(),
            "code": code,
            "variant": variant,
            "size": size,
            "seller": z["seller"],
            "sku": z["sku"],
            "wh": z.get("wh") or "",
            "before": z.get("now"),
            "total": z.get("total"),
            "daily": round(float(z.get("daily") or 0), 2),
            "days": z.get("days"),
            "clearedAt": stamp,
            "firstClearedAt": stamp,
            "times": 1,
            "confirmed": (z["sku"] in conf) if conf else True,
            "source": source,
        }
        if cur:
            # 已有记录：保留首次时间，最近时间只往**新**了推（回填旧计划表不会把它改早）
            first = cur.get("firstClearedAt") or cur.get("clearedAt") or stamp
            last = cur.get("clearedAt") or stamp
            rec["firstClearedAt"] = min(first, stamp)
            rec["clearedAt"] = max(last, stamp)
            rec["times"] = int(cur.get("times") or 1) + (1 if stamp >= last else 0)
            rec["confirmed"] = rec["confirmed"] or bool(cur.get("confirmed"))
            items[items.index(cur)] = rec
            idx[key] = rec
            upd += 1
        else:
            items.append(rec)
            idx[key] = rec
            added += 1

    # 只留最近 CLEAR_KEEP_DAYS 天
    cut = (now - timedelta(days=CLEAR_KEEP_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    items = [x for x in items if (x.get("clearedAt") or "") >= cut]
    items.sort(key=lambda x: ((x.get("clearedAt") or ""), x.get("seller") or ""), reverse=True)
    CLEAR_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    CLEAR_LEDGER.write_text(json.dumps({"updatedAt": stamp, "items": items},
                                       ensure_ascii=False, indent=1), encoding="utf-8")
    return added, upd, len(items)


def sync_clear_online(store: str, live: dict, when: str = "") -> int:
    """把清零台账里该店记录与**线上现值**核对，写 onlineNow / checkedAt。

    为什么需要（2026-11-12 用户问「领星明明有库存为什么清零了」）：
    台账是历史账，清零后线上可能又被补回去（或货 11-12 才到）。面板只显示
    清零那一刻的状态就会误导，所以每轮都用 stock-query 回填线上现值：
      onlineNow > 0 → 面板标「已回补」，= 0 → 仍「已清零」。
    live = api.query() 的返回 {skuCode: {usable, ...}}。
    """
    from datetime import datetime

    items = load_clear_ledger()
    if not items:
        return 0
    stamp = when or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    n = 0
    for x in items:
        if (x.get("store") or "").upper() != store.upper():
            continue
        sku = x.get("sku")
        if sku in live:
            x["onlineNow"] = (live.get(sku) or {}).get("usable") or 0
            x["checkedAt"] = stamp
            n += 1
    if n:
        CLEAR_LEDGER.write_text(json.dumps({"updatedAt": stamp, "items": items},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
    return n


def clear_skus(store: str) -> list:
    """台账里该店的平台SKU（给上面那个核对用）。"""
    return [x["sku"] for x in load_clear_ledger()
            if (x.get("store") or "").upper() == store.upper() and x.get("sku")]


PUSH_CFG = ROOT / "config" / "shein_stock_push.json"


def stock_webhook() -> str:
    """库存推送 webhook 优先级：env FEISHU_WEBHOOK_SHEIN_STOCK → config/shein_stock_push.json
    → env FEISHU_WEBHOOK_STOCK → 默认业务群（None）。

    ⚠ config/shein_stock_push.json 已在 .gitignore 里：webhook 属凭证，不入库。
    """
    import os
    u = (os.environ.get("FEISHU_WEBHOOK_SHEIN_STOCK") or "").strip()
    if u:
        return u
    try:
        if PUSH_CFG.exists():
            d = json.loads(PUSH_CFG.read_text(encoding="utf-8"))
            u = str(d.get("webhook") or "").strip()
            if u:
                return u
    except Exception:  # noqa: BLE001
        pass
    return (os.environ.get("FEISHU_WEBHOOK_STOCK") or "").strip()


def push_summary(a, zero: list, topup: list, alerts: list, applied: bool) -> tuple:
    """推飞书群（库存调整专用群；没配就退回 TEMU 业务群）。"""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import notify_push as NP
    except Exception as e:
        return False, "notify_push 不可用：%s" % e
    lines = ["SHEIN %s 库存%s" % (a.store, "已执行" if applied else "预览"),
             "清零 %d 个 / 补货 %d 个 / 需补货预警 %d 个" % (len(zero), len(topup), len(alerts))]
    for z in zero[:10]:
        lines.append("清零 %s 可售%s天 原%s件" % (z["seller"], z["days"], z["now"]))
    for t in topup[:10]:
        lines.append("补货 %s +%d（目标%d，现有%d）" % (t["seller"], t["delta"], t["target"], t["now"]))
    if alerts:
        # v2 的预警是「在库+在途 < 补货点 ROP」，v1 才是「可售<N天且无在途」——
        # 以前两种都套 v1 的标题，群里就会出现「需补货（可售<2天）」后面跟着可售 9.78 天。
        is_rop = any("rop" in x for x in alerts)
        if is_rop:
            lines.append("—— 需补货（在库+在途 < 补货点 ROP）——")
            for x in alerts[:12]:
                lines.append("%s 可售%s天 日均%s 仓内%s 在途%s ROP%s" % (
                    x["seller"], x["days"], round(x["daily"], 1), x["total"],
                    x.get("transit", 0), x.get("rop", "")))
        else:
            lines.append("—— 需补货（可售<%.0f天且无在途）——" % a.alert_days)
            for x in alerts[:12]:
                lines.append("%s 可售%s天 日均%s 仓内%s" % (
                    x["seller"], x["days"], round(x["daily"], 1), x["total"]))
    hook = stock_webhook() or ""
    return NP.push_group("TEMU SHEIN 库存调整", "\n".join(lines), hook=hook)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SHEIN 库存双向同步（≥N天补 3 天量 / <N天清零）")
    ap.add_argument("--export", required=True)
    ap.add_argument("--store", default="BAN")
    ap.add_argument("--days", type=float, default=1.0, help="清零阈值（<=N 天清零），默认 1 天")
    ap.add_argument("--bands", default="3:1,7:2,inf:3",
                    help="分档 上界:倍率，逗号分隔，默认 3:1,7:2,inf:3")
    ap.add_argument("--gap", type=float, default=50.0,
                    help="仓总库存 - N天量 <= gap 时降成 1 天量（默认 50 件）")
    ap.add_argument("--fallback-days", type=float, default=1.0, help="上面那种情况用的天数，默认 1")
    ap.add_argument("--safety-days", type=float, default=1.0,
                    help="安全库存 = 日均 × N 天（防超卖），默认 1")
    ap.add_argument("--min-units", type=float, default=5.0,
                    help="安全库存下限（件），默认 5")
    ap.add_argument("--no-cap", action="store_true",
                    help="关掉防超卖封顶（默认开：上架 <= 仓内库存 - 安全库存）")
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--skip-pw-refresh", action="store_true")
    ap.add_argument("--share", type=float, default=1.0,
                    help="SHEIN 渠道可占仓内库存的比例（多渠共享时用，如 0.5），默认 1.0")
    ap.add_argument("--alert-days", type=float, default=2.0,
                    help="可售低于 N 天且无在途 → 记入补货预警，默认 2")
    ap.add_argument("--alert-out", default="",
                    help="补货预警 xlsx 输出路径（默认 D:\\together\\全托管\\SHEIN\\BD-库存\\补货预警_<日期>.xlsx）")
    ap.add_argument("--push", action="store_true", help="把补货预警 + 本轮改动推到飞书群")
    ap.add_argument("--apply", action="store_true", help="真提交；不带就是预览")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个补货（调试用）")
    ap.add_argument("--refresh-track", action="store_true",
                    help="顺带重抓 九部/十部 看板（平时不用：那两个板块有自己的定时任务）")
    ap.add_argument("--store-daily", default="",
                    help="库存管理表 xlsx（总销售表）：给了就用该店自己的「最近7天日均」定目标量；"
                         "不给则用全渠道汇总日均")
    ap.add_argument("--store-daily-sheet", default="总销售表", help="该表 sheet 名，默认 总销售表")
    ap.add_argument("--policy", default="v2", choices=["v1", "v2"],
                    help="v1=可售天数分档（旧）；v2=服务水平+ROP+ABC的DOS（默认）")
    ap.add_argument("--lead-days", type=float, default=45.0,
                    help="从国内发到帕沃尔仓的补货周期 L（天），默认 45")
    ap.add_argument("--local-days", type=float, default=3.0,
                    help="SHEIN 侧发货时效（天），默认 3")
    ap.add_argument("--z", dest="z_value", type=float, default=1.65,
                    help="服务水平 z 值（1.65≈95%，2.33≈99%），默认 1.65")
    ap.add_argument("--dos", default="7,3,1", help="A/B/C 类目标可售天数，默认 7,3,1")
    ap.add_argument("--abc", default="0.2,0.5", help="ABC 切分比例，默认 0.2,0.5")
    ap.add_argument("--min-listing", type=float, default=5.0,
                    help="本店无销量时的保底挂单量（件），默认 5；0=关闭")
    ap.add_argument("--no-trend", action="store_true",
                    help="关掉趋势调档（默认开：3天日均/14天日均 ≥1.3 加档、≤0.7 降档）")
    ap.add_argument("--trend-up", type=float, default=1.3)
    ap.add_argument("--trend-down", type=float, default=0.7)
    ap.add_argument("--trend-boost", type=float, default=1.4)
    ap.add_argument("--trend-cut", type=float, default=0.7)
    ap.add_argument("--no-rules", action="store_true",
                    help="不套用「替代/拆解」规则（config/shein_stock_rules.json）")
    ap.add_argument("--no-fallback", action="store_true",
                    help="关掉「无数据」兜底（默认开：仓内0+无在途→清零；仓内有货→保底挂 min_listing）")
    ap.add_argument("--rules", default="", help="规则文件路径（默认 config/shein_stock_rules.json）")
    a = ap.parse_args(argv)

    if not a.no_refresh:
        refresh(skip_pw=a.skip_pw_refresh, refresh_track=a.refresh_track)
    print("[数据] %s" % data_ages())

    zero, topup, ok, noinfo, decisions, alerts = build(
        a.export, a.store, a.days, a.gap, a.fallback_days, parse_bands(a.bands),
        a.safety_days, a.min_units, not a.no_cap, a.share, a.alert_days,
        a.store_daily, a.store_daily_sheet, a.policy, a.lead_days, a.local_days,
        a.z_value, tuple(float(x) for x in a.dos.split(",")),
        tuple(float(x) for x in a.abc.split(",")), a.min_listing,
        not a.no_trend, a.trend_up, a.trend_down, a.trend_boost, a.trend_cut, not a.no_rules, a.rules,
        not a.no_fallback)
    if a.limit:
        topup = topup[:a.limit]

    print("\n[决策明细] 可售>=%g 天的 %d 个：" % (a.days, len(decisions)))
    for d in decisions:
        print("   %-24s 可售%-7s 日均%-6s 仓内%-6s 目标%-5s 现有%-5s → %s"
              % (d["seller"], d["days"], round(d["daily"], 2), d["total"], d["target"],
                 d["now"], d["rule"]))
    print("\n[结果] 需清零 %d 个 / 需补库存 %d 个 / 已达标 %d 个 / 无销量数据 %d 个 / 补货预警 %d 个"
          % (len(zero), len(topup), len(ok), len(noinfo), len(alerts)))
    if alerts:
        print("\n--- 补货预警（触发条件见规则）---")
        for x in alerts:
            print("   %-24s 可售%-6s 日均%-6s 仓内%-6s 线上%-5s %s" % (
                x["seller"], x["days"], round(x["daily"], 2), x["total"], x["now"],
                ("ROP=%.0f 在库+在途=%.0f" % (x["rop"], x["on_hand"])) if "rop" in x else ""))
    if zero:
        print("\n--- 清零 ---")
        for z in zero:
            print("   %-24s %-16s 可售%-6s 现有%-5s → 0" % (z["seller"], z["sku"], z["days"], z["now"]))
    if topup:
        print("\n--- 补库存（分档：<=%g天清零；%s；仓余<=%g 降 %g 天量）---"
              % (a.days, a.bands, a.gap, a.fallback_days))
        for t in topup:
            print("   %-24s %-16s 可售%-7s 日均%-6s 现有%-5s 目标%-5s 加 %s"
                  % (t["seller"], t["sku"], t["days"], round(t["daily"], 2), t["now"], t["target"], t["delta"]))

    out = save_alerts(alerts, a.alert_out)
    if out:
        print("[alert] 补货预警 → %s" % out)
    if a.push:
        ok, why = push_summary(a, zero, topup, alerts, applied=a.apply)
        print("[push] %s %s" % ("OK" if ok else "FAIL", why))

    if not a.apply:
        print("\n[preview] 加 --apply 才会真的提交")
        return 0

    rows = []
    for z in zero:
        rows.append(dict(sku=z["sku"], warehouse=z["wh"], quantity=0, reason="可售<3天清零"))
    if rows:
        res = api.change(rows, a.store, "OVERWRITE", apply=True)
        for x in res:
            print("   [OVERWRITE %s] %-16s %s %s" % ("OK" if x["ok"] else "FAIL", x["sku"], x["code"], x["msg"]))
    if topup:
        rows = [dict(sku=t["sku"], warehouse=t["wh"], quantity=t["delta"], reason="补3天量(可售>=3)")
                for t in topup]
        res = api.change(rows, a.store, "ADD", apply=True)
        for x in res:
            print("   [ADD %s] %-16s %s %s" % ("OK" if x["ok"] else "FAIL", x["sku"], x["code"], x["msg"]))

    # 回读
    check = [z["sku"] for z in zero] + [t["sku"] for t in topup]
    live = api.query(check, a.store) if check else {}
    print("\n---- 回读 ----")
    bad = 0
    for z in zero:
        u = (live.get(z["sku"]) or {}).get("usable")
        bad += 0 if u == 0 else 1
        print("   %-16s 可用%-5s 期望 0    %s" % (z["sku"], u, "✓" if u == 0 else "✗"))
    for t in topup:
        u = (live.get(t["sku"]) or {}).get("usable")
        good = (u or 0) >= t["target"]
        bad += 0 if good else 1
        print("   %-16s 可用%-5s 期望 >=%-4s %s" % (t["sku"], u, t["target"], "✓" if good else "✗"))
    print("[结果] 未达标 %d 个" % bad)
    return 0 if bad == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
