import { login, verifyTotp } from "./api.js";
import {
  clearChallenge,
  establishSession,
  getSessionSnapshot,
  startChallenge,
} from "../auth/session.js";

export async function beginAuthentication(username, password) {
  const result = await login(username, password);
  startChallenge(result?.challenge_token, result?.expires_in, result?.challenge_type);
}

export async function completeAuthentication(code) {
  const challenge = getSessionSnapshot();
  if (
    !challenge.challengeToken
    || !challenge.challengeExpiresAt
    || challenge.challengeExpiresAt <= Date.now()
  ) {
    clearChallenge();
    throw new Error("The authentication challenge has expired. Sign in again.");
  }

  const result = await verifyTotp(challenge.challengeToken, code);
  establishSession(result?.access_token, result?.expires_in, result?.role);
}
