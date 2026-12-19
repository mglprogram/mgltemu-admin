# -*- coding: utf-8 -*-
"""shein_pool.py — SHEIN 跨店「池子分配」（用户 2026-11-14 口径）

为什么做：四家店（BD / BAN / BS / BE）卖的是**同一池库存**，
原来「可售<=1天 → OVERWRITE 0」是逐店独立判的 ⇒ 同一款在四家店同时归零，
产品在 SHEIN 全线下线（权重掉、重新起量难），而仓里往往还有货、在途还在路上。

三层口径：

    L1 头程 ETA    该「款-套系-尺码」的在途票里最早一票 ETA <= eta_keep_days(默认7) → **不清零**，
                  改成「保活分摊」（仓里那点货按销量分给几家店，链接不死）；
                  ETA > 7 天 或**没有 ETA** → 按清零处理（接了单也发不出，用户 2026-11-14 定）
    L2 池内分摊   池子按 该店日均 ÷ 池内日均合计 分配额；每家保底 min_keep(默认2) 件；
                  线上超配额的只**降到配额**（SUB 到配额），不是清零
    L3 池子唯一   同一 「款-变体-尺码」各店配额合计 <= 仓内池子（不重复计数、不超卖）；
                  分配顺序 = **单款优先**（套装/拆解组件后分，避免套装虚增可得量）

分域（用户明确）：
    款号首位 3（儿童款）  → BE 独占，其它店不参与这个池子
    款号首位 1 / 2        → BD / BAN / BS 按销量自动排优先级

配置：config/shein_pool.json（enabled / clear_days / eta_keep_days / min_keep /
order / clear_mode / domains），改参数不用改代码。
"""
from __future__ import annotations

import json
import math
import hashlib
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CFG_PATH = ROOT / "config" / "shein_pool.json"
RULES_PATH = ROOT / "config" / "shein_stock_rules.json"

DEFAULTS = dict(
    enabled=True,
    clear_days=1.0,          # 可售 <= N 天进入「稀缺」分支
    eta_keep_days=7.0,       # 头程 ETA <= N 天 → 视为「货马上到」，不清零（保活分摊）
    min_keep=2,              # 保活底线（件/码），池子不够时自动降到 1 或 0
    # 最小挂单地板（用户 2026-11-24）：挂 1~9 件会拖链接流量，按本店 ABC 档给下限
    floor_by_class={"A": 20, "B": 15, "C": 10},
    floor_default=10,
    min_buffer=5,            # 池子充足时：目标 = v2 需求量 + 保底件数（用户 2026-11-17）
    shein_yield=True,        # ≤1天时非希音渠道优先、SHEIN 让货（用户 2026-11-17）
    priority_hold_days=3.0,  # 先给优先渠道留 N 天的量，剩余才给 SHEIN
    priority_stores=["TM-BEL", "TM-CH", "TM-BH",
                     "TK-TAE", "TK-TSA", "TK-TH", "TK-TC"],
    # 旧键（兼容）：TEMU 三店
    temu_hold_days=3.0,
    temu_stores=["TM-BEL", "TM-CH", "TM-BH"],
    order="single_first",    # single_first（单款优先）| auto（只按销量）
    clear_mode="top1_keepalive",  # 真断货/ETA 太远时：top1_keepalive（保一家）| all_zero（全清）
    domains=[
        {"name": "adult", "stores": ["BD", "BAN", "BS"], "code_prefix": ["1", "2"]},
        {"name": "kids", "stores": ["BE"], "code_prefix": ["3"]},
    ],
)


def load_config(path: str = "") -> dict:
    cfg = dict(DEFAULTS)
    cfg["domains"] = [dict(d) for d in DEFAULTS["domains"]]
    p = Path(path) if path else CFG_PATH
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            for k, v in d.items():
                if k.startswith("_"):
                    continue
                cfg[k] = v
        except Exception as e:  # noqa: BLE001
            print("[pool] ⚠ 配置读取失败（用默认值）：%s" % e)
    return cfg


def domain_of(code: str, cfg: dict):
    """款号 → (参与该池的店铺列表, 域名)。没配到 → (None, '') 表示不分区。"""
    head = str(code or "")[:1]
    for d in cfg.get("domains") or []:
        if head in [str(x) for x in (d.get("code_prefix") or [])]:
            return [str(s).upper() for s in (d.get("stores") or [])], d.get("name", "")
    return None, ""


def component_styles(path: str = "") -> set:
    """所有「拆解规则」里的组件款（如 102105-3bhl）——单款优先时它们排在后面。"""
    p = Path(path) if path else RULES_PATH
    out: set[str] = set()
    if not p.exists():
        return out
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return out
    for _, sec in (d.get("by_store") or {}).items():
        for r in sec.get("recipes") or []:
            for c in r.get("components") or []:
                if c.get("style"):
                    out.add(str(c["style"]).strip().lower())
    return out


def recipe_targets(path: str = "") -> set:
    """所有「拆解规则」的目标款（如 102105-6setd）——组合款/套装款。

    用途（2026-11-27）：新品超卖保护只对**组合款**生效。组合款线上挂 50 件、
    但组件只够组 17 件 ⇒ 真超卖；普通款（如 102701-5SetA）仓内少是另一回事，别一刀切。
    """
    p = Path(path) if path else RULES_PATH
    out: set[str] = set()
    if not p.exists():
        return out
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return out
    for _, sec in (d.get("by_store") or {}).items():
        for r in sec.get("recipes") or []:
            if r.get("target"):
                out.add(str(r["target"]).strip().lower())
    return out


def _style_of(key) -> str:
    try:
        return ("%s-%s" % (key[0], key[1])).lower()
    except Exception:  # noqa: BLE001
        return ""


