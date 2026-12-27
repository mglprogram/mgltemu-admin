/**
 * 产品模板云端 API 客户端（Cloudflare Worker + KV）
 *
 * 前端只读取 VITE_TEMPLATE_API_URL / VITE_TEMPLATE_API_TOKEN；
 * token 放在构建机 .env.*.local（Git 忽略），不会提交到仓库。
 */
import type { SavedTemplate } from "./templates";

export interface TemplateApiConfig {
  baseUrl: string;
  token: string;
}

export type TemplateApiErrorCode =
  | "unauthorized"
  | "network_error"
  | "invalid_response"
  | "duplicate_name"
  | "duplicate_id"
  | "not_found"
  | "revision_conflict"
  | "invalid_values"
  | "empty_name"
  | "name_too_long"
  | string;

export type TemplateApiResult<T> =
  | { ok: true; value: T }
  | {
      ok: false;
      status: number;
      code: TemplateApiErrorCode;
      message: string;
      /** revision_conflict 时服务端返回的最新模板。 */
      template?: SavedTemplate;
    };

type FetchLike = typeof fetch;

export function getTemplateApiConfig(env: Record<string, unknown>): TemplateApiConfig | null {
  const baseUrl = String(env.VITE_TEMPLATE_API_URL || "")
    .trim()
    .replace(/\/+$/, "");
  const token = String(env.VITE_TEMPLATE_API_TOKEN || "").trim();
  if (!baseUrl || !token) return null;
  return { baseUrl, token };
}

async function request<T>(
  config: TemplateApiConfig,
  path: string,
  init: RequestInit,
  fetchImpl: FetchLike
): Promise<TemplateApiResult<T>> {
  let response: Response;
  try {
    response = await fetchImpl(`${config.baseUrl}${path}`, {
      ...init,
      headers: {
        Authorization: `Bearer ${config.token}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(init.headers || {}),
      },
    });
  } catch {
    return {
      ok: false,
      status: 0,
      code: "network_error",
      message: "无法连接云端模板服务，请检查网络后重试。",
    };
  }

  let payload: Record<string, unknown> | null;
  try {
    const text = await response.text();
    payload = text ? (JSON.parse(text) as Record<string, unknown>) : null;
  } catch {
    payload = null;
  }

  if (!response.ok || !payload || payload.ok !== true) {
    return {
      ok: false,
      status: response.status,
      code: typeof payload?.code === "string" ? payload.code : "request_failed",
      message:
        typeof payload?.message === "string"
          ? payload.message
          : `云端模板服务请求失败（HTTP ${response.status}）。`,
      template:
        payload?.template && typeof payload.template === "object"
          ? (payload.template as SavedTemplate)
          : undefined,
    };
  }
  return { ok: true, value: payload as T };
}

export async function listCloudTemplates(
  config: TemplateApiConfig,
  fetchImpl: FetchLike = fetch
): Promise<TemplateApiResult<SavedTemplate[]>> {
  const res = await request<{ ok: true; templates: SavedTemplate[] }>(
    config,
    "/templates",
    { method: "GET" },
    fetchImpl
  );
  if (!res.ok) return res;
  if (!Array.isArray(res.value.templates)) {
    return {
      ok: false,
      status: 502,
      code: "invalid_response",
      message: "云端模板列表格式异常，请稍后重试。",
    };
  }
  return { ok: true, value: res.value.templates };
}

export async function createCloudTemplate(
  config: TemplateApiConfig,
  name: string,
  values: Record<string, string>,
  fetchImpl: FetchLike = fetch
): Promise<TemplateApiResult<SavedTemplate>> {
  const res = await request<{ ok: true; template: SavedTemplate }>(
    config,
    "/templates",
    { method: "POST", body: JSON.stringify({ name, values }) },
    fetchImpl
  );
  return res.ok ? { ok: true, value: res.value.template } : res;
}

export async function updateCloudTemplate(
  config: TemplateApiConfig,
  id: string,
  values: Record<string, string>,
  expectedRevision: number,
  fetchImpl: FetchLike = fetch
): Promise<TemplateApiResult<SavedTemplate>> {
  const res = await request<{ ok: true; template: SavedTemplate }>(
    config,
    `/templates/${encodeURIComponent(id)}`,
    {
      method: "PUT",
      body: JSON.stringify({ values, expectedRevision }),
    },
    fetchImpl
  );
  return res.ok ? { ok: true, value: res.value.template } : res;
}

export async function deleteCloudTemplate(
  config: TemplateApiConfig,
  id: string,
  fetchImpl: FetchLike = fetch
): Promise<TemplateApiResult<string>> {
  const res = await request<{ ok: true; id: string }>(
    config,
    `/templates/${encodeURIComponent(id)}`,
    { method: "DELETE" },
    fetchImpl
  );
  return res.ok ? { ok: true, value: res.value.id || id } : res;
}
