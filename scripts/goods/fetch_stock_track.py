#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_stock_track.py — 「库存跟踪」：九部 + 十部，6 个款号逐尺码库存。

用户需求
--------
2026-10-28：每天 17:00 跟踪这 6 个款号**每个尺码**的库存
    204203 / 204207 / 204004 / 103903 / 103902 / 103901
挂到运营后台 → 「库存跟踪」页。
2026-10-28 追加：十部（warehouse-probe）也要跟踪同样这 6 个款。
2026-10-29 改期：**17:00 → 17:30**（用户要求）。两个看板仍在 17:00 自己重算，
    所以 17:30 开始跑时通常已经是当天数据；`--wait-fresh` 保留作兜底。

两个数据源
----------
① 九部（半托管 · TTSA-9）
   `https://cbec756b1bad42778134c59af1ab67ce.app.workbuddy.host/`
   静态页，数据内嵌在 `const INV`：
     INV.rows 588 行 × 13 列（SKU/代发途中/代发库存/七天日均/海外仓库存/
     可售天数/补货数量/未交货订单/…/库存状态/预计断货日×2）
     INV.whn / whv / bwv  仓库名 + 逐仓代发库存 / 逐仓代发途中
   这页**没有分页**，一次内嵌 588 行 ⇒ 直接解析快照（比读 DOM 稳且快）。

② 十部（帕沃尔 + 恒信）
   `https://warehouse-probe.app.workbuddy.host/`
   同样是静态页，数据在 `const SNAP`：
     SNAP.rows 2203 行，每行 = 「货源 × 店铺 × 仓库 × 小款号」，字段：
       货源 / 店铺 / 小款号 / 产品名称 / 仓库名称 / 货源仓
       代发途中 / 代发库存 / 10天销量 / 未交货订单数 / 近7天日均
     ⚠ 这一页**按货源×店铺×仓库拆成了多行**，同一 SKU 会有 3~6 行
       （如 H103903-2B-L 就有 BS/BH/BK 三店 × 多仓 共 6 行）。
     ⚠ `SNAP.key_level_fields = ['未交货订单数','近7天日均']` —— 这两个是
       **款级**值，在每一行上重复出现。把它们相加会把销量放大 6 倍
       （这是本页最容易犯的错，已实测确认）。所以：
         代发库存 / 代发途中 / 10天销量  → 求和
         未交货订单数 / 近7天日均        → 取一次（不求和）

两个源的字段差异
----------------
十部**没有**「可售天数 / 补货数量 / 库存状态」这三列，本脚本按九部口径自算，
并在 JSON 里用 `derived: true` 标出来（页面上也会注明"本页自算"），
免得把自算值当成看板原值。

产出
----
    temu-admin/public/data/stock-track.json   前端直接 fetch
    data/stock-track/history.json             两部的每日快照
    out/stock-track/raw-nine.html / raw-ten.html   原始页，出问题可复查

用法
----
    python scripts/goods/fetch_stock_track.py                # 抓两个源
    python scripts/goods/fetch_stock_track.py --source nine  # 只抓九部
    python scripts/goods/fetch_stock_track.py --print        # 顺便打表

退出码
------
    0 成功（至少一个源有数据）；2 两个源都抓失败；
    3 解析到 0 行（口径变了）；4 落盘失败
