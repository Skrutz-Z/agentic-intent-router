import { ArrowLeftIcon, CheckIcon, KeyRoundIcon, Loader2Icon, PencilIcon, RefreshCwIcon, ShieldCheckIcon, ShieldXIcon, ThumbsDownIcon, ThumbsUpIcon, XIcon } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { BrandContext } from "@/components/BrandContext";
import { Logo, useNeedsNavyStrip } from "@/components/Logo";
import { RibbonBackground } from "@/ribbons/RibbonBackground";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError, type ReviewItem, WORKSPACE_KEY_ID } from "@/lib/api";
import { DEFAULT_BRAND, type Brand } from "@/lib/brand";
import { keys, loadSettings } from "@/lib/storage";
import { useTheme } from "@/lib/useTheme";
import { cn } from "@/lib/utils";

const FILTERS = ["pending", "approved", "edited", "rejected", "all"] as const;
const REASON: Record<string, string> = {
  side_effects: "takes an action",
  high_risk: "high risk",
  injection_suspected: "prompt injection",
  policy_escalation: "policy rule",
  output_guard: "answer withheld",
  low_confidence: "low confidence",
  llm_unavailable: "model offline",
};

function pct(v: unknown) {
  return typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "–";
}

function KeyGate({ onSaved }: { onSaved: () => void }) {
  const [k, setK] = useState("");
  return (
    <form
      className="mb-panel mx-auto mt-16 max-w-md space-y-4 p-6"
      onSubmit={(e) => {
        e.preventDefault();
        keys.set(WORKSPACE_KEY_ID, k.trim(), "session");
        onSaved();
      }}
    >
      <p className="mb-kicker flex items-center gap-2">
        <KeyRoundIcon className="size-4" /> Review queue
      </p>
      <h1 className="mb-serif text-4xl">Reviewer access</h1>
      <p className="text-sm text-muted-foreground">Enter a reviewer key to see the approval queue. It is kept for this tab only.</p>
      <div className="space-y-1.5">
        <Label htmlFor="rk">Reviewer key</Label>
        <Input id="rk" type="password" autoComplete="off" value={k} onChange={(e) => setK(e.target.value)} className="font-mono" />
      </div>
      <Button type="submit" disabled={!k.trim()} className="w-full">
        Continue
      </Button>
    </form>
  );
}

