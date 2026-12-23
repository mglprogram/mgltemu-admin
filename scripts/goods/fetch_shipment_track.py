# -*- coding: utf-8 -*-
"""fetch_shipment_track.py —— 「货件跟踪」：以**领星入库单号**为主键的全程跟踪 + 到港→上架预测。

用户需求（2026-11-02 改版）
---------------------------
「其他单号改成入库单号，因为可以通过领星查，所以直接从领星每天抓取入库单号跟踪数据更全」
「根据到港日期和签收日期帮我预测到港之后，平均几天能签收送仓上架」

⇒ 数据源彻底换向：**领星 OMS 入库单是主表**（不再是货代的 Excel）。
   Excel（D:\\together\\head_mile\\货件跟踪\\*.xlsx）只用来做**到港→签收的样本标定**。

三条数据流
----------
① 领星 OMS 入库单（主表，OpenAPI v1，两个账号都拉）
     · /openapi/v1/inboundOrder/pageList   pageSize ≤ 50（>100 报 10002）
     · /openapi/v1/inboundOrder/detail     批量 ≤ 50 个入库单号
   入库单号形如 IB106261031S0 / IB003261024RZ，前缀区分账号：
     LM739（ZOO WAREHOUSE ⑥美西）→ IB106…
     14450（帕沃尔 加州3仓）      → IB003…
   明细给 inboundSkuVOList[]（sku / productName / quantity）+ 状态时间
   （orderCreateTime / receivedEndTime / shelfEndTime / canceledTime）。

② 恒信轨迹（http://hengxe.nextsls.com/tracking/app，免登录，一次一个单号）
     /tracking/app?inajax=1&tracking_number=<入库单号>
   只用来拿**【到港】节点**和最新节点；恒信没有【到港】节点时回落到 Excel 的到港日期。
   ⚠ 帕沃尔（14450 / IB003…）的单在恒信查不到 —— 那批只用 OMS 状态，不编造轨迹。

③ 货件追踪表（D:\\together\\head_mile\\货件跟踪\\*.xlsx，历史留档）
   只取「到港日期 / 签收日期」两列做**标定样本**，不参与逐票展示。

预测口径
--------
    到港 → 送仓上架 的间隔，按**渠道**分别统计（中位数为主，均值/P80 备查）：
        美森   ≈ 4~5 天
        以星   ≈ 8~9 天
        盐田   ≈ 10~11 天
        未知   ≈ 全体中位数
    预测上架日 = 到港日 + 该渠道中位天数
    超期     = 今天 > 预测上架日，且 OMS 还没到「已上架」

渠道怎么认：OMS 入库单的 remark 字段（以星 / 盐田 / 美森），空则「未知」。
（实测 remark 与 Excel「渠道」列一一对应：以星→ZIMKP，盐田→TRK，美森→MLLKP。）

产物
----
    temu-admin/public/data/shipment-track.json   前端直接 fetch
    out/shipment-track/last.json                 同一份（排障用）

用法
----
    python scripts/goods/fetch_shipment_track.py              # 全量（两个账号）
    python scripts/goods/fetch_shipment_track.py --no-track   # 不查恒信（只看 OMS）
    python scripts/goods/fetch_shipment_track.py --account LM739
    python scripts/goods/fetch_shipment_track.py --print

退出码
------
    0 成功；2 OMS 不完整；3 恒信请求全部失败；4 落盘失败；7 帕沃尔失败
"""
from __future__ import annotations

import argparse
import glob
import tempfile
import json
import os
import re
import statistics
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_JSON = ROOT / "temu-admin" / "public" / "data" / "shipment-track.json"
OUT_DIR = ROOT / "out" / "shipment-track"
OMS_LIB = ROOT / "scripts" / "oms" / "lib"

# 历史货件追踪表留档目录（只用来标定「到港→签收」的天数）
EXCEL_DIRS = [Path(r"D:\together\head_mile\货件跟踪")]

try:
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

TRACK_API = "http://hengxe.nextsls.com/tracking/app"

# 乐航（帕沃尔头程那批的货代）。用户 2026-11-13 给的信息：
#   账号 博盈通豪 / http://lehang.nextsls.com/tms/wos/home → 运单 → 输帕沃尔单号 → 路由信息
#
# 好消息：**不需要登录**。乐航和恒信是同一套 ParcelOS，查件接口同样是
#   GET /tracking/app?inajax=1&tracking_number=<帕沃尔参考单号>
# 实测直接传帕沃尔单号（144503077）就返回 shipment_id=LH10060432 与整段轨迹；
# 传 LH 运单号反而更稳（两者都能查，LH 号在 shipment_id 字段里）。
# 我试过 /tms/wos 后台那套 REST（/rest/tms/wos/shipment/lists）——
# 登录能拿到 token，但列表接口对任何 body 形状都回 500，绕不过去。
# 所以走 tracking/app 这个公开查件口，别再去啃后台接口。
LEHANG_API = "http://lehang.nextsls.com/tracking/app"

#: 乐航「服务」列缓存：{LH运单号: "以星卡派-包税"}。
#: 由 scripts/pw_orders/fetch_lehang_channel.py 生成（浏览器读 DOM，
#: 因为乐航的列表 REST 接口对任何 body 都回 500，且 tracking/app 不返回服务）。
LEHANG_CHANNEL_JSON = ROOT / "out" / "lehang" / "channel_map.json"

# 恒信只覆盖 LM739 这家（ZOO WAREHOUSE ⑥美西）。
# 帕沃尔（14450 / IB003…，加州3仓）的单在恒信查不到 —— 它在**乐航**。
TRACK_ACCOUNT = "LM739"

# 14450 的领星 OpenAPI **已停用**（用户 2026-11-02：还在回数据但不再更新，
# 实测最新 orderCreateTime 停在 2026-10-24，此后新单进不来）。
# 所以这一路整体切换成「帕沃尔头程」抓，OMS 那边直接跳过 —— 否则会留一堆
# 永远不会变的僵尸行，把「待入库 228」这类数字撑大。
PW_DISABLED_ACCOUNT = "14450"

# 每个账号对应的**货代查件页**（用户 2026-11-02 给出 14450 的链接；
# 2026-11-13 换成乐航的官方查件页，浏览器落地就能看到轨迹）。
# 两边都支持 `numbers=` 预填并自动查询（实测 numbers= 比 number= 有效）。
# ⚠ 2026-11-19：乐航页面是 **umi hash 路由 + `numbers=`**，两处都得对。
#   · 路由段必须在 `#` 后面：`/tracking/app#/tracking?numbers=LH…`
#     （写成 `/tracking/app?numbers=…` 没有 hash 路由 ⇒ 渲染「404页面」）
#   · 参数名是 `numbers`（逗号分隔，最多 20 个）；`tracking_number` 只有
#     `&inajax=1` 的 JSON 接口才认，页面不认。
TRACK_PAGE = {
    "LM739": "http://hengxe.nextsls.com/tracking/app#/tracking?numbers={no}",
    "14450": "http://lehang.nextsls.com/tracking/app#/tracking?numbers={no}",
}

# OMS 入库单状态
OMS_STATUS = {0: "草稿", 1: "待入库", 2: "收货中", 3: "已收货", 4: "已上架",
              5: "已取消", 6: "待审核", 7: "驳回"}

# 恒信物流状态
LOG_STATUS = {"ready": "已下单", "picked": "已提柜", "in_transit": "转运中",
              "delivered": "已签收", "received": "已收货", "exception": "异常"}

# 最新节点里出现这些词 → 当前就是异常/延迟
ABNORMAL_WORDS = ("延迟", "延误", "异常", "转船", "管控", "查验", "甩柜", "退关")

# 渠道（OMS remark）→ 展示名。remark 空 ⇒ 未知
CHANNEL_LABEL = {"以星": "以星 ZIMKP", "盐田": "盐田 TRK", "美森": "美森 MLLKP", "": "未知"}

# 到港→上架 的兜底中位数（样本不足时用；实测全体 7~9 天）
FALLBACK_LEAD = 8

# ★ 2026-11-18 用户给的新口径：到港 → 送仓上架 = 按**渠道固定的送仓星期**（乐航按周排班），
#   被查验再加两周放行。规则在 scripts/goods/headmile_eta.py + config/headmile_eta.json。
#   三个真值例子：11.15 周日到（美森）→ 11.21 周六；11.16 一（以星）→ 11.24 二；
#                 11.17 二（盐田）→ 11.27 五。
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:  # noqa: SIM105
    import headmile_eta as HETA  # noqa: E402
except Exception as _e:  # noqa: BLE001
    HETA = None
    print("[eta] 头程上架口径模块不可用：%s" % _e)

# ★ 帕沃尔（14450）的「发货 → 上架」总天数，按渠道给（用户 2026-11-05 指定）：
#     以星 35 天 / 美森 25 天 / 盐田 45 天
#
# 为什么不能用领星那套「到港→上架」：帕沃尔侧**没有到港节点**，只有
# 「预计到货时间（ETA）」和「海外仓入库时间」。ETA 实测是「到港/到仓」而不是
# 「可发」，美森那批 ETA 一律 20 天、实际入库 22~28 天（中位 26.5），
# 所以 ETA 直接当上架日会系统性偏早。
# 用户给的是**从下单日（帕沃尔 addTime）起算**到能上架的整段，直接用它最省事，
# 也跟库存跟踪页悬浮里显示的渠道对得上。
PW_CHANNEL_DAYS = {"以星": 35, "美森": 25, "盐田": 45}
#: 渠道没标注时按三者中位推（并明确标出来，不装作知道）
PW_UNKNOWN_DAYS = 35

