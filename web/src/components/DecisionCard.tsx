import { useState } from "react"
import {
  ChevronRight, CircleCheck, CircleHelp, GitCompareArrows, KeyRound, ListChecks, Send, ShieldQuestion, UserRound, Zap,
} from "lucide-react"
import type { Decision, DecisionRequest, ExpertItem, Json } from "@/lib/types"
import { cap, isEmpty, pct, pretty } from "@/lib/format"
import { cn } from "@/lib/utils"
import { useStore } from "@/lib/store"
import { CheckIcon, Chip } from "./bits"
import { Draft, Markdown } from "./ResultSection"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

export interface Prefs {
  remember: boolean
  share: "" | "department" | "general"
}

export const KIND: Record<string, { label: string; icon: React.ComponentType<{ className?: string }> }> = {
  clarify: { label: "Clarification", icon: CircleHelp },
  conflict: { label: "Conflicting sources", icon: GitCompareArrows },
  review: { label: "Review", icon: ListChecks },
  action: { label: "Approval", icon: Zap },
  scope_extension: { label: "Scope extension", icon: KeyRound },
  expert_review: { label: "Expert review", icon: UserRound },
}

const NEG = /^(reject|deny|no|nein|ablehnen|cancel|abort)\b/i

export function offersKnowledge(r: DecisionRequest) {
  return !!r.remember_option || r.kind === "conflict" || (r.kind === "clarify" && !r.context?.scope_choice)
}

function Details({ label, children }: { label: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <div>
      <button onClick={() => setOpen(!open)} className="flex items-center gap-1 text-[12px] text-zinc-500 hover:text-zinc-300">
        <ChevronRight className={cn("size-3 transition-transform", open && "rotate-90")} />
        {label}
      </button>
      {open && <div className="mt-1.5">{children}</div>}
    </div>
  )
}

function KV({ obj }: { obj: Json }) {
  const rows = Object.entries(obj).filter(([, v]) => !isEmpty(v))
  if (!rows.length) return null
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12px]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-zinc-500">{k}</dt>
          <dd className="min-w-0 break-words whitespace-pre-wrap text-zinc-300">{typeof v === "object" ? pretty(v) : String(v)}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Kind-specific context shown inside the card. Returns the keys it rendered. */