function ReviewCard({ item, intents, onChanged }: { item: ReviewItem; intents: string[]; onChanged: () => void }) {
  const p = item.proposed;
  const [mode, setMode] = useState<"idle" | "edit" | "reject">("idle");
  const [text, setText] = useState(p.message ?? "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [corrected, setCorrected] = useState("");
  const pending = item.status === "pending";

  async function decide(action: "approve" | "edit" | "reject") {
    setBusy(true);
    try {
      await api.decide(item.id, action, action === "edit" ? text : undefined, action === "reject" ? reason : undefined);
      toast.success(action === "reject" ? `#${item.id} rejected` : `#${item.id} approved`);
      onChanged();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function feedback(label: "up" | "down") {
    try {
      await api.feedback(item.id, label, label === "down" ? corrected : undefined);
      toast.success("Feedback saved as a labelled example");
      onChanged();
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  return (
    <article className="mb-panel p-4 animate-in fade-in-0 sm:p-5" aria-labelledby={`r-${item.id}`}>
      <header className="flex flex-wrap items-center gap-2">
        <h2 id={`r-${item.id}`} className="font-bold">
          #{item.id}
        </h2>
        {item.reasons.map((r) => (
          <Badge key={r} variant={r === "injection_suspected" ? "destructive" : "signal"}>
            {REASON[r] ?? r}
          </Badge>
        ))}
        {p.channel === "chat" && <Badge variant="outline">chat</Badge>}
        <Badge variant={item.status === "rejected" ? "destructive" : item.status === "pending" ? "outline" : "success"} className="ml-auto">
          {item.status}
        </Badge>
      </header>
      <p className="mt-1 text-xs text-muted-foreground">
        {new Date(item.ts).toLocaleString()} · {(p.intents ?? []).join(" + ") || "no intent"} · confidence {pct(p.confidence)} · {p.route}
      </p>

      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <section>
          <h3 className="mb-kicker">Request (redacted)</h3>
          <p className="mt-1 whitespace-pre-wrap break-words rounded-lg bg-muted p-3 text-sm">{p.redacted_input}</p>
          {p.guard && ((p.guard.pii_redacted?.length ?? 0) > 0 || (p.guard.injection_score ?? 0) > 0) && (
            <p className="mt-1 text-xs text-muted-foreground">
              {p.guard.pii_redacted?.length ? `PII redacted: ${p.guard.pii_redacted.join(", ")}. ` : ""}
              {(p.guard.injection_score ?? 0) > 0 ? `Injection score ${(p.guard.injection_score ?? 0).toFixed(2)}${p.guard.injection_rules?.length ? ` (${p.guard.injection_rules.join(", ")})` : ""}.` : ""}
            </p>
          )}
        </section>
        <section>
          <h3 className="mb-kicker">{pending ? "Proposed" : "Outcome"}</h3>
          {mode === "edit" ? (
            <>
              <label htmlFor={`e-${item.id}`} className="sr-only">
                Edited response
              </label>
              <Textarea id={`e-${item.id}`} className="mt-1" rows={6} value={text} onChange={(e) => setText(e.target.value)} />
            </>
          ) : (
            <p className="mt-1 whitespace-pre-wrap break-words rounded-lg border p-3 text-sm">{pending ? p.message : item.final_response}</p>
          )}
          {(p.actions ?? []).length > 0 && (
            <ul className="mt-2 space-y-1 text-xs">
              {p.actions!.map((a, i) => (
                <li key={i} className="rounded-md bg-signal-soft/60 px-2 py-1">
                  <span className="font-bold">{a.type}</span> <span className="text-muted-foreground">(mocked)</span> {Object.entries(a.payload ?? {}).filter(([k]) => k !== "body").map(([k, v]) => `${k}: ${String(v)}`).join(" · ")}
                </li>
              ))}
            </ul>
          )}
          {(p.assumptions ?? []).length > 0 && <p className="mt-2 text-xs text-muted-foreground">Assumed: {p.assumptions!.join(" ")}</p>}
        </section>
      </div>

      {pending ? (
        <div className="mt-4 space-y-2">
          {mode === "reject" && (
            <div className="space-y-1">
              <label htmlFor={`rr-${item.id}`} className="text-xs font-semibold">
                Reason (required, recorded in the audit log)
              </label>
              <Input id={`rr-${item.id}`} autoFocus value={reason} onChange={(e) => setReason(e.target.value)} />
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            {mode === "idle" && (
              <>
                <Button size="sm" disabled={busy} onClick={() => decide("approve")}>
                  <CheckIcon /> Approve
                </Button>
                <Button size="sm" variant="outline" disabled={busy} onClick={() => setMode("edit")}>
                  <PencilIcon /> Edit
                </Button>
                <Button size="sm" variant="outline" className="text-destructive" disabled={busy} onClick={() => setMode("reject")}>
                  <XIcon /> Reject
                </Button>
              </>
            )}
            {mode === "edit" && (
              <Button size="sm" disabled={busy || !text.trim()} onClick={() => decide("edit")}>
                <CheckIcon /> Save and approve
              </Button>
            )}
            {mode === "reject" && (
              <Button size="sm" variant="destructive" disabled={busy || !reason.trim()} onClick={() => decide("reject")}>
                <XIcon /> Confirm reject
              </Button>
            )}
            {mode !== "idle" && (
              <Button size="sm" variant="ghost" onClick={() => setMode("idle")}>
                Cancel
              </Button>
            )}
          </div>
        </div>
      ) : (
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t pt-3 text-xs text-muted-foreground">
          <span>
            Decided by <span className="font-semibold text-foreground">{item.reviewer_id}</span>
            {item.decision_reason && <> · “{item.decision_reason}”</>}
          </span>
          <span className="ml-auto flex flex-wrap items-center gap-1.5">
            {item.label_feedback ? (
              <span>Routing feedback: {item.label_feedback === "up" ? "correct" : `should be ${item.corrected_intent ?? "?"}`}</span>
            ) : (
              <>
                <span>Was the intent right?</span>
                <Button size="icon-sm" variant="ghost" aria-label="Intent was correct" onClick={() => feedback("up")}>
                  <ThumbsUpIcon />
                </Button>
                <label htmlFor={`ci-${item.id}`} className="sr-only">
                  Correct intent
                </label>
                <select id={`ci-${item.id}`} value={corrected} onChange={(e) => setCorrected(e.target.value)} className="h-8 rounded-md border border-input/60 bg-card px-2 text-xs">
                  <option value="">correct intent…</option>
                  {intents.map((n) => (
                    <option key={n}>{n}</option>
                  ))}
                </select>
                <Button size="icon-sm" variant="ghost" aria-label="Intent was wrong" disabled={!corrected} onClick={() => feedback("down")}>
                  <ThumbsDownIcon />
                </Button>
              </>
            )}
          </span>
        </div>
      )}
    </article>
  );
}

export default function ReviewPage() {
  const settings = loadSettings();
  useTheme(settings.theme);
  const [brand, setBrand] = useState<Brand>(DEFAULT_BRAND);
  const [authed, setAuthed] = useState(!!keys.get(WORKSPACE_KEY_ID));
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("pending");
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [metrics, setMetrics] = useState<Record<string, unknown> | null>(null);
  const [intents, setIntents] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [audit, setAudit] = useState<{ ok: boolean; message: string } | null>(null);
  const [checking, setChecking] = useState(false);

  useEffect(() => {
    api.config().then((c) => setBrand(c.branding)).catch(() => {});
  }, []);

  useEffect(() => {
    document.title = `Review queue · ${brand.title}`;
  }, [brand.title]);
  const strip = useNeedsNavyStrip(brand);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [list, m, ints] = await Promise.all([api.reviews(filter), api.metrics(), api.intents()]);
      setItems(list);
      setMetrics(m);
      setIntents(ints.map((i) => i.name));
    } catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
        setError(e.status === 403 ? "This key can't review. Use a reviewer key." : "That key wasn't accepted.");
        keys.clear(WORKSPACE_KEY_ID);
        setAuthed(false);
      } else setError((e as Error).message);
      setItems([]);
    }
  }, [filter]);

  useEffect(() => {
    if (!authed) return;
    setItems(null);
    void load();
  }, [authed, load]);

  async function verify() {
    setChecking(true);
    try {
      setAudit(await api.auditVerify());
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setChecking(false);
    }
  }

  const stats = metrics
    ? [
        ["Pending reviews", String(metrics.pending_reviews ?? 0)],
        ["Requests", String(metrics.requests_total ?? 0)],
        ["Follow-up rate", pct(metrics.follow_up_rate)],
        ["Escalation rate", pct(metrics.escalation_rate)],
        ["Routing p50", `${metrics.latency_p50_ms ?? 0} ms`],
      ]
    : null;

  return (
    <BrandContext.Provider value={brand}>
    <div className="min-h-dvh">
      <RibbonBackground state="chat" mode={settings.background} dimmed />
      <header data-strip={strip} className="mb-bar sticky top-0 z-10">
        <div className="mx-auto flex h-full max-w-6xl items-center gap-3 px-4">
          <a href="/" aria-label={`Back to ${brand.product}`} className="rounded-full p-2 hover:bg-accent">
            <ArrowLeftIcon className="size-4" />
          </a>
          <Logo brand={brand} showProduct={false} onNavy={strip} />
          <span className="hidden text-sm font-semibold opacity-90 sm:inline">{brand.product} / Review queue</span>
          {authed && (
            <Button variant="ghost" size="sm" className="ml-auto" onClick={() => load()}>
              <RefreshCwIcon /> <span className="hidden sm:inline">Refresh</span>
            </Button>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6">
        {error && (
          <p role="alert" className="mb-4 rounded-lg border border-destructive/40 bg-destructive/8 p-3 text-sm font-semibold text-destructive">
            {error}
          </p>
        )}
        {!authed ? (
          <KeyGate onSaved={() => setAuthed(true)} />
        ) : (
          <>
            <section aria-label="Metrics" className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
              {stats
                ? stats.map(([k, v]) => (
                    <div key={k} className="mb-panel p-3">
                      <p className="mb-kicker text-[0.65rem]">{k}</p>
                      <p className="mt-1 text-xl font-extrabold tabular-nums">{v}</p>
                    </div>
                  ))
                : [0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-[4.5rem] rounded-xl" />)}
              <div className="mb-panel col-span-2 flex flex-col justify-between gap-2 p-3 sm:col-span-1">
                <p className="mb-kicker text-[0.65rem]">Audit log</p>
                {audit ? (
                  <p className={cn("flex items-center gap-1.5 text-sm font-bold", audit.ok ? "text-success" : "text-destructive")} role="status">
                    {audit.ok ? <ShieldCheckIcon className="size-4" /> : <ShieldXIcon className="size-4" />}
                    {audit.ok ? "Chain intact" : "Tampering detected"}
                  </p>
                ) : null}
                <Button size="sm" variant="outline" onClick={verify} disabled={checking}>
                  {checking ? <Loader2Icon className="animate-spin" /> : <ShieldCheckIcon />} Verify chain
                </Button>
              </div>
            </section>
            {audit && <p className="mt-2 text-xs text-muted-foreground">{audit.message}</p>}

            <div role="tablist" aria-label="Filter reviews" className="mb-panel mt-6 flex gap-1 overflow-x-auto rounded-full p-1 sm:w-fit">
              {FILTERS.map((f) => (
                <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)} className={cn("rounded-full px-3 py-1.5 text-sm font-semibold capitalize transition-colors", filter === f ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent")}>
                  {f}
                </button>
              ))}
            </div>

            <div className="mt-4 space-y-3">
              {items === null ? (
                [0, 1].map((i) => <Skeleton key={i} className="h-48 rounded-xl" />)
              ) : items.length === 0 ? (
                <div className="mb-panel border-dashed p-10 text-center">
                  <CheckIcon className="mx-auto size-6 text-success" />
                  <p className="mt-2 font-semibold">Nothing {filter === "all" ? "here" : filter} right now.</p>
                  <p className="text-sm text-muted-foreground">Actions, risky requests and suspected injections land here for a human decision.</p>
                </div>
              ) : (
                items.map((it) => <ReviewCard key={it.id} item={it} intents={intents} onChanged={load} />)
              )}
            </div>
          </>
        )}
        <p className="mt-10 text-center text-xs text-muted-foreground">{brand.footer}</p>
      </main>
    </div>
    </BrandContext.Provider>
  );
}
