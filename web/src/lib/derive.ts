import type { Check, Decision, DecisionRequest, HarnessEvent, Json, RunResult } from "./types"

export const STEPS = [
  { label: "Clarify", roles: ["clarifier"], status: ["created", "clarifying"] },
  { label: "Plan", roles: ["planner"], status: ["planning"] },
  { label: "Execute", roles: ["executor"], status: ["executing"] },
  { label: "Check", roles: ["checker"], status: ["checking"] },
  { label: "Result", roles: ["actor"], status: ["done", "escalated"] },
] as const

export const ALERT_TYPES = new Set(["tool.blocked", "injection.detected"])
export const TERMINAL = new Set(["done", "failed", "escalated", "interrupted"])

export interface RunView {
  status: string
  requests: DecisionRequest[]
  answered: Record<string, Decision>
  open: DecisionRequest[]
  userOpen: DecisionRequest[]
  expertWait: DecisionRequest[]
  checks: Check[]
  result: RunResult | null
  outcome?: string
  interpretation?: string
  confidence: { value: number; explanation?: string } | null
  failure: HarnessEvent | null
  alerts: HarnessEvent[]
  stepIdx: number
  maxIdx: number
  scope: (Json & { extended: string[] }) | null
  lastUserEvent?: HarnessEvent
}

function stepFor(role?: string | null, status?: string | null): number | null {
  for (let i = 0; i < STEPS.length; i++) {
    if (role && (STEPS[i].roles as readonly string[]).includes(role)) return i
    if (status && (STEPS[i].status as readonly string[]).includes(status)) return i
  }
  return null
}

const num = (v: unknown) => {
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

export function deriveRun(events: HarnessEvent[], state: Json | null): RunView {
  const st = state || {}
  const d: RunView = {
    status: st.status,
    requests: [],
    answered: {},
    open: [],
    userOpen: [],
    expertWait: [],
    checks: [],
    result: null,
    confidence: null,
    failure: null,
    alerts: [],
    stepIdx: 0,
    maxIdx: 0,
    scope: null,
  }
  const checks: Record<string, Check> = {}
  for (const e of events) {
    const data = e.data || {}
    if (e.type === "run.status" && (data.status || data.to)) d.status = data.status || data.to
    if (e.type === "run.finished") d.status = data.status || (d.status === "escalated" ? "escalated" : "done")
    if (e.type === "run.failed") {
      d.status = "failed"
      d.failure = e
    }
    if (e.type === "decision.requested") {
      const r = (data.request || data) as DecisionRequest
      if (r?.id && !d.requests.some((x) => x.id === r.id)) d.requests.push(r)
    }
    if (e.type === "decision.received") {
      const dec = (data.decision || data) as Decision
      if (dec?.request_id) d.answered[dec.request_id] = dec
    }
    if (e.type === "scope.selected") d.scope = { ...data, extended: [] }
    if (e.type === "scope.extended" && d.scope) {
      d.scope.extended.push(...(data.tables || []))
      d.scope.tables = data.all_tables || d.scope.tables
    }
    if (e.type === "check.result") {
      const list = Array.isArray(data.checks) ? data.checks : [data.check || data]
      for (const c of list) if (c && c.name) checks[c.name] = c
    }
    if (e.type === "confidence") {
      const v = num(data.value ?? data.confidence ?? data.score)
      if (v != null) d.confidence = { value: v > 1 ? v / 100 : v, explanation: e.summary }
    }
    if (e.type === "result") {
      d.result = data.result || data
      d.outcome = data.outcome
      d.interpretation = data.interpretation
    }
    if (ALERT_TYPES.has(e.type)) d.alerts.push(e)
    if (e.audience === "user") d.lastUserEvent = e
    let idx: number | null = null
    if (e.type === "agent.handoff") idx = stepFor(data.to || data.to_role || e.role, null)
    else if (e.type === "run.status") idx = stepFor(null, data.status || data.to)
    else if (e.type === "result" || e.type === "run.finished") idx = 4
    else if (e.role && e.type !== "decision.received") idx = stepFor(e.role, null)
    if (idx != null) {
      d.stepIdx = idx
      d.maxIdx = Math.max(d.maxIdx, idx)
    }
  }
  d.checks = Object.values(checks)
  if (!d.checks.length && Array.isArray(st.checks)) d.checks = st.checks
  if (!d.result && st.result) d.result = st.result
  if (!d.confidence && st.confidence != null) d.confidence = { value: st.confidence }
  if (!d.scope && st.scope) d.scope = { extended: [], ...st.scope }
  if (!d.status) d.status = "created"
  if (st.status_note || st.live === false) {
    if (!TERMINAL.has(d.status)) d.status = "interrupted"
  }
  d.open = d.requests.filter((r) => !d.answered[r.id])
  d.expertWait = d.open.filter((r) => r.audience === "expert")
  d.userOpen = d.open.filter((r) => r.audience !== "expert")
  if (d.status === "interrupted") {
    d.open = []
    d.userOpen = []
    d.expertWait = []
  }
  return d
}

export function displayStatus(d: Pick<RunView, "status" | "userOpen" | "expertWait">): string {
  if (d.userOpen.length) return "waiting_for_user"
  if (d.expertWait.length) return "waiting_for_expert"
  return d.status
}

export const STATUS_LABEL: Record<string, string> = {
  created: "Starting",
  clarifying: "Clarifying",
  planning: "Planning",
  executing: "Executing",
  checking: "Checking",
  waiting_for_user: "Needs you",
  waiting_for_expert: "Waiting for expert",
  done: "Done",
  escalated: "Escalated",
  failed: "Failed",
  interrupted: "Interrupted",
}

export const statusLabel = (s?: string) => (s ? STATUS_LABEL[s] || s : "–")

/** One of: running | waiting | expert | done | escalated | failed | idle */
export function statusTone(s?: string): string {
  switch (s) {
    case "done":
      return "done"
    case "failed":
      return "failed"
    case "escalated":
      return "escalated"
    case "waiting_for_user":
      return "waiting"
    case "waiting_for_expert":
      return "expert"
    case "interrupted":
    case undefined:
      return "idle"
    default:
      return "running"
  }
}