"""
from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
import urllib.request
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_JSON = ROOT / "temu-admin" / "public" / "data" / "stock-track.json"
HISTORY = ROOT / "data" / "stock-track" / "history.json"
RAW_DIR = ROOT / "out" / "stock-track"

# ★ 2026-11-13 用户给的新九部链接：https://www.workbuddy.link/p/rrnjjxZrzAYugU4Zia71AD
#   旧地址（cbec756b…app.workbuddy.host）已 403 下线，日志连报 4 次 Forbidden。
#   新链接是 WorkBuddy 发布的「TTSA-9 货件追踪看板」，页面里同时有「库存管理」板块，
#   库存数据仍是 `const INV = {...}`（行结构完全一致：SKU/代发途中/代发库存/日均/…）。
#   但它不是一张纯静态 html —— 页面由 janus.data.json 里的节点渲染，
#   所以要走 `fetch_space_board()` 从 space 静态站取那个节点再抠 INV。
URL_NINE = "https://www.workbuddy.link/p/rrnjjxZrzAYugU4Zia71AD"
#: WorkBuddy 分享页 fileId（从 URL 末段取）
NINE_FILE_ID = "rrnjjxZrzAYugU4Zia71AD"
#: 分享页发布物清单 API（页面 JS 里就是这个路径，POST {fileId}）
SPACE_ARTIFACT_API = "https://www.workbuddy.link/space/api/page/share/publish/artifact/list"
URL_TEN = "https://warehouse-probe.app.workbuddy.host/"

#: 要跟踪的款号（顺序＝页面展示顺序）。
#: 204003 是 2026-10-28 用户追加的；其余 6 个是当天上午给的。
STYLES = ["204203", "204207", "204004", "204003", "103903", "103902", "103901"]

#: 2026-11-06 追加：销量分析（已售罄/即将售罄）里出现的款，库存跟踪也要覆盖。
#: 否则「按库存跟踪的 7天日均 + 总库存算这个尺码加多少」对这些款永远算不出来
#: （两页款号没交集 ⇒ 日均/总库存/恒信在途全是 0，addQty 也恒为 0）。
EXTRA_STYLES = ["103806", "202504", "202506", "203311", "207218", "R1026", "YOGA"]
#: 2026-11-16 用户要求：「在十部面板再加一个 204002-4SetA 的库存跟踪」。
#: 只有 4SetA 一个套系（5 个尺码），恒信那边有货、帕沃尔只有零星在途。
EXTRA_STYLES = EXTRA_STYLES + ["204002"]
STYLES = STYLES + [c for c in EXTRA_STYLES if c not in STYLES]

#: 十部（warehouse-probe）里要丢掉的「脏行」：{款号: {变体, 店铺}}。
#:
#: 为什么需要：十部那页是「帕沃尔 + 恒信」两个源按「货源 × 店铺 × 仓库」拼出来的，
#: 源表里残留了零星的脏 SKU。实测 2026-10-28：
#:   `T103903-2BBh-M` 只有一行、店铺 BLA、只有一个 M 码，
#:   库存 / 在途 / 10天销量 / 未交货订单 / 日均 **全是 0**。
#: 它与真正的 `103903-2B*`（H 前缀、BH/BK/BS 三店、5 个码全）不是同一款，
#: 留着只会让「103903」下面多出一个只有 0 的空列 —— 用户 2026-10-28 要求删除。
#:
#: ⚠ 只对**十部**生效。九部的 `2BBh` 是完整 5 个码（有真实在途 104 件），不是脏数据，
#:   绝不能一起删掉。
TEN_DROP_ROWS = {
    "103903": [{"variant": "2BBh", "shops": {"BLA"}}],
}

VARIANT_NOTE = {
    "4SetA": "4件套A", "4SetB": "4件套B", "4SetC": "4件套C",
    "5SetA": "5件套A", "5SetB": "5件套B", "5SetC": "5件套C",
    "5B": "5件套B", "1B": "1件套B",
    "2BBh": "2件套B(黑)", "2BH": "2件套B(黑)", "2H": "2件套H", "2L": "2件套L",
    "2B": "2件套B",
    "4B": "4件套B",
    "5BBBBhBh": "5件套(黑黑黑白黑)",
    "5BBBBhBh_merged": "5件套(黑黑黑白黑)",
}

SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "3XL", "4XL", "5XL"]
HISTORY_DAYS = 90
GAP_SIZES = SIZE_ORDER


# --------------------------------------------------------------------------
# 抓页面（两个源共用）
# --------------------------------------------------------------------------
def fetch_html(url: str, timeout: float = 60.0) -> str:
    """直连抓取（**绕开系统代理**）。

    看板域名（`*.app.workbuddy.host`）实测解析到 49.233.240.x（腾讯云国内），
    按 2026-11-07 的统一口径「国内 IP 直连」本来就该直连；
    这里显式清空代理是双保险：环境里可能塞着**已废弃的 10808**，
    照它连会偶发 `WinError 10060`（2026-10-28 实测撞到一次）。
    """
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ctx),
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with opener.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def extract_json_object(html: str, marker: str) -> dict:
    """抠出 `const XXX = {...}` 里那个大对象（括号配平 + 跳过字符串）。"""
    i = html.find(marker)
    if i < 0:
        raise ValueError("页面里找不到 `%s`（看板结构变了？）" % marker)
    i += len(marker)
    while i < len(html) and html[i] in " \r\n\t":
        i += 1
    if i >= len(html) or html[i] != "{":
        raise ValueError("`%s` 后面不是 JSON 对象（实际 %r）" % (marker, html[i:i + 20]))
    depth, in_str, esc = 0, False, False
    for j in range(i, len(html)):
        ch = html[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(html[i:j + 1])
    raise ValueError("`%s` 的括号没闭合（页面被截断？）" % marker)


# --------------------------------------------------------------------------
# SKU 解析（两个源的命名规则不一样，这里做归一）
# --------------------------------------------------------------------------
#: 款号按长度从长到短匹配，避免 `103901` 抢了更长款号的前缀
_STYLES_BY_LEN = sorted(STYLES, key=len, reverse=True)

#: 款号别名的**展示名**：帕沃尔库里写的是 `3040A`（条码 `BE-3040A-…`），
#: 用户 2026-11-06 要求页面上把 `3040` 显示成 `3040A`。
#: 只改显示，**匹配仍按 3040**（库里两种写法都能对上同一行）。
CODE_DISPLAY = {"3040": "3040A"}


def code_display(code: str) -> str:
    """款号展示名：页面上的「款号」列 / 搜索 / 跳转关键词都用它。"""
    return CODE_DISPLAY.get(str(code or ""), str(code or ""))


def _digits(s: str) -> str:
    return "".join(ch for ch in str(s or "") if ch.isdigit())


def split_sku(sku: str):
    """把任意写法的 SKU 拆成 (纯数字款号, 变体, 尺码)；拆不出返回 None。

    三个源 + 领星 OMS 的写法都要能吃（这是这一页最容易出错的地方）：

        九部 `204203-4SetA-L`        → (204203, 4SetA, L)
        九部 `T103903-2BBh-M`        → (103903, 2BBh, M)     ← 字母前缀
        十部 `H103902-4B-L`          → (103902, 4B, L)
        十部 `1039015BBBBhBh-XXL`    → (103901, 5BBBBhBh)    ← 见下面分支②
        领星 `BS2-204203-4SetA-L`    → (204203, 4SetA, L)    ← 四段式（店铺前缀）
        领星 `-BH-H103903-2B-XXL`    → (103903, 2B, XXL)     ← 五段、还带个空段
        领星 `BS2-N204003-2BH-L`     → (204003, 2BH, L)      ← 款号还带 N 前缀

    两套逻辑，按顺序试：
      ① **分段找款号**：在 `-` 各段里找哪一段「去掉非数字后正好等于一个已知款号」，
         它后面的段（可能多段、可能带连字符）当变体，最后一段当尺码。
         这能一次覆盖 3/4/5 段式和前后各种杂前缀。
      ② 兜底：款号与变体**没有连字符**时（`1039015BBBBhBh-XXL`）分段找不着，
         退回「剥字母前缀 + 已知款号前缀匹配」。
         注意不能直接「取全部数字当款号」—— 变体里的 `5` 也是数字，
         那样会得到 7 位的 `1039015`。
    """
    parts = [p for p in str(sku or "").split("-")]
    if len(parts) < 2:
        return None
    size = parts[-1].strip()
    if not size:
        return None

    # ① 分段找款号
    for i in range(len(parts) - 1):
        seg = parts[i].strip()
        # 纯字母款号（R1026 / YOGA）也要认：以前只比数字，这两款永远匹配不到，
        # 结果只能靠帕沃尔那边出现（2026-11-20 发现）。
        if seg.upper() in STYLES:
            variant = "-".join(p for p in parts[i + 1:-1] if p).strip()
            if variant:
                return seg.upper(), variant, size
        if _digits(seg) in STYLES:
            variant = "-".join(p for p in parts[i + 1:-1] if p).strip()
            if variant:
                return _digits(seg), variant, size

    # ② 兜底：款号与变体挤在同一段
    if len(parts) == 2:
        head = parts[0]
        core = head.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
        for code in _STYLES_BY_LEN:
            if core.startswith(code):
                variant = core[len(code):].lstrip("-_ ")
                if variant:
                    return code, variant, size
    return None


#: 尺码归一：写法五花八门（`1XL` / `2XL` / `XXXXL` / `XX-L` …），统一成展示口径。
#: 不归一的话 `BS-207002-3BHP-1XL` 会被当成尺码 `1XL` 单独成行，页面看起来就是「少了 XL」。
_SIZE_ALIAS = {
    "2XS": "XXS", "XXS": "XXS",
    "1S": "S", "X-S": "XS",
    "1XL": "XL", "X-L": "XL", "XL1": "XL",
    "XX": "XXL",
    "2XL": "XXL", "XXL": "XXL",
    "3XL": "XXXL", "XXXL": "XXXL",
    "4XL": "XXXXL", "XXXXL": "XXXXL",
    "5XL": "5XL", "6XL": "6XL",
}


def norm_size(size: str) -> str:
    """把尺码统一成 XS/S/M/L/XL/XXL/XXXL…；认不出就原样返回。"""
    s = str(size or "").strip().upper().replace(" ", "")
    if not s:
        return ""
    return _SIZE_ALIAS.get(s, s)


def split_sku_any(sku: str):
    """**不限款号**的通用 SKU 解析（领星 / 帕沃尔的其余几千个 SKU 也要能拆）。

    与 `split_sku` 的区别：`split_sku` 只认 STYLES 里那 7 个款号、其余返回 None，
    那是**过滤**用的；本函数不限制款号，只负责拆三段。
    两个全量数据源（领星 1026 行、帕沃尔 Kansas 1135 行）必须用这同一个版本，
    否则两边 code/variant/size 口径不一致，按三元组对齐时大量匹配不上
    （实测：领星 1026 行里 916 行 code 为空，Kansas 列只能对上 61 个产品）。

    形态：`前缀-款号-变体-尺码`
        BS-207220-4SetA-XXL    → (207220, 4SetA, XXL)
        BK-H103903-2B-M        → (103903, 2B, M)
        BLA-1039015BBBBhBh-XXL → (103901, 5BBBBhBh, XXL)   ← 款号与变体无连字符
        BK-YOGA-4SetA-S        → (YOGA, 4SetA, S)          ← 纯字母款号
        BS-207002-3BHP-1XL     → (207002, 3BHP, XL)        ← `1XL` 归一成 XL
        BS-102701-5SetB-L-1    → (102701, 5SetB, L)        ← 尾巴是副本号 `-1`，要吃掉

    ⚠ 2026-11-04 全量排查（用户要求「没渲染出来的尺码全部修掉」）：
      ① 以前末段永远是尺码，于是 `…-L-1` 被拆成 (102701, L, 1) —— 变体丢了、尺码变成 1；
      ② `1XL` 这类别名没归一，会单独成一行，页面看着像「少了个 XL」。
      现在：末段先做**尺码归一**（norm_size），认得出才算尺码；
      认不出就把末段当副本号丢掉、再往前找一段真尺码。
    """
    parts = [p for p in str(sku or "").split("-") if p]
    if len(parts) < 2:
        return None

    # 末段是不是尺码？不是就丢掉（副本号 `-1`、`-2` 那种），最多退 2 段
    size = ""
    # ⚠ 帕沃尔有 `BH-203802-4SetA`（没写尺码，但「产品名称」列写的是 …-4SetA-S）
    #   这类行以前整体解析失败 → 那一整个 SKU 在页面里消失。这里补一条兜底：
    #   末段不是尺码、但形如套系（4SetA/5B/2B）时，退一步用产品名称里的尺码。
    for cut in (1, 2, 3):
        if len(parts) - cut < 1:
            break
        cand = norm_size(parts[-cut])
        if cand and _is_size(cand):
            size = cand
            parts = parts[:-cut]
            break
    if not size:
        cand = norm_size(parts[-1])
        if cand and _is_size(cand):  # len(parts)==2 时上面循环已处理
            size, parts = cand, parts[:-1]
    if not size:
        # 形态像「前缀-款号-套系」，尺码只有一个 → 极可能是漏写，按 S 兜底不可靠，
        # 直接放弃（由调用方用产品名再试一次，见 fetch_pw_stock.parse_rows）
        return None

    variant = parts[-1]
    heads = parts[:-1]

    # ① 常规：款号在 heads 里，取数字部分最长的那段（`H103903` → 103903）
    # ⚠ 2026-11-04 修：`BS2-YOGA-4SetA-S` 这种纯字母款号里，heads = ['BS2','YOGA']，
    #   而 `BS2` 里的 `2` 会被当成款号 → 解析出 code='2'（页面上「在途」跳转就变成
    #   `2-4SetA-S`，搜不到任何票）。规则：**数字段至少 3 位才算款号**，
    #   否则落到 ③ 的纯字母分支。
    #
    # ⚠ 2026-11-13 修（用户：款号前后的英文都不能省略）：
    #   以前只返回**纯数字部分**，于是 `3040A` → `3040`（丢掉尾字母 A），
    #   页面上就变成「库里叫 3040A、面板叫 3040」，按款号查日均也查不到（显示 —）。
    #   现在返回**整段**（`3040A`、`103903`、`R1026` 都原样），只剥掉纯店铺/货源前缀
    #   （`BS2`/`BE2`/`BH`/`T`/`H` 这类不含 3 位以上数字的段）。
    best, best_len = "", 0
    for h in heads:
        d = "".join(ch for ch in h if ch.isdigit())
        if len(d) >= 3 and len(d) > best_len:
            best, best_len = h.strip(), len(d)
    if best:
        return best, variant, size

    # ② 款号与变体挤在同一段：`1039015BBBBhBh` → 103901 + 5BBBBhBh
    dv = "".join(ch for ch in variant if ch.isdigit())
    if len(dv) >= 6:
        code = dv[:6]
        rest = variant.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
        rest = rest[len(code):] if rest.startswith(code) else rest
        if rest:
            return code, rest, size

    # ③ 纯字母款号（如 BK-YOGA-4SetA-S）：heads 最后一段就是款号
    if heads and not any(ch.isdigit() for ch in heads[-1]):
        return heads[-1].upper(), variant, size
    return None


#: 认为「这一段是尺码」的合法写法（归一后）
_SIZE_SET = {
    "XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "XXXXL",
    "3XL", "4XL", "5XL", "6XL", "2XL",
    # 帕沃尔零星有 `-XX` 这种简写（BH-104504-3BHG-XX），按 XXL 计，
    # 否则那一行（加州3 有 9 件）会整行消失，页面看起来就是「少了 XXL」。
    "XX",
}


def _is_size(s: str) -> bool:
    return str(s or "").upper() in _SIZE_SET


def style_of(sku: str) -> str:
    p = split_sku(sku)
    return p[0] if p else ""


def num(v, default=0.0) -> float:
    if isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("%", ""))
    except (TypeError, ValueError):
        return default


def size_key(size: str):
    s = str(size or "").upper()
    if s in GAP_SIZES:
        return (0, GAP_SIZES.index(s), s)
    return (1, 0, s)


# --------------------------------------------------------------------------
# ③ 「总库存」= 恒信可用（领星 LM739 availableAmount）+ 帕沃尔 加州3 + 帕沃尔 Kansas
#
# 2026-11-06 用户明确：「总库存现在是恒信可用 + 帕沃尔两个仓的总和，
# 不是你从领星导出的那个总库存」—— 所以这里**不再用 totalAmount**，
# 领星那份只贡献恒信这一个仓的可用数（本身就不含帕沃尔）。
# 2026-11-02 用户通知：**领星 14450（帕沃尔）账号已停用**，以后只去 LM739 校验；
# 加州3 的库存**改从帕沃尔库存链接更新**（和 Kansas 同一个源，pw-stock.json）。
# --------------------------------------------------------------------------
OMS_PATH = "/openapi/v1/integratedInventory/pageOpen"

#: 只剩恒信 LM739。凭证优先读环境变量，否则读 scripts/oms/oms_accounts.local.json
#: （该文件被 .gitignore 的 `*local.json` 挡住，**绝不入库**）。
OMS_ACCOUNTS = [
    ("LM739", "恒信"),
]

#: 帕沃尔库存（加州3 + Kansas），由 fetch_pw_stock.py 产出；
#: 定时任务里**先跑 pw 再跑本脚本**，保证加州3 是今天的数。
PW_JSON = PUBLIC_JSON.parent / "pw-stock.json"


def _oms_accounts() -> dict:
    """{tag: (appKey, appSecret)}。环境变量优先，其次本地文件。"""
    here = Path(__file__).resolve().parent.parent / "oms" / "oms_accounts.local.json"
    out: dict[str, tuple[str, str]] = {}
    if here.exists():
        try:
            d = json.loads(here.read_text(encoding="utf-8-sig"))
            for a in d.get("accounts") or []:
                tag = str(a.get("tag") or "").strip()
                if tag and a.get("appKey") and a.get("appSecret"):
                    out[tag] = (a["appKey"], a["appSecret"])
        except Exception as e:  # noqa: BLE001
            print("[stock-track] 读 %s 失败：%s" % (here.name, str(e)[:100]))
    for tag, (env_k, env_s) in {
        "LM739": ("OMS_APP_KEY_LM739", "OMS_APP_SECRET_LM739"),
    }.items():
        k, s = os.environ.get(env_k), os.environ.get(env_s)
        if k and s:
            out[tag] = (k, s)
    return out


def fetch_linxing() -> dict:
    """拉领星全仓库存（只有 LM739 恒信），返回 {(款号, 变体, 尺码): {total, avail, lock, transit, whs}}。

    · 参与「总库存」的只有 `availableAmount`（= 恒信可用）；`totalAmount` 含在途/箱/FBA退货，
      **自 2026-11-06 起不再作为总库存**，只留作悬停对照（见 attach_linxing）。
    · 帕沃尔两仓（加州3 + Kansas）不在这里，见 fetch_pw_total()。
    · 接口 pageSize 实测可到 200（不像 outboundOrder 卡 50）。
    """
    sys.path.insert(0, str(ROOT / "scripts" / "oms"))
    try:
        from lib.oms_client import OmsClient, OmsError  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        print("[stock-track] 领星客户端不可用，跳过总库存：%s" % str(e)[:120])
        return {}

    creds = _oms_accounts()
    agg: dict[tuple, dict] = {}
    for tag, label in OMS_ACCOUNTS:
        if tag not in creds:
            print("[stock-track] 领星账号 %s 缺凭证，跳过" % tag)
            continue
        k, s = creds[tag]
        try:
            c = OmsClient(k, s, timeout=60, verbose=False)
            page, rows = 1, 0
            while True:
                d = c.post(OMS_PATH, {"page": page, "pageSize": 200}).get("data") or {}
                recs = d.get("records") or []
                for r in recs:
                    # ⚠ 2026-12-10 用户明确：库存属性「次品」(stockType=1)是待校验库存，
                    #   不算真实库存、没法发 —— 与 fetch_linxing_stock.py 同口径剔除。
                    if str(r.get("stockType")) == "1":
                        continue
                    p = split_sku(r.get("productName"))
                    if not p:
                        continue
                    code, variant, size = p
                    key = (code, variant, size)
                    a = agg.setdefault(key, {"total": 0.0, "avail": 0.0, "lock": 0.0,
                                             "transit": 0.0, "whs": {}, "accts": set()})
                    tot = num(r.get("totalAmount"))
                    a["total"] += tot
                    dtl = r.get("productStockDtl") or {}
                    a["avail"] += num(dtl.get("availableAmount"))
                    a["lock"] += num(dtl.get("lockAmount"))
                    a["transit"] += num(dtl.get("transportAmount"))
                    wh = str(r.get("whName") or r.get("whCode") or "").strip()
                    if wh:
                        a["whs"][wh] = a["whs"].get(wh, 0.0) + tot
                    a["accts"].add(label)
                    rows += 1
                if len(recs) < 200:
                    break
                page += 1
            print("    领星 %s（%s）：%d 行" % (tag, label, rows))
        except OmsError as e:
            print("[stock-track] 领星 %s 拉取失败：%s" % (tag, str(e)[:150]))
        except Exception as e:  # noqa: BLE001
            print("[stock-track] 领星 %s 异常：%s" % (tag, str(e)[:150]))
    return agg


#: 帕沃尔两仓在 pw-stock.json 里的 wh 名
PW_WHS = ("加州3仓", "kansas仓")


def fetch_pw_total(whs: tuple = ()) -> tuple[dict, str]:
    """读帕沃尔库存（加州3 + Kansas）→ 同样的 {(款,变体,尺码): {...}} 结构。

    `whs` 非空时只算这几个仓（总库存口径只认 PW_WHS 两个仓）。

    返回 (聚合结果, pw-stock.json 的生成时间)。

    为什么从文件读而不是再登录抓一遍：`fetch_pw_stock.py` 要翻 58 页（~40s）且
    登录态在它自己的进程里；定时任务已经把顺序调成「先 pw、后 stock-track」，
    这里直接吃当天那份结果。文件缺失/过期不阻塞主流程，只在页面上标出来。
    """
    if not PW_JSON.exists():
        print("    帕沃尔 pw-stock.json 不存在 —— 总库存只含领星那部分")
        return {}, ""
    try:
        d = json.loads(PW_JSON.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("    读 pw-stock.json 失败：%s" % str(e)[:120])
        return {}, ""

    agg: dict[tuple, dict] = {}
    for it in d.get("items") or []:
        whname = str(it.get("wh") or "").strip()
        if whs and whname not in whs:
            continue
        code, variant, size = (it.get("code") or "", it.get("variant") or "",
                               it.get("size") or "")
        if not (code and variant and size):
            continue
        stock = num(it.get("stock"))
        if stock <= 0:
            continue
        a = agg.setdefault((code, variant, size),
                           {"total": 0.0, "avail": 0.0, "lock": 0.0,
                            "transit": 0.0, "whs": {}, "accts": set()})
        a["total"] += stock
        a["avail"] += stock  # 代发库存 = 现货可发，直接算可用
        wh = "帕沃尔·" + whname
        a["whs"][wh] = a["whs"].get(wh, 0.0) + stock
        a["accts"].add("帕沃尔")
    return agg, str(d.get("generatedAt") or "")


def merge_stock(a: dict, b: dict) -> dict:
    """把两份 {(款,变体,尺码): {...}} 相加（逐仓明细合并，不丢来源）。"""
    out: dict[tuple, dict] = {}
    for src in (a, b):
        for k, v in src.items():
            t = out.setdefault(k, {"total": 0.0, "avail": 0.0, "lock": 0.0,
                                   "transit": 0.0, "whs": {}, "accts": set()})
            for f in ("total", "avail", "lock", "transit"):
                t[f] += v.get(f, 0.0)
            for w, q in (v.get("whs") or {}).items():
                t["whs"][w] = t["whs"].get(w, 0.0) + q
            t["accts"] |= set(v.get("accts") or ())
    return out


def attach_linxing(rows: list[dict], lx: dict) -> int:
    """把库存挂到 rows 上；返回命中的 SKU 数。

    ⚠ 2026-11-06 用户明确口径：「总库存」= 恒信可用 + 帕沃尔 加州3 + 帕沃尔 Kansas，
    **不再用领星导出的 totalAmount**。所以 lx.lxTotal 只累加恒信（LM739）的
    availableAmount，帕沃尔两仓的代发库存单独放在 lxWhs 里，页面按三项相加。
    领星全仓 totalAmount 仍保留在 lxAllTotal，只作悬停对照，不参与任何计算。
    """
    hit = 0
    for r in rows:
        v = lx.get((r["code"], r["variant"], r["size"]))
        if v is None:
            r["lxTotal"] = None
            r["lxAvail"] = None
            r["lxAllTotal"] = None
            r["lxWhs"] = {}
            r["lxAccts"] = []
            continue
        hit += 1
        whs = {k: round(x, 2) for k, x in v["whs"].items() if x}
        avail = round(v["avail"], 2)
        pw = round(sum(q for k, q in whs.items()
                       if k.startswith("帕沃尔·") and k.split("·", 1)[1] in PW_WHS), 2)
        r["lxAvail"] = avail
        r["lxTotal"] = round(avail + pw, 2)  # ← 「总库存」口径
        r["lxAllTotal"] = round(v["total"], 2)  # 对照：领星全仓 totalAmount
        r["lxWhs"] = whs
        r["lxAccts"] = sorted(v["accts"])
    return hit


# --------------------------------------------------------------------------
# ① 九部
# --------------------------------------------------------------------------
COL_STOCK, COL_TRANSIT, COL_DAILY = 2, 1, 3
COL_OVERSEAS, COL_DAYS, COL_REFILL = 4, 5, 6
COL_OPEN, COL_ORDERDAYS, COL_WDAYS = 7, 8, 9
COL_STATUS, COL_STOCKOUT, COL_STOCKOUT1 = 10, 11, 12


def parse_nine(html: str) -> dict:
    inv = extract_json_object(html, "const INV =")
    whn = inv.get("whn") or []
    whv = inv.get("whv") or {}
    bwv = inv.get("bwv") or {}
    rows = []
    for r in inv.get("rows") or []:
        if not isinstance(r, list) or len(r) < 11:
            continue
        p = split_sku(r[0])
        if not p or p[0] not in STYLES:
            continue
        code, variant, size = p

        def wh_of(src):
            arr = src.get(r[0]) or []
            d = {}
            for i, name in enumerate(whn):
                v = num(arr[i]) if i < len(arr) else 0
                if v:
                    d[name] = v
            return d

        rows.append({
            "sku": r[0], "code": code, "variant": variant, "size": size,
            "stock": num(r[COL_STOCK]),
            "transit": num(r[COL_TRANSIT]),
            "overseas": num(r[COL_OVERSEAS]),
            "daily": num(r[COL_DAILY]),
            "sellDays": num(r[COL_DAYS]),
            "refill": num(r[COL_REFILL]),
            "openOrders": num(r[COL_OPEN]),
            "orderDays": num(r[COL_ORDERDAYS]),
            "whDays": num(r[COL_WDAYS]),
            "status": str(r[COL_STATUS] or ""),
            "stockout": str(r[COL_STOCKOUT] or ""),
            "stockoutNoTransit": str(r[COL_STOCKOUT1] or ""),
            "sales10": None,
            "wh": wh_of(whv),
            "whTransit": wh_of(bwv),
            "derived": False,
        })
    return {
        "key": "nine",
        "label": "九部（半托管 · TTSA-9）",
        "short": "九部",
        "url": URL_NINE,
        "gen": str(inv.get("gen") or ""),
        "totalRows": len(inv.get("rows") or []),
        "verify": (inv.get("verify") or {}).get("verdict") or "",
        "rows": rows,
        "note": "代发库存 = 恒信可用 + 帕沃尔代发库存；"
                "海外仓库存 = 代发途中 + 代发库存；可售天数 / 补货数量 / 库存状态取自看板原值。",
    }


# --------------------------------------------------------------------------
# ② 十部
# --------------------------------------------------------------------------
def parse_ten(html: str) -> dict:
    snap = extract_json_object(html, "const SNAP =")
    key_level = set(snap.get("key_level_fields") or ["未交货订单数", "近7天日均"])
    agg: dict[str, dict] = {}
    dropped: list[str] = []
    #: 款级字段「近7天日均」去重用：同一个「小款号」只计一次（见下方注释）
    daily_seen: set[str] = set()
    for r in snap.get("rows") or []:
        sku = str(r.get("小款号") or "").strip()
        if not sku:
            continue
        p = split_sku(sku)
        if not p or p[0] not in STYLES:
            continue
        code, variant, size = p
        # 丢脏行（见 TEN_DROP_ROWS 的说明）：按「款号 + 变体 + 店铺」判
        drop_rules = TEN_DROP_ROWS.get(code) or []
        shop_key = str(r.get("店铺") or "").strip()
        if any(rule["variant"] == variant and shop_key in rule["shops"] for rule in drop_rules):
            if sku not in dropped:
                dropped.append(sku)
            continue
        a = agg.get(sku)
        if a is None:
            a = agg[sku] = {
                "sku": sku, "code": code, "variant": variant, "size": size,
                "stock": 0.0, "transit": 0.0, "sales10": 0.0,
                "openOrders": 0.0, "daily": 0.0,
                "wh": {}, "whTransit": {}, "shops": set(), "sources": set(),
                "rawRows": 0,
            }
        a["rawRows"] += 1
        # 逐行**相加**的字段
        a["stock"] += num(r.get("代发库存"))
        a["transit"] += num(r.get("代发途中"))
        a["sales10"] += num(r.get("10天销量"))
        # ⚠ 款级字段：只取一次，绝不累加（否则销量会被放大成 6 倍）
        if "未交货订单数" in key_level:
            a["openOrders"] = max(a["openOrders"], num(r.get("未交货订单数")))
        else:
            a["openOrders"] += num(r.get("未交货订单数"))
        if "近7天日均" in key_level:
            # ⚠ 2026-11-11 实测（202504-5SetA-S 有 35 行）：看板的「近7天日均」是
            #   **款级**值，同一个「小款号」在 kansas / 加州3 / 恒信美西 各仓、
            #   以及 BS2 / BS 两个店铺下**都是同一个数**（22.142857）。
            #   所以既不能用 max()（会漏掉真实值），也不能逐行相加（会放大 6~7 倍）。
            #   正确做法：同一个「小款号」只取一次 —— 首次遇到就记下，后续行跳过。
            if sku not in daily_seen:
                daily_seen.add(sku)
                a["daily"] += num(r.get("近7天日均"))
        else:
            a["daily"] += num(r.get("近7天日均"))
        wh = str(r.get("仓库名称") or "").strip()
        if wh:
            a["wh"][wh] = a["wh"].get(wh, 0.0) + num(r.get("代发库存"))
            tr = num(r.get("代发途中"))
            if tr:
                a["whTransit"][wh] = a["whTransit"].get(wh, 0.0) + tr
        shop = str(r.get("店铺") or "").strip()
        if shop:
            a["shops"].add(shop)
        src = str(r.get("货源") or "").strip()
        if src:
            a["sources"].add(src)

    rows = []
    for a in agg.values():
        overseas = a["stock"] + a["transit"]
        daily = a["daily"]
        # 十部没有这三列 ⇒ 本页按九部口径自算，并标 derived=True
        sell_days = round(overseas / daily, 1) if daily > 0 else 0
        wh_days = round(a["stock"] / daily, 1) if daily > 0 else 0
        refill = max(0.0, round((60 - sell_days) * daily)) if daily > 0 else 0
        if daily <= 0:
            status = "滞销库存"
        elif a["stock"] <= 0:
            # 现货发不出去 —— 比"紧急补货"更该被看见（与九部页口径一致）
            status = "现货已断"
        elif sell_days < 30:
            status = "紧急补货"
        elif sell_days < 60:
            status = "正常补货"
        elif sell_days <= 80:
            status = "无需补货"
        else:
            status = "滞销库存"
        rows.append({
            "sku": a["sku"], "code": a["code"], "variant": a["variant"], "size": a["size"],
            "stock": a["stock"], "transit": a["transit"], "overseas": overseas,
            "daily": daily, "sellDays": sell_days, "refill": refill,
            "openOrders": a["openOrders"], "orderDays": 0, "whDays": wh_days,
            "status": status, "stockout": "", "stockoutNoTransit": "",
            "sales10": a["sales10"],
            "wh": {k: v for k, v in a["wh"].items() if v},
            "whTransit": a["whTransit"],
            "shops": sorted(a["shops"]),
            "sources": sorted(a["sources"]),
            "rawRows": a["rawRows"],
            "derived": True,
        })
    rows.sort(key=lambda r: (r["variant"], size_key(r["size"])))
    return {
        "key": "ten",
        "label": "十部（帕沃尔 + 恒信）",
        "short": "十部",
        "url": URL_TEN,
        "gen": str(snap.get("built_at") or ""),
        "totalRows": len(snap.get("rows") or []),
        "verify": "",
        "rows": rows,
        "dropped": dropped,
        "note": "代发库存 / 代发途中 / 10天销量 按「货源×店铺×仓库」逐行相加；"
                "未交货订单数 / 近7天日均 是款级值，只取一次（相加会翻好几倍）。"
                "可售天数 / 补货数量 / 库存状态 看板没有，由本页按九部同口径自算。",
    }


# --------------------------------------------------------------------------
# 汇总与趋势
# --------------------------------------------------------------------------
def empty_totals() -> dict:
    return {"stock": 0, "transit": 0, "overseas": 0, "openOrders": 0,
            "refill": 0, "daily": 0, "sales10": 0, "skus": 0, "sizes": 0,
            "urgent": 0, "normal": 0, "ok": 0, "dead": 0, "zero": 0,
            "lxTotal": 0, "lxHit": 0}


def sum_totals(rows: list[dict]) -> dict:
    t = empty_totals()
    for r in rows:
        for k in ("stock", "transit", "overseas", "openOrders", "refill", "daily", "sales10"):
            t[k] += num(r.get(k))
        # 总库存（恒信可用 + 帕沃尔两仓）：只累加匹配到的行，没匹配到的不当成 0 参与（会低估）
        if r.get("lxTotal") is not None:
            t["lxTotal"] = t.get("lxTotal", 0) + num(r.get("lxTotal"))
            t["lxHit"] = t.get("lxHit", 0) + 1
        t["skus"] += 1
    t["urgent"] = sum(1 for r in rows if r.get("status") == "紧急补货")
    t["normal"] = sum(1 for r in rows if r.get("status") == "正常补货")
    t["ok"] = sum(1 for r in rows if r.get("status") == "无需补货")
    t["dead"] = sum(1 for r in rows if r.get("status") == "滞销库存")
    t["zero"] = sum(1 for r in rows if num(r.get("stock")) <= 0)
    t["sizes"] = len({(r.get("code"), r.get("variant"), r.get("size")) for r in rows})
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in t.items()}


def build_styles(rows: list[dict], prev: dict) -> list[dict]:
    by_style: dict[str, list[dict]] = {}
    for r in rows:
        by_style.setdefault(r["code"], []).append(r)
    out = []
    for code in STYLES:
        rows_c = by_style.get(code) or []
        if not rows_c:
            out.append({"code": code, "variants": [], "totals": empty_totals()})
            continue
        for r in rows_c:
            pv = prev.get(r["sku"]) or {}
            r["prevStock"] = pv.get("stock")
            r["prevOverseas"] = pv.get("overseas")
        variants: dict[str, list[dict]] = {}
        for r in rows_c:
            variants.setdefault(r["variant"], []).append(r)
        vlist = []
        for name in sorted(variants, key=lambda v: (size_key(min(variants[v], key=lambda x: size_key(x["size"]))["size"]), v)):
            vrows = sorted(variants[name], key=lambda x: size_key(x["size"]))
            vlist.append({
                "variant": name,
                "note": VARIANT_NOTE.get(name, ""),
                "rows": vrows,
                "totals": sum_totals(vrows),
            })
        out.append({"code": code, "variants": vlist, "totals": sum_totals(rows_c)})
    return out


def load_history() -> dict:
    if not HISTORY.exists():
        return {}
    try:
        d = json.loads(HISTORY.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception as e:  # noqa: BLE001
        print("[stock-track] 历史文件损坏，忽略并重建：%s" % str(e)[:120])
        return {}


def board_day(gen: str) -> str:
    """快照按**看板生成时间**的日期归档，不按运行日期。

    反例（也是本脚本最容易犯的错）：17:00 跑、看板还没重算，抓到的是昨天那版；
    若按 today 记，趋势图会凭空虚增一个"今天"的点，且永远滞后一天。
    """
    txt = str(gen or "").strip()
    if len(txt) >= 10 and txt[:4].isdigit():
        return txt[:10]
    return date.today().isoformat()


def save_history(history: dict, source: str, day: str, rows: list[dict], gen: str) -> None:
    hist = history.setdefault(source, {})
    hist[day] = {
        "gen": gen,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rows": {r["sku"]: {"stock": r["stock"], "overseas": r["overseas"],
                            "transit": r["transit"]} for r in rows},
    }
    keep = sorted(hist)[-HISTORY_DAYS:]
    for k in list(hist):
        if k not in keep:
            hist.pop(k, None)
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(history, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def prev_rows(history: dict, source: str, day: str) -> dict:
    hist = history.get(source) or {}
    earlier = sorted(d for d in hist if d < day)
    if not earlier:
        return {}
    return (hist[earlier[-1]] or {}).get("rows") or {}


def history_view(history: dict, source: str) -> dict:
    hist = history.get(source) or {}
    days = sorted(hist)[-HISTORY_DAYS:]
    out = {"dates": days, "styles": {}}
    for code in STYLES:
        series = {"overseas": [], "stock": [], "transit": []}
        for d in days:
            rows = (hist.get(d) or {}).get("rows") or {}
            tot = {"overseas": 0.0, "stock": 0.0, "transit": 0.0}
            for sku, v in rows.items():
                if style_of(sku) != code:
                    continue
                for k in tot:
                    tot[k] += num((v or {}).get(k))
            for k in series:
                series[k].append(round(tot[k], 2))
        out["styles"][code] = series
    return out


def is_stale(gen: str) -> bool:
    txt = str(gen or "").strip()
    if not txt:
        return True
    return not txt.startswith(date.today().isoformat())


# --------------------------------------------------------------------------
# 九部新地址（WorkBuddy 分享页）取数
# --------------------------------------------------------------------------
def _http_json(url: str, payload: dict | None = None, timeout: int = 60) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json",
                 "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def fetch_space_board(file_id: str = NINE_FILE_ID, log=print) -> str:
    """把 WorkBuddy 分享页的「库存管理」脚本块取回来（里面就是 `const INV = {...}`）。

    为什么要三步（全是实测出来的，不是猜）
    --------------------------------------
    ① 分享页 `/p/<fileId>` 只是个 React 壳，**没有**内嵌数据；
    ② 真正的页面内容在
       `POST /space/api/page/share/publish/artifact/list  {"fileId": ...}`
       → 返回 `data.url`（静态站目录）与 `data.artifacts`（文件名清单）；
    ③ 该目录下有 `janus.data.json`（页面节点树）与页面 html；
       库存数据的 `const INV = {...}` 在节点树的某个 text 节点里。

    2026-11-13 实测：`<url>/TTSA9数据看板.html` 直接 GET 是 403，
    但 `janus.data.json` 可以匿名取 —— 所以走节点树，不走 html。
    """
    meta = _http_json(SPACE_ARTIFACT_API, {"fileId": file_id})
    body = meta.get("data") or {}
    base = str(body.get("url") or "")
    artifacts = [a.get("path") for a in (body.get("artifacts") or [])]
    if not base:
        raise ValueError("分享页没有返回静态地址：%s" % str(meta)[:200])
    log("    分享页发布物：%s（%s）" % ("、".join(map(str, artifacts)), base))
    tree = _http_json(base.rstrip("/") + "/janus.data.json", timeout=120)
    for v in tree.values():
        c = v.get("content") if isinstance(v, dict) else None
        if isinstance(c, str) and "const INV =" in c:
            return c
    raise ValueError("节点树里找不到 `const INV =`（库存管理板块被删了？）")


# --------------------------------------------------------------------------
# ②b 十部：看板下线后，按用户指定改用「领星总库存」口径
#
# 用户 2026-11-16：「那十部面板数据指定的那几款就按照我领星总库存的数据抓取」。
# 背景：十部看板 `warehouse-probe.app.workbuddy.host` 自 2026-11-14 起整站 403
# （九部 11-13 也是这么挂的，后来换成 WorkBuddy 分享页；十部没有新链接）。
# 所以十部不再去看板取数，直接用已经抓好、口径也最硬的领星那份：
#     实际库存 = 总库存 = 恒信可用（LM739 availableAmount）+ 帕沃尔 加州3 + Kansas
#     代发途中 = 恒信在途（transportAmount）+ 帕沃尔两仓代发途中
#     七天日均 = 十部库存管理表「总销售表」的 最近7天日均（与领星页同一份）
# 看板独有的「库存状态 / 补货数量 / 未交货订单 / 10天销量 / 预计断货日 / 店铺」
# 这几列没有数据源，页面在「领星口径」的十部里会把它们隐藏（见 index.vue 的 lxBacked）。
# --------------------------------------------------------------------------
def _pw_transit_map() -> dict:
    """帕沃尔两仓的「代发途中」按 款-套系-尺码 汇总（只读 pw-stock.json）。"""
    if not PW_JSON.exists():
        return {}
    try:
        d = json.loads(PW_JSON.read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return {}
    out: dict[tuple, float] = {}
    for it in d.get("items") or []:
        if str(it.get("wh") or "").strip() not in PW_WHS:
            continue
        code, variant, size = (it.get("code") or "", it.get("variant") or "",
                               it.get("size") or "")
        tr = num(it.get("transit"))
        if code and variant and size and tr:
            k = (code, variant, size)
            out[k] = out.get(k, 0.0) + tr
    return out


def _ledger_daily_map(log=print) -> dict:
    """十部库存表 → {款号-套系-尺码: {daily3, daily, daily14}}；失败就返回 {}。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import ledger_daily                            # noqa: PLC0415
        return ledger_daily.probe_daily_merged(log=log)
    except Exception as e:                             # noqa: BLE001
        log("  !! 十部库存表读不出来（七天日均会是 0）：%s" % str(e)[:120])
        return {}


