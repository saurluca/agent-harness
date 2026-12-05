"""Append-only, hash-chained audit log (one JSONL file per run).

Every Event is written here before it is streamed anywhere. Each record holds the
hash of the previous one, so any edit, deletion or reordering breaks `verify()`.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Callable, Iterable

from .contracts import Event

GENESIS = "0" * 64


def _digest(event: Event) -> str:
    body = event.model_dump(mode="json", exclude={"hash"})
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def content_hash(obj) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, run_id: str, root: Path | str = "runs"):
        self.run_id = run_id
        self.dir = Path(root)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / f"{run_id}.jsonl"
        self._lock = threading.Lock()
        self._listeners: list[Callable[[Event], None]] = []
        self._seq, self._last = 0, GENESIS
        if self.path.exists():
            for ev in self.read():
                self._seq, self._last = ev.seq, ev.hash

    def subscribe(self, fn: Callable[[Event], None]) -> None:
        self._listeners.append(fn)

    def append(self, event: Event) -> Event:
        with self._lock:
            self._seq += 1
            event.seq, event.run_id, event.prev_hash = self._seq, self.run_id, self._last
            event.hash = _digest(event)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(event.model_dump_json() + "\n")
            self._last = event.hash
        for fn in list(self._listeners):
            try:
                fn(event)
            except Exception:  # a broken listener must never break the log
                pass
        return event

    def read(self) -> list[Event]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as f:
            return [Event.model_validate_json(line) for line in f if line.strip()]

    def verify(self) -> tuple[bool, str]:
        try:
            events = self.read()
        except Exception as e:  # unparseable line = tampered or corrupted log
            return False, f"log unreadable: {type(e).__name__}"
        return verify_events(events)


def verify_events(events: Iterable[Event]) -> tuple[bool, str]:
    prev = GENESIS
    for i, ev in enumerate(events, start=1):
        if ev.seq != i:
            return False, f"sequence broken at record {i} (seq={ev.seq})"
        if ev.prev_hash != prev:
            return False, f"chain broken at seq {ev.seq}: prev_hash mismatch"
        if _digest(ev) != ev.hash:
            return False, f"record {ev.seq} was modified (hash mismatch)"
        prev = ev.hash
    return True, "ok"