function KindContext({ r }: { r: DecisionRequest }) {
  const ctx = r.context || {}
  let skip: string[] = []
  const parts: React.ReactNode[] = []
  if (r.kind === "conflict") {
    const c = ctx.conflict || ctx
    const entries: Json[] = c.entries || c.sources || ctx.entries || []
    if (entries.length) {
      parts.push(
        <div key="cf" className={cn("grid gap-2", entries.length === 2 ? "grid-cols-2" : "grid-cols-1")}>
          {entries.map((e, i) => (
            <div key={i} className="min-w-0 rounded-md border border-border bg-black/20 p-2.5">
              <div className="mb-1 flex items-center gap-1.5 text-[11px] text-zinc-500">
                <span className="grid size-4 place-items-center rounded bg-white/[0.06] text-[10px] font-medium text-zinc-300">{String.fromCharCode(65 + i)}</span>
                <span className="truncate">{e.source || e.key}</span>
              </div>
              <p className="line-clamp-4 text-[12px] leading-snug text-zinc-300" title={e.text}>{e.text || pretty(e)}</p>
              <div className="mt-1.5 truncate text-[11px] text-zinc-500">
                {[e.version != null ? `v${e.version}` : null, e.status, e.valid_from ? `from ${e.valid_from}` : null].filter(Boolean).join(" · ")}
              </div>
            </div>
          ))}
        </div>
      )
      if (c.summary) parts.push(<Details key="why" label="Why this is a conflict"><p className="text-[12px] text-zinc-400">{c.summary}</p></Details>)
      skip = ["conflict", "entries", "sources", "summary", "conflict_id", "key"]
    }
  }
  if (r.kind === "action") {
    const act = ctx.action && typeof ctx.action === "object" ? ctx.action : {}
    const name = typeof ctx.action === "string" ? ctx.action : act.action || act.name || ctx.action_name
    if (name)
      parts.push(
        <div key="act" className="flex items-center gap-2 text-[12.5px]">
          <Zap className="size-3.5 text-zinc-500" />
          <span className="font-mono text-[12px] text-zinc-200">{name}</span>
          {ctx.description && <span className="truncate text-zinc-500">{ctx.description}</span>}
        </div>
      )
    const draft = ctx.draft || act.draft
    if (draft) parts.push(<Draft key="draft" draft={typeof draft === "object" ? draft : { body: String(draft) }} />)
    const args = ctx.args || act.args
    if (!isEmpty(args)) parts.push(<Details key="args" label="Arguments"><KV obj={args} /></Details>)
    skip = ["action", "proposed_action", "draft", "args", "why", "action_name", "description"]
  }
  if (r.kind === "scope_extension") {
    parts.push(
      <div key="sc" className="flex flex-wrap items-center gap-1.5 text-[12px] text-zinc-500">
        <span>Scope</span>
        <Chip>{ctx.scope_title || ctx.scope || "?"}</Chip>
        <span>needs</span>
        {(ctx.tables || []).map((t: string) => (
          <Chip key={t} className="border-warn/30 text-warn">{t}</Chip>
        ))}
      </div>
    )
    if (Array.isArray(ctx.requests) && ctx.requests.length)
      parts.push(
        <Details key="tried" label={`What the agent tried (${ctx.requests.length})`}>
          <ul className="space-y-1 text-[12px] text-zinc-400">
            {ctx.requests.map((q: Json, i: number) => (
              <li key={i}>
                <span className="text-zinc-500">{q.role} · {q.tool}</span> {String(q.why || "").replace(/^\w+ tried \w+: /, "")}
              </li>
            ))}
          </ul>
        </Details>
      )
    parts.push(<p key="hint" className="text-[11.5px] text-zinc-500">Allow once opens these tables for this run only. Deny keeps the scope and adds an open point.</p>)
    skip = ["tables", "scope", "scope_title", "requests", "step"]
  }
  if (r.kind === "clarify" && ctx.scope_choice) {
    parts.push(
      <div key="scopes" className="space-y-1">
        {(ctx.scopes || []).map((s: Json) => (
          <div key={s.id || s.title} className="rounded-md border border-border px-2.5 py-1.5">
            <div className="text-[12.5px] text-zinc-200">{s.title}</div>
            {s.description && <div className="line-clamp-2 text-[11.5px] text-zinc-500">{s.description}</div>}
          </div>
        ))}
      </div>
    )
    skip = ["scope_choice", "scopes", "why"]
  }
  if (r.kind === "clarify" && !ctx.scope_choice) {
    if (Array.isArray(ctx.assumptions) && ctx.assumptions.length)
      parts.push(
        <ul key="as" className="space-y-1">
          {ctx.assumptions.map((a: string, i: number) => (
            <li key={i} className="flex gap-2 text-[12px] text-zinc-400">
              <span className="mt-[7px] size-1 shrink-0 rounded-full bg-zinc-600" />
              {a}
            </li>
          ))}
        </ul>
      )
    if (Array.isArray(ctx.ambiguities) && ctx.ambiguities.length)
      parts.push(<Details key="amb" label={`Ambiguities (${ctx.ambiguities.length})`}><KV obj={Object.fromEntries(ctx.ambiguities.map((a: unknown, i: number) => [String(i + 1), a]))} /></Details>)
    skip = ["interpretation", "assumptions", "ambiguities", "hint"]
  }
  if (r.kind === "review") {
    const reasons = Array.isArray(ctx.reasons) ? ctx.reasons : []
    if (reasons.length)
      parts.push(
        <ul key="rs" className="space-y-1">
          {reasons.map((x: unknown, i: number) => (
            <li key={i} className="flex gap-2 text-[12px] text-zinc-400">
              <span className="mt-[7px] size-1 shrink-0 rounded-full bg-zinc-600" />
              {typeof x === "string" ? x : pretty(x)}
            </li>
          ))}
        </ul>
      )
    const checks: Json[] = Array.isArray(ctx.checks) ? ctx.checks : []
    if (checks.length || ctx.confidence != null)
      parts.push(
        <div key="ck" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-zinc-500">
          {ctx.confidence != null && <span>Confidence <span className="text-zinc-300">{pct(Number(ctx.confidence))}</span></span>}
          {checks.map((c) => (
            <span key={c.name} className="flex items-center gap-1" title={c.detail}>
              <CheckIcon status={c.status} className="size-3" />
              {c.name}
            </span>
          ))}
        </div>
      )
    if (typeof ctx.answer === "string" && ctx.answer)
      parts.push(
        <Details key="prev" label="Preview the answer">
          <div className="rounded-md border border-border bg-black/20 p-2.5"><Markdown text={ctx.answer} className="compact" /></div>
        </Details>
      )
    skip = ["reasons", "checks", "answer", "confidence"]
  }
  const rest = Object.fromEntries(Object.entries(ctx).filter(([k, v]) => !skip.includes(k) && !isEmpty(v)))
  if (!isEmpty(rest)) parts.push(<Details key="rest" label="More context"><KV obj={rest} /></Details>)
  return parts.length ? <div className="space-y-2.5">{parts}</div> : null
}

