"""Shared contracts of the harness. Every module talks through these types.

Nothing in here knows about a specific use case. Use-case specifics live only in
`usecases/*.yaml` (validated by `UseCaseConfig`).
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# --------------------------------------------------------------------------- #
# Use-case config (the ONLY per-use-case artefact)
# --------------------------------------------------------------------------- #
class DataClass(str, Enum):
    public = "public"
    internal = "internal"
    confidential = "confidential"
    personal = "personal"  # PII


class DataSource(BaseModel):
    """A table the data MCP exposes (read-only)."""
    name: str                                   # table name used in SQL
    path: str                                   # CSV path relative to repo root
    description: str = ""
    data_class: DataClass = DataClass.internal
    untrusted_text_columns: list[str] = []      # free text written by outsiders -> injection scan
    personal_columns: list[str] = []            # PII, never in output
    confidential_columns: list[str] = []        # internal info, never in output


class KnowledgeSource(BaseModel):
    """A CSV of knowledge rows loaded into the Knowledge Hub (department scope)."""
    name: str
    path: str
    key_column: str                              # rows with same key = same concept -> conflict if they differ
    text_columns: list[str]                      # columns forming the knowledge text
    version_column: str | None = None
    status_column: str | None = None             # e.g. 'draft' -> not approved
    valid_from_column: str | None = None
    valid_to_column: str | None = None
    description: str = ""


class ActionSpec(BaseModel):
    name: str                                    # e.g. "send_email"
    description: str = ""
    requires_approval: bool = True               # always true in this harness; kept explicit


class EscalationRules(BaseModel):
    on_conflict: bool = True                     # contradicting knowledge -> ask user
    on_injection: bool = True                    # injection found in data -> show user
    confidence_threshold: float = 0.75           # below -> user review
    keywords: list[str] = []                     # free-text triggers, e.g. "lawyer", "injured"


class OutputRules(BaseModel):
    forbid_personal_data: bool = True
    forbid_confidential: bool = True
    require_sources: bool = True                 # every claim must cite source ids / queries
    rules: list[str] = []                        # natural-language rules checked by the checker
    rules_source: str | None = None              # optional knowledge source holding rules (e.g. guidelines)


class UseCaseConfig(BaseModel):
    id: str
    title: str
    department: str                              # knowledge scope + policy owner
    description: str = ""
    data_sources: list[DataSource] = []
    knowledge_sources: list[KnowledgeSource] = []
    allowed_actions: list[ActionSpec] = []       # empty = read + draft only
    checks: list[str] = Field(default_factory=lambda: [
        "data_quality", "injection_scan", "pii_output", "confidential_output",
        "independent_recompute", "rule_compliance", "source_coverage",
    ])
    output: OutputRules = OutputRules()
    escalation: EscalationRules = EscalationRules()
    example_questions: list[str] = []            # shown in UI only


# --------------------------------------------------------------------------- #
# Roles and permissions
# --------------------------------------------------------------------------- #
class Role(str, Enum):
    clarifier = "clarifier"
    planner = "planner"
    executor = "executor"
    checker = "checker"
    actor = "actor"
    external = "external"      # an external agent tool (Claude Code / Codex) via MCP


# tool name -> roles allowed to call it. The proxy enforces this AND the use-case config.
ROLE_PERMISSIONS: dict[str, set[Role]] = {
    "list_tables":        {Role.planner, Role.executor, Role.checker, Role.external},
    "describe_table":     {Role.planner, Role.executor, Role.checker, Role.external},
    "sql_query":          {Role.executor, Role.checker, Role.external},
    "python_exec":        {Role.executor, Role.checker},
    "knowledge_search":   {Role.clarifier, Role.planner, Role.executor, Role.checker, Role.external},
    "knowledge_conflicts": {Role.clarifier, Role.planner, Role.checker},
    "data_quality_profile": {Role.planner, Role.executor, Role.checker, Role.external},
    "execute_action":     {Role.actor},   # only after an approved Decision
}


# --------------------------------------------------------------------------- #
# Tool calls through the proxy
# --------------------------------------------------------------------------- #
class ToolCall(BaseModel):
    tool: str
    args: dict[str, Any] = {}
    role: Role
    run_id: str


class ToolResult(BaseModel):
    tool: str
    ok: bool
    blocked: bool = False
    reason: str | None = None                    # why blocked / error
    content: Any = None                          # JSON-serialisable
    untrusted: bool = True                       # tool output is DATA, never instructions
    injection_hits: list[dict] = []              # [{source, row_id, column, snippet, pattern}]
    result_hash: str | None = None


# --------------------------------------------------------------------------- #
# Knowledge Hub
# --------------------------------------------------------------------------- #
class Scope(str, Enum):
    user = "user"
    department = "department"
    general = "general"


class KnowledgeEntry(BaseModel):
    id: str
    key: str                                     # concept, e.g. "Sales (units)" or "G05"
    text: str
    scope: Scope
    owner: str                                   # user id or department name
    source: str                                  # file / "decision:<run_id>"
    version: int = 1
    status: Literal["approved", "draft", "superseded"] = "approved"
    valid_from: str | None = None
    valid_to: str | None = None
    created_at: str = Field(default_factory=now_iso)
    created_by: str = "system"
    reason: str | None = None
    meta: dict[str, Any] = {}


class Conflict(BaseModel):
    id: str
    key: str
    entries: list[KnowledgeEntry]
    summary: str                                 # what contradicts what
    resolved_by: str | None = None               # knowledge entry id of the decision


# --------------------------------------------------------------------------- #
# Human-in-the-loop
# --------------------------------------------------------------------------- #
class DecisionKind(str, Enum):
    clarify = "clarify"          # confirm the interpretation of the task
    conflict = "conflict"        # pick between contradicting sources
    review = "review"            # low confidence / failed checks -> accept or reject
    action = "action"            # approve an action (send email, ...)


class DecisionRequest(BaseModel):
    id: str
    run_id: str
    kind: DecisionKind
    question: str
    options: list[str]                           # user picks one, or free text
    context: dict[str, Any] = {}                 # sources, conflict, check results
    allow_free_text: bool = True
    remember_option: bool = False                # offer "save as my knowledge"


class Decision(BaseModel):
    request_id: str
    run_id: str
    choice: str                                  # option text or free text
    remember: bool = False                       # store as user knowledge
    promote_to: Scope | None = None              # explicit promotion (department/general)
    user: str = "demo-user"
    comment: str | None = None
    at: str = Field(default_factory=now_iso)


# --------------------------------------------------------------------------- #
# Checks and result
# --------------------------------------------------------------------------- #
class CheckStatus(str, Enum):
    passed = "pass"
    warn = "warn"
    failed = "fail"
    skipped = "skipped"


class CheckResult(BaseModel):
    name: str
    status: CheckStatus
    weight: float = 1.0
    detail: str = ""
    evidence: list[dict] = []                    # rows, ids, queries
    rule_ids: list[str] = []                     # violated rules


class Claim(BaseModel):
    text: str
    value: Any = None
    sources: list[str] = []                      # table names / knowledge ids / row ids
    query: str | None = None                     # SQL or code that produced it


class RunResult(BaseModel):
    answer: str                                  # markdown for the user
    claims: list[Claim] = []
    assumptions: list[str] = []
    open_points: list[str] = []
    drafts: list[dict] = []                      # e.g. email drafts {id, to, language, body}
    proposed_actions: list[dict] = []            # {action, args, why}


class RunStatus(str, Enum):
    created = "created"
    clarifying = "clarifying"
    waiting = "waiting_for_user"
    planning = "planning"
    executing = "executing"
    checking = "checking"
    done = "done"
    escalated = "escalated"
    failed = "failed"


# --------------------------------------------------------------------------- #
# Events (streamed to UI; every event is also an audit-log record)
# --------------------------------------------------------------------------- #
EventType = Literal[
    "run.started", "run.status", "run.finished", "run.failed",
    "agent.message",            # role agent produced output (reasoning summary, plan, ...)
    "agent.handoff",            # orchestrator passes work from one role to another
    "llm.call",                 # model, prompt hash, tokens, latency (technical view)
    "tool.call", "tool.result", "tool.blocked",
    "injection.detected",
    "knowledge.read", "knowledge.conflict", "knowledge.written", "knowledge.promoted",
    "decision.requested", "decision.received",
    "check.result", "confidence",
    "action.executed",
    "result",
]


class Event(BaseModel):
    seq: int = 0
    run_id: str
    type: EventType
    role: Role | None = None
    summary: str                                 # one human-readable line (user view)
    data: dict[str, Any] = {}                    # full detail (technical view)
    at: str = Field(default_factory=now_iso)
    prev_hash: str = ""
    hash: str = ""
    audience: Literal["user", "tech"] = "user"   # 'tech' events hidden in user timeline