SIZE_RE = re.compile(r"-(XXS|XS|S|M|L|XL|XXL|XXXL|[2-6]XL)$", re.I)
# 「到港」节点。两家写法差很多，按可信度分三档：
#   恒信  【到港】已于10/21抵达USLSA
#   乐航  货船已到港了 ／ 已靠港，正在卸柜中 ／ 已卸船
# 前两档是**真的到港**（命中即用）；「预计…到港」只在没有前者时兜底。
# ⚠ 绝不把「已签收 / 签收完成」当到港：那是最后一步，用它算「到港→上架」
#   会得到 0 天（签收和上架同一天），把整张预测标定带崩。
#   （2026-11-13 实测踩过：中位从 9 天掉到 0 天。）
ARRIVE_RE = re.compile(r"【到港】|已到港|到港了|已经到港|已靠港|已卸船")
ARRIVE_FORECAST_RE = re.compile(r"预计[^。；]{0,20}到港|预计到港|预计[^。；]{0,10}靠港")
# ★ 2026-11-19 补：恒信的**船期节点**也带新 ETA，而且常常是查验之后货代给的**最新**到港时间：
#     `【开船】… ATD：11/18 | ETA：12/01`
#     `【抵港延迟】新ETA: 2026-11-19`
#   这些节点以前不算「到港预报」，于是「查验作废」会把**查验之后刚更新的 ETA** 一起误杀，
#   把「已经有新船期」的票也清空到港日。这里把它们也算作预报来源。
# 预报来源 = 上面两组任一命中
FORECAST_SRC_RE = re.compile(
    r"预计[^。；]{0,20}到港|预计到港|预计[^。；]{0,10}靠港|新ETA|ETA\s*[：:]|\bETA\b|抵港延迟|到港时间")
# ★ 2026-11-19 用户口径：「碰到最新物流节点出现国内外海关查验，这个预计到港就不准确了，
#   要清除预计的到港日期，等最新的节点出现最新的离港和到港时间」
#   ⇒ 只有当**查验节点比最新的那条到港预报更新**时，那条预报才作废；
#     查验之后货代又给了新的 ETA（新的开船/到港时间），就采信新的那条。
INSPECT_ANY_RE = re.compile(r"查验|海关查")
# ★ 2026-11-19 用户反馈（IB106261013RT）：「这种国内海关查验的情况，预计的到港时间要
#   重新计算，根据给出的 ATD：11/11 | ETA：11/22；而不是一直固定一个到港日期和预测上架的日期」。
#   那票的轨迹长这样（新的在前）：
#     11-12 【开船】ATD：11/11 | ETA：11/22     ← 查验后重装后重新开船
#     11-10 【报关】…
#     11-08 【装柜】… ETD：11/11 | ETA：11/22
#     11-05 【到港】已于11/03抵达USLSA          ← 旧船期的到港，早就作废了
#   ⇒ 到港节点**比更新的「装柜/开船/起运」节点更旧**时，那条「到港」不算数
#     （货不可能 11-03 在洛杉矶、11-08 又回上海装柜），改用最新的 ETA。
DEPART_RE = re.compile(r"【装柜】|【开船】|【起运】|已开船|已装柜|起运")
# 轨迹正文里的「已于10/21抵达」—— 这个 10/21 才是真正到港日。
# 节点自己的 time 是**录入时间**，实测会比真实到港晚一天
# （10-22 09:53 录入「已于10/21抵达USLSA」）。不解析它，到港日会系统性偏晚。
MMDD_RE = re.compile(r"已[于在]\s*([0-9]{1,2})/([0-9]{1,2})")
# 乐航的日期写法没有「已于」前缀，且**三种格式混用**，必须都认：
#   预计11/03到港        → 11/03
#   预计到港时间为美国时间2026-08-25 00:00:00 → 2026-08-25
#   预约美国时间2026-08-26 00:00:00提柜 → 2026-08-26
BARE_MMDD_RE = re.compile(r"([0-9]{1,2})/([0-9]{1,2})")
# ⚠ 2026-11-19 补：乐航/恒信也常用**连字符**写月日（`预计12-01到港`、`ETD：11-18 | ETA：12-01`）。
#   只认 MM/DD 时这些句子解析不出日期，`arrive_from_trace` 会退回**节点录入时间**，
#   于是「预计12-01到港」被当成 11-16 到港 —— 预测上架日整片偏早。
#   排除已被完整日期吃掉的部分（`2026-11-16` 里不能把 `11-16` 再匹配一次）。
DASH_MMDD_RE = re.compile(r"(?<![\d/-])([0-9]{1,2})-([0-9]{1,2})(?![\d-])")
FULL_DATE_RE = re.compile(r"(20[0-9]{2})[-/]([0-9]{1,2})[-/]([0-9]{1,2})")


def arrive_from_trace(info: str, node_time: str) -> date | None:
    """从到港节点取真实到港日：优先正文里的日期，取不到才用节点时间。

    正文日期有三种写法（见 BARE_MMDD_RE / FULL_DATE_RE 注释），按可用性依次取：
      1) 「已于10/21」这种带前缀的 MM/DD（恒信口径，最可信）
      2) 完整日期 `2026-08-25`（乐航「预计到港时间为美国时间2026-08-25」）
      3) 裸 MM/DD（乐航「预计11/03到港」）

    跨年按「节点时间的年份」定；比节点日期晚超过 180 天视为跨年。
    ⚠ 一律**取最晚的那个候选**：同一句话里常有「开船日 + 到港日」两个日期
      （「10/24已开船，预计11/03到港」），到港是更晚的那个；
      「预计到港时间为 2026-08-25」里也只有一个是到港日。
    """
    node = pdate(node_time)
    base_year = node.year if node else date.today().year
    text = info or ""

    def _fix(d: date) -> date:
        if node and (d - node).days > 180:
            try:
                return date(d.year - 1, d.month, d.day)
            except ValueError:
                return d
        return d

    # 1) 恒信口径：已[于在] MM/DD
    m = MMDD_RE.search(text)
    if m:
        try:
            mm, dd = int(m.group(1)), int(m.group(2))
            if 1 <= mm <= 12 and 1 <= dd <= 31:
                return _fix(date(base_year, mm, dd))
        except ValueError:
            pass

    cands: list[date] = []
    # 2) 完整日期（先把这些区间标出来，免得下面的 11-16 把 2026-11-16 再吃一遍）
    taken: list[tuple[int, int]] = []
    for fm in FULL_DATE_RE.finditer(text):
        taken.append((fm.start(), fm.end()))
        try:
            cands.append(_fix(date(int(fm.group(1)), int(fm.group(2)), int(fm.group(3)))))
        except ValueError:
            continue

    def _overlaps(a: int, b: int) -> bool:
        return any(a < te and b > ts for ts, te in taken)

    def _add(mm: int, dd: int, span: tuple[int, int]) -> None:
        if not (1 <= mm <= 12 and 1 <= dd <= 31):
            return
        try:
            d = _fix(date(base_year, mm, dd))
        except ValueError:
            return
        # 离节点时间超过 60 天的裸日期基本是别的东西（ETD/预约），丢掉
        if node and abs((d - node).days) > 60:
            return
        cands.append(d)

    # 3) 裸 MM/DD
    for bm in BARE_MMDD_RE.finditer(text):
        if _overlaps(bm.start(), bm.end()):
            continue
        try:
            _add(int(bm.group(1)), int(bm.group(2)), (bm.start(), bm.end()))
        except ValueError:
            continue
    # 4) 裸 MM-DD（乐航 `预计12-01到港` / `ETD：11-18 | ETA：12-01`）
    for dm in DASH_MMDD_RE.finditer(text):
        if _overlaps(dm.start(), dm.end()):
            continue
        try:
            _add(int(dm.group(1)), int(dm.group(2)), (dm.start(), dm.end()))
        except ValueError:
            continue

    if not cands:
        return node
    return max(cands)


def log(msg: str) -> None:
    print(msg, flush=True)


def pdate(s) -> date | None:
    """'2026-10-21 09:53:12' / datetime / '2026/10/21' → date"""
    if s is None or s == "":
        return None
    if isinstance(s, datetime):
        return s.date()
    if isinstance(s, date):
        return s
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", str(s).strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def arrive_of(traces: list[dict]) -> tuple[date | None, str]:
    """从一串轨迹里取「到港日」→ (date, 来源)。

    两段式，因为两家货代的措辞不一样：
      1) **真的到港**：`【到港】` / `已到港` / `到港了` —— 最可信，命中即用
      2) **预计到港**：`预计11/29到港` —— 只有没命中 (1) 时才兜底，
         且只认「不晚于今天 + 30 天」的预报，太远的未来日期不算到港
         （否则「预计12/24到港」会让一票还在海上的货显示成已到港）。
    轨迹一般是倒序（最新在前），所以第 (1) 段取**第一条命中的**最新事实节点。

    ★ 2026-11-19 用户口径（两条）：

      ① 「碰到最新物流节点出现国内外海关查验，这个预计到港就不准确了，
         要清除预计的到港日期，等最新的节点出现最新的离港和到港时间」
         ⇒ 预报之后又出现**查验**节点，那条预报作废（遍历时记录是否已过查验）。

      ② 「这种国内海关查验的情况，预计的到港时间要重新计算，根据给出的
         ATD：11/11 | ETA：11/22；而不是一直固定一个到港日期和预测上架的日期」
         ⇒ **旧船期的到港节点也要作废**。IB106261013RT 的轨迹是：
              11-12【开船】ATD：11/11 | ETA：11/22
              11-08【装柜】ETD：11/11 | ETA：11/22
              11-05【到港】已于11/03抵达USLSA      ← 旧船期，早作废了
            货不可能 11-03 在洛杉矶、11-08 又回上海装柜。
          ⇒ 判据：到港节点**之后（更靠下的位置）还有更新的「装柜/开船/起运」节点**，
            说明这票重新装柜重开了，那条到港不算数，改用最新的 ETA。
    """
    today = date.today()
    for idx, t in enumerate(traces):
        info = t.get("info") or ""
        if not ARRIVE_RE.search(info):
            continue
        # ② 到港之后再出现「装柜/开船/起运」⇒ 这是旧船期的到港，跳过
        newer_departed = any(
            DEPART_RE.search(u.get("info") or "") for u in traces[:idx]
        )
        if newer_departed:
            break
        d = arrive_from_trace(info, t.get("time") or "")
        if d:
            return d, "track"
    # 预报段：新的在前，边走边看有没有「比这条更晚」的查验节点
    saw_inspection = False
    for t in traces:
        info = t.get("info") or ""
        if FORECAST_SRC_RE.search(info):
            if saw_inspection:
                # 这条预报前面（更新的位置）已经出现过查验 ⇒ 预报作废
                continue
            d = arrive_from_trace(info, t.get("time") or "")
            if d and (d - today).days <= 30:
                return d, "forecast"
            continue
        if INSPECT_ANY_RE.search(info):
            saw_inspection = True
    return None, ""


