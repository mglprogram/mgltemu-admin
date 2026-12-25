/**
 * 计算引擎自检（node:test）：
 *   node --test src/views/shein/price-calculator/calculator.test.ts
 *
 * 基准来自参考包「件均反推申报价计算器_简洁联动版_已重算.xlsx」输入总表 F:I 看板
 * 和 verify_workbook.py 的断言值。
 */
import { test } from "node:test";
import assert from "node:assert/strict";

import { calculate, REFERENCE_INPUT, roundDown2, type CalculatorInput } from "./calculator.ts";

const close = (actual: number | undefined | null, expected: number, message?: string) => {
  assert.ok(typeof actual === "number", `${message ?? ""} expected number, got ${actual}`);
  assert.ok(
    Math.abs(actual - expected) <= 1e-8,
    `${message ?? ""} expected ${expected}, got ${actual}`
  );
};

const withInput = (patch: Partial<CalculatorInput>): CalculatorInput => ({
  ...REFERENCE_INPUT,
  ...patch,
});

test("参考样例：两条策略均达标，方案A降申报价", () => {
  const out = calculate(REFERENCE_INPUT);
  assert.equal(out.valid, true);
  assert.equal(out.issues.length, 0);
  assert.ok(out.result);
  const r = out.result;
  close(r.targetFrontPrice, 17.48, "目标前端价按竞品件均自动折算");
  close(r.benchmarkPerPiecePrice, 4.37, "竞品每件前端价");
  assert.equal(r.targetFrontSource, "auto_per_piece");
  close(r.costBaseUsd, 7.87727272727273, "成本基数");
  close(r.fixedPartUsd, 11.39, "固定部分");
  close(r.original.sheinSupplyPrice, 14.5409090909091, "原供货价");
  close(r.strategyA.newSheinSupplyPrice, 14.5409090909091);
  close(r.strategyA.finalDeclaredPrice, 18.48, "建议申报价");
  close(r.strategyA.declaredPriceDrop, 1.68);
  close(r.strategyA.declaredPriceDropRate, 0.0833333333333333);
  close(r.strategyA.finalFrontPrice, 17.4716666666667);
  close(r.strategyA.frontPriceDrop, 1.58833333333333);
  close(r.strategyA.frontPriceDropRate, 0.0833333333333334);
  close(r.strategyA.supplyPriceDrop, 0);
  close(r.strategyA.newSheinSupplyPrice, 14.5409090909091);
  assert.equal(r.strategyA.targetRoiPercent, 40);
  assert.equal(r.strategyA.meetsTargetFront, true);
  assert.equal(r.strategyA.meetsProfitFloor, true);
});

test("参考样例：方案B保持申报价原值，只降回报率", () => {
  const r = calculate(REFERENCE_INPUT).result!;
  assert.equal(r.strategyB.finalDeclaredPrice, r.original.declaredPrice);
  close(r.strategyB.declaredPriceDrop, 0, "方案B申报价降额必须为0");
  close(r.strategyB.declaredPriceDropRate, 0, "方案B申报价降幅必须为0");
  close(r.strategyB.newSheinSupplyPrice, 13.2805454545455, "新供货价");
  close(r.strategyB.supplyPriceDrop, 1.26036363636364, "供货价降额");
  close(r.strategyB.supplyPriceDropRate, 0.0866770865895593, "供货价降幅");
  close(r.strategyB.finalFrontPrice, 17.407934729603, "最终前端价");
  close(r.strategyB.frontPriceDrop, 1.652065270397);
  close(r.strategyB.frontPriceDropRate, 0.0866770865895593);
  assert.equal(r.strategyB.originalRoiPercent, 40);
  assert.equal(r.strategyB.targetRoiPercent, 24);
  assert.equal(r.strategyB.meetsTargetFront, true);
  assert.equal(r.strategyB.meetsProfitFloor, true);
});

