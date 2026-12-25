import type { App } from "vue";
import { createRouter, createWebHashHistory, type RouteRecordRaw } from "vue-router";

/**
 * 布局组件，供各路由复用（懒加载）
 */
export const Layout = () => import("@/layouts/index.vue");

/**
 * 布局外大屏路由：不套后台 Layout，整页铺满视口。
 *
 * ⚠ 2026-10-14 路径调整（用户要求）：**大屏就是首页**，占 `/dashboard`。
 *   原 `/dashboard` 的白底卡片页（views/dashboard）挪到 `/console`。
 *   大屏**必须**是顶层 `/dashboard`（而不是 Layout 下的子路由），
 *   否则会套上后台框架，看不到整屏效果。
 */
export const screenRoutes: RouteRecordRaw[] = [
  {
    path: "/dashboard",
    name: "Dashboard",
    component: () => import("@/views/data-screen/index.vue"),
    meta: { hidden: true, title: "数据大屏" },
  },
  {
    // 旧地址兜底：历史收藏/分享的 /data-screen 仍能打开大屏
    path: "/data-screen",
    name: "DataScreen",
    redirect: "/dashboard",
    meta: { hidden: true, title: "数据大屏" },
  },
];

// 静态路由
export const constantRoutes: RouteRecordRaw[] = [
  {
    path: "/redirect",
    component: Layout,
    meta: { hidden: true },
    children: [
      {
        path: "/redirect/:path(.*)",
        component: () => import("@/views/redirect.vue"),
      },
    ],
  },

  {
    path: "/login",
    component: () => import("@/views/login/index.vue"),
    meta: { hidden: true },
  },

  // 公开表单分享页（匿名访问，守卫白名单，不套管理端 Layout）
  {
    path: "/f/:formKey",
    name: "FormShare",
    component: () => import("@/views/dynamic-form/share.vue"),
    meta: { hidden: true, title: "表单填写" },
  },

  // 大屏演示页（独立成页，不经后台框架）
  ...screenRoutes,

  {
    path: "/",
    name: "/",
    component: Layout,
    // 登录后落地：大屏（/dashboard 是顶级路由，不套 Layout，见 screenRoutes）
    redirect: "/dashboard",
    /**
     * ⚠ 这个分组**必须**有 meta.title：
     *   它下面有 2 个可见子项（运营总览 + 数据大屏），侧边栏会把它渲染成
     *   可折叠的 el-sub-menu（不是叶子项），而标题栏读的就是 meta.title。
     *   没有 title 时那一栏是**空白黑框**，只剩一个折叠箭头（用户 2026-10-14 截图反馈）。
     *
     *   注：图标用 system 而不是 homepage —— homepage 已被子项「运营总览」占用。
     */
    meta: { title: "首页", icon: "system" },
    children: [
      {
        // 白底运营控制台（原 /dashboard，2026-10-14 让位给大屏后挪到这里）
        path: "console",
        component: () => import("@/views/dashboard/index.vue"),
        // 用于 keep-alive 功能，需要与 SFC 中自动推导或显式声明的组件名称一致
        // 参考文档: https://cn.vuejs.org/guide/built-ins/keep-alive.html#include-exclude
        name: "Console",
        meta: {
          title: "运营总览",
          icon: "homepage",
          affix: true,
          keepAlive: true,
        },
      },
      {
        /**
         * 数据大屏（侧边栏入口）——**在当前标签页跳转**，不新开浏览器标签。
         *
         * 实现：这里只放一个"跳板"路由 `/screen`，redirect 到顶级的 /dashboard。
         * 为什么是跳板而不是直接挂 Layout 子路由：
         *   大屏（screenRoutes 的 /dashboard）是**不套 Layout** 的整屏页；
         *   若把它作为 / 的子路由渲染，会被套上侧边栏+标签页，整屏效果就没了。
         *   用 redirect 则先离开 Layout，再落到整屏路由 —— 效果正确。
         *
         * ⚠ 为什么不用外链形态（绝对地址 + <a target="_blank">）：
         *   那样每点一次就**多开一个浏览器标签页**（用户 2026-10-14 反馈）。
         *   站内跳转用普通 router-link 即可，vue-router 会在当前标签内完成跳转。
         *
         * 注：无 component 的记录 vue-router 类型上要求给 redirect。
         */
        path: "screen",
        name: "ScreenEntry",
        redirect: "/dashboard",
        meta: {
          title: "数据大屏",
          icon: "el-icon-Monitor",
        },
      },
      {
        path: "401",
        component: () => import("@/views/error/401.vue"),
        meta: { hidden: true },
      },
      {
        path: "404",
        component: () => import("@/views/error/404.vue"),
        meta: { hidden: true },
      },
      {
        path: "profile",
        name: "Profile",
        component: () => import("@/views/profile/index.vue"),
        meta: { title: "个人中心", icon: "user", hidden: true },
      },
      {
        path: "profile/notice",
        name: "MyNotice",
        component: () => import("@/views/profile/notice/index.vue"),
        meta: { title: "我的通知", icon: "user", hidden: true },
      },
      {
        path: "/detail/:id(\\d+)",
        name: "DemoDetail",
        component: () => import("@/views/demo/route/detail.vue"),
        meta: { title: "详情页缓存", icon: "user", hidden: true, keepAlive: true },
      },
      {
        path: "/route-example/edit/:id(\\d+)",
        name: "RouteExampleEdit",
        component: () => import("@/views/demo/route/navigate/edit.vue"),
        meta: { title: "跳转编辑页", icon: "user", hidden: true },
      },
    ],
  },

  // TEMU 运营模块：顶层套 Layout，与后端动态菜单的路由形态保持一致，
  // 这样日后接了后端菜单也能平滑迁移
  {
    path: "/temu",
    name: "/temu",
    component: Layout,
    redirect: "/temu/limited",
    meta: { title: "TEMU 运营", icon: "el-icon-Shop" },
    children: [
      {
        path: "limited",
        component: () => import("@/views/temu/limited/index.vue"),
        name: "Limited",
        meta: { title: "限流监控", icon: "el-icon-Warning", keepAlive: true },
      },
      {
        path: "flux-boost",
        component: () => import("@/views/temu/flux-boost/index.vue"),
        name: "FluxBoost",
        meta: { title: "流量加速", icon: "el-icon-Promotion", keepAlive: true },
      },
      {
        path: "presale",
        component: () => import("@/views/temu/presale/index.vue"),
        name: "Presale",
        meta: { title: "销量分析", icon: "el-icon-SoldOut", keepAlive: true },
      },
      {
        /**
         * 修改库存 · 预售（用户 2026-11-09 要求新增）。
         *   预售中 / 已过预售（开满 7 天自动进入；满 7 天可重开 ⇒ 可清除）
         *   一级筛选 TEMU / SHEIN，二级店铺 BEL / BHY。
         * 数据：public/data/presale-watch.json
         *   （scripts/goods/build_presale_watch.py ← 台账 data/presale-ledger.json）
         * ⚠ name 与 SFC 的 defineOptions({ name: "TemuPresaleWatch" }) 保持一致，否则 keepAlive 失效。
         */
        path: "presale-watch",
        component: () => import("@/views/temu/presale-watch/index.vue"),
        name: "TemuPresaleWatch",
        meta: { title: "修改库存-预售", icon: "el-icon-Time", keepAlive: true },
      },
      {
        path: "on-sale",
        component: () => import("@/views/temu/goods/index.vue"),
        name: "TemuGoodsOnSale",
        meta: { title: "在售款明细", icon: "el-icon-Goods", keepAlive: true },
      },
      {
        /**
         * 订单分布（美国州/市）——2026-10-14 用户要求新增。
         *
         * 数据源不是 TEMU 后台，而是**帕沃尔海外仓**(powerwarehouse.net)的发货列表：
         *   两店(BEL/BHY) 2026-01-01 起的全部出库单 + 逐单「收件地址」的州/市。
         * 构建产物 public/data/order-geo.json（scripts/pw_orders/run_pw_order_geo.py）。
         *
         * ⚠ name 必须与 SFC 里 defineOptions({ name: "TemuOrderGeo" }) 一致，
         *   否则 keepAlive 匹配不上，切走再回来图表会被销毁重建。
         */
        path: "order-geo",
        component: () => import("@/views/temu/order-geo/index.vue"),
        name: "TemuOrderGeo",
        meta: { title: "订单分布", icon: "el-icon-Location", keepAlive: true },
      },
    ],
  },

  /**
   * 产品-库存（2026-11-02 用户要求：新建**与 TEMU 运营同级**的顶级模块）。
   *
   * 把原先挂在 TEMU 运营下的两个功能整组搬过来：
   *   库存跟踪（原 /temu/stock-track）、头程跟踪（原 /temu/shipment-track）。
   * 用户的说法是「产品-库存大类」—— 侧边栏显示为顶层「产品-库存」，
   * 点开展开两个子项，不再散落在 TEMU 运营里。
   *
   * ⚠ 旧路径 /temu/stock-track、/temu/shipment-track 保留 redirect 兜底：
   *   大屏面板（shipment-track-panel.vue）和用户的历史收藏都写死了旧地址，
   *   直接删会让那些入口点出 404。
   */
  {
    path: "/product",
    name: "/product",
    component: Layout,
    redirect: "/product/stock-track",
    meta: { title: "产品-库存", icon: "el-icon-Box" },
    children: [
      {
        /**
         * 库存跟踪（原「九部库存跟踪」）。
         *
         * 每天 17:30 抓九部 + 十部两个库存看板，跟踪 6 个款号**每个尺码**的库存：
         *   204203 / 204207 / 204004 / 103903 / 103902 / 103901
         * 九部 = TTSA-9 库存管理看板；十部 = warehouse-probe 帕沃尔+恒信看板。
         * 构建产物 public/data/stock-track.json（scripts/goods/fetch_stock_track.py）。
         *
         * ⚠ name 必须与 SFC 里 defineOptions({ name: "TemuStockTrack" }) 一致，
         *   否则 keepAlive 匹配不上。
         */
        path: "stock-track",
        component: () => import("@/views/temu/stock-track/index.vue"),
        name: "TemuStockTrack",
        meta: { title: "库存跟踪", icon: "el-icon-Box", keepAlive: true },
      },
      {
        /**
         * 头程跟踪。
         *
         * 三合一：货件追踪表（博盈通豪，每个 sheet 一个月）× 恒信轨迹 × 领星 OMS 入库明细。
         * 用户明确「优先查到港日期有值的，没到港的单你也要去跟踪」—— 所以全量 242 票都
         * 逐票取了恒信最新节点，页面默认停在「已到港」视图。
         * 构建产物 public/data/shipment-track.json（scripts/goods/fetch_shipment_track.py）。
         *
         * ⚠ name 必须与 SFC 里 defineOptions({ name: "TemuShipmentTrack" }) 一致，
         *   否则 keepAlive 匹配不上。
         */
        path: "shipment-track",
        component: () => import("@/views/temu/shipment-track/index.vue"),
        name: "TemuShipmentTrack",
        meta: { title: "头程跟踪", icon: "el-icon-Ship", keepAlive: true },
      },
      {
        /**
         * 滞销库存（2026-11-02 用户要求：放在「产品-库存」下级，命名「滞销库存」）。
         *
         * 盯 TEMU Bottom 那 26 款的滞销情况：
         *   · 库存 = 领星加州3仓 + 帕沃尔 Kansas
         *   · 销量 = 领星出库单近 5 天（**实测**，不外推）
         *   · 有动销 = 5天销量 > 0；无动销按库存降序排最前
         *   · 希音 5 款抓不到数据，单列「未匹配」，不算滞销
         *
         * 构建产物 public/data/stale-stock.json
         * （scripts/goods/build_stale_stock_data.py 从飞书读表导出）。
         *
         * ⚠ name 必须与 SFC 里 defineOptions({ name: "TemuStaleStock" }) 一致，
         *   否则 keepAlive 匹配不上。
         */
        path: "stale-stock",
        component: () => import("@/views/product/stale-stock/index.vue"),
        name: "TemuStaleStock",
        meta: { title: "滞销库存", icon: "el-icon-Warning", keepAlive: true },
      },
      {
        /**
         * 产品手册（2026-11-06 用户要求：在「产品-库存」下级加「产品手册」）。
         *
         * 内容 = D:\together\产品手册.xlsx：款号 / 中文名称 / 报关编码 / 做货工厂 /
         * 实物图 / 尺码表 / 重量表 / 洗水唛，外加款号命名规则。
         * 出厂价**不进面板**（生成脚本默认不导出）。
         *
         * 构建产物：public/data/product-manual.json + public/manual-img/*.webp
         * （scripts/goods/build_product_manual.py，源表改了要重跑）。
         *
         * ⚠ name 必须与 SFC 里 defineOptions({ name: "TemuProductManual" }) 一致，
         *   否则 keepAlive 匹配不上。
         */
        path: "product-manual",
        component: () => import("@/views/product/product-manual/index.vue"),
        name: "TemuProductManual",
        meta: { title: "产品手册", icon: "el-icon-Notebook", keepAlive: true },
      },
    ],
  },

  /**
   * 旧地址兜底（搬到「产品-库存」之后）。
   *
   * 为什么单独放一条而不是留在 /temu 的 children 里：
   *   留在 children 会让那两个旧地址**继续出现在 TEMU 运营的菜单树**上
   *   （LayoutSidebarItem 只按 meta.hidden 过滤），用户就还会看到重复入口。
   *   用 meta.hidden 藏在 /temu 下、redirect 到新地址，菜单不显示但链接不 404。
   */
  {
    path: "/temu/stock-track",
    name: "TemuStockTrackLegacy",
    redirect: "/product/stock-track",
    meta: { hidden: true },
  },
  {
    path: "/temu/shipment-track",
    name: "TemuShipmentTrackLegacy",
    redirect: "/product/shipment-track",
    meta: { hidden: true },
  },

  /**
   * SHEIN 运营（2026-11-25 用户要求：侧边栏加一个与「TEMU 运营」「产品-库存」同级的 SHEIN 栏目）。
   *
   * 落地 = 在售款明细（BS / BD / BAN / BE）。
   * 视图复用 views/temu/goods/shein-goods.vue —— 与「在售款明细」页的 SHEIN 页签同一份逻辑，
   * 口径（近7天/近30天/昨日 取自 query-sku-sales，线上可用取自 stock-query）不会各写一套。
   * 构建产物 public/data/shein-goods.json（scripts/goods/fetch_shein_sales.py）。
   *
   * ⚠ redirect 直接指向**唯一子项**：用户点栏目标题时就落在在售款明细，而不是一个空壳路由。
   */
  {
    path: "/shein",
    name: "/shein",
    component: Layout,
    redirect: "/shein/on-sale",
    meta: { title: "SHEIN 运营", icon: "el-icon-ShoppingBag" },
    children: [
      {
        path: "on-sale",
        component: () => import("@/views/shein/on-sale/index.vue"),
        name: "SheinOnSale",
        meta: { title: "在售款明细", icon: "el-icon-Goods", keepAlive: true },
      },
      {
        /**
         * SHEIN前端价推倒器（2026-11-25 用户要求）。
         *
         * 源自 WorkBuddy 分享的「希音最优前端价倒推器.html」，公式口径逐行搬运：
         *   F = k·S + A；降幅基准=供货价 ⇒ S* = A÷(1−d)；基准=前端价 ⇒ S* = d·A÷(k(1−d))。
         * 纯前端计算，无数据文件、无接口。
         *
         * ⚠ name 必须与 SFC 里 defineOptions({ name: "SheinPriceReverse" }) 一致。
         */
        path: "price-reverse",
        component: () => import("@/views/shein/price-reverse/index.vue"),
        name: "SheinPriceReverse",
        meta: { title: "SHEIN前端价推倒器", icon: "el-icon-Coin", keepAlive: true },
      },
      {
        /**
         * 件均反推申报价计算器（2026-12-25 用户要求）。
         *
         * 口径来自附件《件均反推申报价计算器_简洁联动版_优化包》Excel「输入总表」看板：
         *   方案A：降申报价 → 前端价（沿用原表线性系数，仅名义参考）
         *   方案B：申报价保持原值 → 降 SHEIN 回报率 → 新 SHEIN 供货价 → 对应前端价
         * 纯前端响应式计算，无接口依赖；引擎与校验在 views/shein/price-calculator/calculator.ts。
         *
         * ⚠ name 必须与 SFC 里 defineOptions({ name: "SheinPriceCalculator" }) 一致。
         */
        path: "price-calculator",
        component: () => import("@/views/shein/price-calculator/index.vue"),
        name: "SheinPriceCalculator",
        meta: { title: "件均反推申报价计算器", icon: "el-icon-Coin", keepAlive: true },
      },
    ],
  },

  // 自动化任务：全部定时任务的统一视图（Windows 计划任务 + WorkBuddy + DSH）
  {
    path: "/automation",
    name: "Automation",
    component: Layout,
    redirect: "/automation/timeline",
    meta: { title: "自动化任务", icon: "el-icon-AlarmClock" },
    children: [
      {
        path: "timeline",
        component: () => import("@/views/automation/timeline.vue"),
        name: "AutomationTimeline",
        meta: { title: "时间轴", icon: "el-icon-Time", keepAlive: true },
      },
      {
        path: "index",
        component: () => import("@/views/automation/index.vue"),
        name: "AutomationIndex",
        meta: { title: "任务列表", icon: "el-icon-List", keepAlive: true },
      },
    ],
  },
];

/**
 * 创建路由
 */
const router = createRouter({
  history: createWebHashHistory(),
  routes: constantRoutes,
  // 刷新时，滚动条位置还原
  scrollBehavior: () => ({ left: 0, top: 0 }),
});

/**
 * 全局注册 router
 */
export function setupRouter(app: App<Element>) {
  app.use(router);
}

export default router;
