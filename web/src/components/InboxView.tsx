import { Inbox, UserRound, CircleHelp } from "lucide-react"
import { useStore } from "@/lib/store"
import { relTime } from "@/lib/format"
import { KIND } from "./DecisionCard"
import { ScrollArea } from "@/components/ui/scroll-area"

export function InboxView() {
  const { inbox, user, go } = useStore()
  return (
    <ScrollArea className="h-full flex-1">
      <div className="mx-auto max-w-[760px] px-10 pt-7 pb-16">
        <div className="flex items-baseline justify-between">
          <h1 className="text-[15px] font-semibold text-zinc-100">Inbox</h1>
          <span className="text-[12px] text-zinc-500">Decisions waiting for {user}</span>
        </div>
        <div className="mt-5">
          {!inbox.length ? (
            <div className="flex flex-col items-center rounded-xl border border-dashed border-white/[0.08] py-16 text-center">
              <Inbox className="size-5 text-zinc-600" />
              <p className="mt-3 text-[13px] text-zinc-400">Nothing waiting for you</p>
              <p className="mt-1 text-[12px] text-zinc-600">Expert reviews and open questions from your runs show up here.</p>
            </div>
          ) : (
            <div className="divide-y divide-border overflow-hidden rounded-xl border border-border">
              {inbox.map((r) => {
                const k = KIND[r.kind] || { label: r.kind, icon: CircleHelp }
                const Icon = r.audience === "expert" ? UserRound : k.icon
                const n = (r.items || []).length
                return (
                  <button
                    key={r.id}
                    onClick={() => go({ view: "run", id: r.run_id, focus: r.id })}
                    className="flex w-full items-center gap-3.5 px-4 py-3 text-left transition-colors hover:bg-white/[0.025]"
                  >
                    <span className="grid size-7 shrink-0 place-items-center rounded-md bg-white/[0.05] text-zinc-400">
                      <Icon className="size-3.5" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] text-zinc-100">{r.run_question || r.question}</div>
                      <div className="mt-0.5 truncate text-[12px] text-zinc-500">
                        {k.label}
                        {n ? ` · ${n} question${n === 1 ? "" : "s"}` : ""} · {r.usecase_title || r.usecase}
                        {r.asked_by && r.asked_by !== user ? ` · asked by ${r.asked_by}` : ""}
                      </div>
                    </div>
                    <span className="shrink-0 text-[11.5px] text-zinc-600">{relTime(r.run_created_at)}</span>
                  </button>
                )
              })}
            </div>
          )}
        </div>
      </div>
    </ScrollArea>
  )
}
