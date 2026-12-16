# SHEIN 半托管库存管理逻辑（详细版）

> 适用店铺：`BD / BAN / BS / BE` 四店池子流水线  
> 口径版本：2026-12-16（对应提交 `0e6a6b7`）  
> 代码位置：`scripts/goods/run_shein_pool.py`、`scripts/goods/shein_pool.py`、`scripts/goods/shein_stock_sync.py`、`scripts/goods/shein_stock_api.py`  
> 配置位置：`config/shein_pool.json`、`config/shein_stock_rules.json`、`config/shein_stock_hold.json`、`config/shein_stock_skip.json`

一句话：**每轮先抓最新库存，按“款-套系-尺码”算可售天数，再按池子分配或直接改库存，最后通过 SHEIN OpenAPI 下发并回读校验。**

---

## 0. 一图速查

```text
refresh（刷新领星 + 帕沃尔库存，发布面板）
  ↓
逐店 plan（v2 需求、可售天数、预警）
  ↓
alloc（按池子做最终配额）
  ├─ skip 名单        → 完全不动
  ├─ hold 名单 / pin0 → 强制目标 0（禁止补货）
  ├─ pool ≤ 0         → stockout：清零
  ├─ 可售 ≤ 1 天       → 稀缺分支：TEMU→TK 留货，SHEIN 保活 / 只保一家 / 让货清零
  ├─ 1 < 可售 ≤ 3 天   → 原 v2 池子分配（需求 + 5 保底 + ABC 地板，只加不减；超池先减半）
  └─ 可售 > 3 天 / 无数据 → 目标 = floor(合并总库存 × 0.8)，直接改库存
  ↓
逐店 apply（OVERWRITE 0 / SUB 降量 / ADD 补货）
  ↓
report（回读校验 + 清零台账 + 补货预警 + 可选飞书推送）
```

### 0.1 四档动作表

| 判断条件 | 目标库存 / 动作 |
|---|---|
| `skip` 名单命中 | 不管理：不清零、不补货、不进池子 |
| `hold` 名单命中（`pin0`） | 目标强制 `0`，禁止补货、不参与分配 |
| 池子 `pool ≤ 0` | **清零**：`OVERWRITE 0`；在途/ETA 不顶线上库存 |
| 可售 `≤ 1` 天且 `pool > 0` | 稀缺分支：先给 TEMU、TK 留货，余量才给 SHEIN；按 ETA 分保活分摊 / 只保一家 / 全部让货 |
| `1 < 可售 ≤ 3` 天 | 原 v2 分配：`want = max(本店 v2 需求 + 5 件, 本店 ABC 地板)`；只加不减；受池子余量封顶；线上超池时先减半再按店铺日均份额分配 |
| 可售 `> 3` 天，或无销量数据（`days is None`） | 直接改库存：`目标 = floor(本店该码合并总库存 × 0.8)`，可补可降 |

> 注意：`可售 ≤ 1` 天判断在 `pool ≤ 0` 之后；若 `pool > 0` 但没有日均数据，`days = None`，走的是 `> 3 天/无数据` 的 ×80% 分支。

---

## 1. 数据来源与基础口径

### 1.1 每轮先刷新库存（refresh）

入口：`run_shein_pool.py`，默认 `--stores BD,BAN,BS,BE --policy v2 --store-daily auto --export api`。

刷新调用 `shein_stock_sync.refresh()` → `run_stock_track_panel.py --skip-track`：

| 库存源 | 文件 | 字段 / 含义 |
|---|---|---|
| 领星 LM739（恒信美西 USW01） | `temu-admin/public/data/linxing-stock.json` | `avail` 恒信可用、`total` 恒信总库存（仅领星这一家）、`transit` 在途 |
| 帕沃尔 加州3仓 | `temu-admin/public/data/pw-stock.json` | `wh == "加州3仓"` 的 `stock` |
| 帕沃尔 Kansas 仓 | 同上 | `wh == "kansas仓"` 的 `stock` |

**面板/池子用的“总库存”**：

```text
本款该码仓内总库存 total = 领星恒信可用(lxAvail) + 帕沃尔加州3(pw3) + 帕沃尔Kansas(pwk)
```

