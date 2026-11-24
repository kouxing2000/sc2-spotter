"""Event log: `emit` only puts a dict on a queue; a background thread writes JSONL (rule 5:
no synchronous file writes in on_step)."""

from __future__ import annotations

import json
import queue
import threading
import time
from pathlib import Path
from typing import Any, Protocol

_STOP = object()
QUEUE_LIMIT = 200_000  # events; beyond this new events are dropped and counted


class Telemetry(Protocol):
    def emit(self, kind: str, /, **fields: Any) -> None: ...


class NullTelemetry:
    def emit(self, kind: str, /, **fields: Any) -> None:
        pass

    def close(self) -> None:
        pass


class MemoryTelemetry:
    """Keeps events in a list (tests, and scenarios that read their own events)."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def emit(self, kind: str, /, **fields: Any) -> None:
        self.events.append({"kind": kind, **fields})

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["kind"] == kind]

    def close(self) -> None:
        pass


class JsonlTelemetry:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.dropped = 0
        self._queue: queue.Queue[object] = queue.Queue(maxsize=QUEUE_LIMIT)
        self._thread = threading.Thread(target=self._run, name="telemetry-writer", daemon=True)
        self._thread.start()

    def emit(self, kind: str, /, **fields: Any) -> None:
        record = {"wall": round(time.time(), 3), "kind": kind, **fields}
        try:
            self._queue.put_nowait(record)
        except queue.Full:
            self.dropped += 1

    def _run(self) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            while True:
                item = self._queue.get()
                if item is _STOP:
                    break
                fh.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
                if self._queue.empty():
                    fh.flush()

    def close(self, timeout: float = 10.0) -> None:
        if self._thread.is_alive():
            self._queue.put(_STOP)
            self._thread.join(timeout)
