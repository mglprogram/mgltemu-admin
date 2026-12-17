# SHEIN V3.4 生产实跑报告（2026-12-17）

## 1. 执行结果

- **结论：已正式切换到 `strategy=v34` 并完成一次 `--apply --push` 生产下发。** 提交回读全部通过，退出码 0。
- 入口：`python scripts\goods\run_shein_pool.py --stores BD,BAN,BS,BE --policy v2 --store-daily auto --apply --push --strategy v34`
- 生产默认：`run_shein_pool.py` 的 `--strategy` 默认改为 `v34`；定时脚本 `scripts\tasks\run_shein_stock_apply.cmd` 显式追加 `--strategy v34`，后续 24 小时 :05 自动轮次继续走 V3.4。旧策略可用 `--strategy old` 一键回退。
- 刷新：先完成一次 `sync.refresh()`（帕沃尔 + 领星刷新与面板发布），刷新后领星 `11:39:06`、帕沃尔 `11:39:05`；随后用实时 `stock-query` 查询线上可用（`live_error` 为空）。
- 快照/台账：台账 `十部半托管-库存管理表2026.12.14.xlsx`，`valid=true ok(age=3d)`；快照最大时差 249.1 分钟，低于 360 分钟阈值。
- 输出：`D:\together\全托管\SHEIN\池子分配\池子分配_20261217_1142.xlsx`；V3.4 明细 `D:\together\全托管\SHEIN\V34对照\V34对照_20261217_1144_live.xlsx` / `v34_shadow_20261217_1144_live.json`。

## 2. 下发统计

- V3.4 扫描：806 Key / 1090 行；模式 `out_of_range 191 / blocked 540 / stockout 51 / store_demand 11 / forced_zero 8 / skip_only 5`。
- `1≤D≤3` 命中 11 Key / 20 行，V3.4 目标合计 17 件（旧范围对照目标 177 件）；需要动作 **16 行**（降量10 / 补货2 / 清零4）。
- 叠加旧路径中 `D` 范围外仍由旧策略处理的正常调整 8 行（补货6 / 降量2）；合并后本轮实际提交 **24 行**：`ADD 7 / SUB 13 / OVERWRITE 4`，**全部成功、失败 0、回读未达标 0**。
- 飞书推送：`推送 OK OK`；清零台账更新（BD 新增1，BAN 新增1/更新1，BS 更新1），补货预警 52 条落表。

### 2.1 本次 V3.4 实际下发 16 行

| 店 | 动作 | 商家SKU | 线上现有 | 目标 |
|---|---|---|---:|---:|
| BD | 降量 | BD-102503-5SetB-XXL | 10 | 1 |
| BD | 降量 | BD-H103903-2B-S | 30 | 3 |
| BD | 降量 | BD-YOGA-4SetA-XL | 10 | 1 |
| BAN | 清零 | BAN-203802-4SetA-S | 1 | 0 |
| BS | 降量 | BS-102503-5SetB-XXL | 20 | 2 |
| BS | 降量 | BS-1026-5SetA-L | 15 | 1 |
| BS | 降量 | BS-1040-5SetA-L | 15 | 1 |
| BS | 降量 | BS-202504-5SetB-L | 49 | 2 |
| BS | 清零 | BS-203802-4SetA-S | 5 | 0 |
| BS | 降量 | BS-207202-5SetB-XXL | 6 | 1 |
| BS | 降量 | BS-H103903-2B-S | 16 | 1 |
| BD | 补货 | BD-2038-4SetB-XXL | 0 | 1 |
| BD | 清零 | BD-207202-5SetB-XXL | 2 | 0 |
| BD | 降量 | BD-207310-1C-XXL | 50 | 1 |
| BAN | 清零 | BAN-207310-1C-XXL | 50 | 0 |
| BS | 补货 | BS-YOGA-4SetA-XL | 0 | 2 |

## 3. 执行备注

- 首次带刷新的执行在写出计划表前因新增行的 `store_daily` 类型为字符串而异常退出（**异常发生在 apply 前，未下发任何库存改动**）；已修复为数值后，使用刚刷新的同一面板重新执行 `--no-refresh --apply --push`，成功完成。
- `blocked`（P/G 核心数据缺失 540 Key）未自动写入；`out_of_range` 由旧策略继续处理；`skip/下架` 不写；`hold/pin0` 强制零。
- 未闭环项仍如离线报告：跨 Key 同源实物联合校验、7～14 天严谨历史回放未完成；本轮依据用户已确认的 V3.4 口径先行完成生产切换与实跑。若后续发现同源冲突或需要回退，立即用 `--strategy old` 回旧策略，并基于最新库存重算，不恢复过期快照。