def forecast_voided(traces: list[dict]) -> bool:
    """预报到港是否被「更新的查验节点」作废（2026-11-19 用户口径）。

    轨迹新的在前：只有当**比最新那条到港预报更新的位置**出现过查验节点，
    这条预报才不准（船期会被打乱），页面应清空到港日期、等货代给新的开船/到港时间。
    查验之后货代又发了新的 ETA（`【开船】… ETA：12/01`、`【抵港延迟】新ETA:`），
    那条更新、排在查验前面，照常采信 —— 用户说的正是「等最新的节点出现最新的
    离港和到港时间」。

    已经有**真的到港**节点时一律返回 False —— 货都到了，预报作不作废都不影响判断，
    拿「查验已放行，待提柜回仓」这类节点去撤掉真实到港日会把页面搞乱。
    例外（2026-11-19 第二条口径）：那条「真的到港」是**旧船期**的
    —— 到港之后又出现「装柜/开船/起运」⇒ 正常那套已经把它忽略了，
    这里同样要按「预报作废」处理，交给最新的 ETA。
    """
    for idx, t in enumerate(traces or []):
        info = t.get("info") or ""
        if not ARRIVE_RE.search(info):
            continue
        if any(DEPART_RE.search(u.get("info") or "") for u in (traces or [])[:idx]):
            break                      # 旧船期的到港，继续往下看预报/查验
        return False                   # 有效的真实到港
    for t in traces or []:
        info = t.get("info") or ""
        if INSPECT_ANY_RE.search(info) and not ARRIVE_RE.search(info):
            return True
        if FORECAST_SRC_RE.search(info):
            return False
    return False


# --------------------------------------------------------------------------- ① 领星 OMS
def oms_accounts() -> list[tuple[str, str, str]]:
    acc_file = ROOT / "scripts" / "oms" / "oms_accounts.local.json"
    if not acc_file.exists():
        return []
    data = json.loads(acc_file.read_text(encoding="utf-8-sig"))
    return [(a.get("tag") or "?", a["appKey"], a["appSecret"])
            for a in (data.get("accounts") or [])
            if a.get("appKey") and a.get("appSecret")]


def _read_account(client, tag: str) -> list[dict]:
    ids = {}
    page = 1
    while True:
        resp = client.post("/openapi/v1/inboundOrder/pageList",
                           {"page": page, "pageSize": 50})
        data = resp["data"]
        total = int(data["total"])
        records = data["records"]
        if not isinstance(records, list) or total < 0:
            raise ValueError(f"{tag} 第 {page} 页格式异常")
        before = len(ids)
        for row in records:
            no = row.get("inboundOrderNo")
            if not no:
                raise ValueError(f"{tag} 第 {page} 页缺单号")
            ids[no] = None
        if len(ids) == total:
            break
        if len(ids) > total or len(ids) == before:
            raise ValueError(f"{tag} 第 {page} 页数量异常 {len(ids)}/{total}")
        page += 1

    rows = []
    numbers = list(ids)
    for start in range(0, len(numbers), 50):
        batch = numbers[start:start + 50]
        details = client.post("/openapi/v1/inboundOrder/detail",
                              {"inboundOrderNoList": batch})["data"]
        if (not isinstance(details, list) or len(details) != len(batch)
                or {d.get("inboundOrderNo") for d in details} != set(batch)):
            raise ValueError(f"{tag} 详情第 {start // 50 + 1} 批单号不匹配")
        rows.extend(dict(d, _account=tag) for d in details)
    return rows


def fetch_inbound(only: str = "") -> list[dict]:
    """把两个账号的入库单全量拉下来（含 SKU 明细）。"""
    sys.path.insert(0, str(OMS_LIB))
    from oms_client import OmsClient  # noqa: E402

    out: list[dict] = []
    for tag, key, secret in oms_accounts():
        if only and tag != only:
            continue
        client = OmsClient(key, secret)
        # 14450 的 OMS 仅用于历史标定，失败时丢弃整个账号的样本。
        try:
            batch_rows = _read_account(client, tag)
        except Exception as exc:
            if tag != PW_DISABLED_ACCOUNT or only:
                raise
            log(f"  ! OMS[{tag}] 标定不可用，跳过：{type(exc).__name__}")
            continue
        log(f"    OMS[{tag}] 入库单 {len(batch_rows)} 张")
        out.extend(batch_rows)

    # 跨账号同号时优先保留主表，避免标定样本覆盖在途单。
    seen = {}
    for d in out:
        no = str(d["inboundOrderNo"])
        if no not in seen or d["_account"] == TRACK_ACCOUNT:
            seen[no] = d
    return list(seen.values())


