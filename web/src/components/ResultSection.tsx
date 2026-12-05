import { useState } from "react"
import { ChevronRight } from "lucide-react"
import type { Check, Claim, Json } from "@/lib/types"
import type { RunView } from "@/lib/derive"
import { markdown } from "@/lib/markdown"
import { humanize, isEmpty, pct, pretty } from "@/lib/format"
import { cn } from "@/lib/utils"
import { CheckIcon, Chip, Pre, SectionLabel } from "./bits"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"

export function Markdown({ text, className }: { text: string; className?: string }) {
  return <div className={cn("md", className)} dangerouslySetInnerHTML={{ __html: markdown(text) }} />
}

function confTone(v: number) {
  return v >= 0.75 ? "bg-ok" : v >= 0.5 ? "bg-warn" : "bg-bad"
}

export function Confidence({ value, explanation }: { value: number; explanation?: string }) {
  return (
    <div className="flex items-center gap-3" title={explanation}>
      <div className="h-1 w-28 overflow-hidden rounded-full bg-white/[0.07]">
        <div className={cn("h-full rounded-full", confTone(value))} style={{ width: `${Math.round(value * 100)}%` }} />
      </div>
      <span className="text-[12.5px] tabular-nums text-zinc-300">{pct(value)}</span>
      <span className="text-[12px] text-muted-foreground">confidence, computed from checks</span>
    </div>
  )
}

function CheckRow({ c }: { c: Check }) {
  const [open, setOpen] = useState(false)
  const hasMore = !!c.detail || !isEmpty(c.evidence) || !isEmpty(c.rule_ids)
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger
        disabled={!hasMore}
        className="group flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left hover:bg-white/[0.03] disabled:hover:bg-transparent"
      >
        <CheckIcon status={c.status} />
        <span className="shrink-0 text-[13px] text-zinc-200">{humanize(c.name)}</span>
        <span className="min-w-0 flex-1 truncate text-[12.5px] text-muted-foreground">{c.detail}</span>
        {hasMore && <ChevronRight className="size-3.5 shrink-0 text-zinc-600 transition-transform group-data-[state=open]:rotate-90" />}
      </CollapsibleTrigger>
      <CollapsibleContent className="pb-2 pl-8 pr-2">
        {c.detail && <p className="text-[12.5px] leading-relaxed text-zinc-400">{c.detail}</p>}
        {!isEmpty(c.rule_ids) && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {c.rule_ids!.map((r) => (
              <Chip key={r}>{r}</Chip>
            ))}
          </div>
        )}
        {!isEmpty(c.evidence) && <Pre className="mt-2">{pretty(c.evidence)}</Pre>}
      </CollapsibleContent>
    </Collapsible>
  )
}

function ClaimRow({ c }: { c: Claim }) {
  const [open, setOpen] = useState(false)
  const value = c.value != null && c.value !== "" ? (typeof c.value === "object" ? JSON.stringify(c.value) : String(c.value)) : null
  return (
    <div className="border-b border-border px-2 py-2 last:border-0">
      <div className="flex items-baseline gap-3">
        <span className="min-w-0 flex-1 text-[13px] text-zinc-300">{c.text}</span>
        {value && <span className="shrink-0 text-[13px] font-medium tabular-nums text-zinc-100">{value}</span>}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-1">
        {(c.sources || []).length ? (
          c.sources!.map((s) => <Chip key={s}>{s}</Chip>)
        ) : (
          <span className="text-[11.5px] text-bad">no source</span>
        )}
        {c.query && (
          <button onClick={() => setOpen(!open)} className="ml-1 text-[11.5px] text-zinc-500 hover:text-zinc-300">
            {open ? "Hide query" : "Show query"}
          </button>
        )}
      </div>
      {open && c.query && <Pre className="mt-2">{c.query}</Pre>}
    </div>
  )
}

