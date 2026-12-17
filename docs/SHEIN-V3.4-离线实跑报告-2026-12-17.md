# SHEIN V3.4 零销量尺码基础库存 · 离线实跑报告

- 运行时点：2026-12-17 11:17:29（Asia/Shanghai）
- 输入快照：领星 11:15:59、帕沃尔 11:15:58、`shein-goods.json` 07:30:02
- 台账：`十部半托管-库存管理表2026.12.14.xlsx`（`总销售表`，业务日期 2026-12-14，3 天龄）
- 入口：`python scripts\goods\run_shein_pool.py --v34-offline --stores BD,BAN,BS,BE`
- **本次只读离线实跑：不刷新、不写库、不写台账、不推送、不改定时任务。**
- 输出：`D:\together\全托管\SHEIN\V34对照\V34对照_20261217_1117.xlsx`、`v34_shadow_20261217_1117.json`

## 1. 核心实现

| 文件 | 内容 |
|---|---|
| `scripts/goods/shein_pool.py` | 新增 V3.4 纯计算：`v34_budget`（Decimal 预算）、`v34_foundation`（F 5/3/1/0）、`v34_integer_allocate`（交叉相乘的整数最高平均数分配器）、`v34_zero_allocate`（零销量店逐层 SHA256 分配）、`allocate_v34_key`（单 Key 全流程 + trim_only 降级） |
| `scripts/goods/shein_stock_sync.py` | 新增 `load_ledger_v34` 严格台账读取：缺表不读首表；区分 missing/blank/uncached/negative/nonfinite/invalid；同店同码多链接求和并标 `duplicate=True`，不再把缺失写成 0 |
| `scripts/goods/shein_v34_shadow.py` | 只读快照构建、分域、规则后 `own_i`、U（skip 链接及单配方组件折算）、SKC 三态、旧计划对照、JSON/XLSX 输出 |
| `scripts/goods/run_shein_pool.py` | 新增 `--v34-offline` 入口；与 `--apply/--push` 互斥，只读离线运行 |
| `scripts/tests/test_shein_pool_v34.py` | 28 个测试全部通过（算例 A/B/C、D 边界 0.9999/1/1.0001/1.5/1.5001/2/2.0001/3/3.0001、缺失/空白/无缓存公式/负数/非有限、hold、skip、BE 单店、重复链接、降级恢复、回填目标不重复加、打乱输入不变等） |

## 2. 本次实跑摘要

- 快照校验：`ok(spread=225.9min)`（配置阈值 360 分钟）；`shein-goods.json` 年龄 3.79h，低于 8h 阈值。
- 台账校验：`valid=True`（`ok(age=3d)`）；台账与面板 `dailyFile` 同名同窗口；`4171` 条 SHEIN 行全部有效；`duplicate_keys=84`（不同链接归一后同码，已保留链接数并验证）。
- 覆盖：806 个 Key、1090 条门店行。模式分布：
  `out_of_range 191 / blocked 540 / stockout 51 / store_demand 11 / forced_zero 8 / skip_only 5`。
- 动作分布（全部行）：`blocked 974 / 不动 100 / 降量 8 / 补货 4 / 清零 4`。
- 只有 `1≤D≤3` 的主模式命中了 **11 个 Key / 20 行**；同范围旧计划目标合计 297 件 → V3.4 目标合计 **17 件**，其中 **16 行需要动作**（其余 4 行 V3.4 目标为 0 且现量也为 0）。

### 2.1 需要动作的 16 行（离线建议，未下发）

| Key | 店 | 旧计划目标 | 现量 | V3.4目标 | 差额 | 动作 | SKC状态 |
|---|---|---:|---:|---:|---:|---|---|
| 102503-5setb-xxl | BD | 10 | 10 | 1 | -9 | 降量 | positive |
| 102503-5setb-xxl | BS | 20 | 20 | 2 | -18 | 降量 | positive |
| 1026-5seta-l | BS | 15 | 15 | 1 | -14 | 降量 | positive |
| 103903-2b-s | BD | 61 | 62 | 3 | -59 | 降量 | positive |
| 103903-2b-s | BS | 61 | 62 | 1 | -61 | 降量 | positive |
| 1040-5seta-l | BS | 15 | 0 | 1 | +1 | 补货 | positive |
| 202504-5setb-l | BS | 98 | 98 | 2 | -96 | 降量 | positive |
| 2038-4setb-xxl | BD | 0 | 0 | 1 | +1 | 补货 | size_zero |
| 203802-4seta-s | BAN | 1 | 1 | 0 | -1 | 清零 | positive |
| 203802-4seta-s | BS | 10 | 10 | 0 | -10 | 清零 | positive |
| 207202-5setb-xxl | BD | 旧计划未含 | 2 | 0 | -2 | 清零 | size_zero |
| 207202-5setb-xxl | BS | 6 | 6 | 1 | -5 | 降量 | positive |
| 207310-1c-xxl | BAN | 旧计划未含 | 50 | 0 | -50 | 清零 | skc_zero |
| 207310-1c-xxl | BD | 旧计划未含 | 50 | 1 | -49 | 降量 | skc_zero |
| yoga-4seta-xl | BD | 0 | 0 | 1 | +1 | 补货 | positive |
| yoga-4seta-xl | BS | 0 | 0 | 2 | +2 | 补货 | size_zero |

