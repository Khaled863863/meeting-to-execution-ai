"""Single background writer for audit logs, security events and telemetry.

These records must persist independently of the request transaction (a blocked action rolls back,
but its security event must remain). A dedicated writer thread with its own session achieves that
without lock contention against the request's open transaction (important on SQLite)."""
from __future__ import annotations

import logging
import queue
import threading

log = logging.getLogger("m2e.writer")
_q: queue.Queue = queue.Queue()
_started = threading.Event()
_lock = threading.Lock()


def _worker() -> None:
    from app.db import SessionLocal
    while True:
        obj = _q.get()
        try:
            for attempt in range(5):
                try:
                    with SessionLocal() as s:
                        s.add(obj)
                        s.commit()
                    break
                except Exception:  # transient lock contention → retry; never crash the writer
                    if attempt == 4:
                        log.exception("dropping %s after retries", type(obj).__name__)
                    threading.Event().wait(0.2 * (attempt + 1))
        finally:
            _q.task_done()


def enqueue(obj) -> None:
    if not _started.is_set():
        with _lock:
            if not _started.is_set():
                threading.Thread(target=_worker, daemon=True, name="audit-writer").start()
                _started.set()
    _q.put(obj)


def flush(timeout: float = 10.0) -> None:
    """Wait until queued records are written (used before reading audit/security/telemetry data)."""
    done = threading.Event()

    def waiter():
        _q.join()
        done.set()
    threading.Thread(target=waiter, daemon=True).start()
    done.wait(timeout)
