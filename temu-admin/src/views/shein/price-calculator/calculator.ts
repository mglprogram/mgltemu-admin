/**
 * 件均反推申报价计算器 · 纯计算引擎
 *
 * 口径来自参考 Excel《件均反推申报价计算器_简洁联动版》的「输入总表」右侧看板：
 *
 *   M = (K×L + P) ÷ H                         成本基数（USD）
 *   Q = Z − 固定扣减                            固定部分（USD）
 *   S(I) = M×I + Q                           SHEIN 供货价（USD），I 为小数回报率
 *   SHEIN到手(RMB) = (K×L + P)×I
 *
 *   方案A（降申报价）：回报率与供货价不动；按原 前端÷申报 的线性系数反推。
 *     建议申报价 = ROUNDDOWN(原申报价×目标前端价÷原前端价, 2)
 *     预计前端价 = 建议申报价×原前端价÷原申报价
 *   方案B（保持申报价、降回报率）：
 *     新供货价 = M×目标回报率 + Q
 *     对应前端价 = 原前端价×新供货价÷原供货价（同比例假设）
 *
 * 注意：方案A的固定系数、方案B的“供货价→前端价同比例”均为参考工作簿里的估算假设，
 * 不是平台承诺；参考样本中 20.16→19.06 与 18.40→16.02 的系数已不相同。
 * 页面必须把这两条口径提示展示给使用者。
 */

export type NumericInputKey =
  | "originalDeclaredPrice"
  | "originalFrontPrice"
  | "targetFrontPrice"
  | "benchmarkQuantity"
  | "benchmarkFrontPrice"
  | "originalRoiPercent"
  | "targetRoiPercent"
  | "unitCostRmb"
  | "quantity"
  | "firstLegCostRmb"
  | "exchangeRate"
  | "sheinFixedCostUsd"
  | "fixedDeductionUsd"
  | "minAcceptableRoiPercent";

export type NumericInput = number | null | undefined;

export interface CalculatorInput {
  originalDeclaredPrice: NumericInput;
  originalFrontPrice: NumericInput;
  /** 可选的目标前端价人工覆盖值；留空/不传时按竞品件均×本品件数自动折算。 */
  targetFrontPrice: NumericInput;
  /** 对标（竞品）件数。 */
  benchmarkQuantity: NumericInput;
  /** 对标（竞品）前端价（USD）。 */
  benchmarkFrontPrice: NumericInput;
  originalRoiPercent: NumericInput;
  targetRoiPercent: NumericInput;
  unitCostRmb: NumericInput;
  quantity: NumericInput;
  firstLegCostRmb: NumericInput;
  exchangeRate: NumericInput;
  sheinFixedCostUsd: NumericInput;
  fixedDeductionUsd: NumericInput;
  /** 最低可接受回报率（百分数，如 30 表示 30%；0＝不设底线）。 */
  minAcceptableRoiPercent: NumericInput;
}

export interface ValidationIssue {
  level: "error" | "warning";
  code: string;
  message: string;
  field?: NumericInputKey;
  /** true 表示缺少它就无法计算；false 表示能算出数值但违反业务口径，需要显著提示。 */
  blocking: boolean;
}

export interface StrategyMetrics {
  /** 策略下的申报价：A 为建议调价，B 必须等于原申报价。 */
  finalDeclaredPrice: number;
  originalRoiPercent: number;
  targetRoiPercent: number;
  originalSheinSupplyPrice: number;
  newSheinSupplyPrice: number;
  declaredPriceDrop: number;
  declaredPriceDropRate: number;
  supplyPriceDrop: number;
  supplyPriceDropRate: number;
  finalFrontPrice: number;
  frontPriceDrop: number;
  frontPriceDropRate: number;
  sheinTakeHomeRmb: number;
  meetsTargetFront: boolean;
  meetsProfitFloor: boolean;
}