- **仅仓内可用才计入**；`transit`（恒信在途 + 帕沃尔在途）不计入可卖库存，只用于补货预警和 ETA 保活判断。
- 这里说的“**最新两个库存源之和的总库存**”就是面板/看板「总库存」列（红框那一列），**不是**领星单家的 `lxTotal` / `totalAmount`。
- 刷新时先抓帕沃尔两仓，再抓领星；帕沃尔抓取失败会终止本轮，不拿旧快照改库存。
- `--export api` 根据 `temu-admin/public/data/shein-goods.json` 生成 `merchant-stock-export-<店>-api.xlsx`；若数据超过 30 小时会自动退回 `auto` 取 Downloads 最新导出。
- 7 天日均来自最新一份 `十部半托管-库存管理表*.xlsx`（`--store-daily auto`），领星库存文件也保留 `daily / daily3 / daily14`。

### 1.2 粒度与 Key

- 全流程**按尺码独立管理**：同款不同尺码互不影响。
- Key 为 `(款号, 套系, 尺码)`，统一小写，如 `("102105","3bhl","xxl")`。
- 商家 SKU、领星产品名统一走 `norm_key()`（内部 `split_sku_any`），能处理 `BH- / BS- / BS2- / BW-` 等前缀及 `R / N / H` 等款号前缀。
- 每个门店、每个 Key 的计划行包含：`seller / sku / now / wh / total / target / store_daily / _key` 等。

### 1.3 池子、可售天数（`shein_pool.allocate()`）

对每个 Key：

```text
totals      = 各店套完规则后的 total 列表
panel_total = 原始面板该 Key 的 total
pool        = max(totals ∪ {panel_total})     # 各店可见仓内总量的最大值

daily_all   = 面板该 Key 的 daily（全渠道 7 天日均）
days        = pool / daily_all                # 若 daily_all ≤ 0 则 days = None
```

关键点：

1. **`pool` 取各店仓内总量的最大值**（不是简单相加），用于池子分配；某些店能借到的量会通过规则体现在自己的 `total` 里。
2. **`days` 是池级别口径**：用 `pool` 除以全渠道 7 天日均，不是每家店各自算一个可售天数。
3. 后台数据里 `panel` 是全局原始面板；`members[s].total` 是各店 `build()` 套用本店规则后的仓内可用。

### 1.4 分域

| 域名 | 适用店铺 | 款号首位 |
|---|---|---|
| `adult` | `BD / BAN / BS` | `1`、`2` |
| `kids` | `BE` | `3` |

儿童款（首位 3）只进 BE 池，不参与 BD/BAN/BS 的分配；成人款只在 BD/BAN/BS 间分。

### 1.5 规则套用（替代 / 借货 / 拆解 / 求和）

文件：`config/shein_stock_rules.json`。`build()` 加载面板后对每个店调用 `apply_rules()`，规则用来修正“这家店实际能发的仓内可用量”，**只改 total，不改日均**。

| 规则 | 语义 | 关键约束 |
|---|---|---|
| `equivalents` | 两两双向替代：本款该码 `total ≤ 0` 时取对方同码可用量 | 取最大值，**不相加**；本款有货就不借 |
| `borrow` | 替发组：`COMMON.borrow` + 各店 `borrow` 叠加；组间有交集会并成一组 | 本款该码 `≤0` 或 可售天数 `≤ borrow_days(默认 3)` 时可借；组内取同码最大可用量，**不相加** |
| `no_borrow` | 禁借组（如 BD 的 `202504-5SetA/B/E/B1.1`） | 组内任一款不许跟组外互相借；命中整条规则跳过 |
| 衍生款 | 套系名带数字后缀（正则 `(\d+\.\d+$)` 或 `([A-Za-z]\d+$)`，如 `2B1.1`、`5SetB1.1`、`2B1`） | **只能单向“衍生款 ← 母款”**；母款绝不借衍生款；混合规则只剔除衍生来源，不降级整条规则 |
| `recipes` | 套装拆解：`floor(min(组件同码库存 / 用量))` | **所有组件同码必须有货才算有货**，数量取最小；如 BS `207310-3BHC = min(207310-1B, 207310-1H, 207310-1C)` |
| `sums` | 多款合并成一个款来卖：来源同码库存**相加** | 与 `recipes` 的 min/用量语义不同 |

最终：`该店该码 total = max(原仓内 total, 规则推算 total)`，来源写入 `rule_src`。

---

## 2. 特殊名单（优先级最高，先于一切分配）

