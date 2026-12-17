import { ClipboardListIcon, MoreHorizontalIcon, PanelLeftCloseIcon, PencilIcon, SearchIcon, SettingsIcon, SquarePenIcon, Trash2Icon } from "lucide-react";
import { useMemo, useState } from "react";
import type { Conversation } from "@/lib/types";
import { cn, relativeDay } from "@/lib/utils";
import { useBrand } from "./BrandContext";
import { Button } from "./ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "./ui/dropdown-menu";

interface Props {
  chats: Conversation[];
  activeId: string | null;
  open: boolean;
  isReviewer: boolean;
  onClose: () => void;
  onNew: () => void;
  onSelect: (id: string) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onSettings: () => void;
}

const ORDER = ["Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older"];

export function Sidebar({ chats, activeId, open, isReviewer, onClose, onNew, onSelect, onRename, onDelete, onSettings }: Props) {
  const brand = useBrand();
  const [q, setQ] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  const groups = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const list = [...chats]
      .sort((a, b) => b.updatedAt - a.updatedAt)
      .filter((c) => !needle || c.title.toLowerCase().includes(needle) || c.messages.some((m) => m.content.toLowerCase().includes(needle)));
    const map = new Map<string, Conversation[]>();
    for (const c of list) {
      const g = relativeDay(c.updatedAt);
      map.set(g, [...(map.get(g) ?? []), c]);
    }
    return ORDER.filter((g) => map.has(g)).map((g) => [g, map.get(g)!] as const);
  }, [chats, q]);

  return (
    <>
      <div className={cn("fixed inset-0 z-30 bg-black/40 md:hidden", open ? "block animate-in fade-in-0" : "hidden")} onClick={onClose} aria-hidden />
      <aside
        aria-label="Chat history"
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-[17.5rem] flex-col border-r bg-sidebar backdrop-blur-xl transition-transform duration-200 md:static md:z-auto md:m-3 md:mr-0 md:rounded-[18px] md:border",
          open ? "translate-x-0" : "-translate-x-full md:hidden",
        )}
      >
        <div className="flex h-14 items-center justify-between px-3">
          <span className="mb-kicker">Chats</span>
          <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Close sidebar">
            <PanelLeftCloseIcon />
          </Button>
        </div>
        <div className="space-y-2 px-3 pb-2">
          <Button variant="outline" className="w-full justify-start" onClick={onNew}>
            <SquarePenIcon /> New chat
          </Button>
          <div className="relative">
            <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <label htmlFor="chat-search" className="sr-only">
              Search chats
            </label>
            <input
              id="chat-search"
              type="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search chats"
              className="h-9 w-full rounded-lg border border-input/50 bg-card pl-8 pr-2 text-sm placeholder:text-muted-foreground focus-visible:border-ring"
            />
          </div>
        </div>
        <nav className="flex-1 overflow-y-auto px-2 pb-2">
          {groups.length === 0 && <p className="px-2 py-6 text-center text-sm text-muted-foreground">{q ? "No chats match." : "Your chats appear here. They're stored only in this browser."}</p>}
          {groups.map(([g, items]) => (
            <div key={g} className="mt-3">
              <h2 className="px-2 pb-1 text-xs font-bold text-muted-foreground">{g}</h2>
              <ul>
                {items.map((c) => (
                  <li key={c.id} className="group relative">
                    {renaming === c.id ? (
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          onRename(c.id, draft.trim() || c.title);
                          setRenaming(null);
                        }}
                      >
                        <label htmlFor={`rename-${c.id}`} className="sr-only">
                          Rename chat
                        </label>
                        <input
                          id={`rename-${c.id}`}
                          autoFocus
                          value={draft}
                          onChange={(e) => setDraft(e.target.value)}
                          onBlur={() => {
                            onRename(c.id, draft.trim() || c.title);
                            setRenaming(null);
                          }}
                          onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
                          className="h-9 w-full rounded-lg border border-ring bg-card px-2 text-sm"
                        />
                      </form>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => onSelect(c.id)}
                          aria-current={c.id === activeId ? "page" : undefined}
                          className={cn(
                            "flex h-9 w-full items-center rounded-lg pl-2 pr-9 text-left text-sm transition-colors hover:bg-accent",
                            c.id === activeId && "bg-accent font-semibold text-accent-foreground",
                          )}
                        >
                          <span className="truncate">{c.title}</span>
                        </button>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <button
                              type="button"
                              aria-label={`Options for ${c.title}`}
                              className="absolute right-1 top-1/2 grid size-7 -translate-y-1/2 place-items-center rounded-md text-muted-foreground opacity-100 hover:bg-background hover:text-foreground data-[state=open]:opacity-100 md:opacity-0 md:group-hover:opacity-100 md:focus-visible:opacity-100"
                            >
                              <MoreHorizontalIcon className="size-4" />
                            </button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem
                              onSelect={() => {
                                setDraft(c.title);
                                setRenaming(c.id);
                              }}
                            >
                              <PencilIcon /> Rename
                            </DropdownMenuItem>
                            <DropdownMenuItem className="text-destructive data-[highlighted]:text-destructive" onSelect={() => onDelete(c.id)}>
                              <Trash2Icon /> Delete
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="space-y-1 border-t p-2">
          <a href="/review" className="flex h-9 items-center gap-2 rounded-lg px-2 text-sm font-semibold hover:bg-accent">
            <ClipboardListIcon className="size-4" /> Review queue {isReviewer ? "" : <span className="text-xs font-normal text-muted-foreground">(reviewers)</span>}
          </a>
          <button type="button" onClick={onSettings} className="flex h-9 w-full items-center gap-2 rounded-lg px-2 text-sm font-semibold hover:bg-accent">
            <SettingsIcon className="size-4" /> Settings
          </button>
          <p className="px-2 pt-1 text-[0.7rem] leading-snug text-muted-foreground">{brand.footer}</p>
        </div>
      </aside>
    </>
  );
}
