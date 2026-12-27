/**
 * 件均反推申报价计算器 · 产品模板校验与本地缓存工具
 *
 * 云端模式下真正持久化由 Worker + KV（templateApi.ts）负责，TEMPLATE_STORAGE_KEY
 * 仅作为离线缓存 / 旧版本地模板迁移来源；未配置云端时也用于纯本地模式。
 * 本模块保持纯函数，方便 node:test 直接验证，不依赖 Vue/DOM。
 */

export const TEMPLATE_STORAGE_KEY = "shein-price-calculator:templates:v1";
export const TEMPLATE_NAME_MAX_LENGTH = 60;

export interface SavedTemplate {
  id: string;
  name: string;
  /** 表单原始字符串（保持用户输入原样），只保存计算器认识的字段。 */
  values: Record<string, string>;
  createdAt: string;
  updatedAt: string;
  /** 第几次保存；新建为1，每次更新+1。 */
  revision: number;
}

export type TemplateErrorCode =
  "empty_name" | "name_too_long" | "duplicate_name" | "not_found" | "duplicate_id";

export type TemplateMutationResult =
  | { ok: true; templates: SavedTemplate[]; template: SavedTemplate }
  | { ok: false; code: TemplateErrorCode; message: string };

/** 只保留字符串值，过滤 __proto__ / constructor 之类的键，避免脏数据进入表单。 */
export function normalizeTemplateValues(
  values: Record<string, unknown> | null | undefined
): Record<string, string> {
  const out: Record<string, string> = {};
  if (!values || typeof values !== "object") return out;
  for (const [key, value] of Object.entries(values)) {
    if (key === "__proto__" || key === "prototype" || key === "constructor") continue;
    if (typeof value === "string") out[key] = value;
  }
  return out;
}

export function normalizeTemplateName(name: string): string {
  return (name || "").trim().replace(/\s+/g, " ");
}

function validateName(
  templates: SavedTemplate[],
  rawName: string,
  excludeId?: string
): { ok: true; name: string } | { ok: false; code: TemplateErrorCode; message: string } {
  const name = normalizeTemplateName(rawName);
  if (!name) {
    return { ok: false, code: "empty_name", message: "请输入产品名称（模板名），不能为空。" };
  }
  if (name.length > TEMPLATE_NAME_MAX_LENGTH) {
    return {
      ok: false,
      code: "name_too_long",
      message: `产品名称不能超过 ${TEMPLATE_NAME_MAX_LENGTH} 个字符。`,
    };
  }
  const lowered = name.toLocaleLowerCase();
  const duplicate = templates.some(
    (item) =>
      item.id !== excludeId && normalizeTemplateName(item.name).toLocaleLowerCase() === lowered
  );
  if (duplicate) {
    return {
      ok: false,
      code: "duplicate_name",
      message: `模板「${name}」已存在。请在旧模板里修改后点“更新当前模板”，或换一个产品名称。`,
    };
  }
  return { ok: true, name };
}

function isValidTemplate(value: unknown): value is SavedTemplate {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return (
    typeof item.id === "string" &&
    item.id.length > 0 &&
    typeof item.name === "string" &&
    normalizeTemplateName(item.name).length > 0 &&
    typeof item.values === "object" &&
    item.values !== null &&
    !Array.isArray(item.values)
  );
}

/** 从 localStorage 的 JSON 字符串恢复模板；损坏数据自动忽略，不让页面崩。 */
export function parseTemplates(raw: string | null | undefined): SavedTemplate[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out: SavedTemplate[] = [];
    const ids = new Set<string>();
    const names = new Set<string>();
    for (const item of parsed) {
      if (!isValidTemplate(item)) continue;
      const id = item.id.trim();
      const name = normalizeTemplateName(item.name);
      if (!id || !name || ids.has(id)) continue;
      const lowered = name.toLocaleLowerCase();
      if (names.has(lowered)) continue;
      ids.add(id);
      names.add(lowered);
      const fallbackTime = new Date(0).toISOString();
      out.push({
        id,
        name,
        values: normalizeTemplateValues(item.values as Record<string, unknown>),
        createdAt: typeof item.createdAt === "string" ? item.createdAt : fallbackTime,
        updatedAt:
          typeof item.updatedAt === "string"
            ? item.updatedAt
            : typeof item.createdAt === "string"
              ? item.createdAt
              : fallbackTime,
        revision:
          typeof item.revision === "number" && Number.isFinite(item.revision) && item.revision >= 1
            ? Math.floor(item.revision)
            : 1,
      });
    }
    return out;
  } catch {
    return [];
  }
}

/** 新产品：新建模板。名称重复时拒绝（不会悄悄覆盖旧模板）。 */
export function createTemplate(
  templates: SavedTemplate[],
  rawName: string,
  values: Record<string, string>,
  meta: { id: string; now: string }
): TemplateMutationResult {
  const checked = validateName(templates, rawName);
  if (!checked.ok) return checked;
  const id = String(meta.id || "").trim();
  if (!id) return { ok: false, code: "empty_name", message: "模板标识不能为空。" };
  if (templates.some((item) => item.id === id)) {
    return { ok: false, code: "duplicate_id", message: "模板标识重复，请重试。" };
  }
  const template: SavedTemplate = {
    id,
    name: checked.name,
    values: normalizeTemplateValues(values),
    createdAt: meta.now,
    updatedAt: meta.now,
    revision: 1,
  };
  return { ok: true, templates: [...templates, template], template };
}

/** 旧模板：按 id 更新参数，名称/创建时间/ id 保持，revision+1。 */
export function updateTemplate(
  templates: SavedTemplate[],
  id: string,
  values: Record<string, string>,
  now: string
): TemplateMutationResult {
  const index = templates.findIndex((item) => item.id === id);
  if (index < 0) {
    return { ok: false, code: "not_found", message: "当前没有找到要更新的产品模板，请重新选择。" };
  }
  const previous = templates[index];
  const template: SavedTemplate = {
    ...previous,
    values: normalizeTemplateValues(values),
    updatedAt: now,
    revision: previous.revision + 1,
  };
  const next = templates.slice();
  next[index] = template;
  return { ok: true, templates: next, template };
}

export function deleteTemplate(templates: SavedTemplate[], id: string): SavedTemplate[] {
  return templates.filter((item) => item.id !== id);
}
