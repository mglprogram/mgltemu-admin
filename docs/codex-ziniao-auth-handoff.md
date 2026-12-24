# 紫鸟店铺授权登录 · Codex 优化版移交与维护基线

> 基线：**2026-12-24 Codex 优化并真机实跑**。所有路径相对 `D:\AI-workplace\TEMU`，除非另注。
> 目标：后续维护只复用这一版登录授权逻辑，保留现有调用接口与 CDP 架构，禁止用旧版本/旧备份覆盖。

## 1. 一句话结论

紫鸟**客户端**登录本身没有项目脚本，走 `ziniao-cli doctor` / `ziniao-cli zclaw login`；
**店铺窗口内**的 TEMU 登录/授权以 Codex 2026-12-24 优化版为准：
`scripts/power/lib/auth_temu_driver.py`、`scripts/power/lib/auth_guard.py`
（测试 `scripts/power/tests/test_auth_stale_shadow.py`）。BEL、BHY 两店 `us`+`cc` 真机均通过，KLS 同口径。

## 2. 文件清单

### 2.1 直接实测入口（接口不变）

| 文件 | 作用 | 常用命令 |
|---|---|---|
| `scripts/power/open_and_auth.py` | 开窗 + 授权一键跑（先 `ziniao_store.open_store`，再调 `run_temu_auth.py --domain both`） | `python scripts/power/open_and_auth.py BEL` |
| `scripts/power/run_temu_auth.py` | 主入口：查窗口/探 CDP 端口 → 授权 → 按 D4 复核 | `python scripts/power/run_temu_auth.py --store BHY --domain both` |
| `scripts/power/run_temu_auth_pipeline.py` | 分阶段排障（port/check/region/confirm/verify），失败可 `--from <阶段>` 续跑 | `python scripts/power/run_temu_auth_pipeline.py --store BEL --stage check` |

`run_temu_auth.py`：`--store <店后缀>`、`--domain us|cc|both`（默认 us）、`--dry-run`、`--list-stores`、`--port <N>`。
**它自己不开窗**：窗口关着时 `HARD STOP rc=42`，不是授权失败；开窗由调用方负责。

### 2.2 最小依赖链（全部必给）

```
scripts/power/lib/auth_temu_driver.py      # ★ 本次修改：授权主逻辑、探针、严格匹配、双复核
scripts/power/lib/auth_guard.py            # ★ 本次修改：业务统一兜底 guard_store()，UNKNOWN 重试
scripts/power/tests/test_auth_stale_shadow.py  # ★ 本次修改：新增 5 个离线用例
scripts/power/lib/cdp_transport.py         # target-level CDP 连接；禁止改回 Playwright connect_over_cdp
scripts/power/lib/ziniao_store.py          # 开窗/关窗/端口探测/紫鸟登录态自检
scripts/power/lib/login_state.py           # cookie 指纹与 24h 到期告警
scripts/power/data/ziniao_power_map.json   # 店铺后缀 → 窗口名 / storeId
scripts/lib/preflight.py                   # 跑前自检
scripts/lib/quiet.py                       # 子进程静默
scripts/lib/zport.py                       # 端口探测
scripts/proc_util.py                       # 统一子进程硬超时
```

### 2.3 可选（理解保活或排障时给）

```
scripts/tasks/temu_auth_keepalive.py       # 每天主动刷新 BHY/BEL 的 seller_temp 票
scripts/tasks/run_temu_auth_keepalive.cmd
scripts/power/auth_watch_deep.py           # 授权状态观测/截屏排障
scripts/bel_goods/flux_auth.py             # 旧独立 CDP 实现（仅供对照，主链禁止调用）
scripts/power/run_temu_fulfill.py          # 发货总链：端口探到后调 auth_guard.guard_store(us+cc)
```

### 2.4 判定权威与记忆（必给文档）

- `C:\Users\saing\.agents\skills\temu-login-auth\SKILL.md` —— D1-D4 唯一判定表、新基线、代码层不变量 C1
- `C:\Users\saing\.agents\skills\ziniao-shared\SKILL.md` —— `ziniao-cli doctor` / `zclaw login` 硬约束
- `D:\AI-workplace\TEMU\docs\ziniao-auth-recovery-track.md` —— 登录失效留痕字段与自然过期恢复跟踪表
- `C:\Users\saing\.dsh\AGENTS.md` §9 —— 全局记忆：以 Codex 优化版为准，禁止旧版覆盖

## 3. 2026-12-24 Codex 优化内容（维护时别退回旧行为）

