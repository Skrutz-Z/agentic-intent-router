// Intake UI. All dynamic text is inserted with textContent (no innerHTML) to avoid XSS.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const STATUS_LABEL = { answered: "Answered", needs_approval: "Needs approval", needs_clarification: "Waiting for clarification" };
  let conversationId = null;

  function store(key, value) { try { sessionStorage.setItem(key, value); } catch (_) { /* storage may be unavailable */ } }
  function load(key) { try { return sessionStorage.getItem(key); } catch (_) { return null; } }

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function newConversation() {
    conversationId = "c" + Math.random().toString(36).slice(2, 12);
    $("conv-label").textContent = "Conversation " + conversationId;
  }

  async function api(path, opts) {
    const res = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json", "X-API-Key": $("api-key").value.trim() } }, opts || {}));
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)) : res.statusText);
    return body;
  }

  async function refreshStatus() {
    try {
      const s = await (await fetch("/api/status")).json();
      $("llm-banner").classList.toggle("hidden", !!s.llm_online);
      $("llm-detail").textContent = s.llm_detail ? "(" + s.llm_detail + ")" : "";
      const pb = $("policy-banner");
      if (s.policy_placeholders && s.policy_placeholders.length) {
        pb.textContent = "Policies in use are placeholders pending company approval: " + s.policy_placeholders.join(", ") + ".";
        pb.classList.remove("hidden");
      } else { pb.classList.add("hidden"); }
    } catch (_) { /* ignore */ }
  }

  function render(resp, userText) {
    const item = el("div", "panel history-item");
    item.appendChild(el("div", "meta", "You: " + userText.slice(0, 300) + (userText.length > 300 ? "…" : "")));
    const head = el("div", "row");
    const badge = el("span", "status " + resp.status, STATUS_LABEL[resp.status] || resp.status);
    head.appendChild(badge);
    const intents = (resp.intents || []).map((i) => i.name + " " + Math.round(i.confidence * 100) + "%").join(", ");
    head.appendChild(el("span", "meta", (intents || "no intent") + " · route " + resp.route + " · " + Math.round(resp.latency_ms) + " ms"));
    item.appendChild(head);
    const msg = el("div", "message", resp.message);
    item.appendChild(msg);

    if (resp.clarification && resp.clarification.options && resp.clarification.options.length) {
      const chips = el("div");
      resp.clarification.options.forEach((opt) => {
        const c = el("button", "chip", opt);
        c.type = "button";
        c.addEventListener("click", () => { const t = $("text"); t.value = (t.value ? t.value + "; " : "") + opt; t.focus(); });
        chips.appendChild(c);
      });
      item.appendChild(chips);
      item.appendChild(el("div", "small", "Reply in the box above. One reply covers everything."));
    }
    if (resp.assumptions && resp.assumptions.length) {
      item.appendChild(el("div", "meta", "Assumptions made instead of asking:"));
      const ul = el("ul", "assumptions");
      resp.assumptions.forEach((a) => ul.appendChild(el("li", null, a)));
      item.appendChild(ul);
    }
    const g = resp.guard || {};
    const notes = [];
    if (g.pii_redacted && g.pii_redacted.length) notes.push("PII redacted: " + g.pii_redacted.join(", "));
    if (g.injection_suspected) notes.push("Injection suspected (score " + g.injection_score + ")");
    if (resp.review_reasons && resp.review_reasons.length) notes.push("Review reasons: " + resp.review_reasons.join(", "));
    if (notes.length) item.appendChild(el("div", "small", notes.join(" · ")));

    $("history").prepend(item);
    if (resp.status === "needs_approval") poll(resp.request_id, badge, msg, 0);
  }

  async function poll(requestId, badge, msg, n) {
    if (n > 120) return;
    await new Promise((r) => setTimeout(r, 5000));
    try {
      const r = await api("/api/requests/" + encodeURIComponent(requestId));
      if (r.status !== "needs_approval") {
        badge.className = "status " + r.status;
        badge.textContent = (STATUS_LABEL[r.status] || r.status) + (r.review_outcome ? " (" + r.review_outcome + ")" : "");
        msg.textContent = r.message;
        return;
      }
    } catch (_) { /* keep polling */ }
    poll(requestId, badge, msg, n + 1);
  }

  async function submit(ev) {
    ev.preventDefault();
    const text = $("text").value.trim();
    if (!text) return;
    store("ir_key", $("api-key").value.trim());
    $("send").disabled = true;
    try {
      const resp = await api("/api/route", { method: "POST", body: JSON.stringify({ text: text, conversation_id: conversationId }) });
      render(resp, text);
      $("text").value = "";
      if (resp.status !== "needs_clarification") newConversation();
    } catch (e) {
      const err = el("div", "panel history-item");
      err.appendChild(el("span", "status needs_approval", "Error"));
      err.appendChild(el("div", "message", e.message));
      $("history").prepend(err);
    } finally {
      $("send").disabled = false;
      refreshStatus();
    }
  }

  $("api-key").value = load("ir_key") || "";
  $("ask-form").addEventListener("submit", submit);
  $("new-conv").addEventListener("click", newConversation);
  $("text").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(e); });
  newConversation();
  refreshStatus();
  setInterval(refreshStatus, 30000);
})();
