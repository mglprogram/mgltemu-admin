/**
 * 件均反推申报价计算器 · 产品模板云存储 API（Cloudflare Worker + KV）
 *
 * 绑定：TEMPLATES（KV）  ·  Secret：API_TOKEN
 * 认证：Authorization: Bearer <token> 或 X-API-Key
 *
 * 接口：
 *   GET    /health
 *   GET    /templates
 *   POST   /templates            { id?, name, values }
 *   PUT    /templates/:id        { values, expectedRevision? }
 *   DELETE /templates/:id
 */

const MAX_BODY_BYTES = 128 * 1024;
const MAX_NAME_LENGTH = 60;
const KEY_PREFIX = "tpl:";
const ALLOWED_ORIGINS = new Set(["https://mgltemu.us.ci", "https://www.mgltemu.us.ci"]);
const PAGES_ORIGIN = /^https:\/\/[a-z0-9-]+\.temu-dashboard(?:-bjb)?\.pages\.dev$/i;
const LOCAL_ORIGIN = /^http:\/\/(?:localhost|127\.0\.0\.1)(?::\d+)?$/i;
const ID_PATTERN = /^[A-Za-z0-9_-]{1,100}$/;
const VALUE_KEY_PATTERN = /^[A-Za-z][A-Za-z0-9_]{0,79}$/;

class ApiError extends Error {
  constructor(status, code, message, extra = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.extra = extra;
  }
}

function allowedOrigin(request) {
  const origin = request.headers.get("Origin") || "";
  if (!origin) return "";
  if (ALLOWED_ORIGINS.has(origin) || PAGES_ORIGIN.test(origin) || LOCAL_ORIGIN.test(origin)) {
    return origin;
  }
  return null;
}

function corsHeaders(origin) {
  if (!origin) return { Vary: "Origin" };
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "GET,POST,PUT,DELETE,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, X-API-Key",
    "Access-Control-Max-Age": "600",
    Vary: "Origin",
  };
}

function json(data, status, origin) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...corsHeaders(origin),
    },
  });
}

function timingSafeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function authorize(request, env) {
  if (!env.API_TOKEN)
    throw new ApiError(500, "api_not_configured", "云端模板服务尚未配置访问令牌。");
  const auth = request.headers.get("Authorization") || "";
  const bearer = auth.toLowerCase().startsWith("bearer ") ? auth.slice(7).trim() : "";
  const provided = bearer || (request.headers.get("X-API-Key") || "").trim();
  if (!provided || !timingSafeEqual(provided, env.API_TOKEN)) {
    throw new ApiError(401, "unauthorized", "云端模板访问未授权，请确认使用了正确的访问令牌。");
  }
}

function normalizeName(raw) {
  return typeof raw === "string" ? raw.trim().replace(/\s+/g, " ") : "";
}

function cleanValues(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new ApiError(400, "invalid_values", "模板参数格式不正确。");
  }
  const out = {};
  for (const [key, value] of Object.entries(raw)) {
    if (!VALUE_KEY_PATTERN.test(key)) continue;
    if (typeof value !== "string" || value.length > 200) {
      throw new ApiError(400, "invalid_values", "模板参数必须是字符串，且不能超长。");
    }
    out[key] = value;
  }
  if (JSON.stringify(out).length > 32 * 1024) {
    throw new ApiError(413, "values_too_large", "模板参数内容过大。");
  }
  return out;
}

async function readJson(request) {
  const declared = Number(request.headers.get("content-length") || 0);
  if (declared > MAX_BODY_BYTES) throw new ApiError(413, "body_too_large", "请求内容过大。");
  let text;
  try {
    text = await request.text();
  } catch {
    throw new ApiError(400, "invalid_body", "无法读取请求内容。");
  }
  if (text.length > MAX_BODY_BYTES) throw new ApiError(413, "body_too_large", "请求内容过大。");
  try {
    const parsed = JSON.parse(text);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
      throw new Error("not object");
    return parsed;
  } catch {
    throw new ApiError(400, "invalid_json", "请求内容必须是 JSON 对象。");
  }
}

