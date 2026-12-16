// HITL dashboard. textContent only; no innerHTML with untrusted data.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let intentNames = [];

  function store(k, v) { try { sessionStorage.setItem(k, v); } catch (_) { /* ignore */ } }
  function load(k) { try { return sessionStorage.getItem(k); } catch (_) { return null; } }
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined && text !== null) e.textContent = text; return e; }

  async function api(path, opts) {
    const res = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json", "X-API-Key": $("api-key").value.trim() } }, opts || {}));
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : res.statusText);
    return body;
  }

  function showError(msg) { const e = $("error"); e.textContent = msg || ""; e.classList.toggle("hidden", !msg); }

  async function loadMetrics() {
    const m = await api("/api/metrics");
    const box = $("metrics");
    box.replaceChildren();
    [["Follow-up rate", (m.follow_up_rate * 100).toFixed(1) + "%"], ["Escalation rate", (m.escalation_rate * 100).toFixed(1) + "%"],
     ["Pending reviews", m.pending_reviews], ["Requests", m.requests_total], ["p50 latency", m.latency_p50_ms + " ms"], ["p95 latency", m.latency_p95_ms + " ms"]]
      .forEach(([k, v]) => { const d = el("div", "metric"); d.appendChild(el("b", null, String(v))); d.appendChild(el("span", "small", k)); box.appendChild(d); });
  }

  function card(r) {
    const p = r.proposed || {};
    const c = el("div", "panel");
    const head = el("div", "row spread");
    head.appendChild(el("strong", null, "#" + r.id + " · " + (p.intents || []).join(" + ") + " · conf " + Math.round((p.confidence || 0) * 100) + "%"));
    head.appendChild(el("span", "status " + (r.status === "pending" ? "needs_approval" : "answered"), r.status));
    c.appendChild(head);
    const reasons = el("div", "reasons");
    (r.reasons || []).forEach((x) => reasons.appendChild(el("span", null, x)));
    c.appendChild(reasons);
    c.appendChild(el("div", "meta", "Redacted input:"));
    c.appendChild(el("pre", null, p.redacted_input || ""));
    c.appendChild(el("div", "meta", "Proposed response:"));
    c.appendChild(el("pre", null, p.message || ""));
    if (p.actions && p.actions.length) {
      c.appendChild(el("div", "meta", "Simulated actions (run only on approval):"));
      c.appendChild(el("pre", null, JSON.stringify(p.actions.map((a) => ({ type: a.type, payload: a.payload })), null, 2)));
    }
    if (r.status !== "pending") {
      c.appendChild(el("div", "small", "Decided by " + (r.reviewer_id || "?") + (r.decision_reason ? " · reason: " + r.decision_reason : "")));
    }

    if (r.status === "pending") {
      const edit = el("textarea"); edit.value = p.message || ""; edit.setAttribute("aria-label", "Edited response");
      const reason = el("input"); reason.type = "text"; reason.placeholder = "Reason (required to reject)"; reason.setAttribute("aria-label", "Reason");
      c.appendChild(edit); c.appendChild(reason);
      const row = el("div", "row");
      const mk = (label, cls, action) => {
        const b = el("button", cls, label); b.type = "button";
        b.addEventListener("click", async () => {
          try {
            await api("/api/reviews/" + r.id + "/decision", { method: "POST", body: JSON.stringify({ action: action, edited_response: action === "edit" ? edit.value : null, reason: reason.value || null }) });
            refresh();
          } catch (e) { showError(e.message); }
        });
        return b;
      };
      row.appendChild(mk("Approve", "primary", "approve"));
      row.appendChild(mk("Save edit & approve", "", "edit"));
      row.appendChild(mk("Reject", "danger", "reject"));
      c.appendChild(row);
    }

    const fb = el("div", "row");
    fb.appendChild(el("span", "small", "Intent label correct?"));
    const sel = el("select"); sel.style.maxWidth = "220px"; sel.setAttribute("aria-label", "Corrected intent");
    sel.appendChild(el("option", null, "(corrected intent…)")); sel.firstChild.value = "";
    intentNames.forEach((n) => { const o = el("option", null, n); o.value = n; sel.appendChild(o); });
    const thumb = (label, val) => {
      const b = el("button", "", label); b.type = "button"; b.setAttribute("aria-label", val === "up" ? "Thumbs up" : "Thumbs down");
      b.addEventListener("click", async () => {
        try { await api("/api/reviews/" + r.id + "/feedback", { method: "POST", body: JSON.stringify({ label: val, corrected_intent: sel.value || null }) }); b.textContent = label + " ✓"; }
        catch (e) { showError(e.message); }
      });
      return b;
    };
    fb.appendChild(thumb("👍", "up")); fb.appendChild(thumb("👎", "down")); fb.appendChild(sel);
    if (r.label_feedback) fb.appendChild(el("span", "small", "saved: " + r.label_feedback + (r.corrected_intent ? " → " + r.corrected_intent : "")));
    c.appendChild(fb);
    return c;
  }

  async function refresh() {
    showError("");
    store("ir_reviewer_key", $("api-key").value.trim());
    try {
      if (!intentNames.length) intentNames = (await api("/api/intents")).map((i) => i.name);
      const items = await api("/api/reviews?status=" + encodeURIComponent($("filter").value));
      const q = $("queue"); q.replaceChildren();
      if (!items.length) q.appendChild(el("div", "panel small", "Nothing here."));
      items.forEach((r) => q.appendChild(card(r)));
      await loadMetrics();
    } catch (e) { showError(e.message); }
  }

  $("api-key").value = load("ir_reviewer_key") || "";
  $("load").addEventListener("click", refresh);
  $("filter").addEventListener("change", refresh);
  $("verify").addEventListener("click", async () => {
    try { const v = await api("/api/audit/verify"); $("verify-out").textContent = (v.ok ? "✔ " : "✖ ") + v.message; }
    catch (e) { showError(e.message); }
  });
  if ($("api-key").value) refresh();
})();
