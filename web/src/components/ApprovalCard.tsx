import { CheckIcon, ClipboardCheckIcon, ExternalLinkIcon, PencilIcon, ShieldAlertIcon, XIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api";
import type { Approval } from "@/lib/types";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Textarea } from "./ui/textarea";

const REASON: Record<string, string> = {
  side_effects: "takes an action",
  high_risk: "high risk",
  injection_suspected: "possible prompt injection",
  policy_escalation: "policy rule",
  output_guard: "answer withheld",
  low_confidence: "low confidence",
};

const ACTION: Record<string, string> = {
  send_email: "Send email",
  create_task: "Create task",
  create_calendar_event: "Create calendar event",
  escalate_ticket: "Escalate ticket",
};

export function ApprovalCard({ approval, canDecide, onDecided }: { approval: Approval; canDecide: boolean; onDecided: (d: Approval["decision"]) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(approval.proposal);
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const injection = approval.reasons.includes("injection_suspected");

  async function decide(action: "approve" | "edit" | "reject") {
    if (approval.review_id == null) return;
    setBusy(true);
    try {
      await api.decide(approval.review_id, action, action === "edit" ? draft : undefined, action === "reject" ? reason.trim() : undefined);
      onDecided(action === "approve" ? "approved" : action === "edit" ? "edited" : "rejected");
      toast.success(action === "reject" ? "Rejected. Nothing will run." : "Approved. The mocked action is recorded in the audit log.");
      setEditing(false);
      setRejecting(false);
    } catch (e) {
      toast.error(e instanceof ApiError && e.status === 403 ? "Only reviewers can decide. Ask a reviewer to open the review queue." : (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Approval required" className="my-3 overflow-hidden rounded-xl border border-signal/40 bg-signal-soft/40 animate-in fade-in-0 slide-in-from-bottom-1">
      <header className="flex flex-wrap items-center gap-2 border-b border-signal/25 px-4 py-2.5">
        {injection ? <ShieldAlertIcon className="size-4 text-destructive" /> : <ClipboardCheckIcon className="size-4 text-signal" />}
        <h3 className="text-sm font-bold">{injection ? "Held for security review" : "Waiting for approval"}</h3>
        <div className="flex flex-wrap gap-1">
          {approval.reasons.map((r) => (
            <Badge key={r} variant={r === "injection_suspected" ? "destructive" : "signal"}>
              {REASON[r] ?? r}
            </Badge>
          ))}
        </div>
        {approval.review_id != null && <span className="ml-auto text-xs text-muted-foreground">#{approval.review_id}</span>}
      </header>
      <div className="space-y-3 px-4 py-3 text-sm">
        {approval.actions.map((a, i) => (
          <div key={i} className="rounded-lg border bg-card p-3">
            <p className="font-semibold">
              {ACTION[a.type] ?? a.type} <span className="font-normal text-muted-foreground">(mocked: nothing leaves this app)</span>
            </p>
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
              {Object.entries(a.payload ?? {})
                .filter(([k]) => k !== "body")
                .map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="font-semibold capitalize text-muted-foreground">{k.replace(/_/g, " ")}</dt>
                    <dd className="min-w-0 break-words">{String(v)}</dd>
                  </div>
                ))}
            </dl>
          </div>
        ))}
        {editing && (
          <div className="space-y-2">
            <label htmlFor={`edit-${approval.review_id}`} className="text-xs font-semibold">
              Edit the proposal before approving
            </label>
            <Textarea id={`edit-${approval.review_id}`} value={draft} onChange={(e) => setDraft(e.target.value)} rows={5} />
          </div>
        )}
        {rejecting && !approval.decision && (
          <div className="space-y-2">
            <label htmlFor={`reason-${approval.review_id}`} className="text-xs font-semibold">
              Why are you rejecting this? (recorded in the audit log)
            </label>
            <Textarea id={`reason-${approval.review_id}`} autoFocus value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="e.g. Wrong recipient" />
          </div>
        )}
        {approval.decision ? (
          <p className="flex items-center gap-1.5 font-semibold" role="status">
            {approval.decision === "rejected" ? <XIcon className="size-4 text-destructive" /> : <CheckIcon className="size-4 text-success" />}
            {approval.decision === "rejected" ? "Rejected" : approval.decision === "edited" ? "Edited and approved" : "Approved"}
          </p>
        ) : canDecide && approval.review_id != null ? (
          <div className="flex flex-wrap gap-2">
            {rejecting ? null : editing ? (
              <Button size="sm" disabled={busy} onClick={() => decide("edit")}>
                <CheckIcon /> Save and approve
              </Button>
            ) : (
              <Button size="sm" disabled={busy} onClick={() => decide("approve")}>
                <CheckIcon /> Approve
              </Button>
            )}
            {!injection && !rejecting && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => setEditing((v) => !v)}>
                <PencilIcon /> {editing ? "Cancel edit" : "Edit"}
              </Button>
            )}
            {rejecting ? (
              <>
                <Button size="sm" variant="destructive" disabled={busy || !reason.trim()} onClick={() => decide("reject")}>
                  <XIcon /> Confirm reject
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>
                  Cancel
                </Button>
              </>
            ) : (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => { setEditing(false); setRejecting(true); }} className="text-destructive">
                <XIcon /> Reject
              </Button>
            )}
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">
            A reviewer decides in the{" "}
            <a href="/review" className="inline-flex items-center gap-0.5 font-semibold text-primary underline underline-offset-2">
              review queue <ExternalLinkIcon className="size-3" />
            </a>
            . You'll see the result there.
          </p>
        )}
      </div>
    </section>
  );
}