### 2.1 `hold`：强制保持 0（禁止加库存）

文件：`config/shein_stock_hold.json`，按店配置。

- Key 两种写法：
  - 精确：`款-套系-尺码`，如 `203311-4SetA-XXL`（内部经 `norm_key` 归一后比）；
  - 前缀通配：`E*`，匹配去掉店铺前缀后的款号段。
- ⚠ `hold_map()` 对非通配 key 会走 `norm_key`，只认三段 `款-套系-尺码`；写两段会被切成“款-尺码”，不会命中。
- 命中后 `build()` 将目标设为 `0` 并打 `pin0=True`；`allocate()` 会把所有带 `pin0` 的店视为 `pins`，在所有分支（含 keepalive / top1 / 1～3 天 / ×80% / 超池）都强制 `0`，不会补货。
- 当前已加入：`BD` 的 `203311-4SetA-S / M / L / XL / XXL`（用户 2026-12-16 点名清空并禁止加库存）。
- 当前其它：`BAN` 的 `204605-3BHP-L/XL/XXL`；`BS` 的 `E*` 及 `103902-4B/8B` 全码。

### 2.2 `skip`：完全不管理

文件：`config/shein_stock_skip.json`，按店列出 `款-套系`。

- 在 `build()` 入口就过滤掉，不在 `decisions` 中 → 不清零、不补货、不进池子。
- 匹配用归一后的 `款-套系`（两段写法若无法拆分，会补占位尺码 `-S` 再归一）；`H/R/N` 前缀不用写。
- 当前：`BD: ["103902-4B","103902-8B"]`；`BAN: ["204203-4SetC"]`；`BS: []`。

### 2.3 其它特殊项

- `config/shein_sku_alias.json`：临时修正商家 SKU 里的尺码错写（如 `207310-1H-W → M`）。
- 已下架名单（`goods_status`）：命中标为“已下架，不动”。
- `--force-zero`：命令行点名清零（逗号分隔的商家 SKU / 平台 SKU / 款-套系-尺码），同样会打 `pin0`。
- 清零台账保持 0：曾清零且线上仍为 0 的款，不走“无销量保底挂 5 件”的兜底。

---

## 3. 分配核心：五条分支

`shein_pool.allocate()` 为每个 Key 汇总所有店的计划行后，按以下顺序判定。

### 3.1 池子为 0（`stockout`）

```text
if pool <= 0:
    所有参与店 target = 0，action = 清零 / 不动（线上本来就 0）
    说明：仓内 0 件 → 清零（无预售，在途只算补货预警）
```

- SHEIN 半托管**没有预售**，出单仓里没货就是超卖；所以不论 ETA 多久、在途多少，仓内可用为 0 一律清零。
- 唯一的例外是旧配置 `inbound_keep=true`（默认 false，不推荐），会恢复“ETA ≤ 7 天不清零等货到”。

### 3.2 可售 `≤ 1` 天：稀缺分支

判断：`days is not None and days <= clear_days`（`clear_days = 1.0`）。

#### 3.2.1 店铺顺序（优先级）

```text
order = 各店按 store_daily 降序（本店该码 7 天日均）
      再按 single_first：普通单款在前，拆解组件款排最后
```

`store_daily` 来自最新库存管理表 `SHEIN-<店>-` 行的本店 7 天日均。

#### 3.2.2 先给 TEMU / TK 留货（`shein_yield=true`）

按 `priority_tiers` 顺序扣留货量：

```text
avail = pool
for tier in [TEMU, TK]:
    name   = tier.name
    d7     = 该 tier 各店该 Key 的最近 7 天日均合计（load_temu_daily）
    hd     = tier.hold_days            # 默认 3 天
    need   = ceil(d7 * hd)
    take   = min(need, max(0, avail))
    avail -= take
    if take > 0: 记入 reserved
if avail < 1 and reserved:
    mode = yield
    全部 SHEIN 店 target = 0（清零让货）
```

- 优先级固定：**① TEMU（TM-BEL/TM-CH/TM-BH）→ ② TK（TK-TAE/TK-TSA/TK-TH/TK-TC）→ ③ SHEIN**。
- 留货量放不下就少留；TEMU/TK 都没留货（无日均）时 `avail = pool`。
- 若留完 `avail < 1` 且确实留了货 → SHEIN 全清 0 让货（`mode = yield`）。