test("参考样例：辅助值与两种策略差异", () => {
  const r = calculate(REFERENCE_INPUT).result!;
  close(r.requiredSupplyPrice, 13.335524182009, "目标所需供货价");
  close(r.requiredRoi, 0.246979411449494, "目标所需回报率");
  assert.equal(r.requiredRoiFeasible, "可行");
  close(r.original.sheinTakeHomeRmb, 20.796);
  close(r.targetTakeHomeRmb, 12.4776);
  close(r.difference.finalFrontAminusB, 17.4716666666667 - 17.407934729603);
  close(r.difference.supplyAminusB, 14.5409090909091 - 13.2805454545455);
  assert.equal(r.targetFrontMet, true);
  assert.ok(r.summary.includes("两条路径均达标"));
});

test("旧样例：16.50→目标15.76 向零取到16.26", () => {
  const out = calculate(
    withInput({
      originalDeclaredPrice: 16.5,
      originalFrontPrice: 15.99,
      targetFrontPrice: 15.76,
      quantity: 3,
    })
  );
  assert.equal(out.result?.strategyA.finalDeclaredPrice, 16.26);
  assert.ok((out.result?.strategyA.finalFrontPrice ?? 99) <= 15.76);
});

test("件均换算：本品3件对标竞品4件，目标前端价与降申报价都按件均折算", () => {
  const out = calculate(
    withInput({
      originalDeclaredPrice: 16.5,
      originalFrontPrice: 15.99,
      targetFrontPrice: null,
      quantity: 3,
      benchmarkQuantity: 4,
      benchmarkFrontPrice: 17.55,
    })
  );
  assert.equal(out.valid, true);
  assert.ok(out.result);
  const r = out.result!;
  assert.equal(r.targetFrontSource, "auto_per_piece");
  close(r.benchmarkPerPiecePrice, 4.3875, "竞品17.55÷4=4.3875/件");
  close(r.targetFrontPrice, 13.1625, "本品3件目标=4.3875×3");
  close(r.strategyA.finalDeclaredPrice, 13.58, "按件均目标反推的申报价");
});

test("件均换算：本品5件对标竞品3件也能自动折算；人工覆盖优先", () => {
  const auto = calculate(
    withInput({
      quantity: 5,
      benchmarkQuantity: 3,
      benchmarkFrontPrice: 18.6,
      targetFrontPrice: null,
    })
  ).result!;
  close(auto.benchmarkPerPiecePrice, 6.2);
  close(auto.targetFrontPrice, 31, "6.2×5=31");
  assert.equal(auto.targetFrontSource, "auto_per_piece");

  const override = calculate(withInput({ targetFrontPrice: 19.5 })).result!;
  assert.equal(override.targetFrontSource, "manual_override");
  assert.equal(override.targetFrontPrice, 19.5);
});

test("件均参数校验：竞品件数、竞品前端价缺失或非法要明确提示", () => {
  const missing = calculate(withInput({ benchmarkQuantity: null }));
  assert.equal(missing.result, null);
  assert.ok(missing.issues.some((x) => x.code === "empty_benchmarkQuantity"));

  const missingFront = calculate(withInput({ benchmarkFrontPrice: null }));
  assert.equal(missingFront.result, null);
  assert.ok(missingFront.issues.some((x) => x.code === "empty_benchmarkFrontPrice"));

  const badCount = calculate(withInput({ benchmarkQuantity: 2.5 }));
  assert.equal(badCount.result, null);
  assert.ok(badCount.issues.some((x) => x.code === "benchmarkQuantity_not_integer"));

  const zeroFront = calculate(withInput({ benchmarkFrontPrice: 0 }));
  assert.equal(zeroFront.result, null);
  assert.ok(zeroFront.issues.some((x) => x.code === "zero_benchmarkFrontPrice"));

  const zeroOverride = calculate(withInput({ targetFrontPrice: 0 }));
  assert.equal(zeroOverride.result, null);
  assert.ok(zeroOverride.issues.some((x) => x.code === "nonpositive_targetFrontPrice"));
});

