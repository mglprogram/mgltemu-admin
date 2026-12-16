/**
 * 头程跟踪（以**领星入库单号**为主键的全程跟踪 + 到港→上架预测）
 *
 * 2026-11-02 改版（用户要求）：
 *   「其他单号改成入库单号，因为可以通过领星查，所以直接从领星每天抓取入库单号跟踪数据更全」
 *   「根据到港日期和签收日期帮我预测到港之后，平均几天能签收送仓上架」
 *
 * 数据来自 public/data/shipment-track.json，由 scripts/goods/fetch_shipment_track.py 生成：
 *   ① 领星 OMS 入库单（inboundOrder）—— **主表**，两个账号（LM739 美西 / 14450 加州3仓）
 *   ② 恒信轨迹 —— 只用来拿【到港】节点与最新节点（仅覆盖 LM739）
 *   ③ 历史货件追踪表 —— 只取「到港日期/签收日期」做标定样本
 */

/** 恒信轨迹里的一条节点 */
export interface ShipmentTrace {
  time: string;
  info: string;
}

export interface ShipmentLogistics {
  /** 恒信是否查到这票（帕沃尔那批恒信不覆盖，恒为 false，属正常） */
  ok: boolean;
  status: string;
  /** 已下单 / 已提柜 / 转运中 / 已签收 … */
  statusText: string;
  shipmentId: string;
  parcels: number | null;
  /** 最新节点（traces[0]） */
  latest: ShipmentTrace;
  /** 最新节点本身是延迟/异常/转船/查验 */
  currentAbnormal: boolean;
  traceCount: number;
  /** 全部轨迹，时间倒序 */
  traces: ShipmentTrace[];
  /**
   * 轨迹由谁提供：
   *   "恒信"（LM739）/ "乐航"（帕沃尔那批的头程货代，免登录 tracking/app）/
   *   "帕沃尔"（乐航没查到时的兜底，只有下单/审核/入库三条）
   */
  traceSource?: string;
}

/** 入库单里的一个 SKU */
export interface ShipmentSku {
  sku: string;
  /** 完整产品名，如 BS2-203802-4SetB-L */
  productName: string;
  /** 款号+套系（产品名去掉尺码） */
  style: string;
  /** 尺码：S / M / L / XL / XXL … */
  size: string;
  qty: number;
  /** OMS 已收货数量 */
  receivedQty: number;
}

/** 一张入库单（= 一票货） */
export interface ShipmentRow {
  /** 主键：LM739 是领星入库单号 IB106…；14450 是帕沃尔参考单号 14450… */
  inboundNo: string;
  /** 数据来自哪个账号：LM739 / 14450 */
  account: string;
  /**
   * 这一行从哪来：
   *   "领星OMS"（LM739）/ "帕沃尔头程"（14450，领星已停用）
   */
  source?: string;
  /** 帕沃尔的内部出库单 id（只有帕沃尔那批有，用于跳详情） */
  pwOrderId?: string;
  /**
   * 帕沃尔的上架进度（用户 2026-11-05 定的口径）：
   *   **已入箱数 == 总箱数 ⇒ 已上架**；== 0 ⇒ 未上架；中间 ⇒ 部分入库。
   * 帕沃尔的「状态」文字会滞后（已入几箱了还写「海外仓待入库」），
   * 所以上架判定以箱数为准，这两个字段也一并透出给页面显示。
   */
  pwShelfState?: "已上架" | "部分入库" | "未上架" | "已取消";
  /** 帕沃尔总箱数（只有帕沃尔那批有） */
  boxes?: number;
  /** 帕沃尔已入箱数 */
  inBoxes?: number;

  whCode: string;
  whName: string;
  /** 渠道原值：以星 / 盐田 / 美森 / ""（空=未知） */
  channel: string;
  /** 渠道展示名：以星 ZIMKP / 盐田 TRK / 美森 MLLKP / 未知 */
  channelText: string;
  remark: string;

  /** OMS 状态码 0~7 */
  status?: number;
  /** 草稿 / 待入库 / 收货中 / 已收货 / 已上架 / 已取消 / 待审核 / 驳回 */
  statusText: string;
  createTime: string;
  /** OMS 预计到货日 */
  expectedDate: string;
  receivedTime: string;
  /** 上架时间（OMS shelfEndTime） */
  shelfTime: string;
  canceledTime: string;

