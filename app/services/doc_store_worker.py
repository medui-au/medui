"""The document store's worker (ADR-193, plan §6): takes documents from doc_store_queue and reads
them into the store, one OCR request at a time per thread (DOCUMENT_OCR_MAX_PARALLEL threads).

It runs as its own long-lived process (`python doc_store_worker.py`), never inside gunicorn. The
guards come from an incident (a long-running worker ran out of file handles from leaked BP
connections) and from the usual ways a queue gets stuck:

  pooling off      pyodbc.pooling = False, set by the entry script before anything connects;
                   instead the reader keeps its BP connections for a run of up to 200 documents
                   and closes them when the queue is empty (doc_store_service.begin_run/end_run)
  heartbeat        every minute: last seen, open files, documents read, state → SystemSetting
                   'doc_store.worker.<host>' (shown in Setup, step 6)
  planned restart  exits cleanly after 24 h, 5,000 documents or 500 open files; systemd or
                   compose starts it again
  attempts         3 per document, with backoff (5 min, then 1 h); a lease that runs out
                   returns the document to the queue, and fails it after the last attempt
  size cap         over 20 MB or 30 pages: 'too_large', never sent for OCR
  circuit breaker  5 OCR failures in a row (different documents): pause 10 minutes
  format stop      10 OCR failures in a day for one format: stop sending that format today

It also runs the appointment-book prefill once a day (doc_store_service.prefill_due/run_prefill,
on the instance with DOCUMENT_PREFILL_ENABLED), and reads prefill documents only in its hours.

Enrichment (phase 2, doc_store_enrich_service): when a thread finds nothing to read, and enrichment
is switched on and within its hours, it enriches one stored document with the chosen [CLS]
pipeline's local model. One model request at a time across the worker's threads; reading always
comes first, checked between documents. A model host that can't be reached 3 times in a row pauses
enrichment for 10 minutes (reading carries on). A document a doctor asked to have summarised again
(Resummarise, ADR-210) is done outside the hours too.

Nothing is logged but counts, statuses, error class names and queue ids.
"""
from __future__ import annotations

import os
import signal
import socket
import threading
import time
from collections import Counter
from datetime import date

from flask import Flask

from app.repositories import doc_store_repository as repo
from app.services import doc_store_service as svc
from app.services import doc_store_summariser_source as summariser_source

HEARTBEAT_S = 60
IDLE_SLEEP_S = 5
OFF_SLEEP_S = 60
RESTART_AFTER_S = 24 * 3600
RESTART_AFTER_DOCS = 5000
RESTART_OPEN_FILES = 500
WARN_OPEN_FILES = 200
BREAKER_FAILS = 5
BREAKER_PAUSE_S = 10 * 60
ENRICH_BREAKER_FAILS = 3
ENRICH_CONFIG_S = 60           # re-read the enrichment settings at most once a minute
FORMAT_STOP_FAILS = 10
RUN_DOCS = 200                 # documents per run on the same BP connections


def open_files() -> int:
    try:
        return len(os.listdir('/proc/self/fd'))
    except OSError:
        return -1


class Guards:
    """The circuit breaker and the format stop: shared by the worker's threads."""

    def __init__(self, clock=time.monotonic, today=date.today):
        self._lock = threading.Lock()
        self._clock, self._today = clock, today
        self.consecutive = 0
        self.paused_until = 0.0
        self._day = today()
        self.format_fails: Counter = Counter()

    def _roll_day(self):
        if self._today() != self._day:
            self._day, self.format_fails = self._today(), Counter()

    def paused(self) -> bool:
        with self._lock:
            return self._clock() < self.paused_until

    def stopped_kinds(self) -> frozenset:
        with self._lock:
            self._roll_day()
            return frozenset(k for k, n in self.format_fails.items() if n >= FORMAT_STOP_FAILS)

    def ocr_failed(self, kind: str) -> None:
        with self._lock:
            self._roll_day()
            self.consecutive += 1
            if kind:
                self.format_fails[kind] += 1
            if self.consecutive >= BREAKER_FAILS:
                self.paused_until = self._clock() + BREAKER_PAUSE_S
                self.consecutive = 0

    def ocr_ok(self) -> None:
        with self._lock:
            self.consecutive = 0


