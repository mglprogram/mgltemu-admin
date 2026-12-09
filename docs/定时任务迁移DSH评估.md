# 定时任务迁移到 DSH 会话执行 · 评估表

> 生成于 2026-12-09。依据：`tasks.json` 42 个任务的当前配置 + 各任务入口脚本的实际行为。
> **现状：13 个已走 DSH（`run_via_dsh.cmd` → `dsh_task.py` → headless agent），29 个直跑。**

## 一、迁移的机制与代价（先明确判据）

走 DSH 的含义：外层 `wscript` → `run_via_dsh.cmd` → `dsh_task.py` → 启动一个 **headless DSH 会话** → agent 按提示词用 `dsh_run.py` 调原来的 `run_*.cmd`。

| 收益 | 代价 |
|---|---|
| 失败时 agent 会**读日志、写中文诊断**（verdict），告警里能直接看到人话原因 | 每轮多一次模型调用：**数十秒启动开销** + 消耗 token/额度 |
| agent 可自行判断「要不要重试 / 怎么补救」 | 多一个依赖：**DSH 挂了、模型欠费、网关抖动**都会让任务失败（12-07 那次 13 个任务全 rc=71 就是模型通道问题） |
| 统一入口，哨兵记录真实 rc | 长任务的外层超时必须更宽松（agent 预算 = `timeout_minutes - 1` 分钟） |
| | 沙箱边界：需要写工作区外文件的任务会被拒 |

**结论性判据：只有「失败原因需要人去读日志才能搞懂」的任务，迁到 DSH 才有净收益。**
跑得快、失败一目了然、或者本身就在守护 DSH 的任务，迁过去是纯加成本。

---

## 二、不能迁（6 个）—— 迁了会自伤或失去功能

| 任务 | 为什么不迁 |
|---|---|
| `WorkBuddy-Proxy-Sentinel` | **它会 kill 并重启 DSH 宿主进程**。跑在 DSH 会话里 = 把自己杀掉，永远无法完成 |
| `DSH-Lark-Bridge` | 长驻桥接进程（`launcher.mjs` 常驻不退）。DSH 的 job object 会掐掉后台进程，`notify_panel` 那类「活过任务本身」的需求在这里彻底失效 |
| `Antigravity-Bridge-Keepalive` | 守护 **DSH 自己的模型路由**（8737）。循环依赖：DSH 要用它，它不能依赖 DSH |
| `Gemini-Gateway-Keepalive` | 同上，守护 8738 网关。而且它是**每 30 分钟一次**的高频探活，套 LLM 纯浪费 |
| `DailyReminder1440` | **弹窗提醒本身就是功能**。DSH 无头运行，弹窗消失 = 功能没了 |
| `CreateDailyFolder_Lehang_0900` | 一行 `mkdir`。没有任何「需要 agent 诊断」的空间，迁过去只是多一次模型调用 |

---

## 三、不建议迁（3 个）—— 收益接近零，风险明确

| 任务 | 实测耗时 | 理由 |
|---|---|---|
| `TEMU-Memory-Guard` | 0.2 分 | 内存回收，失败没有诊断价值；而且**内存紧张时恰恰是 DSH 最不该再起会话的时候** |
| `DSH-ImagePatch-Repair` | 0.1 分 | 打补丁，失败信息已写进日志。同样：它在修 DSH，不该依赖 DSH |
| `WorkBuddyAutoSignin` / `WorkBuddyGrowthPoll` | 秒级 | `pythonw.exe` 直跑已稳定多年；套 LLM 只多一个依赖。（这两个历史上已评估过，结论不变） |

---

## 四、可以迁，但收益有限（6 个）—— 低风险、低收益

这些任务都是「拉数据/发消息」，失败原因从日志一眼可读，迁过去主要是**统一入口**的收益。

| 任务 | 实测 | 迁的收益 | 风险 |
|---|---|---|---|
| `Ops-Daily-Digest` | 0.3 分 | 低（它本身就是汇总器） | 低 |
| `TEMU-Stock-LX-Evening` | 1 分 | 低 | 低 |
| `TEMU-Stock-Track-Daily` | 1 分 | 中（跨多个看板，失败原因多样） | 低 |
| `TEMU-OMS-Abnormal-Export-Daily` | 1 分 | 低 | 低 |
| `TEMU-BH2-Stock-Notice` | 1 分 | 低 | 低 |
| `TEMU-Shein-Egress-Guard` | 3 分 | 低（它本身是网络守卫） | 低 |

---

## 五、值得迁（8 个）—— 失败原因确实需要人读日志

这些任务**链条长、失败模式多**，正是 agent 诊断能帮上忙的地方。