function List({ title, items }: { title: string; items?: unknown[] }) {
  if (!items || !items.length) return null
  return (
    <div>
      <SectionLabel>{title}</SectionLabel>
      <ul className="space-y-1.5">
        {items.map((x, i) => (
          <li key={i} className="flex gap-2.5 text-[13px] leading-relaxed text-zinc-300">
            <span className="mt-[9px] size-1 shrink-0 rounded-full bg-zinc-600" />
            <span>{typeof x === "string" ? x : pretty(x)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function Draft({ draft }: { draft: Json }) {
  const body = draft.body || draft.text || draft.content
  const title = draft.subject || draft.title || draft.id || "Draft"
  const meta = Object.entries(draft).filter(([k, v]) => !["body", "text", "content", "subject", "title"].includes(k) && !isEmpty(v))
  return (
    <div className="rounded-lg border border-border bg-white/[0.02] p-3">
      <div className="text-[13px] font-medium text-zinc-200">{String(title)}</div>
      {!!meta.length && (
        <div className="mt-1 flex flex-wrap gap-x-3 text-[11.5px] text-muted-foreground">
          {meta.map(([k, v]) => (
            <span key={k}>
              {k}: <span className="text-zinc-400">{typeof v === "object" ? JSON.stringify(v) : String(v)}</span>
            </span>
          ))}
        </div>
      )}
      {body && <div className="mt-2 whitespace-pre-wrap text-[12.5px] leading-relaxed text-zinc-300">{typeof body === "string" ? body : pretty(body)}</div>}
    </div>
  )
}

function Details({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger className="flex items-center gap-1.5 text-[12.5px] text-muted-foreground hover:text-zinc-200">
        <ChevronRight className={cn("size-3.5 transition-transform", open && "rotate-90")} />
        {open ? "Hide details" : "Show details (checks, sources, assumptions)"}
      </CollapsibleTrigger>
      <CollapsibleContent className="mt-5 space-y-8">{children}</CollapsibleContent>
    </Collapsible>
  )
}

export function ResultSection({ d }: { d: RunView }) {
  const r = d.result
  if (!r) return null
  const checks = [...d.checks].sort((a, b) => order(a.status) - order(b.status))
  return (
    <section className="space-y-8">
      <div>
        <SectionLabel
          right={
            d.outcome ? (
              <span className="text-[11.5px] text-muted-foreground">{humanize(String(d.outcome))}</span>
            ) : null
          }
        >
          Result
        </SectionLabel>
        {r.summary && <p className="mb-3 text-[16px] leading-relaxed font-medium text-zinc-50">{r.summary}</p>}
        <Markdown text={r.answer || ""} />
        {d.confidence && (
          <div className="mt-5">
            <Confidence value={d.confidence.value} explanation={d.confidence.explanation} />
          </div>
        )}
      </div>

      <List title="Open points" items={r.open_points} />
      <Details>
        {!!checks.length && (
          <div>
            <SectionLabel right={<span className="text-[11.5px] text-muted-foreground">{summarize(checks)}</span>}>Checks</SectionLabel>
            <div className="-mx-2">{checks.map((c) => <CheckRow key={c.name} c={c} />)}</div>
          </div>
        )}

        {!!r.claims?.length && (
          <div>
            <SectionLabel>Sources per claim</SectionLabel>
            <div className="-mx-2 rounded-lg">{r.claims.map((c, i) => <ClaimRow key={i} c={c} />)}</div>
          </div>
        )}

        <List title="Assumptions" items={r.assumptions} />
      </Details>

      {!!r.drafts?.length && (
        <div>
          <SectionLabel>Drafts</SectionLabel>
          <div className="space-y-2">{r.drafts.map((dr, i) => <Draft key={i} draft={dr} />)}</div>
        </div>
      )}
      {!!r.proposed_actions?.length && (
        <List
          title="Proposed actions"
          items={r.proposed_actions.map((a) => `${a.action || a.name || "action"}${a.why ? ` — ${a.why}` : ""}`)}
        />
      )}
    </section>
  )
}

const order = (s: string) => ({ fail: 0, warn: 1, pass: 2, skipped: 3 })[s] ?? 4

function summarize(checks: Check[]) {
  const n = (s: string) => checks.filter((c) => c.status === s).length
  return [n("pass") && `${n("pass")} passed`, n("warn") && `${n("warn")} warnings`, n("fail") && `${n("fail")} failed`]
    .filter(Boolean)
    .join(" · ")
}
