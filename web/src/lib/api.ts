import type { ModelInfo, ProviderErrorInfo, PublicConfig } from "./types";
import { keys } from "./storage";

export const WORKSPACE_KEY_ID = "__workspace";

export class ApiError extends Error {
  status: number;
  info?: ProviderErrorInfo;
  constructor(status: number, message: string, info?: ProviderErrorInfo) {
    super(message);
    this.status = status;
    this.info = info;
  }
}

function headers(providerId?: string): HeadersInit {
  const h: Record<string, string> = { "Content-Type": "application/json" };
  const ws = keys.get(WORKSPACE_KEY_ID);
  if (ws) h["X-API-Key"] = ws;
  if (providerId) {
    const k = keys.get(providerId);
    if (k) h["X-Provider-Key"] = k;
  }
  return h;
}

async function errorFrom(res: Response): Promise<ApiError> {
  let detail: unknown;
  try {
    detail = (await res.json()).detail;
  } catch {
    detail = res.statusText;
  }
  if (detail && typeof detail === "object" && "message" in (detail as object)) {
    const info = detail as ProviderErrorInfo;
    return new ApiError(res.status, info.message, info);
  }
  if (Array.isArray(detail)) return new ApiError(res.status, "The request was not valid.");
  const text = typeof detail === "string" ? detail : `Request failed (${res.status})`;
  if (res.status === 401) return new ApiError(401, "Add a valid workspace access key in Settings.");
  return new ApiError(res.status, text);
}

async function request<T>(path: string, init: RequestInit = {}, providerId?: string): Promise<T> {
  const res = await fetch(path, { ...init, headers: { ...headers(providerId), ...(init.headers || {}) } });
  if (!res.ok) throw await errorFrom(res);
  return (await res.json()) as T;
}

export const api = {
  config: () => request<PublicConfig>("/api/config"),
  me: () => request<{ name: string; role: "user" | "reviewer" }>("/api/me"),
  models: (provider: string, baseUrl?: string) =>
    request<{ models: ModelInfo[]; source: string; warning?: string }>(
      `/api/providers/${encodeURIComponent(provider)}/models`,
      { method: "POST", body: JSON.stringify({ base_url: baseUrl || null }) },
      provider,
    ),
  testKey: (provider: string, baseUrl?: string, model?: string) =>
    request<{ ok: boolean; models?: number | null; error?: ProviderErrorInfo; latency_ms: number }>(
      `/api/providers/${encodeURIComponent(provider)}/test`,
      { method: "POST", body: JSON.stringify({ base_url: baseUrl || null, model: model || null }) },
      provider,
    ),
  reviews: (status = "pending") => request<ReviewItem[]>(`/api/reviews?status=${status}`),
  review: (id: number) => request<ReviewItem>(`/api/reviews/${id}`),
  decide: (id: number, action: "approve" | "edit" | "reject", edited?: string, reason?: string) =>
    request<ReviewItem>(`/api/reviews/${id}/decision`, {
      method: "POST",
      body: JSON.stringify({ action, edited_response: edited ?? null, reason: reason ?? null }),
    }),
  feedback: (id: number, label: "up" | "down", corrected?: string) =>
    request<ReviewItem>(`/api/reviews/${id}/feedback`, { method: "POST", body: JSON.stringify({ label, corrected_intent: corrected || null }) }),
  intents: () => request<{ name: string; description: string; risk_level: string; side_effects: boolean }[]>("/api/intents"),
  metrics: () => request<Record<string, unknown>>("/api/metrics"),
  auditVerify: () => request<{ ok: boolean; rows: number; first_bad_id: number | null; message: string }>("/api/audit/verify"),
};

export interface ReviewItem {
  id: number;
  ts: string;
  request_id: string;
  reasons: string[];
  status: string;
  proposed: {
    message?: string;
    actions?: { type: string; payload: Record<string, unknown> }[];
    intents?: string[];
    confidence?: number;
    route?: string;
    redacted_input?: string;
    assumptions?: string[];
    channel?: string;
    guard?: { injection_score?: number; pii_redacted?: string[]; injection_rules?: string[] };
  };
  reviewer_id?: string | null;
  decision_reason?: string | null;
  final_response?: string | null;
  decided_ts?: string | null;
  label_feedback?: string | null;
  corrected_intent?: string | null;
}

export type ChatEvent =
  | { event: "meta"; data: import("./types").Meta }
  | { event: "clarify"; data: import("./types").Clarify }
  | { event: "approval"; data: import("./types").Approval }
  | { event: "delta"; data: { text: string } }
  | { event: "replace"; data: { text: string; reason: "withheld" | "pii_redacted" } }
  | { event: "usage"; data: import("./types").UsageInfo }
  | { event: "error"; data: ProviderErrorInfo }
  | { event: "done"; data: { status: string; request_id?: string; review_id?: number | null; error?: string | null } };

/** Parse a text/event-stream body into events. Exported for tests. */
export function parseSSE(buffer: string): { events: ChatEvent[]; rest: string } {
  const events: ChatEvent[] = [];
  const blocks = buffer.split(/\r?\n\r?\n/);
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let name = "message";
    const data: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) name = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (!data.length) continue;
    try {
      events.push({ event: name, data: JSON.parse(data.join("\n")) } as ChatEvent);
    } catch {
      /* ignore malformed event */
    }
  }
  return { events, rest };
}

export interface ChatPayload {
  messages: { role: "user" | "assistant"; content: string; intents?: string[] }[];
  conversation_id?: string;
  provider: string;
  model: string;
  router_model?: string | null;
  base_url?: string | null;
  redact_pii: boolean;
  max_tokens?: number;
}

export async function streamChat(payload: ChatPayload, onEvent: (e: ChatEvent) => void, signal: AbortSignal): Promise<void> {
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: headers(payload.provider),
    body: JSON.stringify(payload),
    signal,
  });
  if (!res.ok || !res.body) throw await errorFrom(res);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const { events, rest } = parseSSE(buf);
    buf = rest;
    events.forEach(onEvent);
  }
  if (buf.trim()) parseSSE(buf + "\n\n").events.forEach(onEvent);
}