def build_ten_from_linxing(lx: dict, lx_pairs: set | None = None, log=print) -> list[dict]:
    """把领星聚合结果摊成十部的「尺码行」（结构同看板，页面不用改）。

    `lx_pairs`：**领星自己有的「款号+套系」集合**（合并帕沃尔之前抓的）。
    ⚠ 2026-11-20 用户反馈「202504 哪来的 5SetC/5SetD，我们十部没有这两个变体」：
      帕沃尔那份会把别的渠道的整套变体（BN-/BV- 开头）也一起带进来，
      合并后就成了"十部有 5SetC"。所以这里只保留领星存在的「款号+套系」，
      帕沃尔只许补**尺码**，不许凭空长出变体。
    """
    if not lx:
        return []
    daily_map = _ledger_daily_map(log=log)
    pw_tr = _pw_transit_map()
    # 领星里"有货的款号"集合：用来区分「领星有这个款但没有这个套系」（要拦）
    # 与「领星压根没这个款」（纯帕沃尔款，保留）。
    lx_codes = {c for (c, _v) in lx_pairs} if lx_pairs else set()
    rows: list[dict] = []
    for (code, variant, size), v in sorted(lx.items()):
        if code not in STYLES:
            continue
        # 帕沃尔独有的**整套变体**：领星里这个款号有货、但没有这个套系 ⇒ 不算十部的款。
        # （领星压根没有这个款号的除外 —— 那种是纯帕沃尔款，如 207218，保留。）
        if lx_pairs is not None and (code, variant) not in lx_pairs and code in lx_codes:
            continue
        whs = {k: round(x, 2) for k, x in (v.get("whs") or {}).items() if x}
        pw = round(sum(q for k, q in whs.items()
                       if k.startswith("帕沃尔·") and k.split("·", 1)[1] in PW_WHS), 2)
        avail = round(num(v.get("avail")), 2)
        stock = round(avail + pw, 2)                   # = 总库存口径（用户 2026-11-05 定）
        transit = round(num(v.get("transit")) + pw_tr.get((code, variant, size), 0.0), 2)
        dv = daily_map.get("%s-%s-%s" % (code, variant, size)) or {}
        daily = num(dv.get("daily"))
        rows.append({
            "sku": "%s-%s-%s" % (code, variant, size),
            "code": code, "variant": variant, "size": size,
            "stock": stock,
            "transit": transit,
            "overseas": round(stock + transit, 2),
            "daily": round(daily, 2),
            "daily3": round(num(dv.get("daily3")), 2),
            "daily14": round(num(dv.get("daily14")), 2),
            "sellDays": round(stock / daily, 1) if daily > 0 else 0.0,
            "refill": None,
            "openOrders": None,
            "orderDays": None,
            "whDays": round(stock / daily, 1) if daily > 0 else 0.0,
            "status": "",
            "stockout": "",
            "stockoutNoTransit": "",
            "sales10": None,
            "shops": [],
            "wh": whs,
            "whTransit": {},
            "derived": True,
            "lxAvail": avail,
            "lxTotal": stock,
            "lxAllTotal": round(num(v.get("total")), 2),
            "lxWhs": whs,
            "lxAccts": sorted(v.get("accts") or ()),
        })
    log("    十部按领星口径生成 %d 行（日均来自十部库存表 %d 个键）"
        % (len(rows), len(daily_map)))
    return rows


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def grab(url: str, marker: str, wait_fresh: bool, max_wait: int,
         retries: int = 4, log=print, fetcher=None):
    """抓 + 解析。两层重试别混：

    ① 网络层（`retries` 次，退避 5/15/30/60 秒）：永远要做。实测 2026-10-28
       出现过 `WinError 10060`，紧接着再抓就成功；只抓一次会把整天数据丢掉。
    ② 新鲜度层（只有 wait_fresh）：看板自己 17:00 才重算，17:00 整点抓到的
       很可能还是昨天版本。等不到就标 stale，**绝不假装是新数据**。
       （2026-10-29 起任务改到 17:30 跑，通常已在重算之后，这一层基本空转。）

    `fetcher`：自定义取文本的函数（九部新地址不是「一个 html」，
    要经 `fetch_space_board()` 从节点树里取脚本块）；不传就走普通 GET。
    """
    deadline = time.time() + max_wait
    net_fail = 0
    waited_log = False
    while True:
        try:
            html = fetcher(log=log) if fetcher else fetch_html(url)
            data = extract_json_object(html, marker)
        except Exception as e:  # noqa: BLE001
            net_fail += 1
            log("    第 %d/%d 次失败：%s" % (net_fail, retries, str(e)[:110]))
            if net_fail >= retries:
                raise
            time.sleep(min(60, 5 * (2 ** (net_fail - 1))))
            continue
        net_fail = 0
        gen = str(data.get("gen") or data.get("built_at") or "")
        log("    抓取成功：生成 %s，rows=%d" % (gen or "(空)", len(data.get("rows") or [])))
        if not wait_fresh or not is_stale(gen):
            return html, data
        if time.time() >= deadline:
            log("    !! 等了 %d 秒仍是 %s（不是今天），先用这版并标 stale"
                % (max_wait, gen or "(空)"))
            return html, data
        if not waited_log:
            log("    还是 %s（不是今天），每 60 秒重抓，最多等 %d 秒…" % (gen or "(空)", max_wait))
            waited_log = True
        time.sleep(60)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="库存跟踪：九部 + 十部，6 款逐尺码")
    ap.add_argument("--source", choices=["nine", "ten", "all"], default="all")
    ap.add_argument("--wait-fresh", action="store_true")
    ap.add_argument("--max-wait", type=int, default=480)
    ap.add_argument("--wait-after", default="16:50",
                    help="只有当前时间 ≥ 这个时刻才启用 --wait-fresh")
    ap.add_argument("--no-linxing", action="store_true",
                    help="跳过领星全仓总库存（排障用；正常路径不要加，否则总库存列为空）")
    ap.add_argument("--print", dest="do_print", action="store_true")
    # ★ 2026-12-02：--source nine/ten 单源重抓时，默认会**覆盖掉**另一部（payload 只带本次的源）。
    #   夜班只重抓九部就必须带这个开关，否则十部凭空消失（实测过）。
    ap.add_argument("--keep-others", action="store_true",
                    help="单源重抓时保留磁盘上另一部的既有数据（--source nine 时保住十部）")
    args = ap.parse_args(argv)

    # 只有傍晚那一班（≥16:50）才值得等；手动补跑 / 排障都只想拿当前版本。
    # 2026-10-29 起该班次是 17:30（原 17:00），看板 17:00 已重算 ⇒ 一般不等。
    wait_fresh = args.wait_fresh
    if wait_fresh and args.wait_after:
        try:
            hh, mm = [int(x) for x in args.wait_after.split(":")]
            gate = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
            if datetime.now() < gate:
                print("[stock-track] 现在 %s，早于 --wait-after %s —— 不等待"
                      % (datetime.now().strftime("%H:%M"), args.wait_after))
                wait_fresh = False
        except ValueError:
            print("[stock-track] --wait-after 格式不对（要 HH:MM），忽略闸门")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    history = load_history()
    wanted = {"nine": ["nine"], "ten": ["ten"], "all": ["nine", "ten"]}[args.source]
    specs = {
        # 九部：新地址是 WorkBuddy 分享页，走 fetcher（见 fetch_space_board）
        "nine": (URL_NINE, "const INV =", parse_nine, fetch_space_board),
        # ⚠ 十部看板 2026-11-14 起整站 403，**已不再抓这里**；
        #   十部改为按领星口径生成（见 build_ten_from_linxing）。这条留着只作说明。
        "ten": (URL_TEN, "const SNAP =", parse_ten, None),
    }

    sources: dict[str, dict] = {}
    failures: list[str] = []

    # ---- ③ 总库存 = 领星（LM739 恒信）+ 帕沃尔（加州3 / Kansas）。两个源共用 ----
    # 为什么放在最前面：它是「总库存」列的唯一来源；拉失败不影响九部/十部
    # 本身的数据，只是总库存列出「—」，并在 JSON 里记 lxError 让页面说明原因。
    lx: dict = {}
    lx_pairs: set = set()          # 领星自己有的「款号+套系」（合并帕沃尔之前抓的）
    lx_error = ""
    pw_day = ""
    if args.source in ("nine", "ten", "all") and not args.no_linxing:
        print("[stock-track] 拉领星全仓库存（LM739 恒信；14450 帕沃尔已停用）")
        try:
            lx = fetch_linxing()
            # 必须在 merge_stock 之前取：合并后帕沃尔独有的整套变体也会混进来，
            # 十部/领星页都不该出现那种"我们根本没有的变体"（2026-11-20 用户要求）。
            lx_pairs = {(c, v) for (c, v, _s) in lx}
            print("    聚合出 %d 个「款+变体+尺码」（%d 个款号+套系）" % (len(lx), len(lx_pairs)))
        except Exception as e:  # noqa: BLE001
            lx_error = str(e)[:200]
            print("  !! 领星库存拉取失败（总库存列会显示 —）：%s" % lx_error)
        # 帕沃尔加州3 + Kansas：14450 停用后这是加州3 的唯一来源；
        # 2026-11-06 起只取这两个仓（总库存口径 = 恒信可用 + 这两个仓）。
        pw, pw_day = fetch_pw_total(PW_WHS)
        if pw:
            lx = merge_stock(lx, pw)
            print("    帕沃尔加州3/Kansas 并入 %d 个「款+变体+尺码」（生成于 %s）"
                  % (len(pw), pw_day or "—"))
            if pw_day[:10] and pw_day[:10] != date.today().isoformat():
                print("  !! 帕沃尔那份不是今天抓的（%s）—— 加州3 数字可能是旧的" % pw_day[:10])

    for key in wanted:
        if key == "ten":
            # ★ 2026-11-16 用户指定：十部看板 403 下线后，那几款按「领星总库存」抓。
            #   ⚠ 别再改回 grab(URL_TEN)：那个域名整站 403，抓一次白等 4 次退避。
            ten_rows = build_ten_from_linxing(lx, lx_pairs or None)
            if not ten_rows:
                print("  !! 十部改走领星口径，但领星没有可用数据（见上面 lxError）")
                failures.append(key)
                continue
            src = {
                "key": "ten",
                "label": "十部（半托管 · 领星口径）",
                "short": "十部",
                "url": "领星 LM739 + 帕沃尔库存页（十部看板 2026-11-14 起 403 下线）",
                "gen": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "kind": "linxing",
                "totalRows": len(ten_rows),
                "verify": "",
                "rows": ten_rows,
                "note": "十部看板已下线。按用户 2026-11-16 指定改用领星口径："
                        "实际库存 = 恒信可用 + 帕沃尔加州3 + Kansas；"
                        "七天日均取自十部库存管理表「总销售表」。",
            }
        else:
            url, marker, parser, fetcher = specs[key]
            print("[stock-track] 抓 %s：%s" % (key, url))
            try:
                html, data = grab(url, marker, wait_fresh, args.max_wait, fetcher=fetcher)
            except Exception as e:  # noqa: BLE001
                print("  !! %s 抓取失败：%s" % (key, str(e)[:180]))
                failures.append(key)
                continue
            (RAW_DIR / ("raw-%s.html" % key)).write_text(html, encoding="utf-8")
            src = parser(html)
            if not src["rows"]:
                print("  !! %s 解析到 0 行 —— 6 个款号一行都没匹配到，先看 %s"
                      % (key, RAW_DIR / ("raw-%s.html" % key)))
                failures.append(key)
                continue
        day = board_day(src["gen"])
        # ★ 先写历史再取趋势：反过来的话今天这个点永远进不了趋势图
        save_history(history, key, day, src["rows"], src["gen"])
        # 领星总库存挂到每个尺码行上（九部/十部各自按 款+变体+尺码 对齐）
        hit = attach_linxing(src["rows"], lx) if lx else 0
        prev = prev_rows(history, key, day)
        src["day"] = day
        src["styles"] = build_styles(src["rows"], prev)
        src["totals"] = sum_totals(src["rows"])
        src["history"] = history_view(history, key)
        src["stale"] = is_stale(src["gen"])
        src["lxHit"] = hit
        src["lxError"] = lx_error
        src["pwDay"] = pw_day
        src.pop("rows", None)  # 行都在 styles 里，别重复存一份
        sources[key] = src
        print("  → %d 个尺码行，%d 个款号，记在 %s%s；总库存命中 %d 行"
              % (sum(len(v["rows"]) for st in src["styles"] for v in st["variants"]),
                 len([st for st in src["styles"] if st["variants"]]), day,
                 "  ⚠ 不是今天" if src["stale"] else "", hit))

    if not sources:
        print("[stock-track] 两个源都没抓到数据，退出")
        return 2 if failures else 3

    # ★★ 2026-12-02（用户令「TEMU-Stock-LX-Evening 取消刷新领星改成更新九部面板数据」）：
    #   原来 payload 只用**本次抓的** sources 覆盖写盘 ⇒ `--source nine` 一跑，
    #   磁盘上那份十部就被抹掉了（实测：sources 只剩 nine，十部 115 行凭空消失）。
    #   夜班只想重抓九部，不能顺手把十部删掉 ⇒ 加 `--keep-others`：
    #   把磁盘上已有、本次没重抓的源**原样搬过来**。
    #   为什么不让调用方自己拼 json：样式/字段口径随时会变，搬字节最不容易错；
    #   而且保留的那份自带 generatedAt/stale，页面能自己说明"这是几点的数"。
    if getattr(args, "keep_others", False):
        try:
            prev = json.loads(PUBLIC_JSON.read_text(encoding="utf-8"))
            prev_src = prev.get("sources") or {}
            for _k, _v in prev_src.items():
                if _k not in sources and isinstance(_v, dict) and _v.get("styles"):
                    sources[_k] = _v
                    print("    保留上次的 %s（%d 行，生成于 %s）"
                          % (_k, sum(len(x.get("rows") or []) for st in _v["styles"]
                                     for x in st.get("variants") or []),
                             str(_v.get("generatedAt") or prev.get("generatedAt") or "-")))
        except FileNotFoundError:
            print("    --keep-others：磁盘上还没有上一份，跳过保留")
        except Exception as e:  # noqa: BLE001
            # 保留失败不该让本次抓到的数据也发不出去
            print("  !! --keep-others 读取上一份失败（本次数据照常写盘）：%s" % str(e)[:160])

    payload = {
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "styles": STYLES,
        "sources": sources,
        "failed": failures,
        "rule": {
            "note": "实际库存（本页主口径）= 代发库存：已经在海外仓、可以直接发的件数。"
                    "代发途中是还在路上的，不算可用。海外仓库存 = 实际库存 + 代发途中，只作参考。",
            "source": "九部取 TTSA-9 库存管理看板；十部看板 2026-11-14 起 403 下线，"
                      "自 2026-11-16 起按用户指定改走领星口径（恒信可用 + 帕沃尔两仓），"
                      "七天日均取十部库存管理表「总销售表 最近7天日均」。"
                      "总库存 = 恒信可用（领星 LM739 的 availableAmount）+ 帕沃尔库存页 "
                      "加州3 + Kansas 两仓代发库存 —— 不再用领星导出的 totalAmount。"
                      "14450（帕沃尔）领星账号 2026-11-02 已停用，加州3 改从帕沃尔库存页更新。",
        },
    }

    try:
        PUBLIC_JSON.parent.mkdir(parents=True, exist_ok=True)
        PUBLIC_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print("[stock-track] 落盘失败：%s" % str(e)[:200])
        return 4

    print("[stock-track] 已写 %s" % PUBLIC_JSON.relative_to(ROOT))
    for key, src in sources.items():
        t = src["totals"]
        print("  %-6s 实际库存 %-8s 途中 %-8s 海外仓 %-8s 未交货 %-8s 尺码 %d"
              % (src["short"], int(t["stock"]), int(t["transit"]), int(t["overseas"]),
                 int(t["openOrders"]), t["skus"]))
    if failures:
        print("  ⚠ 失败的源：%s（其余照常发布）" % "、".join(failures))

    if args.do_print:
        for key, src in sources.items():
            print("\n=== %s ===" % src["label"])
            for st in src["styles"]:
                for v in st["variants"]:
                    for r in v["rows"]:
                        print("  %-22s %-5s 实际 %6s 途中 %6s 日均 %5s 可售 %5s天 %s"
                              % (r["sku"], r["size"], int(r["stock"]), int(r["transit"]),
                                 r["daily"], r["sellDays"], r["status"]))
    return 0 if not failures else 0  # 部分失败仍按 0 退出：另一半已正常发布


if __name__ == "__main__":
    sys.exit(main())
