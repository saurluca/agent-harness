import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { ArrowUp, Clock, Flag, Loader2, CircleX, Cpu } from "lucide-react"
import type { DecisionRequest, HarnessEvent } from "@/lib/types"
import type { RunView } from "@/lib/derive"
import { statusLabel, TERMINAL } from "@/lib/derive"
import { api, enc } from "@/lib/api"
import { cap } from "@/lib/format"
import { useStore } from "@/lib/store"
import { cn } from "@/lib/utils"
import { DecisionCard, type Prefs } from "./DecisionCard"
import { ResultSection } from "./ResultSection"
import { ScrollArea } from "@/components/ui/scroll-area"

type Item =
  | { t: "user"; key: string; text: string }
  | { t: "agent"; key: string; role?: string | null; text: string; tone?: "ok" | "bad" }
  | { t: "decision"; key: string; r: DecisionRequest }

const DEFAULT_PREFS: Prefs = { remember: false, share: "" }

function buildItems(events: HarnessEvent[], question?: string): Item[] {
  const out: Item[] = []
  for (const e of events) {
    const d = e.data || {}
    if (e.type === "run.started") out.push({ t: "user", key: `u${e.seq}`, text: d.question || question || "" })
    else if (e.type === "agent.message" && e.audience === "user")
      out.push({ t: "agent", key: `a${e.seq}`, role: e.role, text: e.summary.replace(/^(Clarifier|Planner|Executor|Checker|Actor):\s*/, "") })
    else if (e.type === "decision.requested") {
      const r = (d.request || d) as DecisionRequest
      if (r?.id && !out.some((x) => x.t === "decision" && x.r.id === r.id)) out.push({ t: "decision", key: r.id, r })
    } else if (e.type === "result") out.push({ t: "agent", key: `r${e.seq}`, role: e.role, text: e.summary, tone: "ok" })
    else if (e.type === "run.failed") out.push({ t: "agent", key: `f${e.seq}`, role: e.role, text: e.summary, tone: "bad" })
  }
  if (!out.length && question) out.push({ t: "user", key: "q", text: question })
  return out
}

