import { cn } from "@/lib/utils";

/** Original mark: a track that diverges at a switch, with a signal lamp. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden className={cn("size-8 shrink-0", className)}>
      <rect width="32" height="32" rx="9" className="fill-primary" />
      <path d="M9 24V8" fill="none" strokeWidth="2.6" strokeLinecap="round" className="stroke-primary-foreground" opacity=".5" />
      <path d="M9 24v-6.5C9 14.5 11 12 14.5 12H23" fill="none" strokeWidth="2.6" strokeLinecap="round" className="stroke-primary-foreground" />
      <circle cx="23.5" cy="12" r="3.3" fill="#f2a33a" />
    </svg>
  );
}

export function Logo({ name, className }: { name: string; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <LogoMark />
      <span className="text-[1.05rem] font-extrabold tracking-tight">{name}</span>
    </span>
  );
}
