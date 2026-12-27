/** 模板存取纯函数自检：node --test src/views/shein/price-calculator/templates.test.ts */
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  createTemplate,
  deleteTemplate,
  normalizeTemplateValues,
  parseTemplates,
  TEMPLATE_NAME_MAX_LENGTH,
  updateTemplate,
  type SavedTemplate,
} from "./templates.ts";

const NOW = "2026-12-27T02:00:00.000Z";
const LATER = "2026-12-27T03:00:00.000Z";

const sample = (): SavedTemplate => ({
  id: "tpl-1",
  name: "102105-3件套",
  values: { originalDeclaredPrice: "20.16", targetRoiPercent: "24" },
  createdAt: NOW,
  updatedAt: NOW,
  revision: 1,
});

test("新建产品模板：自定义名称、保存当前输入为第1版", () => {
  const res = createTemplate(
    [],
    "  102105-3件套  ",
    { originalDeclaredPrice: "20.16" },
    { id: "tpl-1", now: NOW }
  );
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.equal(res.template.name, "102105-3件套");
  assert.equal(res.template.id, "tpl-1");
  assert.equal(res.template.revision, 1);
  assert.equal(res.template.createdAt, NOW);
  assert.equal(res.template.updatedAt, NOW);
  assert.deepEqual(res.template.values, { originalDeclaredPrice: "20.16" });
});

test("重名保护：新产品名称与旧模板相同（忽略首尾空格/大小写）时拒绝覆盖", () => {
  const templates = [sample()];
  const res = createTemplate(
    templates,
    "  102105-3件套 ",
    { originalDeclaredPrice: "19.99" },
    { id: "tpl-2", now: LATER }
  );
  assert.equal(res.ok, false);
  if (res.ok) return;
  assert.equal(res.code, "duplicate_name");
  assert.match(res.message, /已存在/);
  assert.equal(templates[0].values.originalDeclaredPrice, "20.16", "旧模板不能被悄悄覆盖");

  const existing = createTemplate([sample()], "102105-3件套", {}, { id: "tpl-2", now: LATER });
  assert.equal(existing.ok, false);
});

test("名称校验：空名称、纯空格、超长都要明确拒绝", () => {
  const empty = createTemplate([], "   ", {}, { id: "a", now: NOW });
  assert.equal(empty.ok, false);
  if (!empty.ok) {
    assert.equal(empty.code, "empty_name");
    assert.match(empty.message, /请输入产品名称/);
  }
  const tooLong = createTemplate(
    [],
    "x".repeat(TEMPLATE_NAME_MAX_LENGTH + 1),
    {},
    { id: "a", now: NOW }
  );
  assert.equal(tooLong.ok, false);
  if (!tooLong.ok) assert.equal(tooLong.code, "name_too_long");
});

test("旧模板更新：id/名称/创建时间不变，只替换参数并递增版本、刷新更新时间", () => {
  const templates = [sample(), { ...sample(), id: "tpl-2", name: "其他产品" }];
  const res = updateTemplate(
    templates,
    "tpl-1",
    { originalDeclaredPrice: "20.16", targetRoiPercent: "24", benchmarkFrontPrice: "16.8" },
    LATER
  );
  assert.equal(res.ok, true);
  if (!res.ok) return;
  assert.equal(res.templates.length, 2);
  const updated = res.templates[0];
  assert.equal(updated.id, "tpl-1");
  assert.equal(updated.name, "102105-3件套");
  assert.equal(updated.createdAt, NOW);
  assert.equal(updated.updatedAt, LATER);
  assert.equal(updated.revision, 2);
  assert.equal(updated.values.benchmarkFrontPrice, "16.8");
  assert.deepEqual(res.templates[1], templates[1], "其他模板不能被动到");
  assert.equal(templates[0].revision, 1, "不修改传入数组");
});

test("更新不存在的模板要报错；模板 id 不重复", () => {
  const missing = updateTemplate([sample()], "not-exist", {}, LATER);
  assert.equal(missing.ok, false);
  if (!missing.ok) assert.equal(missing.code, "not_found");

  const duplicateId = createTemplate([sample()], "新产品", {}, { id: "tpl-1", now: LATER });
  assert.equal(duplicateId.ok, false);
  if (!duplicateId.ok) assert.equal(duplicateId.code, "duplicate_id");
});

test("localStorage 序列化恢复：可往返、坏数据/非法记录自动忽略", () => {
  const saved = [sample()];
  assert.deepEqual(parseTemplates(JSON.stringify(saved)), saved);
  assert.deepEqual(parseTemplates(null), []);
  assert.deepEqual(parseTemplates("{broken"), []);
  assert.deepEqual(parseTemplates('{"not":"array"}'), []);
  const messy = JSON.stringify([
    saved[0],
    null,
    { id: "", name: "bad", values: {} },
    { id: "tpl-2", name: "缺values" },
    { id: "tpl-3", name: "合法2", values: { a: "1", b: 2, c: "x" } },
  ]);
  const parsed = parseTemplates(messy);
  assert.equal(parsed.length, 2);
  assert.deepEqual(parsed[1].values, { a: "1", c: "x" });
  assert.equal(parsed[1].revision, 1);
});

test("删除模板只删除指定 id；namespace 原型键不会进入 values", () => {
  const templates = [sample(), { ...sample(), id: "tpl-2", name: "第二个" }];
  const left = deleteTemplate(templates, "tpl-1");
  assert.deepEqual(
    left.map((x) => x.id),
    ["tpl-2"]
  );
  assert.equal(templates.length, 2);

  const dangerous = JSON.parse('{"__proto__":{"polluted":"yes"},"safe":"1","num":2}');
  const normalized = normalizeTemplateValues(dangerous);
  assert.deepEqual(normalized, { safe: "1" });
  assert.equal(({} as Record<string, unknown>).polluted, undefined);
});