export interface CalculatorResult {
  /** 本次实际使用的目标前端价（人工覆盖值，或竞品件均×本品件数）。 */
  targetFrontPrice: number;
  benchmarkPerPiecePrice: number;
  targetFrontSource: "auto_per_piece" | "manual_override";
  original: {
    declaredPrice: number;
    frontPrice: number;
    roiPercent: number;
    sheinSupplyPrice: number;
    sheinTakeHomeRmb: number;
  };
  costBaseUsd: number;
  fixedPartUsd: number;
  targetTakeHomeRmb: number;
  /** 最低可接受回报率（百分数值）。 */
  minAcceptableRoiPercent: number;
  /** 由最低回报率自动换算出的最低SHEIN到手金额（RMB）：（K×L+P）×最低回报率。 */
  profitFloorRmb: number;
  /** 达到目标前端价（按同比例假设）所需 SHEIN 供货价。 */
  requiredSupplyPrice: number;
  /** 达到目标前端价允许的最高回报率（小数，页面展示为百分比）。 */
  requiredRoi: number;
  requiredRoiFeasible: "可行" | "不可行：需负回报率" | "不可行：超过100%";
  strategyA: StrategyMetrics;
  strategyB: StrategyMetrics;
  difference: {
    /** A 最终前端价 − B 最终前端价；正数表示 B 更低。 */
    finalFrontAminusB: number;
    finalFrontDiffRateVsA: number;
    /** A 建议申报价 − B 申报价；负数表示 A 更低。 */
    declaredAminusB: number;
    /** A 供货价 − B 供货价；正数表示 B 更低。 */
    supplyAminusB: number;
    supplyDiffRateVsA: number;
    roiAPercentMinusBPercentPoints: number;
  };
  targetFrontMet: boolean;
  profitFloorMet: boolean;
  summary: string;
}

export interface CalculationOutcome {
  result: CalculatorResult | null;
  issues: ValidationIssue[];
  /** 无 error 级问题（包含不阻断计算但违反业务口径的倒挂/利润底线）。 */
  valid: boolean;
}

/** 参考包 calculator_inputs.json 中的业务样例。 */
export const REFERENCE_INPUT: CalculatorInput = {
  originalDeclaredPrice: 20.16,
  originalFrontPrice: 19.06,
  targetFrontPrice: null,
  benchmarkQuantity: 4,
  benchmarkFrontPrice: 17.48,
  originalRoiPercent: 40,
  targetRoiPercent: 24,
  unitCostRmb: 10,
  quantity: 4,
  firstLegCostRmb: 11.99,
  exchangeRate: 6.6,
  sheinFixedCostUsd: 14.38,
  fixedDeductionUsd: 2.99,
  minAcceptableRoiPercent: 0,
};

const EPS = 1e-9;

/** 与 Excel ROUNDDOWN(x,2) 一致：正数向零取两位。 */
export function roundDown2(value: number): number {
  return Math.floor((value + EPS) * 100) / 100;
}

function isBlank(value: NumericInput): boolean {
  return value === null || value === undefined;
}

function isFiniteNumber(value: NumericInput): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

const FIELD_RULES: Array<{
  key: NumericInputKey;
  label: string;
  positive?: boolean;
  nonNegative?: boolean;
}> = [
  { key: "originalDeclaredPrice", label: "原申报价", positive: true },
  { key: "originalFrontPrice", label: "原前端价", positive: true },
  { key: "benchmarkQuantity", label: "对标件数（竞品）", positive: true },
  { key: "benchmarkFrontPrice", label: "对标前端价（竞品）", positive: true },
  { key: "originalRoiPercent", label: "原回报率", positive: true },
  { key: "targetRoiPercent", label: "目标回报率", positive: true },
  { key: "unitCostRmb", label: "单件成本 K", positive: true },
  { key: "quantity", label: "件数 L", positive: true },
  { key: "firstLegCostRmb", label: "头程费用 P", positive: true },
  { key: "exchangeRate", label: "汇率 H", positive: true },
  { key: "sheinFixedCostUsd", label: "SHEIN 固定成本 Z", positive: true },
  // 固定扣减允许为 0：SHEIN 供货价低于 $29.99 时平台有 $2.99 运费补贴，公式末尾不再扣 2.99。
  { key: "fixedDeductionUsd", label: "固定扣减", nonNegative: true },
  { key: "minAcceptableRoiPercent", label: "最低可接受回报率", nonNegative: true },
];

