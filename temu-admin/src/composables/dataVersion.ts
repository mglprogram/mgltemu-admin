/**
 * 页面 → 它实际用到的数据文件（供 `useDataVersionCheck` 判断"是不是**我这一页**的数据变了"）。
 *
 * 为什么手写这张表而不是自动推导：
 *   · 自动推导得解析 SFC 里的 import，构建期做很容易漏（动态 import / 条件加载）；
 *   · 这张表也就十几行，漏一个的后果是"该提示的没提示"（比误提示安全）；
 *   · 唯一的风险是新增页面忘了登记 —— 漏登记时该页不弹提醒，不会误弹。
 *
 * 2026-12-04 用户口径：只有真正更新了数据的页面才弹刷新提醒。
 */
export const PAGE_DATA_FILES: Record<string, string[]> = {
  // 首页（数据大屏 /dashboard）
  "/dashboard": ["limited.json", "goods.json", "flux-boost.json", "presale.json", "automation.json", "order-geo.json"],
  // 运营总览（白底控制台）
  "/console": ["goods.json", "limited.json", "automation.json"],

  // TEMU 运营
  "/temu/limited": ["limited.json"],
  "/temu/flux-boost": ["flux-boost.json"],
  "/temu/presale": ["presale.json", "goods.json"],
  "/temu/presale-watch": ["presale-watch.json"],
  "/temu/on-sale": ["goods.json"],
  "/temu/order-geo": ["order-geo.json", "order-geo-products.json"],

  // 产品 - 库存
  "/product/stock-track": [
    "stock-track.json",
    "linxing-stock.json",
    "pw-stock.json",
    "linxing-inbound.json",
    "pw-refs.json",
    "ref-channel.json",
  ],
  "/product/shipment-track": ["shipment-track.json"],
  "/product/stale-stock": ["stale-stock.json"],
  "/product/product-manual": ["product-manual.json"],

  // 自动化任务
  "/automation/timeline": ["automation.json"],
  "/automation/index": ["automation.json"],

  // SHEIN
  "/shein/on-sale": ["shein-sales.json"],
};

/** 去掉 query / hash / 末尾斜杠，统一成 `/product/shipment-track` 这种形态 */
function normalizePath(p: string): string {
  let s = (p || "").split("?")[0].split("#")[0];
  if (s.length > 1 && s.endsWith("/")) s = s.slice(0, -1);
  return s || "/";
}

/**
 * 查某路由用到的数据文件。
 * 支持前缀兜底：`/temu/xxx` 没登记时不会误用别人的列表（返回空 = 不检查）。
 */
export function dataFilesOf(routePath: string): string[] {
  const key = normalizePath(routePath);
  if (PAGE_DATA_FILES[key]) return PAGE_DATA_FILES[key];
  // 动态详情页（如 /detail/123）按父级前缀匹配，最长优先
  const candidates = Object.keys(PAGE_DATA_FILES)
    .filter((k) => key.startsWith(`${k}/`))
    .sort((a, b) => b.length - a.length);
  return candidates.length ? PAGE_DATA_FILES[candidates[0]] : [];
}