function Header({ r, right }: { r: DecisionRequest; right?: React.ReactNode }) {
  const k = KIND[r.kind] || { label: cap(r.kind), icon: CircleHelp }
  const Icon = k.icon
  return (
    <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-zinc-500">
      <Icon className="size-3.5" />
      <span>{k.label}</span>
      {right && <span className="ml-auto font-normal">{right}</span>}
    </div>
  )
}

export function AnsweredLine({ r, a, onOpen }: { r: DecisionRequest; a: Decision; onOpen: () => void }) {
  const k = KIND[r.kind] || { label: cap(r.kind) }
  const n = Object.keys(a.answers || {}).length
  return (
    <button onClick={onOpen} className="flex w-full items-center gap-2 rounded-md px-1 py-1 text-left text-[12px] text-zinc-500 hover:bg-white/[0.03]">
      <CircleCheck className="size-3.5 shrink-0 text-ok/80" />
      <span className="shrink-0">{k.label}</span>
      <span className="min-w-0 flex-1 truncate text-zinc-300">{r.kind === "expert_review" ? `${n} answer${n === 1 ? "" : "s"}` : a.choice}</span>
      <span className="shrink-0 text-zinc-600">{a.user}</span>
    </button>
  )
}

export function DecisionCard({
  r, answered, active, prefs, setPrefs, onSubmit, busy, highlight,
}: {
  r: DecisionRequest
  answered?: Decision
  active: boolean
  prefs: Prefs
  setPrefs: (p: Prefs) => void
  onSubmit: (choice: string, extra?: { answers?: Record<string, string> }) => void
  busy: boolean
  highlight?: boolean
}) {
  const [expanded, setExpanded] = useState(false)
  if (answered && !expanded) return <AnsweredLine r={r} a={answered} onOpen={() => setExpanded(true)} />
  if (r.kind === "expert_review") return <ExpertCard r={r} answered={answered} onSubmit={onSubmit} busy={busy} highlight={highlight} onCollapse={answered ? () => setExpanded(false) : undefined} />

  if (!answered && !active) {
    const k = KIND[r.kind] || { label: cap(r.kind) }
    return (
      <div className="flex items-center gap-2 px-1 py-1 text-[12px] text-zinc-500">
        <span className="size-3.5 shrink-0 rounded-full border border-dashed border-zinc-600" />
        <span className="shrink-0">Next: {k.label}</span>
        <span className="min-w-0 flex-1 truncate text-zinc-600">{r.question}</span>
      </div>
    )
  }
  let options = r.options || []
  if (r.kind === "action" && !options.length) options = ["Approve", "Reject"]
  const ctxEntries = (r.context?.conflict || r.context || {}).entries
  const letters = r.kind === "conflict" && Array.isArray(ctxEntries) && ctxEntries.length === options.length
  const stacked = !letters && (options.some((o) => o.length > 28) || options.length > 3)
  const canAct = !answered && active && !busy
  return (
    <div
      className={cn(
        "space-y-3 rounded-lg border bg-white/[0.025] p-3",
        answered ? "border-border" : "border-white/[0.1]",
        highlight && "ring-1 ring-brand/60"
      )}
    >
      <Header r={r} right={answered ? <button className="hover:text-zinc-300" onClick={() => setExpanded(false)}>Collapse</button> : null} />
      <p className="text-[13px] leading-relaxed text-zinc-100">{r.question}</p>
      <KindContext r={r} />
      {answered ? (
        <div className="flex items-center gap-2 border-t border-border pt-2.5 text-[12px] text-zinc-400">
          <CircleCheck className="size-3.5 text-ok/80" />
          <span className="text-zinc-200">{answered.choice}</span>
          <span className="text-zinc-600">by {answered.user}</span>
          {answered.remember && <span className="text-zinc-600">· saved</span>}
          {answered.promote_to && <span className="text-zinc-600">· shared with {answered.promote_to}</span>}
        </div>
      ) : (
        <>
          <div className={cn("gap-1.5", stacked ? "flex flex-col" : "flex flex-wrap")}>
            {options.map((o, i) => {
              const neg = NEG.test(o)
              return (
                <Button
                  key={o}
                  title={o}
                  size="sm"
                  disabled={!canAct}
                  variant={neg ? "destructive" : i === 0 && r.kind !== "conflict" ? "default" : "secondary"}
                  className={cn(stacked && "h-auto min-h-7 justify-start py-1.5 text-left whitespace-normal")}
                  onClick={() => onSubmit(o)}
                >
                  {stacked && r.kind === "conflict" && (
                    <span className="mr-0.5 grid size-4 shrink-0 place-items-center rounded bg-white/[0.08] text-[10px]">{String.fromCharCode(65 + i)}</span>
                  )}
                  <span className="line-clamp-2">{letters ? `Use ${String.fromCharCode(65 + i)}` : o}</span>
                </Button>
              )
            })}
          </div>
          {offersKnowledge(r) && (
            <div className="flex items-center gap-3 border-t border-border pt-2.5 text-[12px] text-zinc-400">
              <label className="flex cursor-pointer items-center gap-2">
                <Checkbox checked={prefs.remember || !!prefs.share} disabled={!!prefs.share} onCheckedChange={(v) => setPrefs({ ...prefs, remember: !!v })} />
                Save as my knowledge
              </label>
              <span className="ml-auto flex items-center gap-1.5">
                Share with
                <Select value={prefs.share || "me"} onValueChange={(v) => setPrefs({ ...prefs, share: v === "me" ? "" : (v as Prefs["share"]) })}>
                  <SelectTrigger size="sm" className="h-6 border-transparent bg-white/[0.04] px-2 text-[12px]">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent align="end">
                    <SelectItem value="me">Only me</SelectItem>
                    <SelectItem value="department">Department</SelectItem>
                    <SelectItem value="general">Everyone</SelectItem>
                  </SelectContent>
                </Select>
              </span>
            </div>
          )}
        </>
      )}
    </div>
  )
}

