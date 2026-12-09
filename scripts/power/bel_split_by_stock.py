# -*- coding: utf-8 -*-
"""bel_split_by_stock.py — 批次按「恒信优先、帕沃尔兜底」拆成两个平台发货 + 缺货待定。

用户口径演进（**以后者为准**）：
    2026-11-05 原话：「根据不带店铺前缀的 sku 去库存跟踪查，优先看这个尺码可用库存》
                     帕沃尔库存， 然后把订单分成两份，因为要去两个平台发货」
    2026-11-06 改口径：「导出文件根据 sku 优先恒信可用库存，其次再是帕沃尔仓库存」
    ⇒ 优先级**反转**：恒信在前、帕沃尔在后。用 `prefer` 参数控制，默认 "HX"。

判据（默认 prefer="HX"，按此顺序落档，任一不满足才往下走）：
    ① **恒信 OMS 可用 > 0** → B 份：恒信 ZOO ⑥美西发
    ② 恒信没有 → **帕沃尔可用 > 0** → A 份：帕沃尔发（仓：加州3仓 / kansas仓）
    ③ 都没有 → C 份「缺货待定」（**不许当有货发出去**）
    ④ BHY / BEL 的 `YOGA-4SetA`（全尺码已开预售）→ D 份「预售」（等补货，本批不发）

    **帕沃尔发货仓的选择（2026-11-13 用户令）**：优先 **加州3仓**，该仓不够整单才退到
    **kansas 仓**；一单只能落一个仓（只有一张面单），两仓合计够但单仓都不够整单 ⇒ 整单进缺货。
    余量按**仓**递减（不是两仓合计递减），否则加州3仓的货会被重复分配、真下单时发不出。

    `prefer="PW"` 时恢复 11-05 的顺序（帕沃尔在前），留作对照/回滚。

三条硬约束（都踩过 / 都会造成超卖或错配）：
    1. **匹配用「整串去品牌前缀」**（BH/BK/BS/BS2/BLA/BEL），
       不能用库存 JSON 里的 `code`/`variant`/`size` —— 那三个字段是**有损拆解**：
       `102104A`→`102104`（丢尾字母）、`6SetA1.1`→`6SetA`（丢版本点）。
       按三字段匹配会漏 6 个 SKU，按整串只漏真没货的。
    2. **同款多单要算总需求**：`204203-4SetC-L` 5 单但帕沃尔只有 2 件
       ⇒ 只能放 2 单进帕沃尔、其余进缺货，否则必然超卖。
    3. **帕沃尔只认发货仓**（加州3仓 / kansas仓）；Temu自动分仓那类不计入可用。
    4. **整单定档**（★ 2026-11-12 用户令：「不能一个订单重复出现多个 sheet」）：
       一单一张面单、一个仓 ⇒ 整单所有行都够才落该仓，装不下就整单进缺货。
       按行分会让同一单同时出现在恒信仓/帕沃尔仓两个 sheet ⇒ 重复买面单、重复发货。

用法：
    python scripts/power/bel_split_by_stock.py --file "<导出订单.xlsx>"
    python scripts/power/bel_split_by_stock.py --file ... --out out/split.json --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_WS = os.path.dirname(os.path.dirname(_HERE))

#: 库存快照（看板产出，与 temu-goods-onsale / temu-bottom-stock-sync 同源）
PW_JSON = os.path.join(_WS, "temu-admin", "public", "data", "pw-stock.json")
LX_JSON = os.path.join(_WS, "temu-admin", "public", "data", "linxing-stock.json")

#: 可发货的帕沃尔仓（Temu自动分仓/其它虚拟仓不算可用）
PW_SHIP_WH = ("加州3仓", "kansas仓")

#: 恒信那份的发货仓（领星 OMS 里的仓名）
HX_WAREHOUSE = "ZOO WAREHOUSE ⑥美西"

#: 组名（★ 2026-11-12 新增 D=预售，用户令：「BHY 和 BEL 的 YOGA-4SetA 所有尺码开了预售，
#:   加一个放预售订单的 sheet-D」；次日口径：「从明天出现的预售款收录到预售 sheet 中」，
#:   随后又定了「203311-4SetA 删除收录」）。
#: `PRESALE` 收**整单全是预售款**的单（不再走 A/B，也不进缺货）——预售＝等补货，本批不发。
GROUPS = ("HOLD_SKU", "PRESALE15", "PRESALE", "PW", "HX", "MISS")

#: 预售款（去品牌前缀后的 `款号-套数`，不含尺码；大小写按 `norm_sku` 的大写口径）
#: ★ 2026-11-12 用户二次口径：「203311-4SetA 删除收录」。
#: ★ 2026-11-18 用户三次口径：「YOGA 现在只剩 YOGA-XXL 在开预售」
#:   ⇒ YOGA-4SetA **不再全尺码收录**，挪到下面的 `PRESALE_SIZE_KEYS`（仅 XXL）。
#:   保留空元组而不是删常量：调用方/文档都按「全尺码名单」理解它。
#: ★ 2026-11-19 用户令：预售口径**改用面板**（`load_presale_panel`），
#:   下面这份手工名单退化成「补录/兜底」—— 面板读不到或面板还没同步时仍按它判。
PRESALE_KEYS = ()

#: ★ 2026-11-18 用户令（当日四次收敛后的最终名单）：
#:   「YOGA 现在只剩 YOGA-XXL 在开预售」「已开预售：204207-4SetA-XL **和 XXL**」
#:   「103902-2B-XL」
#:   ⇒ 按**尺码**收录，只有点名的尺码进 D 组，同款其它尺码照常走 A/B/C
#:     （否则一个尺码开预售会把有现货的尺码也扣住不发）。
#:   值里的尺码用 `norm_sku` 的大写口径（XXL / XL / L / M / S）。
PRESALE_SIZE_KEYS = {
    "YOGA-4SETA": ("XXL",),
    "204207-4SETA": ("XL", "XXL"),
    #: ★ 2026-11-18 用户令：「207213-L/XL/XXL 这三个尺码已开预售」。
    #:   库存侧实测只有 `207213-4SetA`（无 3SetA 变体），故按 `207213-4SETA` 收录；
    #:   S / M 照常走 A/B/C。
    "207213-4SETA": ("L", "XL", "XXL"),
    #: ⚠ 现有库存数据里 103902 只有 `4B / 8B / 4SetA`，**没有 `2B`**；
    #:   规则按用户原话落上，平台侧一旦出现 2B 变体即生效（要改成 4B/8B 只改这里）。
    "103902-2B": ("XL",),
}

#: 只有这两家店开过预售（BHY / BEL 是 TEMU 半托管店，其余店不许落 D 组）
#: ★ 2026-11-19：面板里如果**别的店**也有「预售中」，那家店自动并进来（见 `presale_stores()`），
#:   例如 KinglamanSport 2026-11-19 就有 5 个尺码在预售中。
PRESALE_STORES = ("BHY", "BEL")


# ---------------------------------------------------------------- 预售口径：读面板
#: ★ 2026-11-19 用户令：「发货前去 https://mgltemu.us.ci/#/product/stock-track 链接，
#:   查看哪些款号-货号已开预售，然后把这些订单在拆仓时，就直接收录在预售 sheet 和 15天预售 sheet」。
#:
#: 为什么改成读面板而不是继续手写名单：手写名单（`PRESALE_SIZE_KEYS`）每天都在跟后台漂移
#: —— 运营在 TEMU 后台开/关预售，代码里不知道，只能等人喊一句改一次。
#: 面板 `presale-watch.json` 里的 TEMU 行是**后台实读**（goods/list → skc/pageQuery）出来的
#: `店 + 款号 + 尺码 + status`，`status == "预售中"` 就是「已开预售」的权威口径。
#:
#: 取数优先级（**本地产物优先**，避免 04:00 无头批里卡网络）：
#:   ① 本地构建产物 `temu-admin/public/data/presale-watch.json`（48 小时内）
#:   ② 线上 `https://mgltemu.us.ci/data/presale-watch.json`（本地过期/缺失时兜底，10s 超时）
#:   ③ 都拿不到 → 返回 `{}`，`is_presale()` 退回手工名单（宁可按老口径扣住，也不许把预售单发出去）
PANEL_URL = "https://mgltemu.us.ci/data/presale-watch.json"
PANEL_JSON = os.path.join(_WS, "temu-admin", "public", "data", "presale-watch.json")
#: 本地产物多久算新鲜（秒）。面板每天 11:00 左右重建；04:00 的批用昨天的产物是正常的。
PANEL_FRESH_SEC = 48 * 3600
PANEL_CACHE: dict | None = None
PANEL_META: dict = {}


def _norm_panel(raw: dict) -> dict:
    """面板 json → `{店: {款号: set(尺码)}}`（纯函数，可单测）。

    只收 `platform == "TEMU"` 且 `status == "预售中"` 的行；
    `code` 去掉店名/品牌前缀（`BEL-202504-5SetA` → `202504-5SETA`），尺码统一大写。
    SHEIN 店的「已清零」不是预售，一律不收（SHEIN 半托管没有预售）。
    """
    out: dict = {}
    for it in ((raw or {}).get("items") or []):
        try:
            if str(it.get("platform") or "").strip().upper() != "TEMU":
                continue
            if str(it.get("status") or "").strip() != "预售中":
                continue
            store = str(it.get("store") or "").strip().upper()
            code = brand_tail(norm_sku(it.get("code") or ""))
            size = str(it.get("size") or "").strip().upper()
            if not (store and code and size):
                continue
            out.setdefault(store, {}).setdefault(code, set()).add(size)
        except Exception:  # noqa: BLE001
            continue
    return out


def _panel_restock_date(v) -> str:
    """把面板里的补货日期归一成 `YYYY-MM-DD`（兼容两种格式）；解析不出返回 ""。

    ★★ 2026-11-27 实测：面板 `items[].date` **格式不统一**，
      同一份文件里混着两类：
        · `"2026-11-30"`                —— 人工/新逻辑写的
        · `1795795199999`               —— **毫秒时间戳**（运营从后台直接透传的）
      原来只按 `%Y-%m-%d` 解析，时间戳那 35 条全被判成「未知」，
      于是「7 天 / 15 天」分不开（都落进 >15天/未知 桶）。
      实测换算：1795795199999 → 2026-11-27（gap 0 天）符合预期。
    """
    s = str(v or "").strip()
    if not s:
        return ""
    # 毫秒/秒时间戳（纯数字）
    if s.isdigit():
        try:
            n = int(s)
            if n > 10 ** 11:          # 毫秒
                n //= 1000
            import datetime as _dt  # noqa: PLC0415
            return _dt.datetime.fromtimestamp(n).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            return ""
    # 常见的字符串日期
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            import datetime as _dt  # noqa: PLC0415
            return _dt.datetime.strptime(s[:19], fmt).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            continue
    return ""


def panel_presale_buckets(panel_raw: dict | None = None,
                          today: str = "") -> dict:
    """把面板里 TEMU「预售中」的行按**补货日期距今天数**分成 7 天 / 15 天 / 更久（纯函数）。

    返回 `{"7天": {...}, "15天": {...}, "更久": {...}}`，每项形如
    `{店: {款号: set(尺码)}}`，与 `_norm_panel()` 同构，便于直接喂给拆仓。

    分档口径（用户 2026-11-27 问「7天/15天预售 sheet」时的期望）：
      · `gap <= 7`  → **7天**
      · `8 <= gap <= 15` → **15天**
      · `gap > 15` 或日期解析不出 → **更久**
    `today` 缺省＝今天（本地时区）。解析不出日期的仍保留在「更久」里，
    **不会丢单**（宁可按更久处理，也不把预售的货当现货发出去）。
    """
    import datetime as _dt  # noqa: PLC0415

    raw = panel_raw
    if raw is None:
        try:
            p = Path(PANEL_JSON)
            raw = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except Exception:  # noqa: BLE001
            raw = {}
    try:
        base = (_dt.datetime.strptime(today, "%Y-%m-%d").date() if today
                else _dt.date.today())
    except ValueError:
        base = _dt.date.today()

    out = {"7天": {}, "15天": {}, "更久": {}}
    for it in ((raw or {}).get("items") or []):
        try:
            if str(it.get("platform") or "").strip().upper() != "TEMU":
                continue
            if str(it.get("status") or "").strip() != "预售中":
                continue
            store = str(it.get("store") or "").strip().upper()
            code = brand_tail(norm_sku(it.get("code") or ""))
            size = str(it.get("size") or "").strip().upper()
            if not (store and code and size):
                continue
            ds = _panel_restock_date(it.get("date"))
            gap = None
            if ds:
                try:
                    gap = (_dt.datetime.strptime(ds, "%Y-%m-%d").date() - base).days
                except ValueError:
                    gap = None
            if gap is not None and gap <= 7:
                k = "7天"
            elif gap is not None and gap <= 15:
                k = "15天"
            else:
                k = "更久"
            out[k].setdefault(store, {}).setdefault(code, set()).add(size)
        except Exception:  # noqa: BLE001
            continue
    return out


def load_presale_panel(force: bool = False) -> dict:
    """已开预售的面板数据 `{店: {款号: set(尺码)}}`；拿不到 → `{}`（调用方退回手工名单）。"""
    global PANEL_CACHE, PANEL_META
    if PANEL_CACHE is not None and not force:
        return PANEL_CACHE
    raw, src = None, ""
    try:
        p = Path(PANEL_JSON)
        if p.exists() and (time.time() - p.stat().st_mtime) <= PANEL_FRESH_SEC:
            raw, src = json.loads(p.read_text(encoding="utf-8")), "本地产物"
    except Exception:  # noqa: BLE001
        raw = None
    if raw is None:
        try:
            import urllib.request  # noqa: PLC0415
            req = urllib.request.Request(PANEL_URL, headers={
                "User-Agent": "Mozilla/5.0", "Referer": "https://mgltemu.us.ci/"})
            with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310
                raw, src = json.loads(r.read().decode("utf-8")), "线上"
        except Exception as e:  # noqa: BLE001
            raw, src = None, "不可用(%s)" % str(e)[:60]
    panel = _norm_panel(raw) if isinstance(raw, dict) else {}
    PANEL_META = {"source": src or "不可用", "generatedAt": (raw or {}).get("generatedAt", "")
                  if isinstance(raw, dict) else "", "stores": {k: sum(len(v) for v in vs.values())
                                                               for k, vs in panel.items()}}
    PANEL_CACHE = panel
    return panel


def _panel_seg(store: str) -> dict:
    """按店取面板里的 `{款号: set(尺码)}`；店名大小写不敏感（面板里是 `KinglamanSport` 这种驼峰）。"""
    panel = load_presale_panel()
    st = str(store or "").strip().upper()
    if not st:
        return {}
    seg = panel.get(st)
    if seg is not None:
        return seg
    for k, v in panel.items():
        if str(k).strip().upper() == st:
            return v or {}
    return {}


def presale_stores() -> tuple:
    """哪些店要出「预售」sheet：手工名单店 ∪ 面板里有「预售中」的店（纯函数+读取面板）。"""
    s = {str(x).strip().upper() for x in PRESALE_STORES}
    s |= set(load_presale_panel().keys())
    return tuple(sorted(x for x in s if x))

#: ★ 2026-11-15 用户令：「BE 店铺的库存只在帕沃尔仓，在恒信领星发货直接跳过」
#:   ⇒ 拆仓时**不查恒信**（sides 只剩帕沃尔），整单装不下帕沃尔单仓就进缺货交人工。
#:   为什么必须写死：BE 的平台 SKU 去掉 `BE-` 前缀后（`T3038-1B-L`）**也能在恒信库存里命中**，
#:   按默认「恒信优先」会把 BE 的单分到恒信仓 ⇒ 那张表是错的（BE 在恒信根本没有货）。
PW_ONLY_STORES = ("BE",)


def presale_desc() -> str:
    """给人看的「当前哪些款/尺码算预售」（写进 D 组行的 why，避免口径藏在代码里）。

    ★ 2026-11-19 起口径来自**面板**（已开预售），手工名单只作补录 ⇒ 描述里两个来源都写清，
    并带上面板数据时间，人工一看就知道这张表是按哪一刻的预售状态判的。
    """
    panel = load_presale_panel()
    parts = []
    for st in sorted(panel):
        seg = panel.get(st) or {}
        if not seg:
            continue
        parts.append("%s %s" % (st, "、".join(
            "%s-%s" % (code, "/".join(sorted(sizes))) for code, sizes in sorted(seg.items()))))
    manual = ["%s 全尺码" % k for k in PRESALE_KEYS]
    manual += ["%s 仅 %s" % (k, "/".join(v)) for k, v in PRESALE_SIZE_KEYS.items()]
    txt = "面板已开预售：%s" % ("；".join(parts) or "-")
    if PANEL_META.get("generatedAt"):
        txt += "（面板数据 %s，来源%s）" % (PANEL_META["generatedAt"], PANEL_META.get("source") or "")
    if manual:
        txt += "；手工补录：%s" % " / ".join(manual)
    if not panel:
        txt += "；⚠ 面板读不到，本批只按手工名单判"
    return txt


# ---------------------------------------------------------------- 15 天预售（长时效）
#: 用户 2026-11-19：「已开 15 天预售款号-尺码数据库」→ 单独一组，发货表里单独一张 sheet。
#: 数据在 config/temu_presale_15d.json（改名单只改 JSON，不动代码）。
_CFG15_PATH = Path(_WS) / "config" / "temu_presale_15d.json"
_CFG15_CACHE: dict | None = None


def load_presale15(force: bool = False) -> dict:
    """{店(大写): {款号大写: set(尺码)}}；文件缺失/解析失败返回 {}（不影响主流程）。"""
    global _CFG15_CACHE
    if _CFG15_CACHE is not None and not force:
        return _CFG15_CACHE
    out: dict = {}
    try:
        raw = json.loads(_CFG15_PATH.read_text(encoding="utf-8"))
        for store, styles in (raw.get("by_store") or {}).items():
            seg = out.setdefault(str(store).strip().upper(), {})
            for style, sizes in (styles or {}).items():
                seg[str(style).strip().upper()] = {str(s).strip().upper() for s in (sizes or [])}
    except Exception:  # noqa: BLE001
        out = {}
    _CFG15_CACHE = out
    return out


def _size_of_sku(k: str, style: str) -> str:
    """从规范化后的 SKU 里取尺码（纯函数）。

    ⚠ 2026-11-19 踩过：调用方常传**不带尺码**的货号（`BHY-204203-4SetC`），此时
    `k == style` ⇒ 原来算出 size="" ⇒ 一律 False，锁定/预售判定全失效。
    兜底：货号本身以尺码结尾（`103902-2B` 的 `2B`、`N204003-4B` 的 `4B`）时取那一段。
    """
    if len(k) > len(style) and k.startswith(style + "-"):
        return k[len(style) + 1:].strip().upper()
    tail = k.rsplit("-", 1)[-1].strip().upper() if "-" in k else ""
    return tail if tail in _SIZEISH else ""


#: 能被当成「尺码」的段（S/M/L/XL/XXL/2B/4B/5SetA 这种套数也算，交给调用方的名单去判）
_SIZEISH = {"S", "M", "L", "XL", "XXL", "XXXL", "XS", "XXS",
            "2B", "3B", "4B", "5B", "6B", "8B", "1B", "1W"}


def is_presale15(key: str, store: str = "") -> bool:
    """这个 SKU 是不是「已开 15 天预售」的（纯函数，只按 config/temu_presale_15d.json）。

    传完整 SKU（`BHY-204203-4SetC-L`）或只传货号（`BHY-204203-4SetC`）都可以：
    只传货号时，只要该款号**有任何**被点名的尺码就算锁定（清库存这种整款动作宁可不做）。
    """
    cfg = load_presale15()
    seg = cfg.get(str(store or "").strip().upper()) or {}
    if not seg:
        return False
    k = brand_tail(norm_sku(key))
    for style, sizes in seg.items():
        if not (k == style or k.startswith(style + "-")):
            continue
        if k == style:
            return True                      # 只给了货号 ⇒ 整款算锁定
        size = _size_of_sku(k, style)
        return str(size).strip().upper() in {str(s).strip().upper() for s in sizes}
    return False


# ---------------------------------------------------------------- 不发货 SKU（2026-12-09）
#: 用户 2026-12-09 令：102105-3BGR-XXL 单独一张 sheet、标记店铺、**不下单发货**，
#: 以后发货总链都这么处理。数据在 config/temu_hold_skus.json（改名单只改 JSON）。
#: ★ 不分店铺：只要 SKU 命中款号+尺码就收录（品牌前缀 BHY-/BS-/BD-/BK- 一律忽略）。
_HOLD_PATH = Path(_WS) / "config" / "temu_hold_skus.json"
_HOLD_CACHE: list | None = None


def load_hold_skus(force: bool = False) -> list:
    """`[{"style": "102105-3BGR", "sizes": ["XXL"]}]`；文件缺失/坏掉返回 []（不影响主流程）。"""
    global _HOLD_CACHE
    if _HOLD_CACHE is not None and not force:
        return _HOLD_CACHE
    out = []
    try:
        raw = json.loads(_HOLD_PATH.read_text(encoding="utf-8"))
        for it in raw.get("items") or []:
            style = str(it.get("style") or "").strip().upper()
            if not style:
                continue
            sizes = {str(s).strip().upper() for s in (it.get("sizes") or [])}
            out.append({"style": style, "sizes": sizes})
    except Exception:  # noqa: BLE001
        out = []
    _HOLD_CACHE = out
    return out


def is_hold_sku(key: str) -> bool:
    """这个 SKU 是否命中「不发货」名单（纯函数）。

    传完整 SKU（`BHY-102105-3BGR-XXL`）或去前缀的货号（`102105-3BGR-XXL`）都可以。
    款号段匹配（`102105-3BGR`，忽略品牌前缀），再按尺码收窄；
    名单里 sizes 为空 = 该款号全尺码都拦。
    """
    items = load_hold_skus()
    if not items:
        return False
    k = brand_tail(norm_sku(key))
    for it in items:
        style = it["style"]
        if not (k == style or k.startswith(style + "-")):
            continue
        if not it["sizes"]:          # 空尺码 = 整款拦
            return True
        size = _size_of_sku(k, style)
        if str(size).strip().upper() in it["sizes"]:
            return True
    return False


def presale15_desc(store: str = "") -> str:
    """给人看的「15 天预售名单」；给 store 就只列那家店。"""
    cfg = load_presale15()
    stores = [str(store).strip().upper()] if store else list(cfg)
    parts = []
    for st in stores:
        for style, sizes in (cfg.get(st) or {}).items():
            parts.append("%s %s 仅 %s" % (st, style, "/".join(sorted(sizes))))
    return "；".join(parts) or "-"



def is_presale(key: str, store: str = "") -> bool:
    """这个 SKU 是不是「已开预售」的。

    判据（★ 2026-11-19 用户令：以面板为准）：
      ① **面板**（`presale-watch.json` 的 TEMU「预售中」行）命中 → True；
      ② 面板读不到，或面板还没同步到刚开的款 → 退回手工补录名单
         （`PRESALE_KEYS` 全尺码 / `PRESALE_SIZE_KEYS` 点名尺码，只对 BHY/BEL 生效）。
    店不在 `presale_stores()` 里一律 False —— 宁可不进 D 组，也不许把别的店单子标成预售。
    """
    st = str(store or "").strip().upper()
    if not st:
        return False
    k = brand_tail(norm_sku(key))
    seg = _panel_seg(st)
    for style, sizes in seg.items():
        if not (k == style or k.startswith(style + "-")):
            continue
        size = k[len(style) + 1:] if len(k) > len(style) else ""
        if str(size).strip().upper() in sizes:
            return True
    if st not in PRESALE_STORES:
        return False
    if any(k == p or k.startswith(p + "-") for p in PRESALE_KEYS):
        return True
    for p, sizes in PRESALE_SIZE_KEYS.items():
        if not (k == p or k.startswith(p + "-")):
            continue
        size = k[len(p) + 1:] if len(k) > len(p) else ""
        return str(size).strip().upper() in {str(s).strip().upper() for s in sizes}
    return False

#: 跨系统对码要去掉的品牌前缀（同一款可能挂 BH/BK/BS/BS2/BLA，平台侧是 BEL）
#: ★ 2026-11-06 修（BHY 店 438 单全被判缺货）：白名单里少了**店铺自己的前缀** `BHY`/`BEL` 之外的
#:   `BHY-` 当店侧 SKU 出现时（如 `BHY-203311-4SetA-M`），库存里叫 `BS2-203311-4SetA-M`；
#:   前缀没去掉 ⇒ 键变成 `BHY-203311-4SETA-M`，两边都查不到 ⇒ 全判缺货。
#:   现把两家店的前缀都收进来（BHY/BEL 是店，BH/BK/BS/BS2/BLA 是仓侧品牌）。
#: ★ 2026-11-11 修（BD 店 114 行全被判缺货）：SHEIN 侧导出的 SKU 带**店名前缀**
#:   `BD-202504-5SetE-S` / `BAN-204605-3BHP-M`，库存里叫 `BS-202504-5SetE-S` /
#:   `BK-...`；白名单没有 BD/BAN ⇒ 键带上店名 ⇒ 两边都查不到 ⇒ 整店判缺货（BD 実测 66/114
#:   行其实有货）。把这两家店的店名前缀也收进来。
#: ★ 2026-11-13 追加 BE：BE 店（帕沃尔 1640478289）的平台上架 SKU 带店名前缀 `BE-GT3038-1B-L`，
#:   库存侧是 `BK-/BH-/BS-…` 或裸 `GT3038-1B-L`；不去掉 `BE-` 就永远对不上 ⇒ 全店判缺货。
_BRAND = re.compile(r"^(BH|BK|BS2|BS|BLA|BEL|BHY|BD|BAN|BE2|BE)-", re.I)

#: ★ 2026-11-13 真机（BE 店两单全判缺货）：平台 SKU 的款号多一个首字母 **G** ——
#:   SHEIN 侧 `BE-GT3038-1B-L`，帕沃尔库存侧 `BE2-T3038-1B-S`（`T3038`）。
#:   用户 2026-11-11 口径本来就是「前缀和款号写法不完全一样也能对上」，
#:   所以这里再放宽一层：**款号首字母 G 可有可无**（`GT3038` ↔ `T3038`）。
#:   只动款号的第一段，不动套数/尺码。
_G_PREFIX = re.compile(r"^G(?=[A-Z])", re.I)


def strip_leading_g(key: str) -> str:
    """款号首字母 G 去掉（纯函数）：`GT3038-1B-L` → `T3038-1B-L`；不是这形状就原样返回。"""
    parts = str(key or "").split("-")
    if not parts:
        return str(key or "")
    head = parts[0]
    if len(head) > 2 and _G_PREFIX.match(head) and head[1:].isalnum():
        rest = head[1:]
        if any(ch.isdigit() for ch in rest):
            parts[0] = rest
    return "-".join(parts)


def add_leading_g(key: str) -> str:
    """款号首字母加 G（纯函数）：`T3038-1B-L` → `GT3038-1B-L`（给索引登记用）。"""
    parts = str(key or "").split("-")
    if not parts:
        return str(key or "")
    head = parts[0]
    if len(head) >= 4 and head[0].isalpha() and any(ch.isdigit() for ch in head) \
            and not _G_PREFIX.match(head):
        parts[0] = "G" + head
    return "-".join(parts)

#: 变体名**末尾的纯数字段（可含点）**。
#: ★ 2026-11-06 用户口径：「有些款号是 104102-1B1、1091-1B1，这个变体带数字 1、2、1.1，
#:   你去查库存的时候可以把数字去掉查库存，这是我上链接的命名问题」
#:   即平台上架时给变体加了 1 / 2 / 1.1 后缀，库存里还是 `1B` / `6SetA`。
#:   规则只削**末尾**数字，`1B`、`6SetA`、`10SetA` 里的数字不动。
_TAIL_DIGITS = re.compile(r"[\d.]+$")


def norm_sku(s: str) -> str:
    """去店铺/品牌前缀并大写 —— 跨系统唯一可信的对码键（纯函数）。"""
    return _BRAND.sub("", str(s or "").strip().upper())


def relax_sku(key: str) -> str:
    """把变体末尾的纯数字段去掉（纯函数）：`104102-1B2-L` → `104102-1B-L`。

    只对 `CODE-VARIANT-SIZE` 三段式生效；削不干净（削完变空）就原样返回，绝不猜。
    """
    parts = str(key or "").split("-")
    if len(parts) != 3:
        return str(key or "")
    code, var, size = parts
    v2 = _TAIL_DIGITS.sub("", var)
    return "%s-%s-%s" % (code, v2 or var, size)


#: 品牌前缀的形状：字母开头、总长 ≤5、可带数字（BH / BK / BS / BS2 / BLA / BEL / BHY / BD / BAN）。
#: 排除 `5SetA`（数字开头）、`H103902`（6 位，是**款号**不是品牌）。
_SEG_BRAND = re.compile(r"^[A-Z][A-Z0-9]{0,4}$")


def brand_tail(key: str) -> str:
    """**去掉品牌/店铺前缀**，只留 `款号-套数(变体)-尺码`（纯函数）。

    ★ 2026-11-11 用户口径：「品牌前缀和库存前缀都忽略，主要后面的款号-套数(变体)-尺码
      对上就可以了」。订单侧是店名前缀（`BD-202504-5SetE-S`），库存侧是品牌前缀
      （`BS-` / `BK-` / `BH-` / `BS2-` / `BLA-`），两边前缀**从来不相等** ⇒ 按整串对
      必然全判缺货（BD 店 114 行就是这么全灭的）。
    实现：先剔空段（库存里存在 `-BH-H103903-2B-XL` 这种前导横线），
    首段是品牌形状时丢掉它，其余原样（**不改款号/套数/尺码**）。
    """
    parts = [p for p in str(key or "").upper().split("-") if p]
    if len(parts) >= 4 and _SEG_BRAND.match(parts[0]):
        return "-".join(parts[-3:])
    return "-".join(parts)


def resolve(idx: dict, key: str):
    """在索引里找 `key`（纯函数）→ `(实际命中的键, 命中方式)`；找不到返回 `(key, "")`。

    命中方式：`""`=整串精确；`"prefix"`=去品牌前缀后命中；`"digits"`=再去变体末尾数字。
    查找顺序**精确优先**，退化只在精确查不到时用：
      ① 整串精确键（保留原来的行为，BH/BK/BS 各算各的）
      ② 去品牌前缀后的 `款号-套数-尺码`
      ③ ②再去变体末尾数字（`104102-1B2` → `104102-1B`）
    """
    if idx.get(key):
        return key, ""
    t = brand_tail(key)
    if t and t != key and idx.get(t):
        return t, "prefix"
    for cand in (t or key, key):
        rk = relax_sku(cand)
        if rk and rk != cand and idx.get(rk):
            return rk, "digits"
    return key, ""


def build_index(items: list, fields: tuple, wh_filter: tuple = (),
                relaxed: bool = False) -> dict:
    """按「去前缀整串」建索引（纯函数）。`wh_filter` 非空时只收这些仓。

    `relaxed=True` 时**额外**按「变体末尾去数字」再登记一份（用户 2026-11-06 口径：
    平台上架给变体加了 1/2/1.1 后缀，库存里没有）。精确键优先级更高，查的时候先查精确。
    """
    idx: dict = {}
    for it in items or []:
        if wh_filter and str(it.get("wh") or "") not in wh_filter:
            continue
        seen_keys = set()
        for f in fields:
            v = it.get(f)
            if not v:
                continue
            k = norm_sku(v)
            # ★ 2026-11-05 修（真机被用户抓到）：同一行 `sku` 与 `name` 往往是**同一个字符串**，
            #   两字段都收 ⇒ 同一行进列表两次 ⇒ 库存**算成双倍**。
            #   实测 `203304-4SetA-S` 帕沃尔只有 4 件，却报 8 件（BS 1 + BH 3，各自 ×2），
            #   于是这单明明「只在 kansas 才有货」却被判「加州3仓有货」。
            #   同一行内只登记一次。
            keys = [k]
            # ★ 2026-11-11：同时登记「去品牌前缀」的键（用户口径：前缀忽略）。
            #   精确键仍优先（`resolve()` 先查整串），这里只是让跨前缀的同一款能对上。
            bt = brand_tail(k)
            if bt and bt != k:
                keys.append(bt)
            if relaxed:
                rk = relax_sku(k)
                if rk and rk != k:
                    keys.append(rk)
            # ★ 2026-11-13：款号首字母 G 的两个方向都登记（`T3038` ↔ `GT3038`）
            gt = strip_leading_g(k)
            if gt and gt != k:
                keys.append(gt)
            ga = add_leading_g(k)
            if ga and ga != k:
                keys.append(ga)
            for kk in keys:
                if kk in seen_keys:
                    continue
                seen_keys.add(kk)
                idx.setdefault(kk, []).append(it)
    return idx


def _pw_by_wh(rows: list) -> dict:
    """把某 SKU 的帕沃尔行按仓汇总（纯函数）→ {"加州3仓": 4, "kansas仓": 3}。"""
    out: dict = {}
    for x in rows or []:
        w = str(x.get("wh") or "")
        out[w] = out.get(w, 0) + int(x.get("stock") or 0)
    return out


def variant_missing(key: str, all_keys: set) -> str:
    """判断「这个 SKU 的变体在库存里根本不存在」还是「存在但没货」（纯函数）。

    ★ 2026-11-06 真机：BHY 275 单缺货里有 240 单是 `BHY-202504-10SetA-*` ——
      全库只有 `202504-5SetA/5SetB/5SetE`，**没有任何 10Set 变体**。
      这不是缺货，是上链接时变体名写错了（或上了新变体但没入库），
      和「有货但被前面的单分完」处理方式完全不同，必须分开报。

    做法：把 key 拆成 `CODE-VARIANT-SIZE`，保留 CODE 与 SIZE，看库存里有没有
    同 CODE 同 SIZE 的**其它变体**。有 → 返回那些变体名（提示"是不是命名错了"）。
    没有 → 返回空串（真的是个陌生款）。
    """
    parts = str(key or "").split("-")
    if len(parts) != 3:
        return ""
    code, var, size = parts
    sibs = []
    for k in all_keys or ():
        p = str(k).split("-")
        if len(p) != 3:
            continue
        if p[0] == code and p[2] == size and p[1] != var:
            sibs.append(p[1])
    if not sibs:
        return ""
    uniq = sorted(set(sibs))
    return "%s（同款同码库存里只有 %s）" % (var, "/".join(uniq[:4]))


def allocate(orders: list, pw_idx: dict, lx_idx: dict, prefer: str = "HX",
             store: str = "") -> dict:
    """把订单分到 A(帕沃尔)/B(恒信)/C(缺货)，**按 SKU 汇总需求防超卖**（纯函数）。

    orders: [{"ord","sku","qty"}]（已按优先级排好序，先到先得）
    prefer: 先查哪个源 —— `"HX"`（默认，用户 2026-11-06 口径：恒信优先）或 `"PW"`（旧口径）。
       ⚠ `store` ∈ `PW_ONLY_STORES`（BE）时 **只查帕沃尔**，`prefer` 不生效。
    返回 {"PW": [...], "HX": [...], "MISS": [...]}；每项带 `why` 说明落档原因。

    ★ 2026-11-06 改（用户原话「导出文件根据 sku 优先恒信可用库存，其次再是帕沃尔仓库存」）：
      优先级从「帕沃尔优先」反转成「恒信优先」。`prefer` 控制，默认 "HX"。
      对 `204203-4SetC-L` 这类两边都只有 1~2 件的单，反转后落档结果会变
      （原来进帕沃尔，现在进恒信），**不是 bug**。

    ★ 2026-11-05 修：`rec["wh"]` 必须是**真有货的那个仓**，不能一律写「加州3仓」。
      实测 `203304-4SetA-S` 帕沃尔加州3仓 stock=0（只有 transit=69 在途）、
      kansas仓才有 4 件；原来写死加州3仓 ⇒ 真下单会因「仓里没货」失败/发错仓。
      取仓顺序：加州3仓 有货 → 加州3仓；否则 kansas仓 有货 → kansas仓；
      两边都有 → 仍按「加州3仓」优先（用户口径：帕沃尔仓不变）。
    """
    if prefer not in ("HX", "PW"):
        raise ValueError("prefer 只能是 HX 或 PW，收到 %r" % (prefer,))
    want: dict = {}
    for o in orders:
        want.setdefault(norm_sku(o["sku"]), 0)
        want[norm_sku(o["sku"])] += int(o.get("qty") or 1)

    # ★ 2026-11-06：先查**精确键**，查不到再退化成「变体去尾数字」的键。
    #   用户口径：「104102-1B1 / 1091-1B1 这种变体带 1、2、1.1，查库存时把数字去掉查」。
    #   退化命中要留痕（`matched_key`），否则后面排查会以为库存源里真有原名。
    def _resolve(k: str):
        """精确 → 去品牌前缀 → 去尾数字（用户 2026-11-11：前缀忽略，只对 款号-套数-尺码）。"""
        if pw_idx.get(k) or lx_idx.get(k):
            return k, ""
        for idx in (pw_idx, lx_idx):
            rk, how = resolve(idx, k)
            if how:
                return rk, how
        return k, ""

    resolved = {k: _resolve(k) for k in want}
    left_pw, left_hx, left_wh = {}, {}, {}
    for k in want:
        rk = resolved[k][0]
        left_pw[k] = sum(int(x.get("stock") or 0) for x in (pw_idx.get(rk) or []))
        left_hx[k] = sum(float(x.get("avail") or 0) for x in (lx_idx.get(rk) or []))
        # ★ 2026-11-13 用户令：「帕沃尔仓时优先选加州3仓的库存，没货选 Kansas 仓」。
        #   按**仓**记余量（以前只记两仓合计 ⇒ 加州3仓 1 + kansas 1 的 SKU 会被判「可分 2」
        #   并落到一个 `wh=""` 的单上，真下单时又不知道该发哪个仓）。
        by_wh = _pw_by_wh(pw_idx.get(rk) or [])
        left_wh[k] = {w: int(by_wh.get(w) or 0) for w in PW_SHIP_WH}

    out = {"HOLD_SKU": [], "PRESALE15": [], "PRESALE": [], "PW": [], "HX": [], "MISS": []}

    def _pw_wh_for(need: dict) -> str:
        """整单能不能从**同一个**帕沃尔发货仓发出；能就返回仓名（加州3仓优先）。

        顺序就是 `PW_SHIP_WH`：`加州3仓` → `kansas仓`。两仓合计够、但单仓都不够整单 ⇒ 返回 ""
        （一单只有一张面单，不能跨仓拼）。
        """
        for w in PW_SHIP_WH:
            if all((left_wh.get(k, {}) or {}).get(w, 0) >= q for k, q in need.items()):
                return w
        return ""

    def _why_tag(matched):
        """命中方式 → 给人看的短语（`matched_key` 只放键，别把说明塞进去）。"""
        return {"prefix": "［去品牌前缀 %s 命中］",
                "digits": "［去数字 %s 命中］"}.get(matched, "［%s 命中］")

    def _take_pw(o, k, q, rk, matched, wh=""):
        """落帕沃尔（返回 rec）—— 调用前已确认该仓余量 >= q。"""
        left_pw[k] = left_pw.get(k, 0) - q
        if wh and left_wh.get(k):
            left_wh[k][wh] = left_wh[k].get(wh, 0) - q
        rec = dict(o, key=k)
        if matched:
            rec["matched_key"] = rk
            rec["matched_by"] = matched
        by_wh = _pw_by_wh(pw_idx.get(rk) or [])
        rec["why"] = "帕沃尔可分 %d → 分配后余 %d（%s%s）%s" % (
            left_pw[k] + q, left_pw[k],
            "/".join("%s=%d" % (w, n) for w, n in by_wh.items()) or "-",
            ("，本次发 %s" % wh) if wh else "",
            (_why_tag(matched) % rk) if matched else "")
        rec["wh"] = wh
        return rec

    def _take_hx(o, k, q, rk, matched):
        """落恒信（返回 rec）—— 调用前已确认 hx_left >= q。"""
        left_hx[k] = left_hx.get(k, 0) - q
        rec = dict(o, key=k)
        if matched:
            rec["matched_key"] = rk
            rec["matched_by"] = matched
        rec["why"] = "恒信可分 %.0f → 分配后余 %.0f%s" % (
            left_hx[k] + q, left_hx[k],
            (_why_tag(matched) % rk) if matched else "")
        rec["wh"] = HX_WAREHOUSE
        return rec

    # ★ 2026-11-12 用户令（新口径，本文件的分配单元因此**从 SKU 行改成订单**）：
    #   「这一步加一步拆分完后，把恒信仓、帕沃尔仓、缺货三个 sheet 去重，
    #     不能一个订单重复出现多个 sheet」。
    #   为什么必须整单定档：一单只有**一张面单、一次发货**。旧逻辑按行分，
    #   一单两个 SKU 会出现「这行进恒信、那行进帕沃尔」⇒ 同一单同时出现在 hx.txt 与
    #   pw.txt、同时出现在「恒信仓」与「帕沃尔仓」两个 sheet ⇒ 两个仓各买一张面单
    #   = **重复发货**（这是真金白银的错误，不只是表难看）。
    #   现在的判据：整单**所有行**都能落在同一个源才落；装不下 ⇒ 整单进缺货交人工，
    #   不再拆成「半个单发一半」。
    all_keys = set(pw_idx) | set(lx_idx)
    buckets: list = []
    by_ord: dict = {}
    for i, o in enumerate(orders):
        oid = str(o.get("ord") or "").strip()
        key = oid or "__row_%d__" % i   # 没单号的行各自成一单，别被合并成一单
        b = by_ord.get(key)
        if b is None:
            b = []
            by_ord[key] = b
            buckets.append(b)
        b.append(o)

    for bucket in buckets:
        lines, need = [], {}
        for o in bucket:
            k = norm_sku(o["sku"])
            q = int(o.get("qty") or 1)
            rk, matched = resolved.get(k, (k, ""))
            lines.append((o, k, q, rk, matched))
            need[k] = need.get(k, 0) + q       # 同单同 SKU 多行要累加

        # ---- 不发货 SKU（2026-12-09 用户令，优先级最高）----
        #   ★ 不分店铺：只要整单所有行都命中 config/temu_hold_skus.json（如 102105-3BGR-XXL）
        #     ⇒ 收进 HOLD_SKU 组，**绝不下单发货**，只在报表里单独一张 sheet 标店铺。
        #     放在预售/拆仓之前，确保这些单不占用/不消耗 HX/PW 的库存余量。
        if lines and all(is_hold_sku(o.get("sku") or "") for o, _k, _q, _rk, _m in lines):
            for o, k, q, rk, matched in lines:
                rec = dict(o, key=k)
                if matched:
                    rec["matched_key"] = rk
                    rec["matched_by"] = matched
                rec["why"] = "不发货 SKU（配置 temu_hold_skus.json）→ 单独 sheet 标记店铺，本批不发"
                rec["wh"] = ""
                out["HOLD_SKU"].append(rec)
            continue

        # ---- D 组：已开预售的款（BHY / BEL）----
        # ★★★ 2026-11-23 用户令（**改口径**）：
        #   「如果发货前抓到最新的领星总库存判断，开了预售的产品-尺码库存有货了，
        #     就可以把这些分类到恒信或是帕沃尔的 sheet 中」。
        #   ⇒ 预售单**不再无条件进 D 组**：先看**当前库存**（本批的 `left_hx` / `left_pw`，
        #     它们来自 `refresh_stock` 刚抓的最新领星/PW 快照）。
        #     · 有货（恒信或帕沃尔至少一边够整单）→ **照常走下面的 A/B 拆仓**，进恒信仓/帕沃尔仓 sheet；
        #     · 都没货 → 才进 D 组（预售）等补货。
        #   "开了预售"只决定**缺货时的归档位置**，不再决定"一律不发"。
        def _stock_ok() -> bool:
            """这批预售单当前货够不够（用本批最新的 left_hx / left_pw）。"""
            hx_side = all(float(left_hx.get(k, 0)) >= float(q) for k, q in need.items())
            pw_side = all(float(left_pw.get(k, 0)) >= float(q) for k, q in need.items())
            return bool(hx_side or pw_side)

        _presale_hit = bool(lines) and all(
            is_presale15(o.get("sku") or "", store) for o, _k, _q, _rk, _m in lines)
        _presale7_hit = bool(lines) and all(
            is_presale(o.get("sku") or "", store) for o, _k, _q, _rk, _m in lines)
        _has_stock = _stock_ok() if (_presale_hit or _presale7_hit) else False

        # ★ 2026-11-19 用户令：「已开 15 天预售款号-尺码数据库」（config/temu_presale_15d.json）
        #   ⇒ 15 天预售**单列一组** PRESALE15：等货时间比 7 天更久，发货优先级不同，
        #     在汇总表里要单独一张 sheet，不能和 7 天预售混。
        #   ★ 2026-11-23：**有货就发**（见上），只有真没货才落这一组。
        if _presale_hit and not _has_stock:
            for o, k, q, rk, matched in lines:
                rec = dict(o, key=k)
                if matched:
                    rec["matched_key"] = rk
                    rec["matched_by"] = matched
                rec["why"] = ("15 天预售款（长时效预售：%s）→ 15天预售组等补货，本批不发"
                              % presale15_desc(store))
                rec["wh"] = ""
                out["PRESALE15"].append(rec)
            continue
        if _presale_hit and _has_stock:
            for o, k, q, rk, matched in lines:
                if matched:
                    o["matched_key"] = rk
                    o["matched_by"] = matched
            # 落到下面的 A/B 拆仓（不 continue）
        # ★ 2026-11-12 用户令：「BHY 和 BEL 的 YOGA-4SetA 所有尺码开了预售，
        #   加一个放预售订单的 sheet-D」；追问确认：「今天的预售单我已经发走了，**从明天出现的
        #   预售款收录到预售 sheet 中**」；随后「203311-4SetA 删除收录」。
        #   ★ 2026-11-23：同样**有货就发**，没货才进 D 组。
        if _presale7_hit and not _has_stock:
            for o, k, q, rk, matched in lines:
                rec = dict(o, key=k)
                if matched:
                    rec["matched_key"] = rk
                    rec["matched_by"] = matched
                rec["why"] = "预售款（已开预售：%s）→ D 组等补货，本批不发" % presale_desc()
                rec["wh"] = ""
                out["PRESALE"].append(rec)
            continue
        if _presale7_hit and _has_stock:
            for o, k, q, rk, matched in lines:
                if matched:
                    o["matched_key"] = rk
                    o["matched_by"] = matched
            # 落到下面的 A/B 拆仓（不 continue）

        # ★ 2026-11-06 用户改口径：「优先恒信可用库存，其次再是帕沃尔仓库存」。
        #   默认 prefer="HX" ⇒ 先恒信、后帕沃尔；prefer="PW" 保留旧顺序。
        # ★ 2026-11-13 用户令：帕沃尔优先 **加州3仓**，没货才选 kansas 仓（`_pw_wh_for` 按仓判）。
        # ★ 2026-11-15 用户令：「BE 店铺的库存只在帕沃尔仓，在恒信领星发货直接跳过」
        #   ⇒ 该店的单**只查帕沃尔**，恒信一次都不看（哪怕平台 SKU 去前缀后能在恒信命中）。
        sides = ("HX", "PW") if prefer == "HX" else ("PW", "HX")
        if str(store or "").strip().upper() in PW_ONLY_STORES:
            sides = ("PW",)
        picked, pw_wh = "", ""
        for s in sides:
            if s == "HX":
                if all(left_hx.get(k, 0) >= q for k, q in need.items()):
                    picked = "HX"
                    break
            else:
                w = _pw_wh_for(need)
                if w:
                    picked, pw_wh = "PW", w
                    break
        if picked == "PW":
            for o, k, q, rk, matched in lines:
                out["PW"].append(_take_pw(o, k, q, rk, matched, pw_wh))
            continue
        if picked == "HX":
            for o, k, q, rk, matched in lines:
                out["HX"].append(_take_hx(o, k, q, rk, matched))
            continue

        # ---- 整单缺货：哪个源都装不下整单 ----
        multi = len(need) > 1
        for o, k, q, rk, matched in lines:
            rec = dict(o, key=k)
            if matched:
                rec["matched_key"] = rk
                rec["matched_by"] = matched
            # 三种情况说清楚，别都写成「两边都无此 SKU」——那会把「被前面单占完」
            # （204203-4SetC-L 只 2 件、本批 5 单）误报成「没有这个 SKU」，排查时看不出来。
            orig_pw = sum(int(x.get("stock") or 0) for x in (pw_idx.get(rk) or []))
            orig_hx = sum(float(x.get("avail") or 0) for x in (lx_idx.get(rk) or []))
            fits = [s for s in sides if (left_hx if s == "HX" else left_pw).get(k, 0) >= q]
            if multi and fits:
                # 本行自己有货，缺的是「整单装不进同一个仓」——别写成「被前面的单分完」，
                # 那会让人误以为要补货。数字仍写成 report 能解析的两段「可分/分配后余」。
                by_wh = _pw_by_wh(pw_idx.get(rk) or [])
                # ★ 2026-11-15：只走帕沃尔的店（BE）不写恒信那半句，免得人工照表去领星找货。
                rec["why"] = (
                    ("帕沃尔可分 %d → 分配后余 %d（%s）；"
                     "整单 %d 行无法全部落在同一个仓 ⇒ 整单不自动发（人工处理）"
                     % (left_pw.get(k, 0) + q, left_pw.get(k, 0),
                        "/".join("%s=%d" % (w, n2) for w, n2 in by_wh.items()) or "-",
                        len(need)))
                    if str(store or "").strip().upper() in PW_ONLY_STORES else
                    ("恒信可分 %.0f → 分配后余 %.0f；帕沃尔可分 %d → 分配后余 %d（%s）；"
                     "整单 %d 行无法全部落在同一个仓 ⇒ 整单不自动发（人工处理）"
                     % (left_hx.get(k, 0) + q, left_hx.get(k, 0),
                        left_pw.get(k, 0) + q, left_pw.get(k, 0),
                        "/".join("%s=%d" % (w, n2) for w, n2 in by_wh.items()) or "-",
                        len(need))))
            elif orig_pw or orig_hx:
                rec["why"] = ("可用已被前面的单分完（本批共需 %d，恒信 %.0f + 帕沃尔 %d）"
                              % (want.get(k, 0), orig_hx, orig_pw))
            else:
                # ★ 2026-11-06：区分「变体根本不存在（疑似命名错）」与「真有这个 SKU 但没货」。
                #   两者都是不能发，但前者要人工核对上链接命名，后者只要补货。
                hint = variant_missing(k, all_keys)
                rec["why"] = ("无此 SKU（帕沃尔 0）"
                              if str(store or "").strip().upper() in PW_ONLY_STORES else
                              "两边都无此 SKU（恒信 0 / 帕沃尔 0）")
                rec["why"] += ("——**变体不存在**：%s，疑似上链接命名有误" % hint
                               if hint else "")
                if hint:
                    rec["variant_missing"] = hint
            if multi and not fits:
                # 整单里只要有一行装不进同一个仓，整单就不发 —— 说清是「整单」的问题，
                # 别让人误以为这行本身没货。
                rec["why"] += ("；整单 %d 行无法全部落在同一个仓 ⇒ 整单不自动发（人工处理）"
                               % len(need))
            rec["wh"] = ""
            out["MISS"].append(rec)
    return out


#: 去重时的收敛优先级（★ 2026-11-12：最保守的排前面 —— 宁可交人工，也不重复买面单）
#: D（预售）排最前：预售单是「等补货」的明确归属，不许被别的组抢走。
GROUP_PRIORITY = ("HOLD_SKU", "PRESALE15", "PRESALE", "MISS", "HX", "PW")


def merge_dup_lines(groups: dict) -> dict:
    """**同组内**把重复的「订单号 + 平台SKU」行合并成一行（件数相加，纯函数）。

    ★ 2026-11-18 用户令：「为什么在今天的失败订单、缺货 sheet 中会有重复的订单出现」。
      真机：TEMU/SHEIN 导出的订单表里，同一个订单 + 同一个 SKU 会出现**两行**
      （各 1 件），拆仓逐行落组 ⇒ split.json 里 (ord, sku) 重复 ⇒ 三个仓 sheet 与
      失败 sheet 都跟着重复（BE 7 行 / BS 5 行 / BD 1 行 / KLS 1 行）。
      `dedupe_groups` 只收敛「一单跨组」，管不到「组内同一单同一 SKU 两行」。
      这里按 (ord, sku) 合并：qty 相加、保留第一行的 why/wh（同单同 SKU 的仓必然相同）。
    """
    out = {}
    for side, rows in (groups or {}).items():
        seen: dict = {}
        keep = []
        for r in (rows or []):
            o = str(r.get("ord") or "").strip()
            sku = str(r.get("sku") or "").strip()
            k = (o, sku)
            if o and sku and k in seen:
                first = seen[k]
                try:
                    first["qty"] = int(first.get("qty") or 1) + int(r.get("qty") or 1)
                except Exception:                       # noqa: BLE001
                    pass
                continue
            if o and sku:
                seen[k] = r
            keep.append(r)
        out[side] = keep
    return out


def dedupe_groups(groups: dict) -> tuple:
    """同一订单只保留一个归属 → `(新 groups, 冲突清单)`（纯函数）。

    ★ 2026-11-12 用户令：「把恒信仓、帕沃尔仓、缺货三个 sheet 去重，
      不能一个订单重复出现多个 sheet」。
    一单只能有一张面单、只能从一个仓发 ⇒ 出现在两个组＝重复买面单/重复发货。
    `allocate()` 已改成**整单定档**（正常不会产生冲突），本函数是**兜底闸门**：
    复用旧 split.json、或以后谁再改回按行分，都在这里收敛成一组。
    收敛优先级 `GROUP_PRIORITY` = 预售 > 缺货 > 恒信 > 帕沃尔（保守优先）。
    """
    g = {k: list((groups or {}).get(k) or []) for k in GROUPS}
    owner: dict = {}
    conflicts: list = []
    for side in GROUP_PRIORITY:
        keep = []
        for r in g[side]:
            o = str(r.get("ord") or "").strip()
            if o and o in owner and owner[o] != side:
                # 该单已经落在**别的**组 → 本行丢掉（同组多行是正常的：一单多 SKU 多行）
                conflicts.append({"ord": o, "kept": owner[o], "dropped": side,
                                  "sku": str(r.get("sku") or "")})
                continue
            if o:
                owner.setdefault(o, side)
            keep.append(r)
        g[side] = keep
    return g, conflicts


def read_orders(path: str) -> list:
    """读导出表 → [{"ord","sku","qty"}]（按「要求最晚发货时间」升序，先到先得）。

    支持两种来源的列名（★ 2026-11-10 用户令：SHEIN 店铺走 SHEIN 导出脚本）：
      · TEMU  ：`订单号 / SKU货号 / 应履约件数 / 订单状态=待发货 / 要求最晚发货时间`
      · SHEIN ：`订单号 / 卖家SKU / 数量 / 订单状态=待处理 / 要求发货时间`
                （`shein_export_pending.py` 的产物；一单多商品是**多行同单号**，
                  数量列按行计，别再做单号去重，否则会漏件）
    """
    import pandas as pd  # noqa: PLC0415

    # ★ 2026-11-10：网页导出的 xlsx（shein-web-export / BEGL·BANGL）第 1 行是大标题
    #   `订单基础信息`，真正的表头在**第 2 行** —— 直接 read_excel 会把表头读成
    #   `订单基础信息 / 订单基础信息.1 / …`，整表 0 行。先嗅探表头行。
    df = pd.read_excel(path, sheet_name=0, header=None)
    hi = 0
    for i in range(min(3, len(df))):
        vals = {str(x).strip() for x in df.iloc[i].tolist() if str(x) != "nan"}
        if "订单号" in vals and ("卖家SKU" in vals or "SKU货号" in vals):
            hi = i
            break
    df.columns = [str(x).strip() for x in df.iloc[hi].tolist()]
    df = df.iloc[hi + 1:].reset_index(drop=True)
    cols = {str(c).strip() for c in df.columns}
    skein = "卖家SKU" in cols and "SKU货号" not in cols
    keep = ("待处理",) if skein else ("待发货",)
    # ★ 2026-11-09 真机（BHY 1765 行 vs 页签「待发货 165」）：导出表里**混着已发货/已签收/
    #   平台处理中** —— 它们已经有运单号或已出库，再拆仓就是重复发货、白买面单。
    #   `--status 全部` 是老口径（2026-10-30「所有状态都导」），拆仓这边必须**只认待发货**。
    #   （BEL 当天恰好全是待发货，所以这个坑只在 BHY 暴露。）
    # ★ 2026-11-10：SHEIN 侧的等价状态是「待处理」。
    if "订单状态" in df.columns:
        n0 = len(df)
        df = df[df["订单状态"].astype(str).str.strip().isin(keep)]
        dropped = n0 - len(df)
        if dropped:
            print("[拆分] 跳过非「%s」行 %d（已发货/已签收/平台处理中不重复发货）"
                  % ("/".join(keep), dropped))
    need_col = next((c for c in ("要求最晚发货时间", "要求发货时间") if c in df.columns), None)
    if need_col:
        df = df.sort_values(need_col, kind="mergesort")
    sku_col = "卖家SKU" if skein else "SKU货号"
    qty_col = "数量" if "数量" in df.columns else "应履约件数"
    out = []
    for _, r in df.iterrows():
        q = r.get(qty_col)
        try:
            q = int(float(q))
        except Exception:  # noqa: BLE001
            q = 1
        out.append({"ord": str(r.get("订单号") or "").strip(),
                    "sku": str(r.get(sku_col) or "").strip(),
                    "qty": q})
    return [o for o in out if o["ord"]]


def read_orders_from_api(store: str, limit: int = 0) -> list:
    """从 `recentOrderList` 接口读待发货订单 → `[{"ord","sku","qty"}]`（与 xlsx 同口径）。

    ★ 2026-11-24 真机：货号在 `orderList[].extCodeList[0]`（如 `BHY-H103903-2B-XL`）；
      接口返回的 `skuId` 是数字 ID，split 的库存索引用**货号**，所以必须用 extCodeList。

    去前缀规则复用本文件的 `brand_tail`（BHY-/BEL-/BK-/BLA-… 这些品牌前缀），
    与 xlsx 的 `SKU货号` 列保持一致——split 内部还会 `norm_sku` 再规范化一次。
    """
    import sys as _sys  # noqa: PLC0415
    _here = os.path.dirname(os.path.abspath(__file__))
    for _p in (_here, os.path.join(_here, "lib")):
        if _p not in _sys.path:
            _sys.path.insert(0, _p)
    import order_list_api as _O  # noqa: PLC0415

    items = _O.fetch_all(store, limit=limit)
    out, no_code = [], 0
    for it in items:
        po = it.get("parentOrderSn") or ""
        for g in it.get("goods") or []:
            code = str(g.get("skuCode") or "").strip()
            if not code:
                no_code += 1
                continue
            out.append({"ord": po, "sku": code,
                        "qty": int(g.get("quantity") or 1)})
    if no_code:
        print("[拆分] ⚠ %d 行没有货号（extCodeList 为空），已跳过" % no_code)
    print("[拆分] 接口读取 %d 行（%d 单待发货）" % (len(out), len(items)))
    return [o for o in out if o["ord"]]


def _load_json_retry(path: str, tries: int = 8, wait: float = 1.5) -> dict:
    """读库存 json，撞上别人正在写就等一会儿再读。

    ★ 2026-12-03 真机：七店并行时每家 refresh_stock 都在写同一份
      `pw-stock.json` / `linxing-stock.json`，`split` 撞进「写了一半」的窗口会抛
      `UnicodeDecodeError`，被判成结构性问题 ⇒ 整店当天一单不发（BAN / BE）。
      根治是让写方原子替换（`fetch_pw_stock.py` / `fetch_linxing_stock.py` 已改），
      这里是读方的兜底：解不出来就小睡重读，仍不行才把原始异常抛出去。
    """
    last = None
    for i in range(max(1, tries)):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (UnicodeDecodeError, json.JSONDecodeError) as ex:
            last = ex
            if i + 1 < tries:
                time.sleep(wait)
    raise last if last else RuntimeError("读不到 %s" % path)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="批次按恒信优先拆成两个平台发货")
    ap.add_argument("--file", default="", help="TEMU 导出的订单 xlsx（与 --from-api 二选一）")
    ap.add_argument("--from-api", default="",
                    help="★ 2026-11-24：直接从 recentOrderList 接口读待发货订单（给店名，如 BHY）")
    ap.add_argument("--out", default="", help="结果 JSON 路径（空＝不落盘）")
    ap.add_argument("--prefer", default="HX", choices=("HX", "PW"),
                    help="先查哪个源：HX=恒信优先（默认，2026-11-06 口径）；PW=帕沃尔优先（旧口径）")
    ap.add_argument("--store", default="",
                    help="店（BHY/BEL/BS/BD/BAN）：决定「预售款」能不能进 D 组（只有 BHY/BEL 能）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if not a.from_api:
        if not a.file:
            print("[FAIL] 必须给 --file 或 --from-api", file=sys.stderr)
            return 42
        if not os.path.exists(a.file):
            print("[FAIL] 文件不存在：%s" % a.file, file=sys.stderr)
            return 42
    pw = _load_json_retry(PW_JSON)
    lx = _load_json_retry(LX_JSON)
    pw_idx = build_index(pw.get("items") or [], ("sku", "name"), wh_filter=PW_SHIP_WH,
                         relaxed=True)
    lx_idx = build_index(lx.get("items") or [], ("productName", "sku"), relaxed=True)

    if a.from_api:
        orders = read_orders_from_api(a.from_api)
        print("[拆分] 接口读取 %d 行（待发货）" % len(orders))
    else:
        orders = read_orders(a.file)
    groups = allocate(orders, pw_idx, lx_idx, prefer=a.prefer, store=a.store)
    # ★ 2026-11-12：落盘前再过一道去重闸门 —— 一单只许出现在一个组（见 dedupe_groups）
    groups = merge_dup_lines(groups)      # ★ 2026-11-18：同组内「订单号+SKU」重复行先合并
    groups, conflicts = dedupe_groups(groups)
    res = {"file": a.file, "total": len(orders), "prefer": a.prefer,
           "counts": {k: len(v) for k, v in groups.items()},
           "dedupe_conflicts": conflicts,
           "stocks_generatedAt": {"pw": pw.get("generatedAt"), "hx": lx.get("generatedAt")},
           "rule": ("①恒信avail>0→B ②帕沃尔可用>0→A ③都不是→C缺货"
                    "；D=预售（仅 BHY/BEL 的 %s 全尺码，整单无货时进 D）"
                    "；**整单定档**（一单只进一个仓）" % " / ".join(PRESALE_KEYS)
                    if a.prefer == "HX" else
                    "①帕沃尔可用>0→A ②恒信avail>0→B ③都不是→C缺货"
                    "；D=预售（仅 BHY/BEL 的 %s 全尺码）"
                    "；**整单定档**（一单只进一个仓）" % " / ".join(PRESALE_KEYS)),
           "groups": groups}
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0

    names = {"PW": "A 帕沃尔发货（加州3仓 / kansas仓）",
             "HX": "B 恒信发货（ZOO ⑥美西）",
             "MISS": "C 缺货待定（**不许发**）",
             "PRESALE": "D 预售待发（BHY/BEL 的 YOGA-4SetA，等补货）"}
    print("总 %d 单（优先 %s）→ A 帕沃尔 %d 行 / B 恒信 %d 行 / C 缺货 %d 行 / D 预售 %d 行\n"
          % (len(orders), a.prefer, len(groups["PW"]), len(groups["HX"]),
             len(groups["MISS"]), len(groups["PRESALE"])))
    if conflicts:
        print("⚠ 同一订单重复出现在多个组，已收敛 %d 条：" % len(conflicts))
        for c in conflicts[:10]:
            print("   %s 保留 %s，从 %s 删掉（sku=%s）"
                  % (c["ord"], c["kept"], c["dropped"], c["sku"]))
        print()
    for side in ("PW", "HX", "MISS", "PRESALE"):
        print("== %s：%d 单 ==" % (names[side], len(groups[side])))
        for r in groups[side]:
            print("   %-26s %-24s x%s  %s" % (r["ord"], r["key"], r["qty"], r["why"]))
        print()
    if a.out:
        print("已存:", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
