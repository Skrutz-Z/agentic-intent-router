import { AlertTriangleIcon, CircleStopIcon, PencilIcon, RefreshCwIcon, ShieldAlertIcon } from "lucide-react";
import { useState } from "react";
import type { Approval, Message } from "@/lib/types";
import { cn, formatCost } from "@/lib/utils";
import { ApprovalCard } from "./ApprovalCard";
import { IntentChip } from "./IntentChip";
import { CopyButton, Markdown } from "./Markdown";
import { useBrand } from "./BrandContext";
import { BrandTile } from "./Logo";
import { Button } from "./ui/button";
import { Textarea } from "./ui/textarea";
import { Tooltip } from "./ui/tooltip";

const ERROR_HINT: Record<string, string> = {
  auth: "Open Settings and check the key for this provider.",
  quota: "Add credit or raise the spending limit with the provider, or switch provider.",
  rate_limit: "Wait a moment, then press Regenerate.",
  not_found: "Pick another model in Settings.",
  permission: "This key can't use that model. Pick another one.",
  blocked_url: "Use a public https:// endpoint, or ask the operator to allow private endpoints.",
};

interface Props {
  message: Message;
  isLast: boolean;
  showIntent: boolean;
  canDecide: boolean;
  busy: boolean;
  onRegenerate: () => void;
  onEditResend: (text: string) => void;
  onChip: (text: string) => void;
  onApprovalDecided: (d: Approval["decision"]) => void;
}

export function MessageView({ message: m, isLast, showIntent, canDecide, busy, onRegenerate, onEditResend, onChip, onApprovalDecided }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(m.content);
  const brand = useBrand();

  if (m.role === "user") {
    return (
      <div className="group flex flex-col items-end gap-1 animate-in fade-in-0 slide-in-from-bottom-1">
        {editing ? (
          <form
            className="w-full max-w-[85%] space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (draft.trim()) {
                setEditing(false);
                onEditResend(draft.trim());
              }
            }}
          >
            <label htmlFor={`edit-${m.id}`} className="sr-only">
              Edit message
            </label>
            <Textarea id={`edit-${m.id}`} autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} rows={3} />
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={busy}>
                Send
              </Button>
            </div>
          </form>
        ) : (
          <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-[18px] rounded-br-md bg-primary px-4 py-2.5 text-[0.98rem] leading-relaxed text-primary-foreground">{m.content}</div>
        )}
        {!editing && (
          <div className="flex gap-0.5 opacity-100 transition-opacity sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100">
            <CopyButton text={m.content} />
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setDraft(m.content);
                setEditing(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-semibold text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-50"
            >
              <PencilIcon className="size-3.5" /> Edit
            </button>
          </div>
        )}
      </div>
    );
  }

  const thinking = m.streaming && !m.content && !m.meta;
  return (
    <div className="group flex gap-3 animate-in fade-in-0 slide-in-from-bottom-1">
      <BrandTile brand={brand} className="mt-0.5 hidden sm:flex" />
      <div className="min-w-0 flex-1">
        {showIntent && m.meta && <IntentChip meta={m.meta} />}
        {thinking && (
          <div className="flex items-center gap-2 py-2 text-sm text-muted-foreground" role="status">
            <span className="flex gap-1" aria-hidden>
              {[0, 1, 2].map((i) => (
                <span key={i} className="size-1.5 animate-bounce rounded-full bg-primary" style={{ animationDelay: `${i * 120}ms` }} />
              ))}
            </span>
            Understanding your request…
          </div>
        )}
        {m.approval && <ApprovalCard approval={m.approval} canDecide={canDecide} onDecided={onApprovalDecided} />}
        {m.replaced === "withheld" && (
          <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-destructive">
            <ShieldAlertIcon className="size-3.5" /> The output check withheld this answer and sent it for review.
          </p>
        )}
        {m.content && <Markdown text={m.content} streaming={m.streaming} />}
        {m.clarify && m.clarify.options.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Suggested answers">
            {m.clarify.options.map((o) => (
              <button
                key={o}
                type="button"
                disabled={busy || !isLast}
                onClick={() => onChip(o)}
                className="rounded-full border border-primary/40 bg-accent px-3 py-1.5 text-sm font-semibold text-accent-foreground transition-colors hover:bg-primary hover:text-primary-foreground disabled:opacity-50"
              >
                {o}
              </button>
            ))}
          </div>
        )}
        {m.error && (
          <div role="alert" className="mt-3 flex gap-2.5 rounded-lg border border-destructive/35 bg-destructive/8 p-3 text-sm">
            <AlertTriangleIcon className="mt-0.5 size-4 shrink-0 text-destructive" />
            <div>
              <p className="font-semibold">{m.error.message}</p>
              {ERROR_HINT[m.error.kind] && <p className="mt-0.5 text-muted-foreground">{ERROR_HINT[m.error.kind]}</p>}
            </div>
          </div>
        )}
        {m.stopped && (
          <p className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground">
            <CircleStopIcon className="size-3.5" /> Stopped
          </p>
        )}
        {!m.streaming && (
          <div className={cn("mt-1.5 flex flex-wrap items-center gap-0.5 text-xs text-muted-foreground", !isLast && "opacity-100 sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100")}>
            {m.content && <CopyButton text={m.content} />}
            {isLast && (
              <button type="button" disabled={busy} onClick={onRegenerate} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 font-semibold hover:bg-accent hover:text-foreground disabled:opacity-50">
                <RefreshCwIcon className="size-3.5" /> Regenerate
              </button>
            )}
            {m.usage && (m.usage.input_tokens > 0 || m.usage.output_tokens > 0) && (
              <Tooltip label={m.usage.priced ? "Estimated from list prices" : "No price known for this model"}>
                <span tabIndex={0} className="ml-1 rounded px-1 tabular-nums">
                  {m.usage.input_tokens.toLocaleString()} in · {m.usage.output_tokens.toLocaleString()} out
                  {m.usage.cost_usd != null && <> · {formatCost(m.usage.cost_usd)}</>}
                </span>
              </Tooltip>
            )}
            {m.model && <span className="ml-1 truncate">{m.model}</span>}
          </div>
        )}
      </div>
    </div>
  );
}
