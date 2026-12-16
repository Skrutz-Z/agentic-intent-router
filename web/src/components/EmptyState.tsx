import { ClipboardCheckIcon, CodeIcon, KeyRoundIcon, ShieldCheckIcon, TableIcon, WorkflowIcon } from "lucide-react";
import { LogoMark } from "./Logo";
import { Button } from "./ui/button";

const EXAMPLES = [
  { icon: WorkflowIcon, title: "Two requests, one message", text: "Look up order 10234 and draft a short apology email to the customer about the delay" },
  { icon: CodeIcon, title: "Write code", text: "Write a Python function that returns the 3 most common words in a text" },
  { icon: TableIcon, title: "Compare in a table", text: "Compare three team chat plans in a table: seats, price and support" },
  { icon: ClipboardCheckIcon, title: "An action that needs approval", text: "Schedule a 30 minute meeting with the design team tomorrow at 3pm about the launch" },
];

export function EmptyState({ name, tagline, needsSetup, onPick, onSetup }: { name: string; tagline: string; needsSetup: boolean; onPick: (t: string) => void; onSetup: () => void }) {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center px-4 py-8">
      <div className="mb-8 text-center animate-in fade-in-0 slide-in-from-bottom-2 duration-500">
        <LogoMark className="mx-auto mb-4 size-12" />
        <h1 className="text-2xl font-extrabold tracking-tight sm:text-3xl">What can I route for you?</h1>
        <p className="mt-2 text-muted-foreground">
          {tagline} {name} works out what you mean, asks at most one question, and holds actions for approval.
        </p>
      </div>
      {needsSetup && (
        <div className="mb-6 flex flex-col items-start gap-3 rounded-xl border border-primary/30 bg-accent/60 p-4 sm:flex-row sm:items-center">
          <KeyRoundIcon className="size-5 shrink-0 text-primary" />
          <div className="flex-1 text-sm">
            <p className="font-bold">Add your own API key to start</p>
            <p className="text-muted-foreground">Pick a provider and paste your key. It stays in this browser.</p>
          </div>
          <Button onClick={onSetup}>Open settings</Button>
        </div>
      )}
      <ul className="grid gap-2.5 sm:grid-cols-2">
        {EXAMPLES.map(({ icon: Icon, title, text }, i) => (
          <li key={title} className="animate-in fade-in-0 slide-in-from-bottom-2 fill-mode-both" style={{ animationDelay: `${80 + i * 60}ms` }}>
            <button
              type="button"
              onClick={() => onPick(text)}
              className="group h-full w-full rounded-xl border bg-card p-3.5 text-left transition-[border-color,box-shadow,transform] hover:-translate-y-0.5 hover:border-primary/50 hover:shadow-md motion-reduce:hover:translate-y-0"
            >
              <span className="flex items-center gap-2 text-sm font-bold">
                <Icon className="size-4 text-primary" /> {title}
              </span>
              <span className="mt-1 block text-sm text-muted-foreground">{text}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-6 flex items-center justify-center gap-1.5 text-center text-xs text-muted-foreground">
        <ShieldCheckIcon className="size-3.5 text-success" /> Personal data is redacted before it reaches the provider, unless you turn it off for a chat.
      </p>
    </div>
  );
}
