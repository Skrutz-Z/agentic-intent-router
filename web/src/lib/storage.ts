/**
 * Everything here lives in the browser only. Provider keys are never sent to our server for
 * storage: they go out per request in a header and are discarded by the server afterwards.
 *
 * Keys: sessionStorage by default (cleared when the tab closes). "Remember on this device"
 * moves them to localStorage, which persists and is readable by any script on this origin.
 */
import type { Conversation, Settings } from "./types";

const KEY_PREFIX = "sb.key.";
const SETTINGS = "sb.settings";
const CHATS = "sb.chats";

export type KeyScope = "session" | "device";

function safe<T>(fn: () => T, fallback: T): T {
  try {
    return fn();
  } catch {
    return fallback;
  }
}

export const keys = {
  get(id: string): string {
    return safe(() => sessionStorage.getItem(KEY_PREFIX + id) ?? localStorage.getItem(KEY_PREFIX + id) ?? "", "");
  },
  scope(id: string): KeyScope {
    return safe(() => (localStorage.getItem(KEY_PREFIX + id) ? "device" : "session"), "session");
  },
  set(id: string, value: string, scope: KeyScope): void {
    safe(() => {
      sessionStorage.removeItem(KEY_PREFIX + id);
      localStorage.removeItem(KEY_PREFIX + id);
      if (!value) return;
      (scope === "device" ? localStorage : sessionStorage).setItem(KEY_PREFIX + id, value);
    }, undefined);
  },
  clear(id: string): void {
    keys.set(id, "", "session");
  },
  clearAll(): void {
    safe(() => {
      for (const store of [sessionStorage, localStorage]) {
        Object.keys(store)
          .filter((k) => k.startsWith(KEY_PREFIX))
          .forEach((k) => store.removeItem(k));
      }
    }, undefined);
  },
};

export const DEFAULT_SETTINGS: Settings = {
  provider: "",
  model: "",
  routerModel: "",
  baseUrl: "",
  redactPii: true,
  showIntent: true,
  theme: "dark",
  maxTokens: 1024,
  background: "animated",
};

export function loadSettings(): Settings {
  return safe(() => ({ ...DEFAULT_SETTINGS, ...JSON.parse(localStorage.getItem(SETTINGS) || "{}") }), { ...DEFAULT_SETTINGS });
}

export function saveSettings(s: Settings): void {
  safe(() => localStorage.setItem(SETTINGS, JSON.stringify(s)), undefined);
  safe(() => localStorage.setItem("sb.theme", s.theme), undefined);
}

export function loadChats(): Conversation[] {
  return safe(() => {
    const raw = JSON.parse(localStorage.getItem(CHATS) || "[]") as Conversation[];
    return Array.isArray(raw) ? raw : [];
  }, []);
}

export function saveChats(chats: Conversation[]): void {
  // Drop transient streaming state before persisting.
  const clean = chats.map((c) => ({ ...c, messages: c.messages.map((m) => ({ ...m, streaming: false })) }));
  safe(() => localStorage.setItem(CHATS, JSON.stringify(clean)), undefined);
}
