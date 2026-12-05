import { useCallback, useEffect, useState } from "react"
import { ArrowUpRight, ChevronRight, RefreshCw } from "lucide-react"
import { useStore } from "@/lib/store"
import { api, enc } from "@/lib/api"
import type { KnowledgeEntry } from "@/lib/types"
import { relTime } from "@/lib/format"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { ScrollArea } from "@/components/ui/scroll-area"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

const GROUPS: { scope: KnowledgeEntry["scope"]; title: string }[] = [
  { scope: "user", title: "Mine" },
  { scope: "department", title: "Department" },
  { scope: "general", title: "General" },
]

function Row({ e, onPromote }: { e: KnowledgeEntry; onPromote: (e: KnowledgeEntry, to: "department" | "general") => void }) {
  const [open, setOpen] = useState(false)
  const hist = (e.history || []).filter((h) => h.id !== e.id)
  return (
    <div className="group">
      <div className="flex items-start gap-3 px-4 py-2.5">
        <button onClick={() => setOpen(!open)} className="flex min-w-0 flex-1 items-start gap-2 text-left">
          <ChevronRight className={cn("mt-1 size-3 shrink-0 text-zinc-600 transition-transform", open && "rotate-90")} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="truncate text-[13px] font-medium text-zinc-200">{e.key}</span>
              <span className="shrink-0 rounded bg-white/[0.05] px-1 text-[10.5px] tabular-nums text-zinc-400">v{e.version}</span>
              {e.status !== "approved" && <span className="shrink-0 text-[11px] text-warn">{e.status}</span>}
            </div>
            <p className={cn("mt-0.5 text-[12.5px] leading-relaxed text-zinc-400", !open && "line-clamp-1")}>{e.text}</p>
          </div>
        </button>
        {e.scope !== "general" ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="sm" className="h-6 shrink-0 px-2 text-[12px]">
                <ArrowUpRight />
                Promote
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>Share as a new version with</DropdownMenuLabel>
              {e.scope === "user" && <DropdownMenuItem onSelect={() => onPromote(e, "department")}>Department</DropdownMenuItem>}
              <DropdownMenuItem onSelect={() => onPromote(e, "general")}>Everyone</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        ) : (
          <span className="w-[76px]" />
        )}
      </div>
      {open && (
        <div className="space-y-1.5 pr-4 pb-3 pl-9 text-[12px] text-zinc-500">
          <div>
            {[e.owner, e.source, e.created_by && e.created_by !== "system" ? `by ${e.created_by}` : null, e.created_at ? relTime(e.created_at) : null,
              e.valid_from ? `valid ${e.valid_from}${e.valid_to ? ` – ${e.valid_to}` : ""}` : null].filter(Boolean).join(" · ")}
          </div>
          {e.reason && <div>Reason: {e.reason}</div>}
          {hist.length > 0 && (
            <div className="space-y-1 border-l border-border pl-3">
              {(e.history || []).map((h) => (
                <div key={h.id} className="truncate">
                  <span className="text-zinc-400">v{h.version}</span> · {h.scope} · {h.status} · {h.created_by} — {h.text}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export function KnowledgeView() {
  const { user, uc } = useStore()
  const [entries, setEntries] = useState<KnowledgeEntry[] | null>(null)
  const load = useCallback(() => {
    api<KnowledgeEntry[]>(`/api/knowledge?user=${enc(user)}${uc ? `&usecase=${enc(uc.id)}` : ""}`)
      .then(setEntries)
      .catch(() => setEntries([]))
  }, [user, uc])
  useEffect(load, [load])

  const promote = async (e: KnowledgeEntry, to: "department" | "general") => {
    try {
      await api(`/api/knowledge/${enc(e.id)}/promote`, { body: { to, by: user } })
      load()
    } catch {
      /* toast */
    }
  }

  return (
    <ScrollArea className="h-full flex-1">
      <div className="mx-auto max-w-[860px] px-10 pt-7 pb-16">
        <div className="flex items-baseline gap-3">
          <h1 className="text-[15px] font-semibold text-zinc-100">Knowledge</h1>
          <span className="text-[12px] text-zinc-500">
            Visible to {user}
            {uc ? ` · ${uc.department}` : ""}
          </span>
          <Button variant="ghost" size="icon-sm" className="ml-auto" onClick={load} aria-label="Refresh">
            <RefreshCw />
          </Button>
        </div>
        <div className="mt-5 space-y-8">
          {GROUPS.map((g) => {
            const list = (entries || []).filter((e) => e.scope === g.scope)
            return (
              <section key={g.scope}>
                <div className="mb-2 flex items-center gap-2 text-[12px] font-medium text-zinc-500">
                  {g.title}
                  <span className="text-zinc-700">{list.length}</span>
                </div>
                {list.length ? (
                  <div className="divide-y divide-border rounded-xl border border-border">
                    {list.map((e) => (
                      <Row key={e.id} e={e} onPromote={promote} />
                    ))}
                  </div>
                ) : (
                  <div className="rounded-xl border border-dashed border-white/[0.07] px-4 py-3 text-[12.5px] text-zinc-600">
                    {entries === null ? "Loading…" : "No entries"}
                  </div>
                )}
              </section>
            )
          })}
        </div>
      </div>
    </ScrollArea>
  )
}