#### 3.2.3 ETA 分档：保活分摊还是只保一家

ETA 取 `shipment-track.json` 中该 Key 在途票的最早 `predictedShelf - today`（`load_eta()`）。

| ETA 条件 | `mode` | 做法 |
|---|---|---|
| `ETA ≤ eta_keep_days(7)` | `keepalive` | 不清零，保活分摊（见 3.2.4） |
| `ETA > 7` 或 无 ETA | `top1` | 清理其余店，只保优先级最高一家（见 3.2.5） |

#### 3.2.4 `keepalive`：保活分摊 `_spread_floor`

输入是扣留后的 `avail`，输出各店 `quota`：

```text
active = 本店 store_daily > 0 或 线上现有 now > 0 的店
         若一个都没有 → active = order[:1]

left = avail
① 按 order 顺序，对 active 中每家：
   f = floor_of(店, Key)      # ABC 地板：A 20 / B 15 / C 10，默认 10
   if f > 0 and left >= f:
       quota[s] = f
       left -= f
② 若没有任何店拿到 quota 且 avail > 0：
       quota[active[0]] = int(avail)     # 整份给优先级最高的第一家
       left = 0
③ 若 left >= 1：按店铺日均权重再分余量
   对 quota>0 的店（若没有则用全部 active）：
       weight = max(store_daily, 0.01)
       raw = left * weight / sum(weights)
       先取 floor(raw)，余数按小数部分最大的依次 +1
```

- ABC 地板 `floor_of(store, key)`：按**该店自己** `store_daily` 排名，前 20% 为 A、20%~50% 为 B、其余为 C；该店没销量的归 C。`floor_by_class = {"A":20,"B":15,"C":10}`，`floor_default=10`。
- 每个店的目标量是 `地板`，不是“均分一点点”；池子连第一家地板都不够，会把有限余量整份给优先级最高的店，避免每家挂 2 件弱链接。

#### 3.2.5 `top1`：只保优先级最高一家

```text
quota = {每家: 0}
top = order[0]
_f = max(1, min_keep(2), floor_of(top, Key))
quota[top] = min(_f, avail)
其它店 quota = 0
```

#### 3.2.6 稀缺分支最终目标（keepalive / top1 都执行）

逐店计算并覆盖 `quota`：

```text
own_total = members[s].total               # 本店该码套规则后的仓内总库存
d_s       = members[s].store_daily         # 本店该码 7 天日均

q = quota[s]                               # 上一步分到的配额
if d_s > 0:
    q_sales = ceil(d_s * max(1, days))     # 本店日销 × 当前可售天数
    if q < q_sales:
        q = min(q_sales, avail)            # 不低于本店日销对应量，但不超剩余可用

q = min(q, int(own_total))                 # ★ 绝对不许超本店仓内总库存
target = q
action = 不动 / 清零 / 补货 / 降量（按 target 与 now 比较）
```

**要点：**

- `q = min(q, own_total)` 是 2026-12-11 加的保活防超卖限制：`pool` 取的是各店最大值，但某些店有禁借组、本店只能发 `own_total` 件，所以目标绝不能超本店仓内可用。
- 允许降量：如果线上现有数量大于最终 `target`，会通过 `SUB` 降到目标（不是清零）。
- `pins`（hold / force-zero）优先级高于以上，最终强制 `0`。
- 实现细节：`store_daily > 0` 的店都可能被 `q_sales` 上调（即使 `quota` 原本是 0），各店分别用 `avail` 封顶、没有联合预算再校验；`own_total` 仍然逐店硬封顶。

### 3.3 `1 < 可售 ≤ 3` 天：原 v2 池子分配（不变）

进入 `allocate()` 的 `else`（非稀缺）分支，并且不满足 `days is None or days > 3`，即 `1 < days ≤ 3`。

#### 3.3.1 本店 v2 需求 `demand`（来自 `build()`）

数据来自最新库存管理表（`store-daily auto`）的 `ledger`：

```text
d_store = 本店该码 7 天日均（store7）
d_tot   = 全渠道该码 7 天日均（sum7）
```

