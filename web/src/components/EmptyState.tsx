import { ClipboardCheckIcon, CodeIcon, KeyRoundIcon, ShieldCheckIcon, TableIcon, WorkflowIcon } from "lucide-react";
import { useBrand } from "./BrandContext";
import { Button } from "./ui/button";

const EXAMPLES = [
  { icon: WorkflowIcon, title: "Two requests, one message", text: "Look up order 10234 and draft a short apology email to the customer about the delay" },
  { icon: CodeIcon, title: "Write code", text: "Write a Python function that returns the 3 most common words in a text" },
  { icon: TableIcon, title: "Compare in a table", text: "Compare three team chat plans in a table: seats, price and support" },
  { icon: ClipboardCheckIcon, title: "An action that needs approval", text: "Schedule a 30 minute meeting with the design team tomorrow at 3pm about the launch" },
];

export function EmptyState({ needsSetup, onPick, onSetup }: { needsSetup: boolean; onPick: (t: string) => void; onSetup: () => void }) {
  const brand = useBrand();
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center px-4 py-8">
      <div className="mb-copy-halo mb-8 text-center animate-in fade-in-0 slide-in-from-bottom-2 duration-300">
        <p className="mb-kicker">{brand.product}</p>
        <h1 className="mb-serif mt-3 text-[2.6rem] leading-[1.05] sm:text-6xl">What can I route for you?</h1>
        <span className="mb-rule mx-auto mt-5 w-24" />
        <p className="mx-auto mt-5 max-w-xl text-base text-muted-foreground sm:text-lg">
          {brand.tagline} I work out what you mean, ask at most one question, and hold actions for approval.
        </p>
      </div>
      {needsSetup && (
        <div className="mb-panel mb-6 flex flex-col items-start gap-3 p-4 sm:flex-row sm:items-center">
          <KeyRoundIcon className="size-5 shrink-0 text-kicker" />
          <div className="flex-1 text-sm">
            <p className="font-bold">Add your own API key to start</p>
            <p className="text-muted-foreground">Pick a provider and paste your key. It stays in this browser.</p>
          </div>
          <Button onClick={onSetup}>Open settings</Button>
        </div>
      )}
      <ul className="grid gap-3 sm:grid-cols-2">
        {EXAMPLES.map(({ icon: Icon, title, text }, i) => (
          <li key={title} className="animate-in fade-in-0 slide-in-from-bottom-2 fill-mode-both duration-300" style={{ animationDelay: `${60 + i * 50}ms` }}>
            <button
              type="button"
              onClick={() => onPick(text)}
              className="mb-panel group h-full w-full p-4 text-left transition-[border-color,transform] hover:-translate-y-0.5 hover:border-[var(--mb-blue-l)] motion-reduce:hover:translate-y-0"
            >
              <span className="flex items-center gap-2 text-[0.95rem] font-semibold">
                <Icon className="size-4 text-kicker" /> {title}
              </span>
              <span className="mt-1 block text-sm text-muted-foreground">{text}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-6 flex items-center justify-center gap-1.5 text-center text-xs text-muted-foreground">
        <ShieldCheckIcon className="size-3.5 text-success" /> Personal data is redacted before it reaches the provider, unless you turn it off for a chat.
      </p>
      <p className="mt-2 text-center text-xs text-muted-foreground">{brand.footer}</p>
    </div>
  );
}
