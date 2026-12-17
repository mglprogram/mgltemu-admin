# -*- coding: utf-8 -*-
"""run_temu_fulfill.py — TEMU 发货**整链**（拆仓 → 买面单 → 两个仓各自发货 → 批量确认发货）。

为什么单独一个入口（2026-11-06 用户令「把这个发货流程封装成 skill 并 pipeline 化」）：
    这一段履约横跨**两个平台**（TEMU 商家中心 + 帕沃尔海外仓/领星 OMS），
    单看任何一个脚本都拼不出「42 单拆两仓 → 分别买面单 → 各自发货 → 回 TEMU 确认」这条链，
    而顺序又是固定的。故按 ai-python-methodology「流水线定义规定」D1：
    **顺序放数据（`data/temu_fulfill_pipeline.json`），怎么跑放代码（本文件）。**

链条（16 步 · 2026-11-07 固化 · 唯一权威＝`data/temu_fulfill_pipeline.json → steps`）：
    refresh_stock 拉两源最新库存 + 聚合库存跟踪（必须最先）
    export_orders ★ 导表：TEMU 订单导出（Start=当天-7 / End=当天，过滤已取消）
    split      拆仓（恒信优先、帕沃尔兜底；缺货单出 Excel 交人工）
    label_pw   帕沃尔那份：TEMU 买面单（按仓分两批：加州3仓 / kansas仓）
    label_hx   恒信那份：TEMU 买面单（恒信加州3 + 物流商 7 家含燕文）
    hwc_order  ★ 帕沃尔 hwc_shop「店铺→全部订单」按参考单号 **下单代发**（＝下单）
    pw_fail_scan 下单失败自动扫描（只读）：定 同仓换Fn / 跨仓改仓 / 交人工
    pw_fail_fix  按方案改仓 + 改 Fnsku + 重新下单代发（写）
    pw_receive 帕沃尔 deliver pb=1「待确认订单」：确认订单 → 回读状态
    pw_track   帕沃尔 deliver pb=2：未出跟踪号 → 批量获取单号
    hx_ship    恒信领星 OMS：分配仓库&物流 → 确定并审核 → 「处理中」复核
    capture_pw / hx_oms_check 抓两仓终态（判失败的唯一来源）
    temu_confirm TEMU：待发货 → 精确勾选有运单号的单 → 批量确认发货（四层）
    report     出 `<店>_缺货与失败订单_<日期>.xlsx`（`<店> 恒信仓 / <店> 帕沃尔仓 / <店> 缺货 / 失败订单`）

⚠ `hwc_order`（下单代发）与 `pw_receive`（确认订单）是**两个不同的下单环节**，
  顺序不许对调：先 hwc 下单代发才产生失败单，修完才去确认订单、最后取号。

写操作闸门：`--confirm` 才真跑写操作（WRITE_STEPS）；不给只做只读步骤。
顺序改动只改 json，别在本文件里另写一份顺序（`tests/test_pipeline_frozen.py` 守着）。

看流程图之前先记三件事（2026-11-11）：

1. **帕沃尔那一段（下单代发 → 失败单）只有一份实现**：`run_pw_fulfill.py` + `data/pw_fulfill_pipeline.json`
   （pw-fulfill skill）。本文件里 `pw_update_orders` / `hwc_order` / `pw_fail_scan` / `pw_fail_fix`
   只做转调（`_run_pw`）。要改帕沃尔的动作，去改那边，别回到这里再写第二份。
2. 下面这份表是 **TEMU / 恒信 / SHEIN / 出表推送** 这一圈的顺序（唯一权威仍是 json）。
3. `label_pw` / `label_hx` / `temu_confirm` 当前 `enabled: false`（用户 2026-11-10 令）。

用法：
    python scripts/power/run_temu_fulfill.py --store BEL --file "<导出订单.xlsx>" --confirm
    python scripts/power/run_temu_fulfill.py --store BEL --file ... --from label_pw --to pw_track --confirm
    python scripts/power/run_temu_fulfill.py --store BEL --file ... --only split
    python scripts/power/run_temu_fulfill.py --store BEL --file ... --reuse-page online-shipping.html
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
#: skill 根目录（SHEIN 导出脚本在这里；不在本仓里，别搬进 TEMU/scripts）
_SKILLS = os.path.expanduser("~/.agents/skills")
_WS = os.path.dirname(os.path.dirname(_HERE))
_LIB = os.path.join(_HERE, "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

DEFAULT_STEPS = os.path.join(_HERE, "data", "temu_fulfill_pipeline.json")
DEFAULT_CFG = os.path.join(_HERE, "data", "temu_buylabel.json")

#: 面板刷新入口（发布 admin 面板到 Cloudflare Pages；`--request --wait` = 同步等这一轮发完）
PANEL_REFRESH = os.path.join(_WS, "scripts", "panel_refresh.py")

#: 需要**真写**（改平台状态 / 花钱）的步骤 → 没有 --confirm 一律跳过。
#:
#: ★ 2026-11-07 加 `hwc_order`：hwc_shop「下单代发」是真下单（会扣库存/生成出库单），
#:   之前漏了它 ⇒ 只读预演会**照样下单**。`tests/test_pipeline_frozen.py` 现在守着这条。
#: ★ 2026-11-08 加 `pw_update_orders`：帕沃尔「更新订单」会触发店铺订单同步（写操作），
#:   同样必须挡在 --confirm 之后。
WRITE_STEPS = ("pw_update_orders", "label_shein", "label_shein_verify",
               "label_pw", "label_hx", "hwc_order", "pw_fail_fix",
               "pw_receive", "pw_track", "hx_ship", "temu_confirm")

#: **不参与自动发货整链**的店（用户 2026-11-11 令：「BEGL 店铺不参与一整个发货流程，人工发现阶段」）。
#: BEGL 没有 OpenAPI 密钥 ⇒ 买不了面单、进不了闭环；整链直接拒绝，不给它派子代理。
#: 真要人工试跑必须显式 `--allow-manual-store`。
MANUAL_ONLY_STORES = ("BEGL",)


# ---------------------------------------------------------------- 纯函数（可单测）

def _hx_auto_enabled(store: str) -> bool:
    """本店的 `hx_ship` 在 pipeline 里是否启用（读 enabled / enabled_stores / disabled_stores）。

    ★ 2026-11-13：BHY / BEL 的恒信单是**人工处理**的，这些单永远不进领星 OMS；
      report 里那套「OMS 查不到 ⇒ 发货数量对不上」的核对对它们不成立，必须先问这一步。
      读不到 spec 时返回 True（保守：保持旧行为，不静默关掉核对）。
    """
    try:
        spec = _read_json(DEFAULT_STEPS)
        for st in spec.get("steps") or []:
            if str(st.get("name")) == "hx_ship":
                return step_enabled(st, store)
    except Exception:                                  # noqa: BLE001
        pass
    return True


def step_enabled(step: dict, store: str) -> bool:
    """该步骤对**这个店**是否启用（纯函数）。

    支持三种写法（`enabled` 优先，其次 `enabled_stores` / `disabled_stores`）：
      · `enabled: false`                      → 对所有店禁用
      · `enabled_stores: ["BS","BD"]`         → **只**对这些店启用，其他店禁用
      · `disabled_stores: ["BEL"]`            → 只对这些店禁用

    ★ 2026-11-10 用户口径：「pw_receive / pw_track / hx_ship 这三步 SHEIN 店铺是开启的」
      ⇒ 一个店一张口径。判定与 `select_steps` 共用本函数，别在两处各写一套。
    """
    s = (store or "").strip().upper()
    if step.get("enabled", True) is False:
        return False
    only = [str(x).upper() for x in (step.get("enabled_stores") or [])]
    if only:
        return s in only
    off = [str(x).upper() for x in (step.get("disabled_stores") or [])]
    if off:
        return s not in off
    return True


def select_steps(steps: list, only: str = "", frm: str = "", to: str = "",
                 store: str = "") -> list:
    """按 `--only` / `--from` / `--to` 截取本次要跑的步骤（纯函数）。

    规则：
      · `only` 非空 → 只要这些（逗号分隔），顺序仍按定义走
      · `from` 指定起点（含），`to` 指定终点（含）；两者都空＝全跑
      · 名字不存在 → 抛错（**不静默跳过**，否则会"跑完了但其实没跑"）
    """
    names = [str(s.get("name") or "") for s in (steps or [])]
    disabled = [str(s.get("name") or "") for s in (steps or [])
                if not step_enabled(s, store)]
    if only:
        want = [x.strip() for x in only.split(",") if x.strip()]
        bad = [w for w in want if w not in names]
        if bad:
            raise ValueError("--only 里有不存在的步骤：%s（可选项 %s）"
                             % (", ".join(bad), ", ".join(names)))
        off = [w for w in want if w in disabled]
        if off:
            raise ValueError("--only 里的步骤对本店已禁用（enabled/enabled_stores/disabled_stores）：%s"
                             % ", ".join(off))
        # ★ 2026-11-10：`enabled=false` 的步骤**连 --only 也点名不到** ——
        #   用户明确「TEMU 买面单已被禁用」，不能靠显式点名把它跑起来。
        return [s for s in steps if s.get("name") in want]
    i0, i1 = 0, len(names) - 1
    if frm:
        if frm not in names:
            raise ValueError("--from 步骤不存在：%s（可选项 %s）" % (frm, ", ".join(names)))
        i0 = names.index(frm)
    if to:
        if to not in names:
            raise ValueError("--to 步骤不存在：%s（可选项 %s）" % (to, ", ".join(names)))
        i1 = names.index(to)
    if i0 > i1:
        raise ValueError("--from(%s) 在 --to(%s) 之后，顺序反了" % (frm, to))
    # ★ 2026-11-10：`enabled=false` / 本店不在 `enabled_stores` 的步骤在整链里**剔除**
    #   （不是跳过留痕），否则 --to label_hx 这类会把区间撑大却什么都没跑。
    return [s for s in steps[i0:i1 + 1] if step_enabled(s, store)]


def gate_write(step_name: str, confirm: bool) -> str:
    """写操作闸门（纯函数）：返回 `"run"` / `"skip"`；不通过就跳过而不是假装跑了。"""
    if step_name in WRITE_STEPS and not confirm:
        return "skip"
    return "run"


#: 这些步骤失败**不阻断**后续（只是那一段没做成，后面的段独立成立）
#:
#: ★ 2026-11-06 真机教训：`label_hx`（恒信那份买面单）因仓名写错抛 no-option，
#:   整链**在第一步就停**，导致后面的 `pw_receive` / `pw_track` / `temu_confirm`
#:   一个都没跑 —— 而帕沃尔那 124 单其实早就下好单、只等确认发货。
#:   用户 2026-11-06 口径：「可以调…最后一步批量确认发货」+「这个是发货的最后一步」
#:   ⇒ 中间段失败要**继续往下跑**，把能做完的做完，最后如实汇总哪段没成。
SOFT_STEPS = ("label_pw", "label_hx", "hx_ship",
              # ★ 2026-11-06：修不动的失败单不能把整链拖死 —— 它会被 report 收进
              #   失败 sheet 交人工；后面 pw_track / temu_confirm 对已成功的单照样有意义。
              "pw_fail_fix",
              # ★ 2026-11-07 用户口径（BEL 实跑后定）：「最重要就是你的 pipeline 规定的
              #   硬失败改成软失败」。真机依据：BEL 19 单恒信面单买到 19/19、OMS 19 单
              #   全部 status=2 仓库处理中且有运单号 —— 但「已受理但没运单号」/「已下单
              #   但取号没回」这类判据当时把 19 单误报成失败，还把后面的 pw_track /
              #   temu_confirm 全带停。发货链是**每单一独立**的，任何一段的判断不成立
              #   都不该让别的单发不出去。
              #   ⚠ 软失败不是"当成功"：这一步照样记 fail，由 `report` 落进失败 sheet
              #     交人工；`stopped_at` 只认硬失败（见下面 summarize 那段）。
              "hwc_order", "pw_receive", "pw_track",
              "capture_pw", "hx_oms_check", "temu_confirm", "report")

#: 只有这两个**结构性问题**才允许停下整链（其余一律软失败继续）：
#:   `refresh_stock` 拉不到最新库存 / `split` 没有拆仓结果 → 后面每一步都没有输入，
#:   继续跑只会按空清单"假装跑完"。名字不许出现在 SOFT_STEPS 里（测试守着）。
#: ★ 2026-11-25 用户令：SHEIN 店与 TEMU 店**必须区分**。
#:   SHEIN 店（BAN/BS/BD/BE）的面单走 SHEIN 开放平台 API（`label_shein` 那一步），
#:   **不走 TEMU 买面单** —— 它们没有 TEMU 账号，任何 TEMU 侧动作都会撞授权，
#:   触发「TEMU 登录态失效，需要人工登录」的误告警（2026-11-25 04:00 的 BAN 就是这样）。
SHEIN_STORES = ("BAN", "BS", "BD", "BE", "BANGL", "BSGL", "BEGL")

STRUCTURAL_STEPS = ("refresh_stock", "split")


def step_is_soft(name: str) -> bool:
    """这一步失败要不要**继续往下跑**（纯函数）。

    ★ 2026-11-07 用户口径：「最重要就是你的 pipeline 规定的硬失败改成软失败」。
      默认软；只有 `STRUCTURAL_STEPS` 是硬 —— 它们失败＝整条链没有输入。
    """
    return name not in STRUCTURAL_STEPS


def summarize(runs: list) -> dict:
    """把每步执行结果汇总成一份可判定的总账（纯函数）。

    `ok` 只表示「整链没被结构性步骤打断」；`failed` / `soft_failed` 必须一起看，
    否则会把「跑完了但有单没发成」读成成功（2026-11-07 用户在意的那一点）。
    """
    out = {"total": len(runs), "ran": [], "skipped": [], "failed": [],
           "soft_failed": [], "hard_failed": [], "ok": True, "stopped_at": ""}
    for r in runs or []:
        n = r.get("name") or ""
        if r.get("status") == "ok":
            out["ran"].append(n)
        elif r.get("status") == "skip":
            out["skipped"].append(n)
        else:
            out["failed"].append(n)
            if r.get("soft"):
                out["soft_failed"].append(n)
            else:
                out["hard_failed"].append(n)
                if not out["stopped_at"]:
                    out["stopped_at"] = n
                    out["ok"] = False
    return out


# ---------------------------------------------------------------- 各步实现

def _run_py(args: list, log=print, timeout: int = 3600) -> tuple[int, str]:
    """起子进程跑另一个脚本（每个平台一套会话，子进程隔离更稳）。"""
    cmd = [sys.executable] + args
    log("   $ %s" % " ".join(os.path.basename(a) if i == 0 else a
                             for i, a in enumerate(args)))
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, cwd=_WS, env=env)
        if p.returncode == 0:
            return p.returncode, (p.stdout or "")[-1500:]
        # ★ 2026-11-25（用户「修复」）：失败时**先**放 stderr 尾部再放 stdout 尾部。
        #   原实现是 stdout[-1500:] + stderr[-800:]，而上游 `raise RuntimeError(...: %s" % (rc, tail[-400:]))`
        #   只截 tail 的最后 400 字 ⇒ 恰好落在 stderr 的**中段**，把真正的
        #   `RuntimeError: 窗口 BD 未开` 那行切掉了，飞书里只剩一段 `File "...", in fetch_page`
        #   （2026-11-25 BD 就是被这句误导成「拆仓失败」的）。
        #   stderr 里是 Python traceback 的**结尾**（异常类型 + 原因），必须优先保留。
        err = (p.stderr or "").strip()
        out = (p.stdout or "").strip()
        tail = ""
        if err:
            tail += "[stderr 尾部]\n" + err[-900:]
        if out:
            tail += ("\n" if tail else "") + "[stdout 尾部]\n" + out[-900:]
        return p.returncode, tail
    except subprocess.TimeoutExpired:
        return 124, "超时（%ds）" % timeout


def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def _heal_temu_session(store: str, log=print) -> bool:
    """跑总链途中遇 403 / 窗口未开 / 认证页时，调 `label_session.ensure_login` 原地自愈。"""
    if str(store or "").upper() in SHEIN_STORES:
        return False
    try:
        import label_session as _LS  # noqa: PLC0415
        log("   [自愈] 检测到 TEMU 会话/窗口异常 → 尝试重开窗 + 重授权")
        return bool(_LS.ensure_login(store, log=log))
    except Exception as _ex:  # noqa: BLE001
        log("   [自愈] 跳过（%s）" % str(_ex)[:100])
        return False


def _split_file(store: str, xlsx: str, out_json: str, log=print,
                prefer: str = "HX", from_api: str = "") -> dict:
    """拆仓（复用 bel_split_by_stock.py，纯读 + 落 json）。

    `prefer` 透传「先查哪个源」：默认 "HX"（用户 2026-11-06 口径：恒信优先），
    "PW" 是 11-05 的旧口径（帕沃尔优先）。

    ★ 2026-11-24：`from_api` 非空 ⇒ 走接口读订单（`--from-api <店>`），
      跳过导出 xlsx；货号来自 `recentOrderList` 的 `extCodeList[0]`。
    """
    if from_api:
        args = [os.path.join(_HERE, "bel_split_by_stock.py"),
                "--from-api", from_api, "--out", out_json,
                "--prefer", prefer, "--store", store]
    else:
        args = [os.path.join(_HERE, "bel_split_by_stock.py"),
                "--file", xlsx, "--out", out_json,
                "--prefer", prefer, "--store", store]
    rc, tail = _run_py(args, log=log, timeout=900)
    if rc != 0 and from_api and any(k in (tail or "") for k in (
            "403", "400020037", "No Permission", "未开", "未找到 TEMU", "authentication", "login")):
        if _heal_temu_session(from_api, log=log):
            rc, tail = _run_py(args, log=log, timeout=900)
    if rc != 0:
        # ★ 2026-11-25：报错里要带**整店口径**的落点点名，并把最后一个异常行提到最前，
        #   否则 tail[-400:] 会把「RuntimeError: 窗口 BD 未开」切掉（见 _run_py 注释）。
        last = ""
        for ln in reversed(tail.splitlines()):
            s = ln.strip()
            if s and not s.startswith(("File ", "Traceback", "~")):
                last = s
                break
        raise RuntimeError("拆仓失败（rc=%s，源=%s）：%s%s"
                           % (rc, ("接口 from-api=%s" % from_api) if from_api else os.path.basename(xlsx or ""),
                              ("【%s】" % last[:200]) if last else "", tail[-600:]))
    d = _read_json(out_json)
    counts = d.get("counts") or {}
    log("   拆仓结果（优先 %s）：恒信 %s / 帕沃尔 %s / 缺货 %s / 预售 %s"
        % (prefer, counts.get("HX"), counts.get("PW"), counts.get("MISS"),
           counts.get("PRESALE")))
    return d


def _dedupe_orders(rows: list) -> list:
    """同一单号只保留一条（顺序不变）。

    ★ 2026-11-08 修（真机踩到）：拆仓是按 SKU 行分的，**同一订单两个 SKU 会出现两行**，
      写进 txt 就是重复单号。BHY 今天 hx 148 行 / 145 个单号 ⇒ TEMU 批量页只认 145 个订单，
      `place_only` 的闸门「页面订单数 148」永远过不去 ⇒ 报
      「页面未就绪，拒绝确认下单：页面订单数 145 < 目标 148」，看着像页面没加载好，其实是清单重了。
      买面单本来就是**一单一张运单**，按单号去重才是对的。
    """
    seen, out = set(), []
    for r in rows:
        o = str(r.get("ord") or "").strip()
        if not o or o in seen:
            continue
        seen.add(o)
        out.append(r)
    return out


def _write_group_txt(split: dict, out_dir: str) -> dict:
    """把三组单号写成 txt（后续步骤按组喂）。返回 {组名: 文件路径}。

    ★ 2026-11-08：写盘前**按单号去重**（见 `_dedupe_orders` 的踩坑说明）。
    """
    os.makedirs(out_dir, exist_ok=True)
    files = {}
    for key, fn in (("PW", "pw.txt"), ("HX", "hx.txt"), ("MISS", "miss.txt"),
                    ("PRESALE", "presale.txt")):
        rows = _dedupe_orders(((split.get("groups") or {}).get(key)) or [])
        p = os.path.join(out_dir, fn)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(r["ord"] for r in rows) + ("\n" if rows else ""))
        files[key] = p
    # 帕沃尔再按仓拆（帕沃尔主仓 / kansas仓），因为买面单要分两批。
    # ★ 2026-11-06 真机（用户两次纠正）：
    #   **两个店的仓名不是一套写法** —— BEL=`加州3仓`（数字 3）、BHY=`加州三仓`（中文三）。
    #   写死任意一个，另一个店就报 `no-option:<仓名>`（下拉里没这个选项）。
    #   权威位置＝`data/temu_buylabel.json → stores.<店>.warehouse_default`（有实测证据）。
    #   这里按 split.json 里**实际出现的 wh 值**分组，键就是仓名本身。
    for wh in {str(r.get("wh") or "") for r in ((split.get("groups") or {}).get("PW") or [])}:
        if not wh:
            continue
        fn = "pw_%s.txt" % wh.replace("仓", "")
        rows = _dedupe_orders([r for r in ((split.get("groups") or {}).get("PW") or [])
                               if str(r.get("wh") or "") == wh])
        p = os.path.join(out_dir, fn)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(r["ord"] for r in rows) + ("\n" if rows else ""))
        files[wh] = p
    return files


def _ords(path: str) -> list:
    try:
        return [x.strip() for x in open(path, encoding="utf-8") if x.strip()]
    except Exception:  # noqa: BLE001
        return []


def _publish_panel(store: str, log=print) -> str:
    """**刷新面板并上线**（`panel_refresh.py --request --wait`）；失败只留痕，绝不抛。

    ★ 2026-11-12 用户令：「refresh_stock 这一步再加一个步骤：从帕沃尔和领星拉取最新库存后，
      领星总库存面板重新上线发布」。
    为什么必须单列这一步：`fetch_stock_track.py` 只是把聚合结果写进
    `temu-admin/public/data/stock-track.json`，而 `temu-admin/.gitignore` 把 `public/data/`
    挡在 git 外 ⇒ **只写文件永远不会上线**。真正上线＝`panel_refresh` → `publish_admin.py`
    → `wrangler pages deploy`（`--data-only` 约 35s，需要重建时 2~4 分钟）。
    2026-11-12 实测：手动跑三店整链，refresh_stock 各写了一遍磁盘，线上仍是 12:30
    定时任务发布的那版 —— 就因为整链里没有这一步。
    用 `--wait` 而不是默认异步：异步子进程会被 DSH 的 KILL_ON_JOB_CLOSE job 带走
    （`notify_panel.cmd` 里记着这个坑），同步跑完才敢说「这一步跑完线上就是新的」。
    发布失败**不算 refresh_stock 失败**（它是通知类副作用，不该把结构性步骤带挂）。

    ★ 2026-11-12 用户令「面板发布加单飞锁（当天只一家店发）」：
      五店并发时每个店的 refresh_stock 都会调一次 `wrangler pages deploy` ⇒ 5 个部署互相覆盖，
      线上那版成了"最后提交的那个"，`generatedAt` 抖动、还会白等几分钟。
      落地两层：① 窗口锁键 `PANEL-PUB` 串行（`PANEL_LOCK_WAIT`，默认 600s）；
      ② 当天 `out/<日期>/panel_publish.json` 打戳 —— 已发过就跳过，**一天只发一次**
      （`PANEL_PUBLISH_ONCE=0` 可关掉这个单飞，回到每店各发一次）。
    """
    if not os.path.exists(PANEL_REFRESH):
        log("   面板发布：跳过（找不到 %s）" % PANEL_REFRESH)
        return "skip(missing)"
    stamp = (os.environ.get("PANEL_STAMP_FILE")
             or os.path.join(_HERE, "out", time.strftime("%Y-%m-%d"), "panel_publish.json"))
    once = os.environ.get("PANEL_PUBLISH_ONCE", "1") not in ("0", "false", "False")
    old = _read_json(stamp) if once else {}
    if once and old.get("ok") and str(old.get("date") or "") == time.strftime("%Y-%m-%d"):
        log("   面板发布：跳过（今天已由 %s 发布过：%s）"
            % (old.get("store") or "-", str(old.get("result") or "")[:120]))
        return "skip(already:%s)" % (old.get("store") or "-")

    lock = _panel_lock(store, log)
    try:
        with lock:
            # 拿到锁后再看一眼戳：并发时先到的店已经发完了
            old2 = _read_json(stamp) if once else {}
            if once and old2.get("ok") and str(old2.get("date") or "") == time.strftime("%Y-%m-%d"):
                log("   面板发布：跳过（刚被 %s 发过）" % (old2.get("store") or "-"))
                return "skip(already:%s)" % (old2.get("store") or "-")
            rc, tail = _run_py([PANEL_REFRESH, "--request", "--wait",
                                "--reason", "fulfill-refresh-stock:%s" % store],
                               log=log, timeout=900)
            lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
            last = (lines[-1] if lines else "")[:200]
            try:
                os.makedirs(os.path.dirname(stamp), exist_ok=True)
                with open(stamp, "w", encoding="utf-8") as f:
                    json.dump({"date": time.strftime("%Y-%m-%d"),
                               "store": store, "ok": rc == 0, "result": last,
                               "at": time.strftime("%Y-%m-%d %H:%M:%S")},
                              f, ensure_ascii=False, indent=1)
            except OSError:
                pass
    except Exception as ex:                       # noqa: BLE001
        if type(ex).__name__ != "WindowBusy":
            raise
        log("   ⚠ 面板发布被占（PANEL-PUB 锁等不到）→ 本次跳过：%s" % str(ex)[:160])
        return "skip(lock)"
    if rc != 0:
        log("   ⚠ 面板发布失败（rc=%s，不影响发货）：%s" % (rc, last))
        return "fail rc=%s %s" % (rc, last)
    log("   面板发布：%s" % (last or "ok"))
    return last or "ok"


def _panel_lock(store: str, log=print):
    """面板发布单飞锁（与本文件其它窗口锁同一实现，键 `PANEL-PUB`）。"""
    try:
        pp = os.path.dirname(_HERE)
        if pp not in sys.path:
            sys.path.insert(0, pp)
        from window_lock import window_lock  # noqa: PLC0415
    except Exception as ex:                       # noqa: BLE001
        log("   [锁] 拿不到窗口锁模块（%s）→ 不加锁继续跑" % str(ex)[:100])
        import contextlib  # noqa: PLC0415
        return contextlib.nullcontext()
    return window_lock(os.environ.get("PANEL_LOCK_KEY", "PANEL-PUB"),
                       "panel-publish-%s" % (store or "all"),
                       wait_seconds=float(os.environ.get("PANEL_LOCK_WAIT", "600")),
                       log=lambda m: log("   [锁] %s" % m))


#: KLS 两个视图的 mallid（与 `pw_switch_store.KLS` 同源，改一处即可）
KLS_VIEW_MALLID = {"local": "634418220469472", "plain": "634418220317839"}

#: ★ 2026-11-27 硬防线：只有**多视图店**才需要校验并切换到 `local`（半托管）。
#:   BHY / BEL 只有一个视图（顶栏显示 `HYGINIX` / `Elanvoke`，不含 `local`/`半托管`），
#:   绝不能进入视图切换 —— 否则路线 B 会把 KLS 的 `mallid` 写进 BHY / BEL 窗口！
MULTI_VIEW_STORES = ("KLS", "KINGLAMANSPORT")


def _lookup_store_map(store: str) -> dict:
    """从 `data/ziniao_power_map.json` 按店名/后缀/窗口名查店铺配置（大小写不敏感，兼容 KLS）。"""
    s = str(store or "").strip()
    if not s:
        return {}
    want = {"KLS": "KINGLAMANSPORT"}.get(s.upper(), s.upper())
    try:
        rows = (_read_json(os.path.join(_HERE, "data", "ziniao_power_map.json"))
                .get("mapping") or [])
    except Exception:  # noqa: BLE001
        rows = []
    for m in rows:
        keys = {
            str(m.get("power_name") or "").upper(),
            str(m.get("export_suffix") or "").upper(),
            str(m.get("ziniao_account") or "").upper(),
            str(m.get("ziniao_window_name") or "").upper(),
        }
        if want in keys or s.upper() in keys:
            return m
    return {}

#: 顶栏切店面板：点该视图项。`wantLow` 是视图名小写（`local` / `半托管`）。
JS_PICK_VIEW = r"""(wantLow) => {
  const t = (e) => (e.innerText || '').replace(/\s+/g, ' ').trim();
  const items = Array.from(document.querySelectorAll(
    '[class*=storeItem],[class*=store-item],[class*=shopItem],[class*=mallItem],li,div'))
    .filter(e => e.offsetParent !== null && t(e).length > 0 && t(e).length < 80);
  const hit = items.find(e => {
    const s = t(e).toLowerCase();
    if (s.indexOf(wantLow) < 0) return false;
    // 取最内层那个（外层容器也含同样文字，点外层不一定触发）
    return !items.some(o => o !== e && e.contains(o) && t(o).toLowerCase().indexOf(wantLow) >= 0);
  });
  if (!hit) return '';
  hit.click();
  return t(hit);
}"""


def _switch_store_view(want: str = "local", timeout_s: int = 90, log=print,
                       domain: str = "us", store: str = "") -> bool:
    """把**本店窗口**切到 `want` 视图（KLS：`local` = 半托管那个），切完**复读确认**。

    移植自 `run_temu_auth._choose_view_in_dropdown`（**不 import 那个入口** ——
    它顶层 `from lib import preflight`，在整链里 `lib` 解析成 `scripts/power/lib` ⇒
    ImportError，2026-11-27 实测踩过）。

    ★★ 2026-11-27 真机定稿的两条口径（原实现踩过，别退回）：

      **① 视图是「每个域各一份」，必须按域切、按域复读。** 实测同一次运行里：
        `agentseller-us.temu.com` → plain（`634418220317839`，无订单管理）
        `agentseller.temu.com`    → local（`634418220469472`，有订单管理）
        ⇒ 下游订单/导表用的是 **us** 域，所以默认切 us。原来探针开在 cc 域，
          于是"切了却读不到变化"，误判成切换失败。

      **② 兜底直接改双写**（`cookie.mallid` + `localStorage['agentseller-mall-info-id']`
        + reload，机制见 `pw_switch_store.py`）。点顶栏下拉那条路依赖具体 DOM
        （`[class*=storeName]` 之类），TEMU 一改版就点不中；双写是**绕过 UI 的确定路径**。
        顺序：先试下拉（语义正确、平台支持），不成功再用双写兜底。

    返回 True 仅当复读到目标视图；读不到 / 没切到 / 复读不符 一律 False。
    """
    port = int(os.environ.get("TEMU_CDP_PORT") or 0)
    if not port:
        log("   [视图] 没有钉住端口 → 无法切换")
        return False
    # ★ 2026-11-27 双重保险：单视图店（BHY/BEL）绝不允许跑切店，防误写 KLS mallid
    if str(store or "").strip().upper() not in MULTI_VIEW_STORES:
        log("   [视图] %s 不是多视图店 → 拒绝切换（防止误写 KLS mallid）" % (store or "?"))
        return False
    want_low = want.lower()
    try:
        import cdp_transport  # noqa: PLC0415
    except Exception as _e:  # noqa: BLE001
        log("   [视图] 拿不到 cdp_transport（%s）" % str(_e)[:80])
        return False
    host = "agentseller-us.temu.com" if domain == "us" else "agentseller.temu.com"
    tid = ""
    try:
        tid = cdp_transport.create_target(port, "https://%s/goods/list" % host,
                                          background=True)
    except Exception as _e:  # noqa: BLE001
        log("   [视图] 开切店页失败（%s）" % str(_e)[:80])
        return False
    if not tid:
        return False
    try:
        t0 = time.time()
        pg = None
        while time.time() - t0 < 30:
            time.sleep(2)
            hit = [t for t in cdp_transport.list_pages(port)
                   if (t.get("targetId") or t.get("id")) == tid]
            if hit:
                pg = cdp_transport.CdpPage(port, hit[0])
                break
        if pg is None:
            log("   [视图] 切店页没等到 → 放弃")
            return False
        # ---- 路线 A：点顶栏店铺下拉里的目标视图
        opened = False
        for sel in ("[class*=storeName]", "[class*=store-name]", "[class*=mallName]",
                    "[class*=shopName]"):
            try:
                loc = pg.locator(sel)
                if loc.count():
                    loc.first.click(timeout=4000)
                    pg.wait_for_timeout(1500)
                    opened = True
                    break
            except Exception:  # noqa: BLE001
                continue
        got = ""
        if opened:
            try:
                got = pg.evaluate(JS_PICK_VIEW, want_low) or ""
            except Exception:  # noqa: BLE001
                got = ""
        if got:
            log("   [视图] 下拉里已点「%s」" % got)
        else:
            # ---- 路线 B：双写兜底（cookie + localStorage + reload）
            _is_multi = str(store or "").strip().upper() in MULTI_VIEW_STORES
            mallid = KLS_VIEW_MALLID.get(want_low, "") if _is_multi else ""
            if not mallid:
                log("   [视图] 下拉点不中，且 `%s` 没有对应 mallid → 放弃" % want)
                return False
            log("   [视图] 下拉点不中 → 改走双写（mallid=%s）" % mallid)
            js = r"""(() => {
              try { localStorage.setItem('agentseller-mall-info-id', '%s'); } catch (e) {}
              document.cookie = 'mallid=%s; path=/; domain=.temu.com';
              document.cookie = 'mallid=%s; path=/';
              location.reload();
              return 1;
            })()""" % (mallid, mallid, mallid)
            try:
                pg.evaluate(js)
            except Exception:  # noqa: BLE001
                pass        # reload 会打断求值，属预期
        pg.wait_for_timeout(3000)
    except Exception as _e:  # noqa: BLE001
        log("   [视图] 切换异常（%s）" % str(_e)[:100])
    finally:
        try:
            cdp_transport.close_target(port, tid)
        except Exception:  # noqa: BLE001
            pass
    # ---- 复读确认：**只点了不算**，必须读回来是目标视图（按同一个域读）
    t0 = time.time()
    banner = ""
    while time.time() - t0 < timeout_s:
        time.sleep(4)
        banner = _probe_store_view(timeout_s=20, domain=domain)
        if banner and want_low in banner.lower():
            log("   [视图] 复读确认 → %s ✓" % banner)
            return True
    log("   [视图] 复读 %ds 仍未到含「%s」的视图（最后读到=%s）"
        % (timeout_s, want, banner or "读不到"))
    return False



def _probe_store_view(timeout_s: int = 30, domain: str = "us") -> str:
    """开一张**自己的**后台页读顶栏店铺视图名，读完立刻关。返回视图文字（读不到 = ""）。

    ★ 2026-11-27 关键修正（两处，都是真机实测出来的）：

      **① 必须按域分开读。** TEMU 的店铺视图是**每个域各自一份**的：
        ```
        agentseller-us.temu.com  → mallid=634418220317839（plain，无订单管理）
        agentseller.temu.com     → mallid=634418220469472（local，有订单管理）
        ```
        实测同一次运行里两个域**可以一个是 plain 一个是 local**。原来探针页写死开在
        `agentseller.temu.com`（cc 域）⇒ 读到的永远是 cc 的视图，拿它去判 us 域
        （订单/导表真正用的那个）就是**错的判据**。现在 `domain` 参数化。

      **② 探针页的视图来自它自己那份 localStorage**，不跟 cookie 走。
        `pw_switch_store` 切的是「cookie + 该页 localStorage」，而**新开的页**只会
        按 cookie/接口重新初始化 ⇒ 只看探针页会得出"切了没生效"的错觉。
        所以切换后的复读，要读**同一个域**，并且要容忍重载延迟（`timeout_s`）。

    为什么用商品列表页：`/goods/list` 会渲染顶栏店铺视图，且不像订单页那样在视图
    不对时被弹回首页。为什么要自己开：用户的页面一律不碰（同 `temu-login-auth` 约定）。
    端口用整链开头钉住的 `TEMU_CDP_PORT`。
    """
    port = int(os.environ.get("TEMU_CDP_PORT") or 0)
    if not port:
        return ""
    try:
        import cdp_transport  # noqa: PLC0415
        import auth_temu_driver as _ATD  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return ""
    host = "agentseller-us.temu.com" if domain == "us" else "agentseller.temu.com"
    tid = ""
    try:
        tid = cdp_transport.create_target(port, "https://%s/goods/list" % host,
                                          background=True)
    except Exception:  # noqa: BLE001
        return ""
    if not tid:
        return ""
    banner = ""
    try:
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            time.sleep(2)
            hit = [t for t in cdp_transport.list_pages(port)
                   if (t.get("targetId") or t.get("id")) == tid]
            if not hit:
                continue
            try:
                banner = _ATD.read_store_banner(cdp_transport.CdpPage(port, hit[0]))
            except Exception:  # noqa: BLE001
                banner = ""
            if banner:
                break
    finally:
        try:
            cdp_transport.close_target(port, tid)
        except Exception:  # noqa: BLE001
            pass
    return banner



def step_refresh_stock(ctx: dict, log=print) -> dict:
    """**拉最新库存 → 更新「库存跟踪」面板**（只读抓取，不碰浏览器写操作）。

    用户 2026-11-06 口径：
      · 原话1：「在发货前加一个步骤：抓取恒信领星和帕沃尔的最新库存」
      · 原话2（追问）：「发货的第一步，更新系统的跟踪库存」
    为什么必须在拆仓之前：拆仓全靠 `pw-stock.json` / `linxing-stock.json` 判
    「哪个仓有货、能分几件」；用隔夜快照就会**按旧数拆仓** ⇒
    明明有货被判缺货，或按已卖掉的库存超卖。

    ★★ 2026-12-02 用户令：「发货总链中更新库存面板**改用 temu-stock-track-panel 这个 skill**」。
      以前这里是**自己拼三条命令**（fetch_pw_stock → fetch_linxing_stock → fetch_stock_track）
      再单独调 `_publish_panel` 发布 —— 等于把 skill 的编排抄了一份，两边必然漂：
      skill 一直在演进（`--skip-pw` / `--skip-linxing` / `--ledger-daily` / 发布前体检
      「发布锁 + 可用内存 <1.2GB 就崩」），而这里的副本不知道这些。
      ⇒ 抓数只调一个入口 `scripts/goods/run_stock_track_panel.py`（skill 的一条命令）。

    ★ 为什么**必须带 `--no-publish`**（2026-12-02 与用户逐条核对过，别顺手去掉）：
      skill 自带的发布是 `publish_admin.py --build --production`，**没有「当天只发一次」**；
      而本链五店并发（各一个子进程），每个店的 `refresh_stock` 都会进这一步
      ⇒ 五个 `pnpm build + wrangler deploy` 互相覆盖，线上那版成了「最后提交的那个」，
      `generatedAt` 抖动，还白等几分钟。
      `_publish_panel` 里才有：① 当天戳 `out/<日期>/panel_publish.json`（发过就 skip）；
      ② 跨进程 `PANEL-PUB` 锁（`PANEL_LOCK_WAIT` 默认 600s），保证只有一家真发。
      ⇒ 抓数归 skill，**发布归 `_publish_panel`**。两者是分工，不是重复。

    ★ 另一个事实（2026-12-02 查明）：面板本来就有**专属定时任务**在保底发布
      （`AutomationPanel-Refresh` 每天 07:55 / 13:05 / 19:05 直调 `panel_refresh.py`），
      所以本链的发布价值是「让拆仓前这批数据**立刻**可见」，不是「保证上线」。
    """
    skip_pw = str(os.environ.get("TEMU_SKIP_PW_STOCK", "")).strip().lower() in ("1", "true", "yes")
    strict = str(os.environ.get("TEMU_STRICT_STOCK", "")).strip().lower() in ("1", "true", "yes")
    panel = os.path.join(_WS, "scripts", "goods", "run_stock_track_panel.py")
    if not os.path.exists(panel):
        raise RuntimeError("找不到库存面板入口（temu-stock-track-panel skill）：%s" % panel)

    out: dict = {}
    if skip_pw:
        log("   · 帕沃尔库存：按 TEMU_SKIP_PW_STOCK=1 **跳过**（沿用上一份快照）")

    def _run_panel(skip: bool) -> tuple:
        args = [panel, "--no-publish"]          # ★ 发布交给 _publish_panel，见上面注释
        if skip:
            args.append("--skip-pw")
        # skill 内部已逐步回显；给足超时（帕沃尔分页 + 领星 340 行 + 聚合）
        return _run_py(args, log=log, timeout=3600)

    rc, tail = _run_panel(skip_pw)
    if rc != 0:
        # 帕沃尔源失败时降级再跑一次（只刷领星），与 2026-12-02「帕沃尔挂只更新领星」口径一致
        pw_failed = (not strict) and (not skip_pw) and bool(
            re.search(r"pw-stock|帕沃尔|powerwarehouse", tail or "", re.I))
        if pw_failed:
            log("   ⚠ 帕沃尔库存抓取失败（面板 rc=%s）→ **降级重跑**：只更新领星库存，"
                "拆仓沿用上一份帕沃尔快照" % rc)
            out["帕沃尔"] = "FAILED(降级继续)"
            rc, tail = _run_panel(True)
        if rc != 0:
            # 三份数据一份都没落成 ⇒ 拆仓没有输入，属结构性失败（帕沃尔单源失败已被上面吸收）
            raise RuntimeError("库存面板刷新失败（rc=%s）：%s" % (rc, (tail or "")[-400:]))
        out.setdefault("帕沃尔", "skipped(降级)")
    else:
        out["帕沃尔"] = "ok" if not skip_pw else "skipped(TEMU_SKIP_PW_STOCK=1)"

    # 从 skill 输出里摘几行关键结果留痕（它每步都打 rc 和行数）
    for ln in [x for x in (tail or "").strip().splitlines() if x.strip()][-6:]:
        log("   " + ln[:170])
    out["面板数据"] = "三份 json 已刷新（run_stock_track_panel --no-publish）"
    # ④ 面板上线：数据落盘之后再做；是否真发由 _publish_panel 判断（当天戳 + PANEL-PUB 锁）
    out["面板发布"] = _publish_panel(ctx.get("store") or "", log)
    return {"stock": out}


def _is_shein_store(store: str) -> bool:
    """★ 2026-11-10 用户令：「export_orders 这一步针对 SHEIN 店铺走 shein 导出订单的脚本去导出订单」。

    判定来源＝`data/ziniao_power_map.json → mapping`（唯一权威）：
      有 `platform` / 平台字段且含 shein / Shein / SHEIN 就算 SHEIN 店；
    也兼容在 `data/temu_buylabel.json → stores.<店>` 里写 `"platform": "shein"`（临时覆盖用）。
    判不出来一律按 TEMU（老路径），**不猜**。
    """
    s = (store or "").strip()
    if not s:
        return False
    p = os.path.join(_HERE, "data", "ziniao_power_map.json")
    for m in (_read_json(p).get("mapping") or []):
        if str(m.get("power_name") or "").upper() != s.upper():
            continue
        # 实键是 `power_platform`（2026-11-10 实测：写成 platform 会永远判成 TEMU）
        plat = " ".join(str(m.get(k) or "") for k in
                        ("power_platform", "platform", "platform_name", "platformName")).lower()
        if "shein" in plat:
            return True
    cfg = _read_json(os.path.join(_HERE, "data", "temu_buylabel.json"))
    st = (cfg.get("stores") or {}).get(s) or {}
    return str(st.get("platform") or "").strip().lower() == "shein"


def _shein_shop_id(store: str) -> str:
    """SHEIN 店的帕沃尔店铺 ID。取 `data/temu_buylabel.json → stores.<店>.pw_shop_id`，
    没有就回落到 `ziniao_power_map.json → power_shop_id`。"""
    cfg = _read_json(os.path.join(_HERE, "data", "temu_buylabel.json"))
    sid = str(((cfg.get("stores") or {}).get(store) or {}).get("pw_shop_id") or "").strip()
    if sid:
        return sid
    for m in (_read_json(os.path.join(_HERE, "data", "ziniao_power_map.json")).get("mapping") or []):
        if str(m.get("power_name") or "").upper() == store.upper():
            return str(m.get("power_shop_id") or "").strip()
    return ""


def _shein_subject(store: str) -> str:
    """店铺 → SHEIN 主体 key（config.shein_openapi.stores 的键）。

    ★ 2026-11-10：密钥按主体分套 —— `TELALEO`=BS 店、`BD`=BD 店。
    权威在 `data/temu_buylabel.json → stores.<店>.shein_subject`，
    其次 `ziniao_power_map.json → shein_subject`；都没有就用店名本身（同名主体）。
    """
    cfg = _read_json(os.path.join(_HERE, "data", "temu_buylabel.json"))
    s = str(((cfg.get("stores") or {}).get(store) or {}).get("shein_subject") or "").strip()
    if s:
        return s
    for m in (_read_json(os.path.join(_HERE, "data", "ziniao_power_map.json")).get("mapping") or []):
        if str(m.get("power_name") or "").upper() == store.upper() and m.get("shein_subject"):
            return str(m["shein_subject"]).strip()
    return store


#: 出口 IP 未被 SHEIN 开放平台加白时，是否允许**自动加白**（`shein_whitelist.py add`）。
#: 2026-11-15 用户令：「解决经常变化 IP 的问题」—— 家宽是动态 IP（拨号后同一 /24 内也会换），
#: 手工维护白名单必然长期掉线；能自动补就自动补。置 `SHEIN_AUTO_WHITELIST=0` 可关掉。
AUTO_WHITELIST_ENV = "SHEIN_AUTO_WHITELIST"


def _auto_whitelist_current_ip(log=print, subject: str = "") -> bool:
    """调 `shein_whitelist.py add --account <主体>` 把**当前出口 IP** 加白（幂等，不加网段）。

    为什么只加单 IP、不加网段：平台硬约束「白名单覆盖 IP 总数 < 300」，一个 /24 就吃掉 256 个名额，
    加哪条网段必须人来定（见 TASK-DOC「出口 IP 经常变怎么治」）。这里只做**自愈**：
    今天的出口 IP 没加白 → 现在就加，别让整条发货链因为一个 IP 停摆。

    ★★ 2026-12-02（用户令「修复 SHEIN 店铺每个店铺对应主体的 IP 白名单问题」）：
      这里原来**不传 `--account`** ⇒ `shein_whitelist.py` 退回默认账号
      （`shein_openapi_portal.account` = TELALEO 那套 442746990@qq.com）。
      而 **IP 白名单是按应用分开的**：BD / BAN / BE 各自挂在不同的开放平台账号下
      （saingo703@126.com / 15112764010@163.com / miaoguangliang414@gmail.com）。
      ⇒ 自愈把 IP 加到了 TELALEO 的白名单里，BD/BAN/BE 照旧 401 openapi00002，
      而日志还写「白名单自愈 ✅ 全部已在白名单」—— **假成功**，比不修更坏。
      实测 2026-12-02：出口 116.4.96.170，TELALEO code=0，BD/BAN/BE 全是
      `IP is not in the whitelist: 116.4.96.170`。
      现在必须由调用方带上本店的主体（`_shein_subject(store)`），按主体加白。
    """
    if str(os.environ.get(AUTO_WHITELIST_ENV, "1")).strip().lower() in ("0", "false", "no"):
        log("   · 自动加白已关（%s=0）" % AUTO_WHITELIST_ENV)
        return False
    script = os.path.join(_SKILLS, "shein-buylabel", "scripts", "shein_whitelist.py")
    if not os.path.exists(script):
        log("   · 找不到 shein_whitelist.py，无法自动加白")
        return False
    subj = str(subject or "").strip()
    args = [script, "add"]
    if subj:
        args += ["--account", subj]
        log("   · 出口 IP 不在白名单 → 登录**主体 %s 的开放平台账号**把当前出口 IP 加白（幂等）…"
            % subj)
    else:
        # 没给主体时**不加**：加错账号是"看着成功、实际白改"，比明确报错更难查
        log("   · 拿不到本店 SHEIN 主体（%s 未配 shein_subject）→ **不加白**："
            "白名单按应用分开，加错账号等于白改。请先在 data/temu_buylabel.json 里补 "
            "stores.%s.shein_subject" % (subject or "?", "?"))
        return False
    rc, tail = _run_py(args, log=log, timeout=480)
    out = tail or ""
    ok = rc == 0 and ("加白成功" in out or "已在白名单" in out)
    if not ok:
        last = out.strip().splitlines()[-1][:180] if out.strip() else "无输出"
        log("   · 主体 %s 自动加白没成（rc=%s）：%s" % (subj or "?", rc, last))
    return ok


def _step_export_shein(ctx: dict, log=print) -> dict:
    """SHEIN 店导表：走 `shein_export_pending.py`（OpenAPI 拉「待处理」订单 → xlsx）。

    与 TEMU 的差别（2026-11-10 实测）：
      · 接口 `POST /open-api/order/order-list`：queryType/startTime/endTime/**page**/pageSize，
        窗口 ≤48h、pageSize ≤30、结果 ≤10000 —— 脚本内部自动切窗翻页；
      · 再调 `/open-api/order/order-detail` 拿商品行（卖家SKU/规格/数量/仓库）；
      · 只用**授权主体**那一套密钥（config.json → shein_openapi.stores），每次请求都有出口 IP 白名单重试。

    ★ 2026-11-15：出口 IP 未加白（`openapi00002`）现在是**三级处置**，不再一遇就整店停链：
      ① 自动调 `shein_whitelist.py add` 把当前出口 IP 加白，然后**原地重试一次**；
      ② 重试仍不过、且该店配了 `shein_web_window` → 退回网页导出（sellerhub 导出不看 IP 白名单）；
      ③ 都没有 → 抛原始报错（别静默，PR 里留了明确修法）。
    """
    store = ctx["store"]
    day = ctx.get("export_date") or latest_data_date()
    subj = _shein_subject(store)
    target = os.path.join(_WS, "每日导出销量", day, "SHEIN",
                          "%s_订单_%s.xlsx" % (store, day))
    days = float((ctx.get("params") or {}).get("days") or 3)
    script = os.path.join(_SKILLS, "shein-buylabel", "scripts", "shein_export_pending.py")
    if not os.path.exists(script):
        raise RuntimeError("找不到 SHEIN 导出脚本：%s" % script)
    log("   导表（SHEIN）：%s，最近 %s 天的「待处理」订单（主体 %s）"
        % (store, days, subj))
    args = [script, "--status", "1", "--days", str(days), "--store", subj, "--out", target]
    rc, tail = _run_py(args, log=log, timeout=1800)
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    for ln in lines[-6:]:
        log("   " + ln[:180])
    if rc != 0 or not os.path.exists(target):
        err_text = tail or ""
        if re.search(r"IP is not in the whitelist|openapi00002", err_text):
            # ★ 2026-12-02：必须带本店主体 —— 白名单按应用分开，加错账号等于白改
            if _auto_whitelist_current_ip(log=log, subject=subj):
                log("   · 加白完成 → 原地重试导表一次")
                rc, tail = _run_py(args, log=log, timeout=1800)
                lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
                for ln in lines[-6:]:
                    log("   " + ln[:180])
            if rc != 0 or not os.path.exists(target):
                win = _shein_web_window(store)
                if win:
                    log("   ⚠ 出口 IP 仍未加白（openapi00002）→ 退回 SHEIN 网页导出（窗口 %s）"
                        % win)
                    out = _step_export_shein_web(ctx, log=log)
                    out["fallback"] = "web(ip-whitelist)"
                    return out
                log("   ⚠ 出口 IP 未加白，且本店没配 `shein_web_window` ⇒ 无法退回网页导出")
        raise RuntimeError("SHEIN 导表失败（rc=%s），期望产物 %s：%s"
                           % (rc, target, (tail or "")[-400:]))
    n = 0
    try:
        from openpyxl import load_workbook  # noqa: PLC0415
        wb = load_workbook(target, read_only=True)
        n = max(0, (wb.active.max_row or 1) - 1)
        wb.close()
    except Exception:  # noqa: BLE001
        n = -1
    if n == 0:
        raise RuntimeError("SHEIN 导出表 0 行（%s），拒绝拿空表拆仓" % target)
    # ★ 2026-11-19 用户令：导出后做「与昨日单号重叠」校验，旧了就重导一次（见 TEMU 那条的注释）。
    fresh = _export_freshness_gate(store, day, target, log=log)
    if fresh.get("verdict") == "stale":
        log("   → 重导一次（旧表已删）")
        rc2, tail2 = _run_py(args, log=log, timeout=1800)
        if rc2 == 0 and os.path.exists(target):
            n = -1
            try:
                from openpyxl import load_workbook  # noqa: PLC0415
                wb = load_workbook(target, read_only=True)
                n = max(0, (wb.active.max_row or 1) - 1)
                wb.close()
            except Exception:  # noqa: BLE001
                pass
            fresh2 = _export_freshness_gate(store, day, target, log=log)
            fresh.update({"verdict": "reimported" if fresh2.get("verdict") != "stale"
                          else "stale-again", "after": fresh2})
            if fresh2.get("verdict") == "stale":
                log("   ⚠ 重导后**仍是旧表**（%s）→ 交人工核对" % fresh2.get("reason"))
        else:
            log("   ⚠ 重导失败（rc=%s）→ 继续用当前这张表，report 会标「数据可疑」" % rc2)
            fresh["verdict"] = "reimport-failed"
    ctx["file"] = target
    log("   导表完成：%s（%s 个商品行）" % (target, n))
    return {"export": target, "rows": n, "date": day, "platform": "shein",
            "freshness": fresh}


def _shein_web_window(store: str) -> str:
    """没开放平台密钥的 SHEIN 店（BEGL / BANGL）→ 用哪个紫鸟窗口做网页导出。

    权威＝`ziniao_power_map.json → mapping.<店>.shein_web_window`（可空：空＝该窗口当前
    登录的正是这家店时才能用，脚本会核对页面上的店铺名）。没有就返回 ""，调用方报错。
    """
    for m in (_read_json(os.path.join(_HERE, "data", "ziniao_power_map.json")).get("mapping") or []):
        if str(m.get("power_name") or "").upper() == store.upper():
            return str(m.get("shein_web_window") or "").strip()
    return ""


def _shein_has_api(store: str) -> bool:
    """该店在 `shein-buylabel/config.json → shein_openapi.stores` 里有没有可用的密钥对。

    有 → 走 OpenAPI（BS=TELALEO / BD=BD）；没有 → 走网页导出（BEGL / BANGL）。
    """
    cfg = os.path.join(_SKILLS, "shein-buylabel", "config.json")
    try:
        seg = (_read_json(cfg).get("shein_openapi") or {})
    except Exception:  # noqa: BLE001
        return False
    subj = _shein_subject(store)
    v = (seg.get("stores") or {}).get(subj) or {}
    return bool(v.get("openKeyId") and v.get("secretKey"))


def _step_export_shein_web(ctx: dict, log=print) -> dict:
    """SHEIN 店但**没有 OpenAPI 密钥**（BEGL / BANGL）→ 走网页导出。

    脚本＝`shein-web-export/scripts/shein_order_export.py`：紫鸟窗口里点 sellerhub
    「导出订单 → 订单商品信息导出 → 确定导出 → 确认 → 下载中心 → 下载」，
    产物是后台全字段 xlsx（54 列，含供货价/佣金/履约费/省市）。
    ★ 2026-11-10 用户口径：「如果出现下载就说明文件已经生成了」⇒ 脚本已改成点【下载】即取文件，
      不再等「文件已生成」文案。

    ⚠ 与 OpenAPI 那条的差别：网页导出**不受 key 约束**，但依赖紫鸟窗口的登录态；
      窗口里当前登录的是哪家店，就导出哪家店的单 —— 脚本会把页面店铺名打出来供核对。
    """
    store = ctx["store"]
    day = ctx.get("export_date") or latest_data_date()
    target = os.path.join(_WS, "每日导出销量", day, "SHEIN",
                          "%s_订单_%s.xlsx" % (store, day))
    script = os.path.join(_SKILLS, "shein-web-export", "scripts", "shein_order_export.py")
    if not os.path.exists(script):
        raise RuntimeError("找不到 SHEIN 网页导出脚本：%s" % script)
    win = _shein_web_window(store)
    if not win:
        raise RuntimeError("%s 没有开放平台密钥，也没配 shein_web_window —— "
                           "在 ziniao_power_map.json 里给该店加 `shein_web_window` 指向已登录的紫鸟窗口"
                           % store)
    log("   导表（SHEIN 网页，无 OpenAPI 密钥）：%s → 紫鸟窗口 %s" % (store, win))
    rc, tail = _run_py([script, "--store-name", win, "--out", target],
                       log=log, timeout=1800)
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    for ln in lines[-8:]:
        log("   " + ln[:200])
    if rc != 0 or not os.path.exists(target):
        raise RuntimeError("SHEIN 网页导出失败（rc=%s），期望产物 %s：%s"
                           % (rc, target, (tail or "")[-400:]))
    n = -1
    for ln in lines:                      # 脚本会打「xlsx 核对：订单 N / 商品行 M / 件数 Q」
        m = re.search(r"订单 (\d+) / 商品行 (\d+)", ln)
        if m:
            n = int(m.group(2))
    if n == 0:
        raise RuntimeError("SHEIN 网页导出表 0 行（%s），拒绝拿空表拆仓" % target)
    fresh = _export_freshness_gate(store, day, target, log=log)
    if fresh.get("verdict") == "stale":
        log("   → 重导一次（旧表已删）")
        rc2, tail2 = _run_py([script, "--store-name", win, "--out", target],
                             log=log, timeout=1800)
        if rc2 == 0 and os.path.exists(target):
            fresh2 = _export_freshness_gate(store, day, target, log=log)
            fresh.update({"verdict": "reimported" if fresh2.get("verdict") != "stale"
                          else "stale-again", "after": fresh2})
        else:
            log("   ⚠ 重导失败（rc=%s）→ 继续用当前这张表，report 会标「数据可疑」" % rc2)
            fresh["verdict"] = "reimport-failed"
    ctx["file"] = target
    log("   导表完成：%s（%s 个商品行）" % (target, n))
    return {"export": target, "rows": n, "date": day, "platform": "shein-web",
            "freshness": fresh}


def step_export_orders(ctx: dict, log=print) -> dict:
    """**导表**：TEMU「订单导出·美国」按 最近 8 天（Start=day-7 / End=day）导出 xlsx。

    ★ 2026-11-07 用户口径：「把导表封装成 skill，然后把发货那步导表换成这个最新的
      导表方式」。以前这步是**人工/外部**先导出再 `--file` 传进来；现在作为 pipeline
      第一步自动跑，`--file` 只是覆盖入口（要补历史日期时手动给）。

    口径（全在 `scripts/power/lib/temu_sales_driver.py`，坑的清单见
    `~/.agents/skills/temu-order-export/SKILL.md`）：
      · 日期区间 Start=当天-7 / End=当天；日历没有「确定」按钮，两次点击即提交
      · 必须排除 `RPR_outOfMonth_123` 溢出格并按面板月锁定，否则会点到邻月的同一数字
      · 「已取消的商品」选「过滤」
      · 导出记录按顶部行时间戳判新记录（列表分页 20 行/页，行数判据必失效）
      · 下载扫紫鸟默认下载目录（CDP 改下载目录不生效）

    产物落 `每日导出销量/<数据日期>/TEMU/<店>_订单_<数据日期>.xlsx`，
    路径写回 `ctx["file"]` 供 `split` 直接用。
    """
    store = ctx["store"]
    # ★ 2026-11-24 用户令：export_orders 换接口版（recentOrderList 自带 SKU 货号）
    #   `TEMU_EXPORT_VIA_API=0` 可回退导出 xlsx。
    via_api = os.environ.get("TEMU_EXPORT_VIA_API", "1") not in ("0", "false", "False")
    # ★ 2026-11-25 修（4 个 SHEIN 店整店停链）：接口版 `recentOrderList` 是 **TEMU 的**接口，
    #   SHEIN 店拿它取数必炸（`order_list_api.A._page_ws(store)` 找不到 TEMU 窗口），
    #   今早 BAN / BS / BD / BE 四店因此 `split` 结构性失败、一单没发。
    #   接口版只对 TEMU 店生效；SHEIN 店照旧走下面的 OpenAPI / 网页导出。
    given = str(ctx.get("file") or "").strip()
    if via_api and not _is_shein_store(store) and not (given and os.path.exists(given)):
        ctx["use_api_orders"] = True
        ctx.pop("file", None)
        log("   [接口版] 跳过导出表，改用 recentOrderList（自带 SKU 货号）")
        return {"mode": "api", "file": ""}

    # ★ 2026-11-09：调用方已经给了表（`--file`）就不该再导一次 —— 否则会用
    #   「缺省日期＝昨天」把今天的表覆盖掉（真机就是这么把今天换成昨天的）。
    if given and os.path.exists(given):
        log("   已给 --file（%s）→ 跳过导表" % os.path.basename(given))
        return {"export": given, "rows": -1, "date": "", "skipped": True}
    # ★ 2026-11-10 用户令：SHEIN 店走 SHEIN 导出脚本，TEMU 店走原来的 TEMU 导表。
    if _is_shein_store(store):
        # SHEIN 店再分两条：有 OpenAPI 密钥（BS/BD）走接口；没有（BEGL/BANGL）走网页导出。
        if _shein_web_window(store) and not _shein_has_api(store):
            log("   店铺平台=Shein（无 OpenAPI 密钥）-> 走 SHEIN 网页导出脚本")
            return _step_export_shein_web(ctx, log=log)
        log("   店铺平台=Shein -> 走 SHEIN OpenAPI 导出脚本")
        return _step_export_shein(ctx, log=log)
    day = ctx.get("export_date") or latest_data_date()
    target = os.path.join(_WS, "每日导出销量", day, "TEMU",
                          "%s_订单_%s.xlsx" % (store, day))
    # ★★ 2026-11-23 用户令（**最终定稿，别再改默认**）：
    #   「A：恢复成订单列表页主流程（orders.html 勾选导出），也就是今早 KLS 能导出 220 行的那条，
    #    并把导出页新函数降为备用」。
    #
    #   默认＝**订单列表页**（`temu_export_by_select.py` 主流程）：
    #      orders.html → 切「待发货」→ 页面就绪哨兵 → 每页 500 → 表头全选 → 导出订单 → 下载。
    #   为什么定它：11-22 实测 KLS 走这条路一次导出 220 行；而导出页那条虽然少几个动作，
    #   却卡在「点了面板确认、React 表单没吃到日期」，点确认导出只报红字「请选择订单日期」。
    #   导出页那条（`export_pending_via_export_page`）**保留为备用**：
    #      设 `TEMU_EXPORT_VIA_EXPORT_PAGE=1` 才启用（排障/对照用），不要反过来。
    use_export_page = os.environ.get("TEMU_EXPORT_VIA_EXPORT_PAGE", "0") in ("1", "true", "True")
    if use_export_page:
        sys.path.insert(0, _HERE)
        import temu_export_by_select as _EB  # noqa: PLC0415
        log("   导表（备用路线·导出页 export-order.html）：%s｜待发货｜最近 7 天" % store)
        rc = _EB.export_pending_via_export_page(store, target, days=7, log=log)
        tail = "export-page rc=%s" % rc
        lines = []
        real = target if os.path.exists(target) else ""
    else:
        log("   导表（订单列表页）：%s，区间 %s ~ %s（Start=当天-7）"
            % (store, (datetime.strptime(day, "%Y-%m-%d").date() - timedelta(days=7)), day))
        rc, tail = _run_py([os.path.join(_HERE, "run_temu_sales.py"),
                            "--store", store, "--date", day],
                           log=log, timeout=1800)
        lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
        for ln in lines[-6:]:
            log("   " + ln[:180])
        # ★ 落盘名由 driver 打小票 `OK saved=<绝对路径>`；以它为准（旧名 <MM.DD><店>.xlsx
        #   与新名并存，不能靠拼路径认定成功）。
        real = ""
        for ln in lines:
            m = re.search(r"OK saved=(\S+\.xlsx)", ln)
            if m:
                real = m.group(1)
    # ★★ 2026-11-09 真机：`--file`（今天的表）被**这一步覆盖成了昨天的表**。
    #   本步"不给 --file 才导表"只在 main 里判了错：pipeline 的其中一条路径
    #   （export_orders 被无条件选中）导致调用方传了 `--file` 也照样导，
    #   而且缺省日期是**昨天** ⇒ split 用的是隔夜旧表。两道闸门都补上。
    if rc != 0 or not real:
        raise RuntimeError("导表失败（rc=%s）：%s" % (rc, (tail or "")[-400:]))
    if os.path.abspath(real) != os.path.abspath(target):
        hint = ""
        # ★ 2026-11-13 真机（BHY + BEL 双双卡在 split「没有 --file」）：
        #   `run_temu_sales.py` 落盘名一直是**旧格式** `<M.D><店>.xlsx`（`11.12BHY.xlsx`），
        #   而这里期望 `<店>_订单_<YYYY-MM-DD>.xlsx` ⇒ 两道闸门同时挂：导出步骤被误判失败、
        #   接着 split 结构性停链，一单没发。旧格式本身**日期是对的**（11.12＝2026-11-12），
        #   只是名字不含年份。所以：名字里的 M.D 能对上数据日 → 认它，并就地改名成标准名。
        base = os.path.basename(real)
        legacy = ""
        try:
            _y, _m, _d = day.split("-")
            legacy = "%d.%d%s.xlsx" % (int(_m), int(_d), store)
        except ValueError:
            legacy = ""
        if legacy and base == legacy:
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if os.path.exists(target):
                    os.remove(target)
                os.replace(real, target)
                log("   导表名是旧格式 %s（日期对得上 %s）→ 已改名 %s"
                    % (base, day, os.path.basename(target)))
                real = target
            except OSError as ex:
                log("   ⚠ 旧格式改名失败（%s），按原路径继续" % str(ex)[:100])
    if os.path.abspath(real) != os.path.abspath(target):
        hint = ""
        if not re.search(r"订单_%s\.xlsx$" % re.escape(day), os.path.basename(real)):
            hint = ("\n  ⚠ 导出表名里没有 %s：平台很可能按**默认区间（前一天）**出单，"
                    "导表步骤没有真正生效 —— 拒绝把旧表当今天用。" % day)
        raise RuntimeError("导出落盘名与标准名不一致：%s（期望 %s）%s%s"
                           % (real, target,
                              "" if hint else "\n  ⚠ 日期对不上（可能导成了别的日期）。",
                              hint))
    if not os.path.exists(real):
        raise RuntimeError("导表小票给了路径但文件不存在：%s" % real)
    # 行数闸门：0 行等于没导到表，别拿空表去拆仓
    n = 0
    try:
        from openpyxl import load_workbook  # noqa: PLC0415
        wb = load_workbook(real, read_only=True)
        ws = wb.active
        n = max(0, (ws.max_row or 1) - 1)
        wb.close()
    except Exception:  # noqa: BLE001
        n = -1
    if n == 0:
        raise RuntimeError("导出表 0 行（%s），拒绝拿空表拆仓" % real)
    # ★ 2026-11-19 用户令：「导出后与昨日单号重叠校验 + 过期就重导」。
    #   真机：BS 当天 04:00 导出 14 单，11:00 现场重导 69 单，两批单号**零重叠**
    #   ⇒ 04:00 拿的是上一轮残留表，整店被误判缺货（恒信仓/帕沃尔仓两张表全空）。
    fresh = _export_freshness_gate(store, day, real, log=log)
    if fresh.get("verdict") == "stale":
        log("   → 重导一次（旧表已删）")
        rc2, tail2 = _run_py([os.path.join(_HERE, "run_temu_sales.py"),
                              "--store", store, "--date", day],
                             log=log, timeout=1800)
        real2 = ""
        for ln in (tail2 or "").splitlines():
            m = re.search(r"OK saved=(\S+\.xlsx)", ln)
            if m:
                real2 = m.group(1)
        if rc2 == 0 and real2 and os.path.exists(real2):
            real = real2
            ctx["file"] = real
            try:
                from openpyxl import load_workbook  # noqa: PLC0415
                wb = load_workbook(real, read_only=True)
                n = max(0, (wb.active.max_row or 1) - 1)
                wb.close()
            except Exception:  # noqa: BLE001
                pass
            fresh2 = _export_freshness_gate(store, day, real, log=log)
            fresh.update({"verdict": "reimported" if fresh2.get("verdict") != "stale"
                          else "stale-again", "after": fresh2})
            if fresh2.get("verdict") == "stale":
                log("   ⚠ 重导后**仍是旧表**（%s）→ 不自动再导，交由 report 标「数据可疑」"
                    % fresh2.get("reason"))
        else:
            log("   ⚠ 重导失败（rc=%s）→ 继续用当前这张表，report 会标「数据可疑」" % rc2)
            fresh["verdict"] = "reimport-failed"
    ctx["file"] = real
    log("   导表完成：%s（%s 行）%s"
        % (real, n, "" if n > 0 else "  ⚠ 行数读取失败，按成功处理前请人工核对"))
    return {"export": real, "rows": n, "date": day, "freshness": fresh}


def latest_data_date() -> str:
    """默认数据日：昨天（PT 口径与 run_temu_sales 一致）。

    不让它自己"猜最新的目录"——那会把隔夜旧表当今天的表（用户 2026-11-07 明确担心过）。
    """
    return time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))


# ---------------------------------------------------------------- 导出表单号新鲜度闸门
#: 订单号列（TEMU 导出是「订单号」，SHEIN 导出也是「订单号」，网页导出同列名）
_ORD_COLUMN = "订单号"


def _order_ids(path: str, cap: int = 5000) -> set:
    """从导出 xlsx 里取**唯一订单号**集合（纯函数 + 只读文件）。

    读不出来就返回空集合（调用方据此判「无法核对」，不许当成"表里没单"）。
    """
    try:
        from openpyxl import load_workbook  # noqa: PLC0415
        wb = load_workbook(path, read_only=True)
        ws = wb.active
        rows = ws.iter_rows(values_only=True)
        head = [str(x or "").strip() for x in (next(rows) or [])]
        if _ORD_COLUMN not in head:
            # 有的导出首列就叫「订单号」但表头行不在第 1 行 —— 在前 5 行里找
            found = False
            for _ in range(5):
                try:
                    head = [str(x or "").strip() for x in (next(rows) or [])]
                except StopIteration:
                    break
                if _ORD_COLUMN in head:
                    found = True
                    break
            if not found:
                wb.close()
                return set()
        idx = head.index(_ORD_COLUMN)
        out = set()
        for r in rows:
            if not r or idx >= len(r):
                continue
            v = str(r[idx] or "").strip()
            if v:
                out.add(v)
            if len(out) >= cap:
                break
        wb.close()
        return out
    except Exception:  # noqa: BLE001
        return set()


def _export_kind(store: str) -> str:
    """该店导出表的历史目录名：SHEIN 店在 `SHEIN/`，TEMU 店在 `TEMU/`。"""
    return "SHEIN" if _is_shein_store(store) else "TEMU"


def _yesterday_order_ids(store: str, day: str) -> set:
    """取「昨天的昨天」那份导出表的订单号集合（不存在/读不出 → 空集合）。"""
    try:
        y = (datetime.strptime(day, "%Y-%m-%d").date() - timedelta(days=1)).isoformat()
    except ValueError:
        return set()
    p = os.path.join(_WS, "每日导出销量", y, _export_kind(store),
                     "%s_订单_%s.xlsx" % (store, y))
    return _order_ids(p) if os.path.exists(p) else set()


def stale_export_reason(cur: set, prev: set, min_overlap: float = 0.5,
                        min_sample: int = 5) -> str:
    """**纯函数**：这批导出是不是「上一次的残留」→ 返回原因字符串；新鲜则返回 ""。

    2026-11-19 真机（BS 整店误判缺货）：04:00 导出的 14 单，与当天 11:00 现场重导的
    69 单**一个都不重叠**（重叠 0/11）。原因就是导出拿到的是上一轮的旧清单。
    判据（两条都要命中才算旧，避免把"小批量店真没单"误伤）：
      ① 本批单号数 ≥ `min_sample`；
      ② 与昨天那份的重叠率 ≥ `min_overlap`（默认 50%）。
    —— 待处理订单**在昨天已经存在、今天还一模一样**，只能是没刷新的旧快照。
    """
    if not cur or not prev:
        return ""
    if len(cur) < min_sample:
        return ""
    ov = len(cur & prev) / float(len(cur))
    if ov >= min_overlap:
        return ("与 %s 的订单号重叠 %.0f%%（%d/%d）—— 疑似拿的是上一轮的残留表"
                % ("昨天", ov * 100, len(cur & prev), len(cur)))
    return ""


def _export_freshness_gate(store: str, day: str, path: str, log=print) -> dict:
    """导出后校验：与「昨天那份」比订单号重叠；旧了就重导一次（一次为限）。

    返回 `{"verdict": "fresh|stale|reimported|unknown", "overlap_pct": n, "reason": str}`。
    ★ 只重导一次：重导还是旧的就**如实报**，绝不无限重试（导出有副作用：占下载目录、
      还会和别的店抢窗口）。
    """
    cur = _order_ids(path)
    prev = _yesterday_order_ids(store, day)
    reason = stale_export_reason(cur, prev)
    info = {"orders": len(cur), "prev_orders": len(prev), "overlap_pct": 0.0,
            "verdict": "unknown" if not cur else "fresh", "reason": reason}
    if cur and prev:
        info["overlap_pct"] = round(100.0 * len(cur & prev) / len(cur), 1)
    if not reason:
        if cur:
            log("   新鲜度校验：✅ 本批 %d 单，与昨天重叠 %.0f%%（正常）"
                % (len(cur), info["overlap_pct"]))
        else:
            log("   新鲜度校验：⚠ 读不出订单号列，本次跳过校验（不代表表是新的）")
        return info

    log("   新鲜度校验：⚠ %s → 重导一次" % reason)
    info["verdict"] = "stale"
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError as ex:
        log("   ⚠ 删旧表失败（%s）→ 仍然重导，导完覆盖" % str(ex)[:80])
    return info


#: ★ 2026-11-10 用户令：「split 之后加 SHEIN 店铺的买面单」
#:   只对 SHEIN 店（BS/BD）生效；TEMU 店即使被叫到也直接跳过、不报错。
def step_label_shein(ctx: dict, log=print) -> dict:
    """SHEIN 店按拆仓结果买面单：`shein-buylabel/scripts/shein_buy_label_split.py`。

    仓口径（用户 2026-11-10 贴图定稿，写死在那个脚本的 `WH_RULES`）：
      BS：恒信→`恒信加州3` / 帕沃尔加州3→`Warehouse 加州3+` / kansas→`Warehouse kansas`
      BD：恒信、帕沃尔加州3→`Warehouse 加州3` / kansas→`Kansas`
    重量：BD 默认 1.1 磅（≈499g）；BS 按件数 × 1000g。缺货单**不买**。
    """
    store = ctx["store"]
    if not _is_shein_store(store):
        log("   非 SHEIN 店，跳过（本步只给 SHEIN 店铺买面单）")
        return {"label_shein": "skipped"}
    split_json = ctx.get("split_json") or ""
    if not os.path.exists(split_json):
        raise RuntimeError("没有拆仓结果 %s —— 本步必须在 split 之后" % split_json)
    script = os.path.join(_SKILLS, "shein-buylabel", "scripts", "shein_buy_label_split.py")
    if not os.path.exists(script):
        raise RuntimeError("找不到 SHEIN 买面单脚本：%s" % script)
    p = ctx.get("params") or {}
    rep = os.path.join(ctx["out_dir"], "shein_label_%s.json" % store)
    args = [script, "--store", store, "--split", split_json, "--out", rep]
    if p.get("weight_g"):
        args += ["--weight-g", str(int(p["weight_g"]))]
    if ctx.get("confirm"):
        args += ["--apply"]
    rc, tail = _run_py(args, log=log, timeout=3600)
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    for ln in lines[-10:]:
        log("   " + ln[:200])
    # ★ 2026-11-15：出口 IP 在导表之后又漂了（家宽拨号/双 WAN 轮换）同样会打在这步上。
    #   买面单被 `openapi00002` 打回的请求是**网关层未受理**，补白后重跑不会重复下单。
    if rc != 0 and re.search(r"IP is not in the whitelist|openapi00002", tail or ""):
        # ★ 2026-12-02：同上，必须按本店主体加白
        if _auto_whitelist_current_ip(log=log, subject=_shein_subject(store)):
            log("   · 加白完成 → 原地重试买面单一次")
            rc, tail = _run_py(args, log=log, timeout=3600)
            lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
            for ln in lines[-10:]:
                log("   " + ln[:200])
    d = _read_json(rep)
    n = (d.get("counts") or {})
    if rc != 0:
        # 软失败：买面单没买成不影响后面的仓库动作，report 会把没号单收进失败 sheet
        raise RuntimeError("SHEIN 买面单有失败（rc=%s）：%s" % (rc, (tail or "")[-300:]))
    return {"label_shein": n or {}, "report": rep}


def step_label_shein_verify(ctx: dict, log=print) -> dict:
    """SHEIN 买完面单**立刻复核运单号**，缺号的当场换物流重下（写，会花钱）。

    ★ 2026-11-18 用户令（附 sellerhub 发货面单页截图）：
      「在 shein 买完面单后，必须去发货面单接口检查是否全部订单出运单号？
        如果没有 —— 重新在线下单 → 图二**依次从第二个物流**选择重新确认下单」
      `gsp/place-express-order` 返回 `code=0` 只代表**平台受理**，承运商事后拒单时
      页面显示「下单失败」，OpenAPI 只表现为 `packageWaybillList[].waybillNo` 一直为空。
      以前整链买完就往下走，这种单要人肉去页面找（当天 BS 就有 1 单 SwiftX 被拒）。
      ⇒ 本步调 skill 的 ③w：同渠道同批对照判「拒单」（同行都出号、本单独无号），
        命中就把失败单**只重下这一单**、并 `--exclude-channels` 掉它刚用过的那个渠道，
        候选自然从排序第 2 个物流开始。

    退出码：0 = 全部出号；42 = 仍有拒单/疑似（软失败，留给 report/人工）。
    """
    store = ctx["store"]
    if not _is_shein_store(store):
        return {"label_shein_verify": "skipped"}
    rep = os.path.join(ctx["out_dir"], "shein_label_%s.json" % store)
    if not os.path.exists(rep):
        log("   没有买面单报告（%s）→ 跳过复核" % os.path.basename(rep))
        return {"label_shein_verify": "no-report"}
    script = os.path.join(_SKILLS, "shein-buylabel", "scripts", "shein_post_verify.py")
    if not os.path.exists(script):
        raise RuntimeError("找不到 SHEIN 复核脚本：%s" % script)
    subj = _shein_subject(store)
    shop = _shein_shop_id(store) or ""
    p = ctx.get("params") or {}
    args = [script, "--store", subj, "--report", rep,
            "--retry-split", ctx["split_json"], "--retry-store", store,
            "--wait-min", str(p.get("wait_min") or 5),
            "--rounds", str(p.get("rounds") or 2)]
    if shop:
        args += ["--shop-id", shop]
    if ctx.get("confirm"):
        args += ["--apply"]
    rc, tail = _run_py(args, log=log, timeout=3600)
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    for ln in lines[-12:]:
        log("   " + ln[:200])
    if rc not in (0, 42):
        raise RuntimeError("SHEIN 面单复核失败（rc=%s）：%s" % (rc, (tail or "")[-300:]))
    summary = ""
    for ln in reversed(lines):
        if "复核结果" in ln:
            summary = ln.strip()
            break
    if rc == 42:
        raise RuntimeError("SHEIN 面单复核：仍有单没出运单号（%s）——已按第 2 个物流重下，"
                           "下一轮会再核" % (summary or "见日志"))
    return {"label_shein_verify": summary or "ok"}


def step_split(ctx: dict, log=print) -> dict:
    # ★ 2026-11-24：接口模式（export_orders 已置 use_api_orders）→ 直接 --from-api
    if ctx.get("use_api_orders"):
        split = _split_file(ctx["store"], "", ctx["split_json"], log,
                            prefer=ctx.get("prefer") or "HX",
                            from_api=ctx["store"])
        files = _write_group_txt(split, ctx["out_dir"])
        ctx["files"] = files
        miss = len(((split.get("groups") or {}).get("MISS") or []))
        pre = len(((split.get("groups") or {}).get("PRESALE") or []))
        log("   [接口版] 拆仓：恒信 %s / 帕沃尔 %s / 缺货 %s / 预售 %s"
            % (*[((split.get("counts") or {}).get(k)) for k in ("HX", "PW", "MISS", "PRESALE")],))
        _update_presale15_ledger(ctx, log)
        return {"split": split.get("counts"), "files": files,
                "miss": miss, "presale": pre, "via_api": True}

    if not (ctx.get("file") or "").strip():
        if os.path.exists(ctx["split_json"]):
            log("   没给 --file → 复用已有拆分结果 %s" % ctx["split_json"])
            files = _write_group_txt(_read_json(ctx["split_json"]), ctx["out_dir"])
            ctx["files"] = files
            d = _read_json(ctx["split_json"])
            return {"split": d.get("counts"), "files": files, "reused": True}
        raise RuntimeError("没给 --file，磁盘上也没有拆分结果 %s —— 先跑 export_orders 或给 --file"
                           % ctx["split_json"])
    split = _split_file(ctx["store"], ctx["file"], ctx["split_json"], log,
                        prefer=ctx.get("prefer") or "HX")
    files = _write_group_txt(split, ctx["out_dir"])
    # ★ 2026-11-08 修 BUG：这里原来只 return 不回写 ctx["files"]（只有 reuse 分支回写），
    #   于是下游 label_pw / label_hx / hwc_order / pw_track / hx_ship 全都读到空清单 ⇒
    #   每一步 0.0s「成功但什么都没做」，整链最后只有 report 出了缺货/失败表。
    ctx["files"] = files
    miss = len(((split.get("groups") or {}).get("MISS") or []))
    pre = len(((split.get("groups") or {}).get("PRESALE") or []))
    if miss:
        log("   ⚠ 缺货 %d 单 → 已单独记账，需人工（可跑 gen_pw_manual_xlsx.py 出表）" % miss)
    if pre:
        log("   ★ 预售 %d 单（D 组，清单 presale.txt）→ 等补货，不进缺货、不发" % pre)
    _update_presale15_ledger(ctx, log)
    return {"split": split.get("counts"), "files": files, "miss": miss, "presale": pre}


def _update_presale15_ledger(ctx: dict, log=print) -> None:
    """把本批「15 天预售」单累加进桌面台账（BHY/BEL 分 sheet，按 单号+SKU 去重）。

    ★ 用户 2026-11-24：拆仓分出的 15 天预售单要落到桌面一张表，每天累加并去重。
    """
    if ctx["store"] not in ("BHY", "BEL"):
        return
    try:
        import presale15_ledger as _PL  # noqa: PLC0415
        path = _PL.target_path()
        old = _PL.load_existing(path)
        new = _PL.collect()
        merged = {s: dict(old[s]) for s in _PL.STORES}
        added = 0
        for s in _PL.STORES:
            for k, v in new[s].items():
                if k not in merged[s]:
                    merged[s][k] = v
                    added += 1
        _PL.write(merged, path)
        log("   [15天预售台账] 新增 %d 条 → %s" % (added, path))
    except Exception as ex:  # noqa: BLE001
        log("   [15天预售台账] 跳过（%s）" % str(ex)[:100])


def step_split_dedupe(ctx: dict, log=print) -> dict:
    """**拆仓结果按订单去重**（只碰我们自己的产物：split.json + 三份 txt）。

    ★ 2026-11-12 用户令：「这一步加一步拆分完后，把恒信仓、帕沃尔仓、缺货三个 sheet
      去重，不能一个订单重复出现多个 sheet」。
    一单只有一张面单、一次发货 ⇒ 同一单出现在两个组＝两个仓各买一张面单＝**重复发货**
    （report 出的 `<店> 恒信仓` / `<店> 帕沃尔仓` / `<店> 缺货` 三个 sheet 直接来自这三个组）。
    `allocate()` 已改成整单定档（正常不会冲突），本步是**闸门**：
    复用旧 split.json、或以后谁改回按行分，都在这里收敛（缺货 > 恒信 > 帕沃尔），
    冲突条数写进 run.json，收敛后重写 txt 供下游步骤直接使用。
    """
    path = ctx["split_json"]
    split = _read_json(path)
    if not split or not (split.get("groups") or {}):
        raise RuntimeError("没有拆分结果 %s —— 先去跑 split" % path)
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    import bel_split_by_stock as _bs  # noqa: PLC0415  同目录纯函数模块
    before = dict(split.get("counts") or {})
    groups, conflicts = _bs.dedupe_groups(split.get("groups") or {})
    counts = {k: len(v) for k, v in groups.items()}
    if conflicts:
        log("   ⚠ 有 %d 条同一订单落在多个组，已按「预售>缺货>恒信>帕沃尔」收敛："
            % len(conflicts))
        for c in conflicts[:12]:
            log("      %s 保留 %s，从 %s 删掉（sku=%s）"
                % (c["ord"], c["kept"], c["dropped"], c["sku"]))
    split["groups"] = groups
    split["counts"] = counts
    split["dedupe_conflicts"] = conflicts
    with open(path, "w", encoding="utf-8") as f:
        json.dump(split, f, ensure_ascii=False, indent=1)
    files = _write_group_txt(split, ctx["out_dir"])
    ctx["files"] = files
    log("   去重后：恒信 %d 行 / 帕沃尔 %d 行 / 缺货 %d 行 / 预售 %d 行（冲突 %d）"
        % (counts.get("HX"), counts.get("PW"), counts.get("MISS"),
           counts.get("PRESALE"), len(conflicts)))
    return {"dedupe": counts, "before": before, "conflicts": len(conflicts),
            "files": files}


def map_warehouse(store: str, wh: str, cfg: dict) -> str:
    """把拆仓得到的仓名映射成该店 **TEMU 下拉里的真值**（纯函数）。

    ★ 2026-11-08 用户令（现行权威，记死）：
        BEL 下拉三种 = `加州3仓` / `kansas` / `恒信加州3仓`（恒信那个**带「仓」字**）
        BHY 下拉三种 = `加州三仓`（中文三） / `kansas` / `恒信加州3`（恒信那个**不带「仓」字**）
        两个店写死任意一套，另一个店必报 `no-option`。
        映射表在 `data/temu_buylabel.json → stores.<店>.warehouse_map`
        （只影响「填页面下拉」，不改库存源、不改拆仓口径）。
    """
    st = ((cfg.get("stores") or {}).get(store) or {})
    mp = st.get("warehouse_map") or {}
    return str(mp.get(wh) or wh)


def allowed_warehouses(store: str, cfg: dict) -> list:
    """该店买面单**允许的仓库名**（TEMU 下拉真值）。空列表 = 未登记 ⇒ 不校验。"""
    st = ((cfg.get("stores") or {}).get(store) or {})
    return [str(x) for x in (st.get("warehouses") or [])]


def assert_warehouse(store: str, wh_ui: str, cfg: dict, tag: str = "") -> None:
    """★ 2026-11-08 新增闸门：仓名不在该店允许清单 ⇒ **开浏览器之前**就报错。

    真机上仓名写错要等批量页开起来、填到「发货仓库」那步才抛 `no-option:<仓名>`，
    那时已勾了子订单、页面也开了，排查成本高。本地先比对 `stores.<店>.warehouses`，
    错误信息直接给「本店允许哪些」，不必再爬日志。
    """
    allow = allowed_warehouses(store, cfg)
    if not allow:
        return
    if wh_ui not in allow:
        raise RuntimeError(
            "[%s] 仓库名 %r 不在 %s 买面单允许清单 %s 内 —— 拒绝开浏览器。\n"
            "  权威：data/temu_buylabel.json → stores.%s.warehouses / warehouse_map"
            % (tag or "label", wh_ui, store, allow, store))


def _place_one_timeout(store: str, goods: list, dims: dict, warehouse: str,
                       apply: bool, log=print, timeout_s: float = 120.0) -> dict:
    """给 `label_place.place_one` 套一层**单笔硬超时**。

    ★★ 2026-11-27 实测事故（就是它让 KLS 整链卡死的）：
      `label_pw` 跑到加州3仓段第 54 单后，日志 **8 分钟没有一行输出**，
      进程 CPU 只用了 5 秒（纯阻塞在网络等待），最后只能人工 kill。
      原因：`place_one` 内部是多段 HTTP（查渠道 → 算价 → 查揽收时段 → 提交），
      任何一段的 socket 无响应且没设读超时，就会**无限等下去**。
      一条链 89 单，卡一单就毁掉整批。

    做法：丢到守护线程里跑，主线程 `join(timeout_s)`。
      · 按时返回 → 原样返回结果；
      · 超时     → 返回 `{ok: False, why: "单笔超时 >Ns"}`，**让循环继续下一单**。
    ⚠ 超时后那个工作线程仍在后台等（Python 没法强杀线程），但它不再阻塞主流程；
      而且 `place_one` 对已下单的单会回「发货订单重复」，所以重复调用是安全的。

    `TEMU_LABEL_ONE_TIMEOUT`（秒）可调，默认 120。
    """
    import threading  # noqa: PLC0415

    try:
        timeout_s = float(os.environ.get("TEMU_LABEL_ONE_TIMEOUT") or timeout_s)
    except ValueError:
        pass

    box: dict = {}

    def _worker():
        try:
            import label_place as _LP  # noqa: PLC0415
            box["r"] = _LP.place_one(store, goods, dims, warehouse,
                                     apply=apply, log=log) or {}
        except Exception as ex:  # noqa: BLE001
            box["r"] = {"ok": False, "why": "异常：%s" % str(ex)[:160]}

    th = threading.Thread(target=_worker, daemon=True,
                          name="place_one@%s" % (goods[0].get("parent_order_sn", "?")
                                                 if goods else "?"))
    th.start()
    th.join(timeout_s)
    if th.is_alive():
        po = goods[0].get("parent_order_sn", "?") if goods else "?"
        log("   ⏱ %s 单笔超时 >%ds → 跳过，继续下一单（后台线程仍在等）"
            % (po, int(timeout_s)))
        return {"ok": False, "why": "单笔超时 >%ds" % int(timeout_s),
                "timeout": True}
    return box.get("r") or {"ok": False, "why": "无返回"}


def _label_batch(ctx: dict, ords: list, warehouse: str, carriers: str,
                 tag: str, log=print) -> dict:
    """一批单买面单。**默认走 TEMU 接口版**，点击版保留为兜底。

    ★ 2026-11-23 用户令（抓包实测后改口径）：「temu 买面单，你可以自己去探测到接口吗」
      → 已抓通全链（`temu_buylabel_api.py`）：
         batch_check_request → query_shipping_provider_optional →
         calculate_channel_total_estimated_amount → query_avail_reserve_period → batch_send
      接口版现状：**查仓/查价/拼 body 已 100% 对齐真机**（48 字段逐一比对一致），
      但 `batch_send` 的完整提交还没在自动化里真跑过 ⇒ 先**默认 dry-run**
      （只打印将要提交的渠道/金额/揽收日），确认结构无误后再 `--apply`。

    开关（环境变量）：
      `TEMU_LABEL_VIA_API=1`  → 先试接口版；失败/不一致时回落点击版
      `TEMU_LABEL_API_APPLY=1`→ 接口版真下单（默认只 dry-run）
      不给 `TEMU_LABEL_VIA_API` → 仍走原来的点击版（行为不变，防回归）
    """
    # ★ 2026-11-25：SHEIN 店不买 TEMU 面单（走 label_shein 的 SHEIN API）
    if str(ctx.get("store") or "").upper() in SHEIN_STORES:
        log("   [跳过] %s 是 SHEIN 店，面单走 SHEIN API（label_shein），不走 TEMU"
            % ctx.get("store"))
        return {"tag": tag, "orders": len(ords), "warehouse": warehouse,
                "mode": "skip-shein"}

    # ★★ 2026-12-16 用户令（固化发货总链）：
    #   「7天-15天-缺货-都不买面单，不发货」
    #   拆仓已把这些单挡在发货组外（HX/PW）——这里是**第二道兜底**：
    #   万一有人传进来（旧 split / 手工指定 / 未来谁改回拆仓），买面单前按 SKU
    #   再核一遍：命中 7天预售 或 15天预售 的单直接剔除，不买东西。
    ords = list(ords or [])
    try:
        import bel_split_by_stock as _BS  # noqa: PLC0415
        _sp = ctx.get("split_json") or ""
        if not _sp:
            _sp = os.path.join(ctx.get("out_dir") or "", "split.json")
        _all = {}
        if _sp and os.path.exists(_sp):
            _sd = _read_json(_sp) or {}
            for _g in ("HX", "PW", "PRESALE", "PRESALE15", "MISS"):
                for _r in (_sd.get("groups") or {}).get(_g) or []:
                    _po = str(_r.get("ord") or "")
                    if _po:
                        _all.setdefault(_po, set()).add(str(_r.get("sku") or ""))
        _kept, _dropped = [], []
        for _po in ords:
            _skus = _all.get(str(_po)) or set()
            if any(_BS.is_presale(s, ctx.get("store") or "")
                   or _BS.is_presale15(s, ctx.get("store") or "") for s in _skus):
                _dropped.append(_po)
            else:
                _kept.append(_po)
        if _dropped:
            log("   [禁止买面单] 剔除了 %d 单（7天/15天预售）：%s%s"
                % (len(_dropped), ", ".join(_dropped[:6]),
                   " …" if len(_dropped) > 6 else ""))
        ords = _kept
    except Exception as _ex:  # noqa: BLE001
        log("   [warn] 预售禁买面单校验异常（%s）→ 仍用原列表" % str(_ex)[:80])
    if not ords:
        return {"tag": tag, "orders": 0, "warehouse": warehouse,
                "mode": "skip-presale"}


    # ★ 2026-11-24 定稿：接口版已**真机多次下单成功**（SwiftX / SpeedX / GOFO / UPS），
    #   goods 明细由订单列表接口 `recentOrderList` 批量取到（不再需要人工点在线下单页）
    #   ⇒ **默认走接口版**；`TEMU_LABEL_VIA_API=0` 回退点击版。
    #   `TEMU_LABEL_API_APPLY=0` 可让接口版只 dry-run（默认 1 = 真下单）。
    via_api = os.environ.get("TEMU_LABEL_VIA_API", "1") not in ("0", "false", "False")
    if via_api:
        try:
            import json as _json  # noqa: PLC0415

            import label_fail_kind as _FK  # noqa: PLC0415
            import label_place as _LP  # noqa: PLC0415
            import order_list_api as _OL  # noqa: PLC0415

            api_apply = os.environ.get("TEMU_LABEL_API_APPLY", "1") not in ("0", "false", "False")
            log("   [接口版] %d 单 / 仓=%s / %s"
                % (len(ords), warehouse, "真下单" if api_apply else "dry-run"))

            # ★ 2026-11-27 补齐（此前只有独立买面单脚本有）：
            #   ① 买前预检已买过面单（confirmShippingList + orderDetail），防止重跑撞「发货订单重复」；
            #   ② 分批拉订单列表并检查 ok（>100 单不截断，掉登录/403 当场自愈重登一次）。
            pre_bought = {}
            if os.environ.get("TEMU_LABEL_PRECHECK", "1") not in ("0", "false", "False"):
                try:
                    import pw_label_precheck as _PRE  # noqa: PLC0415
                    pre_bought = _PRE.bought_set(ctx["store"], pos=ords) or {}
                    if pre_bought:
                        log("   [预检] %d 单已买过面单 → 跳过" % len(pre_bought))
                except Exception as _ex:  # noqa: BLE001
                    log("   [预检] 跳过（%s）" % str(_ex)[:80])

            need_ords = [po for po in ords if po not in pre_bought]
            bye = {}
            healed = False
            for _i in range(0, len(need_ords), 100):
                _chunk = need_ords[_i:_i + 100]
                _resp = _OL.fetch_page(ctx["store"], size=100, pos=_chunk)
                if not _resp.get("ok") and not healed:
                    log("   [接口版] 拉取订单失败（%s）→ 尝试自愈重登"
                        % str(_resp.get("raw") or "")[:80])
                    if _heal_temu_session(ctx["store"], log=log):
                        healed = True
                        _resp = _OL.fetch_page(ctx["store"], size=100, pos=_chunk)
                if not _resp.get("ok"):
                    raise RuntimeError("订单列表接口失败：%s" % str(_resp.get("raw") or "")[:120])
                for _it in (_resp.get("items") or []):
                    bye[_it["parentOrderSn"]] = _it

            dims = {"weight": "1.50", "length": "12.30", "width": "9.30", "height": "3.00",
                    "dimension_unit": "in", "weight_unit": "lb"}
            results = []
            for po in ords:
                if po in pre_bought:
                    log("   跳过 %s（已买过面单，包裹 %s）" % (po, pre_bought[po]))
                    results.append({"po": po, "ok": True, "why": "已买过面单",
                                    "package_sn": pre_bought[po], "skip": True})
                    continue
                it = bye.get(po)
                if not it:
                    log("   [接口版] %s 订单列表里没有 → 跳过" % po)
                    results.append({"po": po, "ok": False, "why": "订单列表未取到"})
                    continue
                if it.get("isExtendedPreSale"):
                    _end = it.get("preSaleEndTimeStr") or "未知"
                    log("   跳过 %s：预售单（延长时效），补货日期 %s 后才可发" % (po, _end))
                    results.append({"po": po, "ok": False, "why": "预售单（延长时效），不能买面单"})
                    continue
                goods = [{"order_sn": g["orderSn"], "parent_order_sn": po,
                          "goods_id": g["goodsId"], "sku_id": str(g["skuId"]),
                          "quantity": g.get("quantity", 1)}
                         for g in (it.get("goods") or [])]
                if not goods:
                    log("   [接口版] %s 无 goods 明细 → 跳过" % po)
                    results.append({"po": po, "ok": False, "why": "无 goods 明细"})
                    continue
                # ★ 2026-11-27：套单笔硬超时（实测没它整条链会被一单卡死 8 分钟+）
                r = _place_one_timeout(ctx["store"], goods, dims, warehouse,
                                       apply=api_apply, log=log)
                _why_txt = str(r.get("why") or "")
                if (not r.get("ok")) and (not healed) and any(
                        k in _why_txt for k in ("403", "400020037", "No Permission", "未开")):
                    if _heal_temu_session(ctx["store"], log=log):
                        healed = True
                        r = _place_one_timeout(ctx["store"], goods, dims, warehouse,
                                               apply=api_apply, log=log)
                results.append(dict(r, po=po))
                if r.get("ok"):
                    log("   ✅ %s | %s | %s"
                        % (po, r.get("package_sn") or "dry-run", r.get("channel")))
                else:
                    log("   ❌ %s | %s" % (po, r.get("why")))

            s = _FK.batch_summary([{"po": r["po"], "ok": r.get("ok"),
                                    "why": r.get("why")} for r in results])
            batch = os.path.join(ctx["out_dir"], "buylabel_api_%s.json" % tag)
            with open(batch, "w", encoding="utf-8") as _f:
                _json.dump({"store": ctx["store"], "warehouse": warehouse,
                            "apply": api_apply, "summary": s,
                            "results": [{k: r.get(k) for k in
                                         ("po", "ok", "wh", "channel", "package_sn",
                                          "task_id", "why")} for r in results]},
                           _f, ensure_ascii=False, indent=1)
            log("   [接口版] 明细 → %s（成功 %d / 失败 %d）" % (batch, s["ok"], s["fail"]))
            return {"tag": tag, "orders": len(ords), "warehouse": warehouse,
                    "mode": "api", "summary": s, "batch": batch}
        except Exception as ex:  # noqa: BLE001
            log("   [接口版] 异常（%s）→ 回落点击版" % str(ex)[:150])
    return _label_batch_click(ctx, ords, warehouse, carriers, tag, log)


def _label_batch_click(ctx: dict, ords: list, warehouse: str, carriers: str,
                       tag: str, log=print) -> dict:
    """一批单买面单（**点击版**，2026-11-06 起的老路径，作为兜底保留）。

    ★ 2026-11-06 修（差点真跑炸）：原来把三段拆成**三个子进程**分别调
      `--action fill_dims / fill_logistics / place_only`。但批量页只在**同进程内**共享
      （`_opened_targets` 是进程内状态），跨进程 `--reuse-page` 只能靠 URL 片段找回，
      找不到就新开一张空页 ⇒ `fill_logistics` / `place_only` 会在空页上操作或直接失败。
      正确做法：写一份临时 steps json，用 `--action pipeline` 在**一个进程**里串跑三段
      （这正是 data/temu_buylabel_pipeline.json 的设计意图）。
    """
    tmp = os.path.join(ctx["out_dir"], "buylabel_steps_%s.json" % tag)
    steps = [
        {"name": "fill_dims", "params": {}},
        {"name": "fill_logistics", "params": {"carriers": carriers,
                                              "carriers_mode": "add"} if carriers else {}},
        {"name": "place_only", "params": {}},
    ]
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"steps": steps}, f, ensure_ascii=False, indent=1)
    wh_ui = map_warehouse(ctx["store"], warehouse, ctx.get("cfg") or {})
    if wh_ui != warehouse:
        log("   [仓名] %s → %s（TEMU 下拉真值）" % (warehouse, wh_ui))
    # ★ 2026-11-08：仓名先本地校验（不在该店三仓清单里就别开浏览器）
    assert_warehouse(ctx["store"], wh_ui, ctx.get("cfg") or {}, tag)
    args = [os.path.join(_HERE, "run_temu_buylabel.py"),
            "--action", "pipeline", "--store", ctx["store"],
            "--orders", " ".join(ords), "--warehouse", wh_ui,
            "--steps-config", tmp, "--confirm",
            # ★ 2026-11-08：先清残留批量页（place_only 见到多张已填页会拒绝下单，越跑越堵）
            "--clean-stale"]
    if ctx.get("reuse_page"):
        args += ["--reuse-page", str(ctx["reuse_page"])]
    rc, tail = _run_py(args, log=log, timeout=5400)
    if rc != 0:
        raise RuntimeError("[%s] 买面单失败（rc=%s）：%s" % (tag, rc, (tail or "")[-600:]))
    return {"tag": tag, "orders": len(ords), "warehouse": warehouse}


def step_label_pw(ctx: dict, log=print) -> dict:
    """帕沃尔那份：按仓分两批买面单（物流商 6 家，不含燕文）。

    ★★ 2026-12-16 根因修复（真机 BHY：`H103903-2B-M` 明明恒信可用 0、被正确判进
      `PRESALE`，**却还是买了 11 张 TEMU 面单**）：
      这里的筛选原来是「**黑名单**」——只排除 PW/HX/MISS 三个 key，剩下的只要是
      `ctx["files"]` 里的条目就当成「一个帕沃尔仓」去买面单。
      而 `_write_group_txt` 还会写 `PRESALE`（预售）、`PRESALE15`、`HOLD_SKU`
      （不发货 SKU）等组 ⇒ 这些本该「不下单、不买面单」的单全被顺带买了。
      实测产物：`label_pw.out.by_warehouse = {"PRESALE": 11, ...}`，并写出
      `buylabel_api_pw_PRESALE.json`（apply=true，11 单真花钱出了号）。
      ⇒ 改成**白名单**：只认「帕沃尔真实发货仓」的 key（`pw_加州3.txt` / `pw_kansas.txt`
        对应的仓名，来自 `PW_SHIP_WH`），其余一律不碰。预售/缺货/不发货组永远不买。
    """
    # ★ 仓名与文件都来自 split 结果（见 _write_group_txt 注释）：
    #   BEL=加州3仓 / BHY=加州三仓，写死任意一个另一个店就 no-option。
    # ★ 白名单：只买帕沃尔真正要发的仓（加州3仓 / kansas仓）。
    #   ⚠ 不能再用「排除 PW/HX/MISS」的黑名单 —— 会被 PRESALE/PRESALE15/HOLD_SKU 漏进来。
    _pw_wh = set()
    try:
        import bel_split_by_stock as _bs  # noqa: PLC0415
        _pw_wh = {str(w) for w in getattr(_bs, "PW_SHIP_WH", ()) if w}
    except Exception:  # noqa: BLE001
        pass
    if not _pw_wh:
        _pw_wh = {"加州3仓", "kansas仓"}
    # 页面/文件里的仓名写法可能带「三」或不带「仓」，统一按规范化名比对
    def _norm_wh(x: str) -> str:
        s = str(x or "").replace(" ", "")
        if "kansas" in s.lower():
            return "kansas仓"
        if "加州" in s and ("三" in s or "3" in s):
            return "加州3仓"
        return s
    _pw_wh_norm = {_norm_wh(w) for w in _pw_wh}
    runners = [(k, v) for k, v in (ctx.get("files") or {}).items()
               if _norm_wh(k) in _pw_wh_norm]
    skipped = [k for k in (ctx.get("files") or {})
               if _norm_wh(k) not in _pw_wh_norm]
    if skipped:
        log("   [label_pw] 跳过非发货组（不买面单）：%s" % "、".join(sorted(skipped)))
    done = {}
    for wh, f in runners:
        ords = _ords(f) if f else []
        if not ords:
            log("   [%s] 无单，跳过" % wh)
            done[wh] = 0
            continue
        log("   [%s] %d 单" % (wh, len(ords)))
        _label_batch(ctx, ords, wh, ctx["pw_carriers"], "pw_%s" % wh, log)
        done[wh] = len(ords)
    return {"by_warehouse": done}


def step_label_hx(ctx: dict, log=print) -> dict:
    """恒信那份：在 TEMU 页买面单（仓=恒信加州3仓，物流商 7 家含燕文）。"""
    ords = _ords(ctx["files"].get("HX"))
    if not ords:
        log("   恒信 0 单，跳过")
        return {"hx": 0}
    _label_batch(ctx, ords, ctx["hx_warehouse"], ctx["hx_carriers"], "hx", log)
    return {"hx": len(ords)}


def step_pw_update_orders(ctx: dict, log=print) -> dict:
    """帕沃尔「更新订单」+ 按本批查状态：转调 `run_pw_fulfill.py --stage query`。

    ★ 2026-11-08 用户令（原话）：「在 temu 发货的 skill 的 pipeline 的下单代发前一步
      加一个更新订单的步骤：深圳市帕沃尔国际仓储服务有限公司
      (https://www.powerwarehouse.net/hwc_shop.php?act=update_order_news)
      勾选 BE（1640478289）、BHY（634418228526171）、BEL（634418227477419）→ 点击更新勾选
      这也就是今天复制订单找不到订单失败的原因」
    ★ 2026-11-10 追加（同用户）：「加上 BD、BAN、BS 店铺的更新订单」
      ⇒ 勾选清单在 `pw_update_orders.SHOPS` 一处维护（ID 现场读回，不在这里重写）。

    ★ 2026-11-11 去重（用户令）：改用帕沃尔发货流水线 `run_pw_fulfill.py` 的
      `update_orders → query` 两段（`--stage query`），产物 `pw_now.json` 直接是
      `<店>_hwc_now.json` 的数据源（见 `capture_pw`），不再自己起 `pw_update_orders.py`。
    """
    r = _run_pw(ctx["store"], "query", ctx["out_dir"], log=log,
                split=str(ctx.get("split_json") or ""))
    got = r.get("update_orders") or {}
    q = r.get("query") or {}
    ctx["pw_now"] = os.path.join(ctx["out_dir"], "pw_now.json")
    if not (q or got):
        raise RuntimeError("帕沃尔更新订单/查询没有结果（rc=%s），见 %s"
                           % (r["_rc"], os.path.join(ctx["out_dir"], PW_RUN_ARTIFACT)))
    return {"pw_update_orders": got.get("update_orders", "?"), "query": q.get("query"),
            "missing": q.get("missing"), "now": ctx["pw_now"]}


#: pw-fulfill 独立流水线（`run_pw_fulfill.py`）拿到的 argv 会被归档到交付记录的固定文件名。
PW_RUN_ARTIFACT = "pw_fulfill_run.json"


def _run_pw(store: str, stage: str, out_dir: str, log=print,
            extra: list | None = None, split: str = "") -> dict:
    """跑 **pw-fulfill 独立流水线** 的一段（`run_pw_fulfill.py --stage <stage> --confirm`）。

    ★ 2026-11-11 用户令：「新写的帕沃尔发货 skill 里已经有的功能，整链里直接去重、改用它」。
      帕沃尔下单代发这一段（更新订单 / 查询 / 定仓 / 下单代发 / 失败单扫描与修复 / 汇总）
      的**唯一实现**现在是 `run_pw_fulfill.py` + `data/pw_fulfill_pipeline.json`，
      本文件里的 `step_pw_update_orders` / `step_hwc_order` / `step_pw_fail_scan` /
      `step_pw_fail_fix` **只做转调，不再自己拼页面动作**。
      要改帕沃尔那段的顺序或动作 → 改 `pw_fulfill_pipeline.json` / `run_pw_fulfill.py`，
      别回到这里再写一份（2026-11-11 之前两份实现已经漂移过：整链那份没做「定仓」）。

    `--stage`（整链步骤 → 帕沃尔子流水线段）：
        query          ⊂ ① + ② + ⑦   更新订单、按本批查状态、汇总 → `pw_now.json`
        hwc_order      ⊂ ③ + ④      定仓补渠道 → 下单代发 → 回读
        fail_scan      ∈ ⑤ + ⑦     扫下单失败单定方案 → 汇总
        fail_fix       ∈ ⑥ + ⑦     按方案改单并重新下单 → 汇总

    产物落在整链自己的目录（整链跑 `out/<日>/fulfill/<店>/`，单跑在 `power/out/...`）：
        pw_now.json / pw_order_result.json / pw_fail_round<N>.json / pw_fulfill_result.json / run.json
    返回 run.json 里的 `steps`，按名字取各步输出。
    """
    args = [sys.executable, os.path.join(_HERE, "run_pw_fulfill.py"),
            "--store", store, "--stage", stage, "--out-dir", out_dir, "--confirm"]
    if split:
        args += ["--split", split]
    args += list(extra or [])
    rc, tail = _run_py(args[1:], log=log, timeout=7200)
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    for ln in lines[-16:]:
        log("   " + ln[:300])
    run_p = os.path.join(out_dir, "run.json")
    doc = {}
    if os.path.exists(run_p):
        doc = _read_json(run_p)
        # 整链自己的交付记录里也留一份（run.json 会被下一次 --only 覆盖）
        try:
            with open(os.path.join(out_dir, PW_RUN_ARTIFACT), "w", encoding="utf-8") as f:
                json.dump({"stage": stage, "argv": args[2:], "rc": rc,
                           "summary": {k: doc.get(k) for k in ("total", "bad", "counts", "result")},
                           "steps": doc.get("steps") or []}, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
    # rc 42 = 有失败单/未查到的单（业务判定，不是程序崩），原样带回去由调用方决定软/硬
    if rc not in (0, 42):
        raise RuntimeError("帕沃尔流水线 stage=%s 失败（rc=%s）：%s"
                           % (stage, rc, (tail or "")[-500:]))
    out = {str(s.get("name")): (s.get("out") or {}) for s in (doc.get("steps") or [])}
    out["_rc"] = rc
    out["_bad"] = doc.get("bad")
    out["_counts"] = doc.get("counts")
    return out


def step_hwc_order(ctx: dict, log=print) -> dict:
    """帕沃尔 **下单代发**（＝下单）：转调 `run_pw_fulfill.py --stage hwc_order`。

    ★ 2026-11-07 用户纠正：「在有失败订单之前，hwc_shop 应该要根据订单去下单代发
      才会有之后的失败订单」。顺序：hwc_shop 下单代发 → 修失败单 → 再确认订单 → 取号。
    ★ 只下本批 `groups.PW`：按店铺筛会把恒信那份也下掉（它的 SKU 也在帕沃尔）。
    ★ 2026-11-11 去重：真正的动作（整批粘贴搜索 → 勾选 → 修改仓库渠道并提交 →
      下单代发 → 回读）在 `pw_hwc_flow.order_pos`，由 `run_pw_fulfill.py` 的
      `set_wh` + `hwc_order` 两步负责。这里不再拼 `-c` 代码。
    """
    store = ctx["store"]
    pos = _ords((ctx.get("files") or {}).get("PW") or "")
    if not pos:
        log("   帕沃尔 0 单，跳过")
        return {"hwc_order": 0}
    r = _run_pw(store, "hwc_order", ctx["out_dir"], log=log,
                split=str(ctx.get("split_json") or ""))
    place = r.get("hwc_order") or {}
    ctx["pw_summary"] = {"bad": r.get("_bad"), "counts": r.get("_counts")}
    total = sum(int(place.get(k) or 0) for k in ("ok", "fail", "skip", "unfinished"))
    if total == 0 and r["_rc"] != 0:
        raise RuntimeError("帕沃尔下单代发没有结果（rc=%s），见 %s"
                           % (r["_rc"], os.path.join(ctx["out_dir"], "pw_fulfill_run.json")))
    # ★★ 2026-11-12 修**假绿**（真机：BHY 61 单 ok=0/fail=60、BEL 23 单 ok=0/fail=22，
    #   整链却报 ok=true / rc=0 —— 因为本步「跑完没抛异常」就被当成功）。
    #   判据必须是「本批真有单被下出去」：ok==0 且本批非空 ⇒ 抛错（软失败留痕），
    #   这样 summary.soft_failed 会带上 hwc_order，report 才会把这些单记进失败订单。
    ok_n = int(place.get("ok") or 0)
    skip_n = int(place.get("skip") or 0)
    fail_n = int(place.get("fail") or 0)
    unf_n = int(place.get("unfinished") or 0)
    # ★ 2026-11-13 修（BHY 55 单全「已下单」被判失败）：
    #   `skip` 全部来自「状态≠未下单」＝这些单**早就下过单**（已下单/待确认/已出库），
    #   本步本来就无事可做 ⇒ 不是失败。只有真出现「未完成 / fail」或「跳过的是别的异常状态」
    #   才按失败记账。
    if pos and ok_n == 0 and skip_n and unf_n == 0 and fail_n == 0:
        log("   本批 %d 单全部已是「已下单」等状态 → 无需再下单代发" % skip_n)
        return {"hwc_order": len(pos), "ok": 0, "skip": skip_n, "noop": True,
                "tail": "全批已有状态，无需下单"}
    if pos and ok_n == 0:
        raise RuntimeError(
            "帕沃尔下单代发 0 单成功（本批 %d 单：fail=%s 未完成=%s）—— 不是跑完就算成功"
            % (len(pos), place.get("fail"), place.get("unfinished")))
    return {"hwc_order": len(pos), "ok": place.get("ok"), "fail": place.get("fail"),
            "skip": place.get("skip"), "unfinished": place.get("unfinished"),
            "tail": "ok=%s fail=%s skip=%s 未完成=%s" % (
                place.get("ok"), place.get("fail"), place.get("skip"), place.get("unfinished"))}


def step_pw_receive(ctx: dict, log=print) -> dict:
    """帕沃尔 pb=1「待确认订单」→ 确认订单 → 回读：转调 `run_pw_fulfill.py --stage receive`。

    ★ 2026-11-06 用户口径（贴 pb=1 截图纠）：待确认页按**店铺代码或复制参考单号**筛出来 →
      勾选序号 → 「请选择操作=确认订单」→ 提交，**然后才**去获取单号。
    ★ 2026-11-11 用户令：本步是帕沃尔发货流水线的最后两步之一（`pw_receive → pw_track`），
      整链这里**只做转调**。「只确认本批 groups.PW、绝不在整店上批量提交」与
      「SHEIN 店走 confirm_orders 的 REST 映射」这两条口径都在
      `run_pw_fulfill.step_pw_receive` 里，别在这里再写一份。
    """
    r = _run_pw(ctx["store"], "receive", ctx["out_dir"], log=log,
                split=str(ctx.get("split_json") or ""))
    out = r.get("pw_receive") or {}
    if not out:
        raise RuntimeError("帕沃尔确认订单没有结果（rc=%s），见 %s"
                           % (r["_rc"], os.path.join(ctx["out_dir"], PW_RUN_ARTIFACT)))
    return dict(out, stage="receive", rc=r["_rc"])



def _pw_fail(ctx: dict, log=print, commit: bool = False) -> dict:
    """帕沃尔「下单失败」扫描 / 修复：转调 `run_pw_fulfill.py --stage fail_scan|fail_fix`。

    ★ 2026-11-06 用户口径：「下单完成后，应该立即处理帕沃尔的失败订单，修改完失败订单后，
      重新下单，再去确认 → 获取单号」。所以这步卡在 `pw_receive` 与 `pw_track` 之间。
    ★ 2026-11-11 去重（用户令）：改为用新写的帕沃尔发货流水线（pw-fulfill skill）。
      那边已按用户 2026-11-11 口径定型：
        · 一单多产品 → MANUAL（不处理）；同款只有一个 Fnsku → MANUAL（没有"换 Fnsku"这条）
        · 有货 Fnsku 走 `pw_hwc_stock.relax` + 库存页「代发库存/库龄」
        · 跨仓先改仓并回读 → 编辑页覆盖 ck_sku 并回读 → 重新「下单代发」→ 回读状态
      本文件不再自己跑 `pw_fail_fix.py`（两份实现会漂移）。
    """
    split = str(ctx.get("split_json") or "")
    if not os.path.exists(split):
        raise RuntimeError("没有拆分结果 %s —— 先跑 split" % split)
    stage = "fail_fix" if commit else "fail_scan"
    # ★★ 2026-12-17 修（--fail-round>1 多轮修复）：
    #   `--step-params` 原来只传 fail_scan.round=N ⇒ fail_scan 写 pw_fail_round<N>.json，
    #   但 fail_fix 阶段仍用 pipeline 默认 round=1，去读旧的第一轮方案，第二轮方案
    #   等于没执行（旧文件不存在→0 单；旧文件还在→会去复核旧的 round1）。
    #   ⇒ 同一轮号必须同时传给两个阶段（run_pw_fulfill 按 step 名匹配 overrides）。
    _round = int(ctx.get("fail_round") or 1)
    r = _run_pw(ctx["store"], stage, ctx["out_dir"], log=log, split=split,
                extra=["--step-params", "fail_scan.round=%d" % _round,
                       "--step-params", "fail_fix.round=%d" % _round])
    ctx["pw_fail"] = r.get("fail_scan") or r.get("fail_fix") or {}
    ctx["pw_summary"] = {"bad": r.get("_bad"), "counts": r.get("_counts")}
    return {"stage": stage, "rc": r["_rc"], "out": ctx["pw_fail"],
            "tail": "bad=%s counts=%s" % (r.get("_bad"), r.get("_counts"))}


def step_pw_fail_scan(ctx: dict, log=print) -> dict:
    """帕沃尔下单失败**自动扫描**（只读）：`下单失败` → 逐单定 同仓换Fn / 跨仓改仓 / 交人工。"""
    ctx["fail_round"] = int(ctx.get("fail_round") or 1)
    return _pw_fail(ctx, log=log, commit=False)


def step_pw_fail_fix(ctx: dict, log=print) -> dict:
    """帕沃尔下单失败**自动修复**（写）：按方案改仓 → 改 Fnsku → 重新下单代发 → 回读。

    ★ 只动**本次拆给帕沃尔**的单（恒信那份在帕沃尔页面必然「未下单」）；
      该仓只有订单当前那个 Fnsku 有货、或两个仓都没货 ⇒ 一律不碰，交 `report` 记账。
    """
    ctx["fail_round"] = int(ctx.get("fail_round") or 1)
    return _pw_fail(ctx, log=log, commit=True)


def step_pw_track(ctx: dict, log=print) -> dict:
    """帕沃尔批量获取单号：转调 `run_pw_fulfill.py --stage track`。

    ★ 2026-11-10：SHEIN 店没有「取号」这一步 —— SHEIN 单的运单号由平台自动生成，
      本步只做**批量回读运单号**（逻辑在 `run_pw_fulfill.step_pw_track`）。
    ★ 2026-11-11 用户令：接到帕沃尔发货流水线的最后两步（`pw_receive → pw_track`），
      整链这里只转调。
    """
    r = _run_pw(ctx["store"], "track", ctx["out_dir"], log=log,
                split=str(ctx.get("split_json") or ""))
    out = r.get("pw_track") or {}
    if not out:
        raise RuntimeError("帕沃尔获取单号没有结果（rc=%s），见 %s"
                           % (r["_rc"], os.path.join(ctx["out_dir"], PW_RUN_ARTIFACT)))
    return dict(out, stage="track", rc=r["_rc"])



def step_hx_ship(ctx: dict, log=print) -> dict:
    """恒信那份 → **领星 OMS 真发货**（skill `hx-lingxing-fulfill`）：`hx_oms_ship.py`。

    ★ 2026-11-11 用户令：「用 hx-lingxing-fulfill 这个 skill 直接替代整链里恒信领星发货那一步」。
      ⇒ 本步不再走 `oms_ship_one.py`（TEMU 窗口）也不再是「SHEIN 店只做只读核对」——
      两种店**同一套**：切「待处理」→ 200 条/页 → 平台单号整批贴主输入框 → 回车 →
      全选 → 分配仓库&物流（分配全部数据 / ZOO WAREHOUSE ⑥美西 USW01 /
      Upload_Shipping_Label / 承运商自动）→ 确定并审核 → 「待获取平台面单」重新获取。

    ★ 判据（skill 定稿）：`处理中` = 下单成功；点过「重新获取」仍留「获取异常」
      = 没买到面单 = 失败。失败/未查到的单照旧由 `report` 记进「失败订单」sheet。

    ★ 软失败：本步抛错只说明渠道/仓这类参数没对上，恒信那批还在「待处理」，
      不影响帕沃尔那批的确认发货（2026-11-07 BEL 口径）。
    """
    ords = _ords(ctx["files"].get("HX"))
    if not ords:
        log("   恒信 0 单，跳过")
        return {"hx_ship": 0}
    pos_file = os.path.join(ctx["out_dir"], "hx_oms_pos.txt")
    with open(pos_file, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(ords) + "\n")

    # ★★ 2026-11-25 用户令：「先要在 temu 店铺买面单，才能拉到物流面单，
    #   然后才去领星下单才能拉到面单」⇒ 发领星前**必须**先有承运商。
    #   缺承运商时领星报「生成小包出库单失败: null, please fill in the logistics carrier!」
    #   （实测 PO-211-07207544310393918）。
    #   承运商来源＝TEMU 面单数据（confirmShippingList 的 interline.shippingCompanyName）。
    try:
        import label_carriers as _LC  # noqa: PLC0415
        lbl = os.path.join(ctx["out_dir"], "shein_label_%s.json" % ctx["store"])
        rc = _LC.build(ctx["store"], ords, lbl, log=log)
        if rc.get("missing"):
            log("   ⚠ %d 单还没买到面单（无承运商），领星会报「缺承运商」"
                % len(rc["missing"]))
        # ★★ 2026-12-01 用户口径：「只要在 temu 买面单成功，拿到面单，直接就可以在领星下单」。
        #   所以这里加一道硬校验 + 兜底：**已买到面单的单必须都有承运商**，
        #   少了就再拉一次 TEMU 面单数据（可能是刚买的、列表还没刷出来）。
        #   实测当天：`list_pending` 只取一页（100 个包裹）而待确认 total=264，
        #   172 个已买面单里只认出 10 个承运商 ⇒ gw_carriers=0 ⇒ 领星一张没下。
        #   现在 `_LC.build` 已翻页取全；这里再兜一次，确保"买到就一定能推进"。
        got_n = int(rc.get("written") or 0)
        expect_n = len(ords) - len(rc.get("missing") or [])
        if expect_n > 0 and got_n < expect_n:
            log("   [承运商] 只认出 %d/%d 单 → 再拉一次 TEMU 面单数据重试"
                % (got_n, expect_n))
            rc2 = _LC.build(ctx["store"], ords, lbl, log=log)
            if int(rc2.get("written") or 0) > got_n:
                log("   [承运商] 重试后 %d 单（原 %d）"
                    % (rc2.get("written"), got_n))
    except Exception as ex:  # noqa: BLE001
        log("   ⚠ 生成承运商表失败（%s）—— 领星可能报缺承运商" % str(ex)[:100])
    # 国家码来源：本批导出订单表。`--only hx_ship` 时 ctx["file"] 可能是空的，
    # 去当天导出目录找一份（拿不到就用 DEFAULT_COUNTRY=US 兜底并打日志）。
    xlsx = str(ctx.get("file") or "")
    if not (xlsx and os.path.exists(xlsx)):
        day = ctx.get("export_date") or time.strftime("%Y-%m-%d")
        cand = os.path.join(_WS, "每日导出销量", day, "SHEIN",
                            "%s_订单_%s.xlsx" % (ctx["store"], day))
        xlsx = cand if os.path.exists(cand) else ""
    if not xlsx:
        log("   ⚠ 没找到本批导出表 → 国家码按 US 兜底（多国订单会建单失败）")
    rep = os.path.join(ctx["out_dir"], "hx_oms_ship_%s.json" % ctx["store"])

        # ★★ 2026-12-01 排查结论（保留了这句，别再重复踩）：
    #   `hx_ship` 曾经报 `[FATAL] 连不上 OMS 页面` 并白跑 30 分钟。
    #   一度以为要在 Python 侧自己开 OMS 窗口/开 OMS 页 —— **错了**：
    #   `scripts/oms/hx_ship_gw.js` 的 `attach()` 自带 `autoOpenOms()` 自愈，
    #   会执行 `ziniao-cli store open --id 27663658415319 --url
    #   https://oms.xlwms.com/platform/order/list` 并重试 attach，实测**一次就救回来**
    #   （日志：`[attach] 第 1 次重试连上了（port=59316）`，随后 130/130 全成功，193 秒）。
    #   而 Python 侧若抢先自己开一张 OMS 页，它的 attach 判活规则（必须有
    #   `oms-token` 且能 eval 出 title）会把那张没登录完的页判死 →
    #   进而 close→open **整窗重启** → 把我们开的页冲掉 → 双方互踢，永远连不上。
    #   ⇒ **不要在 Python 侧碰 OMS 窗口**，把自愈完全交给 JS。
# ★ 2026-11-11 二次收敛（用户令「把 hx-lingxing-fulfill 这个 skill pipeline 化」）：
    #   页面动作仍由 `hx_oms_ship.py` 实现，但**编排**统一走 `run_hx_fulfill.py --stage ship`
    #   （步骤顺序的唯一定义＝`data/hx_fulfill_pipeline.json`）。这里只传单号 + 产物目录。
    # ★ 2026-11-12 用户令「把领星发货替换成 API 接口」：`--stage ship` 现在是 **API 5 步**
    #   （api_sku_map → api_prepare → api_create → api_verify → api_summary）；
    #   API 建单要用**系统SKU**，所以必须把拆仓结果一起传进去（单号 txt 里没有 SKU）。
    rc, tail = _run_py([os.path.join(_HERE, "run_hx_fulfill.py"),
                        "--stage", "ship", "--pos-file", pos_file,
                        "--split", str(ctx.get("split_json") or ""),
                        # ★ 2026-11-12：网关段要店铺名（挑 shein_label_<店>.json 取承运商）
                        "--store", ctx["store"],
                        # ★ 2026-11-12：create 必填 `countryRegionCode`，split.json 没有地址列
                        #   ⇒ 把本批导出订单表一起传下去取「收件人国家」。
                        "--orders-xlsx", xlsx,
                        "--out-dir", ctx["out_dir"], "--confirm"], log=log, timeout=5400)
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    for ln in lines[-12:]:
        log("   " + ln[:220])
    # 退出码 42 = 有失败/未查到（业务判定），产物仍要读回来记账
    doc = {}
    for cand in (rep, os.path.join(ctx["out_dir"], "hx_oms_ship.json")):
        if os.path.exists(cand):
            doc = _read_json(cand)
            break
    if rc not in (0, 42):
        raise RuntimeError("恒信领星发货失败（rc=%s）：%s" % (rc, (tail or "")[-500:]))
    if not doc:
        raise RuntimeError("恒信领星发货没产出结果 json（rc=%s）：%s"
                           % (rc, (tail or "")[-400:]))
    ok = doc.get("ok") or []
    bad = doc.get("fail") or []
    missing = doc.get("missing") or []
    # 只有真进了 OMS 的单才记进「本次送单」，report 才对它们用「搜不到＝失败」的判据
    ctx.setdefault("hx_shipped_ords", set()).update(
        [str(x.get("po")) for x in ok] + [str(x.get("po")) for x in bad])
    log("   恒信OMS：处理中/已发货 %d｜失败 %d｜未查到 %d"
        % (len(ok), len(bad), len(missing)))
    return {"hx_ship": len(ords), "ok": len(ok), "fail": len(bad),
            "missing": len(missing), "report": rep}


def step_report(ctx: dict, log=print) -> dict:
    """出「缺货 / 失败订单」Excel（**只读 + 落表**，不碰浏览器）。

    ★ 2026-11-06 用户口径：「把今天 bel 和 BHY 的缺货清单和失败订单整理到一个 excel 表
      分成两个 sheet」→ 追问后定：「分两个表，一个 BHY，一个 BEL，**一个表分为一个
      缺货 sheet 和失败订单 sheet**」。
    ★ 2026-11-10 用户改口径（贴图）：每店一张表，sheet ＝ `<店> 恒信仓` / `<店> 帕沃尔仓`
      / `<店> 缺货` / `失败订单`（三张仓 sheet 直接来自 split 的三组）。

    数据来源全是前面步骤的只读产物：
      split.json                拆仓结果（MISS 就是缺货）
      pw_hwc_now.json          帕沃尔 hwc_shop 当前状态（下单失败/未下单）
      pw_deliver_index.json    帕沃尔 deliver 索引（判「其实已出单有运单号」）
      <店>_hx_oms_status.json  恒信那份的领星 OMS 终态（**不给就查不出恒信失败单**）
    """
    day_dir = os.path.dirname(ctx["out_dir"])
    store = ctx["store"]
    # ★ 2026-11-09：两店并行时本店产物在 fulfill/<店>/，跨店文件（deliver 索引 / 缺货失败表）
    #   一律落 fulfill/ 父目录 —— 与并行前的路径完全一致，下游 push_fulfill_report.py 不用改。
    base_dir = day_dir if os.path.basename(day_dir) != "fulfill" \
        else os.path.dirname(day_dir)
    hwc = os.path.join(day_dir, "%s_hwc_now.json" % store.lower())
    idx = os.path.join(base_dir, "pw_deliver_index.json")
    hx = os.path.join(day_dir, "%s_hx_oms_status.json" % store.lower())
    out = os.path.join(base_dir, "%s_缺货与失败订单_%s.xlsx"
                       % (store, time.strftime("%Y%m%d")))

    # ★ 2026-11-06 真机：索引必须**新鲜**。
    #   旧逻辑只在"文件不存在"时建 —— 结果用了几小时前的快照，
    #   当晚重新下单成功的 6 单不在索引里 ⇒ 既查不到运单号，又会被静默放过。
    #   ⇒ 每次都重建（只读、翻页抓全量，1079 条约 4 页，几十秒）。
    log("   重建帕沃尔 deliver 索引（只读；判运单号必须有它且必须新鲜）")
    rc, tail = _run_py([os.path.join(_HERE, "pw_index_deliver.py"),
                        "--out", idx], log=log, timeout=1800)
    if rc != 0:
        log("   ⚠ 建索引失败（rc=%s）⇒ 运单号无法核对，表里会把这些单标成「未核对」" % rc)
        idx = ""            # 宁可不用，也别用过期数据

    args = [os.path.join(_HERE, "gen_shortage_fail_xlsx.py"),
            "--store", store, "--split", ctx["split_json"], "--out", out]
    if os.path.exists(hwc):
        args += ["--hwc", hwc]
    else:
        log("   ⚠ 没有 %s ⇒ 失败订单 sheet 会是空的（需先抓帕沃尔状态）" % os.path.basename(hwc))
    if os.path.exists(idx):
        args += ["--index", idx]
    if os.path.exists(hx):
        args += ["--hx-oms", hx]
        # ★★ 2026-11-18：把 **hx_ship 自己的逐单结果**也喂给子脚本。
        #   真机（BD/BAN/KLS）：hx_ship 报 38/39 成功（status=2 处理中），但领星公开
        #   OpenAPI 当时返回的 accounts 全空 ⇒ 旧逻辑整批判「OMS 查无此单」，几十条假失败。
        #   判据：hx_ship 说成功就是成功（公开接口滞后不算失败），它说失败才是失败。
        for cand in (os.path.join(ctx["out_dir"], "hx_oms_ship_%s.json" % store),
                     os.path.join(ctx["out_dir"], "hx_oms_ship.json"),
                     os.path.join(ctx["out_dir"], "hx_oms_ship.json")):
            if os.path.exists(cand):
                args += ["--hx-ship-res", cand]
                log("   恒信发货结果用 hx_ship 自己的：%s" % os.path.basename(cand))
                break
        # ★ 2026-11-06：`hx_ship` 没跑过时，恒信的单**还没进 OMS**，
        #   "OMS 里搜不到"是「还没发」不是失败（BEL 重新拆仓后就踩了这个：
        #   新落到恒信的 16 单被判成 10 单失败）。
        # ★ 2026-11-07 修正：`--hx-shipped` 原来是一个**全体**开关，只要 hx_ship 跑过
        #   就打开 ⇒ 它没真正带进 OMS 的单也被判「查无此单」。现在按单号传。
        shipped = ctx.get("hx_shipped_ords") or set()
        if shipped:
            p = os.path.join(ctx["out_dir"], "hx_shipped.txt")
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(sorted(shipped)) + "\n")
            args += ["--hx-shipped-file", p]
        else:
            log("   ℹ hx_ship 本次没跑（或没成功带单进 OMS）"
                "⇒ 恒信「OMS 搜不到」按**待发**处理，不算失败")
    else:
        log("   ⚠ 没有 %s ⇒ **恒信那份没核对**（等于没查恒信失败单）"
            % os.path.basename(hx))

    # ★ 2026-11-07 用户口径：「去领星发货数量对不上，直接归类到失败订单」。
    #   发出去 N 单、OMS 里只查到 M 单 —— 差额**不许当正常**，也不许靠"表里恰好没行"
    #   来说明；这里把台账落成 json，作为失败 sheet 的「数量对不上」输入。
    if os.path.exists(hx):
        d = _read_json(hx)
        rows = d.get("rows") or ([] if not isinstance(d, dict) else [])
        # ★★ 2026-11-11 修（BD/BAN 实测的**假阳性**）：`check_po_status` 对查不到的单
        #   也会返回一行 `{"po": ..., "accounts": []}` —— 只有 po、没有账号/状态。
        #   原来直接把这些 po 收进 `oms_pos` ⇒ 日志打「OMS 查到 48 单」，而实际 0 单进过
        #   OMS（恒信那批根本没发货）。判据必须是「有账号或状态」，不能只看有 po。
        oms_pos = {str(r.get("po") or "") for r in rows
                   if str(r.get("po") or "")
                   and (r.get("accounts") or r.get("account") or r.get("status"))}
        # ★ 2026-11-07 真机（BEL）：数量核对的基准**必须**是「本批真送进 OMS 的清单」，
        #   不是 split.json 的 HX 组。BEL 当天拆仓给了恒信 38 单，实际送进 OMS 的是
        #   19 单（其余 19 单一直没进 OMS，用户据此人工处理过）。拿 38 当分母会凭空
        #   多报 19 条「数量对不上」，等于把已经知道的情况又当新失败报一遍。
        #   基准优先级：本次送进 OMS 的清单 > 磁盘上的 hx_ok.txt > split 的 HX 组
        base = sorted(ctx.get("hx_shipped_ords") or [])
        if not base:
            p = os.path.join(ctx["out_dir"], "hx_ok.txt")
            if os.path.exists(p):
                base = _ords(p)
        base_src = "hx_ship 实际送单"
        if not base:
            base = _ords(ctx["files"].get("HX"))
            base_src = "split 的 HX 组"
        ledger = {
            "store": store,
            "base": base_src,
            "split_hx": len(base),
            "sent_to_oms": sorted(ctx.get("hx_shipped_ords") or []),
            "oms_found": sorted(oms_pos & set(base)),
            "missing_in_oms": sorted(set(base) - oms_pos),
        }
        # ★ 2026-11-13 修（BHY 80 单 / BEL 36 单被判「OMS 查不到＝数量对不上」）：
        #   BHY / BEL 的 `hx_ship` 是**关掉的**（用户 2026-11-11 口径：恒信那份人工处理），
        #   这些单从来不会进 OMS ⇒ 「OMS 查不到」是**预期**，不是失败。
        #   判据用 pipeline 里 hx_ship 的 enabled/disabled_stores，别写死店名。
        if not _hx_auto_enabled(store):
            log("   ℹ 本店恒信单人工处理（pipeline 里 hx_ship 未启用）⇒ 不做 OMS 数量核对，"
                "恒信仓 %d 单按「待人工发」处理" % len(base))
            ledger.update({"ok": None, "checked_send": False, "skipped": "hx_ship 未启用"})
            lp = os.path.join(ctx["out_dir"], "hx_count_check.json")
            with open(lp, "w", encoding="utf-8") as f:
                json.dump(ledger, f, ensure_ascii=False, indent=1)
        else:
            # ★ 2026-11-07：只跑 `--only report`（hx_ship 本次没跑）时，**不许**把
            #   「本批没送出」当成失败 —— 那是重出表，不是重发货。只有本次真跑过
            #   `hx_ship`（`hx_shipped_ords` 有值）才核对"送没送"；否则只核对
            #   「本批的单在 OMS 里查得到吗」。
            if ledger["sent_to_oms"]:
                ledger["ok"] = (not ledger["missing_in_oms"]
                                and len(ledger["sent_to_oms"]) == len(base))
                ledger["checked_send"] = True
            else:
                ledger["ok"] = not ledger["missing_in_oms"]
                ledger["checked_send"] = False
            lp = os.path.join(ctx["out_dir"], "hx_count_check.json")
            with open(lp, "w", encoding="utf-8") as f:
                json.dump(ledger, f, ensure_ascii=False, indent=1)
            log("   领星数量核对（基准＝%s）：本批 %d / 送进 OMS %d / OMS 查到 %d%s"
                % (base_src, ledger["split_hx"], len(ledger["sent_to_oms"]),
                   len(ledger["oms_found"]),
                   "" if ledger["ok"] else "  ⚠ 对不上，差额会进失败 sheet"))
            # ★ 2026-11-13：只有真做了核对才把台账喂给子脚本 —— 否则会捡到**上一轮**留在磁盘上的
            #   `hx_count_check.json`（BHY 就是被这份旧台账又报出 80 条「OMS 查不到」）。
            args += ["--hx-count-check", lp]

    rc, tail = _run_py(args, log=log, timeout=900)
    if rc != 0:
        raise RuntimeError("出缺货/失败 Excel 失败（rc=%s）：%s" % (rc, (tail or "")[-400:]))
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    real = out
    for ln in lines[:4]:
        log("   " + ln[:180])
        # 子脚本可能因文件被占用改存 `_v2`，以它打印的实际路径为准
        m = re.search(r"→\s*(\S+\.xlsx)\s*$", ln)
        if m:
            real = m.group(1)
    # ★★ 2026-12-07 用户令：「只要汇总表，不需要单个店铺的 excel 列出」
    #   ⇒ **单店表不再单独传云盘**，只留本地 + 汇总表由 `push_fulfill_report` 统一上传。
    #   以前（2026-11-25 起）每店各传一份，云盘「失败订单」文件夹里一天就堆 4~7 份
    #   单店表，用户要自己筛；现在只剩 `<日期>-发货汇总.xlsx` 一份。
    #   需要恢复逐店上传：TEMU_UPLOAD_REPORT_KDOCS=1
    up = {}
    if os.environ.get("TEMU_UPLOAD_REPORT_KDOCS", "0") not in ("0", "false", "False"):
        try:
            import kd_upload_report as _UP  # noqa: PLC0415
            up = _UP.upload_all([real], log=log)
        except Exception as ex:  # noqa: BLE001
            log("   [金山] 上传失败（%s）—— 不影响整链" % str(ex)[:100])
    return {"report": real, "kdocs": up}


def step_notify(ctx: dict, log=print) -> dict:
    """**收尾：把两个表推 TEMU 飞书群 + 传云盘**（读表 + 外部推送）。

    用户 2026-11-07 口径：
        「这个 4 点的发货任务最后完成后，推送给我飞书的 temu 群和云盘把两个表格」

    ★ 为什么是独立一步而不是塞进 `report`：
      `report` 是「**本店**出表」，每店跑一次；用户要的是**两店都出完**之后
      一次性推一条群消息、传两个文件 —— 那是「整批完成」的语义。
      放成 pipeline 最后一步才对得上「最后完成后」。

    ★ 失败不改整链结论：发货已经做完了，只是通知没到，如实打日志即可
      （`push_fulfill_report.py` 自身也永不抛、永远 exit 0）。
    """
    script = os.path.join(_WS, "scripts", "tasks", "push_fulfill_report.py")
    if not os.path.exists(script):
        log("   ⚠ 没有 %s（跳过推送）" % script)
        return {"notify": "skipped"}
    args = [script]
    # 日期取 out_dir 往上找到的第一层 `out/<日期>/...`（并行子目录下也别退化成空日期）
    p = os.path.abspath(ctx["out_dir"])
    day = ""
    while True:
        p, leaf = os.path.dirname(p), os.path.basename(p)
        if re.match(r"^\d{4}-\d{2}-\d{2}$", leaf or ""):
            day = leaf
            break
        if not os.path.dirname(p) or p == os.path.dirname(p):
            break
    if day:
        args += ["--date", day]
    rc, tail = _run_py(args, log=log, timeout=1200)
    lines = [x for x in (tail or "").strip().splitlines() if x.strip()]
    for ln in lines[-6:]:
        log("   " + ln[:220])
    res = {"rc": rc}
    for ln in reversed(lines):
        if "[RESULT]" in ln:
            try:
                res.update(json.loads(ln.split("[RESULT]", 1)[1]))
            except Exception:  # noqa: BLE001
                pass
            break
    if rc != 0:
        log("   ⚠ 推送/上传未全部成功（rc=%s），但发货已完成，不影响结论" % rc)
    return {"notify": res}


def _pw_page_lock(store: str, log=print):
    """帕沃尔单页锁（与 `run_pw_fulfill._pw_lock` **同一把键 `PW`**）。

    ★ 2026-11-12 用户令：「capture_pw 回落分支套 `_pw_lock`」。
    整链里帕沃尔段的每一步都经过 `run_pw_fulfill`，那里进页面之前先拿 `PW` 锁；
    只有 `capture_pw` 的**回落分支**（`pw_now.json` 不存在时自己起 `pw_session.PW()`）
    绕过了它 —— 那就是五店并发时唯一能抢页面的洞。
    """
    try:
        if _HERE not in sys.path:
            sys.path.insert(0, _HERE)
        import run_pw_fulfill as _rpw  # noqa: PLC0415
        return _rpw._pw_lock("capture_pw", store or "all", log=log)
    except Exception as ex:                       # noqa: BLE001
        log("   [锁] 拿不到 PW 锁（%s）→ 不加锁继续跑" % str(ex)[:120])
        import contextlib  # noqa: PLC0415
        return contextlib.nullcontext()


def step_capture_pw(ctx: dict, log=print) -> dict:
    """抓帕沃尔 hwc_shop 当前状态（只读）→ `<店>_hwc_now.json`（失败订单表要用）。

    为什么要单独一步：`hwc_shop.php` 的 `query_shop_order` 接口能一次拿到
    「状态 / 下单错误提醒 / 发货仓库 / 平台SKU」，是判「下单失败 / 未下单」的**唯一来源**
    （deliver.php 那边只有出库单，看不到下单失败原因）。

    ★ 2026-11-11 去重（用户令）：优先用帕沃尔发货流水线 `run_pw_fulfill.py --only query`
      产出的 `pw_now.json`（`step_pw_update_orders` / `step_hwc_order` 跑过就有）；
      文件不存在才回落到老的 `pw_hwc_parse` 直查（`--only capture_pw` 单跑的场景）。
    """
    now_p = ctx.get("pw_now") or os.path.join(ctx["out_dir"], "pw_now.json")
    tmp = os.path.join(os.path.dirname(ctx["out_dir"]), "%s_hwc_now.json" % ctx["store"].lower())
    # ★ 2026-11-13 修（BAN 10 单被报「未下单＝下了但没成」）：
    #   `pw_now.json` 是**下单代发之前**那次查询的快照（9:10），下单在 9:23 才成功，
    #   这里无脑复用它 ⇒ 报表把已经发出去的单当「未下单」。
    #   判据：快照比下单结果 `pw_order_result.json` 还旧 ⇒ 已过期，必须实时重查。
    place_p = os.path.join(ctx["out_dir"], "pw_order_result.json")
    stale = False
    if os.path.exists(now_p) and os.path.exists(place_p):
        try:
            stale = os.path.getmtime(now_p) < os.path.getmtime(place_p)
        except OSError:
            stale = False
        if stale:
            log("   ⚠ %s 比下单结果旧（下单后才会有状态变化）⇒ 不用旧快照，实时重查"
                % os.path.basename(now_p))
    if os.path.exists(now_p) and not stale:
        d = _read_json(now_p)
        rows = [{"po": r.get("po"), "id": r.get("id"), "status": r.get("status"),
                 "sku": r.get("sku"), "wh": r.get("wh"), "qd": r.get("qd"), "err": r.get("err")}
                for r in (d.get("rows") or [])]
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        log("   复用帕沃尔流水线状态 %s → %d 行" % (os.path.basename(now_p), len(rows)))
        return {"hwc": tmp, "from": now_p}
    code = (
        "import json,sys;"
        "sys.path.insert(0,r'%s');sys.path.insert(0,r'%s');"
        "import pw_hwc_parse as P, pw_session as S;"
        "d=json.load(open(r'%s',encoding='utf-8'));"
        "pos=[r['ord'] for g in ('PW','HX','MISS') for r in (d['groups'].get(g) or [])];"
        "pw=S.PW();pw.login();rows=[];"
        "exec(\"for i in range(0,len(pos),60):\\n rows+=P.query(pw,pos[i:i+60],"
        "start='2026-10-01',end='2026-12-31')['rows']\");"
        "json.dump(rows,open(r'%s','w',encoding='utf-8'),ensure_ascii=False,indent=1);"
        "print('hwc 拿到',len(rows))"
        % (_HERE, os.path.join(os.path.dirname(_HERE), "pw_orders", "lib"),
           ctx["split_json"], tmp)
    )
    # ★ 2026-11-12 用户令：这条回落分支是**唯一没拿 PW 锁**的帕沃尔页面访问 ——
    #   五店并发时会和其它店的 query/hwc_order 抢同一张页面，抢到别人的列表 ⇒ 状态串味、
    #   失败单表错乱。拿同一把 `PW` 锁（与 run_pw_fulfill 同键）后再碰页面。
    try:
        with _pw_page_lock(ctx.get("store") or "", log=log):
            rc, tail = _run_py(["-c", code], log=log, timeout=1800)
    except Exception as ex:                       # noqa: BLE001
        if type(ex).__name__ != "WindowBusy":
            raise
        raise RuntimeError("帕沃尔页面被别的店占着（PW 锁等不到）⇒ 本次抓不到状态：%s"
                           % str(ex)[:200])
    if rc != 0:
        raise RuntimeError("抓帕沃尔状态失败（rc=%s）：%s" % (rc, (tail or "")[-400:]))
    last = [x for x in (tail or "").strip().splitlines() if x.strip()]
    log("   " + (last[-1][:160] if last else "ok"))
    return {"hwc": tmp}


def step_hx_oms_check(ctx: dict, log=print) -> dict:
    """查恒信那份在**领星 OMS** 的终态（只读）→ `<店>_hx_oms_status.json`。

    ★ 为什么必须单独查：帕沃尔页面对恒信那份必然显示「未下单」（它走领星 OMS），
      所以**恒信的失败单在帕沃尔页面上看不出来**。不查 OMS 就等于不知道恒信有没有成。
      走 `check_po_status.py` 开放接口（`status=2 仓库处理中 / 3 已出库` 才算受理），
      比抓页面稳（页面页签文本带空格、表格结构常变）。
    """
    pos_file = (ctx.get("files") or {}).get("HX")
    pos = _ords(pos_file) if pos_file else []
    if not pos:
        log("   恒信 0 单，跳过")
        return {"hx_oms": 0}
    tmp = os.path.join(os.path.dirname(ctx["out_dir"]),
                       "%s_hx_oms_status.json" % ctx["store"].lower())
    rc, tail = _run_py([os.path.join(_WS, "scripts", "oms", "check_po_status.py"),
                        "--pos", ",".join(pos), "--only-tags", "LM739",
                        "--json", tmp], log=log, timeout=1200)
    if rc not in (0, 1):
        raise RuntimeError("查恒信 OMS 状态失败（rc=%s）：%s" % (rc, (tail or "")[-400:]))
    last = [x for x in (tail or "").strip().splitlines() if x.strip()]
    log("   " + (last[-1][:160] if last else "ok"))
    return {"hx_oms": len(pos), "file": tmp}


def step_temu_confirm(ctx: dict, log=print) -> dict:
    """TEMU 待发货 → 精确勾选有运单号的单 → 批量确认发货（**单一入口**，四层一气呵成）。

    ★ 2026-11-06 合并：原来是 4 个脚本串跑（扫描/勾选/抽屉/二级确认），
      跨进程各扫一遍、状态对不齐（实测勾选数 8→24→16→8→0 抖动、抽屉关了却没提交）。
      现在合成 `temu_confirm_ship.py`：同一进程复用同一张页与同一份勾选状态。

    ★ 2026-11-06 用户口径：「确认完后，等待 30s 刷新检查」+「这个是发货的最后一步」
      ⇒ ① `temu_confirm_ship.py` 内部已 等 30s → reload → 重切待发货 再判；
         ② 本步再加一道**逐单复验**（`verify_confirmed.py`）：按本批单号回读是否
            真的离开了待发货。计数会因别的单变化而不可靠，单号不会。
         ③ 本步是**最后一步**，它失败等于整批没发完 ⇒ 抛错（不许"看起来跑完"）。
    """
    if _is_shein_store(ctx["store"]):
        log("   [跳过] %s 是 SHEIN 店，确认发货不走 TEMU" % ctx["store"])
        return {"mode": "skip-shein", "confirmed": 0}

    # ★ 2026-11-24：接口版批量确认发货（真机抓到 batch_confirm_send_package）
    # ★★ 2026-11-25 用户令：**默认真确认**（`TEMU_CONFIRM_API_APPLY=1`），
    #   否则过了闸门的单会一直挂在「待发货」不推进。设 `=0` 可退回只列清单。
    via_api = os.environ.get("TEMU_CONFIRM_VIA_API", "1") not in ("0", "false", "False")
    do_apply = os.environ.get("TEMU_CONFIRM_API_APPLY", "1") not in ("0", "false", "False")
    if via_api:
        try:
            import temu_confirm_api as _TC  # noqa: PLC0415
            # ★★ 2026-11-24 用户令：「这个点确认，必须核实到领星和帕沃尔全部发货成功」
            #    判据：帕沃尔要拿到运单号（pw_track 阶段）；领星 status∈{2,3} 且有 track。
            import confirm_gate as _GATE  # noqa: PLC0415
            pw_pos = set(_ords((ctx.get("files") or {}).get("PW")))
            hx_pos = set(_ords((ctx.get("files") or {}).get("HX")))
            allowed, gated_out = _GATE.verifiable(pw_pos, hx_pos, ctx["store"])
            log("   [闸门] 帕沃尔 %d 单 / 恒信 %d 单 → 可确认 %d，拦截 %d"
                % (len(pw_pos), len(hx_pos), len(allowed), len(gated_out)))
            for g in gated_out[:5]:
                log("      ✗ %s（%s）" % (g["po"], g["why"]))

            if not allowed:
                log("   [接口版] 闸门后 0 单可确认 → 跳过提交")
                return {"mode": "api", "confirmed": 0, "skipped": "no-allowed"}

            allowed_list = sorted(allowed)
            kept = []
            seen_pkg = set()
            total_pending = 0
            healed = False
            for _i in range(0, len(allowed_list), 100):
                _chunk = allowed_list[_i:_i + 100]
                _rc = _TC.list_pending(ctx["store"], pos=_chunk, page_size=100)
                if not _rc.get("ok") and not healed:
                    log("   [接口版] 拉待确认包裹失败 → 尝试自愈重登")
                    if _heal_temu_session(ctx["store"], log=log):
                        healed = True
                        _rc = _TC.list_pending(ctx["store"], pos=_chunk, page_size=100)
                if not _rc.get("ok"):
                    raise RuntimeError("list_pending 接口返回失败")
                total_pending = max(total_pending, int(_rc.get("total") or 0))
                for it in (_rc.get("items") or []):
                    pkg = it.get("packageSn") or ""
                    if pkg and pkg in seen_pkg:
                        continue
                    pos_in = {p.get("parentOrderSn") for p in _TC._po_list(it)}
                    if pos_in & allowed:
                        if pkg:
                            seen_pkg.add(pkg)
                        kept.append(it)

            log("   [接口版] 待确认包裹 %s 个（闸门后 %d 个）"
                % (total_pending, len(kept)))
            for it in kept[:5]:
                pos = [p.get("parentOrderSn") for p in _TC._po_list(it)]
                log("      %-24s %s" % (it.get("packageSn"), ",".join(pos)[:40]))
            if not do_apply:
                log("   [接口版] dry-run（未提交）。真确认请设 TEMU_CONFIRM_API_APPLY=1")
                return {"mode": "api-dry", "pending": total_pending,
                        "packages": len(kept)}
            if not kept:
                return {"mode": "api", "confirmed": 0, "before": total_pending, "after": total_pending}
            out = _TC.confirm(ctx["store"], kept, log=log)
            if (not out["ok"]) and (not healed) and any(
                    k in str(out.get("msg") or "") for k in ("403", "Permission", "登录")):
                if _heal_temu_session(ctx["store"], log=log):
                    healed = True
                    out = _TC.confirm(ctx["store"], kept, log=log)
            log("   [接口版] 提交 %s 个包裹 → ok=%s code=%s %s"
                % (out["count"], out["ok"], out["code"], out["msg"]))
            if not out["ok"]:
                raise RuntimeError("TEMU 批量确认发货（接口版）失败：%s %s"
                                   % (out["code"], out["msg"]))
            r1 = _TC.list_pending(ctx["store"], pos=allowed_list[:100], page_size=100)
            log("   [接口版] 回读：待确认 %s → %s" % (total_pending, r1.get("total")))
            return {"mode": "api", "confirmed": out["count"],
                    "before": total_pending, "after": r1.get("total")}
        except Exception as ex:  # noqa: BLE001
            log("   ⚠ 接口版确认发货异常（%s）→ 回落点击版" % str(ex)[:150])

    confirm_json = os.path.join(ctx["out_dir"], "temu_confirm_%s.json" % ctx["store"])
    rc, tail = _run_py([os.path.join(_HERE, "temu_confirm_ship.py"),
                        "--store", ctx["store"], "--commit",
                        "--out", confirm_json], log=log, timeout=1800)
    if rc != 0:
        raise RuntimeError("TEMU 批量确认发货失败（rc=%s）：%s" % (rc, (tail or "")[-500:]))

    # ② 逐单复验（只读）。本批单号从扫描结果里取；取不到就跳过复验但要留痕。
    pos = []
    try:
        with open(confirm_json, encoding="utf-8") as f:
            d = json.load(f)
        pos = list(d.get("confirmable") or [])
    except Exception:  # noqa: BLE001
        pass
    if not pos:
        log("   ⚠ 没有本批单号清单，跳过逐单复验（只有计数判据）")
        return {"temu_confirm": "ok", "verified": "skipped"}

    lst = os.path.join(ctx["out_dir"], "temu_confirm_%s_orders.txt" % ctx["store"])
    with open(lst, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(pos) + "\n")
    rc2, tail2 = _run_py([os.path.join(_HERE, "verify_confirmed.py"),
                          "--store", ctx["store"], "--file", lst], log=log, timeout=900)
    last = [x for x in (tail2 or "").strip().splitlines() if x.strip()]
    if rc2 != 0:
        raise RuntimeError("逐单复验未通过（%d 单里还有没离开待发货的）：%s"
                           % (len(pos), last[-1][:300] if last else ""))
    log("   ✅ 逐单复验通过：%d/%d 已离开待发货" % (len(pos), len(pos)))
    return {"temu_confirm": "ok", "verified": len(pos)}


STEPS = {
    "refresh_stock": step_refresh_stock,
    "export_orders": step_export_orders,
    "split": step_split,
    "split_dedupe": step_split_dedupe,
    "label_shein": step_label_shein,
    "label_shein_verify": step_label_shein_verify,
    "label_pw": step_label_pw,
    "label_hx": step_label_hx,
    "pw_receive": step_pw_receive,
    "pw_update_orders": step_pw_update_orders,
    "hwc_order": step_hwc_order,
    "pw_fail_scan": step_pw_fail_scan,
    "pw_fail_fix": step_pw_fail_fix,
    "pw_track": step_pw_track,
    "hx_ship": step_hx_ship,
    "capture_pw": step_capture_pw,
    "hx_oms_check": step_hx_oms_check,
    "temu_confirm": step_temu_confirm,
    "report": step_report,
    "notify": step_notify,
}


#: 需要「拆分结果 txt」才能跑的步骤（`--only` 截取时缺了 split 就要从磁盘复用）
#:
#: ★ 2026-11-11 补：帕沃尔那几步（pw_update_orders / hwc_order / pw_fail_scan /
#:   pw_fail_fix / pw_receive / pw_track）同样要本批单号。原来不在这个清单里 ⇒
#:   `--only hwc_order` 时 `ctx["files"]` 为空 ⇒ 整步"0 单，跳过"（假跑）。
NEEDS_FILES = ("label_pw", "label_hx", "hx_ship", "hx_oms_check", "capture_pw", "report",
               "pw_update_orders", "hwc_order", "pw_fail_scan", "pw_fail_fix",
               "pw_receive", "pw_track")

#: ★ 2026-11-06 用户铁律：**发帕沃尔仓的货用子代理跑**（BHY / BEL 都一样）。
#:
#: 用户原话：「不管 BHY 还是 BEL 的发货 —— 发帕沃尔仓的货用子代理跑」
#:
#: 这三个步骤都在**帕沃尔窗口**里长跑，跟 TEMU / 领星 OMS 是三套互不相干的
#: 登录态与页面；放一个代理里串行做会互相抢页、长任务超时，失败了也没有
#: 并行补救的余地（2026-11-06 实测：一个代理串三套窗口，卡了好几轮）。
#:
#: 代码不拦（`--confirm` 真跑时用户可能就是要本地跑），但会在开头**大声提示**，
#: 并把每个需要外派的步骤连同「要交代什么」一起打印出来，避免又想不起来。
#:
#: ★★ 2026-11-09 用户收紧口径：「**BHY和BEL都拿子代理去跑，这个主会话用于监控和修复**」
#:    ⇒ 粒度从「某些步骤派子代理」升级到「**一个店一个子代理**」：BHY、BEL 各一个，并行跑，
#:    主会话不下场做业务动作，只监控进度 + 收结果 + 跑挂了就改代码让子代理重跑那一段。
#:    下面这个名单仍然有意义：它标的是"**同店内部**哪些步骤最该前置给子代理/最该并行"
#:    （帕沃尔窗口与 TEMU/领星是两套登录态），子代理内部照它分派，别自己再发明一套顺序。
DELEGATE_STEPS = ("label_pw", "hwc_order", "pw_fail_fix", "pw_receive", "pw_track")

#: 派子代理时必须交代的 7 件事（漏一条就白跑，SKILL 里有详细版）
DELEGATE_BRIEF = (
    "店名 + 该店紫鸟窗口名；禁跨店操作（一店一子代理，两店可并行）",
    "单号清单用绝对路径 txt（别让它自己拆仓）",
    "仓名真值按店不同：BEL=加州3仓 / BHY=加州三仓 / kansas仓→BHY 写 kansas（读 data/temu_buylabel.json）",
    "物流商 6 家：USPS/SpeedX/GOFO/UPS/SwiftX/FedEx（不含燕文）",
    "16:30–19:00 禁下单时段，按钮不出现不是没权限",
    "成功判据只认运单号回读（页面关闭/接口 msg 都不算）",
    "只许碰自己那个窗口，禁关别人窗口",
    "交回来要每单的运单号 + 失败单原始报错，不是「成功了 N 单」",
)


# ---------------------------------------------------------------- 主流程

#: 帕沃尔浏览器**按平台分组**（2026-11-13 用户令第二次修正）：
#: 「五个店铺的帕沃尔发货改成无头，不是串行，而是并行」→ 再收到
#: 「改成 **TEMU 店铺一个无头 chrome + SHEIN 店铺一个无头 chrome**」。
#: ⇒ 两套实例、两套 profile：TEMU 组（BHY/BEL）端口 9333、SHEIN 组（BS/BD/BAN）端口 9334。
#:   组**内**仍串行（同一张页面不能被两路 CDP 同时改）——锁键 `PW-TEMU` / `PW-SHEIN`；
#:   组**间**并行，互不抢页面。`PW_PORT` / `PW_LOCK_KEY` 环境变量可覆盖（手动单店时用）。
PW_GROUPS = {"BHY": "TEMU", "BEL": "TEMU",
             #: ★ 2026-11-17 用户令：「在发货总链加上一个 TM-KinglamanSport 店铺的发货」。
             #:   帕沃尔店铺 634418220469472（TEMU 本土店），SKU 前缀 `BK-`（拆仓已认）。
             "KinglamanSport": "TEMU",
             "BS": "SHEIN", "BD": "SHEIN", "BAN": "SHEIN", "BE": "SHEIN"}
PW_GROUP_PORTS = {"TEMU": 9333, "SHEIN": 9334}


def pw_group_of(store: str) -> str:
    """店 → 帕沃尔实例分组（`TEMU` / `SHEIN`）；不认识的店自己一组（单独一个端口）。

    ★ 2026-11-17：按**大小写不敏感**匹配 `PW_GROUPS`。
      `KinglamanSport` 这种驼峰店名如果原样查 `.upper()` 的键会 miss ⇒ 会被当成未知店
      拿到 `9333+len(PW_GROUPS)` 的新端口（这是错的：它是 TEMU 店，该跟 BHY/BEL 共用 9333）。
    """
    s = str(store or "").strip().upper()
    if not s:
        return "DEFAULT"
    for k, g in PW_GROUPS.items():
        if str(k).upper() == s:
            return g
    return s


def pw_port_of(store: str) -> int:
    """店 → 该组使用的 Chrome 调试端口（组内共用）。"""
    g = pw_group_of(store)
    return PW_GROUP_PORTS.get(g, 9333 + len(PW_GROUPS))


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="TEMU 发货整链（拆仓→买面单→两仓发货→批量确认）")
    ap.add_argument("--store", required=True, help="店后缀（BEL / BHY）")
    ap.add_argument("--file", default="", help="TEMU 导出的订单 xlsx（不给＝自动跑 export_orders 导表）")
    ap.add_argument("--export-date", default="",
                    help="导表用的数据日 YYYY-MM-DD（缺省=昨天；End=这天，Start=这天-7）")
    ap.add_argument("--steps-config", default=DEFAULT_STEPS, help="步骤定义 json")
    ap.add_argument("--config", default=DEFAULT_CFG, help="买面单口径 json")
    ap.add_argument("--only", default="", help="只跑这些步（逗号分隔）")
    ap.add_argument("--from", dest="frm", default="", help="从这步开始")
    ap.add_argument("--to", dest="to", default="", help="到这步结束")
    ap.add_argument("--confirm", action="store_true", help="写操作闸门")
    ap.add_argument("--reuse-page", default="", help="跨进程复用批量页（URL 片段）")
    ap.add_argument("--prefer", default="HX", choices=("HX", "PW"),
                    help="拆仓先查哪个源：HX=恒信优先（默认，2026-11-06 口径）；PW=帕沃尔优先（旧）")
    ap.add_argument("--out-dir", default="", help="产物目录（默认 out/<日期>/fulfill）")
    ap.add_argument("--fail-round", type=int, default=1,
                    help="帕沃尔失败单修复到第几轮（同一天第 2 次跑用 2，产物不互相覆盖）")
    # ★ 2026-11-09 用户令：「BHY和BEL都拿子代理去跑」⇒ 一店一子代理**并行**。
    #   并行时两个店同写 out/<日期>/fulfill 会互相覆盖 run.json / split.json / notify，
    #   故本店的整链产物（run/split/单号 txt/缺货失败表）一律落独立子目录：
    #     out/<日期>/fulfill/<店>/，跨店的 deliver 索引仍共用父目录。
    ap.add_argument("--subdir-by-store", action="store_true",
                    help="产物落到 out/<日期>/fulfill/<店>/（两店并行跑时必给，否则互相覆盖）")
    ap.add_argument("--skip-notify", action="store_true",
                    help="跳过 notify（两店并行时由主会话在两店都跑完后统一推送一次）")
    ap.add_argument("--agent", default="",
                    help="执行者标识：子代理跑整店整链时必填（BHY / BEL）；主会话只许用 --only 取证")
    ap.add_argument("--allow-manual-store", dest="allow_manual_store", action="store_true",
                    help="人工试跑用：允许跑 MANUAL_ONLY_STORES（BEGL）—— 它不参与自动发货")
    a = ap.parse_args()

    # ★ 2026-11-13 用户令（两次修正后的最终口径）：「TEMU 店铺一个无头 chrome +
    #   SHEIN 店铺一个无头 chrome」，两组**并行**、组内串行。
    #   必须在任何帕沃尔子模块 import 之前设好（`pw_hwc_flow.PORT` 是 import 时读的）。
    os.environ.setdefault("PW_HEADED", "0")
    _grp = pw_group_of(a.store)
    if not os.environ.get("PW_PORT"):
        os.environ["PW_PORT"] = str(pw_port_of(a.store))
    if not os.environ.get("PW_LOCK_KEY"):
        os.environ["PW_LOCK_KEY"] = "PW-%s" % _grp

    # ★ 2026-11-11 用户令：「BEGL 店铺不参与一整个发货流程，人工发现阶段」。
    #   BEGL 没有开放平台密钥、买不了面单、也进不了自动发货闭环 ⇒ 整链**直接拒绝**，
    #   不给它派子代理、不占窗口。要人工试跑，必须显式加 `--allow-manual-store`。
    if str(a.store).upper() in MANUAL_ONLY_STORES and not a.allow_manual_store:
        print("[HARD STOP] %s 不参与自动发货整链（用户 2026-11-11 令：人工发现阶段）。\n"
              "  ⇒ 该店没有 OpenAPI 密钥，买不了面单、进不了闭环。\n"
              "  ⇒ 真要人工试跑请显式加 --allow-manual-store。" % a.store, file=sys.stderr)
        return 2

    spec = _read_json(a.steps_config)
    steps = spec.get("steps") or []
    if not steps:
        print("[FAIL] %s 里没有 steps" % a.steps_config, file=sys.stderr)
        return 42
    try:
        picked = select_steps(steps, only=a.only, frm=a.frm, to=a.to, store=a.store)
    except ValueError as ex:
        print("[FAIL] %s" % ex, file=sys.stderr)
        return 42
    if a.skip_notify:
        # 两店并行：各店的 notify 会在「另一店还没出表」时就推一条不完整的群消息，
        # 故由主会话在两店都跑完后统一推一次。
        picked = [s for s in picked if str(s.get("name")) != "notify"]

    cfg = _read_json(a.config)
    lg = (cfg.get("logistics") or {})
    hx_carriers = ",".join((lg.get("carriers_default") or []) + (lg.get("carriers_hx_extra") or []))
    pw_carriers = ",".join(lg.get("carriers_default") or [])

    day = time.strftime("%Y-%m-%d")
    out_dir = a.out_dir or os.path.join(_HERE, "out", day, "fulfill",
                                        a.store if a.subdir_by_store else "")
    if not out_dir:
        out_dir = os.path.join(_HERE, "out", day, "fulfill")
    os.makedirs(out_dir, exist_ok=True)

    # ★ 2026-11-11 修 BUG：`ctx` 里从来没有 `confirm` 键，而 `step_label_shein`
    #   是 `if ctx.get("confirm"): args += ["--apply"]` —— 于是 SHEIN 店的买面单
    #   **永远只跑预览**（2026-11-11 实测：BAN 09:09 那轮 apply=false、0 张真买）。
    #   写操作闸门在 `gate_write` 里已挡过一次，这里把真值透传给步骤。
    ctx = {"store": a.store, "file": a.file, "out_dir": out_dir, "cfg": cfg,
           "confirm": bool(a.confirm),
           "export_date": a.export_date,
           "split_json": os.path.join(out_dir, "split.json"),
           "files": {}, "reuse_page": a.reuse_page, "prefer": a.prefer,
           "fail_round": a.fail_round,
           # ★ 2026-11-08 用户令（记死）：恒信仓名**分店不同** ——
           #   BEL = `恒信加州3仓`（带「仓」字）/ BHY = `恒信加州3`（不带「仓」字）。
           #   优先级：stores.<店>.hx_warehouse → 顶层 hx_warehouse → 兜底。
           "hx_warehouse": str(((cfg.get("stores") or {}).get(a.store) or {}).get("hx_warehouse")
                               or cfg.get("hx_warehouse") or "恒信加州3"),
           "hx_carriers": hx_carriers, "pw_carriers": pw_carriers}

    # ★ 2026-11-08：开跑前把「本店买面单允许的三仓」打一行，省得再去翻配置
    _allow = allowed_warehouses(a.store, cfg)
    if _allow:
        print("[仓名] %s 买面单允许仓库 = %s（恒信份用 %s）"
              % (a.store, " / ".join(_allow), ctx["hx_warehouse"]), flush=True)

    # ★ 2026-11-06 修：`--only label_pw` 跳过了 split ⇒ ctx["files"] 是空的 ⇒
    #   label_pw 报「无单，跳过」然后"成功"结束（**静默什么都没做**）。
    #   现在：不给 split 时，只要磁盘上已有同一 out_dir 的 split.json 就复用它；
    #   没有就明确报错，绝不假装跑过。
    need_files = any(str(s.get("name")) in NEEDS_FILES for s in picked)
    if need_files:
        if any(str(s.get("name")) == "split" for s in picked):
            pass  # 本次会跑 split，文件自然会有
        elif os.path.exists(ctx["split_json"]):
            files = _write_group_txt(_read_json(ctx["split_json"]), out_dir)
            ctx["files"] = files
            print("[复用] 已有拆分结果 %s（本次不跑 split）" % ctx["split_json"], flush=True)
        else:
            print("[FAIL] 要跑 %s 但没有拆分结果 %s —— 先跑 --only split 或 --from split"
                  % (a.only or a.frm, ctx["split_json"]), file=sys.stderr)
            return 42

    logs = []

    def log(s):
        print(s, flush=True)
        logs.append(str(s))

    log("[整链] %s，%d 步：%s" % (a.store, len(picked),
                                " → ".join(str(s.get("name")) for s in picked)))
    log("[口径] 恒信仓=%s｜恒信物流商=%s｜帕沃尔物流商=%s"
        % (ctx["hx_warehouse"], hx_carriers or "(页面默认)", pw_carriers or "(页面默认)"))

    # ★★ 2026-11-09 用户收紧口径：「BHY和BEL都拿子代理去跑，这个主会话用于监控和修复」
    #   ⇒ 真正的铁律是「**一店一子代理**」。下面这段提示保留两层意思：
    #     ① 本店整条链本来就该在子代理里跑（`--store X` 由子代理执行）；
    #     ② 同店内部这些帕沃尔步骤仍按仓并行，别在子代理里串成一条。
    # ★★ 2026-11-09 二次强调「两个店铺的全流程发货各用一个子代理去跑，记住」：
    #   当天主会话亲自跑过一次 `--store BEL --confirm`，事后被点出来。这里加**硬闸门**：
    #   带 `--confirm` 的**多步整链**只许子代理跑；主会话要么给 `--agent` 说明自己是子代理，
    #   要么用 `--only <单步>` 做取证（只读/单步不算整链），否则直接拒绝。
    delegated = [str(s.get("name")) for s in picked
                 if str(s.get("name")) in DELEGATE_STEPS]
    if a.confirm and not a.agent and not a.only:
        print("\n[HARD STOP] 用户口径：「BHY 与 BEL 的全流程发货各用一个子代理去跑，"
              "主会话只监控与修复」。\n"
              "  ⇒ 整店整链（带 --confirm）必须由该店的子代理执行。\n"
              "  ⇒ 子代理请加 --agent BHY / --agent BEL；主会话要取证请用 --only <单步>。\n"
              "  SKILL：~/.agents/skills/temu-fulfill/SKILL.md → 「铁律：BHY 与 BEL 各自派一个子代理跑」",
              file=sys.stderr)
        return 42
    if a.confirm:
        log("")
        log("=" * 78)
        log("⚠ 用户 2026-11-09 口径：**%s 整店应交给它自己的子代理跑**，"
            "主会话只监控与修复（BHY、BEL 各一个子代理，可并行）。" % a.store)
        if delegated:
            log("   其中这些步骤在**帕沃尔窗口**里（同店内部按仓并行，别串行）：%s"
                % " / ".join(delegated))
        for i, b in enumerate(DELEGATE_BRIEF, 1):
            log("   %d) %s" % (i, b))
        log("   同一帕沃尔窗口只能有**一个**子代理在动；要并行就按仓拆（加州3仓 / kansas 各一路）。")
        log("   SKILL：~/.agents/skills/temu-fulfill/SKILL.md → "
            "「铁律：BHY 与 BEL 各自派一个子代理跑」/「帕沃尔仓那份必须派子代理跑」")
        log("=" * 78)
        log("")

    if not a.confirm:
        log("[闸门] 未给 --confirm → 写操作步骤会被**跳过**（只做只读步骤）")

    # ★★ 2026-11-27 用户令：「遇到内存不足这种情况，自动清理一次内存泄漏和无端占用内存」。
    #   以前只在日志里写「建议人工关掉不用的程序」—— 但用户不会在 04:00 起来关程序，
    #   而内存紧张正是「卡死页 / HTTP 500 / 拿不到登录态」的真正上游（16 GB 机器常驻
    #   紫鸟多店窗口，可用长期 300~700 MB）。⇒ 开跑前主动回收一轮：
    #     ① 孤儿无头 Chrome（`--headless` + `.chrome-headless-profile*`，绝不碰用户主 Chrome）
    #     ② 全紫鸟窗口里我们自己登记过的残留临时页
    #     ③ 窗口里多余的 about:blank（仅当该窗口已有真 http 页）
    #     ④ Chromium 原生 Memory.simulatePressureNotification(critical) —— 不关页、不丢会话，
    #        直接让内核释放 renderer/GPU/图片缓存并触发 V8 GC
    #   只在「紧张」时做（充足时不做，避免无谓扰动）。
    if os.environ.get("TEMU_FULFILL_MEM_RECLAIM", "1") not in ("0", "false", "False"):
        try:
            import auth_guard as _AGM  # noqa: PLC0415
            _av = _AGM.avail_phys_mb()
            if 0 <= _av < _AGM.MEM_TIGHT_MB:
                log("[内存] 可用 %d MB < %d MB → 自动清理一轮（孤儿进程/残留页/多��空页/内核压测）"
                    % (_av, _AGM.MEM_TIGHT_MB))
                _rc = _AGM.reclaim_browser_memory(port=0, log=log)
                if _rc.get("reclaimed_mb", 0) <= 0 and 0 <= (_rc.get("after_mb") or -1) < _AGM.MEM_TIGHT_MB:
                    log("[内存] ⚠ 回收后仍紧张（可用 %s MB）—— 已尽力，继续跑"
                        % _rc.get("after_mb"))
        except Exception as _e:  # noqa: BLE001
            log("[内存] 回收跳过（%s）" % str(_e)[:120])

    # ★ 2026-11-09：紫鸟窗口的调试端口是**随机分发**的，且本文件 / 各驱动各有各的探测实现
    #   （run_temu_sales.py 自己一份、ziniao_store 一份）⇒ 同一次整链可能连到**不同端口**，
    #   表现成「窗口里查不到本批订单」。这里开跑就钉一次端口，整条链（含子进程）只用它。
    #   ⚠ 必须用 `ziniao_power_map.json` 里的**窗口名**（不是店后缀 BEL/BHY）。
    if not os.environ.get("TEMU_CDP_PORT"):
        try:
            import importlib.util  # noqa: PLC0415
            import subprocess as _sp_  # noqa: PLC0415
            _smap = _lookup_store_map(a.store)
            _win = str(_smap.get("ziniao_window_name") or "")
            _pr = subprocess.run(
                [sys.executable, "-c",
                 "import sys;sys.path.insert(0,r'%s');import ziniao_store as z;"
                 "print(z.probe_port_by_window(r'%s'))" % (os.path.join(_HERE, "lib"), _win)],
                capture_output=True, text=True, timeout=60)
            _p = (_pr.stdout or "").strip().splitlines()
            if _p and _p[-1].strip().isdigit() and int(_p[-1]) > 0:
                os.environ["TEMU_CDP_PORT"] = _p[-1].strip()
                log("[端口] %s 钉住 CDP 端口 %s（窗口 %s）" % (a.store, _p[-1], _win))
            else:
                # ★★ 2026-11-27 用户令：「窗口被关」这一档也要能自愈。
                #   查证过：`probe_port_by_window` 找不到进程就 return 0，
                #   `guard_store` 拿到 `无端口` 直接放弃，`ensure_auth` 也跳过 ——
                #   **三道全过不去，整条链只能等人工开窗**（skill 里那句
                #   「窗口关着也能自动登录」指的是 `run_temu_buylabel.py`，
                #   那个入口自己会调 `zs.open_store()`，整链此前没有这个动作）。
                #   ⇒ 这里补开窗：紫鸟 storeId 从 `ziniao_power_map.json` 的
                #     `ziniao_window_store_id` 读（不是 `power_shop_id`，后者是 TEMU mallid）。
                #   ⚠ 开窗后**登录态一定丢失**，所以必须紧接着跑授权兜底 ——
                #     顺序天然满足：本段在钉端口之前，授权兜底在钉端口之后。
                if os.environ.get("TEMU_FULFILL_OPEN_STORE", "1") not in (
                        "0", "false", "False") and _win:
                    _sid = str(_smap.get("ziniao_window_store_id") or "")
                    if _sid:
                        log("[开窗] 探不到窗口 %s（可能被关）→ 自动打开 storeId=%s"
                            % (_win, _sid))
                        try:
                            _pr2 = subprocess.run(
                                [sys.executable, "-c",
                                 "import sys;sys.path.insert(0,r'%s');import ziniao_store as z;"
                                 "print(z.open_store(r'%s'))" % (os.path.join(_HERE, "lib"), _sid)],
                                capture_output=True, text=True, timeout=240,
                                encoding="utf-8", errors="replace")
                            log("[开窗] open_store 返回 %s"
                                % ((_pr2.stdout or "").strip()[:40] or "空"))
                        except Exception as _e:  # noqa: BLE001
                            log("[开窗] ⚠ open_store 失败：%s" % str(_e)[:120])
                        # 开窗后端口是**新的**，必须重探（最多等 90s）
                        _t0 = time.time()
                        while time.time() - _t0 < 90:
                            time.sleep(6)
                            try:
                                _pr3 = subprocess.run(
                                    [sys.executable, "-c",
                                     "import sys;sys.path.insert(0,r'%s');import ziniao_store as z;"
                                     "print(z.probe_port_by_window(r'%s'))"
                                     % (os.path.join(_HERE, "lib"), _win)],
                                    capture_output=True, text=True, timeout=60)
                                _q = (_pr3.stdout or "").strip().splitlines()
                                if _q and _q[-1].strip().isdigit() and int(_q[-1]) > 0:
                                    os.environ["TEMU_CDP_PORT"] = _q[-1].strip()
                                    log("[开窗] 新端口 %s 已钉住（窗口 %s）"
                                        % (_q[-1], _win))
                                    break
                            except Exception:  # noqa: BLE001
                                continue
                        if not os.environ.get("TEMU_CDP_PORT"):
                            log("[开窗] ⚠ 90s 内没等到新端口 → 下游会报「窗口未开」")
                    else:
                        log("[开窗] ⚠ 地图里没有 %s 的 ziniao_window_store_id → 无法自动开窗"
                            % a.store)
        except Exception as _e:  # noqa: BLE001
            log("[端口] ⚠ 钉端口失败（各脚本仍会自己探测）：%s" % str(_e)[:100])

    # ★★ 2026-11-27 用户质疑后补：「你不会自己拿授权登录的脚本去做兜底？」
    #   此前整链**完全没有** auth 兜底（`guard_store` 出现 0 次）—— 窗口一关或
    #   `seller_temp` 24h 到期，第一步就撞认证页，用户收到的却是一条
    #   「TEMU xxx 需要人工登录 … 多半是验证码/扫码」的告警，实际上跑一次
    #   `run_temu_auth.py` 就好了。真机 2026-11-27 KLS：告警这么写，手动跑一次即成功。
    #   ⇒ 开跑前对**本店**的两个域各兜一次（`us` 订单/导出 + `cc` 商品列表）。
    #   幂等：已登录秒过、不产生 UI 操作；失败**不阻断**业务（按 SKILL 口径，让业务报真因）。
    #   SHEIN 店没有 TEMU 账号，跳过（否则就是 2026-11-25 BAN 那种误告警的翻版）。
    if os.environ.get("TEMU_FULFILL_AUTH_GUARD", "1") not in ("0", "false", "False") \
            and str(a.store or "").upper() not in SHEIN_STORES:
        try:
            import auth_guard as _AG  # noqa: PLC0415
            # ★★ 2026-11-27 实测：**授权子进程前必须先清障碍**，否则会卡死。
            #   真机现象（KLS 关窗自愈，连炸 3 次）：
            #     [开窗] 新端口 62919 已钉住
            #     [授权兜底] us → 触发授权 → `run_temu_auth.py` 子进程
            #     ← 日志到此为止（父进程在等子进程时被干掉），窗口里只剩
            #       `seller.kuajingmaihuo.com/login` 孤页
            #   根因：窗口刚打开时里面积着 **多个认证页残影**（实测 5 个真实页里
            #   3 个是 `auth/authentication`）。子进程启动后第一件事就是
            #   `clean_dead_tabs` 一口气关掉 3 个（日志有「关掉 3 / 保留 0」），
            #   窗口标签数剧烈变化 + 紫鸟可能收窗 ⇒ 子进程与外壳互相等待到超时。
            #   ⇒ 在**父进程**里先把窗口清干净，再交给子进程；子进程那时无事可清。
            _pw_win = ""
            for _m in (_read_json(os.path.join(_HERE, "data", "ziniao_power_map.json"))
                       .get("mapping") or []):
                if _m.get("power_name") == a.store:
                    _pw_win = str(_m.get("ziniao_window_name") or "")
                    break
            if _pw_win:
                try:
                    import ziniao_store as _zsc  # noqa: PLC0415
                    _cl = _zsc.clean_dead_tabs(window_name=_pw_win, log=log)
                    if _cl.get("closed"):
                        log("[授权前] 清掉 %d 个认证页残影（避免子进程清障时僵死）"
                            % len(_cl["closed"]))
                    if _cl.get("window_alive") is False:
                        log("[授权前] ⚠ 清障后窗口没了 → 跳过本次授权兜底")
                        _AG = None
                except Exception as _ce:  # noqa: BLE001
                    log("[授权前] 清障跳过（%s）" % str(_ce)[:100])
            if _AG is not None:
                for _dom in ("us", "cc"):
                    try:
                        _g = _AG.guard_store(a.store, domain=_dom, log=log)
                        log("[授权兜底] %s/%s → %s" % (a.store, _dom, _g))
                    except Exception as _e:  # noqa: BLE001
                        log("[授权兜底] %s/%s 异常（不阻断）：%s"
                            % (a.store, _dom, str(_e)[:120]))
        except Exception as _e:  # noqa: BLE001
            log("[授权兜底] 跳过（%s）" % str(_e)[:120])

    # ★★ 2026-11-27 真机事故：**授权末尾的清障会把窗口关没**。
    #   实测（KLS 关窗自愈那一次）：
    #     [清障] 真实标签页 2 个；关掉 1 / 保留 0
    #     [清障] 已关掉入口页：https://seller.kuajingmaihuo.com/login?...
    #     [授权兜底] cc → {'reason': '无端口'}          ← 窗口没了
    #     [视图] 开切店页失败（连不上 CDP 端口 49478（窗口没开？））
    #   `clean_dead_tabs` 的「最后一个真实页永不关」只防"关到只剩 0"，但**关掉入口页本身**
    #   也可能让整个窗口消失（紫鸟把空窗口直接收掉）。skill 里记过这个现象（成因④），
    #   当时只写了"发现窗口消失时重开"，**没有把它变成代码**。
    #   ⇒ 授权之后**复核端口**，掉了就重开一次 + 重探；否则下游全部白跑。
    if str(a.store or "").upper() not in SHEIN_STORES:
        try:
            import ziniao_store as _zs  # noqa: PLC0415
            _smap2 = _lookup_store_map(a.store)
            _win2 = str(_smap2.get("ziniao_window_name") or "")
            _alive = _zs.probe_port_by_window(_win2) if _win2 else 0
            if not _alive:
                log("[存活] ⚠ 授权后窗口 %s 不见了（清障关过头）→ 重开" % (_win2 or a.store))
                _sid2 = str(_smap2.get("ziniao_window_store_id") or "")
                if _sid2:
                    _zs.open_store(_sid2)
                    time.sleep(10)
                    _t0 = time.time()
                    while time.time() - _t0 < 90:
                        _p2 = _zs.probe_port_by_window(_win2)
                        if _p2:
                            os.environ["TEMU_CDP_PORT"] = str(_p2)
                            log("[存活] 已重开，新端口 %s" % _p2)
                            break
                        time.sleep(6)
                    if os.environ.get("TEMU_CDP_PORT"):
                        # ★★ 2026-11-27：重开的窗口**登录态一定丢失**，必须重新授权，
                        #   否则下游全是「未登录」（真机实测：重开后视图读不到、任务全废）。
                        log("[存活] 窗口是新开的 → 登录态必丢，重新跑授权兜底")
                        try:
                            import auth_guard as _AG2  # noqa: PLC0415
                            for _d2 in ("us", "cc"):
                                try:
                                    _g2 = _AG2.guard_store(a.store, domain=_d2, log=log)
                                    log("[存活] 重授权 %s/%s → ok=%s"
                                        % (a.store, _d2, (_g2 or {}).get("ok")))
                                except Exception as _e:  # noqa: BLE001
                                    log("[存活] 重授权 %s/%s 异常：%s"
                                        % (a.store, _d2, str(_e)[:100]))
                        except Exception as _e:  # noqa: BLE001
                            log("[存活] 重授权跳过（%s）" % str(_e)[:100])
                    else:
                        log("[存活] ⚠ 重开后仍探不到端口 → 下游会报「窗口未开」")
                else:
                    log("[存活] ⚠ 地图里没有 storeId → 无法自动重开")
            else:
                log("[存活] 窗口正常（端口 %s）" % _alive)
        except Exception as _e:  # noqa: BLE001
            log("[存活] 复核跳过（%s）" % str(_e)[:100])

    # ★★ 2026-11-27 补：**授权之后必须再确认店铺视图**。
    #   用户当天点出来：「你发现 KLS 你重新授权之后，你并没有切换到 local 的半托管店铺」。
    #   查下来真因不是"没切"，而是整链**从来没有视图校验这一步** ——
    #   `TEMU_PW_VIEW_AUTO` 当时只接在买面单的独立入口 `run_temu_buylabel_api.py` 里，
    #   走 `run_temu_fulfill.py` 整链时完全没人管视图。
    #   视图错了的后果不是报错，是"假错"：mmsos 页被弹回首页，任务把锅记在「授权登录」上
    #   （2026-11-19 KLS 就是这么被误判的）。
    #   ⚠ 2026-11-27 第一版直接 import `run_temu_auth.check_view`，实测报
    #     `cannot import name 'preflight' from 'lib'` —— 那个入口在模块顶层
    #     `from lib import preflight`，而整链里 `lib` 已被解析成 `scripts/power/lib`
    #     （没有 preflight）。⇒ 这里**不导入那个入口**，直接用底层 driver
    #     （`read_store_banner` / `banner_is_half_managed`）+ 自建探针页，零新增依赖。
    if os.environ.get("TEMU_FULFILL_VIEW_CHECK", "1") not in ("0", "false", "False") \
            and str(a.store or "").upper() not in SHEIN_STORES:
        try:
            _is_multi_view = str(a.store or "").strip().upper() in MULTI_VIEW_STORES
            # ★ 视图**每个域各一份**（2026-11-27 实测：us=plain 而 cc=local 同时存在）。
            #   下游订单/导表用的是 us ⇒ 默认只校验并切换 us；`TEMU_FULFILL_VIEW_DOMAIN`
            #   可改成 cc 或 both。
            _doms = {"us": ["us"], "cc": ["cc"], "both": ["us", "cc"]}.get(
                os.environ.get("TEMU_FULFILL_VIEW_DOMAIN", "us").lower(), ["us"])
            for _dom in _doms:
                _vbanner = _probe_store_view(domain=_dom)
                if not _is_multi_view:
                    # ★ 2026-11-27 高危修复：BHY / BEL 只有一个视图（`HYGINIX` / `Elanvoke`），
                    #   顶栏本来就不含 `local` / `半托管`，绝不许触发切换 ——
                    #   否则 `_switch_store_view` 的双写兜底会把 KLS 的 mallid 写进 BHY / BEL！
                    if _vbanner:
                        log("[视图] %s/%s → 单视图店，当前=%s ✓" % (a.store, _dom, _vbanner))
                    else:
                        log("[视图] %s/%s 读不到视图（单视图店，不切换，交给下游）" % (a.store, _dom))
                    continue
                _vok = False
                if _vbanner:
                    try:
                        import auth_temu_driver as _ATD  # noqa: PLC0415
                        _vok = _ATD.banner_is_half_managed(_vbanner)
                    except Exception:  # noqa: BLE001
                        _vok = ("local" in _vbanner.lower()) or ("半托管" in _vbanner)
                if _vok:
                    log("[视图] %s/%s → 半托管 ✓（%s）" % (a.store, _dom, _vbanner))
                    continue
                log("[视图] %s/%s 当前=%s → 不在半托管，**开始切换**"
                    % (a.store, _dom, _vbanner or "读不到"))
                # ★ 2026-11-27 用户令：不是只报，要**真的切**。
                #   切完必须复读确认（`_switch_store_view` 内部就带复读）。
                _sw = False
                if os.environ.get("TEMU_FULFILL_VIEW_SWITCH", "1") not in (
                        "0", "false", "False"):
                    for _want in ("local", "半托管"):
                        if _switch_store_view(_want, log=log, domain=_dom,
                                              store=a.store):
                            _sw = True
                            break
                else:
                    log("[视图] 切换被 TEMU_FULFILL_VIEW_SWITCH=0 关掉")
                if not _sw:
                    log("[视图] ⚠ %s/%s 自动切换没成功 → 下游可能报「授权/权限」类假错，"
                        "需人工在顶栏切到 %s local" % (a.store, _dom, a.store))
        except Exception as _e:  # noqa: BLE001
            log("[视图] 校验跳过（不阻断）：%s" % str(_e)[:120])

    runs = []
    for st in picked:
        name = str(st.get("name") or "")
        fn = STEPS.get(name)
        if not fn:
            soft = step_is_soft(name)
            log("[步骤] %s %s 没有实现（只能是 %s）"
                % (name, "⚠" if soft else "✗", ", ".join(STEPS)))
            runs.append({"name": name, "status": "fail", "why": "no-impl",
                         "soft": soft})
            if not soft:
                break
            continue
        act = gate_write(name, a.confirm)
        if act == "skip":
            log("[步骤] %s ⊘ 跳过（写操作，缺 --confirm）" % name)
            runs.append({"name": name, "status": "skip"})
            continue
        t0 = time.time()
        log("[步骤] %s …" % name)
        try:
            out = fn(ctx, log=log) or {}
        except Exception as ex:  # noqa: BLE001
            dt = round(time.time() - t0, 1)
            # ★ 2026-11-07：默认软 —— 只有结构性问题（库存/拆仓）才停整链。
            soft = step_is_soft(name)
            log("[步骤] %s %s %.1fs %s"
                % (name, "⚠ 失败（不阻断，继续）" if soft else "✗ 结构性问题，停链",
                   dt, str(ex)[:300]))
            runs.append({"name": name, "status": "fail", "why": str(ex)[:300],
                         "soft": soft, "seconds": dt})
            if soft:
                continue     # ★ 中间段失败继续跑，别把最后一步也丢掉
            break
        dt = round(time.time() - t0, 1)
        log("[步骤] %s ✅ %.1fs %s" % (name, dt,
                                     json.dumps(out, ensure_ascii=False)[:220]))
        runs.append({"name": name, "status": "ok", "out": out, "seconds": dt})

    s = summarize(runs)
    # ★ 2026-11-07：软失败不再"悄悄过去"，收尾必须把两件事分开说清楚 ——
    #   ① 有没有单没发成（`soft_failed`，这些已被 report 收进失败 sheet）；
    #   ② 整链是不是真跑完了（`ok`，只看有没有结构性问题把链打断）。
    #   `ok=True` 不等于"今天全发完了"，所以继续返回非 0（42）让调用方看得见。
    if s.get("soft_failed"):
        log("⚠ 以下步骤软失败（整链继续跑完，未完成的单已进失败 sheet 交人工）：%s"
            % " / ".join(s["soft_failed"]))
    print("\n[RESULT] " + json.dumps({"store": a.store, "summary": s,
                                      "out_dir": out_dir}, ensure_ascii=False))
    with open(os.path.join(out_dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump({"store": a.store, "steps": runs, "summary": s,
                   "logs": logs[-200:]}, f, ensure_ascii=False, indent=1)
    log("已存 %s" % os.path.join(out_dir, "run.json"))
    return 0 if (s["ok"] and not s.get("soft_failed")) else 42


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    # ★ 2026-11-09：后台 Job / 重定向到文件时 stdout 被块缓冲 ⇒ 日志要等进程结束才落盘，
    #   主会话监控跑挂的店时看到的是「一行都没有」。强制行缓冲。
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