def allocate(rows_by_store: dict, panel: dict, cfg: dict | None = None,
             components: set | None = None, eta: dict | None = None,
             verbose: bool = True, prio: dict | None = None) -> tuple[dict, list]:
    """把各店的 plan 行，按池子重新分配成一店一配额。

    rows_by_store: {店: [build() 的 decisions 行]}，每行需要
        seller / sku / now / wh / total / target / store_daily / _key
    panel: sync.load_panel() 的原始面板（取 transitAll / daily 用）
    eta: {「款-套系-尺码」: 头程预计上架天数}（sync.load_eta()）；None = 全部当「无 ETA」
    return: ({(店, 平台SKU): {target, action, note, mode}}, 池子明细列表)
    """
    cfg = cfg or load_config()
    comp = components if components is not None else component_styles()
    rec_tgts = recipe_targets()
    idx: dict[tuple, dict] = defaultdict(dict)
    meta: dict[tuple, dict] = {}
    for st, rows in rows_by_store.items():
        for r in rows:
            k = r.get("_key")
            if not k:
                continue
            idx[k][st.upper()] = r
            meta.setdefault(k, r)

    out: dict[tuple, dict] = {}
    pool_rows: list[dict] = []

    # ---- 最小挂单地板（用户 2026-11-24）----
    # 挂 1~9 件的链接会被判「库存不足」压流量，所以每个货号-尺码按本店 ABC 档给下限：
    # A 20 / B 15 / C 10。ABC 与 build() 同口径：按该店 7 天日均排名，20% / 50% 切点。
    cls_of: dict[tuple, str] = {}
    _cuts = tuple(cfg.get("abc_cuts") or (0.2, 0.5))
    for _st, _rows in rows_by_store.items():
        _ranked = sorted([r for r in _rows if _get_daily(r) > 0], key=lambda r: -_get_daily(r))
        _n = len(_ranked)
        _c0, _c1 = int(_n * _cuts[0]), int(_n * _cuts[1])
        for _i, _r in enumerate(_ranked):
            _kk = _r.get("_key")
            if _kk:
                cls_of[(_st.upper(), _kk)] = "A" if _i < _c0 else ("B" if _i < _c1 else "C")

    def floor_of(store, key) -> int:
        fb = cfg.get("floor_by_class") or {}
        cls = cls_of.get((str(store).upper(), key), "C")
        try:
            return int(fb.get(cls, cfg.get("floor_default") or 10))
        except (TypeError, ValueError):
            return 10

    def put(store, row, target, action, note, mode):
        out[(store, row["sku"])] = dict(target=int(target), action=action, note=note,
                                        mode=mode, now=int(row.get("now") or 0),
                                        wh=row.get("wh"), seller=row.get("seller"))

    for k, per in idx.items():
        code = k[0]
        dstores, dname = domain_of(code, cfg)
        members = {s: r for s, r in per.items() if (dstores is None or s in dstores)}
        if not members:                       # 该店不在这个域（配置漏了）→ 退回全体，别把货丢掉
            members = dict(per)

        p = panel.get(k) or {}
        # 池子取「各店看到的仓内可用」的最大值：build() 里套了替代/拆解规则（apply_rules），
        # 某些款只有靠在规则里才会露出真实可用（如 203804-4SetA-XL 由 4SetB 替发 79 件），
        # 只看原始面板会误判成 0 件 → 全店清零。
        totals = [float(r.get("total") or 0) for r in members.values()]
        panel_total = float(p["total"]) if p.get("total") is not None else 0.0
        pool = max(totals + [panel_total])
        transit = float(p.get("transitAll") or 0)
        daily_all = float(p.get("daily") or 0)
        days = (pool / daily_all) if daily_all > 0 else None

        pins = {s for s, r in members.items() if r.get("pin0")}
        # 优先级：按销量自动排（本店日均降序）；单款优先时套装组件排最后
        ranked = sorted(members, key=lambda s: -_get_daily(members[s]))
        if (cfg.get("order") or "single_first") == "single_first":
            singles = [s for s in ranked if _style_of(k) not in comp]
            comps = [s for s in ranked if _style_of(k) in comp]
            order = singles + comps
        else:
            order = ranked

        mode = "normal"
        notes = []
        keep_days = float(cfg.get("eta_keep_days") or 7.0)
        eta_d = (eta or {}).get(k)
        eta_txt = ("ETA %.0f 天" % eta_d) if eta_d is not None else "无 ETA"
        if pool <= 0:
            # 用户 2026-11-16 口径：SHEIN 半托管**没有预售**，在途不能顶线上库存，
            # 一旦出单仓里没货就是超卖。所以只要仓内可用 = 0 就一律清零，
            # 在途/ETA 只用于算补货预警，不再作为「保活不清零」的依据。
            # （旧口径 inbound_keep=true 才会保留「ETA≤N 天 → 不动等货到」的行为）
            if cfg.get("inbound_keep") and eta_d is not None and eta_d <= keep_days:
                mode = "inbound_hold"
                notes.append("仓内0件、%s≤%g天 → 不清零，等货到" % (eta_txt, keep_days))
                for s in order:
                    now_i = int(members[s].get("now") or 0)
                    put(s, members[s], now_i, "不动", notes[0], mode)
            else:
                # 无 ETA 或 ETA 太远（>7 天）→ 接了单也发不出，清零（用户 2026-11-14 口径）
                mode = "stockout"
                notes.append("仓内0件 → 清零（无预售，在途%g件只算补货预警）" % transit)
                for s in order:
                    # 线上本来就是 0 的行（_action 给「不动」），不要每轮重复提交 OVERWRITE
                    put(s, members[s], 0, _action(0, int(members[s].get("now") or 0)),
                        notes[0], mode)
        elif days is not None and days <= float(cfg.get("clear_days") or 1.0):
            if eta_d is not None and eta_d <= keep_days:
                mode = "keepalive"
                notes.append("%s≤%g天 → 不清零，保活分摊" % (eta_txt, keep_days))
            elif (cfg.get("clear_mode") or "top1_keepalive") == "top1_keepalive":
                mode = "top1"
                notes.append("仓内%.2f天（≤%g天）、%s>%g天 → 清零，只保优先级最高的一家"
                             % (days, float(cfg.get("clear_days") or 1.0), eta_txt, keep_days))
            else:
                mode = "zero"
                notes.append("仓内%.2f天、%s → 全部清零" % (days, eta_txt))

            # ===== 渠道优先级：①TEMU ②TK ③SHEIN（用户 2026-11-17）=====
            # SHEIN 半托管没有预售，挂出去的单必须现货发，所以排在最后一档：
            # 先把 TEMU / TK 各自 hold_days 天的量按层级顺序从池子里扣掉
            #（扣不下的就少留），剩下的才给 SHEIN 三家保活；扣完 → SHEIN 清零让货。
            avail = float(pool)
            reserved = []
            if cfg.get("shein_yield", True):
                for tier in cfg.get("priority_tiers") or []:
                    name = str(tier.get("name") or "?")
                    d7 = float(((prio or {}).get(name) or {}).get(k) or 0.0)
                    hd = float(tier.get("hold_days") or cfg.get("priority_hold_days") or 0)
                    need = int(math.ceil(d7 * hd)) if hd > 0 else 0
                    take = int(min(need, max(0.0, avail)))
                    if take > 0:
                        reserved.append("%s %d件" % (name, take))
                        avail -= take
                if reserved:
                    notes.append("已按优先级留货：%s" % "、".join(reserved))
            if cfg.get("shein_yield", True) and avail < 1 and reserved:
                mode = "yield"
                notes.insert(0, "非希音渠道优先：池子%g件，留货后无余量 → SHEIN 清零让货"
                             % pool)
                for s in order:
                    put(s, members[s], 0, _action(0, int(members[s].get("now") or 0)),
                        "；".join(notes), mode)
                pool_rows.append(dict(key=k, domain=dname or "-",
                                      stores=",".join(order), pool=pool, transit=transit,
                                      daily_all=round(daily_all, 2), eta=eta_d,
                                      days=None if days is None else round(days, 2),
                                      mode=mode, note="；".join(notes)))
                continue

            if mode == "keepalive":
                # 2026-11-24：池子稀缺时先按「最小挂单地板」给，一家都够不上就把整份给优先级最高的那家，
                # 不再每家撒 2 件（3 条 2 件的弱链接不如 1 条 6 件的强链接）
                quota = _spread_floor(order, members, avail, cfg, lambda s: floor_of(s, k))
            elif mode == "top1":
                # 「清零，只保优先级最高的一家」：其余店一律 0（不是分摊）
                quota = {s: 0 for s in order}
                top = order[0] if order else None
                if top:
                    _f = max(1, int(cfg.get("min_keep") or 2), floor_of(top, k))
                    quota[top] = int(min(_f, avail))
            else:
                quota = {s: 0 for s in order}

            if mode in ("keepalive", "top1"):
                if pins:
                    for s in pins:
                        quota[s] = 0
                for s in order:
                    q = quota.get(s, 0)
                    # 用户 2026-12-11：保活也不许超卖。pool 取的是「各店仓内最大值」，
                    # 但某些店有禁借组/本店借不到货，自己只能发 total 件；
                    # 目标绝不能超过本店自己套规则后的仓内可用（否则挂了发不出）。
                    own_total = float(members[s].get("total") or 0)
                    # 用户 2026-12-11：稀缺时按「店铺日销」分摊 —— 本店该码 7 天日均 ×
                    # 当前可售天数（= pool/daily_all）就是这一波该挂的量，
                    # 再取整并至少 1 件；最后仍被本店总库存封顶。
                    d_s = max(0.0, _get_daily(members[s]))
                    if d_s > 0:
                        q_sales = int(math.ceil(d_s * max(1.0, float(days or 1.0))))
                        if q < q_sales:
                            q = min(q_sales, int(max(0.0, avail)))
                            note_sales = "；按本店日销%.2f×%g天 → %d件" % (d_s, days or 1.0, q)
                        else:
                            note_sales = ""
                    else:
                        note_sales = "；本店无销量 → 只按地板"
                    q = min(q, int(own_total))
                    act = _action(q, int(members[s].get("now") or 0))
                    note = "；".join(notes) + "；本店日均%.2f" % d_s + note_sales
                    if q < quota.get(s, 0):
                        note += "；本店只能发%g件（池子按别店最大值）→ 压到%d" % (own_total, q)
                    put(s, members[s], q, act, note, mode)
            else:
                for s in order:
                    # 线上本来就是 0 的行（_action 给「不动」），不要每轮重复提交 OVERWRITE
                    put(s, members[s], 0, _action(0, int(members[s].get("now") or 0)),
                        "；".join(notes), mode)
        else:
            # 池子够：按优先级满足各店 v2 目标。**只加不减**（用户一贯口径）：
            # 线上已经挂着的量一律保留，只把「池子里还剩下的」按优先级加给要补的店。
            used = sum(int(members[s].get("now") or 0) for s in members)
            remaining = max(0.0, pool - used)
            over = used > pool
            if over:
                # 用户 2026-12-02：一旦线上合计超过池子库存 **立即减半**，再按尺码日均销量排名
                # 分配池子（卖得快的码优先拿），拿不到的码**直接清 0**。
                notes.append("⚠ 线上合计 %d 件 > 池子 %g 件 → 先减半(每店 ceil(线上/2))，"
                             "再按尺码日均降序分配池子，分不到的清 0" % (used, pool))
            quota_over: dict = {}
            if over and used > 0:
                # ① 减半：每家店先砍到 ceil(线上/2)
                half = {s: int(math.ceil(int(members[s].get("now") or 0) / 2.0)) for s in order}
                # ② 按「每个店铺 · 这个款·套系·尺码 的 7 天日均」排名分配池子
                #    （用户 2026-12-02 明确：不是按线上量占比，是按这个店这个码卖得多快）
                #    日均 = store_daily（本店该码的 7 天日均）；没销量的店日均=0 → 排最后
                dl = {s: max(0.0, _get_daily(members[s])) for s in order}
                left = int(pool)
                tot_w = sum(dl.values())
                if tot_w <= 0:
                    # 都没销量：退回按减半后的量占比（保底不乱清）
                    tot_w = sum(half.values()) or 1
                    dl = {s: float(half[s] or (tot_w / max(1, len(order)))) for s in order}
                raw = {s: left * dl[s] / tot_w for s in order}
                quota_over = {s: int(math.floor(raw[s])) for s in order}
                rem = left - sum(quota_over.values())
                for s in sorted(order, key=lambda x: (-(dl[x]), -(raw[x] - math.floor(raw[x])))):
                    if rem <= 0:
                        break
                    quota_over[s] += 1
                    rem -= 1
                # ③ 目标 = min(减半值, 日均份额)
                #    用户 2026-12-02：**即使某个店不出单也保底 5 件**（min_buffer）。
                #    保底从「有销量店的份额」里匀，不能靠剩余额度（池子早就分完了）。
                for s in order:
                    quota_over[s] = min(half[s], quota_over.get(s, 0)) if dl[s] > 0 else 0
                guard = int(max(0, int(cfg.get("min_buffer") or 0)))
                if guard > 0:
                    for s in order:
                        if quota_over[s] >= guard or half[s] < guard:
                            continue
                        need = min(guard, half[s]) - quota_over[s]
                        if need <= 0:
                            continue
                        # 从份额最大的店扣，扣到不低于 guard
                        for donor in sorted(order, key=lambda x: -quota_over[x]):
                            if need <= 0:
                                break
                            if donor == s or quota_over[donor] <= guard:
                                continue
                            take = min(need, quota_over[donor] - guard)
                            if take > 0:
                                quota_over[donor] -= take
                                quota_over[s] += take
                                need -= take
            for s in order:
                row = members[s]
                now_i = int(row.get("now") or 0)
                if s in pins:
                    put(s, row, 0, _action(0, now_i), "手工保持 0", mode)
                    continue
                # 用户 2026-12-16：可售天数 1<=天数<=3 走原逻辑；否则（>3天或无销量数据）
                # 直接把库存数改成「最新两个库存源的合并总库存 × normal_ratio(默认 0.8)」（向下取整）。
                # 用户 2026-12-16：面板「总库存」列（红框）= 领星恒信可用 + 帕沃尔加州3 + 帕沃尔 Kansas，
                # 即本款该码最新的仓内总库存 total（不是领星那一家 lxTotal）。102105-3BHL 里
                # 领星为 0、帕沃尔有货的 S/L/XXL 必须按合并总库存算，不能清零。
                tot_t = float((members[s].get("total") or p.get("total") or 0))
                ratio = float(cfg.get("normal_ratio") or 0.8)
                if days is None or days > 3.0:
                    t = int(math.floor(tot_t * ratio)) if tot_t > 0 else 0
                    put(s, row, t, _action(t, now_i),
                        "可售%s → 总库存%g×%g%% = %d（直接改库存）"
                        % ("无" if days is None else "%.2f天" % days, tot_t,
                           ratio * 100, t),
                        mode)
                    continue
                demand = float(row.get("target") or 0)
                # 用户 2026-11-17：库存充足时在「需求量」之上再加保底 5 件（min_buffer），
                # 否则像 2038-4SetB-XL 这种本店日均 0.14 的 C 类款只挂 1 件，
                # 池子里明明还剩 90+ 件却不挂。仍受池子余量 remaining 封顶。
                buf = max(0.0, float(cfg.get("min_buffer") or 0))
                # 用户 2026-11-24：再兜一层「最小挂单地板」——挂 1~9 件会压链接流量，
                # 所以目标 = max(需求+保底, 本店 ABC 档地板 20/15/10)，池子余量仍然封顶。
                fl = floor_of(s, k)
                want = max(demand + buf, float(fl))
                # 用户 2026-11-27：**新品/本店无销量款的超卖保护**。
                # 新上的组合款常被直接挂 50 件，但组件只够组 0~34 件（例：102105-6SetA-S 组件为 0
                # 却挂 50）—— 这种「挂得比仓内能发的多」就是超卖。只针对本店日均=0 的行，
                # 允许把目标压到「组件能支撑的池子量」（不低于地板），其余情况仍然只加不减。
                zero_sales = _get_daily(row) <= 0
                if zero_sales and now_i > pool and _style_of(k) in rec_tgts:
                    cap = int(pool) if pool >= 1 else 0
                    put(s, row, cap, _action(cap, now_i),
                        "新品/无销量超卖保护：组件只能支撑%d件（线上挂了%d件）→ 降到%d"
                        % (int(pool), now_i, cap), mode)
                    continue
                if over:
                    # 超池：地板**不生效**；先减半，再按池子份额，分不到就清 0
                    q = int(quota_over.get(s, 0))
                    t = min(now_i, q)
                    note = ("线上合计%d件>池子%d件 → 减半后按池子分配，%s"
                            % (used, pool,
                               "清空" if t <= 0 else "挂%d件（减半%d/份额%d）"
                               % (t, int(math.ceil(now_i / 2.0)), q)))
                    put(s, row, t, _action(t, now_i), note, mode)
                    continue
                if want <= now_i:
                    # 已达/超过目标：不动（历史挂多的不回收）
                    put(s, row, now_i, "不动", "已达目标（只加不减）", mode)
                    continue
                add = int(min(want - now_i, remaining))
                t = now_i + add
                note = "池子%.0f件、线上已挂%d件 → 补%d件（需求%d + 保底%d，地板%d）" % (
                    pool, used, add, int(demand), int(buf), fl)
                if add < want - now_i:
                    note = ("池子余量不足：需求%d+保底%d（地板%d） → 只补%d件"
                            % (int(demand), int(buf), fl, add))
                remaining -= add
                put(s, row, t, _action(t, now_i), note, mode)

        pool_rows.append(dict(key=k, domain=dname or "-",
                              stores=",".join(order), pool=pool, transit=transit,
                              daily_all=round(daily_all, 2), eta=eta_d,
                              days=None if days is None else round(days, 2),
                              mode=mode, note="；".join(notes) or
                              "池子充足，按销量分配"))
    if verbose:
        cnt = defaultdict(int)
        for v in out.values():
            cnt[v["action"]] += 1
        print("[pool] 分配 %d 条：%s" % (len(out), dict(cnt)), flush=True)
    return out, pool_rows