async function listTemplates(env) {
  const out = [];
  let cursor;
  do {
    const page = await env.TEMPLATES.list({ prefix: KEY_PREFIX, cursor });
    for (const key of page.keys) {
      const value = await env.TEMPLATES.get(key.name, "json");
      if (value && typeof value === "object" && typeof value.id === "string") out.push(value);
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return out.sort((a, b) => {
    const byTime = String(b.updatedAt || "").localeCompare(String(a.updatedAt || ""));
    return byTime || String(a.name || "").localeCompare(String(b.name || ""));
  });
}

function validateName(rawName, existing, excludeId) {
  const name = normalizeName(rawName);
  if (!name) throw new ApiError(400, "empty_name", "请输入产品名称（模板名），不能为空。");
  if (name.length > MAX_NAME_LENGTH) {
    throw new ApiError(400, "name_too_long", `产品名称不能超过 ${MAX_NAME_LENGTH} 个字符。`);
  }
  const lowered = name.toLocaleLowerCase();
  const duplicated = existing.some(
    (item) => item.id !== excludeId && normalizeName(item.name).toLocaleLowerCase() === lowered
  );
  if (duplicated) {
    throw new ApiError(
      409,
      "duplicate_name",
      `模板「${name}」已存在。请载入该模板修改后更新，或换一个产品名称。`
    );
  }
  return name;
}

function templateIdFromPath(pathname) {
  if (!pathname.startsWith("/templates/")) return "";
  let raw = pathname.slice("/templates/".length);
  try {
    raw = decodeURIComponent(raw);
  } catch {
    throw new ApiError(400, "invalid_id", "模板标识格式不正确。");
  }
  if (!ID_PATTERN.test(raw)) throw new ApiError(400, "invalid_id", "模板标识格式不正确。");
  return raw;
}

async function handle(request, env) {
  const origin = allowedOrigin(request);
  if (origin === null) throw new ApiError(403, "origin_not_allowed", "该来源不允许访问云端模板。");
  const url = new URL(request.url);
  const pathname = url.pathname.replace(/\/+$/, "") || "/";
  const method = request.method.toUpperCase();

  if (method === "OPTIONS")
    return new Response(null, { status: 204, headers: corsHeaders(origin) });
  if (pathname === "/health" && method === "GET") {
    return json(
      { ok: true, service: "shein-price-template-api", time: new Date().toISOString() },
      200,
      origin
    );
  }

  if (!env.TEMPLATES) throw new ApiError(500, "kv_not_configured", "云端模板存储未绑定。");
  authorize(request, env);

  if (pathname === "/templates" && method === "GET") {
    return json({ ok: true, templates: await listTemplates(env) }, 200, origin);
  }

  if (pathname === "/templates" && method === "POST") {
    const body = await readJson(request);
    const existing = await listTemplates(env);
    const name = validateName(body.name, existing);
    const proposedId = typeof body.id === "string" ? body.id.trim() : "";
    const id = proposedId || crypto.randomUUID();
    if (!ID_PATTERN.test(id)) throw new ApiError(400, "invalid_id", "模板标识格式不正确。");
    if (existing.some((item) => item.id === id)) {
      throw new ApiError(409, "duplicate_id", "模板标识重复，请重试。");
    }
    const now = new Date().toISOString();
    const template = {
      id,
      name,
      values: cleanValues(body.values),
      createdAt: now,
      updatedAt: now,
      revision: 1,
    };
    await env.TEMPLATES.put(KEY_PREFIX + id, JSON.stringify(template));
    return json({ ok: true, template }, 201, origin);
  }

  const id = templateIdFromPath(pathname);
  if (!id) throw new ApiError(404, "not_found", "接口不存在。");
  const key = KEY_PREFIX + id;

  if (method === "GET") {
    const template = await env.TEMPLATES.get(key, "json");
    if (!template) throw new ApiError(404, "not_found", "未找到该产品模板，可能已被其他人删除。");
    return json({ ok: true, template }, 200, origin);
  }

  if (method === "PUT") {
    const body = await readJson(request);
    const existing = await env.TEMPLATES.get(key, "json");
    if (!existing) {
      throw new ApiError(
        404,
        "not_found",
        "未找到该产品模板，可能已被其他人删除，请刷新模板列表。"
      );
    }
    if (
      body.expectedRevision !== undefined &&
      body.expectedRevision !== null &&
      Number(body.expectedRevision) !== existing.revision
    ) {
      throw new ApiError(
        409,
        "revision_conflict",
        `该模板已被其他人更新为第${existing.revision}版，请刷新模板列表后重试。`,
        { template: existing }
      );
    }
    const updated = {
      ...existing,
      values: cleanValues(body.values),
      updatedAt: new Date().toISOString(),
      revision: existing.revision + 1,
    };
    await env.TEMPLATES.put(key, JSON.stringify(updated));
    return json({ ok: true, template: updated }, 200, origin);
  }

  if (method === "DELETE") {
    await env.TEMPLATES.delete(key);
    return json({ ok: true, id }, 200, origin);
  }

  throw new ApiError(405, "method_not_allowed", "不支持的请求方法。");
}

export default {
  async fetch(request, env) {
    const origin = allowedOrigin(request);
    try {
      return await handle(request, env);
    } catch (error) {
      if (error instanceof ApiError) {
        return json(
          { ok: false, code: error.code, message: error.message, ...error.extra },
          error.status,
          origin === null ? "" : origin
        );
      }
      console.error("price-template-api error", error);
      return json(
        { ok: false, code: "internal_error", message: "云端模板服务暂时异常，请稍后再试。" },
        500,
        origin === null ? "" : origin
      );
    }
  },
};