test("ROUNDDOWN 取分不因浮点误差多进一分", () => {
  assert.equal(roundDown2(18.488814270724), 18.48);
  assert.equal(roundDown2(13.58231707317), 13.58);
  assert.equal(roundDown2(1.1 * 1.1), 1.21);
});

test("空值：明确提示缺少哪个字段且不出数值", () => {
  const out = calculate(withInput({ originalDeclaredPrice: null }));
  assert.equal(out.result, null);
  assert.equal(out.valid, false);
  const issue = out.issues.find((x) => x.code === "empty_originalDeclaredPrice");
  assert.ok(issue);
  assert.equal(issue?.level, "error");
  assert.equal(issue?.blocking, true);
  assert.match(issue!.message, /原申报价不能为空/);
});

test("非数字、负数、零值都要有明确提示", () => {
  const nan = calculate(withInput({ originalFrontPrice: Number.NaN }));
  assert.ok(nan.issues.some((x) => x.code === "invalid_originalFrontPrice"));
  assert.equal(nan.result, null);

  const neg = calculate(withInput({ unitCostRmb: -1 }));
  assert.ok(
    neg.issues.some((x) => x.code === "negative_unitCostRmb" && /不能为负数/.test(x.message))
  );
  assert.equal(neg.result, null);

  const zeroCost = calculate(withInput({ unitCostRmb: 0 }));
  assert.ok(
    zeroCost.issues.some((x) => x.code === "zero_unitCostRmb" && /必须大于 0/.test(x.message))
  );
  assert.equal(zeroCost.result, null);

  const zeroQty = calculate(withInput({ quantity: 0 }));
  assert.ok(zeroQty.issues.some((x) => x.code === "zero_quantity"));

  const decimalQty = calculate(withInput({ quantity: 2.5 }));
  assert.ok(decimalQty.issues.some((x) => x.code === "quantity_not_integer"));
});

test("汇率为0：提示除零，不给Infinity", () => {
  const out = calculate(withInput({ exchangeRate: 0 }));
  assert.equal(out.result, null);
  const issue = out.issues.find((x) => x.code === "zero_exchangeRate");
  assert.ok(issue);
  assert.match(issue!.message, /不能为 0/);
  assert.match(issue!.message, /除零/);
  assert.ok(
    !out.issues.some(
      (x) => x.code === "zero_exchangeRate" && Number.isNaN(out.result as unknown as number)
    )
  );
});

test("固定扣减允许为0：低价单有2.99运费补贴时不再扣减", () => {
  const out = calculate(withInput({ fixedDeductionUsd: 0 }));
  assert.equal(out.valid, true);
  assert.equal(out.issues.length, 0);
  assert.ok(out.result);
  close(out.result!.costBaseUsd, 7.87727272727273);
  close(out.result!.fixedPartUsd, 14.38, "固定部分应等于Z，不再减2.99");
  close(out.result!.original.sheinSupplyPrice, 7.87727272727273 * 0.4 + 14.38);
  close(out.result!.strategyB.newSheinSupplyPrice, 7.87727272727273 * 0.24 + 14.38);

  const neg = calculate(withInput({ fixedDeductionUsd: -0.01 }));
  assert.equal(neg.result, null);
  assert.ok(neg.issues.some((x) => x.code === "negative_fixedDeductionUsd"));
});

test("回报率超过100%：原/目标都能具体提示", () => {
  const overOriginal = calculate(withInput({ originalRoiPercent: 120 }));
  assert.equal(overOriginal.result, null);
  assert.ok(
    overOriginal.issues.some(
      (x) => x.code === "roi_over_100_originalRoiPercent" && /120%/.test(x.message)
    )
  );

  const overTarget = calculate(withInput({ targetRoiPercent: 101 }));
  assert.equal(overTarget.result, null);
  assert.ok(overTarget.issues.some((x) => x.code === "roi_over_100_targetRoiPercent"));

  const atHundred = calculate(withInput({ originalRoiPercent: 100, targetRoiPercent: 100 }));
  assert.ok(atHundred.result, "100%本身允许");
  assert.ok(atHundred.issues.some((x) => x.code === "roi_unchanged"));
});