def _get_daily(row) -> float:
    try:
        return float(row.get("store_daily") or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def _action(target: int, now: int) -> str:
    if target == now:
        return "不动"
    if target <= 0:
        return "清零"
    if target > now:
        return "补货"
    return "降量"


def _spread_floor(order: list, members: dict, pool: float, cfg: dict, floor_of) -> dict:
    """保活分摊（2026-11-24 改）：先按优先级给每家「最小挂单地板」，
    池子连一家地板都够不上 → **整份给优先级最高的那家**（不再每家撒 2 件），
    剩余量再按该店日均权重加。只有「本店有销量 或 线上还挂着货」的店参与。
    """
    active = [s for s in order if _get_daily(members[s]) > 0 or int(members[s].get("now") or 0) > 0]
    if not active:
        active = order[:1]
    quota = {s: 0 for s in order}
    if not active:
        return quota
    left = float(pool)
    for s in active:
        f = int(floor_of(s) or 0)
        if f > 0 and left >= f:
            quota[s] = f
            left -= f
    if not any(quota.values()) and pool > 0:
        quota[active[0]] = int(pool)      # 一家都够不上 → 整份给头一家
        left = 0
    if left >= 1:
        base = {s: max(_get_daily(members[s]), 0.01) for s in active if quota[s] > 0}
        if not base:
            base = {s: max(_get_daily(members[s]), 0.01) for s in active}
        total_w = sum(base.values()) or 1.0
        acc = {s: left * base[s] / total_w for s in base}
        for s in base:
            quota[s] += int(math.floor(acc[s]))
        rem = int(left) - sum(int(math.floor(acc[s])) for s in base)
        for s in sorted(base, key=lambda x: -(acc[x] - math.floor(acc[x])))[:max(0, rem)]:
            quota[s] += 1
    return quota


def _spread(order: list, members: dict, pool: float, cfg: dict) -> dict:
    """保活分摊：先给每家 min_keep（池子不够就每家有 1 件，再不够就只给头一家），
    余量按该店日均占比分。只有「本店有销量 或 线上还挂着货」的店参与。"""
    active = [s for s in order if _get_daily(members[s]) > 0 or int(members[s].get("now") or 0) > 0]
    if not active:
        active = order[:1]
    quota = {s: 0 for s in order}
    if not active:
        return quota
    want = int(cfg.get("min_keep") or 2)
    if pool >= want * len(active):
        base = want
    elif pool >= len(active):
        base = 1
    else:
        base = 0
    for s in active:
        quota[s] = base
    left = int(pool) - sum(quota.values())
    if left > 0:
        weights = {s: max(_get_daily(members[s]), 0.01) for s in active}
        total_w = sum(weights.values()) or 1.0
        acc = {s: quota[s] + left * weights[s] / total_w for s in active}
        for s in active:
            quota[s] = int(math.floor(acc[s]))
        rem = int(pool) - sum(quota.values())
        for s in sorted(active, key=lambda x: -(acc[x] - math.floor(acc[x])))[:max(0, rem)]:
            quota[s] += 1
    if base == 0 and active:
        top = active[0]
        quota[top] = min(1, int(pool))
    return quota


# ======================================================================
# V3.4 影子/离线计算（2026-12-17，V3.4 零销量尺码基础库存）
#
# 只做纯计算；不读写线上，不替换上面的旧路径。入口在
# run_shein_pool.py --v34-offline / shein_v34_shadow.py。
# 口径：全渠道日均 G 确定预算 B，正销量店按 1 天需求分第一轮，
# 剩余额度按 5/3/1 基础库存逐层分给确认零销量的店。
# ======================================================================

V34_RATIO = Decimal("0.50")
V34_TOL = Decimal("0.001")


def _v34_dec(value, field: str = "value") -> Decimal:
    """严格转 Decimal：None / bool / 非有限值不接受，不把缺失当 0。"""
    if isinstance(value, bool) or value is None:
        raise ValueError("%s is missing or bool" % field)
    if isinstance(value, Decimal):
        d = value
    else:
        try:
            d = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError("%s is not numeric: %r" % (field, value)) from exc
    if not d.is_finite():
        raise ValueError("%s is not finite: %r" % (field, value))
    return d


def v34_budget(P, G, U=0, open_ratio=V34_RATIO) -> dict:
    """V3.4 §3 总量预算。

    R = ceil(G)  （保护全渠道一天需求）
    E = max(0, P - U - R)
    B = floor(E * 0.50)
    P/G/U 必须是已确认的有限非负数；缺失/非法直接抛 ValueError。
    """
    p = _v34_dec(P, "P")
    g = _v34_dec(G, "G")
    u = _v34_dec(U, "U")
    ratio = _v34_dec(open_ratio, "open_ratio")
    if p < 0 or g <= 0 or u < 0:
        raise ValueError("P must be non-negative and G positive")
    R = int(g.to_integral_value(rounding=ROUND_CEILING))
    E = p - u - Decimal(R)
    if E < 0:
        E = Decimal(0)
    B = int((E * ratio).to_integral_value(rounding=ROUND_FLOOR))
    if B < 0:
        B = 0
    return dict(R=R, E=int(E), B=B,
                P=int(p.to_integral_value(rounding=ROUND_FLOOR)), G=g, U=u)


def v34_foundation(D) -> int:
    """零销量店基础目标 F（只对确认 1 ≤ D ≤ 3 的码调用）。"""
    d = _v34_dec(D, "D")
    if d == Decimal(1):
        return 0
    if d < Decimal(1) or d > Decimal(3):
        raise ValueError("D outside [1,3]: %s" % d)
    if d <= Decimal("1.5"):
        return 1
    if d <= Decimal(2):
        return 3
    return 5


def v34_integer_allocate(weights: dict, caps: dict, budget: int) -> dict:
    """V3.4 §4 整数分配器（d'Hondt 风格最高平均数）。

    q 从 0 起，每次给未达 cap 且 a_i/(2*q_i+1) 最大的正权重店 1 件。
    用交叉相乘比较，不用浮点除法。平局先权重大，再店铺代码升序。

    trim_only 也用它：weights=caps=min(now_i, own_i) —— 上限和权重相同，
    因此只会减到 c_i，不会新增。
    """
    names = sorted(set(weights) | set(caps))
    q = {s: 0 for s in names}
    a = {}
    for s in names:
        try:
            a[s] = _v34_dec(weights.get(s, 0), "weight %s" % s)
        except ValueError:
            a[s] = Decimal(0)
    cap = {}
    for s in names:
        try:
            cap[s] = max(0, int(caps.get(s, 0) or 0))
        except (TypeError, ValueError):
            cap[s] = 0
    B = max(0, int(budget or 0))
    if B <= 0:
        return q
    active = [s for s in names if a[s] > 0 and cap[s] > 0]
    if not active:
        return q
    if sum(cap[s] for s in active) <= B:
        for s in active:
            q[s] = cap[s]
        return q

    left = B
    while left > 0:
        best = None
        for s in active:
            if q[s] >= cap[s]:
                continue
            if best is None:
                best = s
                continue
            # s vs best: a_s/(2q_s+1) > a_b/(2q_b+1)
            lhs = a[s] * (2 * q[best] + 1)
            rhs = a[best] * (2 * q[s] + 1)
            if lhs > rhs or (lhs == rhs and (a[s] > a[best] or (a[s] == a[best] and s < best))):
                best = s
        if best is None:
            break
        q[best] += 1
        left -= 1
    return q


def _v34_zero_hash(key, store: str) -> str:
    """V3.4 §4 确定性轮转哈希：SHA256(小写 款号|套系|尺码|店铺代码)。"""
    k = tuple(str(x).lower() for x in key)
    payload = "|".join(list(k) + [str(store).lower()])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ======================================================================
# 零销量探索池（2026-12-19「零销量探索版」文档 §4.2A / §10）
# 适用：BD/BAN/BS 的 G≤0 或 G 无效款码 —— 有仓内可用就按**统一探索池**
# 分配库存，不能每店各挂 own×0.8（共用同一实物池，会重复挂、超卖）。
# ======================================================================
V34_ZERO_DEFAULT = dict(
    ratio=0.20, max_ratio=0.30, safety_ratio=0.10, min_pool=5,
    store_cap_ratio=0.10, store_cap_abs_ratio=0.50, base_add=5,
    observe_days=7, retain_ratio=0.50,
    default_weights={"BD": 0.40, "BAN": 0.35, "BS": 0.25},
)


def zero_sales_exploration(key, P, U, rows: dict, cfg: dict | None = None,
                           history: dict | None = None) -> dict:
    """BD/BAN/BS 零销量探索池分配（纯计算，不写库）。

    rows: {store: {now, own, ...}}，只传 BD/BAN/BS 的受管店。
    返回 dict：mode / reason / safety / pool / caps / score / target {store:int}。

    探索池是整款共享预算：Σtarget ≤ pool ≤ P−U−safety；单店 ≤ own_i 且
    ≤ store_cap；先给每店保底 base_add（默认5），余量按探索评分最大余数法分。
    """
    c = dict(V34_ZERO_DEFAULT)
    for k, v in (cfg or {}).items():
        if k == "default_weights":
            c[k] = dict(v)
        else:
            c[k] = v
    p = _v34_dec(P, "P")
    u = _v34_dec(U, "U")
    if p <= 0:
        return dict(mode="stockout", reason="P<=0", pool=0, target={})
    safety = max(int((p * _v34_dec(c["safety_ratio"])).to_integral_value(rounding=ROUND_CEILING)),
                 int(c["min_pool"]))
    base_pool = int((p * _v34_dec(c["ratio"])).to_integral_value(rounding=ROUND_FLOOR))
    nows = {s: max(0, int((r.get("now") or 0))) for s, r in rows.items()}
    if sum(nows.values()) > 0:
        pool = min(base_pool, int((p * _v34_dec(c["max_ratio"])).to_integral_value(rounding=ROUND_FLOOR)))
    else:
        pool = base_pool
    pool = min(pool, max(0, int(p) - int(u) - safety))
    if pool <= 0:
        return dict(mode="blocked", reason="探索池<=0（安全余量/占用后无余量）",
                    safety=safety, pool=0, target={s: nows[s] for s in rows})

    own = {}
    for s, r in rows.items():
        try:
            ov = _v34_dec(r.get("own"), "own %s" % s)
            own[s] = max(0, int(ov.to_integral_value(rounding=ROUND_FLOOR)))
        except ValueError:
            own[s] = 0
    eligible = [s for s in rows if own[s] > 0]
    if not eligible:
        return dict(mode="blocked", reason="无可发库存 own>0 的店",
                    safety=safety, pool=pool, target={s: nows[s] for s in rows})

    cap_floor = max(int(c["base_add"]), int((p * _v34_dec(c["store_cap_ratio"])).to_integral_value(rounding=ROUND_FLOOR)))
    cap_abs = int((p * _v34_dec(c["store_cap_abs_ratio"])).to_integral_value(rounding=ROUND_FLOOR))
    caps = {s: max(0, min(own[s], cap_floor, cap_abs)) for s in eligible}

    # 探索评分：历史权重/线上缺口/款式覆盖/店铺优先级，缺数据用默认店铺权重
    hist = history or {}
    def score_of(s):
        w = c["default_weights"].get(s, 0.25)
        h = _v34_dec(hist.get(s, {}).get("historical_weight", w) if isinstance(hist.get(s), dict) else w, "hist")
        gap = _v34_dec(hist.get(s, {}).get("online_gap_weight", 0) if isinstance(hist.get(s), dict) else 0, "gap")
        cov = _v34_dec(hist.get(s, {}).get("style_coverage_weight", 0) if isinstance(hist.get(s), dict) else 0, "cov")
        pri = _v34_dec(hist.get(s, {}).get("priority_weight", w) if isinstance(hist.get(s), dict) else w, "pri")
        return _v34_dec("0.40") * h + _v34_dec("0.25") * gap + _v34_dec("0.20") * cov + _v34_dec("0.15") * pri
    score = {s: score_of(s) for s in eligible}

    # 稳定排序：评分降序，平局按 SHA256(key|店)，再按店名
    def stable(s):
        return (-score[s], _v34_zero_hash(key, s), s)

    target = {s: 0 for s in eligible}
    # ① 每店每尺码先给保底 base_add（严格受 pool 限制：不能因保底超探索池）
    for s in sorted(eligible, key=stable):
        add = max(0, min(int(c["base_add"]), own[s], caps[s], pool - sum(target.values())))
        target[s] += add
        if sum(target.values()) >= pool:
            break
    # ② 剩余按评分最大余数法分，不超 cap
    left = pool - sum(target.values())
    if left > 0:
        active = [s for s in eligible if target[s] < caps[s] and score[s] > 0]
        if active:
            total_w = sum(score[s] for s in active)
            raw = {s: left * score[s] / total_w for s in active}
            for s in active:
                target[s] += min(int(Decimal(str(raw[s])).to_integral_value(rounding=ROUND_FLOOR)), caps[s] - target[s])
            rem = left - sum(int(Decimal(str(raw[s])).to_integral_value(rounding=ROUND_FLOOR)) for s in active)
            for s in sorted(active, key=lambda x: (-(raw[x] - int(Decimal(str(raw[x])).to_integral_value(rounding=ROUND_FLOOR))), stable(x))):
                if rem <= 0:
                    break
                if target[s] < caps[s]:
                    target[s] += 1
                    rem -= 1

    # ③ 已有线上库存不强清：目标 ≥ min(now, cap)
    final = {}
    for s in rows:
        t = target.get(s, 0)
        if s in eligible:
            t = max(t, min(nows[s], caps[s]))
        final[s] = max(0, min(t, own.get(s, 0)))
    return dict(mode="zero_exploration", reason="G<=0/无效：统一探索池保底+评分分配",
                safety=safety, pool=pool, caps=caps, score={s: str(score[s]) for s in score},
                target=final, sum_target=sum(final.values()))


def reconcile_shared_sources(key_results: dict, recipes_by_target: dict,
                             panel: dict) -> dict:
    """跨 Key 同源实物联合校验（2026-12-19 文档 §4.2A/§10 上线必需）。

    多个零销量目标款（如 102105-6SetA/B/C）拆解自同一组件（3BHL/3BGR）时，
    各自独立按 own 挂会把同一批组件重复挂出。本函数按**源组件实物库存**
    统一约束：Σ(目标款配额 × 组件用量) ≤ 源组件可发库存；超限则按比例削减
    目标款配额（floor + 最大余数补余），并返回每个冲突的说明。

    recipes_by_target: {style_key(2元组): [ [(comp_key(2元组), qty), ...], ... ]}
    panel: 原始面板（取源组件 total 作为实物库存，不重复计算）
    返回 {key: 调整后的 target dict}（只含被调整的 key）。
    """
    # 只处理 zero_exploration 结果
    zero_keys = [k for k, r in key_results.items() if r.get("mode") == "zero_exploration"]
    if not zero_keys or not recipes_by_target:
        return {}

    # 先把每个目标款的店级 target 汇总成一个整数（多店共享同一实物，按款总计校验）
    key_target = {}
    for k in zero_keys:
        q = sum(int(v.get("target") or 0) for v in key_results[k]["rows"].values())
        if q > 0:
            key_target[k] = q
    if not key_target:
        return {}

    # source -> [(target_key, qty_per_unit)]
    source_users = defaultdict(list)
    for k, q in key_target.items():
        style = (k[0], k[1])
        recipe_sets = recipes_by_target.get(style) or []
        if not recipe_sets:
            continue
        # 多条配方时取「组件用量最小」的那条（按最宽松的实物约束）
        best = min(recipe_sets, key=lambda rs: sum(qt for _, qt in rs))
        for comp, qt in best:
            source_users[comp].append((k, int(qt)))

    # 逐 source 校验并削减
    scale = {}          # key -> (numerator, denominator) 最大约束比例
    notes = {}
    for src, users in source_users.items():
        avail = float((panel.get((src[0], src[1], "")) or {}).get("total") or 0)
        # 面板按尺码存，组件实物取该款所有尺码 total 之和
        if avail <= 0:
            avail = sum(float(rv.get("total") or 0)
                        for (pc, pv, ps), rv in panel.items()
                        if (pc, pv) == src)
        need = sum(q * qt for k, qt in users for q in [key_target[k]])
        if need <= avail or avail <= 0:
            continue
        # 按各用户消耗占比缩放；ratio = avail / need
        ratio = avail / need
        for k, qt in users:
            old = scale.get(k, (1.0, 1.0))
            new = (old[0] * ratio, old[1])
            if new[0] < old[0]:
                scale[k] = new
                notes[k] = "源 %s-%s 组件不足（需%d/ avail%d，比例%.3f）" % (
                    src[0], src[1], int(need), int(avail), ratio)

    if not scale:
        return {}

    adjusted = {}
    for k, (num, den) in scale.items():
        old_q = key_target[k]
        new_q = int(Decimal(str(old_q * num / den)).to_integral_value(rounding=ROUND_FLOOR))
        new_q = max(0, min(old_q, new_q))
        if new_q == old_q:
            continue
        # 按比例把款级目标拆回各店（按原目标占比，保持单店≤own）
        rows = key_results[k]["rows"]
        raw = {s: (int(v.get("target") or 0), v) for s, v in rows.items()}
        total_old = sum(t for t, _ in raw.values())
        if total_old <= 0:
            continue
        alloc = {}
        for s, (t, v) in raw.items():
            alloc[s] = int(Decimal(str(new_q * t / total_old)).to_integral_value(rounding=ROUND_FLOOR))
        # 余数给占比最大的店
        rem = new_q - sum(alloc.values())
        for s, (t, v) in sorted(raw.items(), key=lambda kv: -kv[1][0]):
            if rem <= 0:
                break
            own_v = v.get("own")
            cap = int(own_v) if own_v is not None else 10 ** 9
            if alloc[s] < cap:
                alloc[s] += 1
                rem -= 1
        # 单店不超 own
        for s, (t, v) in raw.items():
            own_v = v.get("own")
            if own_v is not None:
                alloc[s] = min(alloc[s], int(own_v))
        adjusted[k] = alloc
        # 直接写回 rows（调用方可选择忽略返回值，但结果必须生效）
        for s, tgt in alloc.items():
            if s in key_results[k]["rows"]:
                key_results[k]["rows"][s]["target"] = tgt
                key_results[k]["rows"][s]["delta"] = tgt - int(key_results[k]["rows"][s].get("now") or 0)
                key_results[k]["rows"][s]["action"] = _v34_action(tgt, int(key_results[k]["rows"][s].get("now") or 0))
        key_results[k]["shared_source_adjusted"] = notes.get(k, "")
        key_results[k]["target_before_reconcile"] = total_old
    return adjusted


def v34_zero_allocate(key, caps: dict, now: dict, leftover: int) -> dict:
    """V3.4 §4 第二轮：确认零销量店基础库存逐层分配。

    for k = 1..F:
      候选 = cap_i >= k 的零销量店
      先排 now_i >= k 的店；同组按 SHA256("款|套系|尺码|店铺") 升序
      每店发 1 件，L 同步减 1，L=0 停止
    BE 单店直接 min(L, F, own)。同一码只由本函数分配一次，不会叠加整款保底。
    """
    names = sorted(caps)
    q = {s: 0 for s in names}
    L = max(0, int(leftover or 0))
    if not names or L <= 0:
        return q
    cap = {s: max(0, int(caps.get(s) or 0)) for s in names}
    F = max(cap.values())
    if F <= 0:
        return q
    if len(names) == 1:
        s = names[0]
        q[s] = min(L, F, cap[s])
        return q
    for k in range(1, F + 1):
        cand = [s for s in names if cap[s] >= k]
        if not cand:
            break
        cand.sort(key=lambda s: (
            0 if int(now.get(s, 0) or 0) >= k else 1,
            _v34_zero_hash(key, s),
            str(s).upper(),
        ))
        for s in cand:
            if L <= 0:
                break
            q[s] += 1
            L -= 1
        if L <= 0:
            break
    return q


def _v34_action(target, now: int) -> str:
    if target is None:
        return "blocked"
    t = int(target)
    n = int(now or 0)
    if t == n:
        return "不动"
    if t <= 0:
        return "清零"
    if t > n:
        return "补货"
    return "降量"


def allocate_v34_key(key, store_rows: dict, P, G, U=0,
                     ledger_valid: bool = True, ledger_reason: str = "",
                     sum_tolerance=V34_TOL, be_ratio: Decimal | None = None,
                     zero_cfg: dict | None = None) -> dict:
    """V3.4 单个「款-套系-尺码」的完整纯计算。

    store_rows: {store: {listed, skip, downlisted, forced_zero/pin0/hold,
                         recovery_forbidden, now, own, d, d_error,
                         skc_status, links}}
      · own 必须是已确认的整数可发上限；None/非法 → 核心数据缺失 blocked。
      · d 为同店同码 7 天日均；None/非法 或 d_error 非空 → 该码整组 trim_only。
      · P/G/U 缺失、非法或 G≤0 → blocked（不把缺失当 0）。
      · P 已确认 ≤0 → stockout，受管店清零。
      · D=P/G 不在 [1,3] → out_of_range（旧路径保留，离线只对照）。

    返回 dict：mode / reason / P,G,U,D,R,E,B / F / positive_total / L /
    rows{store: {target, delta, action, own, now, d, d_status, skc_status,
                 round1, round2, eligible}}。

    be_ratio：用户 2026-12-19 口径 —— BE 店 3 开头儿童款不看日均，有仓内可用
    就按「本店可发上限 own × be_ratio（默认 0.8）」加库存；不依赖 G/d/台账。
    只对域内仅 BE（BE-only）的 3 开头款生效，其它店铺/键不受影响。
    """
    rows = {}
    for st, raw in (store_rows or {}).items():
        r = dict(raw or {})
        r["store"] = str(st).upper()
        try:
            r["now"] = max(0, int(r.get("now") or 0))
        except (TypeError, ValueError):
            r["now"] = 0
        rows[r["store"]] = r

    def _is_skipped(r):
        return bool(r.get("skip") or r.get("downlisted") or r.get("not_listed"))

    def _forced(r):
        return bool(r.get("forced_zero") or r.get("pin0") or r.get("hold"))

    active = [s for s, r in rows.items()
              if not _is_skipped(r) and not _forced(r) and not r.get("recovery_forbidden")]
    forced = [s for s, r in rows.items() if _forced(r) and not _is_skipped(r)]
    skipped = [s for s, r in rows.items() if _is_skipped(r)]

    result = dict(
        key=tuple(key), mode="", reason="", P=None, G=None, U=None, D=None,
        R=None, E=None, B=None, F=None, positive_total=0, L=None,
        rows={}, active=tuple(sorted(active)), forced=tuple(sorted(forced)),
        skipped=tuple(sorted(skipped)),
    )

    def _row_out(s, target, eligible, reason="", round1=0, round2=0):
        r = rows[s]
        d = r.get("d")
        d_out = None
        try:
            if d is not None and not r.get("d_error"):
                d_out = str(_v34_dec(d, "d"))
        except ValueError:
            d_out = None
        result["rows"][s] = dict(
            store=s, eligible=bool(eligible), target=target,
            now=int(r.get("now") or 0),
            own=(int(r["own"]) if r.get("own") is not None and not isinstance(r.get("own"), bool) else None),
            d=d_out, d_status=r.get("d_status") or ("ok" if d_out is not None else (r.get("d_error") or "missing")),
            skc_status=r.get("skc_status") or ("positive" if (d_out is not None and Decimal(d_out) > 0) else ""),
            round1=int(round1 or 0), round2=int(round2 or 0),
            delta=(None if target is None else int(target) - int(r.get("now") or 0)),
            action=_v34_action(target, int(r.get("now") or 0)),
            reason=reason or "",
            links=list(r.get("links") or []),
        )

    # 受管但被 hold/pin0/force-zero 强制 0 的店：任何模式下优先执行
    for s in forced:
        _row_out(s, 0, False, "forced_zero")
    for s in skipped:
        _row_out(s, None, False, "skip_or_downlisted")

    if not active:
        result["mode"] = "forced_zero" if forced else "skip_only"
        result["reason"] = "无正销量/可恢复受管店"
        return result

    # ---- BE 3 开头款：不看销量，有可发库存就加（2026-12-19 用户口径）----
    _is_be3 = (len(rows) == 1 and "BE" in rows
               and str(key[0]).startswith("3") and store_rows.get("BE") is not None
               and be_ratio is not None)
    if _is_be3:
        r = rows["BE"]
        try:
            own_v = _v34_dec(r.get("own"), "own BE")
            if own_v < 0:
                raise ValueError("negative")
            r["own_int"] = int(own_v.to_integral_value(rounding=ROUND_FLOOR))
        except ValueError:
            result["mode"] = "blocked"
            result["reason"] = "own_invalid:BE"
            _row_out("BE", None, False, result["reason"])
            return result
        result["mode"] = "be_inventory"
        result["reason"] = "BE 3* 不看销量：own×%s（%s）" % (
            str(be_ratio), "仓内可用即加")
        if r["own_int"] <= 0:
            result["reason"] = "BE 3* 仓内可用=0 → 清零"
            _row_out("BE", 0, True, result["reason"])
            return result
        tgt = int((Decimal(r["own_int"]) * _v34_dec(be_ratio, "be_ratio")).to_integral_value(rounding=ROUND_FLOOR))
        tgt = max(0, min(int(r["own_int"]), tgt))
        result["B"] = tgt
        result["P"] = r["own_int"]
        _row_out("BE", tgt, True, result["reason"])
        return result

    # ---- 核心数据有效性：缺失/非法不填 0 ----
    try:
        p_dec = _v34_dec(P, "P")
        if p_dec < 0:
            raise ValueError("P negative")
    except ValueError as exc:
        result["mode"] = "blocked"
        result["reason"] = "P_invalid:%s" % exc
        for s in active:
            _row_out(s, None, False, result["reason"])
        return result
    p_int = int(p_dec.to_integral_value(rounding=ROUND_FLOOR))
    result["P"] = p_int
    if p_int <= 0:
        result["mode"] = "stockout"
        result["reason"] = "确认仓内池 P<=0，受管店清零"
        for s in active:
            _row_out(s, 0, True, result["reason"])
        return result

    try:
        u_dec = _v34_dec(U, "U")
        if u_dec < 0:
            raise ValueError("U negative")
    except ValueError as exc:
        result["mode"] = "blocked"
        result["reason"] = "U_invalid:%s" % exc
        for s in active:
            _row_out(s, None, False, result["reason"])
        return result

    # G 无效或 <=0 → 零销量探索池（仅 BD/BAN/BS 成人店；文档 §4.2A/§10）
    g_dec = None
    try:
        gv = _v34_dec(G, "G")
        if gv > 0:
            g_dec = gv
    except ValueError:
        g_dec = None
    if g_dec is None:
        all_adult = all(s in ("BD", "BAN", "BS") for s in active)
        if zero_cfg is not None and all_adult:
            ex = zero_sales_exploration(key, p_int, u_dec,
                                        {s: rows[s] for s in active}, zero_cfg)
            result["mode"] = ex["mode"]
            result["reason"] = ex["reason"] + " (G=%s)" % ("缺失" if G is None else str(G))
            result["P"] = p_int
            result["U"] = u_dec
            result["B"] = ex.get("pool")
            result["safety"] = ex.get("safety")
            result["caps"] = ex.get("caps")
            result["score"] = ex.get("score")
            for s in active:
                _row_out(s, ex["target"].get(s, 0), True, result["reason"])
            return result
        result["mode"] = "blocked"
        result["reason"] = "G_invalid:%s" % ("missing" if G is None else str(G))
        for s in active:
            _row_out(s, None, False, result["reason"])
        return result
    result["G"] = g_dec
    result["U"] = u_dec
    D = p_dec / g_dec
    result["D"] = D

    if D < Decimal(1) or D > Decimal(3):
        result["mode"] = "out_of_range"
        result["reason"] = "D<1" if D < Decimal(1) else "D>3"
        for s in active:
            _row_out(s, None, False, result["reason"])
        return result

    bud = v34_budget(p_int, g_dec, u_dec)
    result.update(R=bud["R"], E=bud["E"], B=bud["B"])
    B = bud["B"]
    F = v34_foundation(D)
    result["F"] = F

    # ---- 可信度：台账/店日均异常 → 整组只减不补 ----
    own_bad = []
    for s in active:
        r = rows[s]
        try:
            own_v = _v34_dec(r.get("own"), "own %s" % s)
            if own_v < 0:
                raise ValueError("negative")
            if own_v != own_v.to_integral_value(rounding=ROUND_FLOOR):
                # 仓内可发桶存通常为整数；非整数向下取整不算缺失
                pass
            r["own_int"] = int(own_v.to_integral_value(rounding=ROUND_FLOOR))
        except ValueError:
            own_bad.append(s)
    if own_bad:
        result["mode"] = "blocked"
        result["reason"] = "own_invalid:" + ",".join(sorted(own_bad))
        for s in active:
            _row_out(s, None, False, result["reason"])
        return result

    d_bad = []
    d_vals = {}
    for s in active:
        r = rows[s]
        if r.get("d_error") or r.get("d") is None:
            d_bad.append(s)
            continue
        try:
            d_val = _v34_dec(r.get("d"), "d %s" % s)
            if d_val < 0:
                raise ValueError("negative")
            d_vals[s] = d_val
        except ValueError:
            d_bad.append(s)

    trim_reason = ""
    if not ledger_valid:
        trim_reason = "ledger_invalid:" + (ledger_reason or "unknown")
    elif d_bad:
        trim_reason = "d_invalid:" + ",".join(sorted(d_bad))
    else:
        sum_d = sum(d_vals.values(), Decimal(0))
        if sum_d > g_dec + _v34_dec(sum_tolerance):
            trim_reason = "sum_d_gt_G:%.6f>%.6f" % (sum_d, g_dec)

    if trim_reason:
        # 只减不补：c_i=min(now_i,own_i)，权重和上限都用 c_i，用整数分配器分 B
        c = {}
        for s in active:
            c[s] = max(0, min(int(rows[s]["now"] or 0), int(rows[s]["own_int"])))
        total_c = sum(c.values())
        if total_c <= B:
            q = dict(c)
        else:
            q = v34_integer_allocate(c, c, B)
        result["mode"] = "trim_only"
        result["reason"] = trim_reason
        for s in active:
            _row_out(s, int(q.get(s, 0)), False, trim_reason)
        return result

    # ---- 主模式 store_demand ----
    result["mode"] = "store_demand"
    result["reason"] = "1<=D<=3"
    pos = {s: d for s, d in d_vals.items() if d > 0}
    zero = {s: d for s, d in d_vals.items() if d == 0}

    # 第一轮：正销量店，权重 d_i，上限 min(own_i, ceil(d_i × 1天))
    weights = {s: pos[s] for s in pos}
    caps = {}
    for s in pos:
        own_i = int(rows[s]["own_int"])
        want_i = int(pos[s].to_integral_value(rounding=ROUND_CEILING))
        caps[s] = max(0, min(own_i, want_i))
    q1 = v34_integer_allocate(weights, caps, B)
    pos_total = sum(int(q1.get(s, 0)) for s in pos)
    result["positive_total"] = pos_total
    L = max(0, B - pos_total)
    result["L"] = L

    # 第二轮：确认 d_i=0 的店，F 随 D 分档，只用剩余 L；不碰第一轮配额
    q2 = {}
    if F > 0 and L > 0 and zero:
        zcaps = {}
        for s in zero:
            zcaps[s] = max(0, min(F, int(rows[s]["own_int"])))
        nows = {s: int(rows[s]["now"] or 0) for s in zero}
        q2 = v34_zero_allocate(tuple(key), zcaps, nows, L)
    for s in active:
        if s in pos:
            _row_out(s, int(q1.get(s, 0)), True, "正销量第一轮", round1=int(q1.get(s, 0)))
        else:
            _row_out(s, int(q2.get(s, 0)), True, "零销量基础第二轮",
                     round2=int(q2.get(s, 0)))
    return result