class Worker:
    def __init__(self, app: Flask):
        self.app = app
        self.id = f'{socket.gethostname()}:{os.getpid()}'
        self.key = f'doc_store.worker.{socket.gethostname()}'
        self.stop = threading.Event()
        self.guards = Guards()
        self.started = time.monotonic()
        self.processed = 0
        self.outcomes: Counter = Counter()
        self._lock = threading.Lock()
        self.exit_reason = ''
        self.last_prefill: dict | None = None
        self.from_summariser = 0
        # enrichment
        self._enrich_lock = threading.Lock()
        self.enrich_fails = 0
        self.enrich_paused_until = 0.0
        self.enriched: Counter = Counter()
        self.enrich_state = 'off'
        self._enrich_cfg = None
        self._enrich_cfg_at = -1e9

    # ── one document ──
    def step(self) -> bool:
        """Claim and read one document. False when there was nothing to do."""
        if self.guards.paused():
            return False
        item = repo.claim(self.id, svc.LEASE_S, svc.MAX_ATTEMPTS, prefill_ok=svc.in_prefill_hours())
        if item is None:
            return False
        item_id = item.id
        try:
            out = svc.process(item, self.guards.stopped_kinds())
        except Exception as exc:   # noqa: BLE001 - one bad document must not stop the worker
            self.app.logger.warning('doc_store worker: item %s raised %s', item_id, type(exc).__name__)
            from app.extensions import db
            db.session.rollback()
            svc.end_run()            # a broken BP connection is never reused; the next run reconnects
            out = svc.Outcome('retry', error=f'error: {type(exc).__name__}')
        if out.status == 'retry':
            if out.ocr:
                self.guards.ocr_failed(out.kind)
            repo.retry_later(item_id, out.error, svc.BACKOFF_S, svc.MAX_ATTEMPTS)
        else:
            if out.ocr:
                self.guards.ocr_ok()
            repo.finish(item_id, out.status, out.error or None)
        with self._lock:
            self.processed += 1
            self.outcomes[out.doc_status or out.status] += 1
            if out.source:
                self.from_summariser += 1
        return True

    # ── enrichment: one document ──
    def _enrich_config(self):
        from app.services import doc_store_enrich_service as enr
        if time.monotonic() - self._enrich_cfg_at > ENRICH_CONFIG_S:
            self._enrich_cfg, self._enrich_cfg_at = enr.load_config(), time.monotonic()
        return self._enrich_cfg

    def _redo_waiting(self) -> bool:
        """A Resummarise request waiting (ADR-210): done outside the enrichment hours too, one
        document at a time, because a doctor is waiting for it."""
        from app.extensions import db
        from app.repositories import doc_store_repository as repo
        from app.services import doc_store_enrich_service as enr
        cfg = self._enrich_config()
        if not isinstance(cfg, enr.EnrichConfig):
            return False
        try:
            return repo.redo_waiting(cfg.prompt_version) > 0
        finally:
            db.session.rollback()

    def enrich_step(self, call=None) -> bool:
        """Enrich one stored document, if enrichment may run now. False when nothing was done."""
        from app.services import doc_store_enrich_service as enr
        if not enr.switched_on():
            self.enrich_state = 'off'
            return False
        only_redo = not enr.in_hours()
        if only_redo and not self._redo_waiting():
            self.enrich_state = 'outside its hours'
            return False
        if time.monotonic() < self.enrich_paused_until:
            self.enrich_state = 'paused: model unavailable'
            return False
        if not self._enrich_lock.acquire(blocking=False):
            return False                     # another thread is waiting on the model
        try:
            cfg = self._enrich_config()
            if not isinstance(cfg, enr.EnrichConfig):
                self.enrich_state = f'not running: {cfg}'
                return False
            try:
                done = enr.enrich_next(cfg, call=call, only_redo=only_redo)
            except enr.HostUnavailable:
                from app.extensions import db
                db.session.rollback()
                self.enrich_fails += 1
                if self.enrich_fails >= ENRICH_BREAKER_FAILS:
                    self.enrich_paused_until = time.monotonic() + BREAKER_PAUSE_S
                    self.enrich_fails = 0
                self.enrich_state = 'paused: model unavailable' if self.enrich_paused_until > time.monotonic() \
                    else 'model unavailable, retrying'
                return False
            self.enrich_fails = 0
            if done.status == 'none':
                self.enrich_state = 'outside its hours' if only_redo else 'up to date'
                return False
            self.enrich_state = 'running'
            with self._lock:
                self.enriched[done.status] += 1
            return True
        finally:
            self._enrich_lock.release()

    def _loop(self) -> None:
        with self.app.app_context():
            run = 0
            try:
                while not self.stop.is_set():
                    if not svc.enabled():
                        svc.end_run()
                        self.stop.wait(OFF_SLEEP_S)
                        continue
                    # Keep BP connections open across a run of documents (two logins a document
                    # otherwise); the run ends when the queue is empty, after RUN_DOCS, or on error.
                    if run == 0:
                        svc.begin_run()
                    try:
                        busy = self.step()
                    except Exception as exc:   # noqa: BLE001 - the database went away, etc.
                        self.app.logger.warning('doc_store worker loop: %s', type(exc).__name__)
                        from app.extensions import db
                        db.session.rollback()
                        busy = False
                    run = run + 1 if busy else 0
                    if not busy or run >= RUN_DOCS:
                        svc.end_run()
                        run = 0
                    if not busy:
                        # Nothing to read: enrich one document (the BP connections are closed first).
                        try:
                            busy = self.enrich_step()
                        except Exception as exc:   # noqa: BLE001 - one bad document must not stop the worker
                            self.app.logger.warning('doc_store enrichment: %s', type(exc).__name__)
                            from app.extensions import db
                            db.session.rollback()
                            busy = False
                    if not busy:
                        self.stop.wait(IDLE_SLEEP_S)
            finally:
                svc.end_run()

    # ── health ──
    def state(self) -> str:
        if not svc.enabled():
            return 'off'
        if self.guards.paused():
            return 'paused: OCR unavailable'
        return 'running'

    def heartbeat(self) -> dict:
        from app.models.system_setting import SystemSetting
        hb = {'last_seen': repo.utcnow().isoformat(timespec='seconds'), 'worker': self.id,
              'state': self.state(), 'open_files': open_files(),
              'open_files_warn': WARN_OPEN_FILES, 'processed': self.processed,
              'outcomes': dict(self.outcomes),
              'uptime_s': int(time.monotonic() - self.started), 'exit_reason': self.exit_reason,
              'last_prefill': self.last_prefill,
              'enrich_state': self.enrich_state, 'enriched': dict(self.enriched),
              'summariser_state': summariser_source.state(), 'from_summariser': self.from_summariser}
        SystemSetting.set(self.key, hb, 'Document store worker heartbeat (ADR-193)')
        return hb

    def restart_due(self) -> str:
        if time.monotonic() - self.started > RESTART_AFTER_S:
            return 'planned restart: 24 hours'
        if self.processed >= RESTART_AFTER_DOCS:
            return f'planned restart: {RESTART_AFTER_DOCS} documents'
        n = open_files()
        if n > RESTART_OPEN_FILES:
            return f'planned restart: {n} open files'
        return ''

    def run(self, threads: int | None = None) -> str:
        """Run until stopped (SIGTERM / SIGINT) or a planned restart is due. Returns why it ended."""
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, lambda *_: self.stop.set())
            except ValueError:          # not in the main thread (tests)
                pass
        n = threads or self.app.config.get('DOCUMENT_OCR_MAX_PARALLEL', 1)
        pool = [threading.Thread(target=self._loop, name=f'doc-store-{i}', daemon=True) for i in range(n)]
        for t in pool:
            t.start()
        with self.app.app_context():
            self.app.logger.info('doc_store worker %s started, %d thread(s)', self.id, n)
            try:   # scans read before every page row was read (ADR-207); quick, safe to repeat
                requeued = svc.requeue_partial_scans()
                if requeued:
                    self.app.logger.info('doc_store worker: %d scan(s) queued again for their other pages',
                                         requeued)
            except Exception as exc:   # noqa: BLE001 - BP unreachable etc.: try at the next start
                self.app.logger.warning('doc_store worker: page catch-up skipped (%s)', type(exc).__name__)
                from app.extensions import db
                db.session.rollback()
            last_hb = 0.0
            while not self.stop.is_set():
                if time.monotonic() - last_hb >= HEARTBEAT_S:
                    try:
                        repo.fail_expired_leases(svc.MAX_ATTEMPTS)
                        if svc.prefill_due():
                            self.last_prefill = svc.run_prefill()
                        self.heartbeat()
                    except Exception as exc:   # noqa: BLE001
                        self.app.logger.warning('doc_store heartbeat: %s', type(exc).__name__)
                        from app.extensions import db
                        db.session.rollback()
                    last_hb = time.monotonic()
                reason = self.restart_due()
                if reason:
                    self.exit_reason = reason
                    self.stop.set()
                    break
                self.stop.wait(1)
            for t in pool:
                t.join(timeout=max(svc.OCR_TIMEOUT_S, 2 * 180) + 30)   # an enrichment call may be under way
            self.exit_reason = self.exit_reason or 'stopped'
            try:
                self.heartbeat()
            except Exception:   # noqa: BLE001
                pass
            self.app.logger.info('doc_store worker %s ended: %s (%d documents)',
                                 self.id, self.exit_reason, self.processed)
        return self.exit_reason
