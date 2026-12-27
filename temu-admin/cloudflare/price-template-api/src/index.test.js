/** Worker API 本地自检（无需联网/无需 wrangler）：node --test .../src/index.test.js */
import { test } from "node:test";
import assert from "node:assert/strict";

import worker from "./index.js";

class MemoryKV {
  constructor() {
    this.map = new Map();
  }
  async get(key, type) {
    const raw = this.map.get(key);
    if (raw === undefined) return null;
    return type === "json" ? JSON.parse(raw) : raw;
  }
  async put(key, value) {
    this.map.set(key, value);
  }
  async delete(key) {
    this.map.delete(key);
  }
  async list({ prefix = "", cursor } = {}) {
    const keys = [...this.map.keys()]
      .filter((k) => k.startsWith(prefix))
      .sort()
      .map((name) => ({ name }));
    return { keys, list_complete: true, cursor: undefined, ...(cursor ? {} : {}) };
  }
}

const TOKEN = "test-token";
const ORIGIN = "https://mgltemu.us.ci";

function makeEnv() {
  return { TEMPLATES: new MemoryKV(), API_TOKEN: TOKEN };
}

async function call(env, method, path, { body, origin = ORIGIN, token = TOKEN } = {}) {
  const headers = {};
  if (origin) headers.Origin = origin;
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const request = new Request(`https://api.example.workers.dev${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const res = await worker.fetch(request, env);
  const text = await res.text();
  return { res, data: text ? JSON.parse(text) : null };
}

test("health 无需认证；模板接口未带/带错令牌返回401", async () => {
  const env = makeEnv();
  const health = await call(env, "GET", "/health", { token: "", origin: "" });
  assert.equal(health.res.status, 200);
  assert.equal(health.data.ok, true);

  const noToken = await call(env, "GET", "/templates", { token: "" });
  assert.equal(noToken.res.status, 401);
  assert.equal(noToken.data.code, "unauthorized");
  assert.equal((await call(env, "GET", "/templates", { token: "wrong-token" })).res.status, 401);
});

test("CORS：信任站点和本地开发源放行，陌生来源拒绝", async () => {
  const env = makeEnv();
  const preflight = await call(env, "OPTIONS", "/templates", { token: "" });
  assert.equal(preflight.res.status, 204);
  assert.equal(preflight.res.headers.get("Access-Control-Allow-Origin"), ORIGIN);
  assert.match(preflight.res.headers.get("Access-Control-Allow-Methods"), /POST/);

  const local = await call(env, "OPTIONS", "/templates", {
    token: "",
    origin: "http://localhost:3000",
  });
  assert.equal(local.res.status, 204);
  assert.equal(local.res.headers.get("Access-Control-Allow-Origin"), "http://localhost:3000");

  const evil = await call(env, "GET", "/templates", { origin: "https://evil.example" });
  assert.equal(evil.res.status, 403);
  assert.equal(evil.data.code, "origin_not_allowed");
});

test("云端 CRUD：新建、列表、更新版本递增、rev冲突、删除", async () => {
  const env = makeEnv();
  const empty = await call(env, "GET", "/templates");
  assert.equal(empty.res.status, 200);
  assert.deepEqual(empty.data.templates, []);

  const created = await call(env, "POST", "/templates", {
    body: {
      name: "  102105-3件套  ",
      values: { originalDeclaredPrice: "20.16", targetRoiPercent: "24" },
    },
  });
  assert.equal(created.res.status, 201);
  assert.equal(created.data.template.name, "102105-3件套");
  assert.equal(created.data.template.revision, 1);
  const id = created.data.template.id;
  assert.ok(id);

  const list = await call(env, "GET", "/templates");
  assert.equal(list.data.templates.length, 1);
  assert.equal(list.data.templates[0].values.originalFrontPrice, undefined);
  assert.equal(list.data.templates[0].values.originalDeclaredPrice, "20.16");

  const updated = await call(env, "PUT", `/templates/${encodeURIComponent(id)}`, {
    body: {
      expectedRevision: 1,
      values: { originalDeclaredPrice: "20.16", benchmarkFrontPrice: "16.8" },
    },
  });
  assert.equal(updated.res.status, 200);
  assert.equal(updated.data.template.id, id);
  assert.equal(updated.data.template.name, "102105-3件套");
  assert.equal(updated.data.template.revision, 2);
  assert.equal(updated.data.template.createdAt, created.data.template.createdAt);
  assert.equal(updated.data.template.values.benchmarkFrontPrice, "16.8");

  const conflict = await call(env, "PUT", `/templates/${encodeURIComponent(id)}`, {
    body: { expectedRevision: 1, values: { benchmarkFrontPrice: "99" } },
  });
  assert.equal(conflict.res.status, 409);
  assert.equal(conflict.data.code, "revision_conflict");
  assert.equal(conflict.data.template.revision, 2, "冲突时返回服务端最新模板供客户端刷新");

  const removed = await call(env, "DELETE", `/templates/${encodeURIComponent(id)}`);
  assert.equal(removed.res.status, 200);
  assert.equal(removed.data.ok, true);
  assert.equal((await call(env, "GET", `/templates/${encodeURIComponent(id)}`)).res.status, 404);

  const after = await call(env, "GET", "/templates");
  assert.deepEqual(after.data.templates, []);
});

test("重名校验：trim/大小写后同名返回409，且不覆盖旧模板", async () => {
  const env = makeEnv();
  const first = await call(env, "POST", "/templates", {
    body: { name: "102105-3件套", values: { originalDeclaredPrice: "20.16" } },
  });
  const dup = await call(env, "POST", "/templates", {
    body: { name: "  102105-3件套  ", values: { originalDeclaredPrice: "18.40" } },
  });
  assert.equal(dup.res.status, 409);
  assert.equal(dup.data.code, "duplicate_name");
  assert.match(dup.data.message, /已存在/);

  const list = await call(env, "GET", "/templates");
  assert.equal(list.data.templates.length, 1);
  assert.equal(list.data.templates[0].values.originalDeclaredPrice, "20.16");

  const english = await call(env, "POST", "/templates", { body: { name: "Style A", values: {} } });
  assert.equal(english.res.status, 201);
  const dupEnglish = await call(env, "POST", "/templates", {
    body: { name: " style a ", values: {} },
  });
  assert.equal(dupEnglish.res.status, 409);
  assert.equal(first.res.status, 201);
});

test("输入校验：空名称/超长/非法 values/非JSON 都明确返回错误", async () => {
  const env = makeEnv();
  const empty = await call(env, "POST", "/templates", { body: { name: "   ", values: {} } });
  assert.equal(empty.res.status, 400);
  assert.equal(empty.data.code, "empty_name");

  const long = await call(env, "POST", "/templates", {
    body: { name: "x".repeat(61), values: {} },
  });
  assert.equal(long.res.status, 400);
  assert.equal(long.data.code, "name_too_long");

  const badValues = await call(env, "POST", "/templates", {
    body: { name: "坏参数", values: { originalDeclaredPrice: 20.16 } },
  });
  assert.equal(badValues.res.status, 400);
  assert.equal(badValues.data.code, "invalid_values");

  const badId = await call(env, "PUT", "/templates/..%2Fsecret", { body: { values: {} } });
  assert.equal(badId.res.status, 400);
  assert.equal(badId.data.code, "invalid_id");

  const badMethod = await call(env, "PATCH", "/templates/abc", { body: {} });
  assert.equal(badMethod.res.status, 405);
});