test("供货价倒挂：目标回报率高于原回报率要显著提示", () => {
  const out = calculate(withInput({ targetRoiPercent: 45 }));
  assert.ok(out.result, "仍保留数值，方便看清倒挂幅度");
  assert.equal(out.valid, false);
  const issue = out.issues.find((x) => x.code === "supply_inversion");
  assert.ok(issue);
  assert.equal(issue?.level, "error");
  assert.equal(issue?.blocking, false);
  assert.match(issue!.message, /供货价倒挂/);
  assert.ok(out.result!.strategyB.newSheinSupplyPrice > out.result!.original.sheinSupplyPrice);
  assert.ok(out.result!.strategyB.finalFrontPrice > out.result!.original.frontPrice);
});

test("最低回报率自动换算利润底线：方案A看原回报到手，方案B看目标回报到手", () => {
  const out = calculate(withInput({ minAcceptableRoiPercent: 30 }));
  assert.ok(out.result);
  assert.equal(out.result!.minAcceptableRoiPercent, 30);
  close(out.result!.profitFloorRmb, 51.99 * 0.3, "最低到手金额=总成本51.99×30%");
  assert.equal(out.result!.strategyA.meetsProfitFloor, true, "方案A到手20.796");
  assert.equal(out.result!.strategyB.meetsProfitFloor, false, "方案B到手12.4776");
  assert.ok(out.issues.some((x) => x.code === "profit_floor_b" && x.blocking === false));
  assert.match(out.issues.find((x) => x.code === "profit_floor_b")!.message, /自动换算/);
  assert.ok(!out.issues.some((x) => x.code === "profit_floor_a"));

  const zeroFloor = calculate(withInput({ minAcceptableRoiPercent: 0 }));
  assert.equal(zeroFloor.valid, true);
  close(zeroFloor.result!.profitFloorRmb, 0);
  assert.equal(zeroFloor.result!.strategyA.meetsProfitFloor, true);
  assert.equal(zeroFloor.result!.strategyB.meetsProfitFloor, true);

  const badFloor = calculate(withInput({ minAcceptableRoiPercent: -1 }));
  assert.equal(badFloor.result, null);
  assert.ok(badFloor.issues.some((x) => x.code === "negative_minAcceptableRoiPercent"));

  const highFloor = calculate(withInput({ minAcceptableRoiPercent: 101 }));
  assert.equal(highFloor.result, null);
  assert.ok(highFloor.issues.some((x) => x.code === "roi_over_100_minAcceptableRoiPercent"));
});

test("目标前端价不低于原前端价：警告且方案A保持原申报价", () => {
  const out = calculate(withInput({ targetFrontPrice: 19.5 }));
  assert.ok(out.result);
  assert.equal(out.valid, true, "只是 warning");
  assert.ok(out.issues.some((x) => x.code === "no_front_reduction_space" && x.level === "warning"));
  assert.equal(out.result!.strategyA.finalDeclaredPrice, REFERENCE_INPUT.originalDeclaredPrice);
  assert.equal(out.result!.strategyA.finalFrontPrice, REFERENCE_INPUT.originalFrontPrice);
});

test("新供货价≤0：标记无法计算而不是输出负价格", () => {
  const out = calculate(
    withInput({
      sheinFixedCostUsd: 2.985,
      fixedDeductionUsd: 2.995,
      originalRoiPercent: 1,
      targetRoiPercent: 0.1,
    })
  );
  assert.equal(out.result, null);
  assert.ok(
    out.issues.some(
      (x) => x.code === "invalid_original_supply" || x.code === "invalid_target_supply"
    )
  );
});