# --------------------------------------------------------------------------- ② 恒信
#: 直连 opener。**必须显式清空代理**：
#: `urllib` 默认读 `HTTP(S)_PROXY` 环境变量，而本机那个值可能指向已经关掉的端口
#: （2026-11-05 实测：环境变量还写着 10808，代理软件已换到 7897 ⇒ 每个请求
#: ConnectionRefusedError，恒信轨迹 0/358 全灭）。恒信是境内域名，直连即可。
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(url: str, timeout: int = 25, retries: int = 3) -> dict | None:
    last = None
    for n in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                               "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"),
                "Accept": "application/json, text/plain, */*",
            })
            with _DIRECT.open(req, timeout=timeout) as res:
                return json.loads(res.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            last = e
            if n + 1 < retries:
                import time
                time.sleep(0.5 * (n + 1))
    return None


def expand_lehang_ref(ref: str) -> list[str]:
    """把乐航的 `client_reference` 展开成一个个帕沃尔参考单号。

    乐航合并票有**三种**写法（2026-11-17 实测，同一个账号都会出现）：

      ① 顿号全号         144503040、144503042、144503043、144503045
      ② 首号完整 + 斜杠   144503050/054/055/058/046/049
      ③ **截断 + 斜杠**   03051/2/3/6/7/047/8/059        ← 最坑的一种
      ④ 混合（②③ 混用）  144503062/3/4/03065/066

    ③ 的前 5 位被省掉了，只留 `03051` 和 `2/3/6/7`、`047`、`8/059`。

    展开规则只有一条 —— **每段替换累计号的最后 len(段) 位**：
        累计 144503051，段 `2`   → 去掉末 1 位再拼 2   → 144503052
        累计 144503053，段 `047` → 去掉末 3 位再拼 047 → 144503047
        累计 144503047，段 `8`   → 去掉末 1 位再拼 8   → 144503048
        累计 144503048，段 `059` → 去掉末 3 位再拼 059 → 144503059
        累计 144503064，段 `03065` → 去掉末 5 位再拼   → 144503065
    首段若是 5 位截断（`03051`），先补 `1445` 成 9 位 `144503051`。

    只保留形如 `1445xxxxx` 的号；FBA/IB 之类的前缀直接丢弃 ——
    那些不是帕沃尔参考单号，回填上去只会污染数据。
    """
    out: list[str] = []

    def _push(v: str) -> None:
        v = (v or "").strip()
        if re.fullmatch(r"1445\d{5}", v) and v not in out:
            out.append(v)

    for seg in re.split(r"[、,，;；\s]+", ref or ""):
        if not seg:
            continue
        if "/" not in seg:
            _push(seg)
            continue
        parts = [p.strip() for p in seg.split("/") if p.strip()]
        if not parts:
            continue
        head = parts[0]
        if len(head) == 5:                   # 03051 → 144503051
            head = "1445" + head
        if not re.fullmatch(r"1445\d{5}", head):
            continue
        cur = head
        _push(cur)
        for p in parts[1:]:
            if len(p) > 9:                   # 整号直接覆盖（异常写法兜底）
                cur = p
            else:
                cur = cur[: len(cur) - len(p)] + p
            _push(cur)
    return out


# ★ 2026-12-16：OMS 单号写错/被取消时的箱唛别名。
#   用户会在 remark 里写「箱唛贴的是这个入库单 IB…（被不小心取消了）」，
#   此时真正的货代轨迹挂在那个别名单号下，必须用别名查，否则轨迹全空。
ALIAS_IN_REMARK_RE = re.compile(r"箱唛.{0,20}?(IB\d{9,}[A-Z0-9]*)")


def track_no_of(d: dict) -> str:
    """这票**实际该拿去查货代轨迹的单号**。

    默认用入库单号本身；remark 里写了「箱唛贴的是 IBxxxxx」时用那个别名
    （2026-12-16 实例：IB106261210RS 的箱唛贴的是 IB106261209RX，后者被误取消）。
    """
    no = str(d.get("inboundOrderNo") or "")
    m = ALIAS_IN_REMARK_RE.search(str(d.get("remark") or ""))
    return m.group(1) if m else no


def fetch_track(no: str, api: str = TRACK_API) -> dict:
    """查一票的轨迹。`api` 选货代：恒信（LM739）或乐航（帕沃尔那批）。

    两家是同一套 ParcelOS，返回结构完全一致（data.shipment.traces），
    所以共用一个解析。查不到时 status=0 且没有 shipment，按 ok=False 处理。
    """
    if not no:
        return {"ok": False, "status": "", "statusText": "", "traces": []}
    url = f"{api}?inajax=1&tracking_number={urllib.parse.quote(no)}"
    j = http_json(url)
    if not isinstance(j, dict):
        return {"ok": False, "_request_failed": True, "traces": [],
                "status": "", "statusText": ""}
    sh = ((j or {}).get("data") or {}).get("shipment") or {}
    traces = [{"time": str(t.get("time") or ""), "info": str(t.get("info") or "").strip()}
              for t in (sh.get("traces") or [])]
    st = str(sh.get("status") or "")
    return {
        "ok": bool(sh),
        "shipmentId": str(sh.get("shipment_id") or ""),
        "clientRef": str(sh.get("client_reference") or ""),
        "status": st,
        "statusText": LOG_STATUS.get(st, st),
        "parcels": sh.get("parcel_count"),
        "traces": traces,
    }


# --------------------------------------------------------------------------- ③ Excel 标定样本
def excel_samples() -> dict[str, dict]:
    """从历史货件追踪表取「到港日期 / 签收日期」，按入库单号索引。"""
    out: dict[str, dict] = {}
    for base in EXCEL_DIRS:
        if not base.exists():
            continue
        for p in sorted(base.glob("*.xlsx")):
            if p.name.startswith("~$"):
                continue
            try:
                import openpyxl
                wb = openpyxl.load_workbook(p, data_only=True)
            except Exception:  # noqa: BLE001
                continue
            for ws in wb.worksheets:
                head = {}
                for c in range(1, 16):
                    v = ws.cell(2, c).value
                    if v:
                        head[re.sub(r"\s+", "", str(v))] = c
                if "到港日期" not in head or "其他单号" not in head:
                    continue
                for r in range(3, ws.max_row + 1):
                    no = str(ws.cell(r, head["其他单号"]).value or "").strip()
                    if not no:
                        continue
                    arr = pdate(ws.cell(r, head["到港日期"]).value)
                    sig = pdate(ws.cell(r, head["签收日期"]).value) if "签收日期" in head else None
                    ch = ""
                    if "渠道" in head:
                        ch = str(ws.cell(r, head["渠道"]).value or "")
                    old = out.get(no)
                    # 优先保留「有签收日期」的那条；同样有则保留文件更新的
                    if old is None or (old["sign"] is None and sig is not None):
                        out[no] = {"arrive": arr, "sign": sig, "channelText": ch}
    return out


# --------------------------------------------------------------------------- 拼装
def channel_of(remark: str) -> str:
    r = (remark or "").strip()
    if r in ("以星", "盐田", "美森"):
        return r
    # ★ 2026-12-16：remark 带括号补充说明时也要认渠道，例如
    #   「以星（箱唛贴的是这个入库单 IB…，被不小心取消了）」——
    #   只认整串相等会把这票渠道判成「未知」，到港后按未知渠道推上架日。
    for k in ("以星", "美森", "盐田"):
        if r.startswith(k):
            return k
    return ""


def build_lead_stats(rows: list[dict], excel: dict[str, dict]) -> dict:
    """统计「到港 → 送仓上架」的天数，按渠道分组。

    样本两路合起来：
      · Excel：到港日期 → 签收日期（历史 7 份表，111 条有签收）
      · OMS ：恒信【到港】节点 → shelfEndTime（更实时，且覆盖新单）
    同一张单两路都有时只取 Excel（那是货代确认过的签收）。
    """
    by_ch: dict[str, list[int]] = defaultdict(list)
    allv: list[int] = []
    for r in rows:
        a = r.get("_arrive")
        if not a:
            continue
        shelf = pdate(r.get("shelfEndTime"))
        if not shelf:
            continue
        d = (shelf - a).days
        if d < 0 or d > 60:
            continue
        ch = channel_of(r.get("remark") or "")
        by_ch[ch].append(d)
        allv.append(d)

    # Excel 的历史样本（单号在 OMS 里也可能有，但 Excel 的签收是人工确认过的）
    for no, s in excel.items():
        if not s.get("arrive") or not s.get("sign"):
            continue
        d = (s["sign"] - s["arrive"]).days
        if d < 0 or d > 60:
            continue
        ch = ""
        txt = s.get("channelText") or ""
        for k in ("以星", "盐田", "美森"):
            if k in txt:
                ch = k
                break
        by_ch[ch].append(d)
        allv.append(d)

    def stat(v: list[int]) -> dict:
        if not v:
            return {"n": 0, "mean": None, "median": FALLBACK_LEAD,
                    "p80": None, "min": None, "max": None}
        v = sorted(v)
        return {
            "n": len(v),
            "mean": round(statistics.mean(v), 1),
            "median": int(statistics.median(v)),
            "p80": v[min(len(v) - 1, int(len(v) * 0.8))],
            "min": v[0],
            "max": v[-1],
        }

    overall = stat(allv)
    channels = {k: stat(v) for k, v in by_ch.items()}
    return {
        "overall": overall,
        "channels": channels,
        # 未知渠道用全体中位数兜底
        "fallback": overall["median"] or FALLBACK_LEAD,
        "note": "样本 = 历史货件追踪表（到港→签收）+ OMS（恒信到港→上架时间）；同一张单优先用表里人工确认的签收日期",
    }


def build_row(d: dict, track: dict, excel_row: dict | None, lead: dict) -> dict:
    no = str(d.get("inboundOrderNo") or "")
    st = d.get("status")
    remark = str(d.get("remark") or "").strip()
    ch = channel_of(remark)
    account = d.get("_account") or ""

    skus = []
    for s in (d.get("inboundSkuVOList") or []):
        name = str(s.get("productName") or "")
        m = SIZE_RE.search(name)
        skus.append({
            "sku": str(s.get("sku") or ""),
            "productName": name,
            "style": name[:m.start()] if m else name,
            "size": m.group(1).upper() if m else "",
            "qty": s.get("quantity") or 0,
            "receivedQty": s.get("receivedQuantity") or 0,
        })

    traces = track.get("traces") or []
    latest = traces[0] if traces else {"time": "", "info": ""}

    # 到港日期：轨迹里的到港节点优先（恒信给【到港】、乐航给「已到港」），
    # 没有则回落到 Excel 的到港日期
    arrive, arrive_kind = arrive_of(traces)
    arrive_src = "hengxe" if arrive_kind == "track" else (
        "hengxe-forecast" if arrive_kind == "forecast" else "")
    # ★ 2026-11-19：预报到港如果被更新的「查验」节点作废（arrive_of 已经不给日期），
    #   就**不要再拿 Excel 的历史到港日兜底** —— 那和现在这票的状态无关，
    #   兜上去等于又给了一个错的到港日。标记 arriveVoided 让页面显示「查验后待更新」。
    voided = (not arrive) and forecast_voided(traces)
    if not arrive and not voided and excel_row and excel_row.get("arrive"):
        arrive = excel_row["arrive"]
        arrive_src = "excel"

    shelf = pdate(d.get("shelfEndTime"))
    recv = pdate(d.get("receivedEndTime"))
    exp_arrive = pdate(d.get("expectedDate"))

    # 预测：★ 2026-11-19 口径 —— 有**到港日**就按账号规则推上架日：
    #   恒信（LM739）按渠道（美森当周周六 / 以星 +13 天 / 盐田 +14 天），
    #   乐航（帕沃尔）按到港星期（周一→下周二 / 周二→下周五 / 其余→下周六）；
    #   美国海关查验的整体后移两周。没有到港日才退回「OMS 预计到货 + 渠道中位数」。
    ch_stat = lead["channels"].get(ch) or {}
    lead_days = ch_stat.get("median") or lead["fallback"]
    base = arrive or exp_arrive
    predicted = None
    basis = ""
    if HETA is not None and arrive:
        e = HETA.shelf_eta(arrive, ch, traces, account=account)
        if e.get("eta"):
            predicted, lead_days, basis = e["eta"], e["days"], e["basis"]
    if predicted is None and base and not voided:
        from datetime import timedelta
        predicted = base + timedelta(days=lead_days)
    # ★ 2026-11-19：查验把预报作废了 ⇒ 到港日和预测上架都不给。
    #   用户原话「要清除预计的到港日期，等最新的节点出现最新的离港和到港时间」，
    #   拿 OMS 的旧「预计到货」继续推上架日等于换个地方显示同一个错数。
    if voided:
        predicted, basis = None, "查验后待货代更新船期"

    today = date.today()
    # 「已等 N 天」只对**真的到港了**的票计算。
    # ⚠ 2026-11-17 用户反馈：乐航那批还没到港（到港日只是「预计11/23」），
    #   「到港→上架 / 已等」却已经有值（10 天），看着像"到了 10 天还没上架"。
    #   根因是这里拿趋势预测的预报到港日算 today-arrive，可预报日还在未来。
    #   口径改成：只有 arriveKind == "track"（真的到港节点）才给 waitDays；
    #   预报到港的留空 —— 页面显示「—」，等真到港后再开始算等待天数。
    wait_days = ((today - arrive).days
                 if (arrive and arrive_kind == "track") else None)

    # 超期只对「真的到港了」判：没到港的单拿 OMS 预计到货日去推，是另一回事，
    # 用 issues 里的「超预计到货日未到港」表达，别混成一个数。
    overdue = None
    if arrive and predicted and st not in (3, 4, 5):
        overdue = (today - predicted).days  # >0 即超期

    issues = []
    if st == 5:
        issues.append("OMS已取消")
    # 「超期未上架」已经隐含了「已到港未上架」，两个标签并排会把格子撑爆
    # （2026-11-02 用户截图反馈：需关注列的标签溢出、盖住右侧固定列）。
    # 所以超期时只留超期这条，没超期才提示「已到港未上架」。
    if arrive and st in (1, 2) and overdue is not None and overdue > 0:
        issues.append(f"超期 +{overdue}天")
    elif arrive and st in (1, 2):
        issues.append("已到港未上架")
    if any(w in latest["info"] for w in ABNORMAL_WORDS):
        issues.append("物流当前异常")
    # 恒信只服务 LM739（ZOO 美西）。帕沃尔（14450 / IB003…）本来就不在恒信里，
    # 拿"无轨迹"当问题是误报 —— 那批只用 OMS 状态看。
    if account == TRACK_ACCOUNT and not track.get("ok"):
        issues.append("恒信无轨迹")
    if st in (1, 2) and exp_arrive and not arrive and today > exp_arrive and not voided:
        issues.append("超预计到货日未到港")
    # 预报被查验作废：明确告诉人「在等新船期」，而不是让人以为什么都没发生
    if voided:
        issues.append("查验·待更新船期")

    return {
        # ---- 主键
        "inboundNo": no,
        "account": d.get("_account") or "",
        # ---- 归属
        "whCode": str(d.get("whCode") or ""),
        "whName": str(d.get("whName") or ""),
        "channel": ch,
        "channelText": CHANNEL_LABEL.get(ch, ch or "未知"),
        "remark": remark,
        # ---- OMS 状态与时间
        "status": st,
        "statusText": OMS_STATUS.get(st, str(st or "")),
        "createTime": str(d.get("orderCreateTime") or ""),
        "expectedDate": str(d.get("expectedDate") or ""),
        "receivedTime": str(d.get("receivedEndTime") or ""),
        "shelfTime": str(d.get("shelfEndTime") or ""),
        "canceledTime": str(d.get("canceledTime") or ""),
        # ---- 到港
        "arriveDate": arrive.isoformat() if arrive else "",
        "arriveSource": arrive_src,
        # 预报被「更新的查验节点」作废：页面清空到港日，提示等新船期（2026-11-19 用户口径）
        "arriveVoided": bool(voided),
        # 箱唛别名（remark 里标注的真实查件单号，2026-12-16）：页面展示 + 外链查件用
        "trackNo": track_no_of(d),
        # ---- 产品
        "skus": skus,
        "skuCount": len(skus),
        "totalQty": sum(int(s["qty"] or 0) for s in skus),
        "receivedQty": sum(int(s["receivedQty"] or 0) for s in skus),
        # ---- 物流
        "logistics": {
            "ok": track.get("ok", False),
            "status": track.get("status", ""),
            "statusText": track.get("statusText", ""),
            "shipmentId": track.get("shipmentId", ""),
            "parcels": track.get("parcels"),
            "latest": latest,
            "currentAbnormal": any(w in latest["info"] for w in ABNORMAL_WORDS),
            "traceCount": len(traces),
            "traces": traces,
            "traceSource": "恒信" if track.get("ok") else "",
        },
        # 这一票所属账号的货代查件直链（恒信查不到时，页面上直接给入口）
        # ★ 2026-12-16：用实际查件单号（别名），否则点了跳转还是查不到
        "trackUrl": TRACK_PAGE.get(account, "").replace(
            "{no}", urllib.parse.quote(track_no_of(d))) if account else "",
        # ---- 预测
        "leadDays": lead_days,
        "predictedShelf": predicted.isoformat() if predicted else "",
        "predictedBasis": basis or ("到港日" if arrive else ("OMS预计到货" if exp_arrive else "")),
        "waitDays": wait_days,
        "overdueDays": overdue if (overdue is not None and overdue > 0) else 0,
        "issues": issues,
    }


def build_payload(rows: list[dict], lead: dict, accounts: list[str], generated: str) -> dict:
    def cnt(f):
        return sum(1 for r in rows if f(r))

    by_status: dict[str, int] = defaultdict(int)
    by_channel: dict[str, int] = defaultdict(int)
    for r in rows:
        by_status[r["statusText"] or "—"] += 1
        by_channel[r["channelText"]] += 1

    waiting = [r for r in rows if r["status"] in (1, 2)]
    overdue = [r for r in waiting if r["overdueDays"] > 0]
    # ⚠ 2026-11-19：「已到港未上架」只算**真的到港**（arriveSource 不带 forecast），
    #   以前拿 arriveDate 有值就算，预报到港的票也被算进去 —— 页面写着 96 票，
    #   实际真正到港的只有 68 票，看的人以为一大批货压在仓里。
    def _really_arrived(r: dict) -> bool:
        return bool(r["arriveDate"]) and not str(r["arriveSource"] or "").endswith("forecast")

    arrived_waiting = [r for r in waiting if _really_arrived(r)]

    return {
        "generatedAt": generated,
        "source": {
            "primary": "领星 OMS 入库单（inboundOrder）· 两个账号全量",
            "accounts": accounts,
            "tracking": "恒信 http://hengxe.nextsls.com/tracking/app（按入库单号查【到港】与最新节点）",
            "calibration": "D:\\together\\head_mile\\货件跟踪\\*.xlsx 的「到港日期 / 签收日期」",
        },
        "leadTime": lead,
        "summary": {
            "total": len(rows),
            "waiting": len(waiting),
            "onShelf": cnt(lambda r: r["status"] == 4),
            "receiving": cnt(lambda r: r["status"] == 2),
            "received": cnt(lambda r: r["status"] == 3),
            "canceled": cnt(lambda r: r["status"] == 5),
            "arrived": cnt(_really_arrived),
            "notArrived": cnt(lambda r: not _really_arrived(r)),
            "arrivedWaiting": len(arrived_waiting),
            "overdue": len(overdue),
            "abnormal": cnt(lambda r: r["logistics"]["currentAbnormal"]),
            "noTrace": cnt(lambda r: not r["logistics"]["ok"]),
            "issues": cnt(lambda r: bool(r["issues"])),
            "totalQty": sum(r["totalQty"] for r in rows),
            "waitingQty": sum(r["totalQty"] for r in waiting),
            "byStatus": dict(by_status),
            "byChannel": dict(by_channel),
        },
        "rows": rows,
    }


def channel_from_lehang(service: str) -> str:
    """乐航「服务」文本 → 本页渠道名（以星 / 美森 / 盐田 / ""）。

    实测的服务取值（2026-11-17，33 个运单全覆盖）：
      `以星卡派-包税` / `美森限时达-卡派包税` / `盐田卡派-包税` / `盐田特惠-卡派包税`
    只要文本里出现渠道关键词就算命中，其余（空、未知服务）返回 ""，
    让调用方回落到金山发货申请表。
    """
    s = service or ""
    for k in ("以星", "美森", "盐田"):
        if k in s:
            return k
    return ""


def scan_lehang_for(missing: list[str], raw: list[dict],
                    anchors: dict[str, dict], log=print) -> dict[str, dict]:
    """对查不到的单号，**扫描乐航号段**找合并票（兜底 B）。

    为什么必须要这一步：乐航合并票的 client_reference 可能是纯压缩串
    （`03051/2/3/6/7/047/8/059`），拿组里**任何一个单号**去查都回「无此单」，
    那条运单就永远不会被"单号驱动"的查询发现 —— 只能反过来按号段扫。
    实测用户问的 144503052/053/056/057/059 全在 LH10058958（ref 就是那串压缩号），
    五个号单独查全部「无此单」。

    号段估算：拿已命中的票当锚点（帕沃尔单号 → LH 号），按**下单日**线性插值。
    实测锚点：10-09→LH10058958、10-10→LH10059114、10-16→LH10059546，
    约每天 70~150 个号，所以 ±400 的窗口约覆盖 ±3~5 天。

    成本：约 800 个请求（10 路并发，1~2 分钟）。只在「还有漏号」时跑。
    """
    add_of: dict[str, date] = {}
    for d in raw:
        ref = str(d.get("refNo") or "")
        dt = pdate(d.get("addTime"))
        if ref and dt:
            add_of[ref] = dt
    if not add_of or not anchors:
        return {}

    # 锚点：(下单日, LH 数字)
    pts: list[tuple[date, int]] = []
    for ref, tr in anchors.items():
        sid = str(tr.get("shipmentId") or "")
        mm = re.fullmatch(r"LH(\d+)", sid)
        if mm and ref in add_of:
            pts.append((add_of[ref], int(mm.group(1))))
    if not pts:
        return {}
    pts.sort()

    def guess(dt: date) -> int:
        """按最近的锚点线性插值估算某天对应的 LH 号。"""
        if len(pts) == 1:
            return pts[0][1]
        before = [p for p in pts if p[0] <= dt]
        after = [p for p in pts if p[0] > dt]
        if not before:
            before = [pts[0]]
        if not after:
            after = [pts[-1]]
        a, b = before[-1], after[0]
        if a[0] == b[0]:
            return a[1]
        ratio = (dt - a[0]).days / max(1, (b[0] - a[0]).days)
        return int(a[1] + (b[1] - a[1]) * ratio)

    # 收集要扫的号段（去重、限总量，别把接口打爆）
    want: set[str] = set()
    for no in missing:
        dt = add_of.get(no)
        if not dt:
            continue
        base = guess(dt)
        for delta in range(-400, 401):
            want.add("LH%d" % (base + delta))
    if not want:
        return {}
    cands = sorted(want)
    log(f"    号段扫描：{len(missing)} 个漏号 → 试 {len(cands)} 个乐航号")

    found: dict[str, dict] = {}
    miss_set = set(missing)
    with ThreadPoolExecutor(max_workers=10) as pool:
        for cand, tr in zip(cands, pool.map(lambda x: fetch_track(x, LEHANG_API), cands)):
            if not tr.get("ok"):
                continue
            for p in expand_lehang_ref(str(tr.get("clientRef") or "")):
                if p in miss_set and p not in found:
                    found[p] = tr
    log(f"    号段扫描补到 {len(found)} 票")
    return found


def pw_rows(lead: dict, log=print) -> tuple[list[dict], dict]:
    """14450 改从**帕沃尔头程**抓（领星 14450 已停用，见 2026-11-02 用户说明）。

    ★ 2026-11-13 补上货代轨迹（用户要求）：帕沃尔那批的头程走**乐航**，
    乐航的公开查件口 `tracking/app?inajax=1&tracking_number=<帕沃尔单号>`
    **免登录**就能拿到整段路由（已下单 → 集港 → 开船 → 到港 → 清关 → 提柜 → 签收）。
    以前这里只有帕沃尔自己的三条节点，看不到到港与清关，用户只能手工去乐航点。

    所以现在每票会：
      · 用帕沃尔参考单号查乐航 → 叠加货代轨迹（放在 logistics.traces）
      · 从乐航轨迹里解析**【到港】**（「货船已到港了」「预计11/29到港」这类），
        有就到港日期不再是空；超期判定也就能用真实到港日而不是只有 ETA。
      · 帕沃尔的「海外仓入库时间」仍是上架时间来源

    其余口径不变：
      · 渠道来自金山发货申请表（ref-channel.json，库存跟踪页悬浮用的同一份）
      · 上架日 = **帕沃尔下单日 + 该渠道总天数**（用户 2026-11-05 给定：
        以星 35 / 美森 25 / 盐田 45），不再拿 ETA 当基准 —— ETA 实测是
        「到港」不是「能上架」，美森 ETA 20 天而实际入库 22~28 天。
    """
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "pw_orders"))
        from pw_inbound_track import fetch as pw_fetch  # noqa: E402
    except Exception as e:  # noqa: BLE001
        log(f"    ! 帕沃尔模块加载失败：{str(e)[:90]}")
        # ★ 2026-12-22：绝不能 return [],{} —— 上层会当成"抓到了 0 票"照常写盘，
        #   把帕沃尔整批从快照抹掉（11-20 与 12-21 两次事故都是这么来的）。
        #   必须抛出去，让 main() 的 try/except 拦截并 return 5 不写盘。
        raise RuntimeError(f"帕沃尔模块加载失败：{e}") from e

    try:
        # 180 天窗口：用户 2026-11-09 搜 144503040（10-07 下单）搜不到，
        # 原因是原来只抓 30 天。已上架的自然会被 prune 清掉，窗口放宽不会撑大表。
        raw = pw_fetch(180, log=log)
    except Exception as e:  # noqa: BLE001
        log(f"    ! 帕沃尔抓取失败：{str(e)[:110]}")
        raise RuntimeError(f"帕沃尔抓取失败：{e}") from e

    from pw_inbound_track import PW_STATUS  # noqa: E402

    # 参考单号 → 渠道（美森/以星/盐田）。帕沃尔系统没有渠道，这份来自
    # 金山「2026发货申请表」，由 scripts/goods/fetch_ref_channel.py 每天生成。
    chan: dict[str, str] = {}
    chan_file = PUBLIC_JSON.parent / "ref-channel.json"
    try:
        chan = json.loads(chan_file.read_text(encoding="utf-8")).get("map") or {}
    except Exception as e:  # noqa: BLE001
        log(f"    ! 渠道表读不到（预测退回未知渠道天数）：{str(e)[:70]}")

    # ★ 乐航后台的「服务」列（`以星卡派-包税` / `美森限时达-卡派包税` / `盐田卡派-包税`）。
    # 这份由 scripts/pw_orders/fetch_lehang_channel.py 用浏览器读表格生成 ——
    # 乐航的列表接口任何 body 都回 500，tracking/app 又只给轨迹不给服务，
    # 所以只能开页面读 DOM。文件不在就静默跳过，退回金山发货申请表。
    lh_svc: dict[str, str] = {}
    svc_file = LEHANG_CHANNEL_JSON
    try:
        lh_svc = json.loads(svc_file.read_text(encoding="utf-8"))
        log(f"    乐航服务表 {len(lh_svc)} 条")
    except Exception:  # noqa: BLE001
        pass

    # ★ 乐航（这批货的头程货代）：并发查，一票一个请求
    #
    # ⚠ 乐航的 `client_reference` 是**顿号分隔的多单号**：
    #     144503060、144503061
    #   一票乐航运单会合并**同批次下单**的多张帕沃尔头程单。查件是精确匹配整个
    #   client_reference 字符串，所以单查 `144503061` 回「查不到」，查
    #   `144503060、144503061` 才命中（用户 2026-11-13 给的截图正是这种合并票）。
    #   实测 71 张里单号直查只中 10 张，补一轮「相邻两号组合」又多中 3 票。
    #   两轮策略：
    #     ① 先逐号精确查（绝大多数是单号一票）
    #     ② 对没命中的，按单号排序后相邻两两拼「A、B」再查（合并票的典型形态）
    #   命中后把 client_reference 按「、」拆开，整组单号共用同一条轨迹。
    lehang: dict[str, dict] = {}
    nos = [str(d["refNo"]) for d in raw if d.get("refNo")]
    if nos:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for no, tr in zip(nos, pool.map(lambda x: fetch_track(x, LEHANG_API), nos)):
                lehang[no] = tr

        miss = [n for n in nos if not (lehang.get(n) or {}).get("ok")]
        if miss:
            # ⚠ 必须**按单号排序**再相邻配对：nos 是帕沃尔列表的 id 倒序，
            # 143… 和 144… 会交错，直接拿原顺序相邻两号拼大概率凑不成真实合并票。
            # 实测排完序能拼出 144503060、144503061 这种真票。
            ms = sorted(set(miss))
            pairs = [f"{ms[i]}、{ms[i + 1]}" for i in range(len(ms) - 1)]
            with ThreadPoolExecutor(max_workers=6) as pool:
                for combo, tr in zip(pairs, pool.map(lambda x: fetch_track(x, LEHANG_API), pairs)):
                    if tr.get("ok"):
                        for part in combo.split("、"):
                            if not (lehang.get(part) or {}).get("ok"):
                                lehang[part] = tr

        # ★ 兜底 A：命中票的 client_reference 按乐航的三种压缩写法展开
        #
        # 乐航合并票的 client_reference 有三种写法（2026-11-17 实测，同一账号都有）：
        #   ① 顿号全号      144503040、144503042、144503043、144503045
        #   ② 首号完整+斜杠  144503050/054/055/058/046/049
        #   ③ **截断+斜杠**  03051/2/3/6/7/047/8/059      ← 前 5 位被省掉
        # 展开见 expand_lehang_ref()。
        for no, tr in list(lehang.items()):
            ref = str(tr.get("clientRef") or "")
            if not tr.get("ok") or ("、" not in ref and "/" not in ref):
                continue
            for p in expand_lehang_ref(ref):
                if not (lehang.get(p) or {}).get("ok"):
                    lehang[p] = tr

        # ★ 兜底 B：**扫号段**。上面两轮都靠"先查到一个单号"才能展开，
        # 但合并票的 client_reference 可能是纯压缩串（`03051/2/3/...`），
        # 拿任何一个单号去查都查不到 —— 那条运单永远不会被发现。
        # 实测用户问的 144503052/053/056/057/059 就属于 LH10058958，
        # 它的 ref 是 `03051/2/3/6/7/047/8/059`，五个号单独查全部「无此单」。
        # 所以对剩下的漏号，按「下单日期」估算乐航号段并扫描：
        # 已知 144503060（10-10 下单）= LH10059114、144503066（10-16）= LH10059546，
        # 约 每 1 天 +8 个号，给 ±120 的窗口足够覆盖。
        still = [n for n in nos if not (lehang.get(n) or {}).get("ok")]
        if still:
            anchors = {n: t for n, t in lehang.items() if t.get("ok")}
            scanned = scan_lehang_for(still, raw, anchors, log=log)
            for p, tr in scanned.items():
                if not (lehang.get(p) or {}).get("ok"):
                    lehang[p] = tr

        got = sum(1 for t in lehang.values() if t.get("ok"))
        log(f"    乐航轨迹查到 {got}/{len(nos)} 票（免登录 tracking/app，含压缩串展开 + 号段扫描）")

    out: list[dict] = []
    today = date.today()
    fallback = lead["fallback"]
    hit_ch = 0
    full = part = none = 0

    # ★ 2026-11-19 用户第三次给口径：乐航（帕沃尔）**不再用实测中位天数**，
    #   跟恒信统一成「到港日所在周的下一周、该渠道固定送仓星期」：
    #     美森 → 周六 · 以星 → 周二 · 盐田 → 周五
    #   只有**美国海关查验**才把上架日推到两周后（出口/国内查验不算）。
    #   规则在 headmile_eta.py + config/headmile_eta.json。
    pw_lead: dict = {}

    for d in raw:
        # ★ 「上架」判据（用户 2026-11-05 定的口径，比状态文字准）：
        #   已入箱数 == 总箱数 ⇒ 已上架；== 0 ⇒ 未上架；中间 ⇒ 部分入库。
        #   帕沃尔的「状态」有时还写「海外仓待入库」，但箱数已经在动了，
        #   所以以箱数为准；「已取消/作废」仍按状态走（那些单箱数没意义）。
        raw_state = str(d.get("statusText") or "")
        if raw_state in ("已取消", "作废"):
            st, st_text = PW_STATUS.get(raw_state, (5, raw_state))
            shelf_state = "已取消"
        else:
            shelf_state = str(d.get("shelfState") or "未上架")
            if shelf_state == "已上架":
                st, st_text = 4, "已上架"
            elif shelf_state == "部分入库":
                st, st_text = 2, "收货中"
            else:
                st, st_text = 1, "待入库"
        total_b = int(d.get("totalBoxes") or 0)
        in_b = int(d.get("inBoxCount") or 0)
        if shelf_state == "已上架":
            full += 1
        elif shelf_state == "部分入库":
            part += 1
        else:
            none += 1

        skus = []
        for p in d.get("products") or []:
            name = str(p.get("name") or "")
            m = SIZE_RE.search(name)
            skus.append({
                "sku": str(p.get("fnsku") or ""),
                "productName": name,
                "style": name[:m.start()] if m else name,
                "size": m.group(1).upper() if m else "",
                "qty": int(p.get("qty") or 0),
                # 已收货数量按**箱数比例**给（全入 = 全收，部分入库按比例）
                "receivedQty": (int(p.get("qty") or 0)
                                if (st == 4 or (st == 2 and total_b and in_b >= total_b))
                                else (round(int(p.get("qty") or 0) * in_b / total_b)
                                      if (st == 2 and total_b) else 0)),
            })
        # ---- 轨迹：帕沃尔自己的三条 + 乐航货代整段（有乐航就用乐航，信息更全）
        lh = lehang.get(str(d["refNo"])) or {}
        lh_traces = (lh.get("traces") or []) if lh.get("ok") else []
        if lh_traces:
            # 乐航给的是完整路由（已下单→集港→开船→到港→清关→提柜→签收），
            # 直接用它；帕沃尔那三条（下单/审核/入库）在乐航里也都有对应节点。
            traces = lh_traces
        else:
            traces = d.get("traces") or []
        latest = traces[0] if traces else {"time": "", "info": ""}

        # 到港：从货代轨迹里取（真的「已到港」优先，「预计…到港」兜底）
        arrive, arrive_kind = arrive_of(traces)
        arrive_src = ("lehang" if arrive_kind == "track"
                      else ("lehang-forecast" if arrive_kind == "forecast" else ""))
        # ★ 2026-11-19：预报之后又出现查验 ⇒ 预报作废，清空到港日，等新船期
        pw_voided = (not arrive) and forecast_voided(traces)

        eta = pdate(d.get("eta"))
        shelf = pdate(d.get("warehousedTime"))
        added = pdate(d.get("addTime"))

        # 渠道 → 整段天数（下单 → 能上架）。
        # 两个来源，**乐航优先**：乐航后台的「服务」列（`以星卡派-包税`）是
        # 货代实际承运的服务，比金山发货申请表里手填的「发货方式」准。
        # 落不到时再退回 ref-channel.json（金山发货申请表）。
        svc = lh_svc.get(str(lh.get("shipmentId") or ""), "")
        ch = channel_from_lehang(svc) or chan.get(str(d["refNo"]), "")
        ch_label = CHANNEL_LABEL.get(ch, "未知") if ch else "未知"
        days = PW_CHANNEL_DAYS.get(ch, PW_UNKNOWN_DAYS)
        if ch:
            hit_ch += 1
        # 已入库的按实际入库日算基线；
        # ★ 2026-11-19 用户第三次给口径（覆盖 11-18 的「实测中位天数」）：
        #   乐航**有真的到港节点**时，按「到港日所在周的下一周、该渠道固定送仓星期」推：
        #     美森 → 周六 · 以星 → 周二 · 盐田 → 周五
        #   美国海关查验的从放行日（没放行就查验日 + 14 天）起算再排那一班；
        #   出口/国内查验不算（船期已经吃掉那段）。真没有到港节点才退回
        #   「帕沃尔下单 + 渠道整段天数」。
        predicted, new_basis = shelf if shelf else None, ""
        if predicted is None and HETA is not None and arrive:
            e = HETA.shelf_eta(arrive, ch, traces, account="14450")
            if e.get("eta"):
                predicted, days, new_basis = e["eta"], e["days"], e["basis"]
        if predicted is None and added and not pw_voided:
            predicted = added + timedelta(days=days)
        # 查验把预报作废了 ⇒ 不拿「下单 + 渠道天数」硬撑一个日期
        if pw_voided:
            predicted, new_basis = None, "查验后待货代更新船期"
        # 页面上帕沃尔这一列只显示「大概送仓 日期」，basis 留给悬停/排障
        basis = new_basis or (f"帕沃尔下单·{ch}" if ch else "帕沃尔下单·渠道未知")

        issues = []
        if st == 5:
            issues.append("已取消")
        elif st == 2:
            # 部分入库：货到了一部分，是最该盯的中间态
            issues.append(f"部分入库 {in_b}/{total_b} 箱")
        elif st == 1 and not ch:
            issues.append("渠道未标注")
        elif st == 1 and predicted and today > predicted:
            issues.append(f"超期 +{(today - predicted).days}天")
        elif st == 1 and eta and today > eta and not pw_voided:
            issues.append(f"超预计到货 +{(today - eta).days}天")
        if pw_voided:
            issues.append("查验·待更新船期")

        out.append({
            "inboundNo": d["refNo"],
            "account": "14450",
            "source": "帕沃尔头程",
            "pwOrderId": d.get("orderId", ""),
            "whCode": "powerCA3",
            "whName": d.get("whName") or "加州3仓",
            "channel": ch,
            "channelText": ch_label,
            "remark": "",
            "status": st,
            "statusText": st_text,
            # 按箱数判的上架进度（用户口径）：已上架 / 部分入库 / 未上架 / 已取消
            "pwShelfState": shelf_state,
            "boxes": total_b,
            "inBoxes": in_b,
            "createTime": d.get("addTime", ""),
            "expectedDate": d.get("eta", ""),
            "receivedTime": d.get("warehousedTime", ""),
            "shelfTime": d.get("warehousedTime", ""),
            "canceledTime": "",
            "arriveDate": arrive.isoformat() if arrive else "",
            "arriveSource": arrive_src,
            # 预报被「更新的查验节点」作废：页面清空到港日，提示等新船期（2026-11-19 用户口径）
            "arriveVoided": bool(pw_voided),
            "skus": skus,
            "skuCount": len(skus),
            "totalQty": sum(s["qty"] for s in skus),
            "receivedQty": sum(s["receivedQty"] for s in skus),
            "logistics": {
                "ok": bool(traces),
                "status": (lh.get("status") or
                           ("in_transit" if st == 1 else ("delivered" if st == 4 else ""))),
                "statusText": lh.get("statusText") or st_text,
                # 乐航的运单号（LH10060432），点「乐航」跳过去查也是这个号
                "shipmentId": lh.get("shipmentId") or d.get("inboundNo", ""),
                # 箱数优先用乐航给的，没有再用帕沃尔的总箱数
                "parcels": (lh.get("parcels")
                            or (int(d["boxes"]) if str(d.get("boxes", "")).isdigit() else None)),
                "latest": latest,
                "currentAbnormal": any(w in latest["info"] for w in ABNORMAL_WORDS),
                "traceCount": len(traces),
                "traces": traces,
                # 轨迹是谁给的：lehang（货代全链路）/ powerwarehouse（只有三条）
                "traceSource": "乐航" if lh_traces else "帕沃尔",
            },
            "trackUrl": ("https://www.powerwarehouse.net/order.php?act=order_info&id=%s"
                         % d.get("orderId", "")) if d.get("orderId") else "",
            "leadDays": days,
            "predictedShelf": predicted.isoformat() if predicted else "",
            "predictedBasis": basis,
            # 「已等 N 天」= 从**真的到港**算起，不是从下单算起。
            # ⚠ 2026-11-17 用户反馈：乐航那批到港只是「预计11/23」，这列却显示 10 天，
            #   像"到了 10 天还没上架"。根因是这里用了 `today - 下单日`。
            #   改成：只有真实到港（arrive_kind == "track"）才给天数，
            #   预报到港的留空 → 页面显示「—」，别再拿下单天数冒充等待天数。
            "waitDays": ((today - arrive).days
                         if (arrive and arrive_kind == "track") else None),
            "overdueDays": ((today - predicted).days
                            if (st == 1 and predicted and today > predicted) else 0),
            "issues": issues,
        })
    if out:
        log(f"    渠道命中 {hit_ch}/{len(out)} 张（下单+整段兜底：以星 {PW_CHANNEL_DAYS['以星']} 天 / "
            f"美森 {PW_CHANNEL_DAYS['美森']} 天 / 盐田 {PW_CHANNEL_DAYS['盐田']} 天）")
    # 送仓天数统计跟着回去，写进 payload 给页面「口径」用（也让 recompute 能复用）
    return out, pw_lead


