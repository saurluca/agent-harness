import { useEffect, useMemo, useRef, useState } from "react"
import { ArrowUp, Clock, Flag, Loader2, CircleX } from "lucide-react"
import type { DecisionRequest, HarnessEvent } from "@/lib/types"
import type { RunView } from "@/lib/derive"
import { displayStatus, statusLabel, TERMINAL } from "@/lib/derive"
import { api, enc } from "@/lib/api"
import { cap, pct } from "@/lib/format"
import { useStore } from "@/lib/store"
import { cn } from "@/lib/utils"
import { StatusDot } from "./bits"
import { DecisionCard, type Prefs } from "./DecisionCard"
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

export function AgentPanel({
  runId, d, events, question, focus, onAnswered,
}: {
  runId: string
  d: RunView
  events: HarnessEvent[]
  question?: string
  focus?: string
  onAnswered: () => void
}) {
  const { user, refreshInbox, refreshRuns } = useStore()
  const [prefs, setPrefsMap] = useState<Record<string, Prefs>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [text, setText] = useState("")
  const bottom = useRef<HTMLDivElement>(null)
  const items = useMemo(() => buildItems(events, question), [events, question])

  // The card the composer answers: the first open request this user may answer.
  const active = d.open.find((r) => r.kind !== "expert_review" || !r.assignee || r.assignee === user)
  const composerTarget = active && active.allow_free_text !== false && active.kind !== "expert_review" ? active : null

  useEffect(() => {
    const el = focus ? document.getElementById(`card-${focus}`) : null
    if (el) el.scrollIntoView({ block: "center" })
    else bottom.current?.scrollIntoView({ block: "end" })
  }, [items.length, focus, Object.keys(d.answered).length])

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

  const status = displayStatus(d)
  const running = !TERMINAL.has(d.status) && !d.open.length
  const expert = d.expertWait[0]
  const ex = expert?.context?.expert || {}

  return (
    <aside className="m-2 ml-0 flex w-[392px] shrink-0 flex-col overflow-hidden rounded-xl border border-white/[0.08] bg-[#121215] shadow-[0_16px_48px_-12px_rgba(0,0,0,0.7)]">
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-4">
        <span className="text-[13px] font-medium text-zinc-100">Agent</span>
        <span className="ml-auto flex items-center gap-1.5 text-[12px] text-zinc-400">
          <StatusDot status={status} />
          {statusLabel(status)}
        </span>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-3 px-4 py-4">
          {items.map((it) => {
            if (it.t === "user")
              return (
                <div key={it.key} className="flex justify-end">
                  <div className="max-w-[85%] rounded-lg rounded-br-sm bg-white/[0.07] px-3 py-2 text-[13px] leading-relaxed text-zinc-100">{it.text}</div>
                </div>
              )
            if (it.t === "agent")
              return (
                <div key={it.key} className="flex gap-2.5">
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
                    {it.role && <div className="text-[11px] text-zinc-500">{cap(it.role)}</div>}
                    <p className="text-[13px] leading-relaxed text-zinc-300">{it.text}</p>
                  </div>
                </div>
              )
            const r = it.r
            return (
              <div key={it.key} id={`card-${r.id}`}>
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
          })}
          {expert && expert.assignee !== user && (
            <div className="flex items-center gap-2 px-1 text-[12px] text-zinc-500">
              <Clock className="size-3.5" />
              Waiting for {ex.name || expert.assignee}
              {ex.domain ? ` (${ex.domain})` : ""} · {(expert.items || []).length} question{(expert.items || []).length === 1 ? "" : "s"}
            </div>
          )}
          {running && (
            <div className="flex items-center gap-2 px-1 text-[12px] text-zinc-500">
              <Loader2 className="size-3.5 animate-spin" />
              {statusLabel(d.status)}…
            </div>
          )}
          {d.result && d.confidence && TERMINAL.has(d.status) && (
            <div className="px-1 text-[11.5px] text-zinc-600">Confidence {pct(d.confidence.value)} · see the result on the left</div>
          )}
          <div ref={bottom} />
        </div>
      </ScrollArea>

      <div className="shrink-0 border-t border-border p-3">
        <form
          className={cn(
            "rounded-lg border border-white/[0.08] bg-white/[0.02] transition-colors focus-within:border-white/[0.16]",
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
            className="block w-full resize-none bg-transparent px-3 pt-2.5 text-[13px] text-zinc-100 outline-none placeholder:text-zinc-600 disabled:cursor-not-allowed"
          />
          <div className="flex items-center justify-between px-2 pb-2">
            <span className="pl-1 text-[11px] text-zinc-600">{composerTarget ? "↵ to send · answers the open question" : ""}</span>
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
    </aside>
  )
}