1. **ABC 分档**（按本店 `store_daily` 排名）：前 20% A、20%~50% B、其余 C；本店无销量归 C。
2. **z 值**：A `1.88` / B `1.65` / C `1.28`（`--z-abc` 可改）。
3. **DOS 目标可售天数**：A `7` / B `3` / C `1`。
4. **趋势调整**：面板 `daily3 / daily14`：
   - `daily3 / daily14 ≥ 1.3` → `DOS_eff = DOS × 1.4`（起量）；
   - `≤ 0.7` → `DOS_eff = DOS × 0.7`（降温）；
   - 其余不变。
5. **σ**：优先 `pstdev(面板 daily3, daily7, daily14) × √7`（`SIGMA_WINDOW=7`）；面板缺三列用台账 `sum3/sum7/sum14`。`z` 按上面 ABC 取。
6. **交期 L**：优先该 Key 的 ETA（`eta_map`），没有则 `lead_days` 默认 45 天。
7. **补货预警 ROP**（只预警，不影响 target）：
   ```text
   SS仓 = z × σ × √L
   ROP  = d_tot × L + SS仓
   在库+在途 = total + transitAll
   若 在库+在途 < ROP → 进补货预警
   ```
8. **本店可支配与需求**：
   ```text
   ratio   = d_store / d_tot
   SS本店  = z × σ × ratio × √local_days(3)
   other   = max(0, d_tot - d_store) × local_days(3)
   avail_v2 = total - other - SS本店
   S       = ceil(d_store × DOS_eff)
   demand  = min(S, max(0, int(avail_v2 × share)))    # share 默认 1.0
   ```
9. **本店无销量（d_store ≤ 0）**：v2 给保底挂单
   ```text
   other0 = max(0, d_tot) × local_days
   avail0 = total - other0
   base   = min(min_listing=5, max(0, int(avail0 × share)))
   # now < base 时 demand=base，否则 demand 落在不动
   ```

#### 3.3.2 正常目标的组成

```text
demand  = row.target        # 上面 v2 需求
buf     = min_buffer        # 默认 5 件
fl      = floor_of(店, Key) # ABC 地板 A20 / B15 / C10
want    = max(demand + buf, fl)
```

- 这是 1～3 天分支的“原逻辑”：`需求 + 5 件保底`，再与本店 ABC 地板取大。
- 只加不减：`want ≤ now` → 不动（历史挂多的不回收）；`want > now` → 补货 `add = min(want - now, remaining)`，`remaining = max(0, pool - Σnow)`。
- 若池子余量不够，只补到余量为止。

#### 3.3.3 新品/无销量组合款超卖保护（在超池判断前）

```text
if store_daily ≤ 0
   and now > pool
   and 本款(款-套系) 是 recipes 的目标款:
       cap = int(pool) if pool >= 1 else 0
       target = cap（低于现有 → 降量）
```

只针对 `recipes` 目标款（组合/套装款），避免本店零销量但线上挂 50 件、组件只能组 0~34 件的超卖。

#### 3.3.4 线上合计超过池子（`used > pool`）→ 先减半，再按店铺日均分

```text
used      = Σ now（该 Key 各店线上合计）
remaining = max(0, pool - used)
over      = used > pool
```

`over=True` 时：

1. **先减半**：每店 `half[s] = ceil(now[s] / 2)`。
2. **按店铺日均权重分配池子**：
   ```text
   dl[s] = max(0, store_daily[s])
   left  = int(pool)
   tot_w = Σ dl[s]
   若 tot_w ≤ 0：退回到按 half 的比例权重（防乱清）
   raw[s]      = left × dl[s] / tot_w
   quota_over[s]= floor(raw[s])，余数按 (日均, 小数部分) 最大者依次 +1
   ```
3. **取两者较小**：`quota_over[s] = min(half[s], quota_over[s])`（若 `dl[s] == 0` 则直接 `0`，即分不到就清 0）。
4. **无销量店保底 5 件**（`min_buffer=5`）：
   - 对 `half[s] ≥ 5` 但 `quota_over[s] < 5` 的店，补到 `min(5, half[s])`；
   - 补的差额从 `quota_over` 最大且仍 ≥5 的店扣（每次最多扣到 5），不从池子剩余额度拿。
5. **最终落盘**：`target = min(now[s], quota_over[s])`：
   - 可能是降量（`SUB now - target`），`quota_over=0` 时清零（`OVERWRITE 0`）；
   - 不会超过现有量（这一分支内不补货）。

#### 3.3.5 未超池（`used ≤ pool`）

