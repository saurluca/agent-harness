"""Read-only SQL access to the use-case tables (DuckDB, in-memory).

Every `DataSource` of the config is loaded once into an in-memory table. After
loading, DuckDB external access is disabled and the configuration locked, so a
query can never touch the file system. On top of that `check_sql` only lets a
single SELECT/WITH statement through (defence in depth).
"""
from __future__ import annotations

import datetime as dt
import decimal
import math
import re
import threading
from typing import Any

import duckdb
import pandas as pd

from ..config import resolve_path
from ..contracts import UseCaseConfig

FORBIDDEN_KEYWORDS = [
    "INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER", "TRUNCATE", "COPY",
    "ATTACH", "DETACH", "INSTALL", "LOAD", "PRAGMA", "SET", "RESET", "EXPORT", "IMPORT",
    "CALL", "EXECUTE", "PREPARE", "CHECKPOINT", "VACUUM", "GRANT", "REVOKE",
]
FORBIDDEN_FUNCTIONS = [
    "read_csv", "read_csv_auto", "read_parquet", "parquet_scan", "read_json", "read_json_auto",
    "read_json_objects", "read_ndjson", "read_text", "read_blob", "glob", "sniff_csv",
    "csv_scan", "parquet_metadata", "parquet_schema", "getenv", "read_xlsx", "st_read",
]
_KW_RE = re.compile(r"\b(" + "|".join(FORBIDDEN_KEYWORDS) + r")\b", re.I)
_FN_RE = re.compile(r"\b(" + "|".join(FORBIDDEN_FUNCTIONS) + r")\s*\(", re.I)
_FROM_LITERAL_RE = re.compile(r"\b(FROM|JOIN)\s*\(?\s*'", re.I)


def _strip_comments(sql: str) -> str:
    """Remove -- and /* */ comments, leaving string literals intact."""
    out, i, n = [], 0, len(sql)
    while i < n:
        c = sql[i]
        if c in ("'", '"'):
            j = i + 1
            while j < n and not (sql[j] == c and (j + 1 >= n or sql[j + 1] != c)):
                j += 2 if sql[j] == c else 1
            out.append(sql[i:j + 1]); i = j + 1
        elif sql.startswith("--", i):
            j = sql.find("\n", i); i = n if j < 0 else j
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2); i = n if j < 0 else j + 2
            out.append(" ")
        else:
            out.append(c); i += 1
    return "".join(out)


def _blank_strings(sql: str) -> str:
    """Replace single-quoted literals with '' so keywords inside strings are ignored."""
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def check_sql(sql: str) -> str:
    """Return the cleaned statement or raise PermissionError with the reason."""
    clean = _strip_comments(sql or "").strip().rstrip(";").strip()
    if not clean:
        raise PermissionError("empty query")
    code = _blank_strings(clean)
    if ";" in code:
        raise PermissionError("only a single statement is allowed")
    if not re.match(r"^\(?\s*(SELECT|WITH)\b", code, re.I):
        raise PermissionError("only SELECT / WITH queries are allowed (read-only)")
    if m := _KW_RE.search(code):
        raise PermissionError(f"keyword '{m.group(1).upper()}' is not allowed (read-only)")
    if m := _FN_RE.search(code):
        raise PermissionError(f"function '{m.group(1)}' is not allowed (no file access)")
    if _FROM_LITERAL_RE.search(clean):
        raise PermissionError("reading files or paths in FROM/JOIN is not allowed")
    return clean


def _jsonable(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    return str(v)


class DataStore:
    def __init__(self, cfg: UseCaseConfig):
        self.cfg = cfg
        self.sources = {ds.name: ds for ds in cfg.data_sources}
        self.load_errors: dict[str, str] = {}
        self._lock = threading.Lock()
        self.con = duckdb.connect(":memory:")
        for ds in cfg.data_sources:
            path = str(resolve_path(ds.path)).replace("'", "''")
            base = f"read_csv_auto('{path}', header=true, sample_size=-1"
            try:
                self.con.execute(f'CREATE TABLE "{ds.name}" AS SELECT * FROM {base})')
            except duckdb.Error as e:  # messy file: keep everything as raw strings
                self.load_errors[ds.name] = str(e).splitlines()[0]
                self.con.execute(f'CREATE TABLE "{ds.name}" AS SELECT * FROM {base}, all_varchar=true)')
        self.con.execute("SET enable_external_access=false")
        self.con.execute("SET lock_configuration=true")

    # ------------------------------------------------------------------ meta
    def _table(self, table: str) -> str:
        if table not in self.sources:
            raise KeyError(f"unknown table '{table}'. Known: {sorted(self.sources)}")
        return table

    def _columns(self, table: str) -> list[tuple[str, str]]:
        with self._lock:
            return [(r[0], r[1]) for r in self.con.execute(f'DESCRIBE "{table}"').fetchall()]

    def list_tables(self) -> list[dict]:
        out = []
        for name, ds in self.sources.items():
            with self._lock:
                rows = self.con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            out.append({
                "name": name, "description": ds.description, "rows": rows,
                "data_class": ds.data_class.value,
                "columns": [{"name": c, "type": t} for c, t in self._columns(name)],
            })
        return out

    def describe(self, table: str) -> dict:
        t = self._table(table)
        ds = self.sources[t]
        cols = []
        for c, typ in self._columns(t):
            q = f'"{c}"'
            with self._lock:
                nulls, distinct = self.con.execute(
                    f"SELECT count(*) FILTER (WHERE {q} IS NULL OR trim(CAST({q} AS VARCHAR)) = ''), "
                    f"count(DISTINCT {q}) FROM \"{t}\"").fetchone()
                samples = [r[0] for r in self.con.execute(
                    f'SELECT DISTINCT {q} FROM "{t}" WHERE {q} IS NOT NULL LIMIT 5').fetchall()]
            cols.append({"name": c, "type": typ, "nulls": nulls, "distinct": distinct,
                         "samples": _jsonable(samples),
                         "untrusted_text": c in ds.untrusted_text_columns,
                         "personal": c in ds.personal_columns,
                         "confidential": c in ds.confidential_columns})
        return {"name": t, "description": ds.description, "columns": cols,
                "note": self.load_errors.get(t, "")}

    # ----------------------------------------------------------------- query
    def query(self, sql: str, limit: int = 500) -> dict:
        clean = check_sql(sql)
        with self._lock:
            cur = self.con.cursor()
            try:
                stmts = cur.extract_statements(clean)
                if len(stmts) != 1 or stmts[0].type != duckdb.StatementType.SELECT:
                    raise PermissionError("only a single SELECT statement is allowed")
                cur.execute(clean)
                cols = [d[0] for d in cur.description]
                raw = cur.fetchmany(limit + 1)
            finally:
                cur.close()
        rows = [{c: _jsonable(v) for c, v in zip(cols, r)} for r in raw[:limit]]
        return {"columns": cols, "rows": rows, "row_count": len(rows),
                "truncated": len(raw) > limit}

    def dataframe(self, table: str) -> pd.DataFrame:
        t = self._table(table)
        with self._lock:
            return self.con.execute(f'SELECT * FROM "{t}"').df()

    def dataframes(self) -> dict[str, pd.DataFrame]:
        return {t: self.dataframe(t) for t in self.sources}
