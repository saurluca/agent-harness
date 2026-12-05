"""Run agent-written Python against copies of the tables in an isolated subprocess.

- `python -I` (isolated: no user site, no env-based imports), cwd = fresh temp dir
- environment stripped (no proxy / API keys), sockets disabled inside the child
- tables are pickled into the temp dir and exposed as the dict `tables`
- the code may set `result` (made JSON-safe); stdout is captured; killed on timeout
"""
from __future__ import annotations

import json
import os
import pickle
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

MAX_OUTPUT = 20_000

_RUNNER = r'''
import contextlib, io, json, pickle, socket, sys, traceback
def _no_net(*a, **k):
    raise PermissionError("network access is disabled in the sandbox")
socket.socket = _no_net; socket.create_connection = _no_net
import pandas as pd
with open("tables.pkl", "rb") as f:
    tables = pickle.load(f)
code = open("code.py", encoding="utf-8").read()
g = {"__name__": "__main__", "tables": tables, "pd": pd}
buf, err = io.StringIO(), None
try:
    with contextlib.redirect_stdout(buf):
        exec(compile(code, "<agent-code>", "exec"), g)
except BaseException:
    err = traceback.format_exc(limit=5)
def safe(v):
    if isinstance(v, pd.DataFrame):
        return json.loads(v.to_json(orient="records", date_format="iso"))
    if isinstance(v, pd.Series):
        return json.loads(v.to_json(date_format="iso"))
    return json.loads(json.dumps(v, default=str))
try:
    res = safe(g.get("result"))
except Exception as e:
    res, err = None, (err or "") + f"result not JSON-serialisable: {e}"
with open("out.json", "w", encoding="utf-8") as f:
    json.dump({"stdout": buf.getvalue(), "result": res, "error": err}, f)
'''


def _clean_env(tmp: str) -> dict[str, str]:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tmp, "TMPDIR": tmp,
           "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    return env  # no *_PROXY, no API keys, nothing else from the parent


def run_python(code: str, tables: dict[str, pd.DataFrame] | None = None, timeout: float = 10) -> dict:
    with tempfile.TemporaryDirectory(prefix="harness-sbx-") as tmp:
        d = Path(tmp)
        with (d / "tables.pkl").open("wb") as f:
            pickle.dump(dict(tables or {}), f)
        (d / "code.py").write_text(code, encoding="utf-8")
        (d / "runner.py").write_text(_RUNNER, encoding="utf-8")
        try:
            proc = subprocess.run([sys.executable, "-I", "runner.py"], cwd=tmp, env=_clean_env(tmp),
                                  capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"stdout": "", "result": None, "error": f"timeout after {timeout}s (process killed)"}
        out = d / "out.json"
        if not out.exists():
            return {"stdout": proc.stdout[-MAX_OUTPUT:], "result": None,
                    "error": (proc.stderr or f"sandbox exited with code {proc.returncode}")[-MAX_OUTPUT:]}
        data = json.loads(out.read_text(encoding="utf-8"))
        data["stdout"] = (data.get("stdout") or "")[-MAX_OUTPUT:]
        return data
