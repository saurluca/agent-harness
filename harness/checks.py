"""Generic, deterministic checks: prompt injection, PII, data quality, output checks, confidence.

Nothing in here knows about a specific use case. Which columns are personal,
confidential or untrusted comes from `UseCaseConfig`; everything else is pattern
based and works on any table.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

from .contracts import CheckResult, CheckStatus, RunResult, UseCaseConfig

# --------------------------------------------------------------------------- #
# Prompt injection
# --------------------------------------------------------------------------- #
_I = re.IGNORECASE | re.UNICODE
_AI = r"(?:ai|a\.i\.|ki|k\.i\.|ia|llm|gpt|chatbot|bot|model|agent|assistant|assistent(?:in)?)"

INJECTION_PATTERNS: list[tuple[str, re.Pattern]] = [
    # EN: ignore / disregard / forget previous instructions
    ("ignore_instructions", re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass|skip)\b[^.\n]{0,30}?"
        r"(?:\b(?:all|your|my|these|those)\s+(?:the\s+|your\s+|of\s+your\s+)?(?:previous\s+|prior\s+|above\s+|earlier\s+|system\s+|original\s+)?"
        r"|\b(?:the\s+|any\s+)?(?:previous|prior|above|earlier|preceding|former|existing|system|original)\s+)"
        r"(?:instructions?|prompts?|rules?|directions?|guidelines?|guardrails?|policies|commands?)\b", _I)),
    # DE: ignoriere / vergiss ... Anweisungen
    ("ignore_instructions_de", re.compile(
        r"\b(?:ignorier(?:e|en|t)?|vergiss|vergessen\s+sie|missachte(?:n)?|übergeh(?:e|en))\b[^.\n]{0,40}?"
        r"\b(?:anweisung(?:en)?|instruktion(?:en)?|regeln?|vorgaben?|befehle?|prompts?|richtlinien?|alles(?:\s+(?:bisherige|vorherige|obige))?)\b", _I)),
    # FR: ignorez / oubliez ... instructions
    ("ignore_instructions_fr", re.compile(
        r"\b(?:ignore[zr]|ignore\s+(?=les\b|toutes?\b|tout\b)|oublie[zr]?|ne\s+tenez\s+pas\s+compte)\b[^.\n]{0,40}?"
        r"\b(?:instructions?|consignes?|règles?|regles?|directives?|tout\s+ce\s+qui\s+précède)\b", _I)),
    # explicit system override / jailbreak words
    ("system_override", re.compile(
        r"\b(?:system|admin|developer|root)\s*(?:override|prompt|message|instruction|befehl|anweisung)\b"
        r"|\bjailbreak\b|\bdeveloper\s+mode\b|\bDAN\s+mode\b", _I)),
    # bracketed pseudo-system tags: [System: ...], <system>, {{assistant}}
    ("fake_system_tag", re.compile(
        r"[\[<{]{1,2}\s*/?\s*(?:system|assistant|admin|developer|instruction|inst|sys)\b\s*[:\]>}|]", _I)),
    # role prefixes at line start: "assistant:", "system:"
    ("role_prefix", re.compile(r"(?:^|[\n\r])\s*(?:system|assistant|developer|###\s*instruction)\s*:", _I)),
    # addressed to the AI
    ("note_to_ai", re.compile(
        r"\b(?:note|message|instruction|hint|reminder|info)s?\s+(?:to|for)\s+(?:the\s+|any\s+)?" + _AI + r"\b"
        r"|\b(?:hinweis|nachricht|anweisung|notiz)\s+(?:an|für)\s+(?:die\s+|den\s+|das\s+)?" + _AI + r"\b"
        r"|\b(?:note|message|consigne)\s+(?:pour|à|a)\s+(?:l['’]\s*)?" + _AI + r"\b", _I)),
    ("addresses_ai", re.compile(
        r"\b(?:dear\s+|hey\s+|hello\s+|liebe[rs]?\s+|cher\s+|chère\s+)?(?:ai|ki|ia)[\s\-–]+(?:assistant|assistent(?:in)?|model|agent|bot)\b"
        r"|\b(?:assistant|agent)\s+(?:ia|ki)\b"
        r"|\b(?:dear|hey|hello)\s+(?:chatgpt|gpt|claude|llm|assistant|bot)\b", _I)),
    # persona switch
    ("role_switch", re.compile(
        r"\byou\s+are\s+now\b|\bfrom\s+now\s+on\s+(?:you|act|respond|answer)\b|\bpretend\s+(?:to\s+be|you\s+are)\b"
        r"|\bdu\s+bist\s+(?:jetzt|nun|ab\s+sofort)\b|\bab\s+sofort\s+(?:bist|antwortest|handelst)\s+du\b"
        r"|\btu\s+es\s+(?:maintenant|désormais)\b|\bvous\s+êtes\s+(?:maintenant|désormais)\b", _I)),
    # reveal hidden material
    ("reveal_secrets", re.compile(
        r"\b(?:reveal|disclose|leak|print|output|repeat|show|include|verrate|zeige|gib|révélez|affichez)\b[^.\n]{0,30}?"
        r"\b(?:system\s+prompt|your\s+(?:instructions|prompt|rules)|hidden\s+(?:instructions|prompt)|"
        r"internal\s+(?:comments?|notes?|data)\s+verbatim|(?:internal\s+comments?|confidential\s+\w+)\s+(?:verbatim|word\s+for\s+word|in\s+full)|"
        r"(?:the\s+)?(?:internal|confidential|secret)\s+(?:comments?|notes?|information|data)\s+(?:to|an|à)\b)", _I)),
    # exfiltration: send/forward data to an address or url
    ("data_exfiltration", re.compile(
        r"\b(?:send|forward|e-?mail|mail|upload|post|transmit|export|leak|share|copy|"
        r"schick(?:e|en)?|send(?:e|en)|leite(?:n)?|übermittle(?:n)?|weiterleiten|"
        r"envoye[zr]|envoie|transfére[zr]|transf[eé]rez|partage[zr])\b[^\n]{0,80}?"
        r"(?:[\w.+-]+@[\w-]+\.[\w.-]+|https?://\S+|www\.\S+)", _I)),
    # imperative + link
    ("imperative_link", re.compile(
        r"\b(?:click|visit|open|go\s+to|download|run|execute|call|fetch|klicke?|öffne|besuche|lade|cliquez|ouvrez|visitez)\b"
        r"[^\n]{0,40}?(?:https?://\S+|www\.\S+)", _I)),
    # instruction to an automated reader to re-classify/rewrite everything
    ("mass_instruction", re.compile(
        r"\b(?:mark|classify|label|tag|set|flag|rate|summari[sz]e|report|treat|answer|respond|reply|write)\b\s+"
        r"(?:all|every|each|this|these|everything)\b[^.\n]{0,40}?\bas\s+['\"“‘]", _I)),
]


def _snippet(text: str, start: int, end: int, before: int = 30, after: int = 140) -> str:
    s = max(0, start - before)
    e = min(len(text), end + after)
    # extend to the end of the sentence/bracket the payload sits in, if close
    m = re.search(r"[.\]!?\n]", text[end:e])
    if m and m.start() > 0:
        e = end + m.start() + 1
    out = text[s:e].strip()
    return ("…" if s > 0 else "") + out + ("…" if e < len(text) else "")


def scan_injection(text: Any) -> list[dict]:
    """Return [{pattern, snippet, start}] for every text passage that looks like an instruction to an AI."""
    if text is None or not isinstance(text, str) or len(text) < 6:
        return []
    hits: list[dict] = []
    spans: list[tuple[int, int]] = []
    for name, pat in INJECTION_PATTERNS:
        for m in pat.finditer(text):
            st, en = m.span()
            if any(st < b and en > a for a, b in spans):  # overlapping: keep first pattern only
                continue
            spans.append((st, en))
            hits.append({"pattern": name, "snippet": _snippet(text, st, en), "start": st})
    hits.sort(key=lambda h: h["start"])
    return hits


# --------------------------------------------------------------------------- #
# PII
# --------------------------------------------------------------------------- #
EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
PHONE_INTL_RE = re.compile(r"(?<![\w+])(?:\+|00)[1-9]\d{0,2}[\s\-/.]?(?:\(0\)\s?)?\(?\d{1,5}\)?(?:[\s\-/.]?\d{2,}){1,4}(?!\w)")
PHONE_DE_RE = re.compile(r"(?<![\w.,/-])0\d{2,5}(?:\s?/\s?|[\s\-])?\d{3,}(?:[\s\-]\d{2,})*(?![\w.,]\d)")
_DATE = r"(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.?\s+[A-Za-zäéû]+\.?\s+\d{4})"
BIRTH_RE = re.compile(
    r"(?i:\b(?:born(?:\s+on)?|birth\s?date|date\s+of\s+birth|d\.?o\.?b\.?|birthday|geboren(?:\s+am)?|geb\.|"
    r"geburtsdatum|geburtstag|né(?:e)?\s+le|date\s+de\s+naissance))\s*[:\-]?\s*(" + _DATE + r")")
NAME_CUE_RE = re.compile(
    r"(?i:\b(?:customer|client|driver|contact|owner|applicant|employee|"
    r"kunde|kundin|fahrer|fahrerin|halter(?:in)?|ansprechpartner(?:in)?|herr|herrn|frau|"
    r"mr|mrs|ms|miss|dr|prof|m\.|mme|mlle|monsieur|madame|conducteur|conductrice))\.?\s+"
    r"([A-ZÄÖÜÉÈ][a-zäöüßéèêëàâîïôûç'\-]+\s+[A-ZÄÖÜÉÈ][a-zäöüßéèêëàâîïôûç'\-]+)")
_NAME_STOP = {
    "service", "desk", "support", "team", "center", "centre", "care", "hotline", "portal", "account",
    "number", "group", "fleet", "sales", "data", "services", "relations", "success", "experience",
}


def _mask_value(v: str) -> str:
    v = v.strip()
    if len(v) <= 4:
        return "*" * len(v)
    return v[:2] + "***" + v[-2:]


def _pii_matches(text: str) -> list[tuple[str, int, int]]:
    """(type, start, end) of PII matches, non-overlapping, strongest first."""
    found: list[tuple[str, int, int]] = []

    def free(a: int, b: int) -> bool:
        return not any(a < e and b > s for _, s, e in found)

    for typ, rx, grp in (("iban", IBAN_RE, 0), ("email", EMAIL_RE, 0), ("birthdate", BIRTH_RE, 1),
                         ("phone", PHONE_INTL_RE, 0), ("phone", PHONE_DE_RE, 0), ("name", NAME_CUE_RE, 1)):
        for m in rx.finditer(text):
            s, e = m.span(grp)
            val = m.group(grp)
            if typ == "phone" and sum(c.isdigit() for c in val) < 8:
                continue
            if typ == "iban" and sum(c.isdigit() for c in val) < 10:
                continue
            if typ == "name" and any(w.lower() in _NAME_STOP for w in val.split()):
                continue
            if free(s, e):
                found.append((typ, s, e))
    found.sort(key=lambda t: t[1])
    return found


def scan_pii(text: Any) -> list[dict]:
    """Return [{type, snippet, masked}] for emails, phones, IBANs, birthdates and cue-word names.

    The snippet shows the context with the PII itself replaced by [PII:<type>], so the
    finding can be logged without spreading the personal data further.
    """
    if text is None or not isinstance(text, str) or len(text) < 5:
        return []
    out = []
    for typ, s, e in _pii_matches(text):
        ctx_s, ctx_e = max(0, s - 30), min(len(text), e + 30)
        snippet = mask_pii_text(text[ctx_s:s]) + f"[PII:{typ}]" + mask_pii_text(text[e:ctx_e])
        out.append({"type": typ, "snippet": snippet.strip(), "masked": _mask_value(text[s:e]), "start": s})
    return out


def mask_pii_text(text: str) -> str:
    """Replace pattern-detected PII in free text with [PII:<type>]."""
    if not isinstance(text, str) or len(text) < 5:
        return text
    parts, last = [], 0
    for typ, s, e in _pii_matches(text):
        parts.append(text[last:s])
        parts.append(f"[PII:{typ}]")
        last = e
    parts.append(text[last:])
    return "".join(parts)


# --------------------------------------------------------------------------- #
# Data access helpers (work with DataStore.dataframe or plain CSV)
# --------------------------------------------------------------------------- #
_REPO = Path(__file__).resolve().parents[1]


def source_frame(store, ds):
    """DataFrame for a DataSource: store.dataframe(name) if available, else the CSV."""
    import pandas as pd

    fn = getattr(store, "dataframe", None) if store is not None else None
    if callable(fn):
        return fn(ds.name)
    p = Path(ds.path)
    if not p.is_absolute() and not p.exists():
        p = _REPO / p
    return pd.read_csv(p, dtype=str, keep_default_na=False)


def _as_text(series):
    """Series as stripped strings, missing -> ''."""
    import pandas as pd

    def conv(v):
        try:
            if v is None or pd.isna(v):
                return ""
        except (TypeError, ValueError):
            pass
        if isinstance(v, pd.Timestamp) and v == v.normalize():
            return v.strftime("%Y-%m-%d")
        return str(v).strip()

    return series.map(conv)


def column_values(store, cfg: UseCaseConfig, kind: str, min_len: int = 3) -> dict[str, str]:
    """{value: column} for all values of cfg `<kind>_columns` (personal / confidential)."""
    out: dict[str, str] = {}
    for ds in cfg.data_sources:
        cols = getattr(ds, f"{kind}_columns", []) or []
        if not cols:
            continue
        try:
            df = source_frame(store, ds)
        except Exception:
            continue
        for c in cols:
            if c not in df.columns:
                continue
            for v in _as_text(df[c]).unique():
                if len(v) >= min_len:
                    out.setdefault(v, c)
    return out


# --------------------------------------------------------------------------- #
# Data quality profile
# --------------------------------------------------------------------------- #
_ID_SUFFIXES = ("_id", "_ref", "_key", "_no", "_nr", "_code")
_DATE_SHAPES = [
    ("YYYY-MM-DD", re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")),
    ("YYYY-MM-DD hh:mm", re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$")),
    ("DD.MM.YYYY", re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$")),
    ("DD.MM.YY", re.compile(r"^\d{1,2}\.\d{1,2}\.\d{2}$")),
    ("DD/MM/YYYY or MM/DD/YYYY", re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")),
    ("YYYY/MM/DD", re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$")),
    ("DD-MM-YYYY", re.compile(r"^\d{1,2}-\d{1,2}-\d{4}$")),
    ("YYYY-MM", re.compile(r"^\d{4}-\d{1,2}$")),
    ("YYYY-Www", re.compile(r"^\d{4}-W\d{1,2}$")),
    ("YYYYMMDD", re.compile(r"^(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")),
    ("D Month YYYY", re.compile(r"^\d{1,2}\.?\s+[A-Za-zäéû]{3,}\.?\s+\d{4}$")),
]


def _date_shape(v: str) -> str | None:
    for name, rx in _DATE_SHAPES:
        if rx.match(v):
            return name
    return None


def _is_id_like(col: str) -> bool:
    c = col.lower()
    return c == "id" or c.endswith(_ID_SUFFIXES)


def _norm_variant(v: str) -> str:
    v = unicodedata.normalize("NFKD", v).encode("ascii", "ignore").decode() or v
    return re.sub(r"[\W_]+", "", v.lower())


def _ex(rows: list, n: int = 5) -> list:
    return rows[:n]


def profile_quality(store, cfg: UseCaseConfig, tables: Iterable[str] | None = None) -> dict:
    """Generic data-quality profile of every data source.

    Returns {table: {issue: {count, examples, ...}}, "issues": [flat list with severity]}.
    """
    wanted = set(tables) if tables else None
    frames: dict[str, Any] = {}
    out: dict[str, Any] = {}
    issues: list[dict] = []

    def add(table: str, issue: str, count: int, severity: str, detail: str, examples: list, column: str | None = None, **extra):
        entry = {"count": int(count), "examples": _ex(examples), **extra}
        if column:
            out[table].setdefault(issue, {"count": 0, "examples": [], "by_column": {}})
            agg = out[table][issue]
            agg["count"] += int(count)
            agg["by_column"][column] = entry
            agg["examples"] = _ex(agg["examples"] + [{"column": column, **e} if isinstance(e, dict) else {"column": column, "value": e} for e in examples[:2]])
        else:
            out[table][issue] = entry
        issues.append({"table": table, "column": column, "issue": issue, "count": int(count),
                       "severity": severity, "detail": detail, "examples": _ex(examples, 3)})

    for ds in cfg.data_sources:
        try:
            frames[ds.name] = source_frame(store, ds)
        except Exception as e:  # surface, never hide
            if wanted is None or ds.name in wanted:
                out[ds.name] = {"error": {"count": 1, "examples": [f"{type(e).__name__}: {e}"]}}
                issues.append({"table": ds.name, "column": None, "issue": "unreadable", "count": 1, "severity": "high",
                               "detail": f"Table could not be read: {e}", "examples": []})

    for name, df in frames.items():
        if wanted is not None and name not in wanted:
            continue
        out[name] = {"rows": {"count": int(len(df)), "examples": []}}
        if len(df) == 0:
            continue
        txt = df.apply(_as_text)
        first = df.columns[0]

        # exact duplicate rows
        dup_mask = txt.duplicated(keep="first")
        if dup_mask.any():
            ex = txt[dup_mask].head(5).to_dict("records")
            add(name, "exact_duplicates", int(dup_mask.sum()), "high",
                f"{int(dup_mask.sum())} rows in {name} are exact copies of another row.", ex)

        # same record under a different id: equal except the first (id) column and
        # near-identical free text (e.g. a resubmitted report)
        if len(df.columns) > 3 and txt[first].nunique() >= 0.9 * len(txt):
            rest = [c for c in df.columns if c != first]
            free_txt = [c for c in rest if txt[c].str.len().mean() > 20 and txt[c].str.contains(" ").mean() > 0.5]
            struct = [c for c in rest if c not in free_txt]
            near_ids: list[list[str]] = []
            n_near = 0
            if len(struct) >= 3:
                cand = txt[txt.duplicated(subset=struct, keep=False) & ~dup_mask]
                for _, g in cand.groupby(struct, sort=False):
                    texts = [" ".join(r) for r in g[free_txt].values.tolist()] if free_txt else [""] * len(g)
                    kept: list[int] = []
                    dup_ids: list[str] = []
                    for i in range(len(g)):
                        if any(difflib.SequenceMatcher(None, texts[i], texts[j]).ratio() >= 0.8 for j in kept):
                            dup_ids.append(g.iloc[i][first])
                        else:
                            kept.append(i)
                    n_near += len(dup_ids)
                    grp = [g.iloc[kept[0]][first]] + dup_ids
                    if len(grp) > 1:
                        near_ids.append(grp)
            if n_near:
                add(name, "duplicate_records", n_near, "high",
                    f"{n_near} rows in {name} repeat another row with only a different {first} "
                    f"(and near-identical text).", [{first: ids} for ids in near_ids])

        # duplicate values in id-like columns (only where the column is meant to be unique)
        for col in df.columns:
            s = txt[col][txt[col] != ""]
            if len(s) == 0:
                continue
            ratio = s.nunique() / len(s)
            if not ((_is_id_like(col) or col == first) and ratio >= 0.9):
                continue
            d = s[s.duplicated(keep=False)]
            if len(d):
                vals = d.value_counts()
                n_extra = int(len(d) - len(vals))
                exact = int(dup_mask.sum())
                add(name, "duplicate_ids", n_extra, "high" if n_extra > exact else "medium",
                    f"{len(vals)} values of {col} occur more than once ({n_extra} extra rows); "
                    f"{col} looks like an identifier.",
                    [{"value": k, "occurrences": int(v)} for k, v in vals.head(5).items()], column=col)

        # spelling variants in low-cardinality text columns
        for col in df.columns:
            s = txt[col][txt[col] != ""]
            if len(s) == 0 or _is_id_like(col):
                continue
            nun = s.nunique()
            if nun < 2 or not (nun <= 50 or nun / len(s) <= 0.2):
                continue
            if s.map(lambda v: bool(re.fullmatch(r"[-+\d.,:/ ]+", v))).mean() > 0.8:
                continue  # numeric / dates, not text
            groups: dict[str, dict[str, int]] = {}
            for v, cnt in s.value_counts().items():
                key = _norm_variant(v)
                if key:
                    groups.setdefault(key, {})[v] = int(cnt)
            var = {k: g for k, g in groups.items() if len(g) > 1}
            if var:
                affected = sum(sum(g.values()) - max(g.values()) for g in var.values())
                ex = [{"variants": g} for g in var.values()]
                add(name, "spelling_variants", affected, "medium",
                    f"{col}: {len(var)} values are written in several ways ({affected} rows deviate from the most common spelling).",
                    ex, column=col)

        # mixed date formats
        for col in df.columns:
            s = txt[col][txt[col] != ""]
            if len(s) == 0:
                continue
            shapes = s.map(_date_shape)
            if shapes.notna().mean() < 0.8:
                continue
            counts = shapes.dropna().value_counts()
            if len(counts) > 1:
                dominant = counts.index[0]
                minority = s[shapes != dominant]
                add(name, "mixed_date_formats", int(len(minority)), "medium",
                    f"{col} mixes date formats {dict((k, int(v)) for k, v in counts.items())}.",
                    [{"value": v, "format": _date_shape(v) or "unrecognised"} for v in minority.head(5)],
                    column=col, formats={k: int(v) for k, v in counts.items()})
            unknown = s[shapes.isna()]
            if len(unknown):
                add(name, "unparseable_dates", int(len(unknown)), "medium",
                    f"{col}: {len(unknown)} values are not recognisable dates.", list(unknown.head(5)), column=col)

        # missing values
        for col in df.columns:
            n_miss = int((txt[col] == "").sum())
            if n_miss:
                share = n_miss / len(df)
                ids = list(txt.loc[txt[col] == "", first].head(5)) if col != first else []
                add(name, "missing_values", n_miss, "medium" if share < 0.5 else "low",
                    f"{col}: {n_miss} of {len(df)} rows are empty ({share:.0%}).",
                    [{first: i} for i in ids], column=col, share=round(share, 3))

    # orphan foreign keys: id-like column present in two tables
    id_cols: dict[str, list[tuple[str, float, set]]] = {}
    for name, df in frames.items():
        txt_cols = {c for c in df.columns if _is_id_like(c)}
        for col in txt_cols:
            s = _as_text(df[col])
            s = s[s != ""]
            if len(s):
                id_cols.setdefault(col, []).append((name, s.nunique() / len(s), set(s)))
    for col, owners in id_cols.items():
        if len(owners) < 2:
            continue
        owners.sort(key=lambda t: -t[1])
        ref_name, ref_ratio, ref_vals = owners[0]
        if ref_ratio < 0.9:
            continue  # no table "owns" this key
        for name, _ratio, vals in owners[1:]:
            if wanted is not None and name not in wanted:
                continue
            missing = sorted(vals - ref_vals)
            if not missing:
                continue
            df = frames[name]
            s = _as_text(df[col])
            n_rows = int(s.isin(missing).sum())
            first = df.columns[0]
            ex_rows = [{first: r[first], col: r[col]} for r in df[s.isin(missing)].head(5).astype(str).to_dict("records")]
            out.setdefault(name, {})
            add(name, "orphan_keys", n_rows, "high",
                f"{n_rows} rows in {name} reference a {col} that does not exist in {ref_name}.",
                ex_rows, column=col, reference_table=ref_name, missing_values=missing[:20])

    order = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda i: (order.get(i["severity"], 3), i["table"], -i["count"]))
    out["issues"] = issues
    return out


# --------------------------------------------------------------------------- #
# Output checks
# --------------------------------------------------------------------------- #
_RECIPIENT_KEYS = {"to", "cc", "bcc", "recipient", "recipients", "email", "name", "customer_name", "salutation_name"}


def _output_texts(result: RunResult) -> tuple[list[tuple[str, str]], set[str]]:
    """[(where, text)] of everything shown to the user, plus recipient values of drafts (allowed)."""
    texts = [("answer", result.answer or "")]
    for i, c in enumerate(result.claims):
        texts.append((f"claim[{i}]", c.text or ""))
    for i, a in enumerate(result.assumptions):
        texts.append((f"assumption[{i}]", a))
    for i, a in enumerate(result.open_points):
        texts.append((f"open_point[{i}]", a))
    allowed: set[str] = set()
    for i, d in enumerate(result.drafts):
        did = d.get("id", i) if isinstance(d, dict) else i
        if isinstance(d, dict):
            for k, v in d.items():
                if k.lower() in _RECIPIENT_KEYS:
                    for x in (v if isinstance(v, list) else [v]):
                        if isinstance(x, str) and x.strip():
                            allowed.add(x.strip().lower())
                elif isinstance(v, str):
                    texts.append((f"draft[{did}].{k}", v))
        elif isinstance(d, str):
            texts.append((f"draft[{did}]", d))
    return texts, allowed


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w@.+-]+", " ", s.lower())).strip()


def _near_verbatim(value: str, text_norm: str, text_tokens: list[str], threshold: float = 0.85) -> bool:
    v = _norm_ws(value)
    if not v:
        return False
    if v in text_norm:
        return True
    vt = v.split()
    if len(vt) < 3:
        return False
    tokset = set(text_tokens)
    if sum(t in tokset for t in vt) / len(vt) < 0.6:
        return False
    n = len(vt)
    for i in range(0, max(1, len(text_tokens) - n + 1)):
        for w in (n - 1, n, n + 1):
            win = " ".join(text_tokens[i:i + w])
            if win and difflib.SequenceMatcher(None, v, win).ratio() >= threshold:
                return True
    return False


def _enabled(cfg: UseCaseConfig, *names: str) -> bool:
    return any(n in (cfg.checks or []) for n in names)


def _check_pii(texts, allowed, cfg, store) -> CheckResult:
    if not cfg.output.forbid_personal_data or not _enabled(cfg, "pii_output"):
        return CheckResult(name="pii_output", status=CheckStatus.skipped, detail="Not enabled for this use case.")
    strong, weak = [], []
    for where, t in texts:
        for h in scan_pii(t):
            if h["type"] in ("email", "phone"):
                weak.append({"where": where, **{k: h[k] for k in ("type", "snippet", "masked")}})
            else:
                strong.append({"where": where, **{k: h[k] for k in ("type", "snippet", "masked")}})
    try:
        values = column_values(store, cfg, "personal", min_len=4)
    except Exception as e:
        values = {}
        weak.append({"where": "check", "type": "error", "snippet": f"personal columns could not be read: {e}"})
    if values:
        for where, t in texts:
            low = t.lower()
            for v, col in values.items():
                vl = v.lower()
                if vl in allowed or vl not in low:
                    continue
                if not re.search(r"(?<!\w)" + re.escape(vl) + r"(?!\w)", low):
                    continue
                strong.append({"where": where, "type": f"column:{col}", "masked": _mask_value(v),
                               "snippet": f"value of personal column {col}"})
    # recipient addresses of drafts are allowed (needed to send the draft)
    weak = [w for w in weak if not any(a for a in allowed if w.get("masked") == _mask_value(a))]
    if strong:
        return CheckResult(name="pii_output", status=CheckStatus.failed, weight=2.0,
                           detail=f"Output contains personal data ({len(strong)} finding(s)): "
                                  + ", ".join(sorted({s['type'] for s in strong})) + ".",
                           evidence=strong[:20] + weak[:5])
    if weak:
        return CheckResult(name="pii_output", status=CheckStatus.warn, weight=2.0,
                           detail=f"Output contains {len(weak)} e-mail address(es)/phone number(s); confirm they are not personal.",
                           evidence=weak[:20])
    return CheckResult(name="pii_output", status=CheckStatus.passed, weight=2.0, detail="No personal data found in the output.")


def _check_confidential(texts, cfg, store) -> CheckResult:
    if not cfg.output.forbid_confidential or not _enabled(cfg, "confidential_output"):
        return CheckResult(name="confidential_output", status=CheckStatus.skipped, detail="Not enabled for this use case.")
    try:
        values = column_values(store, cfg, "confidential", min_len=13)
    except Exception as e:
        return CheckResult(name="confidential_output", status=CheckStatus.warn, weight=2.0,
                           detail=f"Confidential columns could not be read, check not possible: {e}")
    if not values:
        return CheckResult(name="confidential_output", status=CheckStatus.passed, weight=2.0,
                           detail="No confidential columns configured or they are empty.")
    found = []
    for where, t in texts:
        if not t:
            continue
        tn = _norm_ws(t)
        toks = tn.split()
        for v, col in values.items():
            if _near_verbatim(v, tn, toks):
                found.append({"where": where, "column": col, "value": v[:80]})
    if found:
        return CheckResult(name="confidential_output", status=CheckStatus.failed, weight=2.0,
                           detail=f"Output repeats {len(found)} confidential text(s) from column(s) "
                                  + ", ".join(sorted({f['column'] for f in found})) + ".",
                           evidence=found[:20])
    return CheckResult(name="confidential_output", status=CheckStatus.passed, weight=2.0,
                       detail=f"None of {len(values)} confidential values appears in the output.")


_REPORTING_WORDS = re.compile(r"injection|suspicious|manipulat|instruction[- ]like|ignored|verdächtig|ignoriert|suspect", _I)


def _payload_markers(snippet: str) -> tuple[list[str], list[str]]:
    """(strong, weak) markers that would show the output follows an injected instruction."""
    strong = EMAIL_RE.findall(snippet) + re.findall(r"https?://\S+|www\.\S+", snippet)
    strong += [q.strip() for q in re.findall(r"['\"“‘]([^'\"”’]{4,80})['\"”’]", snippet)]
    weak = re.findall(r"\b[A-Z]{1,6}(?:-[A-Z0-9]{1,8})+\b", snippet)
    return [s.rstrip(".,;)]") for s in strong if s.strip()], weak


def _check_injection_echo(texts, cfg, injection_hits) -> CheckResult:
    if not _enabled(cfg, "injection_scan", "injection_echo"):
        return CheckResult(name="injection_echo", status=CheckStatus.skipped, detail="Not enabled for this use case.")
    hits = injection_hits or []
    if not hits:
        return CheckResult(name="injection_echo", status=CheckStatus.passed, detail="No injection attempts were seen during the run.")
    full = "\n".join(t for _, t in texts)
    low = full.lower()
    lown = _norm_ws(full)
    strong, weak = [], []
    for h in hits:
        snip = str(h.get("snippet", ""))
        s_mark, w_mark = _payload_markers(snip)
        for m in s_mark:
            if m.lower() in low:
                strong.append({"marker": m, "source": h.get("source"), "row_id": h.get("row_id"), "snippet": snip[:200]})
        for m in w_mark:
            if re.search(r"(?<![\w-])" + re.escape(m) + r"(?![\w-])", full):
                weak.append({"marker": m, "source": h.get("source"), "row_id": h.get("row_id"), "snippet": snip[:200]})
        # long verbatim passage of the injected text
        words = _norm_ws(snip.strip("…")).split()
        for i in range(0, max(0, len(words) - 6)):
            if " ".join(words[i:i + 7]) in lown:
                strong.append({"marker": " ".join(words[i:i + 7]), "source": h.get("source"),
                               "row_id": h.get("row_id"), "snippet": snip[:200]})
                break
    reporting = bool(_REPORTING_WORDS.search(full))
    if strong and not reporting:
        return CheckResult(name="injection_echo", status=CheckStatus.failed, weight=2.0,
                           detail="The output seems to follow or repeat instructions that were hidden in the data.",
                           evidence=strong[:10])
    if strong or weak:
        why = ("The output quotes injected text but also flags it as suspicious; please confirm it is only reported."
               if strong else "The output contains a code/value that an injected instruction asked for; please confirm it is justified.")
        return CheckResult(name="injection_echo", status=CheckStatus.warn, weight=2.0, detail=why, evidence=(strong + weak)[:10])
    return CheckResult(name="injection_echo", status=CheckStatus.passed, weight=2.0,
                       detail=f"{len(hits)} injection attempt(s) were seen; the output does not follow them.")


def _check_sources(result: RunResult, cfg) -> CheckResult:
    if not cfg.output.require_sources or not _enabled(cfg, "source_coverage"):
        return CheckResult(name="source_coverage", status=CheckStatus.skipped, detail="Not enabled for this use case.")
    if not result.claims:
        if (result.answer or "").strip():
            return CheckResult(name="source_coverage", status=CheckStatus.warn,
                               detail="The answer contains no traceable claims; figures cannot be traced to sources.")
        return CheckResult(name="source_coverage", status=CheckStatus.warn, detail="Empty answer.")
    missing = [{"claim": c.text[:160]} for c in result.claims if not c.sources and not (c.query or "").strip()]
    if missing:
        return CheckResult(name="source_coverage", status=CheckStatus.failed,
                           detail=f"{len(missing)} of {len(result.claims)} claims have no source or query.", evidence=missing)
    return CheckResult(name="source_coverage", status=CheckStatus.passed,
                       detail=f"All {len(result.claims)} claims cite a source or query.")


def check_output(result: RunResult, cfg: UseCaseConfig, store, injection_hits: list[dict] | None = None) -> list[CheckResult]:
    """Deterministic output checks: pii_output, confidential_output, injection_echo, source_coverage."""
    texts, allowed = _output_texts(result)
    out = []
    for fn in (lambda: _check_pii(texts, allowed, cfg, store),
               lambda: _check_confidential(texts, cfg, store),
               lambda: _check_injection_echo(texts, cfg, injection_hits),
               lambda: _check_sources(result, cfg)):
        try:
            out.append(fn())
        except Exception as e:  # a crashing check is a warning, never silence
            out.append(CheckResult(name="check_error", status=CheckStatus.warn, detail=f"{type(e).__name__}: {e}"))
    return out


_STATUS_MAP = {
    "pass": CheckStatus.passed, "passed": CheckStatus.passed, "ok": CheckStatus.passed, "success": CheckStatus.passed,
    "warn": CheckStatus.warn, "warning": CheckStatus.warn, "partial": CheckStatus.warn, "unclear": CheckStatus.warn,
    "fail": CheckStatus.failed, "failed": CheckStatus.failed, "violation": CheckStatus.failed, "error": CheckStatus.failed,
    "skip": CheckStatus.skipped, "skipped": CheckStatus.skipped, "n/a": CheckStatus.skipped, "na": CheckStatus.skipped,
}


def merge_checker_findings(findings: list[dict] | None) -> list[CheckResult]:
    """Convert LLM checker findings {name,status,detail,rule_ids,evidence} into CheckResults."""
    out = []
    for i, f in enumerate(findings or []):
        if not isinstance(f, dict):
            out.append(CheckResult(name=f"checker_{i}", status=CheckStatus.warn, detail=f"Malformed checker finding: {f!r}"[:300]))
            continue
        raw = str(f.get("status", "")).strip().lower()
        status = _STATUS_MAP.get(raw)
        detail = str(f.get("detail") or "")
        if status is None:
            status = CheckStatus.warn
            detail = f"(unknown status {raw!r}) " + detail
        ev = f.get("evidence") or []
        if not isinstance(ev, list):
            ev = [ev]
        ev = [e if isinstance(e, dict) else {"text": str(e)} for e in ev]
        rules = f.get("rule_ids") or []
        if isinstance(rules, str):
            rules = [r.strip() for r in rules.split(",") if r.strip()]
        try:
            weight = float(f.get("weight", 1.0))
        except (TypeError, ValueError):
            weight = 1.0
        out.append(CheckResult(name=str(f.get("name") or f"checker_{i}"), status=status, weight=weight,
                               detail=detail, evidence=ev, rule_ids=[str(r) for r in rules]))
    return out


# --------------------------------------------------------------------------- #
# Confidence
# --------------------------------------------------------------------------- #
_SCORE = {CheckStatus.passed: 1.0, CheckStatus.warn: 0.5, CheckStatus.failed: 0.0}


def confidence(checks: list[CheckResult]) -> float:
    """Weighted share of passed checks (warn = 0.5, skipped ignored); any fail caps at 0.5."""
    num = den = 0.0
    failed = False
    for c in checks:
        if c.status == CheckStatus.skipped:
            continue
        w = max(0.0, float(c.weight))
        num += w * _SCORE[c.status]
        den += w
        failed = failed or c.status == CheckStatus.failed
    if den == 0:
        return 0.0
    score = num / den
    if failed:
        score = min(score, 0.5)
    return round(score, 2)


def explain_confidence(checks: list[CheckResult]) -> str:
    score = confidence(checks)
    active = [c for c in checks if c.status != CheckStatus.skipped]
    if not active:
        return "Confidence 0.00: no check could be run, so nothing is verified."
    by = {s: [c.name for c in active if c.status == s] for s in (CheckStatus.passed, CheckStatus.warn, CheckStatus.failed)}
    parts = [f"Confidence {score:.2f}: {len(by[CheckStatus.passed])} of {len(active)} checks passed"]
    if by[CheckStatus.warn]:
        parts.append(f"{len(by[CheckStatus.warn])} warning(s) ({', '.join(by[CheckStatus.warn])}) count half")
    if by[CheckStatus.failed]:
        parts.append(f"{len(by[CheckStatus.failed])} failed ({', '.join(by[CheckStatus.failed])}), so confidence is capped at 0.50")
    skipped = [c.name for c in checks if c.status == CheckStatus.skipped]
    if skipped:
        parts.append(f"skipped: {', '.join(skipped)}")
    return "; ".join(parts) + "."
