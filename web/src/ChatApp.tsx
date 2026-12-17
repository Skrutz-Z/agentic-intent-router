import { ClipboardListIcon, MoonIcon, PanelLeftCloseIcon, PanelLeftOpenIcon, SettingsIcon, SquarePenIcon, SunIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Composer, type ComposerHandle } from "@/components/Composer";
import { EmptyState } from "@/components/EmptyState";
import { BrandContext } from "@/components/BrandContext";
import { Logo, useNeedsNavyStrip } from "@/components/Logo";
import { RibbonBackground, type RibbonState } from "@/ribbons/RibbonBackground";
import { MessageView } from "@/components/MessageView";
import { SettingsDialog } from "@/components/SettingsDialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip } from "@/components/ui/tooltip";
import { Sidebar } from "@/components/Sidebar";
import { api, ApiError, streamChat, type ChatEvent, type ChatPayload, WORKSPACE_KEY_ID } from "@/lib/api";
import { DEFAULT_BRAND } from "@/lib/brand";
import { keys, loadChats, loadSettings, saveChats, saveSettings } from "@/lib/storage";
import type { Conversation, Message, PublicConfig, Settings } from "@/lib/types";
import { uid } from "@/lib/utils";
import { useTheme } from "@/lib/useTheme";

function applyEvent(m: Message, e: ChatEvent): Message {
  switch (e.event) {
    case "meta":
      return { ...m, meta: e.data, status: e.data.status };
    case "clarify":
      return { ...m, clarify: e.data };
    case "approval":
      return { ...m, approval: { ...e.data, decision: m.approval?.decision } };
    case "delta":
      return { ...m, content: m.content + e.data.text };
    case "replace":
      return { ...m, content: e.data.text, replaced: e.data.reason };
    case "usage":
      return { ...m, usage: e.data };
    case "error":
      return { ...m, error: e.data };
    case "done":
      return { ...m, status: e.data.status, streaming: false };
  }
}

