// Mirrors harness/contracts.py (only the fields the UI reads).
export type Json = Record<string, any>

export interface UseCase {
  id: string
  title: string
  department: string
  description?: string
  example_questions?: string[]
  experts?: { id: string; name: string; domain: string; contact?: string }[]
  user_domains?: Record<string, string>
  domain?: string | null
}

export interface RunSummary {
  id: string
  run_id: string
  usecase?: string
  question?: string
  user?: string
  status?: string
  created_at?: string
  confidence?: number | null
}

export interface HarnessEvent {
  seq: number
  run_id: string
  type: string
  role?: string | null
  summary: string
  data: Json
  at: string
  prev_hash: string
  hash: string
  audience: "user" | "tech"
}

export type DecisionKind = "clarify" | "conflict" | "review" | "action" | "scope_extension" | "expert_review"

export interface ExpertItem {
  id: string
  kind: "conflict" | "topic" | "question" | "release" | string
  key?: string
  question: string
  options?: string[]
  context?: Json
}

export interface DecisionRequest {
  id: string
  run_id: string
  kind: DecisionKind | string
  question: string
  options: string[]
  context: Json
  allow_free_text?: boolean
  remember_option?: boolean
  assignee?: string | null
  audience?: "user" | "expert"
  items?: ExpertItem[]
  // inbox extras
  usecase?: string
  usecase_title?: string
  run_question?: string
  asked_by?: string
  run_created_at?: string
}

export interface Decision {
  request_id: string
  run_id?: string
  choice: string
  remember?: boolean
  promote_to?: "user" | "department" | "general" | null
  user?: string
  comment?: string | null
  answers?: Record<string, string>
  at?: string
}

export interface Check {
  name: string
  status: "pass" | "warn" | "fail" | "skipped" | string
  weight?: number
  detail?: string
  evidence?: any[]
  rule_ids?: string[]
}

export interface Claim {
  text: string
  value?: any
  sources?: string[]
  query?: string | null
}

export interface RunResult {
  summary?: string
  answer: string
  claims?: Claim[]
  assumptions?: string[]
  open_points?: string[]
  drafts?: Json[]
  proposed_actions?: Json[]
}

export interface KnowledgeEntry {
  id: string
  key: string
  text: string
  scope: "user" | "department" | "general"
  owner: string
  source: string
  version: number
  status: string
  valid_from?: string | null
  valid_to?: string | null
  created_at?: string
  created_by?: string
  reason?: string | null
  history?: KnowledgeEntry[]
}

export interface ModelSpec {
  id: string
  label: string
  tier?: string
  price_in?: number | null
  price_out?: number | null
}

export interface ModelList {
  default: string
  models: ModelSpec[]
  live: boolean
}

export interface Health {
  ok: boolean
  llm: { mode: string; model?: string | null }
}

export interface Verify {
  ok: boolean
  message: string
  count: number | null
  last_hash?: string | null
}