| # | 优化 | 实现要点 |
|---|---|---|
| 1 | UNKNOWN 自动重试，第二次预算 32s | `probe_login_state(..., timeout_s=14.0)` 返回 `LOGIN_UNKNOWN`：`run_auth` `sleep(1)` 后以 `timeout_s=32.0` 重探；`guard_store` 按 `(14.0, 32.0)` 重试，探针抛异常也走同一重试。仍 UNKNOWN：`run_auth` 返回 `FAIL: 无法确认登录态，请重试`；`guard_store` 返回 `ok=False, skipped=True, reason="unknown"`，不触发授权也不按已登录放行 |
| 2 | 登录成功必须连续稳定 ≥8s | `probe_login_state` 用 `stable_since`；只有 `_url_is_seller_page(domain)` 才置起点；target 丢失、空白/其它页、离开业务页、`/json/list` 抛 `OSError/ValueError` → 清零重计；`stable_since` 持续满 `settle_s=8.0`（`gap=2.0`）才 `LOGIN_OK`。默认 14s 预算内慢落地时同标签补足观察窗，硬顶 `14+8+2=24s`（显式短超时不延长） |
| 3 | 修旧订单页残影假成功 | 新开后台页真请求目标业务页 + 连续稳定观察；不再看窗口里旧 `/mmsos/` URL 判有效；目标域有效 cookie 缺 `seller_temp`/`mallid` 直接 `LOGIN_LOST` |
| 4 | 严格按域名+路径匹配授权页 | 新增 `_auth_kind(url, domain)`：仅 `https`；`agentseller-us.temu.com/auth/authentication`→us、`agentseller.temu.com/auth/authentication`→cc（还须 `domain` 一致）；`seller.kuajingmaihuo.com/settle/seller-login`→`seller-login`、`/login`→`login`；path 经 `unquote().lower().rstrip("/")`；跨域/示例域名/`redirectUrl` 不算。`find_auth_page(b, domain)` 必须有真实授权 UI 才优先选 `seller-login`，否则回退当前域 `authentication`；空白旧授权页不挡区域入口。`_auto_login_fresh_page`/`_try_auto_login_page` 也改用 `_auth_kind(url)=="login"` |
| 5 | 点商家中心后动态等确认框 | 原页可能已关闭；重连后最长 12 次×1s 轮询，必须 `kind=="seller-login" and _page_has_auth_ui(pg)` 才继续；超时则 `continue` 重查登录态，不在区域页误提交 |
| 6 | 授权成功双重复核 | 落地后 `_wait_seller_cookies(domain, deadline_s=12.0)` 确认 `seller_temp`+`mallid` 已落地，再 `verify_landing()`：新开页 `probe_login_state(..., keep_on_lost=False)` 必须 `LOGIN_OK`；attempt 成功 / 收尾复查 / 跳转异常复核三处都走此闸门 |
| 7 | guard_store 探针异常重试 | 探针调用包在 `(14.0, 32.0)` 循环中；`LOGIN_UNKNOWN` 首次后日志写「首次探测未定，延长等待重试一次」；仍未知跳过自动授权 |

**接口与架构未变**：`guard_store(store, log=print, timeout=300.0, domain="us", enabled=True, window="")`、`run_auth(port, shop, domain="us")`、`probe_login_state(port, domain="us", ...)` 原签名兼容；仍是 `cdp_transport` target-level CDP，没有 Playwright 回退。

## 4. 真机与离线验证（2026-12-24）

- **真机**：BEL `us`、`cc` 均通过；BHY `us`、`cc` 均通过，实际复现卡死页及探针 `UNKNOWN`，重试后恢复成功。
- **离线**：Codex 报 141 passed / 1 failed；本次同步后复跑授权相关 11 个测试文件：**144 passed / 1 failed**，唯一失败仍是修改前已存在的 `scripts/tests/test_auth_guard_coverage.py::TestNoUnregisteredBrowserScript::test_every_window_touching_entry_is_registered`（历史脚本登记清单不全，不是本次改动引入；本次未修改该清单）。
- **Cookie 状态**：真机现有 Cookie 有效；完整过期重新授权流程已通过模拟测试，**自然过期后自动恢复待实测跟踪**（不得把模拟结果写成自然过期已验证）。
- 审计摘要：`_logs/temu-sales/2026-12-24.jsonl` 可见 BHY 13:22:22 `FAIL: 无法确认登录态，请重试`，13:24:47 `OK: 已登录，无需授权`；摘要不含逐次探针耗时/重试次数/Cookie 明细，复现时保留完整 stdout。

## 5. 离线闸门（改动前后各跑一次）

```bash
python -m pytest -q -p no:cacheprovider \
  scripts/power/tests/test_auth_stale_shadow.py \
  scripts/power/tests/test_auth_domain.py \
  scripts/power/tests/test_auth_guard.py \
  scripts/power/tests/test_ziniao_login_gate.py \
  scripts/power/tests/test_login_state_fingerprint.py \
  scripts/tests/test_auth_guard_hard_timeout.py \
  scripts/tests/test_auth_guard_coverage.py \
  scripts/tests/test_auth_both_domains.py \
  scripts/tests/test_auth_no_auth_page_probe_ok.py \
  scripts/tests/test_hung_page_blocks_auth.py \
  scripts/tests/test_temu_auth_pipeline.py
```

