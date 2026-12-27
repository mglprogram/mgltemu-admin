/** 云端模板 API 客户端自检：node --test src/views/shein/price-calculator/templateApi.test.ts */
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  createCloudTemplate,
  deleteCloudTemplate,
  getTemplateApiConfig,
  listCloudTemplates,
  updateCloudTemplate,
} from "./templateApi.ts";

const cfg = { baseUrl: "https://api.example.test", token: "secret-token" };
const tpl = {
  id: "tpl-1",
  name: "102105-3件套",
  values: { originalDeclaredPrice: "20.16" },
  createdAt: "2026-12-27T02:00:00.000Z",
  updatedAt: "2026-12-27T02:00:00.000Z",
  revision: 1,
};

type Capture = { url?: string; init?: RequestInit };
function mockFetch(
  handler: (url: string, init: RequestInit) => Response | Promise<Response>,
  capture: Capture = {}
): typeof fetch {
  const impl = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    capture.url = String(input);
    capture.init = init;
    return handler(String(input), init || {});
  };
  return impl as typeof fetch;
}

const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

test("配置读取：URL 去尾部斜杠，缺任一值返回 null，不打印令牌", () => {
  assert.deepEqual(
    getTemplateApiConfig({
      VITE_TEMPLATE_API_URL: "https://api.example.test/",
      VITE_TEMPLATE_API_TOKEN: "abc",
    }),
    {
      baseUrl: "https://api.example.test",
      token: "abc",
    }
  );
  assert.equal(getTemplateApiConfig({ VITE_TEMPLATE_API_URL: "https://api.example.test/" }), null);
  assert.equal(getTemplateApiConfig({ VITE_TEMPLATE_API_TOKEN: "abc" }), null);
});

test("云端拉取列表：带 Bearer 令牌，无 Content-Type 无关；返回模板数组", async () => {
  const cap: Capture = {};
  const result = await listCloudTemplates(
    cfg,
    mockFetch(() => jsonResponse({ ok: true, templates: [tpl] }), cap)
  );
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(result.value, [tpl]);
  assert.equal(cap.url, "https://api.example.test/templates");
  assert.equal(cap.init?.method, "GET");
  assert.equal((cap.init?.headers as Record<string, string>).Authorization, "Bearer secret-token");
});

test("错误映射：401/409冲突/网络失败均返回结构化提示，不抛异常", async () => {
  const unauthorized = await listCloudTemplates(
    cfg,
    mockFetch(() =>
      jsonResponse({ ok: false, code: "unauthorized", message: "云端模板访问未授权" }, 401)
    )
  );
  assert.equal(unauthorized.ok, false);
  if (!unauthorized.ok) {
    assert.equal(unauthorized.status, 401);
    assert.equal(unauthorized.code, "unauthorized");
    assert.match(unauthorized.message, /未授权/);
  }

  const conflictTemplate = { ...tpl, revision: 3 };
  const conflict = await updateCloudTemplate(
    cfg,
    "tpl-1",
    { benchmarkFrontPrice: "16.8" },
    1,
    mockFetch(() =>
      jsonResponse(
        {
          ok: false,
          code: "revision_conflict",
          message: "已被其他人更新为第3版",
          template: conflictTemplate,
        },
        409
      )
    )
  );
  assert.equal(conflict.ok, false);
  if (!conflict.ok) {
    assert.equal(conflict.code, "revision_conflict");
    assert.equal(conflict.template?.revision, 3);
  }

  const network = await listCloudTemplates(cfg, (async () => {
    throw new TypeError("fetch failed");
  }) as typeof fetch);
  assert.equal(network.ok, false);
  if (!network.ok) {
    assert.equal(network.status, 0);
    assert.equal(network.code, "network_error");
    assert.match(network.message, /无法连接云端模板服务/);
  }
});

test("新建/更新/删除请求：方法、路径、JSON body、expectedRevision 正确", async () => {
  const created: Capture = {};
  const createRes = await createCloudTemplate(
    cfg,
    "新产品",
    { originalDeclaredPrice: "20.16" },
    mockFetch(() => jsonResponse({ ok: true, template: { ...tpl, name: "新产品" } }, 201), created)
  );
  assert.equal(createRes.ok, true);
  assert.equal(created.init?.method, "POST");
  assert.deepEqual(JSON.parse(String(created.init?.body)), {
    name: "新产品",
    values: { originalDeclaredPrice: "20.16" },
  });
  assert.match(
    String((created.init?.headers as Record<string, string>)["Content-Type"]),
    /application\/json/
  );

  const updated: Capture = {};
  const updateRes = await updateCloudTemplate(
    cfg,
    "id with/slash",
    { benchmarkFrontPrice: "16.8" },
    2,
    mockFetch(() => jsonResponse({ ok: true, template: { ...tpl, revision: 3 } }), updated)
  );
  assert.equal(updateRes.ok, true);
  assert.equal(updated.url, "https://api.example.test/templates/id%20with%2Fslash");
  assert.equal(updated.init?.method, "PUT");
  assert.deepEqual(JSON.parse(String(updated.init?.body)), {
    values: { benchmarkFrontPrice: "16.8" },
    expectedRevision: 2,
  });

  const removed: Capture = {};
  const deleteRes = await deleteCloudTemplate(
    cfg,
    "tpl-1",
    mockFetch(() => jsonResponse({ ok: true, id: "tpl-1" }), removed)
  );
  assert.equal(deleteRes.ok, true);
  if (deleteRes.ok) assert.equal(deleteRes.value, "tpl-1");
  assert.equal(removed.init?.method, "DELETE");
  assert.equal(removed.url, "https://api.example.test/templates/tpl-1");
});
