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

test("pin/setup is blocked while armed or THIEF_ALERT active unless disarm pass verified", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const reg = await api(env, ctx, "POST", "/api/register", { body: { device_name: "laptop" } });
  const token = reg.json.token;

  assert.equal((await api(env, ctx, "POST", "/api/pin/setup", { token, body: { pin: "6969" } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/alert", { token, body: { alert_type: "THIEF_ALERT" } })).status, 200);

  // Thief with laptop token tries to overwrite alarm PIN and silence THIEF_ALERT
  const overwrite = await api(env, ctx, "POST", "/api/pin/setup", { token, body: { pin: "1234" } });
  assert.equal(overwrite.status, 403);
  assert.equal(overwrite.json.error, "locked_while_armed");

  const clearAttempt = await api(env, ctx, "POST", "/api/clear", { token, body: { gate_pin: "1234" } });
  assert.equal(clearAttempt.status, 403);
  assert.equal(clearAttempt.json.error, "origin_cannot_clear");

  // With disarm pass configured, pin change while armed still requires valid pass_code
  assert.equal((await api(env, ctx, "POST", "/api/pass/setup", { token, body: { pass_code: "owner-pass" } })).status, 200);
  const noPass = await api(env, ctx, "POST", "/api/pin/setup", { token, body: { pin: "1234" } });
  assert.equal(noPass.status, 401);
  const goodPass = await api(env, ctx, "POST", "/api/pin/setup", { token, body: { pin: "1234", pass_code: "owner-pass" } });
  assert.equal(goodPass.status, 200);
});

test("key/setup requires pass_code whenever disarm_hash is set and locks while armed", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const kp1 = await generateEcKeypair();
  const kp2 = await generateEcKeypair();
  const reg = await api(env, ctx, "POST", "/api/register", { body: { device_name: "laptop" } });
  const token = reg.json.token;

  // Pass-only account: attacker cannot enroll a rogue biometric key without pass_code
  assert.equal((await api(env, ctx, "POST", "/api/pass/setup", { token, body: { pass_code: "owner-pass" } })).status, 200);
  const rogueEnroll = await api(env, ctx, "POST", "/api/key/setup", { token, body: { public_key: kp1.pubB64 } });
  assert.equal(rogueEnroll.status, 401);
  assert.equal(rogueEnroll.json.error, "pass_required");

  const ownerEnroll = await api(env, ctx, "POST", "/api/key/setup", {
    token,
    body: { public_key: kp1.pubB64, pass_code: "owner-pass" },
  });
  assert.equal(ownerEnroll.status, 200);

  // Biometric-only account cannot have its key overwritten while armed
  const reg2 = await api(env, ctx, "POST", "/api/register", { body: { device_name: "phone2" } });
  const t2 = reg2.json.token;
  assert.equal((await api(env, ctx, "POST", "/api/key/setup", { token: t2, body: { public_key: kp1.pubB64 } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/arm", { token: t2, body: { armed: 1 } })).status, 200);
  const swapArmed = await api(env, ctx, "POST", "/api/key/setup", { token: t2, body: { public_key: kp2.pubB64 } });
  assert.equal(swapArmed.status, 403);
  assert.equal(swapArmed.json.error, "locked_while_armed");
});

test("hash comparisons use timingSafeEqual rather than ===", async () => {
  const src = fs.readFileSync(path.join(__dirname, "worker.js"), "utf8");
  assert.equal(/sha256\([^)]*\)\s*[!=]==/.test(src), false);
  assert.equal(/[!=]==\s*(?:await\s+)?sha256\(/.test(src), false);
  assert.equal(src.includes("timingSafeEqual(expectedHash, providedHash)"), true);

  const env = makeEnv();
  const ctx = makeCtx();
  const reg = await api(env, ctx, "POST", "/api/register", { body: { device_name: "laptop" } });
  const token = reg.json.token;
  assert.equal((await api(env, ctx, "POST", "/api/pin/setup", { token, body: { pin: "7788" } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/alert", { token, body: { alert_type: "THIEF_ALERT" } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/clear", { token, body: { gate_pin: "0000" } })).status, 403);
  assert.equal((await api(env, ctx, "POST", "/api/clear", { token, body: { gate_pin: "7788" } })).status, 200);
});

test("gate_pin and current_pass_code enforce D1 brute-force rate limit", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const reg = await api(env, ctx, "POST", "/api/register", { body: { device_name: "laptop" } });
  const token = reg.json.token;

  assert.equal((await api(env, ctx, "POST", "/api/pin/setup", { token, body: { pin: "9999" } })).status, 200);
  assert.equal((await api(env, ctx, "POST", "/api/alert", { token, body: { alert_type: "THIEF_ALERT" } })).status, 200);

  let pinLimited = false;
  for (let i = 0; i < 7; i++) {
    const r = await api(env, ctx, "POST", "/api/clear", { token, body: { gate_pin: `100${i}` } });
    if (r.status === 429) {
      pinLimited = true;
      break;
    }
    assert.equal(r.status, 403);
  }
  assert.equal(pinLimited, true, "expected gate_pin brute-force to hit 429");

  // current_pass_code rate limit
  assert.equal((await api(env, ctx, "POST", "/api/pass/setup", { token, body: { pass_code: "secret-1" } })).status, 200);
  let passLimited = false;
  for (let i = 0; i < 7; i++) {
    const r = await api(env, ctx, "POST", "/api/pass/setup", {
      token,
      body: { pass_code: "new-secret-2", current_pass_code: `wrong-${i}` },
    });
    if (r.status === 429) {
      passLimited = true;
      break;
    }
    assert.equal(r.status, 401);
  }
  assert.equal(passLimited, true, "expected current_pass_code brute-force to hit 429");
});

test("register and alert schedule ensureDailyStats on ctx.waitUntil instead of floating", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const reg = await api(env, ctx, "POST", "/api/register", { body: { device_name: "stats-test" } });
  assert.equal(reg.status, 200);
  assert.ok(ctx.pending.length >= 1, "expected ensureDailyStats scheduled on ctx.waitUntil in register");
  await ctx.drain();

  const alertRes = await api(env, ctx, "POST", "/api/alert", {
    token: reg.json.token,
    body: { alert_type: "BATTERY", battery_pct: 55, is_charging: false },
  });
  assert.equal(alertRes.status, 200);
  assert.ok(ctx.pending.length >= 1, "expected ensureDailyStats scheduled on ctx.waitUntil in alert");
  await ctx.drain();
});

test("adminAuth requires strict Bearer prefix", async () => {
  const env = makeEnv();
  const ctx = makeCtx();
  const login = await api(env, ctx, "POST", "/admin/login", {
    body: { admin_key: env.ADMIN_KEY },
  });
  assert.equal(login.status, 200);
  const sk = login.json.session_key;

  // Without "Bearer " prefix -> 401
  const bare = await api(env, ctx, "GET", "/admin/stats", {
    headers: { Authorization: sk },
  });
  assert.equal(bare.status, 401);

  const noSpace = await api(env, ctx, "GET", "/admin/stats", {
    headers: { Authorization: `Bearer${sk}` },
  });
  assert.equal(noSpace.status, 401);

  const valid = await api(env, ctx, "GET", "/admin/stats", { token: sk });
  assert.equal(valid.status, 200);
});

test("rogue token containment returns 403 denied and memory maps are bounded", async () => {
  const src = fs.readFileSync(path.join(__dirname, "worker.js"), "utf8");
  assert.equal(src.includes("MAX_AUTH_FAIL_ENTRIES"), true);
  assert.equal(src.includes("MAX_DENIED_TOKENS"), true);
  assert.equal(src.includes("MAX_RATE_BUCKETS"), true);

  const env = makeEnv();
  const ctx = makeCtx();
  const badToken = "rogue_" + "x".repeat(42);
  for (let i = 0; i < 49; i++) {
    const r = await api(env, ctx, "GET", "/api/poll", { token: badToken });
    assert.equal(r.status, 401);
  }
  // 50th triggers containment; 51st is answered 403 from deniedTokens without DB hit
  assert.equal((await api(env, ctx, "GET", "/api/poll", { token: badToken })).status, 401);
  const denied = await api(env, ctx, "GET", "/api/poll", { token: badToken });
  assert.equal(denied.status, 403);
  assert.equal(denied.json.error, "denied");
});
