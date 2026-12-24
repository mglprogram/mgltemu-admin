# 紫鸟 TEMU 授权登录 · 自然过期自动恢复跟踪（2026-12-24 起）

> 基线：Codex 2026-12-24 优化版（`auth_temu_driver.py` / `auth_guard.py`）。
> `seller_temp` 有效期 = 上次成功授权 + 24h 硬到期；到期后同一店铺全部页面一起掉线，属于正常现象。
> **当前状态：现有真机 Cookie 有效；完整过期重新授权已通过模拟测试，自然过期后的自动恢复尚未实测，待跟踪。**

## 1. 每次登录失效/授权要记的字段

| 字段 | 取值 / 说明 |
|---|---|
| 时间 | Asia/Shanghai，精确到秒 |
| 店铺 / 域 | BEL、BHY、KLS/KinglamanSport；`us` 或 `cc`（两域独立，分开记） |
| 触发场景 | 自然过期(24h)、窗口关/重开、卡死页/探针超时、模拟过期、其他 |
| 探针结果序列 | 首次 `OK/LOST/UNKNOWN` 与预算（14s）；重试后结果与预算（32s），有异常写异常类型 |
| 重试次数 | 探针重试 0/1 次；`run_auth` attempt 1/2 次；注意区分两者 |
| 目标域 Cookie | `seller_temp`、`mallid` 是否落地（是/否/读不到=None）；以 `_wait_seller_cookies(domain)` 与 `verify_landing()` 复核为准 |
| 最终结果 | `OK: 已登录，无需授权` / `OK: 进入订单页` / `FAIL: 无法确认登录态，请重试` / 其他原始错误 |
| 耗时与留痕 | 起止时间、耗时；stdout/调用方日志路径，`_logs/temu-sales/<日期>.jsonl` 摘要 |

**采集要点**：保留统一入口的 stdout（逐次探针状态/耗时、`首次探测未定，延长等待重试一次`、cookie 缺失告警、最终 OK/FAIL 都在其中）；`_logs/temu-sales/<日期>.jsonl` 的 `stage=auth` 只是摘要，不替代完整 stdout。遇到登录失效优先跑 `run_temu_auth.py` 或用 `guard_store()`，不要自写点击流程。

## 2. 基线记录

### 2.1 2026-12-24 Codex 真机回归（现有 Cookie 有效，非自然过期）

| 店铺 | 域 | 探针结果序列 | 探针重试次数 | 目标域 Cookie | 新开页稳定复核 | 结果 |
|---|---|---|---|---|---|---|
| BEL | us | 通过（逐次值交付说明未给出，待补） | 未报告 | 通过（Codex 结论） | 通过（Codex 结论） | ✅ 通过 |
| BEL | cc | 通过（逐次值交付说明未给出，待补） | 未报告 | 通过（Codex 结论） | 通过（Codex 结论） | ✅ 通过 |
| BHY | us | 通过（实际复现卡死页与探针 `UNKNOWN`，重试后恢复） | ≥1（重试后恢复） | 通过（Codex 结论） | 通过（Codex 结论） | ✅ 通过 |
| BHY | cc | 通过（实际复现卡死页与探针 `UNKNOWN`，重试后恢复） | ≥1（重试后恢复） | 通过（Codex 结论） | 通过（Codex 结论） | ✅ 通过 |
| 模拟过期 | 未分域（交付说明未细分） | 完整过期重新授权流程 | 不适用 | 通过（模拟） | 通过（模拟） | ✅ 通过（模拟，单独计，不计入自然过期恢复率） |

审计日志旁证（`_logs/temu-sales/2026-12-24.jsonl`）：13:22:22 BHY `stage=auth` 记为 `FAIL: 无法确认登录态，请重试`；13:24:47 BHY `stage=auth` 记为 `OK: 已登录，无需授权`。该摘要不含逐次探针耗时/重试次数/Cookie 明细，后续复现需保留完整 stdout 补录。

### 2.2 自然过期自动恢复观察表（待实测填写）

| 观察到掉线时间 | 店铺 | 域 | 上次成功授权 / 预计到期 | 是否纯自然过期 | 是否自动恢复(无人值守) | 首次 OK 耗时 | 探针序列 / 重试次数 | 目标域 Cookie 落地 | 证据路径 |
|---|---|---|---|---|---|---|---|---|---|
| 待首次自然过期实测 | BEL/BHY/KLS | us/cc | 待补 | 待补 | 待补 | 待补 | 待补 | 待补 | 待补 |

## 3. 统计口径

- **自然过期自动恢复成功率 = 纯自然过期（无人工清 Cookie、无手动切店、非窗口关闭导致）事件中，由统一授权入口自动恢复为 `LOGIN_OK` 的次数 ÷ 纯自然过期事件总数**；按「店铺×域」分别统计，同时给合计。
- 模拟过期、手动清 Cookie、窗口重开、卡死页 `UNKNOWN` 恢复单独归类，**不计入**自然过期成功率分子/分母。
- 一次过期周期只记首个事件；同周期内重复跑只作复测记录。未实际观察到自然过期前，状态保持「待实测」，不以模拟测试代替。
- KLS 同口径：`--store KinglamanSport`，业务页使用 `cc` 域；`guard_store("KLS", domain="cc")` 会自动映射后缀。

## 4. 复现 / 采集入口

```powershell
Set-Location D:\AI-workplace\TEMU
# 单店单域 / 双域（窗口已开；run_temu_auth.py 自己不开窗）
python scripts\power\run_temu_auth.py --store BEL --domain us
python scripts\power\run_temu_auth.py --store BEL --domain cc
python scripts\power\run_temu_auth.py --store BEL --domain both
python scripts\power\run_temu_auth.py --store BHY --domain both
python scripts\power\run_temu_auth.py --store KinglamanSport --domain cc   # KLS 命令行必须写全称
```

- 业务脚本统一走 `lib/auth_guard.guard_store(store, domain="us"|"cc", log=...)`；发货总链在端口探到后对 TEMU 店 `us`+`cc` 各兜一次。
- 探针 `UNKNOWN` 会重试（14s→32s）；仍 `UNKNOWN` 时 `run_auth` 返回 `FAIL: 无法确认登录态，请重试`，`guard_store` 返回 `skipped/reason=unknown`，都**不是**自然过期已恢复，不要计入分子。
- 维护基线/红线：`D:\AI-workplace\TEMU\docs\codex-ziniao-auth-handoff.md`；操作规则：`C:\Users\saing\.agents\skills\temu-login-auth\SKILL.md`。
