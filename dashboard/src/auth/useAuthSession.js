import { useSyncExternalStore } from "react";
import { getSessionSnapshot, subscribeToSession } from "./session.js";

export function useAuthSession() {
  return useSyncExternalStore(subscribeToSession, getSessionSnapshot, getSessionSnapshot);
}
