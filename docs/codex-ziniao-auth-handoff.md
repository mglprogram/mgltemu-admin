# Codex 实测移交：紫鸟店铺授权登录脚本

> 基线核验：2026-12-24。所有路径相对 `D:\AI-workplace\TEMU`，除非另注。
> 目标：让 Codex 不猜、不改架构，直接拿这套文件实测跑通 TEMU 店铺窗口登录/授权。

## 1. 一句话结论

紫鸟客户端登录本身**没有项目脚本**，走 `ziniao-cli doctor` / `ziniao-cli zclaw login`；
店铺窗口内的 TEMU 登录/授权由 `scripts/power/run_temu_auth.py` 实测跑通，可先用
`scripts/power/open_and_auth.py` 做「开窗 + 授权」一键验证。

## 2. 给 Codex 的文件清单

### 2.1 直接实测入口（必给）

| 文件 | 作用 | 常用命令 |
|---|---|---|
| `scripts/power/open_and_auth.py` | 开窗 + 授权一键跑（先 `ziniao_store.open_store`，再调 `run_temu_auth.py --domain both`） | `python scripts/power/open_and_auth.py BEL` |
| `scripts/power/run_temu_auth.py` | 主入口：查窗口/探 CDP 端口 → 授权 → 按 D4 复核 | `python scripts/power/run_temu_auth.py --store BHY --domain both` |
| `scripts/power/run_temu_auth_pipeline.py` | 分阶段排障（port/check/region/confirm/verify），失败可 `--from <阶段>` 续跑 | `python scripts/power/run_temu_auth_pipeline.py --store BEL --stage check` |

`run_temu_auth.py` 常用参数：`--store <店后缀>`、`--domain us|cc|both`（默认 us）、
`--dry-run`（只打印端口不授权）、`--list-stores`、`--port <N>`（排障直连）。
**它自己不开窗**：窗口关着时直接 `HARD STOP rc=42`，不是授权失败；开窗由调用方负责。

### 2.2 最小依赖链（必给，缺一不可）

```
scripts/power/lib/auth_temu_driver.py      # 授权主逻辑（D1-D4 判定、点击、探针）
scripts/power/lib/cdp_transport.py         # target-level CDP 连接；禁止改回 Playwright connect_over_cdp
scripts/power/lib/auth_guard.py            # 业务脚本统一登录态兜底 guard_store()
scripts/power/lib/ziniao_store.py          # 开窗/关窗/端口探测/紫鸟登录态自检
scripts/power/lib/login_state.py           # cookie 指纹与 24h 到期告警
scripts/power/data/ziniao_power_map.json   # 店铺后缀 → 窗口名 / storeId
scripts/lib/preflight.py                   # 跑前自检
scripts/lib/quiet.py                       # 子进程静默
scripts/lib/zport.py                       # 端口探测
scripts/proc_util.py                       # 统一子进程硬超时
```

### 2.3 可选（需要理解保活或旧分支时给）

```
scripts/tasks/temu_auth_keepalive.py       # 每天主动刷新 BHY/BEL 的 seller_temp 票
scripts/tasks/run_temu_auth_keepalive.cmd
scripts/power/auth_watch_deep.py           # 授权状态观测/截屏排障
scripts/bel_goods/flux_auth.py             # 旧独立 CDP 实现（仅供对照，主链不要用）
scripts/power/run_temu_fulfill.py          # 发货总链：端口钉完后调 auth_guard.guard_store(us+cc)
```

### 2.4 判定权威（必给文档）

- `C:\Users\saing\.agents\skills\temu-login-auth\SKILL.md` —— D1-D4 唯一判定表、代码层不变量 C1、真机坑
- `C:\Users\saing\.agents\skills\ziniao-shared\SKILL.md` —— `ziniao-cli doctor` / `zclaw login` 硬约束

## 3. 离线闸门（改动前后各跑一次）

```bash
python -m pytest \
  scripts/tests/test_auth_guard_coverage.py \
  scripts/tests/test_auth_both_domains.py \
  scripts/tests/test_auth_no_auth_page_probe_ok.py \
  scripts/tests/test_hung_page_blocks_auth.py \
  scripts/tests/test_temu_auth_pipeline.py \
  scripts/power/tests/test_auth_domain.py \
  scripts/power/tests/test_auth_guard.py \
  scripts/power/tests/test_auth_stale_shadow.py \
  scripts/power/tests/test_ziniao_login_gate.py \
  scripts/power/tests/test_login_state_fingerprint.py -q
```

`test_auth_guard_coverage.py` 是强制闸门：所有碰店铺窗口的业务入口必须接 `guard_store()`，
且顺序必须是「探测到端口之后、第一个业务步骤之前」；新增脚本必须登记进 `BROWSER_SCRIPTS`。

## 4. 真机实测步骤与验收

1. **前置**：紫鸟客户端在运行且已登录。
   `ziniao-cli doctor` 本地项需通过；明确未登录时只能执行 `ziniao-cli zclaw login`（不是 `ziniao-cli login`）。
2. **开窗**：`python scripts/power/open_and_auth.py <BEL|KinglamanSport|BHY>`（窗口已开则跳过开窗）。
3. **授权**：`python scripts/power/run_temu_auth.py --store <店后缀> --domain both`。
4. **验收**：输出 `OK: 已登录，无需授权` 或 `OK: 进入订单页`，退出码 `0`；按 D4 用 host+path 复核（禁止整串子串包含）。

| 店（后缀） | 紫鸟窗口 | storeId | 需要过的域 |
|---|---|---|---|
| BHY | `TM-BHY-YJF` | 27697436126374 | `us` + `cc` |
| BEL | `TM-BEL-MGL` | 27677489075954 | `us` + `cc` |
| KinglamanSport（业务简称 KLS） | `TM-KinglamanSport` | 27364108847582 | `cc` |

KLS 命令行必须写 `--store KinglamanSport`，写 `KLS` 查不到店。

## 5. 不可破坏的不变量（给 Codex 的红线）

- 连接层只用 `cdp_transport.connect(port)`，禁止 Playwright `connect_over_cdp`（紫鸟窗口 15s 超时）。
- CDP 端口每次开窗/重开都变，必须现取；禁止复用上次端口或把 `9480/9481/9097/7897` 当内核端口。
- 登录态判据 = 真开一页请求业务页看落地（`probe_login_state()`），不是「窗口里有没有 `/mmsos/` 旧页」；观察窗内出现登录页即 `LOST`，需连续观察满 settle 秒始终在商家中心页才算 `OK`。
- 切店弹窗默认只点「不切换/取消」；点「确认切换」会让本窗口原店铺所有标签掉登录。
- 认证页点「中国地区·商家中心」前先等区域卡片渲染（骨架屏阶段元素为 0）；点击优先 JS `el.click()`，授权确认按钮不行时用带 `buttons:1` 的真实鼠标事件，且每种点击都要复核页面确实推进。
- 授权成功前回读目标域 cookie 指纹，确认 `seller_temp` + `mallid` 已落地。
- 只清理自己登记过的页（`registered_targets`），用户的页永不关；内存紧张（`avail_phys_mb() < 800`）时用户的页也不导航修复，只告警。
- `seller_temp` 有效期 = 上次授权 + 24h，到期全体页面一起掉线，属正常硬到期，不是脚本改坏了什么。
