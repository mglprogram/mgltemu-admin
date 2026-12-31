# 头程跟踪（shipment-track）维护基线 · 2026-12-23 Codex 优化版

> 权威来源：`C:\Users\saing\Documents\Codex\2026-12-23\new-chat\outputs\DSH-头程跟踪变更说明.md`
> **后续维护以 D:\AI-workplace\TEMU 本地当前版本为准，禁止用旧压缩包覆盖。**

## 版本指纹（改主脚本前先核对）

- `scripts\goods\fetch_shipment_track.py` SHA-256：
  `FAD099A09A43FC1F0281AC81B9D2CE099464342E83FD754C1EA74298E62A6AD9`
- 原版备份：`scripts\goods\fetch_shipment_track.py.pre-20261223-155652.bak`
- 新增测试：`scripts\tests\test_shipment_publish.py`（14 项）
- 离线回归：61 项全通过（命令见变更说明）

## 关键约束（Codex 版新增，别覆盖）

1. **LM739 是 OMS 主表**。分页按唯一单号计数；详情每批 ≤50，逐批核对数量和单号集合。缺页、重复页无进展、详情不齐或缺少主账号 → 停止发布（rc=2）。跨账号同号优先 LM739。全量运行时 14450 的 OMS 数据只用于标定，读失败跳过该账号样本；正式货件仍从帕沃尔取。
2. **恒信按箱唛别名去重请求**，结果映射回各自 OMS 单号。全部请求未返回 JSON 对象 → 停止发布（rc=3）。正常响应但查无轨迹、部分失败或乐航异常仍可能发布。
3. **帕沃尔抛错或清理前没有有效货件 → 停止发布（rc=7）**。若业务实际清空需人工核实。清理后行数骤降仍由 `snapshot_guard` 告警，不强制阻断。
4. **预览模式**：带 `--account`、非零 `--limit` 或 `--no-track` 时，主结果仅写 `out\shipment-track\preview.json`，不触发正式快照告警；预览仍可能调外部接口并更新辅助缓存。`--print` 单独运行仍会正式发布。
5. **正式构建只序列化一次**，依次原子替换 `out\shipment-track\last.json` 和 `temu-admin\public\data\shipment-track.json`。两份文件不构成联合事务；第二步失败时网页仍保留旧版，排查以网页文件 `generatedAt` 为准。
6. **退出码**：0 成功 / 2 OMS 不完整或失败 / 3 恒信全部无 JSON 对象 / 4 写盘失败 / 7 帕沃尔失败或清理前为空。**5 和 6 仍保留给全局锁跳过**，绝不能占用。CMD 末尾关于 2、3 的旧注释已过时，未改外部面板映射。
7. 入口 `scripts\tasks\run_temu_shipment_track.cmd` 第 79 行调用主脚本；任务配置、前端、凭证、ETA 公式、查验规则、已发布数据均未改。

## 保留的用户定稿口径（未改）

- 显示名「头程跟踪」，路由/文件名保持 shipment-track
- 恒信 LM739：按渠道 = 美森周一~周三到当周周六、周四~周日到下周六；以星到港+13天；盐田到港+14天
- 乐航/帕沃尔 14450：只看周几到港、与渠道无关 = 周一到下周二、周二到下周五、其余到下周六
- 美国海关（国外）查验：正常上架日 +14 天；出口/国内查验不算（船期已含）
- 到港预报被更新查验作废 → 清空到港日；到港后又重新装柜/开船 → 旧到港作废按新 ETA
- 帕沃尔上架判据：已入箱数 == 总箱数；保留在途+近3天已上架，删已取消
- 箱唛别名：remark 里「箱唛贴的是 IB…」用别名查轨迹
- `snapshot_guard.py` 写盘前对比新旧快照（账号整批消失 / 行数骤降）推飞书群+手机

## 帕沃尔账号：只认博盈通豪2（14450）· 2026-12-31 用户口径

- 用户原话：「货件跟踪：非豪2账号的单，直接切号：账号：博盈通豪2 密码：…」
- 凭证只存本机 `scripts/pw_orders/pw_account.local.json` 的 `accounts["14450"]`（不入库）；
  顶层 `user` 仍是博盈通豪4（借货发货用），**不要改顶层**。
- `pw_session.resolve_account(force_14450=True)` 始终返回豪2凭证；
  `PW.login()` 登录后再读 `user.php` 核对账号名：不是博盈通豪2 → 登出清 cookie →
  用豪2凭证重登一次；仍不对就抛 `PWError`，绝不拿错账号的单。
  （cookie.txt 兜底若是别的账号也会被这一步拦住并切号重登）

## 回退

先确认无任务在跑、核对主脚本哈希、保留当前版本，再把 `.bak` 复制回主脚本路径。新增测试不参与定时运行；回退代码不会还原历史快照。

## 验证命令

```powershell
Set-Location D:\AI-workplace\TEMU
python -B -m pytest -p no:cacheprovider -q scripts/tests/test_headmile_eta.py scripts/tests/test_arrive_forecast_voided.py scripts/tests/test_snapshot_guard.py scripts/tests/test_pw_fetch_no_silent_drop.py scripts/tests/test_pw_inbound_zero_guard.py scripts/tests/test_shipment_track_rc_code.py scripts/tests/test_track_no_alias.py scripts/tests/test_shipment_publish.py
```
