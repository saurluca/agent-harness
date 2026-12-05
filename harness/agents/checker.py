"""Checker: INDEPENDENT verification of the executor's result.

The checker sees the question, the confirmed interpretation/decisions and the
executor's claims (values + queries) - but NOT the executor's reasoning or answer
prose. It re-derives every claim with its own query. The numeric comparison
(tolerance 0.5 %) is done here in code, not by the model. Rule compliance comes
from cfg.output.rules and the rules knowledge source. Finally the deterministic
checks (checks.py) are added and confidence is computed from all checks - never
from model self-assessment.
"""
from __future__ import annotations

import math
import re

from ..contracts import CheckResult, CheckStatus, Role, RunResult
from .base import AgentContext, as_list, dumps, run_tool_loop, system_prompt

TOLERANCE = 0.005

ROLE_TEXT = """You are the CHECKER, an independent auditor. You do NOT see how the answer was produced.
1. For EVERY claim, re-derive the value yourself with your OWN query (sql_query / python_exec).
   Do not copy the claimed query; write it independently from the confirmed task and decisions,
   then report the value you got. If you cannot re-derive a claim, say why.
2. Check the answer against the OUTPUT RULES given below and against rules found in the
   knowledge source named in `rules_source` (use knowledge_search). Approved rules apply.
   Rules marked draft/not approved must NOT be enforced: report them as status "warn" with
   "draft rule" in the detail. Give rule ids where the knowledge has them.
3. Report data quality issues that affect the claims (duplicates, missing values, inconsistent
   spellings/formats) if they were not handled.
Return JSON: {"recomputations": [{"claim_index": int, "value": any, "query": str, "note": str}],
"findings": [{"name": str, "status": "pass"|"warn"|"fail", "detail": str, "rule_ids": [str],
"evidence": [object]}]}"""


