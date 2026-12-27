# 件均反推申报价计算器 · 产品模板云存储 API

Cloudflare Worker + KV，给「件均反推申报价计算器」提供多人/多设备共享的产品模板存储。

## 组成

- Worker：`src/index.js`
- 配置：`wrangler.jsonc`（已绑定 KV `TEMPLATES` → 命名空间 `43352fe5c957418a80f55a05a6d146f2`）
- 地址：`https://shein-price-template-api.miaoguangliang414.workers.dev`
- 自检：`node --test cloudflare/price-template-api/src/index.test.js`（内存 KV，无需联网）

## 认证与前端配置

Worker 的 `API_TOKEN` 是 Cloudflare Secret，不在仓库里。前端：

- `.env.production` / `.env.development`（入库）：只有 `VITE_TEMPLATE_API_URL`。
- `.env.production.local` / `.env.development.local`（`.gitignore` 忽略，**不入库**）：
  `VITE_TEMPLATE_API_TOKEN=<与 Worker API_TOKEN 相同的值>`。

本机这两个 `.local` 文件已配置。换机器构建时需向维护者索取令牌并写入 `.env.production.local`。

## 接口

除 `/health` 外都需要 `Authorization: Bearer <API_TOKEN>`（或 `X-API-Key`）。

```text
GET    /health
GET    /templates
POST   /templates            { name, values }
PUT    /templates/:id        { values, expectedRevision }
DELETE /templates/:id
```

- 模板值均为字符串，key 形如 `originalDeclaredPrice`、`benchmarkFrontPrice`。
- PUT 带 `expectedRevision` 做乐观并发检查；版本被其他设备更新过会返回 `409 revision_conflict` 及最新模板。
- 同名模板（去首尾空格、大小写不敏感）返回 `409 duplicate_name`，不会覆盖旧模板。

## 重新部署

```powershell
$cfg = "D:\AI-workplace\TEMU\temu-admin\cloudflare\price-template-api\wrangler.jsonc"
# 用项目现有脚本的 wrangler 封装（自动取用户环境里的 Cloudflare token / 路由）：
python -c "import sys; sys.path.insert(0,r'D:\AI-workplace\TEMU\scripts\bel_goods'); import publish_admin as p; r=p.wrangler(['deploy','--config',r'$cfg'],timeout=300); print(r.stdout); raise SystemExit(r.returncode)"
```

设置/轮换 Secret：把 `{"API_TOKEN":"<新值>"}` 写入临时 JSON，然后
`wrangler secret bulk <文件> --config <上面的 wrangler.jsonc>`，并同步更新两个 `.local` 前端口令文件后重新构建前端。
