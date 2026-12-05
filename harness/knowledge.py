"""Knowledge Hub: department knowledge from CSV sources + user decisions, scoped and versioned.

Scopes: user (personal decisions) > department (sources, promoted entries) > general.
Source entries live in memory (reloaded from the CSVs); decisions and promotions are
persisted to `<root>/entries.jsonl` (append-only; a status change is a new line with
the same id, the last line per id wins).
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import threading
from collections import Counter, defaultdict
from pathlib import Path

from .config import resolve_path
from .contracts import Conflict, KnowledgeEntry, Scope, UseCaseConfig, now_iso

CONFLICT_HINT = re.compile(r"contradict|widerspr|conflict|unclear|unklar|ambiguous", re.I)
REMARK_COLUMN = re.compile(r"remark|note|comment|bemerk|hinweis|kommentar|status", re.I)
_SCOPE_RANK = {Scope.user: 0, Scope.department: 1, Scope.general: 2}


def norm_key(key: str) -> str:
    return " ".join(str(key or "").casefold().split())


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w\-]+", (text or "").casefold())


def _hid(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12]


def _version_int(raw: str | None) -> int:
    m = re.search(r"\d+", raw or "")
    return int(m.group()) if m else 1


def _valid_at(e: KnowledgeEntry, at: str | None) -> bool:
    if not at:
        return True
    if e.valid_from and e.valid_from[:10] > at[:10]:
        return False
    return not (e.valid_to and e.valid_to[:10] < at[:10])


class KnowledgeHub:
    def __init__(self, root: str | Path = "knowledge_store"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "entries.jsonl"
        self._lock = threading.Lock()
        self._sources: dict[str, KnowledgeEntry] = {}     # in memory, from CSVs
        self._stored: dict[str, KnowledgeEntry] = {}      # persisted decisions / promotions
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    e = KnowledgeEntry.model_validate_json(line)
                    self._stored[e.id] = e

    # ------------------------------------------------------------- loading
    def load_sources(self, cfg: UseCaseConfig) -> list[KnowledgeEntry]:
        loaded = []
        for ks in cfg.knowledge_sources:
            fname = Path(ks.path).name
            with resolve_path(ks.path).open(encoding="utf-8-sig", newline="") as f:
                for i, row in enumerate(csv.DictReader(f), start=1):
                    key = (row.get(ks.key_column) or "").strip()
                    if not key:
                        continue
                    text = "; ".join(f"{c}: {row[c].strip()}" for c in ks.text_columns
                                     if (row.get(c) or "").strip())
                    vraw = row.get(ks.version_column) if ks.version_column else None
                    sraw = row.get(ks.status_column) if ks.status_column else None
                    draft = "draft" in f"{vraw or ''} {sraw or ''}".casefold()
                    e = KnowledgeEntry(
                        id=f"src-{_hid(cfg.id, ks.name, i, key)}", key=key, text=text,
                        scope=Scope.department, owner=cfg.department, source=fname,
                        version=_version_int(vraw), status="draft" if draft else "approved",
                        valid_from=(row.get(ks.valid_from_column) or None) if ks.valid_from_column else None,
                        valid_to=(row.get(ks.valid_to_column) or None) if ks.valid_to_column else None,
                        meta={"row": row, "row_no": i, "usecase": cfg.id, "source_name": ks.name,
                              "version_raw": vraw, "status_raw": sraw},
                    )
                    self._sources[e.id] = e  # deterministic id -> reload is idempotent
                    loaded.append(e)
        return loaded

    # ------------------------------------------------------------ helpers
    def _all(self) -> list[KnowledgeEntry]:
        return list(self._sources.values()) + list(self._stored.values())

    def _cfg_entries(self, cfg: UseCaseConfig) -> list[KnowledgeEntry]:
        names = {ks.name for ks in cfg.knowledge_sources}
        if not any(e.meta.get("usecase") == cfg.id for e in self._sources.values()):
            self.load_sources(cfg)
        return [e for e in self._sources.values()
                if e.meta.get("usecase") == cfg.id and e.meta.get("source_name") in names]

    def _persist(self, e: KnowledgeEntry) -> KnowledgeEntry:
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(e.model_dump_json() + "\n")
            self._stored[e.id] = e
        return e

    def _supersede(self, key: str, scope: Scope, owner: str) -> int:
        """Mark current stored entries for (key, scope, owner) superseded; return max version."""
        version = 0
        for e in list(self._stored.values()):
            if norm_key(e.key) == norm_key(key) and e.scope == scope and e.owner == owner:
                version = max(version, e.version)
                if e.status != "superseded":
                    self._persist(e.model_copy(update={"status": "superseded"}))
        return version

    def get(self, entry_id: str) -> KnowledgeEntry | None:
        return self._stored.get(entry_id) or self._sources.get(entry_id)

    # ---------------------------------------------------------- decisions
    def resolved_for(self, user: str | None, department: str | None = None) -> dict[str, str]:
        """normalised key -> id of the most specific current resolution visible to `user`."""
        best: dict[str, KnowledgeEntry] = {}
        for e in self._stored.values():
            if e.status == "superseded":
                continue
            visible = ((e.scope == Scope.user and user and e.owner == user)
                       or (e.scope == Scope.department and (department is None or e.owner == department))
                       or e.scope == Scope.general)
            k = norm_key(e.key)
            if visible and (k not in best or _SCOPE_RANK[e.scope] < _SCOPE_RANK[best[k].scope]):
                best[k] = e
        return {k: e.id for k, e in best.items()}

    def record_decision(self, decision, conflict_or_key, text: str, user: str,
                        department: str) -> KnowledgeEntry:
        key = conflict_or_key.key if isinstance(conflict_or_key, Conflict) else str(conflict_or_key)
        version = self._supersede(key, Scope.user, user) + 1
        run_id = getattr(decision, "run_id", None) or (decision.get("run_id") if isinstance(decision, dict) else None)
        meta = {"department": department}
        if isinstance(conflict_or_key, Conflict):
            meta |= {"conflict_id": conflict_or_key.id,
                     "conflict_entries": [e.id for e in conflict_or_key.entries]}
        if hasattr(decision, "model_dump"):
            meta["decision"] = decision.model_dump(mode="json")
        elif isinstance(decision, dict):
            meta["decision"] = decision
        e = KnowledgeEntry(
            id=f"kn-{_hid(key, user, version, now_iso())}", key=key, text=text, scope=Scope.user,
            owner=user, source=f"decision:{run_id or 'manual'}", version=version,
            created_by=user, reason=getattr(decision, "comment", None) or "user decision", meta=meta)
        return self._persist(e)

    def record_expert_answer(self, key: str, text: str, *, expert: str, domain: str, run_id: str,
                             reason: str | None = None, meta: dict | None = None) -> KnowledgeEntry:
        """An expert's answer: department scope, owned by the expert's domain, versioned.
        It is found again by `expert_answer(key)` so the same question is never asked twice."""
        version = self._supersede(key, Scope.department, domain) + 1
        e = KnowledgeEntry(
            id=f"kn-{_hid(key, expert, version, now_iso())}", key=key, text=text,
            scope=Scope.department, owner=domain, source=f"decision:{run_id}", version=version,
            created_by=expert, reason=reason or f"expert answer by {expert}",
            meta={**(meta or {}), "expert": expert, "expert_answer": True, "department": domain})
        return self._persist(e)

    def expert_answer(self, key: str, domain: str | None = None) -> KnowledgeEntry | None:
        """Newest approved expert answer for this (normalised) key, optionally per domain."""
        cands = [e for e in self._stored.values()
                 if norm_key(e.key) == norm_key(key) and e.status == "approved"
                 and e.scope != Scope.user and e.meta.get("expert_answer")
                 and (domain is None or e.owner == domain)]
        return max(cands, key=lambda e: (e.version, e.created_at)) if cands else None

    def promote(self, entry_id: str, to: Scope, by: str) -> KnowledgeEntry:
        src = self.get(entry_id)
        if src is None:
            raise KeyError(f"unknown knowledge entry {entry_id}")
        to = Scope(to)
        owner = (src.meta.get("department") or src.owner) if to == Scope.department else "general"
        version = self._supersede(src.key, to, owner) + 1
        e = src.model_copy(update={
            "id": f"kn-{_hid(src.key, to.value, version, now_iso())}", "scope": to, "owner": owner,
            "version": version, "status": "approved", "created_at": now_iso(), "created_by": by,
            "reason": f"promoted from {src.scope.value} entry {src.id} by {by}",
            "meta": {**src.meta, "promoted_from": src.id}})
        return self._persist(e)

    def history(self, key: str) -> list[KnowledgeEntry]:
        k = norm_key(key)
        return sorted((e for e in self._all() if norm_key(e.key) == k),
                      key=lambda e: (e.created_at, e.version))

    def list_entries(self, user: str | None = None, include_superseded: bool = False) -> list[KnowledgeEntry]:
        out = []
        for e in self._all():
            if e.status == "superseded" and not include_superseded:
                continue
            if user is not None and e.scope == Scope.user and e.owner != user:
                continue
            out.append(e)
        return out

    # ---------------------------------------------------------- conflicts
    def conflicts(self, cfg: UseCaseConfig, keys: list[str] | None = None, at_date: str | None = None,
                  user: str | None = None) -> list[Conflict]:
        wanted = {norm_key(k) for k in keys} if keys else None
        groups: dict[str, list[KnowledgeEntry]] = defaultdict(list)
        for e in self._cfg_entries(cfg):
            k = norm_key(e.key)
            if (wanted is None or k in wanted) and _valid_at(e, at_date):
                groups[k].append(e)
        resolved = self.resolved_for(user, cfg.department)
        out = []
        for k, es in groups.items():
            if len(es) < 2:
                continue
            texts = {norm_key(e.text) for e in es}
            drafts = [e for e in es if e.status == "draft"]
            has_draft_pair = drafts and len(drafts) < len(es)
            if len(texts) < 2 and not has_draft_pair:
                continue
            parts = "; ".join(f'"{e.text}" ({e.source}{", DRAFT" if e.status == "draft" else ""})' for e in es)
            summary = f"Contradicting knowledge for '{es[0].key}': {parts}."
            if has_draft_pair:
                summary += f" {len(drafts)} of these entries is a draft (not approved)."
            out.append(Conflict(id=f"cf-{_hid(cfg.id, k)}", key=es[0].key, entries=es,
                                summary=summary, resolved_by=resolved.get(k)))
        return out

    def conflicts_by_text(self, cfg: UseCaseConfig, user: str | None = None) -> list[Conflict]:
        """Heuristic: rows whose own text says they contradict / are unclear. Other rows of the same
        source whose cell values are mentioned in that text are attached as counterparts."""
        entries = self._cfg_entries(cfg)
        resolved = self.resolved_for(user, cfg.department)
        out = []
        for e in entries:
            row = e.meta.get("row", {})
            remark_cols = [c for c in row if REMARK_COLUMN.search(c or "")] or list(row)
            row_text = " ".join(str(row[c]) for c in remark_cols if row[c])
            if not CONFLICT_HINT.search(row_text):
                continue
            related = [e]
            for o in entries:
                if o is e or o.meta.get("source_name") != e.meta.get("source_name"):
                    continue
                vals = {str(v).strip() for v in o.meta.get("row", {}).values() if v and len(str(v).strip()) >= 3}
                vals -= {str(v).strip() for v in e.meta.get("row", {}).values() if v}
                if any(re.search(rf"(?<![\w-]){re.escape(v)}(?![\w-])", row_text, re.I) for v in vals):
                    related.append(o)
            hint = CONFLICT_HINT.search(row_text).group(0)
            out.append(Conflict(
                id=f"ct-{_hid(cfg.id, e.id)}", key=e.key, entries=related,
                summary=(f"'{e.key}' in {e.source} is marked as {hint!r}: \"{e.text}\""
                         + (f" (related: {', '.join(repr(o.key) for o in related[1:])})." if len(related) > 1 else ".")),
                resolved_by=resolved.get(norm_key(e.key))))
        return out

    # -------------------------------------------------------------- search
    def search(self, query: str, *, user: str, department: str, k: int = 8,
               include_drafts: bool = True) -> list[KnowledgeEntry]:
        pool = [e for e in self._all() if e.status != "superseded"
                and (include_drafts or e.status != "draft")
                and ((e.scope == Scope.user and e.owner == user)
                     or (e.scope == Scope.department and e.owner == department)
                     or e.scope == Scope.general)]
        # precedence: for one key only the most specific scope survives
        best_rank: dict[str, int] = {}
        for e in pool:
            kk = norm_key(e.key)
            best_rank[kk] = min(best_rank.get(kk, 9), _SCOPE_RANK[e.scope])
        pool = [e for e in pool if _SCOPE_RANK[e.scope] == best_rank[norm_key(e.key)]]
        docs = [_tokens(f"{e.key} {e.key} {e.text}") for e in pool]
        if not docs:
            return []
        n, avg = len(docs), sum(map(len, docs)) / len(docs) or 1
        df = Counter(t for d in docs for t in set(d))
        q = set(_tokens(query))
        scored = []
        for e, d in zip(pool, docs):
            tf = Counter(d)
            s = sum(math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) * tf[t] * 2.2
                    / (tf[t] + 1.2 * (0.25 + 0.75 * len(d) / avg)) for t in q if t in tf)
            if norm_key(e.key) and norm_key(e.key) in norm_key(query):
                s += 2.0
            if s > 0:
                s *= 1.0 + 0.1 * (2 - _SCOPE_RANK[e.scope])
                scored.append((s, e))
        scored.sort(key=lambda x: -x[0])
        return [e.model_copy(update={"meta": {**e.meta, "score": round(s, 3),
                                              "draft": e.status == "draft"}}) for s, e in scored[:k]]