新增用例来自 `test_auth_stale_shadow.py`：中断的停留不算稳定、跨域/redirect 不匹配、空白旧授权页不挡区域页、过期会话等延迟确认框、慢落地补足完整观察、`guard_store` UNKNOWN 重试后授权。
`test_auth_guard_coverage.py` 是强制闸门：碰店铺窗口的业务入口必须接 `guard_store()`，顺序为「探到端口之后、第一个业务步骤之前」并登记 `BROWSER_SCRIPTS`；目前该项因历史未登记脚本而失败，新增脚本时仍必须登记。

## 6. 真机实测步骤与验收

1. **前置**：紫鸟客户端运行且已登录；`ziniao-cli doctor` 本地项通过，明确未登录只能执行 `ziniao-cli zclaw login`（不是 `ziniao-cli login`）。
2. **开窗**：`python scripts/power/open_and_auth.py <BEL|KinglamanSport|BHY>`（窗口已开则跳过开窗）。
3. **授权**：`python scripts/power/run_temu_auth.py --store <店后缀> --domain both`（或单域 us/cc）。
4. **验收**：输出 `OK: 已登录，无需授权` 或 `OK: 进入订单页`（含跳转期 TargetClosedError 复核档），退出码 0；D4 用 host+path 复核（禁止整串子串包含）。

| 店（后缀） | 紫鸟窗口 | storeId | 需要过的域 |
|---|---|---|---|
| BHY | `TM-BHY-YJF` | 27697436126374 | `us` + `cc` |
| BEL | `TM-BEL-MGL` | 27677489075954 | `us` + `cc` |
| KinglamanSport（业务简称 KLS） | `TM-KinglamanSport` | 27364108847582 | `cc`（业务页 `/goods/list` 在 cc 域） |

KLS 命令行必须写 `--store KinglamanSport`（写 `KLS` 查不到店）；`guard_store("KLS", domain="cc")` 内部会经 `AUTH_SUFFIX` 映射；发货总链对 TEMU 店 `us`+`cc` 各兜一次。

## 7. 不可破坏的不变量（红线）

- 连接层只用 `cdp_transport.connect(port)`，禁止 Playwright `connect_over_cdp`（紫鸟窗口 15s 超时）。
- CDP 端口每次开窗/重开都变，必须现取；禁止复用上次端口或把 `9480/9481/9097/7897` 当内核端口。
- 登录态 = 目标域有效 cookie + 新开业务页连续稳定 ≥8s（`probe_login_state`），不是「窗口里有没有 `/mmsos/` 旧页」；观察窗内出现登录页即 `LOST`；中断/空白/CDP 异常必须重新计时。
- `UNKNOWN` 只重试一次（32s 预算）；仍 UNKNOWN 必须停下/跳过，**不得按已登录放行，也不得乱触发授权**。
- 授权页只用 `_auth_kind(url, domain)` 严格 https+host+path 判定；跨域或 `redirectUrl` 不算；空白旧 `seller-login` 无 UI 时不得阻挡本域认证页。
- 点商家中心后必须动态轮询到有 UI 的 `seller-login`（≤12s），不在区域页提交；成功后必须 `_wait_seller_cookies` + `verify_landing()` 两项都过才返回 OK。
- 切店弹窗默认只点「不切换/取消」；点「确认切换」会让本窗口原店铺所有标签掉登录。
- 认证页点「中国地区·商家中心」前等区域卡片渲染；点击优先 JS `el.click()`，授权确认按钮不行时用带 `buttons:1` 的真实鼠标事件，每种点击都复核页面确实推进。
- 只清理自己登记过的页（`registered_targets`），用户的页永不关；内存紧张（`avail_phys_mb() < 800`）时用户的页也不导航修复，只告警。
- `seller_temp` 有效期 = 上次授权 + 24h，到期全体页面一起掉线，属正常硬到期，不是脚本改坏了什么。

## 8. 后续执行要求：统一入口 + 留痕 + 跟踪

- **所有 TEMU 业务脚本统一复用** `lib/auth_guard.guard_store()` / `run_temu_auth.py` → `auth_temu_driver.run_auth()`；保持现有调用接口与 `cdp_transport` 架构，不复制/分叉授权逻辑，不调用 `flux_auth` 旧分支，避免旧版本覆盖本次修改。KLS 同口径。
- **登录失效时优先现有统一授权入口**，记录：①探针结果序列（OK/LOST/UNKNOWN 与各次预算/耗时）②重试次数（探针重试 0/1 与授权 attempt 1/2 分开）③目标域（us/cc）④目标域 Cookie 是否落地（`seller_temp`+`mallid`，是/否/读不到 None）⑤最终输出与耗时/日志路径。
- **持续跟踪自然过期后的自动恢复成功率**：登记到 `docs/ziniao-auth-recovery-track.md`；模拟过期/手动清 Cookie/窗口重开/卡死页恢复不计入自然过期成功率的分子或分母；未实际观察到 24h 自然过期前保持「待实测」。
