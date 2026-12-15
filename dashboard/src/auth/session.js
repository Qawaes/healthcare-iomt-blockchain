const EMPTY_SESSION = Object.freeze({
  accessToken: null,
  expiresAt: null,
  role: null,
  challengeToken: null,
  challengeExpiresAt: null,
  challengeType: null,
  challengeExpired: false,
});

let snapshot = EMPTY_SESSION;
let accessExpiryTimer = null;
let challengeExpiryTimer = null;
const listeners = new Set();

function publish(nextSnapshot) {
  snapshot = Object.freeze(nextSnapshot);
  listeners.forEach((listener) => listener());
}

function clearTimers() {
  if (accessExpiryTimer !== null) clearTimeout(accessExpiryTimer);
  if (challengeExpiryTimer !== null) clearTimeout(challengeExpiryTimer);
  accessExpiryTimer = null;
  challengeExpiryTimer = null;
}

function scheduleExpiry(expiresAt, onExpire) {
  const checkExpiry = () => {
    const remaining = expiresAt - Date.now();
    if (remaining <= 0) {
      onExpire();
      return;
    }
    const timer = setTimeout(checkExpiry, Math.min(remaining, 2_147_000_000));
    if (onExpire === expireAccessSession) accessExpiryTimer = timer;
    else challengeExpiryTimer = timer;
  };
  checkExpiry();
}

function expireAccessSession() {
  clearSession();
}

function validExpiry(expiresIn) {
  return Number.isFinite(expiresIn) && expiresIn > 0;
}

export function getSessionSnapshot() {
  return snapshot;
}

export function subscribeToSession(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function startChallenge(challengeToken, expiresIn, challengeType = null) {
  if (typeof challengeToken !== "string" || !challengeToken || !validExpiry(expiresIn)) {
    throw new Error("The authentication challenge response was invalid.");
  }
  clearTimers();
  const challengeExpiresAt = Date.now() + expiresIn * 1000;
  publish({
    ...EMPTY_SESSION,
    challengeToken,
    challengeExpiresAt,
    challengeType,
  });
  scheduleExpiry(challengeExpiresAt, () => {
    if (snapshot.challengeExpiresAt === challengeExpiresAt) {
      publish({ ...EMPTY_SESSION, challengeExpired: true });
    }
  });
}

export function clearChallenge() {
  if (challengeExpiryTimer !== null) clearTimeout(challengeExpiryTimer);
  challengeExpiryTimer = null;
  publish({ ...snapshot, challengeToken: null, challengeExpiresAt: null, challengeType: null });
}

export function establishSession(accessToken, expiresIn, role = null) {
  if (typeof accessToken !== "string" || !accessToken || !validExpiry(expiresIn)) {
    throw new Error("The access-token response was invalid.");
  }
  clearTimers();
  const expiresAt = Date.now() + expiresIn * 1000;
  publish({
    ...EMPTY_SESSION,
    accessToken,
    expiresAt,
    role: typeof role === "string" ? role : null,
  });
  scheduleExpiry(expiresAt, expireAccessSession);
}

export function clearSession() {
  clearTimers();
  publish(EMPTY_SESSION);
}

export function expireSession() {
  clearSession();
}

export function isSessionActive(session = snapshot, now = Date.now()) {
  return Boolean(session.accessToken && session.expiresAt > now);
}

export function routeAccess(session = snapshot, now = Date.now()) {
  return isSessionActive(session, now) ? "allowed" : "login";
}
