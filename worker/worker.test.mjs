import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { DatabaseSync } from "node:sqlite";

import worker from "./worker.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SCHEMA_SQL = fs.readFileSync(path.join(__dirname, "schema.sql"), "utf8");

function makeDb() {
  const sqlite = new DatabaseSync(":memory:");
  sqlite.exec(SCHEMA_SQL);
  // Ensure columns/tables from post-v2.0 migrations exist in the test DB
  sqlite.exec(`
    ALTER TABLE users ADD COLUMN alarm_pin_hash TEXT;
    CREATE TABLE IF NOT EXISTS pair_fails (
      ip_window TEXT PRIMARY KEY,
      fails INTEGER DEFAULT 0,
      ts INTEGER DEFAULT 0
    );
  `);

  return {
    sqlite,
    prepare(sql) {
      let params = [];
      const stmt = sqlite.prepare(sql);
      return {
        bind(...args) {
          params = args;
          return this;
        },
        async first() {
          const row = stmt.get(...params);
          return row === undefined ? null : { ...row };
        },
        async all() {
          const rows = stmt.all(...params).map((r) => ({ ...r }));
          return { results: rows };
        },
        async run() {
          const res = stmt.run(...params);
          return {
            success: true,
            meta: {
              last_row_id: Number(res.lastInsertRowid || 0),
              changes: Number(res.changes || 0),
            },
          };
        },
      };
    },
  };
}

function makeR2() {
  const store = new Map();
  return {
    store,
    async put(key, value, opts = {}) {
      const buf = value instanceof Uint8Array ? value : new Uint8Array(value);
      store.set(key, {
        body: buf,
        httpMetadata: opts.httpMetadata || {},
        async arrayBuffer() {
          return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
        },
      });
    },
    async get(key) {
      return store.get(key) || null;
    },
    async delete(key) {
      store.delete(key);
    },
  };
}

function makeEnv(overrides = {}) {
  return {
    DB: makeDb(),
    SNAPSHOTS: makeR2(),
    ADMIN_KEY: "test-admin-secret-key-12345",
    RATE_LIMIT_ENABLED: "true",
    ...overrides,
  };
}

function makeCtx() {
  const pending = [];
  return {
    pending,
    waitUntil(p) {
      pending.push(Promise.resolve(p));
    },
    async drain() {
      await Promise.allSettled(pending.splice(0));
    },
  };
}

async function api(env, ctx, method, urlPath, { token, body, headers = {} } = {}) {
  const h = new Headers({
    "Content-Type": "application/json",
    "CF-Connecting-IP": "198.51.100.10",
    ...headers,
  });
  if (token) h.set("Authorization", `Bearer ${token}`);
  const req = new Request(`https://relay.example${urlPath}`, {
    method,
    headers: h,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const resp = await worker.fetch(req, env, ctx);
  const text = await resp.text();
  let json = null;
  try {
    json = JSON.parse(text);
  } catch {
    json = text;
  }
  return { status: resp.status, json, headers: resp.headers };
}

test("snapshot upload during active THIEF_ALERT succeeds and notifies via ctx.waitUntil", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const reg = await api(env, ctx, "POST", "/api/register", {
    body: { device_name: "laptop", platform: "Windows" },
  });
  assert.equal(reg.status, 200);
  const token = reg.json.token;

  const alertRes = await api(env, ctx, "POST", "/api/alert", {
    token,
    body: { alert_type: "THIEF_ALERT", battery_pct: 50, is_charging: false },
  });
  assert.equal(alertRes.status, 200);

  // Smallest valid JPEG header + bytes
  const jpegBytes = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10]);
  const b64 = Buffer.from(jpegBytes).toString("base64");
  const snapRes = await api(env, ctx, "POST", "/api/snapshot", {
    token,
    body: { image: b64 },
  });
  assert.equal(snapRes.status, 200);
  assert.equal(snapRes.json.ok, true);
  assert.ok(snapRes.json.snap_id > 0);
  assert.ok(ctx.pending.length >= 1, "expected Telegram notify scheduled on ctx.waitUntil");
  await ctx.drain();
});

async function generateEcKeypair() {
  const kp = await crypto.subtle.generateKey(
    { name: "ECDSA", namedCurve: "P-256" },
    true,
    ["sign", "verify"],
  );
  const spki = await crypto.subtle.exportKey("spki", kp.publicKey);
  const pubB64 = Buffer.from(spki).toString("base64");
  async function signChallenge(hex) {
    const bytes = new Uint8Array((hex.match(/.{2}/g) || []).map((h) => parseInt(h, 16)));
    const sig = await crypto.subtle.sign(
      { name: "ECDSA", hash: "SHA-256" },
      kp.privateKey,
      bytes,
    );
    return Buffer.from(sig).toString("base64");
  }
  return { pubB64, signChallenge };
}

test("biometric-only disarm rejects missing key_sig and preserves armed/alert state", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const { pubB64 } = await generateEcKeypair();
  const reg = await api(env, ctx, "POST", "/api/register", { body: { device_name: "phone" } });
  const token = reg.json.token;

  assert.equal((await api(env, ctx, "POST", "/api/key/setup", { token, body: { public_key: pubB64 } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/arm", { token, body: { armed: 1 } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/alert", { token, body: { alert_type: "THIEF_ALERT" } })).status, 200);

  const bypass = await api(env, ctx, "POST", "/api/arm", { token, body: { armed: 0 } });
  assert.equal(bypass.status, 401);
  assert.equal(bypass.json.error, "key_sig_required");

  const poll = await api(env, ctx, "GET", "/api/poll", { token });
  assert.equal(poll.json.armed, 1);
  assert.equal(poll.json.alert_active, 1);
});

test("mixed auth (both disarm_hash and disarm_pubkey) allows biometric key_sig disarm", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const { pubB64, signChallenge } = await generateEcKeypair();
  const reg = await api(env, ctx, "POST", "/api/register", { body: { device_name: "phone" } });
  const token = reg.json.token;

  assert.equal((await api(env, ctx, "POST", "/api/key/setup", { token, body: { public_key: pubB64 } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/pass/setup", { token, body: { pass_code: "backup-pass-1" } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/arm", { token, body: { armed: 1 } })).status, 200);

  const ch = await api(env, ctx, "GET", "/api/arm/challenge", { token });
  assert.equal(ch.status, 200);
  const sig = await signChallenge(ch.json.challenge);

  const disarmBio = await api(env, ctx, "POST", "/api/arm", { token, body: { armed: 0, key_sig: sig } });
  assert.equal(disarmBio.status, 200);
  assert.equal(disarmBio.json.armed, 0);

  // Backup pass still works too when armed again
  assert.equal((await api(env, ctx, "POST", "/api/arm", { token, body: { armed: 1 } })).status, 200);
  const disarmMissing = await api(env, ctx, "POST", "/api/arm", { token, body: { armed: 0 } });
  assert.equal(disarmMissing.status, 401);
  const disarmPass = await api(env, ctx, "POST", "/api/arm", { token, body: { armed: 0, pass_code: "backup-pass-1" } });
  assert.equal(disarmPass.status, 200);
});