```text
for each s:
    if pin0/hold: target=0
    if zero_sales组合保护 above: 降/清 continue
    if want <= now: 不动
    else:
        add = min(want - now, remaining)
        target = now + add
        remaining -= add
```

即：**只加不减，池子余量封顶，地板/5件保底只在需要补货时生效**。

### 3.4 可售 `> 3` 天或无销量数据：合并总库存 × 80%（直接改库存）

判断：`days is None or days > 3.0`，在 `for each s` 内优先于 `over` 超池处理和 `want` 目标逻辑。

```text
tot_t = members[s].total or 面板 total or 0     # 本店该码合并总库存，红框「总库存」
ratio = normal_ratio                            # config/shein_pool.json，默认 0.8
target = floor(tot_t × ratio) if tot_t > 0 else 0
```

- **语义**：可售 `> 3` 天（库存充足）或无销量数据时，**直接把该店该码的库存数改成“最新合并总库存的 80%”**，不再走 v2 需求、5 件保底、ABC 地板、池子余量等约束。
- 合并总库存 = `领星恒信可用 + 帕沃尔加州3 + 帕沃尔 Kansas`，即面板「总库存」列（红框）；**不是领星单家的 `lxTotal`**。
- 取最新一轮刷新后的值（`refresh` 之后的 `load_panel()`）。
- 该分支可以**补货（ADD）也可以降量（SUB）**：
  - `target > now` → 补货 `ADD (target - now)`；
  - `target < now` → 降量 `SUB (now - target)`；
  - 相等 → 不动。
- `hold` / `pin0` 仍最优先，目标强制 `0`，不会补货。
- 若 `members[s].total == 0` 但原始面板 `p.total > 0`，实现上会回退使用 `p.total` 计算（`or` 短路）。
- 例（2026-12-16 dry-run，`102105-3BHL`）：S=629×80%=503；L=630×80%=504；M=760×80%=608；XL=932×80%=745；XXL=420×80%=336。此前误用领星单家 `lxTotal` 导致 S/L/XXL 被误清零，已修正。

---

## 4. 下发（apply）与接口语义

### 4.1 动作 → OpenAPI

| `action` | 条件 | 接口操作 |
|---|---|---|
| 清零 | `target == 0` 且 `now > 0` | `OVERWRITE`，`changeQuantity = 0` |
| 降量 | `0 < target < now` | `SUB`，`changeQuantity = now - target` |
| 补货 | `target > now` | `ADD`，`changeQuantity = target - now` |
| 不动 | `target == now`（或线上本来 0 清零也视为不动） | 不提交 |

接口：

- 查询：`POST /open-api/stock/stock-query`，`invType:"VI"`，半托管虚拟库存。
- 修改：`POST /open-api/stock/change-inventory/v2`，`invType:"VI"`；每批 ≤100 条。
- 清零用 `OVERWRITE + 0` 最稳：平台把总销售库存压到预占+占用的下限，可用必为 0。
- **多仓处理**：`OVERWRITE` / `SUB` 传 `expand_wh=True`，对 stock-query 返回的每个有可用库存的仓都下发，并显式带 `warehouseCode`；`ADD` 仍为单仓（取线上有可用货的仓，取不到回退导出表的仓）；避免只改一个仓导致回读虚假达标。
- 幂等键：每次生成新 `idempotencyKey`，避免旧请求重放；同一主体（openKey）只能改自己的 SKU，BS 复用 `TELALEO` 主体密钥，BE 单独密钥。
- 仓库码以 `stock-query` 实时返回为准，不抄导出模板；缺失 `warehouseCode` 的仓可能被静默忽略。

### 4.2 回读校验（report）

下发后重新 `stock-query` 回读，最多 3 轮（每轮间隔 20s），按动作方向判达标（不要求严格相等，新订单可能立刻锁库存）：

```text
tol = max(2, floor(target × 5%))

target == 0           → usable 必须 == 0
target > now（补货）  → usable >= target 或 target - usable ≤ tol
target ≤ now（降量）  → usable <= target + tol
```

- 全部达标退出码 `0`；3 轮后仍有未达标 → 退出码 `2`（需人工看）。
- dry-run 不提交、不真回读，只打印计划结果。

### 4.3 台账、面板与补货预警

