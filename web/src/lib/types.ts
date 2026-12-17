export type Role = "user" | "assistant";

export interface IntentInfo {
  name: string;
  label: string;
  confidence: number;
}

export interface Meta {
  request_id: string;
  conversation_id: string;
  intents: IntentInfo[];
  confidence: number;
  route: string;
  assumptions: string[];
  pii: { redacted: string[]; applied: boolean };
  status: string;
  router_model: string | null;
}

export interface Clarify {
  question: string;
  options: string[];
  missing: { intent: string; slot: string; description: string; suggestions: string[] }[];
}

export interface Approval {
  review_id: number | null;
  request_id: string;
  reasons: string[];
  actions: { type: string; payload: Record<string, unknown> }[];
  proposal: string;
  decision?: "approved" | "rejected" | "edited";
}

export interface UsageInfo {
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  priced: boolean;
}

export interface ProviderErrorInfo {
  kind: string;
  message: string;
  status?: number | null;
  retry_after?: number | null;
}

export interface Message {
  id: string;
  role: Role;
  content: string;
  createdAt: number;
  model?: string;
  provider?: string;
  meta?: Meta;
  clarify?: Clarify;
  approval?: Approval;
  usage?: UsageInfo;
  error?: ProviderErrorInfo;
  replaced?: "withheld" | "pii_redacted";
  status?: string;
  streaming?: boolean;
  stopped?: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  serverConversationId?: string;
  redactPii: boolean;
  messages: Message[];
}

export interface Settings {
  provider: string;
  model: string;
  routerModel: string;
  baseUrl: string;
  redactPii: boolean;
  showIntent: boolean;
  theme: "light" | "dark" | "system";
  maxTokens: number;
  background: "animated" | "subtle" | "off";
}

export interface ProviderSpec {
  id: string;
  label: string;
  needs_key: boolean;
  user_base_url: boolean;
  default_base_url: string;
  key_url: string;
  key_hint: string;
  notes: string;
}

export interface PublicConfig {
  branding: import("./brand").Brand;
  providers: ProviderSpec[];
  limits: { max_tokens_default: number; max_tokens_cap: number; max_input_chars: number };
  pii: { default_on: boolean; entities: string[] };
  hitl: { enabled: boolean };
  policy_placeholders: string[];
}

export interface ModelInfo {
  id: string;
  label: string;
  context_length?: number | null;
  input_price?: number | null;
  output_price?: number | null;
}