| 任务 | 实测 | 为什么值得迁 |
|---|---|---|
| `TEMU-Shipment-Track-Daily` | 5 分 | 抓 3 个来源（领星/帕沃尔/乐航渠道），失败点分散 |
| `TEMU-Chase-Stock-Sync` | 4 分 | 催货表 + 双库存源比对，口径容易错 |
| `TEMU-SHEIN-OnSale-Daily` | 6 分 | 4 店接口，有 IP 白名单/QPS 限流等多类失败（12-02、12-07 都踩过） |
| `SHEIN-Campaign-Watch-Weekly` | 2 分 | 接口 + 报名状态，失败原因不直观 |
| `SHEIN-Campaign-Closing-Daily` | 2 分 | 同上 |
| `TEMU-Presale-Panel-Sync` | 8 分 | 3 店窗口 + 端口探测，12-07 就因窗口被占只读到 1 店 |
| `TEMU-HX-Sync-0630-1230-1830` | 8 分 | 领星同步，口径复杂 |
| `TEMU-SHEIN-Stock-Sync` | 10 分 | 三库对齐 + 批量改库存，失败模式多 |

---

## 六、需要单独决策（4 个）

| 任务 | 情况 |
|---|---|
| `TEMU-Pending-Confirm-Daily` | **165 分钟超时 + 独占 BHY/BEL 窗口 + 逐单点击**。DSH 的 verdict 对长任务无额外收益，且 agent 中断会留下半完成状态。建议**保持直跑** |
| `TEMU-HX-Smart-Ship` | 40 分钟、占三店窗口。同上的顾虑，但链条最长、最需要诊断。**建议试迁一轮观察** |
| `TEMU_Bottom_DailyStockSync` | 入口归 `temu-bottom-stock-sync` 技能自己管，不在本仓库。要迁得先改那个技能的注册脚本 |
| `Powerwarehouse-SKU-Migrate-Daily` | 入口在 `powerwarehouse-ops` 技能。它是**写操作**（改帕沃尔后台），agent 自行重试有风险，建议保持直跑 |
| `TEMU-Auth-Keepalive` | 续登录态，失败会推「需人工登录」。可迁，但它是**所有 TEMU 任务的前置**，套一层 DSH 反而增加失败面 |

---

## 八、落地结果（2026-12-09 完成）

**27 / 42 已走 DSH**（第 1 批 9 个 + 第 2 批 5 个 + 原有 13 个）。剩余 15 个**全部是「不该迁」**，不是没做完。

| 类别 | 数量 | 任务 |
|---|---|---|
| ✅ 已走 DSH | **27** | 全部业务主力任务 |
| ❌ 不能迁 | 8 | WorkBuddy-Proxy-Sentinel、DSH-Lark-Bridge、两个 Keepalive、DailyReminder1440、CreateDailyFolder、WorkBuddyAutoSignin/GrowthPoll |
| ⚠️ 不建议迁 | 2 | TEMU-Memory-Guard、DSH-ImagePatch-Repair |
| 🔍 保持直跑 | 3 | TEMU-Pending-Confirm-Daily（165min）、Powerwarehouse-SKU-Migrate-Daily（写操作）、TEMU-Auth-Keepalive（前置） |
| 🧩 外部技能 | 1 | TEMU_Bottom_DailyStockSync |
| 🧪 待单独试迁 | 1 | TEMU-HX-Smart-Ship |

实测验证：`SHEIN-Campaign-Watch-Weekly` rc=0（16.1s）、`Ops-Daily-Digest` rc=0。

**为什么要停在 27 而不是 42**：剩下每一个迁过去都是**净损失** ——
要么会杀掉 DSH 自己，要么失去弹窗功能，要么只是给一行 mkdir 加一次模型调用。
迁得越多，12-07 那种模型通道单点故障的影响面就越大。

## 七、建议的落地顺序

```
第 1 批（8 个，值得迁）：Shipment-Track / Chase-Stock / SHEIN-OnSale /
                          SHEIN-Campaign×2 / Presale-Panel-Sync /
                          HX-Sync / SHEIN-Stock-Sync
第 2 批（6 个，可迁）：Ops-Digest / Stock-LX-Evening / Stock-Track /
                        OMS-Abnormal / BH2-Stock / Shein-Egress-Guard
不迁（6 + 3 个）：守护 DSH 的、弹窗的、秒级的、mkdir 的
单独评估（4 个）：Pending-Confirm（保持直跑）/ HX-Smart-Ship（试迁）/
                  Bottom-StockSync（需改外部技能）/ PW-Migrate（保持直跑）
```

⚠ **必须先做的前置**：12-07 那次模型通道故障（`workbuddy/deepseek-v4.1-flash` 400 + 3425 端口不通）让 13 个已迁任务**全部 rc=71**。迁得越多，**单点故障面越大**。所以：

1. 先给 headless 配一个**备用模型通道**（当前已切到 `hy4flash-free`，但要确认额度够）
2. 建议保留「一键回滚到直跑」的开关（`DSH_AGENT_ENABLED=0`，机制已存在）
3. 每批迁完观察 2~3 天再迁下一批