  /**
   * 到港日期。来源优先级：货代轨迹里的**真的到港**节点（恒信 `【到港】` /
   * 乐航 `已到港`）→ 轨迹里的**预计到港**（`预计11/29到港`，标注 forecast）
   * → 历史追踪表的到港日期。
   */
  arriveDate: string;
  /** 到港日期来源：hengxe / lehang 与它们的 -forecast / excel / "" */
  arriveSource:
    | "hengxe"
    | "hengxe-forecast"
    | "lehang"
    | "lehang-forecast"
    | "excel"
    | "";

  /**
   * 预报到港被「更新的查验节点」作废（2026-11-19 用户口径）。
   *
   * 货代先给了「预计11/03到港」，之后又出现「海关出口例行查验」——
   * 这条预报就不准了（船期会被打乱）。此时后端的 `arriveDate` 是空，
   * 页面显示「查验后待更新」并等货代给出新的开船/到港时间，
   * 既不拿旧预报算等待天数，也不拿它推预测上架日。
   */
  arriveVoided?: boolean;

  /**
   * 实际查件单号（2026-12-16）：默认等于 inboundNo；
   * 若 OMS remark 标注「箱唛贴的是 IBxxxx（原单被误取消）」，则为那个别名。
   * 查最新轨迹的外链用这个号。
   */
  trackNo?: string;

  skus: ShipmentSku[];
  skuCount: number;
  totalQty: number;
  receivedQty: number;

  logistics: ShipmentLogistics;

  /**
   * 这一票的**货代查件页直链**（恒信 API 查不到时给用户点）。
   * LM739 → hengxe.nextsls.com/tracking/app?numbers=<入库单号>
   * 14450 → tracking.nextsls.com/trace?app=62a9924e…&numbers=<入库单号>
   */
  trackUrl: string;

  /** 该渠道「到港→上架」中位天数（预测用的基数） */
  leadDays: number;
  /** 预测上架日 */
  predictedShelf: string;
  /** 预测基准：到港日 / OMS预计到货 */
  predictedBasis: string;
  /** 到港至今等了几天 */
  waitDays: number | null;
  /** 超过预测上架日几天（>0 = 超期；0 = 没超） */
  overdueDays: number;

  /** 需要关注的原因（空 = 正常） */
  issues: string[];
}

export interface LeadStat {
  n: number;
  mean: number | null;
  median: number;
  p80: number | null;
  min: number | null;
  max: number | null;
}

export interface LeadTime {
  overall: LeadStat;
  /** 按渠道（以星 / 盐田 / 美森 / "" 未知） */
  channels: Record<string, LeadStat>;
  /** 未知渠道用的兜底中位数 */
  fallback: number;
  note: string;
}

export interface ShipmentSummary {
  total: number;
  /** 待入库 + 收货中 */
  waiting: number;
  onShelf: number;
  receiving: number;
  received: number;
  canceled: number;
  /** 有到港日期 */
  arrived: number;
  notArrived: number;
  /** 已到港但还没上架（最该催的） */
  arrivedWaiting: number;
  /** 已到港且超过预测上架日 */
  overdue: number;
  abnormal: number;
  /** 恒信查不到（帕沃尔那批恒为 0，已排除） */
  noTrace: number;
  issues: number;
  totalQty: number;
  waitingQty: number;
  byStatus: Record<string, number>;
  byChannel: Record<string, number>;
}

export interface ShipmentSource {
  primary: string;
  accounts: string[];
  tracking: string;
  calibration: string;
}

export interface ShipmentTrackData {
  generatedAt: string;
  source: ShipmentSource;
  leadTime: LeadTime;
  summary: ShipmentSummary;
  rows: ShipmentRow[];
  /**
   * 帕沃尔（14450）的「到港 → 送仓」实测样本统计（2026-11-18 用户改口径后由
   * fetch_shipment_track.py 写入）：只统计**未被查验**的票，
   * 页面「大概送仓」= 到港日 + 该渠道中位天数。
   */
  pwLead?: {
    overall: LeadStat;
    channels: Record<string, LeadStat>;
    minN?: number;
    note?: string;
  };
}