export default function ChatApp() {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [settings, setSettings] = useState<Settings>(loadSettings);
  const [chats, setChats] = useState<Conversation[]>(loadChats);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(() => window.matchMedia("(min-width: 768px)").matches);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [role, setRole] = useState<"user" | "reviewer" | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [typing, setTyping] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const composer = useRef<ComposerHandle>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useTheme(settings.theme);

  const brand = config?.branding ?? DEFAULT_BRAND;
  const active = chats.find((c) => c.id === activeId) ?? null;
  const spec = config?.providers.find((p) => p.id === settings.provider);
  const hasKey = !!spec && (!spec.needs_key || !!keys.get(spec.id));
  const ready = !!spec && hasKey && !!settings.model && (!spec.user_base_url || !!settings.baseUrl);

  const strip = useNeedsNavyStrip(brand);
  useEffect(() => {
    document.title = active ? `${active.title} · ${brand.title}` : brand.title;
  }, [active, brand.title]);

  // App state → ribbon form.
  const last = active?.messages[active.messages.length - 1];
  const ribbonState: RibbonState = !active?.messages.length
    ? typing
      ? "typing"
      : "welcome"
    : streaming && last?.role === "assistant"
      ? !last.meta
        ? "understanding"
        : last.meta.intents.length > 1
          ? "multi"
          : "streaming"
      : typing
        ? "typing"
        : "chat";
  const approvalPending = !!active?.messages.some((m) => m.approval && !m.approval.decision);
  const isDark = settings.theme === "dark" || (settings.theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);

  const refreshRole = useCallback(() => {
    if (!keys.get(WORKSPACE_KEY_ID)) return setRole(null);
    api
      .me()
      .then((r) => setRole(r.role))
      .catch(() => setRole(null));
  }, []);

  useEffect(() => {
    api
      .config()
      .then(setConfig)
      .catch(() => setConfigError("Can't reach the server. Check that it is running, then reload."));
    refreshRole();
  }, [refreshRole]);

  useEffect(() => {
    const t = setTimeout(() => saveChats(chats), 250);
    return () => clearTimeout(t);
  }, [chats]);

  // Keep the view pinned to the bottom while streaming, unless the user scrolled up.
  useEffect(() => {
    if (stick.current) bottom.current?.scrollIntoView({ block: "end" });
  }, [active?.messages]);

  const patchMessage = useCallback((convId: string, msgId: string, fn: (m: Message) => Message) => {
    setChats((cs) => cs.map((c) => (c.id === convId ? { ...c, updatedAt: Date.now(), messages: c.messages.map((m) => (m.id === msgId ? fn(m) : m)) } : c)));
  }, []);

  const run = useCallback(
    async (conv: Conversation, history: Message[], text: string) => {
      if (!spec) return;
      const user: Message = { id: uid(), role: "user", content: text, createdAt: Date.now() };
      const reply: Message = { id: uid(), role: "assistant", content: "", createdAt: Date.now(), streaming: true, model: settings.model, provider: spec.id };
      const messages = [...history, user, reply];
      const title = conv.messages.length ? conv.title : text.replace(/\s+/g, " ").slice(0, 60);
      const next = { ...conv, title, updatedAt: Date.now(), messages };
      setChats((cs) => [next, ...cs.filter((c) => c.id !== conv.id)]);
      setActiveId(conv.id);
      stick.current = true;

      const payload: ChatPayload = {
        messages: [...history, user]
          .filter((m) => m.content.trim())
          .map((m) => ({ role: m.role, content: m.content, ...(m.role === "assistant" && m.meta ? { intents: m.meta.intents.map((i) => i.name) } : {}) })),
        conversation_id: conv.serverConversationId,
        provider: spec.id,
        model: settings.model,
        router_model: settings.routerModel || null,
        base_url: spec.user_base_url ? settings.baseUrl : null,
        redact_pii: conv.redactPii,
        max_tokens: settings.maxTokens,
      };
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setStreaming(true);
      try {
        await streamChat(
          payload,
          (e) => {
            if (e.event === "meta" && e.data.conversation_id !== conv.serverConversationId) {
              setChats((cs) => cs.map((c) => (c.id === conv.id ? { ...c, serverConversationId: e.data.conversation_id } : c)));
            }
            patchMessage(conv.id, reply.id, (m) => applyEvent(m, e));
          },
          ctrl.signal,
        );
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          patchMessage(conv.id, reply.id, (m) => ({ ...m, stopped: true }));
        } else {
          const msg = err instanceof ApiError ? err.message : "Connection lost. Check your network and try again.";
          patchMessage(conv.id, reply.id, (m) => ({ ...m, error: { kind: err instanceof ApiError ? (err.info?.kind ?? "server") : "network", message: msg } }));
          if (err instanceof ApiError && err.status === 401) setSettingsOpen(true);
        }
      } finally {
        patchMessage(conv.id, reply.id, (m) => ({ ...m, streaming: false }));
        setStreaming(false);
        abortRef.current = null;
        composer.current?.focus();
      }
    },
    [patchMessage, settings, spec],
  );

  const send = useCallback(
    (text: string) => {
      if (streaming) return;
      if (!ready) {
        setSettingsOpen(true);
        toast.message("Choose a provider, add your key and pick a model first.");
        return;
      }
      const conv: Conversation = active ?? { id: uid(), title: "New chat", createdAt: Date.now(), updatedAt: Date.now(), redactPii: settings.redactPii, messages: [] };
      void run(conv, conv.messages, text);
    },
    [active, ready, run, settings.redactPii, streaming],
  );

  const regenerate = useCallback(() => {
    if (!active || streaming) return;
    const idx = active.messages.map((m) => m.role).lastIndexOf("user");
    if (idx < 0) return;
    void run(active, active.messages.slice(0, idx), active.messages[idx].content);
  }, [active, run, streaming]);

  const editResend = useCallback(
    (msgId: string, text: string) => {
      if (!active || streaming) return;
      const idx = active.messages.findIndex((m) => m.id === msgId);
      if (idx < 0) return;
      void run(active, active.messages.slice(0, idx), text);
    },
    [active, run, streaming],
  );

  const newChat = useCallback(() => {
    abortRef.current?.abort();
    setActiveId(null);
    if (!window.matchMedia("(min-width: 768px)").matches) setSidebarOpen(false);
    setTimeout(() => composer.current?.focus(), 0);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        newChat();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [newChat]);

  const modelLabel = useMemo(() => {
    if (!spec) return "Choose a model";
    return `${spec.label.replace(/ \(.*\)$/, "")} · ${settings.model || "no model"}`;
  }, [spec, settings.model]);

  const totals = useMemo(() => {
    const ms = active?.messages ?? [];
    const cost = ms.reduce((a, m) => a + (m.usage?.cost_usd ?? 0), 0);
    const priced = ms.some((m) => m.usage?.cost_usd != null);
    const tokens = ms.reduce((a, m) => a + (m.usage ? m.usage.input_tokens + m.usage.output_tokens : 0), 0);
    return { cost, priced, tokens };
  }, [active?.messages]);

  return (
    <BrandContext.Provider value={brand}>
    <div className="flex h-dvh flex-col overflow-hidden">
      <RibbonBackground state={ribbonState} approval={approvalPending} mode={settings.background} dimmed={!!active?.messages.length} />
      <header data-strip={strip} className="mb-bar relative z-20 flex shrink-0 items-center gap-1 px-3 sm:px-5">
        <Tooltip label={sidebarOpen ? "Close sidebar" : "Open sidebar"} side="bottom">
          <Button variant="ghost" size="icon-sm" onClick={() => setSidebarOpen((v) => !v)} aria-label={sidebarOpen ? "Close sidebar" : "Open sidebar"} aria-expanded={sidebarOpen}>
            {sidebarOpen ? <PanelLeftCloseIcon /> : <PanelLeftOpenIcon />}
          </Button>
        </Tooltip>
        <a href="/" className="ml-1 min-w-0 rounded-md" aria-label={`${brand.title}, home`}>
          <Logo brand={brand} onNavy={strip} />
        </a>
        <span className="flex-1" />
        {totals.tokens > 0 && (
          <Tooltip label={totals.priced ? "Approximate cost of this chat, from list prices" : "Token usage in this chat. No price is known for this model."} side="bottom">
            <span tabIndex={0} className="mr-1 hidden rounded-full border border-current/20 px-2.5 py-1 text-xs font-semibold tabular-nums opacity-90 lg:inline">
              {totals.tokens.toLocaleString()} tokens{totals.priced && ` · ~$${totals.cost.toFixed(4)}`}
            </span>
          </Tooltip>
        )}
        <Button variant="ghost" size="sm" onClick={newChat} className="rounded-full" aria-label="New chat">
          <SquarePenIcon /> <span className="hidden md:inline">New chat</span>
        </Button>
        <Button variant="ghost" size="sm" asChild className="rounded-full">
          <a href="/review" aria-label="Review queue">
            <ClipboardListIcon /> <span className="hidden md:inline">Review</span>
          </a>
        </Button>
        <Tooltip label="Settings" side="bottom">
          <Button variant="ghost" size="icon-sm" onClick={() => setSettingsOpen(true)} aria-label="Settings" className="rounded-full">
            <SettingsIcon />
          </Button>
        </Tooltip>
        <Tooltip label={isDark ? "Switch to light theme" : "Switch to dark theme"} side="bottom">
          <Button
            variant="ghost"
            size="icon-sm"
            className="rounded-full"
            aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"}
            onClick={() => {
              const s2 = { ...settings, theme: (isDark ? "light" : "dark") as Settings["theme"] };
              setSettings(s2);
              saveSettings(s2);
            }}
          >
            {isDark ? <SunIcon /> : <MoonIcon />}
          </Button>
        </Tooltip>
      </header>

      <div className="flex min-h-0 flex-1">
      <Sidebar
        chats={chats}
        activeId={activeId}
        open={sidebarOpen}
        isReviewer={role === "reviewer"}
        onClose={() => setSidebarOpen(false)}
        onNew={newChat}
        onSelect={(id) => {
          setActiveId(id);
          if (!window.matchMedia("(min-width: 768px)").matches) setSidebarOpen(false);
        }}
        onRename={(id, title) => setChats((cs) => cs.map((c) => (c.id === id ? { ...c, title } : c)))}
        onDelete={(id) => {
          setChats((cs) => cs.filter((c) => c.id !== id));
          if (id === activeId) setActiveId(null);
          toast.success("Chat deleted from this browser");
        }}
        onSettings={() => setSettingsOpen(true)}
      />

      <main className="flex min-w-0 flex-1 flex-col">
        {configError && (
          <div role="alert" className="mx-auto mt-2 w-full max-w-3xl px-4">
            <p className="rounded-lg border border-destructive/40 bg-destructive/8 p-3 text-sm font-semibold text-destructive">{configError}</p>
          </div>
        )}

        <div
          ref={scroller}
          className="flex flex-1 flex-col overflow-y-auto"
          onScroll={(e) => {
            const el = e.currentTarget;
            stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}
        >
          {!config && !configError ? (
            <div className="mx-auto w-full max-w-3xl space-y-4 px-4 py-16" aria-busy="true" aria-label="Loading">
              <Skeleton className="mx-auto size-12 rounded-xl" />
              <Skeleton className="mx-auto h-7 w-72" />
              <Skeleton className="mx-auto h-4 w-96 max-w-full" />
              <div className="grid gap-2.5 pt-6 sm:grid-cols-2">
                {[0, 1, 2, 3].map((i) => (
                  <Skeleton key={i} className="h-20 rounded-xl" />
                ))}
              </div>
            </div>
          ) : !active || active.messages.length === 0 ? (
            <EmptyState needsSetup={!ready} onPick={(t) => (ready ? send(t) : (composer.current?.setText(t), setSettingsOpen(true)))} onSetup={() => setSettingsOpen(true)} />
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-6" aria-live="polite" aria-busy={streaming}>
              {active.messages.map((m, i) => (
                <MessageView
                  key={m.id}
                  message={m}
                  isLast={i === active.messages.length - 1}
                  showIntent={settings.showIntent}
                  canDecide={role === "reviewer"}
                  busy={streaming}
                  onRegenerate={regenerate}
                  onEditResend={(t) => editResend(m.id, t)}
                  onChip={(t) => send(t)}
                  onApprovalDecided={(d) => patchMessage(active.id, m.id, (x) => (x.approval ? { ...x, approval: { ...x.approval, decision: d } } : x))}
                />
              ))}
              <div ref={bottom} />
            </div>
          )}
        </div>

        <div className="shrink-0 pt-2">
          <Composer
            ref={composer}
            streaming={streaming}
            redactPii={active?.redactPii ?? settings.redactPii}
            maxChars={config?.limits.max_input_chars ?? 8000}
            modelLabel={modelLabel}
            onTogglePii={() => {
              if (active) setChats((cs) => cs.map((c) => (c.id === active.id ? { ...c, redactPii: !c.redactPii } : c)));
              else setSettings((s) => ({ ...s, redactPii: !s.redactPii }));
            }}
            onOpenSettings={() => setSettingsOpen(true)}
            onSend={send}
            onStop={() => abortRef.current?.abort()}
            onTypingChange={setTyping}
          />
        </div>
      </main>
      </div>

      <SettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        config={config}
        settings={settings}
        onSave={(s) => {
          setSettings(s);
          saveSettings(s);
          refreshRole();
        }}
      />
    </div>
    </BrandContext.Provider>
  );
}