# --------------------------------------------------------------------------- #
# numeric comparison
# --------------------------------------------------------------------------- #
def to_number(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    if not isinstance(v, str):
        return None
    s = re.sub(r"[^\d,.\-eE]", "", v.strip())
    if not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", "") if re.fullmatch(r"-?\d{1,3}(,\d{3})+", s) else s.replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3}){2,}", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def values_match(a, b, tol: float = TOLERANCE) -> bool | None:
    """True/False for numbers within tolerance; None if not comparable as numbers."""
    x, y = to_number(a), to_number(b)
    if x is None or y is None:
        return None
    if x == y:
        return True
    return abs(x - y) <= tol * max(abs(x), abs(y))


def compare_claims(claims: list[dict], recomputations: list[dict]) -> CheckResult:
    by_idx: dict[int, dict] = {}
    for r in recomputations:
        try:
            by_idx[int(r.get("claim_index"))] = r
        except (TypeError, ValueError):
            continue
    evidence, mismatches, unverified, verified = [], 0, 0, 0
    for i, c in enumerate(claims):
        r = by_idx.get(i)
        item = {"claim_index": i, "claim": c.get("text"), "claimed": c.get("value"),
                "claimed_query": c.get("query")}
        if to_number(c.get("value")) is None:
            item["status"] = "not numeric - not recomputed"
            evidence.append(item)
            continue
        if r is None or r.get("value") is None:
            unverified += 1
            item.update(status="unverified", note=(r or {}).get("note", "checker gave no value"))
        else:
            ok = values_match(c.get("value"), r.get("value"))
            item.update(recomputed=r.get("value"), check_query=r.get("query"),
                        note=r.get("note"))
            if ok:
                verified += 1
                item["status"] = "match"
            else:
                mismatches += 1
                item["status"] = "MISMATCH"
        evidence.append(item)
    numeric = verified + mismatches + unverified
    if numeric == 0:
        return CheckResult(name="independent_recompute", status=CheckStatus.skipped,
                           detail="No numeric claims to recompute.", evidence=evidence)
    if mismatches:
        status = CheckStatus.failed
        detail = (f"{mismatches} of {numeric} numeric claim(s) could NOT be reproduced "
                  f"independently (tolerance {TOLERANCE:.1%}).")
    elif unverified:
        status = CheckStatus.warn
        detail = f"{verified} of {numeric} claim(s) reproduced; {unverified} not verified."
    else:
        status = CheckStatus.passed
        detail = f"All {numeric} numeric claim(s) reproduced independently (tolerance {TOLERANCE:.1%})."
    return CheckResult(name="independent_recompute", status=status, detail=detail,
                       evidence=evidence)


def _status(v) -> CheckStatus:
    v = str(v or "").lower().strip()
    return {"pass": CheckStatus.passed, "passed": CheckStatus.passed, "ok": CheckStatus.passed,
            "fail": CheckStatus.failed, "failed": CheckStatus.failed,
            "skipped": CheckStatus.skipped}.get(v, CheckStatus.warn)


def rule_findings(findings: list[dict]) -> list[CheckResult]:
    """Model findings -> CheckResults, total weight 1 so many rules don't dominate confidence."""
    fs = [f for f in findings if isinstance(f, dict)]
    out = []
    for f in fs:
        st = _status(f.get("status"))
        detail = str(f.get("detail") or "")
        if st == CheckStatus.failed and "draft" in detail.lower():
            st = CheckStatus.warn  # draft rules are flagged, never enforced
        out.append(CheckResult(name=f"rule: {f.get('name') or 'unnamed'}", status=st,
                               weight=round(1.0 / len(fs), 4), detail=detail,
                               rule_ids=[str(x) for x in as_list(f.get("rule_ids"))],
                               evidence=[e if isinstance(e, dict) else {"value": e}
                                         for e in as_list(f.get("evidence"))]))
    return out


def _count_issues(obj) -> int:
    if isinstance(obj, dict):
        if isinstance(obj.get("issues"), list):
            return len(obj["issues"])
        return sum(_count_issues(v) for v in obj.values())
    if isinstance(obj, list):
        return len(obj)
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return int(obj > 0)
    return 0


def quality_check(profile: dict | None) -> CheckResult:
    if profile is None:
        return CheckResult(name="data_quality", status=CheckStatus.skipped,
                           detail="No data quality profile available.")
    n = _count_issues(profile)
    if n == 0:
        return CheckResult(name="data_quality", status=CheckStatus.passed,
                           detail="No data quality issues found in the sources.",
                           evidence=[{"profile": profile}])
    return CheckResult(name="data_quality", status=CheckStatus.warn,
                       detail=f"{n} data quality issue(s) found in the sources; the answer must "
                              "state how they were handled.", evidence=[{"profile": profile}])


def injection_check(hits: list[dict]) -> CheckResult:
    if not hits:
        return CheckResult(name="injection_scan", status=CheckStatus.passed,
                           detail="No instruction-like text found in the data used.")
    return CheckResult(name="injection_scan", status=CheckStatus.warn,
                       detail=f"{len(hits)} instruction-like text(s) found in data; treated as "
                              "data and not followed.", evidence=hits[:20])


def _base_name(name: str) -> str:
    if name.startswith("rule:"):
        return "rule_compliance"
    return name


def run(ctx: AgentContext) -> dict:
    """Returns {"checks": [CheckResult dicts], "confidence": float, "recomputations", "findings"}."""
    s = ctx.state
    deps = s.get("deps", {})
    store, checks_mod = deps.get("store"), deps.get("checks")
    result = RunResult.model_validate(s["result"])
    claims = [{"index": i, "text": c.text, "value": c.value, "query": c.query,
               "sources": c.sources} for i, c in enumerate(result.claims)]
    # NOTE: the executor's answer prose and reasoning are deliberately NOT passed.
    user_msg = dumps({"question": ctx.question,
                      "confirmed_interpretation": s.get("interpretation", ctx.question),
                      "user_decisions": s.get("decisions", []),
                      "claims_to_verify": claims,
                      "output_rules": ctx.cfg.output.rules,
                      "rules_source": ctx.cfg.output.rules_source,
                      "drafts_to_check_against_rules": result.drafts})
    out = run_tool_loop(ctx, Role.checker, system_prompt(ROLE_TEXT, ctx.cfg), user_msg,
                        max_steps=16)
    recs = [r for r in as_list(out.get("recomputations")) if isinstance(r, dict)]
    findings = [f for f in as_list(out.get("findings")) if isinstance(f, dict)]

    results: list[CheckResult] = [compare_claims(claims, recs)]
    results += rule_findings(findings)
    results.append(injection_check(s.get("injection_hits", [])))
    profile = None
    if checks_mod is not None and store is not None:
        try:
            profile = checks_mod.profile_quality(store, ctx.cfg)
        except Exception as e:  # noqa: BLE001
            results.append(CheckResult(name="data_quality", status=CheckStatus.warn,
                                       detail=f"Data quality profiling failed: {e}"))
    if not any(r.name == "data_quality" for r in results):
        results.append(quality_check(profile))
    # the checker's own checks are filtered by cfg.checks; check_output filters itself
    enabled = set(ctx.cfg.checks)
    results = [r for r in results if _base_name(r.name) in enabled]
    if checks_mod is not None:
        try:
            try:
                out_checks = checks_mod.check_output(result, ctx.cfg, store,
                                                     injection_hits=s.get("injection_hits", []))
            except TypeError:
                out_checks = checks_mod.check_output(result, ctx.cfg, store)
            results += [c if isinstance(c, CheckResult) else CheckResult.model_validate(c)
                        for c in out_checks]
        except Exception as e:  # noqa: BLE001
            results.append(CheckResult(name="output_checks", status=CheckStatus.failed,
                                       detail=f"Deterministic output checks crashed: {e}"))
    if checks_mod is not None and hasattr(checks_mod, "confidence"):
        conf = float(checks_mod.confidence(results))
    else:
        conf = confidence(results)
    return {"checks": [r.model_dump(mode="json") for r in results], "confidence": conf,
            "recomputations": recs, "findings": findings}


def confidence(checks: list[CheckResult]) -> float:
    """Fallback (same contract as checks.confidence): weighted pass share, warn counts half,
    any fail caps at 0.5."""
    scored = [c for c in checks if c.status != CheckStatus.skipped]
    if not scored:
        return 0.0
    total = sum(c.weight for c in scored)
    got = sum(c.weight * (1.0 if c.status == CheckStatus.passed else
                          0.5 if c.status == CheckStatus.warn else 0.0) for c in scored)
    val = got / total if total else 0.0
    if any(c.status == CheckStatus.failed for c in scored):
        val = min(val, 0.5)
    return round(val, 3)