function validate(input: CalculatorInput): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  const seenEmpty = new Set<string>();

  for (const rule of FIELD_RULES) {
    const raw = input[rule.key];
    if (isBlank(raw)) {
      seenEmpty.add(rule.key);
      issues.push({
        level: "error",
        code: `empty_${rule.key}`,
        field: rule.key,
        blocking: true,
        message: `${rule.label}不能为空。`,
      });
      continue;
    }
    if (!isFiniteNumber(raw)) {
      issues.push({
        level: "error",
        code: `invalid_${rule.key}`,
        field: rule.key,
        blocking: true,
        message: `${rule.label}必须是有效数字。`,
      });
      continue;
    }
    if (rule.key === "exchangeRate" && raw === 0) {
      issues.push({
        level: "error",
        code: "zero_exchangeRate",
        field: rule.key,
        blocking: true,
        message: "汇率 H 不能为 0，否则成本基数无法计算（除零）。",
      });
      continue;
    }
    if (raw < 0) {
      issues.push({
        level: "error",
        code: `negative_${rule.key}`,
        field: rule.key,
        blocking: true,
        message: `${rule.label}不能为负数。`,
      });
      continue;
    }
    if (rule.positive && raw === 0) {
      issues.push({
        level: "error",
        code: `zero_${rule.key}`,
        field: rule.key,
        blocking: true,
        message: `${rule.label}必须大于 0。`,
      });
      continue;
    }
  }

  // 本品件数与对标件数都必须为正整数。
  for (const key of ["quantity", "benchmarkQuantity"] as const) {
    const value = input[key];
    if (isFiniteNumber(value) && value > 0 && !Number.isInteger(value) && !seenEmpty.has(key)) {
      issues.push({
        level: "error",
        code: `${key}_not_integer`,
        field: key,
        blocking: true,
        message:
          key === "quantity" ? "本品件数 L 必须为正整数。" : "对标件数（竞品）必须为正整数。",
      });
    }
  }

  // 目标前端价是可选的人工覆盖项；留空走件均自动折算，非空则必须大于0。
  const manualTarget = input.targetFrontPrice;
  if (!isBlank(manualTarget)) {
    if (!isFiniteNumber(manualTarget)) {
      issues.push({
        level: "error",
        code: "invalid_targetFrontPrice",
        field: "targetFrontPrice",
        blocking: true,
        message: "目标前端价（人工覆盖）必须是有效数字。",
      });
    } else if (manualTarget <= 0) {
      issues.push({
        level: "error",
        code: "nonpositive_targetFrontPrice",
        field: "targetFrontPrice",
        blocking: true,
        message: "目标前端价（人工覆盖）必须大于 0。",
      });
    }
  }

  // 回报率单独校验：明确区分超过100%与负数。
  for (const key of [
    "originalRoiPercent",
    "targetRoiPercent",
    "minAcceptableRoiPercent",
  ] as const) {
    const v = input[key];
    if (!isFiniteNumber(v) || seenEmpty.has(key)) continue;
    const label =
      key === "originalRoiPercent"
        ? "原回报率"
        : key === "targetRoiPercent"
          ? "目标回报率"
          : "最低可接受回报率";
    if (v > 100) {
      issues.push({
        level: "error",
        code: `roi_over_100_${key}`,
        field: key,
        blocking: true,
        message: `${label}不能超过 100%（当前填 ${v}%）。`,
      });
    }
  }

  return issues;
}

