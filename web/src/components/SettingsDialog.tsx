import { AlertTriangleIcon, CheckCircle2Icon, EyeIcon, EyeOffIcon, KeyRoundIcon, Loader2Icon, MonitorIcon, MoonIcon, SunIcon, Trash2Icon, XCircleIcon } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { toast } from "sonner";
import { api, ApiError, WORKSPACE_KEY_ID } from "@/lib/api";
import { keys, type KeyScope } from "@/lib/storage";
import type { ModelInfo, PublicConfig, Settings } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "./ui/dialog";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { Switch } from "./ui/switch";

interface Props {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  config: PublicConfig | null;
  settings: Settings;
  onSave: (s: Settings) => void;
}

type TestState = { state: "idle" | "testing" | "ok" | "error"; message?: string };
const SAME = "__same__";
const MANUAL = "__manual__";

function SecretField({ id, label, value, onChange, placeholder, hint }: { id: string; label: string; value: string; onChange: (v: string) => void; placeholder?: string; hint?: React.ReactNode }) {
  const [show, setShow] = useState(false);
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative">
        <Input id={id} type={show ? "text" : "password"} autoComplete="off" spellCheck={false} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value.trim())} className="pr-10 font-mono" />
        <button type="button" onClick={() => setShow((v) => !v)} aria-label={show ? "Hide key" : "Show key"} className="absolute right-1 top-1 grid size-8 place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground">
          {show ? <EyeOffIcon className="size-4" /> : <EyeIcon className="size-4" />}
        </button>
      </div>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function SettingsDialog({ open, onOpenChange, config, settings, onSave }: Props) {
  const [s, setS] = useState<Settings>(settings);
  const [providerKey, setProviderKey] = useState("");
  const [workspaceKey, setWorkspaceKey] = useState("");
  const [scope, setScope] = useState<KeyScope>("session");
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [loadingModels, setLoadingModels] = useState(false);
  const [manual, setManual] = useState(false);
  const [test, setTest] = useState<TestState>({ state: "idle" });
  const ids = { provider: useId(), key: useId(), ws: useId(), model: useId(), router: useId(), url: useId(), max: useId(), remember: useId(), pii: useId(), intent: useId() };

  const spec = config?.providers.find((p) => p.id === s.provider);
  const cap = config?.limits.max_tokens_cap ?? 4096;

  useEffect(() => {
    if (!open) return;
    setS(settings);
    setWorkspaceKey(keys.get(WORKSPACE_KEY_ID));
    setProviderKey(settings.provider ? keys.get(settings.provider) : "");
    setScope(settings.provider ? keys.scope(settings.provider) : keys.scope(WORKSPACE_KEY_ID));
    setTest({ state: "idle" });
    setModels([]);
    setManual(false);
  }, [open, settings]);

  // Commit keys to browser storage so requests below can use them.
  function stashKeys() {
    keys.set(WORKSPACE_KEY_ID, workspaceKey, scope);
    if (s.provider) keys.set(s.provider, providerKey, scope);
  }

  async function loadModels(quiet = false, stash = true) {
    if (!s.provider) return;
    if (stash) stashKeys(); // the automatic load on open uses what is already stored
    setLoadingModels(true);
    try {
      const r = await api.models(s.provider, s.baseUrl);
      setModels(r.models);
      if (r.warning && !quiet) toast.message(r.warning);
      if (!r.models.length) setManual(true);
      else if (!s.model || !r.models.some((m) => m.id === s.model)) setS((v) => ({ ...v, model: v.model && manual ? v.model : r.models[0].id }));
    } catch (e) {
      setManual(true);
      if (!quiet) toast.error((e as Error).message);
    } finally {
      setLoadingModels(false);
    }
  }

  useEffect(() => {
    if (!open || !s.provider) return;
    const has = !spec?.needs_key || keys.get(s.provider);
    if (has && (!spec?.user_base_url || s.baseUrl)) void loadModels(true, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, s.provider]);

  async function testKey() {
    if (!s.provider) return;
    stashKeys();
    setTest({ state: "testing" });
    try {
      const r = await api.testKey(s.provider, s.baseUrl, s.model);
      if (r.ok) {
        setTest({ state: "ok", message: r.models != null ? `Key works · ${r.models} models available · ${r.latency_ms} ms` : `Key works · ${r.latency_ms} ms` });
        void loadModels(true);
      } else setTest({ state: "error", message: r.error?.message ?? "The key was rejected." });
    } catch (e) {
      setTest({ state: "error", message: e instanceof ApiError ? e.message : "Could not reach the server." });
    }
  }

  function save() {
    stashKeys();
    onSave({ ...s, maxTokens: Math.max(16, Math.min(cap, Number(s.maxTokens) || 1024)) });
    onOpenChange(false);
    toast.success("Settings saved");
  }

  const selectableModels = models.length > 0 && !manual;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Settings</DialogTitle>
          <DialogDescription>Your keys stay in this browser. They're sent per request over HTTPS and never stored on the server.</DialogDescription>
        </DialogHeader>

        <div className="space-y-5">
          <fieldset className="space-y-4">
            <legend className="mb-kicker mb-2">Model provider</legend>
            <div className="space-y-1.5">
              <Label htmlFor={ids.provider}>Provider</Label>
              <Select
                value={s.provider || undefined}
                onValueChange={(v) => {
                  setS((x) => ({ ...x, provider: v, model: "", routerModel: "", baseUrl: v === "custom" ? x.baseUrl : "" }));
                  setProviderKey(keys.get(v));
                  setModels([]);
                  setManual(false);
                  setTest({ state: "idle" });
                }}
              >
                <SelectTrigger id={ids.provider}>
                  <SelectValue placeholder="Choose a provider" />
                </SelectTrigger>
                <SelectContent>
                  {config?.providers.map((p) => (
                    <SelectItem key={p.id} value={p.id}>
                      {p.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {spec?.notes && <p className="text-xs text-muted-foreground">{spec.notes}</p>}
            </div>

            {spec?.user_base_url && (
              <div className="space-y-1.5">
                <Label htmlFor={ids.url}>Base URL</Label>
                <Input id={ids.url} inputMode="url" placeholder="https://your-endpoint.example.com/v1" value={s.baseUrl} onChange={(e) => setS((x) => ({ ...x, baseUrl: e.target.value.trim() }))} />
                <p className="text-xs text-muted-foreground">Must speak the OpenAI Chat Completions API. Private and internal addresses are blocked unless the operator allows them.</p>
              </div>
            )}

            {spec && (spec.needs_key || spec.user_base_url) && (
              <SecretField
                id={ids.key}
                label={spec.needs_key ? `${spec.label} API key` : "API key (optional)"}
                value={providerKey}
                onChange={(v) => {
                  setProviderKey(v);
                  setTest({ state: "idle" });
                }}
                placeholder={spec.key_hint || "Paste your key"}
                hint={
                  spec.key_url ? (
                    <>
                      Create one at{" "}
                      <a className="font-semibold text-primary underline underline-offset-2" href={spec.key_url} target="_blank" rel="noopener noreferrer">
                        {new URL(spec.key_url).host}
                      </a>
                      . Usage is billed to your account by the provider.
                    </>
                  ) : undefined
                }
              />
            )}

            {spec && (
              <div className="flex flex-wrap items-center gap-2">
                <Button type="button" variant="outline" size="sm" onClick={testKey} disabled={test.state === "testing" || (spec.needs_key && !providerKey) || (spec.user_base_url && !s.baseUrl)}>
                  {test.state === "testing" ? <Loader2Icon className="animate-spin" /> : <KeyRoundIcon />} Test key
                </Button>
                <p role="status" aria-live="polite" className={cn("flex items-center gap-1.5 text-xs font-semibold", test.state === "ok" && "text-success", test.state === "error" && "text-destructive")}>
                  {test.state === "ok" && <CheckCircle2Icon className="size-4" />}
                  {test.state === "error" && <XCircleIcon className="size-4" />}
                  {test.message}
                </p>
              </div>
            )}

            {spec && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <Label htmlFor={ids.model}>Chat model</Label>
                  <div className="flex gap-1">
                    <Button type="button" variant="link" size="sm" className="h-auto px-1 py-0 text-xs" onClick={() => loadModels()} disabled={loadingModels}>
                      {loadingModels ? "Loading…" : models.length ? "Refresh list" : "Load models"}
                    </Button>
                    <Button type="button" variant="link" size="sm" className="h-auto px-1 py-0 text-xs" onClick={() => setManual((v) => !v)}>
                      {manual ? "Pick from list" : "Type an ID"}
                    </Button>
                  </div>
                </div>
                {selectableModels ? (
                  <Select value={s.model || undefined} onValueChange={(v) => setS((x) => ({ ...x, model: v }))}>
                    <SelectTrigger id={ids.model}>
                      <SelectValue placeholder="Choose a model" />
                    </SelectTrigger>
                    <SelectContent>
                      {models.map((m) => (
                        <SelectItem key={m.id} value={m.id}>
                          {m.label !== m.id ? `${m.label} · ${m.id}` : m.id}
                          {m.input_price != null && m.output_price != null && ` · $${m.input_price}/$${m.output_price} per 1M`}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <Input id={ids.model} placeholder={loadingModels ? "Loading models…" : "Model ID, e.g. the name from your provider's docs"} value={s.model} onChange={(e) => setS((x) => ({ ...x, model: e.target.value.trim() }))} />
                )}
              </div>
            )}

            {spec && (
              <div className="space-y-1.5">
                <Label htmlFor={ids.router}>Router model</Label>
                {selectableModels ? (
                  <Select value={s.routerModel || SAME} onValueChange={(v) => setS((x) => ({ ...x, routerModel: v === SAME ? "" : v }))}>
                    <SelectTrigger id={ids.router}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value={SAME}>Same as chat model</SelectItem>
                      {models.map((m) => (
                        <SelectItem key={m.id} value={m.id}>
                          {m.id}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <Input id={ids.router} placeholder="Same as chat model" value={s.routerModel === MANUAL ? "" : s.routerModel} onChange={(e) => setS((x) => ({ ...x, routerModel: e.target.value.trim() }))} />
                )}
                <p className="text-xs text-muted-foreground">Used only when the fast matcher is unsure what you mean. A small, cheap model works well here.</p>
              </div>
            )}
          </fieldset>

          <fieldset className="space-y-4">
            <legend className="mb-kicker mb-2">Access</legend>
            <SecretField id={ids.ws} label="Workspace access key" value={workspaceKey} onChange={setWorkspaceKey} placeholder="Given to you by your administrator" hint="Lets you use this workspace. Reviewer keys can also approve actions inline." />
            <div className="flex items-start justify-between gap-4 rounded-lg border p-3">
              <div className="space-y-1">
                <Label htmlFor={ids.remember}>Remember keys on this device</Label>
                <p className="text-xs text-muted-foreground">Off: keys are forgotten when you close this tab.</p>
                {scope === "device" && (
                  <p className="flex items-start gap-1.5 text-xs font-semibold text-signal">
                    <AlertTriangleIcon className="mt-px size-3.5 shrink-0" />
                    Keys will be saved in this browser's local storage until you remove them. Anyone with access to this browser profile could read them. Don't use this on a shared computer.
                  </p>
                )}
              </div>
              <Switch id={ids.remember} checked={scope === "device"} onCheckedChange={(v) => setScope(v ? "device" : "session")} />
            </div>
          </fieldset>

          <fieldset className="space-y-4">
            <legend className="mb-kicker mb-2">Privacy and display</legend>
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-1">
                <Label htmlFor={ids.pii}>Redact personal data before sending</Label>
                <p className="text-xs text-muted-foreground">Default for new chats. Emails, phone numbers, card numbers, IBANs, IPs and SSNs become placeholders before the text reaches the provider.</p>
              </div>
              <Switch id={ids.pii} checked={s.redactPii} onCheckedChange={(v) => setS((x) => ({ ...x, redactPii: v }))} />
            </div>
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-1">
                <Label htmlFor={ids.intent}>Show "understood as" chip</Label>
                <p className="text-xs text-muted-foreground">How each message was interpreted, with confidence and assumptions.</p>
              </div>
              <Switch id={ids.intent} checked={s.showIntent} onCheckedChange={(v) => setS((x) => ({ ...x, showIntent: v }))} />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor={ids.max}>Max answer tokens</Label>
                <Input id={ids.max} type="number" min={16} max={cap} value={s.maxTokens} onChange={(e) => setS((x) => ({ ...x, maxTokens: Number(e.target.value) }))} />
                <p className="text-xs text-muted-foreground">Server limit: {cap.toLocaleString()}</p>
              </div>
              <div className="space-y-1.5">
                <span className="text-sm font-semibold" id="theme-label">
                  Theme
                </span>
                <div role="radiogroup" aria-labelledby="theme-label" className="grid grid-cols-3 gap-1 rounded-full border p-1">
                  {(
                    [
                      ["light", SunIcon, "Light"],
                      ["dark", MoonIcon, "Dark"],
                      ["system", MonitorIcon, "System"],
                    ] as const
                  ).map(([v, Icon, label]) => (
                    <button key={v} type="button" role="radio" aria-checked={s.theme === v} onClick={() => setS((x) => ({ ...x, theme: v }))} className={cn("flex items-center justify-center gap-1 rounded-full py-1.5 text-xs font-semibold transition-colors", s.theme === v ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent")}>
                      <Icon className="size-3.5" /> {label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <div className="space-y-1.5">
              <span className="text-sm font-semibold" id="bg-label">
                Background
              </span>
              <div role="radiogroup" aria-labelledby="bg-label" className="grid grid-cols-3 gap-1 rounded-full border p-1">
                {(
                  [
                    ["animated", "Animated"],
                    ["subtle", "Subtle"],
                    ["off", "Off"],
                  ] as const
                ).map(([v, label]) => (
                  <button key={v} type="button" role="radio" aria-checked={s.background === v} onClick={() => setS((x) => ({ ...x, background: v }))} className={cn("rounded-full py-1.5 text-xs font-semibold transition-colors", s.background === v ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent")}>
                    {label}
                  </button>
                ))}
              </div>
              <p className="text-xs text-muted-foreground">The ribbon scene. "Subtle" uses less GPU; it always shows a still frame if your system asks for reduced motion.</p>
            </div>
          </fieldset>
        </div>

        <DialogFooter className="items-center sm:justify-between">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="text-destructive"
            onClick={() => {
              keys.clearAll();
              setProviderKey("");
              setWorkspaceKey("");
              toast.success("All keys removed from this browser");
            }}
          >
            <Trash2Icon /> Forget all keys
          </Button>
          <div className="flex flex-col-reverse gap-2 sm:flex-row">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="button" onClick={save}>
              Save
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