- **清零台账**：`--apply` 且 OVERWRITE 成功、回读 usable==0 的 SKU 记入 `data/shein-clear-ledger.json`，然后重建 `presale-watch.json`（看板「修改库存 · 清零」页签数据）。
- **补货预警**：独立的 `补货预警_<时间>.xlsx`；内容是各店 build 出的 ROP 预警（`在库+在途 < ROP`），不直接改库存。
- **推送飞书**：只有 `--push` 且确实有改动（补货/降量/原线上有货的清零）才推；无改动跳过。标题以 `TEMU` 开头，走库存群 webhook（`shein_stock_sync.stock_webhook()`）。
- 计划表落盘：`D:\together\全托管\SHEIN\池子分配\池子分配_<时间>.xlsx`；字段：店 / 动作 / 商家SKU / 平台SKU / 可售天数 / 日均 / 本店日均 / 仓内池子 / 线上现有 / 目标 / 增量 / 模式 / 说明。

---

## 5. 配置项（`config/shein_pool.json`）

| 配置 | 当前值 | 作用 |
|---|---|---|
| `enabled` | `true` | 池子分配开关 |
| `clear_days` | `1.0` | 可售 ≤1 天进入稀缺分支（用户 12-11 从 3 改回 1） |
| `normal_ratio` | `0.8` | 可售 >3 天/无数据时：目标 = 合并总库存 × 0.8，向下取整 |
| `eta_keep_days` | `7.0` | 可售 ≤1 天时 ETA ≤7 天 → keepalive；否则 top1 |
| `inbound_keep` | `false` | 旧口径：仓内 0 且 ETA≤7 天不清零等货到（已废弃，不推荐） |
| `min_keep` | `2` | top1 最少挂单件数（`_spread_floor` 保底见 floor）；top1 取 `max(1,2,floor)` |
| `min_buffer` | `5` | 1～3 天正常补货的保底件数；超池减半分配时无销量店保底 5 件 |
| `shein_yield` | `true` | 稀缺时先满足 TEMU→TK，余量不足 SHEIN 清零让货 |
| `priority_tiers` | TEMU / TK，`hold_days=3` | 留货层级、门店列表、留货天数（各自 3 天） |
| `priority_hold_days` | `3` | 默认留货天数（tier 未给时用） |
| `order` | `single_first` | 单款优先，拆解组件款排最后；`auto` 则纯按日均 |
| `clear_mode` | `top1_keepalive` | 可售≤1 天、ETA>7 时只保优先级最高一家；否则 `all_zero` 可全清 |
| `domains` | adult `1/2`→BD,BAN,BS；kids `3`→BE | 池子分域 |
| `floor_by_class` | A20/B15/C10 | 各店 ABC 档最小挂单地板 |
| `floor_default` | `10` | 未分档默认地板 |

其它入口参数（`run_shein_pool.py`）：`--stores BD,BAN,BS,BE`、`--policy v2`、`--store-daily auto`、`--export api`（默认）、`--lead-days 45`、`--share 1.0`、`--z-abc 1.88,1.65,1.28`、`--min-listing 5`、`--force-zero ""`、`--apply`（默认 dry-run）、`--push`。

---

## 6. 运行方式与定时任务

```powershell
cd D:\AI-workplace\TEMU

# 1) 预演（不提交）
python scripts\goods\run_shein_pool.py --stores BD,BAN,BS,BE --policy v2 --store-daily auto

# 2) 真下发 + 回读 + 推送
python scripts\goods\run_shein_pool.py --stores BD,BAN,BS,BE --policy v2 --store-daily auto --apply --push

# 3) 只查看某店
python scripts\goods\run_shein_pool.py --stores BD --policy v2 --store-daily auto

# 4) 只看某店单店版（排查用）
python scripts\goods\run_shein_stock.py --store BD --policy v2 --apply
```

- 定时任务 `TEMU-SHEIN-Stock-Sync`（`~/.agents/skills/scheduled-tasks/tasks.json`）：每天 **00:05～23:05 每小时 :05**，直接执行 `scripts\tasks\run_shein_stock_apply.cmd`（无 DSH 套壳），实际命令为：
  ```text
  run_shein_pool.py --stores BD,BAN,BS,BE --policy v2 --store-daily auto --export api --apply --push
  ```
- 日志：`D:\AI-workplace\TEMU\_logs\shein-stock-sync\run_<YYYYMMDD>.log`。

