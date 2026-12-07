const test = require("node:test");
const assert = require("node:assert/strict");

const { noteAuthFail, config, _state } = require("../src/auth");

test("relay-node authFails and deniedTokens are bounded", () => {
  const { authFails, deniedTokens, MAX_AUTH_FAIL_ENTRIES, MAX_DENIED_TOKENS } = _state;
  authFails.clear();
  deniedTokens.clear();

  for (let i = 0; i < MAX_AUTH_FAIL_ENTRIES + 50; i++) {
    noteAuthFail(`hash-fail-${i}`);
  }
  assert.ok(authFails.size <= MAX_AUTH_FAIL_ENTRIES);

  for (let i = 0; i < MAX_DENIED_TOKENS + 50; i++) {
    const h = `hash-deny-${i}`;
    for (let j = 0; j < config.authFailLimit; j++) {
      noteAuthFail(h);
    }
  }
  assert.ok(deniedTokens.size <= MAX_DENIED_TOKENS);
  authFails.clear();
  deniedTokens.clear();
});