/** Centre column of a run: header, the agent conversation with inline decision cards and result, and a sticky composer. */
export function Conversation({
  runId, d, events, question, focus, onAnswered, header,
}: {
  runId: string
  d: RunView
  events: HarnessEvent[]
  question?: string
  focus?: string
  onAnswered: () => void
  header: ReactNode
}) {
  const { user, refreshInbox, refreshRuns, modelLabel } = useStore()
  const runModel = events.find((e) => e.type === "run.started")?.data?.model as string | undefined
  const [prefs, setPrefsMap] = useState<Record<string, Prefs>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [text, setText] = useState("")
  const last = useRef<HTMLDivElement>(null)
  const items = useMemo(() => buildItems(events, question), [events, question])

  // The card the composer answers: the first open request this user may answer.
  const active = d.open.find((r) => r.kind !== "expert_review" || !r.assignee || r.assignee === user)
  const composerTarget = active && active.allow_free_text !== false && active.kind !== "expert_review" ? active : null

  // Focus a card from the route, otherwise bring the newest item into view
  // (its top, so a long result is read from the beginning).
  const answeredCount = Object.keys(d.answered).length
  const hasResult = !!d.result
  useEffect(() => {
    const el = focus ? document.getElementById(`card-${focus}`) : null
    if (el) el.scrollIntoView({ block: "center" })
    else last.current?.scrollIntoView({ block: "start" })
  }, [items.length, focus, answeredCount, hasResult])

  const submit = async (r: DecisionRequest, choice: string, extra?: { answers?: Record<string, string> }) => {
    if (!choice.trim()) return
    const p = prefs[r.id] || DEFAULT_PREFS
    setBusy(r.id)
    try {
      await api(`/api/runs/${enc(r.run_id || runId)}/decisions`, {
        body: {
          request_id: r.id,
          choice,
          remember: p.remember || !!p.share,
          promote_to: p.share || null,
          user,
          answers: extra?.answers || {},
        },
      })
      setText("")
      onAnswered()
      refreshInbox()
      refreshRuns()
    } catch {
      /* toast shown by api() */
    } finally {
      setBusy(null)
    }
  }

  const running = !TERMINAL.has(d.status) && !d.open.length
  const expert = d.expertWait[0]
  const ex = expert?.context?.expert || {}
  const hasResultItem = items.some((it) => it.t === "agent" && it.tone === "ok")
  const result = d.result ? (
    <div className="mt-3 rounded-xl border border-border bg-white/[0.015] px-5 py-5">
      <ResultSection d={d} />
    </div>
  ) : null

  const rendered = items.map((it, i) => {
    const ref = i === items.length - 1 && !(d.result && !hasResultItem) ? last : undefined
    if (it.t === "user")
      return (
        <div key={it.key} ref={ref} className="flex scroll-mt-6 justify-end">
          <div className="max-w-[85%] rounded-xl rounded-br-sm bg-white/[0.07] px-3.5 py-2 text-[13.5px] leading-relaxed text-zinc-100">{it.text}</div>
        </div>
      )
    if (it.t === "agent")
      return (
        <div key={it.key} ref={ref} className="flex scroll-mt-6 gap-2.5">
          <span
            className={cn(
              "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full bg-white/[0.06]",
              it.tone === "ok" && "bg-ok/15 text-ok",
              it.tone === "bad" && "bg-bad/15 text-bad"
            )}
          >
            {it.tone === "ok" ? <Flag className="size-3" /> : it.tone === "bad" ? <CircleX className="size-3" /> : <span className="size-1.5 rounded-full bg-zinc-400" />}
          </span>
          <div className="min-w-0 flex-1">
            {it.role && <div className="text-[11.5px] text-zinc-500">{cap(it.role)}</div>}
            <p className="text-[13.5px] leading-relaxed text-zinc-300">{it.text}</p>
            {it.tone === "ok" && result}
          </div>
        </div>
      )
    const r = it.r
    return (
      <div key={it.key} ref={ref} id={`card-${r.id}`} className="scroll-mt-6">
        <DecisionCard
          r={r}
          answered={d.answered[r.id]}
          active={active?.id === r.id || r.kind === "expert_review"}
          prefs={prefs[r.id] || DEFAULT_PREFS}
          setPrefs={(p) => setPrefsMap((m) => ({ ...m, [r.id]: p }))}
          onSubmit={(c, extra) => submit(r, c, extra)}
          busy={busy === r.id}
          highlight={focus === r.id && !d.answered[r.id]}
        />
      </div>
    )
  })

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="relative flex min-h-0 flex-1 flex-col">
        <div className="pointer-events-none absolute inset-x-0 top-0 z-10 h-6 bg-linear-to-b from-surface to-transparent" />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-6 bg-linear-to-t from-surface to-transparent" />
        <ScrollArea className="min-h-0 flex-1">
          <div className="mx-auto max-w-[720px] px-10 pt-2 pb-10">
            {header}
            <div className="mt-8 space-y-4">
              {rendered}
              {d.result && !hasResultItem && (
                <div ref={last} className="scroll-mt-6">
                  {result}
                </div>
              )}
              {expert && expert.assignee !== user && (
                <div className="flex items-center gap-2 pl-[30px] text-[12.5px] text-zinc-500">
                  <Clock className="size-3.5" />
                  Waiting for {ex.name || expert.assignee}
                  {ex.domain ? ` (${ex.domain})` : ""} · {(expert.items || []).length} question{(expert.items || []).length === 1 ? "" : "s"}
                </div>
              )}
              {running && (
                <div className="flex items-center gap-2 pl-[30px] text-[12.5px] text-zinc-500">
                  <Loader2 className="size-3.5 animate-spin" />
                  {statusLabel(d.status)}…
                </div>
              )}
            </div>
          </div>
        </ScrollArea>
      </div>

      <div className="mx-auto w-full max-w-[720px] shrink-0 px-10 pt-1 pb-4">
        <form
          className={cn(
            "rounded-xl border border-white/[0.08] bg-[#141417] shadow-[0_8px_24px_-12px_rgba(0,0,0,0.6)] transition-colors focus-within:border-white/[0.16]",
            !composerTarget && "opacity-60"
          )}
          onSubmit={(e) => {
            e.preventDefault()
            if (composerTarget) submit(composerTarget, text)
          }}
        >
          <textarea
            id="agent-reply"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault()
                if (composerTarget) submit(composerTarget, text)
              }
            }}
            disabled={!composerTarget || !!busy}
            rows={2}
            placeholder={composerTarget ? "Reply in your own words…" : "The agent asks here when it needs you"}
            className="block w-full resize-none bg-transparent px-3.5 pt-3 text-[13.5px] text-zinc-100 outline-none placeholder:text-zinc-600 disabled:cursor-not-allowed"
          />
          <div className="flex items-center justify-between px-2.5 pb-2.5">
            <span className="flex items-center gap-2 pl-1 text-[11.5px] text-zinc-600">
              {runModel && (
                <span className="flex items-center gap-1 text-zinc-500" title={`Model for this run: ${runModel}`}>
                  <Cpu className="size-3" />
                  {modelLabel(runModel)}
                </span>
              )}
              {composerTarget ? "↵ to send · answers the open question" : ""}
            </span>
            <button
              type="submit"
              disabled={!composerTarget || !text.trim() || !!busy}
              className="grid size-6 place-items-center rounded-md bg-zinc-100 text-zinc-900 transition-opacity disabled:opacity-25"
              aria-label="Send"
            >
              <ArrowUp className="size-3.5" />
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
