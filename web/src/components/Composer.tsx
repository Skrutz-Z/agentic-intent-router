import { ArrowUpIcon, ShieldCheckIcon, ShieldOffIcon, SquareIcon } from "lucide-react";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { Tooltip } from "./ui/tooltip";

export interface ComposerHandle {
  focus: () => void;
  setText: (t: string) => void;
}

interface Props {
  streaming: boolean;
  disabled?: boolean;
  disabledReason?: string;
  redactPii: boolean;
  maxChars: number;
  modelLabel: string;
  onTogglePii: () => void;
  onOpenSettings: () => void;
  onSend: (text: string) => void;
  onStop: () => void;
  onTypingChange?: (typing: boolean) => void;
}

export const Composer = forwardRef<ComposerHandle, Props>(function Composer(
  { streaming, disabled, disabledReason, redactPii, maxChars, modelLabel, onTogglePii, onOpenSettings, onSend, onStop, onTypingChange },
  ref,
) {
  const [text, setText] = useState("");
  const ta = useRef<HTMLTextAreaElement>(null);

  useImperativeHandle(ref, () => ({ focus: () => ta.current?.focus(), setText: (t) => setText(t) }), []);

  useEffect(() => {
    onTypingChange?.(text.trim().length > 0);
  }, [text, onTypingChange]);

  useEffect(() => {
    const el = ta.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
  }, [text]);

  const tooLong = text.length > maxChars;
  const canSend = !!text.trim() && !streaming && !disabled && !tooLong;

  function submit() {
    if (!canSend) return;
    onSend(text.trim());
    setText("");
  }

  return (
    <div className="mx-auto w-full max-w-3xl px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className="mb-panel border-input/50 shadow-[0_10px_30px_-14px_rgb(0_0_0/0.45)] transition-shadow focus-within:border-ring focus-within:shadow-[0_0_0_3px_color-mix(in_oklab,var(--ring)_20%,transparent)]"
      >
        <label htmlFor="composer" className="sr-only">
          Message
        </label>
        <textarea
          id="composer"
          ref={ta}
          rows={1}
          value={text}
          placeholder={disabled ? disabledReason : "Ask anything. Several requests in one message is fine."}
          disabled={disabled}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          aria-describedby="composer-hint"
          className="block max-h-60 w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[0.95rem] leading-relaxed placeholder:text-muted-foreground focus:outline-none disabled:cursor-not-allowed"
        />
        <div className="flex items-center gap-1.5 px-2 pb-2">
          <Tooltip
            label={
              redactPii
                ? "PII redaction is on: emails, phone numbers, card numbers and similar are replaced with placeholders before your message goes to the provider."
                : "PII redaction is off for this chat: your text goes to the provider as typed. Stored records are still redacted."
            }
          >
            <button
              type="button"
              onClick={onTogglePii}
              aria-pressed={redactPii}
              className={cn(
                "inline-flex h-8 items-center gap-1.5 rounded-full border px-2.5 text-xs font-semibold transition-colors",
                redactPii ? "border-success/40 bg-success/10 text-success hover:bg-success/15" : "border-signal/50 bg-signal-soft text-signal hover:bg-signal-soft/70",
              )}
            >
              {redactPii ? <ShieldCheckIcon className="size-3.5" /> : <ShieldOffIcon className="size-3.5" />}
              <span>PII {redactPii ? "redacted" : "not redacted"}</span>
            </button>
          </Tooltip>
          <button
            type="button"
            onClick={onOpenSettings}
            className="inline-flex h-8 min-w-0 items-center truncate rounded-full px-2.5 text-xs font-semibold text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            <span className="truncate">{modelLabel}</span>
          </button>
          <span className="ml-auto" />
          {tooLong && <span className="text-xs font-semibold text-destructive">{(text.length - maxChars).toLocaleString()} over limit</span>}
          {streaming ? (
            <button type="button" onClick={onStop} aria-label="Stop generating" className="grid size-9 place-items-center rounded-full bg-foreground text-background transition-transform hover:scale-105 motion-reduce:hover:scale-100">
              <SquareIcon className="size-3.5 fill-current" />
            </button>
          ) : (
            <button type="submit" disabled={!canSend} aria-label="Send message" className="grid size-9 place-items-center rounded-full bg-primary text-primary-foreground transition-[transform,opacity] hover:scale-105 disabled:opacity-40 disabled:hover:scale-100 motion-reduce:hover:scale-100">
              <ArrowUpIcon className="size-4" />
            </button>
          )}
        </div>
      </form>
      <p id="composer-hint" className="mt-1.5 text-center text-[0.7rem] text-muted-foreground">
        Enter to send · Shift+Enter for a new line · Answers come from the provider you chose and can be wrong.
      </p>
    </div>
  );
});
