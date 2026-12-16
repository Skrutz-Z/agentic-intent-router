import { ChevronDownIcon, RouteIcon, ShieldCheckIcon } from "lucide-react";
import { useId, useState } from "react";
import type { Meta } from "@/lib/types";
import { cn } from "@/lib/utils";

const ROUTE_LABEL: Record<string, string> = {
  semantic: "fast matcher",
  hybrid: "fast matcher + router model",
  context: "conversation context",
  clarify: "needs one detail",
  blocked: "blocked by input guard",
  fallback: "general",
};

export function IntentChip({ meta }: { meta: Meta }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const blocked = meta.route.startsWith("blocked");
  const label = blocked ? "blocked: possible prompt injection" : meta.intents.map((i) => i.label).join(" + ") || "general";
  const pct = Math.round(meta.confidence * 100);
  const routeKind = meta.route.split(":").filter((p) => p in ROUTE_LABEL)[0] ?? "semantic";

  return (
    <div className="mb-2">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          "inline-flex max-w-full items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold transition-colors hover:bg-accent",
          blocked ? "border-destructive/40 text-destructive" : "text-muted-foreground",
        )}
      >
        <RouteIcon className="size-3.5 shrink-0" />
        <span className="truncate">
          understood as: <span className="text-foreground">{label}</span>
          {!blocked && <> · {pct}%</>}
        </span>
        <ChevronDownIcon className={cn("size-3.5 shrink-0 transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div id={id} className="mt-2 space-y-2 rounded-lg border bg-card p-3 text-xs animate-in fade-in-0 slide-in-from-top-1">
          {meta.intents.length > 0 && (
            <ul className="space-y-1">
              {meta.intents.map((i) => (
                <li key={i.name} className="flex items-center gap-2">
                  <span className="w-32 truncate font-semibold sm:w-40">{i.label}</span>
                  <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted" aria-hidden>
                    <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.round(i.confidence * 100)}%` }} />
                  </span>
                  <span className="w-10 text-right tabular-nums text-muted-foreground">{Math.round(i.confidence * 100)}%</span>
                </li>
              ))}
            </ul>
          )}
          <p className="text-muted-foreground">
            Routed by <span className="font-semibold text-foreground">{ROUTE_LABEL[routeKind]}</span>
            {meta.router_model && <> ({meta.router_model})</>}.
          </p>
          {meta.assumptions.length > 0 && (
            <div>
              <p className="font-semibold">Assumptions</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-muted-foreground">
                {meta.assumptions.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </div>
          )}
          {meta.pii.redacted.length > 0 && (
            <p className="flex items-start gap-1.5 text-muted-foreground">
              <ShieldCheckIcon className="mt-px size-3.5 shrink-0 text-success" />
              {meta.pii.applied
                ? `Redacted before sending to the provider: ${meta.pii.redacted.join(", ")}.`
                : `PII redaction was off for this chat: ${meta.pii.redacted.join(", ")} went to the provider as typed.`}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