def prune_rows(rows: list[dict], keep_days: int = 3, log=print) -> list[dict]:
    """清掉已经没用的行（用户 2026-11-05：「超过三天上架的单号和 OMS 已取消的删除」）。

    两条规则：
      · **已上架满 keep_days 天**（上架日距今 ≥ 3 天）→ 删。货已经在仓里能卖，
        留在「货件跟踪」里只会稀释待催的单；要看历史去「已上架」视图或帕沃尔后台。
      · **已取消** → 删。OMS/帕沃尔取消了就不是货件，留着只是噪音。
        以前它还被算进「需关注」，导致那格数字虚高。

    ⚠ 拿不到 shelfTime 的「已上架」**不删** —— 分不清是刚上架还是缺字段，
      宁可留着让人看见（删了就再也找不回来）。帕沃尔那批的 shelfTime 取
      「海外仓入库时间」，箱数判为已上架但没有入库时间的，同样留着。
    ⚠ 用「≥ keep_days」而不是 "> keep_days"：今天上架、昨天上架、前天上架都保留
      （前天上架距今天正好 2 天），第 3 天那次抓取才清掉。
    """
    today = date.today()
    kept: list[dict] = []
    drop_shelved = drop_canceled = 0
    for r in rows:
        if r.get("status") == 5:
            drop_canceled += 1
            continue
        if r.get("status") == 4:
            s = pdate(r.get("shelfTime"))
            if s and (today - s).days >= keep_days:
                drop_shelved += 1
                continue
        kept.append(r)
    if drop_shelved or drop_canceled:
        log(f"⑤ 清理：已上架满 {keep_days} 天 {drop_shelved} 张｜已取消 {drop_canceled} 张"
            f" → 剩 {len(kept)} 张")
    return kept


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staging = Path(tmp.name)
    try:
        staging.write_bytes(content)
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="货件跟踪：领星入库单 × 恒信轨迹 × 到港→上架预测")
    ap.add_argument("--account", default="", help="只跑某个 OMS 账号（LM739 / 14450）")
    ap.add_argument("--no-track", action="store_true", help="不查恒信轨迹")
    ap.add_argument("--print", dest="do_print", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 张（调试）")
    ap.add_argument("--keep-shelved-days", type=int, default=3,
                    help="已上架满 N 天后从跟踪表里清掉（用户 2026-11-05 定 3 天）")
    a = ap.parse_args()

    log("① 拉领星 OMS 入库单（主表）…")
    preview = bool(a.account or a.limit or a.no_track)
    try:
        raw = fetch_inbound(a.account)
    except Exception as exc:
        log(f"[FAIL] OMS 拉取不完整 {type(exc).__name__}：{str(exc)[:120]}")
        return 2
    if not a.account and not any(d.get("_account") == TRACK_ACCOUNT for d in raw):
        log(f"[FAIL] OMS 缺少 {TRACK_ACCOUNT}，保留原快照")
        return 2
    log(f"  共 {len(raw)} 张入库单")
    if not raw:
        log("两个账号都拉不到入库单")
        return 2
    if a.limit:
        raw = raw[:a.limit]

    log("② 查恒信轨迹（拿【到港】节点与最新节点）…")
    tracks: dict[str, dict] = {}
    if a.no_track:
        tracks = {str(d["inboundOrderNo"]): {"ok": False, "status": "", "statusText": "", "traces": []}
                  for d in raw}
    else:
        # 恒信只覆盖 LM739（ZOO 美西）；帕沃尔那批查了必然全空，白打 68 次请求
        # ★ 2026-12-16：按「实际查件单号」查（remark 里写箱唛别名时用别名），
        #   但结果仍以 OMS 入库单号为键存，页面主键不变。
        nos = [str(d["inboundOrderNo"]) for d in raw
               if (d.get("_account") or TRACK_ACCOUNT) == TRACK_ACCOUNT]
        alias_of = {str(d["inboundOrderNo"]): track_no_of(d) for d in raw}
        aliases = {k: v for k, v in alias_of.items() if k != v}
        if aliases:
            log(f"  箱唛别名 {len(aliases)} 票：" + " ".join(f"{k}→{v}" for k, v in aliases.items()))
        to_query = [alias_of[no] for no in nos]
        skipped = len(raw) - len(nos)
        unique = list(dict.fromkeys(to_query))
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = dict(zip(unique, pool.map(fetch_track, unique)))
        if results and all(t.get("_request_failed") for t in results.values()):
            log("[FAIL] 恒信请求全部失败，保留原快照")
            return 3
        tracks = {no: results[alias_of[no]] for no in nos}
        ok = sum(1 for t in tracks.values() if t.get("ok"))
        log(f"  轨迹查到 {ok}/{len(set(nos))}"
            + (f"（另有 {skipped} 张属于帕沃尔，恒信不覆盖，按设计跳过）" if skipped else ""))

    log("③ 读历史追踪表做「到港→签收」标定…")
    excel = excel_samples()
    log(f"  历史样本 {len(excel)} 张单（其中 {sum(1 for v in excel.values() if v.get('sign'))} 张有签收日期）")

    # 先算标定（要用到 rows 的 OMS 时间），再拼行
    provisional = []
    for d in raw:
        no = str(d.get("inboundOrderNo") or "")
        provisional.append({**d, "_arrive": None})
    for r in provisional:
        no = r["inboundOrderNo"]
        tr = tracks.get(str(no)) or {}
        # 标定样本只认**真的到港**（不含「预计到港」），否则样本里混进预报日期，
        # 到港→上架的天数会被系统性算短。
        arr, kind = arrive_of(tr.get("traces") or [])
        if kind != "track":
            arr = None
        if not arr:
            e = excel.get(str(no))
            arr = e.get("arrive") if e else None
        r["_arrive"] = arr
    lead = build_lead_stats(provisional, excel)
    log(f"  到港→上架：全体 n={lead['overall']['n']} 中位 {lead['overall']['median']} 天；"
        + " ｜ ".join(f"{CHANNEL_LABEL.get(k, k or '未知')} {v['median']}天(n={v['n']})"
                      for k, v in lead["channels"].items()))

    rows = [build_row(d, tracks.get(str(d.get("inboundOrderNo"))) or {},
                      excel.get(str(d.get("inboundOrderNo"))), lead)
            for d in raw
            # 14450 已停用领星，改由帕沃尔头程提供（见 ④），这里剔除避免重复
            if (d.get("_account") or "") != PW_DISABLED_ACCOUNT]

    log("④ 抓帕沃尔头程（14450 的领星已停用，改从这里取）…")
    # ★ 2026-11-20：帕沃尔抓取抛异常时**整轮失败**，不要落一份缺了 14450 的快照。
    #   11-20 12:06 那次解析到 0 单却照常写盘，页面上帕沃尔整批消失（292 → 209 行），
    #   用户第二天才发现。宁可这一轮 rc≠0、保留昨天的 JSON，也不要给一份"少一半"的表。
    try:
        pw, pw_lead = pw_rows(lead, log=log)
        if not pw:
            raise RuntimeError("帕沃尔清理前无有效货件")
    except Exception as e:  # noqa: BLE001
        # 带 [FAIL] 前缀：log_cause._STRONG 优先抓它，避免告警把原因说成
        # 上一轮残留的 `urllib.error.URLError` 或误报成「锁被占」
        log(f"  [FAIL] 帕沃尔头程抓取失败：{str(e)[:200]}")
        log("  → 本次不写 shipment-track.json，避免把帕沃尔那批整批抹掉（保留上一次的快照）")
        # ★ 2026-12-23：必须用 **7**，不能用 5！
        #   全局 5/6 是保留的「紫鸟窗口锁/发布锁被占、按设计跳过」码
        #   （auto_repair.SKIP_CODES / 面板 RC_MAP / 注册表 ok_results 三方一致）。
        #   11-20 加防呆时随手用了 5，于是真失败被巡检当成「锁被占跳过」、
        #   还按跳过码延迟 15 分钟补跑，面板也显示 waiting，告警文案还写着
        #   「urllib.error.URLError 10061」+「锁被占」自相矛盾。
        #   7 不在任何跳过/白名单里 ⇒ 走标准失败语义，能正常告警并自动重试。
        return 7
    if pw:
        log(f"  帕沃尔头程 {len(pw)} 单（参考单号 14450 开头，近 180 天）")
        rows = rows + pw

    # ⑤ 清理：已上架满 3 天、已取消的都不再留在跟踪表里
    rows = prune_rows(rows, keep_days=a.keep_shelved_days, log=log)

    accounts = sorted({r["account"] for r in rows if r["account"]})
    payload = build_payload(rows, lead, accounts, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    # 帕沃尔「到港 → 送仓」的实测样本统计（页面「口径」卡片与 recompute 都用它）
    if pw_lead:
        payload["pwLead"] = pw_lead

    target = OUT_DIR / "preview.json" if preview else PUBLIC_JSON
    if not preview:
        # ★ 2026-12-22：写盘前先做完整性检查（旧快照 vs 新快照）。
        #   行数骤降 / 某账号整批消失 ⇒ 推飞书群 + 手机，防止再出现
        #   「rc=0 但帕沃尔整批没了、没人知道」的事故。守卫永不抛异常、不阻断写盘。
        try:
            from snapshot_guard import check_and_alert
            _old_doc = None
            if PUBLIC_JSON.exists():
                try:
                    _old_doc = json.loads(PUBLIC_JSON.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    pass
            check_and_alert(_old_doc, payload, payload["generatedAt"], log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  ! 快照守卫不可用（忽略）：{type(e).__name__}: {str(e)[:80]}")

    try:
        content = json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
        if not preview:
            _atomic_write(OUT_DIR / "last.json", content)
        _atomic_write(target, content)
    except OSError as e:
        log(f"落盘失败：{e}")
        return 4

    s = payload["summary"]
    log(f"  → {target.relative_to(ROOT)}  {len(content) / 1024:.1f} KB")
    log(f"  合计 {s['total']} 张｜待入库 {s['waiting']}｜已上架 {s['onShelf']}｜已取消 {s['canceled']}｜"
        f"已到港未上架 {s['arrivedWaiting']}｜超期 {s['overdue']}｜物流异常 {s['abnormal']}")

    if a.do_print:
        for r in sorted(rows, key=lambda x: (-x["overdueDays"], x["inboundNo"]))[:40]:
            print(f"{r['inboundNo']:<16} {r['statusText']:<5} {r['channelText']:<10} "
                  f"到港{r['arriveDate'] or '—':<11} 预测{r['predictedShelf'] or '—':<11} "
                  f"超期{r['overdueDays']:<3} {r['issues']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