---

## 7. 近期变更记录（2026-12-11 ~ 12-16）

| 提交 | 变更 |
|---|---|
| `a3902e9` | 保活/清零分支不许超卖：keepalive/top1 目标不得超过本店套规则后的仓内可用 `q = min(q, own_total)` |
| `07ed367` | 曾将 >3 天规则改为目标 = 总库存 × 1.5（后续修正） |
| `a422edd` | 曾误改为领星单家 `lxTotal × 1.5`（导致 102105-3BHL 被误清，后续修正） |
| `5192659` | 改为 ×80%，仍误用 `lxTotal`（后续修正） |
| `0e6a6b7` | **最终口径**：80% 取**合并总库存（红框 total = 领星可用 + 帕沃尔加州3 + Kansas）**；`BD-203311-4SetA` 全 5 码写入 `shein_stock_hold.json`（目标 0、禁止补货） |

---

## 8. 常见问题与边界

1. **为什么 102105-3BHL 曾被清零？**  
   旧逻辑取领星单家 `lxTotal`，L/S/XXL 领星为 0 但帕沃尔有货（即面板合并总库存 > 0）；`0 × 1.5 = 0` 把线上 48/20/21 件清了。已改为合并总库存 × 80%，不再清零（见 3.4 例子）。

2. **领星总库存 ≠ 红框总库存？**  
   是的。`linxing-stock.json` 的 `total`/`lxTotal` 只是恒信 LM739 一家；面板红框「总库存」是 `领星可用 + 帕沃尔加州3 + 帕沃尔 Kansas`。当前规则使用的是后者。

3. **在途为什么不算？**  
   SHEIN 半托管没有预售，在途货不能顶线上库存，否则出单没货 = 超卖。`transit` 只用于 ROP 补货预警与 ETA 保活判断。

4. **可售天数为什么不是每店各算一个？**  
   当前 `days = pool / daily_all`，其中 `pool = max(各店 total, 原面板 total)`，`daily_all` 是全渠道 7 天日均；这是池级别稀缺判断。防超卖由各分支的 `own_total` 封顶（keepalive/top1 及 ×80% 分支），1～3 天分支按池子余量封顶。

5. **哪些地方会用 SUB 降量？**  
   ① 可售≤1天 keepalive/top1 最终目标低于现量；② 1～3 天分支 `used > pool` 超池减半分配；③ >3 天或无数据的 ×80% 分支（目标 = 80% 总库存，可能低于现有）；④ 存量 `hold`/`pin0` 强制 0。`normal` 的 1～3 天未超池分支只加不减。

6. **`hold` 和 `skip` 的区别？**  
   `hold` = 本店该款强制线上保持 0、禁止补货（`pin0=True`，目标固定为 0）；其它店不受本店 hold 影响。`skip` = 完全不管：不清零、不补货、不进池子。注意 `hold` 需写三段 `款-套系-尺码`，只写两段不会命中。

7. **`sheets/配置`改完什么时候生效？**  
   配置文件每轮读取，不需要改代码；改 `config/shein_pool.json` 的 `normal_ratio`、`min_buffer`、`floor_by_class` 等立即影响下一轮。

---

## 9. 代码索引

| 文件 | 作用 |
|---|---|
| `scripts/goods/run_shein_pool.py` | 四店池子主入口：refresh → 逐店 plan → alloc → apply → report |
| `scripts/goods/shein_pool.py` | 池子分配器：分域、稀缺 keepalive/top1/yield、1～3 天 v2 分配、>3 天/无数据 ×80% 分支 |
| `scripts/goods/shein_stock_sync.py` | 刷新、面板加载、v1/v2 需求、规则套用、hold/skip、预警、推送、清零台账 |
| `scripts/goods/shein_stock_api.py` | SHEIN OpenAPI 查询/改库存，多仓展开 |
| `scripts/goods/run_stock_track_panel.py` | 刷新帕沃尔 + 领星并发布库存面板（`--skip-track` 不抓九部/十部） |
| `config/shein_pool.json` | 池子阈值/优先级/分域/地板/80% 比例 |
| `config/shein_stock_rules.json` | 替代、借货、禁借、拆解、求和规则 |
| `config/shein_stock_hold.json` | 强制保持 0 / 禁止加库存名单 |
| `config/shein_stock_skip.json` | 完全不管理名单 |
