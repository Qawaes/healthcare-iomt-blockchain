import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import {
  clearSession,
  establishSession,
  getSessionSnapshot,
  routeAccess,
  startChallenge,
} from "../src/auth/session.js";
import { beginAuthentication, completeAuthentication } from "../src/services/auth.js";
import { getNotifications, getPatients } from "../src/services/api.js";

const originalFetch = globalThis.fetch;

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  clearSession();
});

afterEach(() => {
  clearSession();
  globalThis.fetch = originalFetch;
});

test("password login creates only a TOTP challenge; successful verification establishes session", async () => {
  const requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    if (String(url).endsWith("/auth/login")) {
      return jsonResponse({
        challenge_token: "synthetic-challenge",
        challenge_type: "totp",
        expires_in: 180,
        role: "doctor",
      });
    }
    if (String(url).endsWith("/auth/totp/verify")) {
      return jsonResponse({
        access_token: "synthetic-access-token",
        token_type: "bearer",
        expires_in: 900,
        role: "doctor",
      });
    }
    return jsonResponse([{ patient_id: "synthetic-patient" }]);
  };

  await beginAuthentication("synthetic-user", "synthetic-password");
  assert.equal(getSessionSnapshot().accessToken, null);
  assert.equal(getSessionSnapshot().challengeToken, "synthetic-challenge");
  assert.equal(new Headers(requests[0].options.headers).has("Authorization"), false);

  await completeAuthentication("123456");
  assert.equal(getSessionSnapshot().challengeToken, null);
  assert.equal(getSessionSnapshot().accessToken, "synthetic-access-token");
  assert.equal(new Headers(requests[1].options.headers).has("Authorization"), false);

  await getPatients();
  assert.equal(
    new Headers(requests[2].options.headers).get("Authorization"),
    "Bearer synthetic-access-token",
  );
  assert.equal(JSON.parse(requests[0].options.body).password, "synthetic-password");
  assert.equal(JSON.parse(requests[1].options.body).challenge_token, "synthetic-challenge");
  assert.equal(JSON.parse(requests[1].options.body).code, "123456");
});

test("an invalid or expired TOTP challenge never establishes an access token", async () => {
  globalThis.fetch = async () => jsonResponse({ detail: "Invalid or expired challenge." }, 401);
  startChallenge("synthetic-challenge", 60, "totp");

  await assert.rejects(completeAuthentication("000000"), { status: 401 });
  assert.equal(getSessionSnapshot().accessToken, null);
});

test("the local challenge expiry clears its token and returns the user to password sign-in", async () => {
  startChallenge("synthetic-challenge", 0.001, "totp");
  await new Promise((resolve) => setTimeout(resolve, 10));

  assert.equal(getSessionSnapshot().challengeToken, null);
  assert.equal(getSessionSnapshot().challengeExpired, true);
  assert.equal(getSessionSnapshot().accessToken, null);
});

test("failed login, rate limiting, and network errors do not create an authenticated session", async (t) => {
  const cases = [
    ["invalid credentials", 401],
    ["rate limited", 429],
  ];
  for (const [label, status] of cases) {
    await t.test(label, async () => {
      globalThis.fetch = async () => jsonResponse({ detail: "Authentication failed." }, status);
      await assert.rejects(beginAuthentication("synthetic-user", "synthetic-password"));
      assert.equal(getSessionSnapshot().accessToken, null);
      assert.equal(getSessionSnapshot().challengeToken, null);
    });
  }
  await t.test("network failure", async () => {
    globalThis.fetch = async () => {
      throw new Error("synthetic network failure");
    };
    await assert.rejects(beginAuthentication("synthetic-user", "synthetic-password"));
    assert.equal(getSessionSnapshot().accessToken, null);
    assert.equal(getSessionSnapshot().challengeToken, null);
  });
});

test("an expired session is cleared and protected requests do not reach the API", async () => {
  establishSession("synthetic-access-token", 0.001, "doctor");
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(getSessionSnapshot().accessToken, null);
  assert.equal(routeAccess(getSessionSnapshot()), "login");

  let called = false;
  globalThis.fetch = async () => {
    called = true;
    return jsonResponse([]);
  };
  await assert.rejects(getPatients(), { status: 401 });
  assert.equal(called, false);
});

test("a protected-request 401 clears the session", async () => {
  establishSession("synthetic-access-token", 60, "doctor");
  globalThis.fetch = async () => jsonResponse({ detail: "Unauthorized." }, 401);

  await assert.rejects(getPatients(), { status: 401 });
  assert.equal(getSessionSnapshot().accessToken, null);
  assert.equal(routeAccess(getSessionSnapshot()), "login");
});

test("an endpoint-specific 403 preserves the session and leaves other routes usable", async () => {
  establishSession("synthetic-access-token", 60, "worker");
  globalThis.fetch = async (url) => {
    if (String(url).endsWith("/patients")) {
      return jsonResponse({ detail: "Insufficient permissions." }, 403);
    }
    return jsonResponse([]);
  };

  await assert.rejects(getPatients(), { status: 403 });
  assert.equal(getSessionSnapshot().accessToken, "synthetic-access-token");
  assert.equal(routeAccess(getSessionSnapshot()), "allowed");
  assert.deepEqual(await getNotifications(), []);
  assert.equal(getSessionSnapshot().accessToken, "synthetic-access-token");
});

test("protected routes direct unauthenticated sessions to login", () => {
  assert.equal(routeAccess(getSessionSnapshot()), "login");
});

test("logout clears the access token and challenge", async () => {
  startChallenge("synthetic-challenge", 60, "totp");
  assert.equal(getSessionSnapshot().challengeToken, "synthetic-challenge");

  establishSession("synthetic-access-token", 60, "doctor");

  clearSession();
  assert.equal(getSessionSnapshot().accessToken, null);
  assert.equal(getSessionSnapshot().challengeToken, null);
  assert.equal(routeAccess(getSessionSnapshot()), "login");

  let called = false;
  globalThis.fetch = async () => {
    called = true;
    return jsonResponse([{ patient_id: "synthetic-patient" }]);
  };
  await assert.rejects(getPatients(), { status: 401 });
  assert.equal(called, false);
});
