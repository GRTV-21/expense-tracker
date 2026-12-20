"""Runs syncs one at a time, in a background thread, and remembers the last result."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session

from app.config import get_settings
from app.db import get_engine, utcnow
from app.ingest.sync import DEFAULT_BACKFILL_DAYS, SyncReport, sync_all

log = logging.getLogger(__name__)


@dataclass
class SyncState:
    running: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None
    reports: list[SyncReport] = field(default_factory=list)


class SyncRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state = SyncState()

    def run(self, backfill_days: int = DEFAULT_BACKFILL_DAYS) -> list[SyncReport] | None:
        """Sync every active account now. Returns None if a sync is already running."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            self.state.running = True
            self.state.started_at = utcnow()
            with Session(get_engine()) as session:
                reports = sync_all(session, get_settings(), backfill_days=backfill_days)
            self.state.reports = reports
            for r in reports:
                log.info("sync %s: %d new, %d duplicates, %d need review, error=%s",
                         r.account, r.new_transactions, r.duplicates, r.needs_review, r.error)
            return reports
        except Exception:
            log.exception("sync failed")
            return None
        finally:
            self.state.running = False
            self.state.finished_at = utcnow()
            self._lock.release()

    @contextmanager
    def paused(self) -> Iterator[bool]:
        """Keep syncs from running meanwhile (e.g. while deleting someone's data).

        Yields False, without waiting, if a sync is running right now.
        """
        got = self._lock.acquire(blocking=False)
        try:
            yield got
        finally:
            if got:
                self._lock.release()

    def start(self, backfill_days: int = DEFAULT_BACKFILL_DAYS) -> bool:
        """Start a sync in a background thread. False if one is already running."""
        if self.state.running:
            return False
        threading.Thread(target=self.run, kwargs={"backfill_days": backfill_days}, daemon=True).start()
        return True


runner = SyncRunner()
