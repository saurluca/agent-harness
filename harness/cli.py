"""Terminal front end.

    python -m harness.cli run --usecase uc1_sales_kpis "question" [--user u] [--tech] [--auto]
    python -m harness.cli verify runs/<id>.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

from .audit import AuditLog
from .contracts import Decision, DecisionRequest, Event, Scope


def _print_event(ev: Event, tech: bool) -> None:
    if ev.audience == "tech" and not tech:
        return
    role = f"[{ev.role.value}] " if ev.role else ""
    print(f"{ev.seq:>3} {ev.type:<20} {role}{ev.summary}", flush=True)
    if ev.type == "result":
        res = ev.data.get("result") or {}
        print("\n" + "=" * 70 + "\n" + (res.get("answer") or "") + "\n" + "=" * 70)
        for p in res.get("open_points", []):
            print(f"  open point: {p}")
        print(f"  confidence: {ev.data.get('confidence')}  outcome: {ev.data.get('outcome')}\n",
              flush=True)


def _ask_stdin(req: DecisionRequest, user: str, lock: threading.Lock) -> Decision:
    with lock:
        print("\n" + "-" * 70)
        print(f"DECISION ({req.kind.value}): {req.question}")
        for k in ("summary", "interpretation", "reasons", "action", "args", "draft"):
            if req.context.get(k):
                print(f"  {k}: {json.dumps(req.context[k], ensure_ascii=False, default=str)[:800]}")
        for k in ("assumptions",):
            for a in req.context.get(k) or []:
                print(f"  assumption: {a}")
        for i, o in enumerate(req.options, 1):
            print(f"  {i}) {o}")
        while True:
            raw = input("Your choice (number" + (" or free text" if req.allow_free_text else "")
                        + "): ").strip()
            if raw.isdigit() and 1 <= int(raw) <= len(req.options):
                choice = req.options[int(raw) - 1]
                break
            if raw and req.allow_free_text:
                choice = raw
                break
            print("  invalid choice")
        comment = None
        if choice.lower() == "change":
            comment = input("Describe the corrected task: ").strip() or None
        remember, promote = False, None
        if req.remember_option:
            remember = input("Save as your personal knowledge? [y/N]: ").strip().lower() == "y"
            if remember:
                p = input("Promote to department/general? [n/department/general]: ").strip().lower()
                promote = Scope(p) if p in ("department", "general") else None
        print("-" * 70, flush=True)
        return Decision(request_id=req.id, run_id=req.run_id, choice=choice, comment=comment,
                        remember=remember, promote_to=promote, user=user)


def cmd_run(args) -> int:
    from .orchestrator import Orchestrator
    lock = threading.Lock()

    def auto(req: DecisionRequest):
        if args.auto:
            return req.options[0]
        return _ask_stdin(req, args.user, lock)

    orch = Orchestrator(runs_root=args.runs, knowledge_root=args.knowledge, auto_decide=auto)
    done = threading.Event()
    printed = {"seq": 0}

    def on_event(ev: Event):
        with lock:
            if ev.seq > printed["seq"]:
                printed["seq"] = ev.seq
                _print_event(ev, args.tech)
        if ev.type in ("run.finished", "run.failed"):
            done.set()

    run_id = orch.start(args.usecase, args.question, user=args.user)
    orch.subscribe(run_id, on_event)
    with lock:  # replay what happened before we subscribed
        for ev in orch.events(run_id):
            if ev.seq > printed["seq"]:
                printed["seq"] = ev.seq
                _print_event(ev, args.tech)
                if ev.type in ("run.finished", "run.failed"):
                    done.set()
    done.wait()
    orch.wait(run_id, timeout=5)
    st = orch.get_state(run_id)
    ok, msg = orch.log(run_id).verify()
    print(f"run {run_id}: status={st['status']} confidence={st['confidence']} "
          f"log={'verified' if ok else 'BROKEN: ' + msg}  ({orch.log(run_id).path})")
    return 0 if st["status"] in ("done", "escalated") else 1


def cmd_verify(args) -> int:
    p = Path(args.path)
    log = AuditLog(p.stem, p.parent)
    ok, msg = log.verify()
    n = len(log.read())
    print(f"{p}: {n} records, {'OK - hash chain intact' if ok else 'FAILED - ' + msg}")
    return 0 if ok else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a question interactively")
    r.add_argument("question")
    r.add_argument("--usecase", required=True)
    r.add_argument("--user", default="demo-user")
    r.add_argument("--runs", default="runs")
    r.add_argument("--knowledge", default="knowledge_store")
    r.add_argument("--tech", action="store_true", help="also show technical events")
    r.add_argument("--auto", action="store_true", help="answer every decision with option 1")
    r.set_defaults(fn=cmd_run)
    v = sub.add_parser("verify", help="verify the hash chain of a run log")
    v.add_argument("path")
    v.set_defaults(fn=cmd_verify)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