export function calculate(input: CalculatorInput): CalculationOutcome {
  const issues = validate(input);
  const blocking = issues.filter((i) => i.blocking);

  // 先做退路：只要还有阻断性校验问题，不出数值，避免 NaN/Infinity 污染界面。
  const required: NumericInputKey[] = [
    "originalDeclaredPrice",
    "originalFrontPrice",
    "benchmarkQuantity",
    "benchmarkFrontPrice",
    "originalRoiPercent",
    "targetRoiPercent",
    "unitCostRmb",
    "quantity",
    "firstLegCostRmb",
    "exchangeRate",
    "sheinFixedCostUsd",
    "fixedDeductionUsd",
    "minAcceptableRoiPercent",
  ];
  if (blocking.length || required.some((key) => !isFiniteNumber(input[key]))) {
    return { result: null, issues, valid: false };
  }

  const p0 = input.originalDeclaredPrice as number;
  const f0 = input.originalFrontPrice as number;
  const benchmarkQuantity = input.benchmarkQuantity as number;
  const benchmarkFrontPrice = input.benchmarkFrontPrice as number;
  const ownQuantity = input.quantity as number;
  const benchmarkPerPiecePrice = benchmarkFrontPrice / benchmarkQuantity;
  const targetFrontSource: CalculatorResult["targetFrontSource"] = isFiniteNumber(
    input.targetFrontPrice
  )
    ? "manual_override"
    : "auto_per_piece";
  const targetFront =
    targetFrontSource === "manual_override"
      ? (input.targetFrontPrice as number)
      : benchmarkPerPiecePrice * ownQuantity;
  const roi0 = (input.originalRoiPercent as number) / 100;
  const roiTarget = (input.targetRoiPercent as number) / 100;
  const k = input.unitCostRmb as number;
  const l = input.quantity as number;
  const p = input.firstLegCostRmb as number;
  const h = input.exchangeRate as number;
  const z = input.sheinFixedCostUsd as number;
  const deduct = input.fixedDeductionUsd as number;
  const minAcceptableRoiPercent = input.minAcceptableRoiPercent as number;

  const costBaseUsd = (k * l + p) / h;
  const fixedPartUsd = z - deduct;
  const s0 = costBaseUsd * roi0 + fixedPartUsd;
  const sB = costBaseUsd * roiTarget + fixedPartUsd;
  // 页面不再直接收“最低SHEIN到手金额”，而是填最低可接受回报率后自动换算。
  const profitFloorRmb = (k * l + p) * (minAcceptableRoiPercent / 100);
  const floor = profitFloorRmb;

  if (!(s0 > 0)) {
    issues.push({
      level: "error",
      code: "invalid_original_supply",
      blocking: true,
      message:
        "无法计算：按当前活动参数算出的原 SHEIN 供货价不大于 0，请检查固定成本、固定扣减与活动参数。",
    });
  }
  if (!(sB > 0)) {
    issues.push({
      level: "error",
      code: "invalid_target_supply",
      blocking: true,
      message:
        "无法计算：按目标回报率算出的新 SHEIN 供货价不大于 0，请提高目标回报率或检查活动参数。",
    });
  }
  if (issues.some((i) => i.blocking)) {
    return { result: null, issues, valid: false };
  }

  // ---------- 方案 A：降低申报价，回报率与 SHEIN 供货价不动 ----------
  const ownSuggestDeclared = targetFront >= f0 ? p0 : roundDown2((p0 * targetFront) / f0);
  const finalFrontA = (ownSuggestDeclared * f0) / p0;
  const declaredDropA = p0 - ownSuggestDeclared;
  const declaredDropRateA = declaredDropA / p0;
  const supplyDropA = 0;
  const supplyDropRateA = 0;
  const takeHomeA = (k * l + p) * roi0;

  // ---------- 方案 B：保持原申报价，只降回报率 ----------
  const finalFrontB = (f0 * sB) / s0;
  const supplyDropB = s0 - sB;
  const supplyDropRateB = supplyDropB / s0;
  const takeHomeB = (k * l + p) * roiTarget;

  const requiredSupplyPrice = (s0 * targetFront) / f0;
  const requiredRoi = (requiredSupplyPrice - fixedPartUsd) / costBaseUsd;
  const requiredRoiFeasible: CalculatorResult["requiredRoiFeasible"] =
    requiredRoi < 0 ? "不可行：需负回报率" : requiredRoi > 1 ? "不可行：超过100%" : "可行";

  const strategyA: StrategyMetrics = {
    finalDeclaredPrice: ownSuggestDeclared,
    originalRoiPercent: roi0 * 100,
    targetRoiPercent: roi0 * 100,
    originalSheinSupplyPrice: s0,
    newSheinSupplyPrice: s0,
    declaredPriceDrop: declaredDropA,
    declaredPriceDropRate: declaredDropRateA,
    supplyPriceDrop: supplyDropA,
    supplyPriceDropRate: supplyDropRateA,
    finalFrontPrice: finalFrontA,
    frontPriceDrop: f0 - finalFrontA,
    frontPriceDropRate: (f0 - finalFrontA) / f0,
    sheinTakeHomeRmb: takeHomeA,
    meetsTargetFront: finalFrontA <= targetFront + EPS,
    meetsProfitFloor: takeHomeA >= floor - EPS,
  };
  const strategyB: StrategyMetrics = {
    finalDeclaredPrice: p0,
    originalRoiPercent: roi0 * 100,
    targetRoiPercent: roiTarget * 100,
    originalSheinSupplyPrice: s0,
    newSheinSupplyPrice: sB,
    declaredPriceDrop: 0,
    declaredPriceDropRate: 0,
    supplyPriceDrop: supplyDropB,
    supplyPriceDropRate: supplyDropRateB,
    finalFrontPrice: finalFrontB,
    frontPriceDrop: f0 - finalFrontB,
    frontPriceDropRate: (f0 - finalFrontB) / f0,
    sheinTakeHomeRmb: takeHomeB,
    meetsTargetFront: finalFrontB <= targetFront + EPS,
    meetsProfitFloor: takeHomeB >= floor - EPS,
  };

  // ---------- 业务口径提示（不阻断数值展示，但必须显眼） ----------
  if (roiTarget > roi0 + EPS) {
    issues.push({
      level: "error",
      code: "supply_inversion",
      blocking: false,
      message: `供货价倒挂：目标 SHEIN 供货价 $${sB.toFixed(2)} 高于原供货价 $${s0.toFixed(2)}（目标回报率高于原回报率，不属于“降低回报率”）。`,
    });
  } else if (Math.abs(roiTarget - roi0) <= EPS) {
    issues.push({
      level: "warning",
      code: "roi_unchanged",
      blocking: false,
      message: "目标回报率与原回报率相同：方案B的SHEIN供货价和前端价不会下降。",
    });
  }
  if (targetFront >= f0 - EPS) {
    issues.push({
      level: "warning",
      code: "no_front_reduction_space",
      blocking: false,
      message: "目标前端价不低于原前端价：没有降价空间，方案A将保持原申报价。",
    });
  }
  if (!strategyA.meetsProfitFloor) {
    issues.push({
      level: "error",
      code: "profit_floor_a",
      blocking: false,
      message: `方案A的SHEIN到手 ¥${takeHomeA.toFixed(2)} 低于利润底线 ¥${floor.toFixed(2)}（由最低可接受回报率 ${minAcceptableRoiPercent.toFixed(2)}% 自动换算）。`,
    });
  }
  if (!strategyB.meetsProfitFloor) {
    issues.push({
      level: "error",
      code: "profit_floor_b",
      blocking: false,
      message: `方案B的目标SHEIN到手 ¥${takeHomeB.toFixed(2)} 低于利润底线 ¥${floor.toFixed(2)}（由最低可接受回报率 ${minAcceptableRoiPercent.toFixed(2)}% 自动换算）。`,
    });
  }

  const aPass = strategyA.meetsTargetFront;
  const bPass = strategyB.meetsTargetFront;
  const summary =
    aPass && bPass
      ? "两条路径均达标，可按经营偏好二选一。"
      : aPass
        ? "仅方案A（降申报价）达到目标前端价。"
        : bPass
          ? "仅方案B（降回报率）达到目标前端价。"
          : "两条路径均未达到目标前端价，需要重新调整输入。";

  const result: CalculatorResult = {
    targetFrontPrice: targetFront,
    benchmarkPerPiecePrice,
    targetFrontSource,
    original: {
      declaredPrice: p0,
      frontPrice: f0,
      roiPercent: roi0 * 100,
      sheinSupplyPrice: s0,
      sheinTakeHomeRmb: takeHomeA,
    },
    costBaseUsd,
    fixedPartUsd,
    targetTakeHomeRmb: takeHomeB,
    minAcceptableRoiPercent,
    profitFloorRmb,
    requiredSupplyPrice,
    requiredRoi,
    requiredRoiFeasible,
    strategyA,
    strategyB,
    difference: {
      finalFrontAminusB: finalFrontA - finalFrontB,
      finalFrontDiffRateVsA: (finalFrontA - finalFrontB) / finalFrontA,
      declaredAminusB: ownSuggestDeclared - p0,
      supplyAminusB: s0 - sB,
      supplyDiffRateVsA: (s0 - sB) / s0,
      roiAPercentMinusBPercentPoints: strategyA.targetRoiPercent - strategyB.targetRoiPercent,
    },
    targetFrontMet: aPass && bPass,
    profitFloorMet: strategyA.meetsProfitFloor && strategyB.meetsProfitFloor,
    summary,
  };

  return { result, issues, valid: issues.every((i) => i.level !== "error") };
}