说明：`旧计划目标` 来自 `池子分配_20261217_1005.xlsx`（10:05 旧策略计划，仅作对照）；`旧计划未含`表示旧策略当天未给该行分配目标，不代表旧目标=0。现量来自 07:30 导出的线上可用快照，与 11:16 库存面板存在约 3.8h 时差。

### 2.2 零销量基础库存覆盖

- 标记为零销量的门店行：`skc_zero / size_zero / skc_unknown` 合计 560 行（其中仍有大量因 D>3、D<1、blocked 未进入主模式）。
- 进入 V3.4 且确认 d=0 的店：`2038-4setb-xxl` 的 BD/BAN/BS（BD 得 1 件基础库存，BAN/BS 因 own=0 为 0）；`207310-1c-xxl` 的 BD/BAN（BD 留 1 件，BAN 0）；`yoga-4seta-xl` 的 BS 得 2 件；`207202-5setb-xxl` 的 BD 从 2 件清到 0。
- 正销量与零销量使用同一个 `B`，第一轮正销量理想配额不被第二轮零销量削减；`D=1` 时 `B=0/F=0` 全部受管店目标 0。

### 2.3 阻塞/降级原因（未进入主模式）

- Key 级 blocked 270 个：`P_invalid`（导出有在售链接，但领星/帕沃尔规则后面板无该 Key 记录，无法确认仓内池，不用 0 猜）。
- Key 级 blocked 270 个：`G_invalid`（面板无该 Key 或 G≤0；G=0 也不套 5/3/1，按无数据/待核实处理）。
- `out_of_range` 191 个 Key：`D>3` 177 个（保留旧 80% 路径用于对照，未由 V3.4 改写）；`D<1` 14 个（保留旧稀缺/让货路径对照）。
- `stockout` 51 个 Key、`forced_zero` 8 个 Key、`skip_only` 5 个 Key：分别按 P≤0 清零、hold/pin0 强制 0、skip/下架不写处理；这些没有进入 store_demand。
- 本次无 `trim_only` 命中（台账行全部有效，未触发缺行/负值/Σd>G）；降级能力已用单元测试覆盖。

## 3. 未闭环 / 上线前必须确认

1. **本次未执行 `--apply` / `--push`，未改线上库存**；所有结果都是 11:17 只读快照建议。执行前需要用最新实时库存/实时线上可用重算（07:30 的 `now` 与 11:16 仓内快照相差 3.8h，不适合直接写）。
2. **同源冲突**：已做 skip 链接同码占用 U 与单配方组件折算、`U_ambiguous_recipe` 阻断；但「多个正销量/零销量目标共享同一组件或借货组」的跨 Key 联合校验尚未完整落地（当前没有实际命中冲突，但达不到文档的全部上线要求），不应直接切生产。
3. **历史回放**：本机只有逐小时旧计划表（含显示时已四舍五入的日均、旧目标，缺少逐店实时 own_i、U、共享占用和逐单库存事件快照），不能严谨回放 7～14 天 V3.4 的真实动作/恢复时长；本轮不伪造历史回放结论。
4. 业务待确认：是否接受主模式下大幅回收高于基础/1 天需求的存量（例如 202504-5setb-l BS 98→2、103903-2b-s BD/BS 62→3/1）、是否接受 D=1 清零、3 天附近新旧切换跳变、台账有效期阈值（本轮 3 天）、快照时差阈值（本轮 360 分钟）。
5. 正式上线前建议：先确认上述口径，再将 V3.4 接入生产定时任务并替换旧路径；切换后保留一键回退旧策略。当前定时任务仍是旧逻辑，未改动。

## 4. 产物

- 明细与池子汇总：`D:\together\全托管\SHEIN\V34对照\V34对照_20261217_1117.xlsx`（sheet：V34明细、池子汇总、摘要）
- 机器可读：`D:\together\全托管\SHEIN\V34对照\v34_shadow_20261217_1117.json`
- 测试：`python -m pytest scripts\tests\test_shein_pool_v34.py -q` → **28 passed**