/* -------------------------------------------------------------- expert review */
function itemContext(it: ExpertItem): React.ReactNode {
  const c = it.context || {}
  if (it.kind === "conflict" && Array.isArray(c.entries))
    return (
      <div className="space-y-0.5">
        {c.entries.map((e: Json, i: number) => (
          <div key={i} className="truncate text-[11.5px] text-zinc-500" title={e.text}>
            <span className="text-zinc-400">{String(e.option || "").split(" ")[0]}</span> {e.text}
          </div>
        ))}
      </div>
    )
  if (it.kind === "release")
    return (
      <div className="text-[11.5px] text-zinc-500">
        Confidence {pct(c.confidence || 0)}
        {(c.failed_checks || []).length ? ` · not passed: ${c.failed_checks.join(", ")}` : ""}
      </div>
    )
  if (it.kind === "topic") return <div className="line-clamp-2 text-[11.5px] text-zinc-500">“{c.found_in}”</div>
  return null
}

function ExpertCard({
  r, answered, onSubmit, busy, highlight, onCollapse,
}: {
  r: DecisionRequest
  answered?: Decision
  onSubmit: (choice: string, extra?: { answers?: Record<string, string> }) => void
  busy: boolean
  highlight?: boolean
  onCollapse?: () => void
}) {
  const { user, setUser } = useStore()
  const ctx = r.context || {}
  const ex: Json = ctx.expert || {}
  const items = r.items || []
  const canAnswer = !answered && (r.assignee ? r.assignee === user : true)
  const [picks, setPicks] = useState<Record<string, string>>({})
  const [notes, setNotes] = useState<Record<string, string>>({})
  const ready = items.every((it) => picks[it.id])
  const send = () => {
    const answers: Record<string, string> = {}
    for (const it of items) answers[it.id] = picks[it.id] + (notes[it.id]?.trim() ? ` – ${notes[it.id].trim()}` : "")
    onSubmit("Send answers", { answers })
  }
  return (
    <div className={cn("space-y-3 rounded-lg border border-white/[0.1] bg-white/[0.025] p-3", highlight && "ring-1 ring-brand/60")}>
      <Header
        r={r}
        right={onCollapse ? <button className="hover:text-zinc-300" onClick={onCollapse}>Collapse</button> : ex.name ? <span>{ex.name}</span> : null}
      />
      <p className="text-[13px] leading-relaxed text-zinc-100">{r.question}</p>
      {r.audience === "expert" && ctx.asked_by && !answered && (
        <p className="text-[11.5px] leading-relaxed text-zinc-500">
          {ctx.asked_by} is outside the {ctx.domain} domain. Answers are saved as {ctx.domain} knowledge and not asked again.
        </p>
      )}
      <div className="divide-y divide-border rounded-md border border-border">
        {items.map((it, n) => {
          const given = answered?.answers?.[it.id]
          const opts = it.options || ["Yes", "No"]
          return (
            <div key={it.id} className="space-y-2 p-2.5">
              <div className="flex gap-2">
                <span className="mt-px text-[11.5px] tabular-nums text-zinc-600">{n + 1}</span>
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="text-[12.5px] leading-snug text-zinc-200">{it.question}</p>
                  {itemContext(it)}
                  {given && <p className="text-[12px] text-zinc-400">Answer: <span className="text-zinc-100">{given}</span></p>}
                </div>
              </div>
              {canAnswer && (
                <div className="flex items-center gap-2 pl-4">
                  <div className="flex shrink-0 rounded-md border border-border p-0.5">
                    {opts.map((o) => {
                      const on = picks[it.id] === o
                      const short = it.kind === "conflict" ? o.split(" ")[0] : o
                      return (
                        <button
                          key={o}
                          title={o}
                          disabled={busy}
                          onClick={() => setPicks({ ...picks, [it.id]: o })}
                          className={cn(
                            "h-6 rounded px-2.5 text-[12px] text-zinc-400 transition-colors hover:text-zinc-100",
                            on && (NEG.test(o) ? "bg-bad/20 text-[#ff9b9e]" : "bg-white/[0.1] text-zinc-50")
                          )}
                        >
                          {short}
                        </button>
                      )
                    })}
                  </div>
                  <Input
                    value={notes[it.id] || ""}
                    onChange={(e) => setNotes({ ...notes, [it.id]: e.target.value })}
                    placeholder="Note (optional)"
                    className="h-7 border-transparent bg-white/[0.03] text-[12px]"
                    disabled={busy}
                  />
                </div>
              )}
            </div>
          )
        })}
      </div>
      {answered ? (
        <p className="text-[12px] text-zinc-500">Answered by {answered.user}.</p>
      ) : canAnswer ? (
        <div className="flex items-center justify-between">
          <span className="text-[11.5px] text-zinc-500">{Object.keys(picks).length}/{items.length} answered</span>
          <Button size="sm" disabled={!ready || busy} onClick={send}>
            <Send />
            Send answers
          </Button>
        </div>
      ) : (
        <div className="flex items-center gap-2 border-t border-border pt-2.5">
          <ShieldQuestion className="size-3.5 shrink-0 text-zinc-500" />
          <span className="min-w-0 flex-1 truncate text-[11.5px] text-zinc-500">Only {ex.name || r.assignee} can answer</span>
          {r.assignee && (
            <Button size="sm" variant="ghost" className="h-6 shrink-0 px-2 text-[12px]" onClick={() => setUser(r.assignee!)}>
              Answer as expert
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
