"""Explicit-start, bounded-concurrency worker runtime for App Factory tasks.

Importing this module never starts threads, opens a database connection, or
executes task payloads. Only registered handlers can run; payloads are data.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import sessionmaker

from app_factory.task_engine import (
    TaskLease,
    claim_next_task,
    finish_task,
    heartbeat_task,
    task_cancellation_requested,
)

logger = logging.getLogger(__name__)

TaskHandler = Callable[[dict[str, Any], "TaskContext"], dict[str, Any] | None]


class TaskCancelled(Exception):
    """Raised by a handler when it cooperatively observes cancellation."""


class TaskTimedOut(TaskCancelled):
    """Raised when the configured cooperative handler deadline is exceeded."""


class NonRetryableTaskError(Exception):
    """Explicitly classify a handler failure as terminal and quarantine it."""


@dataclass(frozen=True)
class WorkerRuntimeConfig:
    enabled: bool = False
    worker_name: str = "app-factory-worker"
    poll_interval_seconds: float = 1.0
    lease_seconds: int = 60
    heartbeat_interval_seconds: float = 15.0
    max_concurrency: int = 1
    shutdown_timeout_seconds: float = 30.0
    handler_timeout_seconds: float = 900.0

    def __post_init__(self) -> None:
        if not self.worker_name or len(self.worker_name) > 140:
            raise ValueError("worker_name must contain 1..140 characters")
        if self.poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be > 0")
        if not 5 <= self.lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        if not 0 < self.heartbeat_interval_seconds < self.lease_seconds / 2:
            raise ValueError("heartbeat_interval_seconds must be > 0 and less than half the lease")
        if not 1 <= self.max_concurrency <= 32:
            raise ValueError("max_concurrency must be between 1 and 32")
        if self.shutdown_timeout_seconds <= 0:
            raise ValueError("shutdown_timeout_seconds must be > 0")
        if self.handler_timeout_seconds <= 0:
            raise ValueError("handler_timeout_seconds must be > 0")


@dataclass
class TaskContext:
    task_id: str
    worker_id: str
    lease_generation: int
    _cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    _lease_lost_event: threading.Event = field(default_factory=threading.Event, repr=False)
    _timeout_event: threading.Event = field(default_factory=threading.Event, repr=False)
    _deadline_monotonic: float | None = field(default=None, repr=False)
    _heartbeat_count: int = field(default=0, init=False, repr=False)

    @property
    def heartbeat_count(self) -> int:
        """Number of successful lease renewals observed by this handler."""
        return self._heartbeat_count

    @property
    def cancellation_requested(self) -> bool:
        return self._cancel_event.is_set()

    @property
    def lease_lost(self) -> bool:
        return self._lease_lost_event.is_set()

    def wait_for_cancellation(self, timeout: float | None = None) -> bool:
        """Wait for cooperative cancellation; returns True when requested."""
        return self._cancel_event.wait(timeout)

    def raise_if_cancelled(self) -> None:
        if (self._deadline_monotonic is not None and time.monotonic() >= self._deadline_monotonic):
            self._timeout_event.set()
            self._cancel_event.set()
        if self._timeout_event.is_set():
            raise TaskTimedOut("task exceeded its configured execution deadline")
        if self.lease_lost:
            raise TaskCancelled("worker lease was lost; task result cannot be committed")
        if self.cancellation_requested:
            raise TaskCancelled("task execution was cancelled by worker shutdown")


class WorkerRuntime:
    """A manually started pool of polling workers backed by the durable Task Engine.

    Handlers must be idempotent with respect to external side effects because
    task delivery is at-least-once. Each worker uses a separate DB session for
    claim, heartbeat, and completion. No arbitrary code or shell command is
    loaded from a task payload.
    """

    def __init__(
        self,
        session_factory: sessionmaker,
        handlers: Mapping[str, TaskHandler],
        config: WorkerRuntimeConfig | None = None,
        *,
        worker_credentials: Mapping[str, str] | None = None,
    ) -> None:
        if not handlers:
            raise ValueError("at least one explicitly registered task handler is required")
        normalized: dict[str, TaskHandler] = {}
        for task_type, handler in handlers.items():
            if not isinstance(task_type, str) or not 1 <= len(task_type) <= 100:
                raise ValueError("handler task types must contain 1..100 characters")
            if not callable(handler):
                raise TypeError(f"handler for {task_type!r} must be callable")
            normalized[task_type] = handler

        self._session_factory = session_factory
        self._handlers = normalized
        self._worker_credentials = dict(worker_credentials or {})
        self._worker_credential_hashes = {
            worker_id: hashlib.sha256(secret.encode("utf-8")).hexdigest()
            for worker_id, secret in self._worker_credentials.items()
            if isinstance(worker_id, str) and worker_id and isinstance(secret, str) and len(secret) >= 16
        }
        self.config = config or WorkerRuntimeConfig()
        if len(self._worker_credential_hashes) != len(worker_credentials or {}):
            raise ValueError("each worker credential must have a non-empty ID and at least 16 characters")
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._threads: list[threading.Thread] = []
        self._active: dict[str, TaskContext] = {}
        self._task_type_cursor = 0

    @property
    def is_running(self) -> bool:
        with self._lock:
            return any(thread.is_alive() for thread in self._threads)

    @property
    def active_task_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._active)

    def start(self) -> None:
        """Start polling threads only after explicit configuration opt-in."""
        if not self.config.enabled:
            raise RuntimeError("worker runtime is disabled by default; set enabled=True explicitly")
        expected_ids = {f"{self.config.worker_name}-{i + 1}" for i in range(self.config.max_concurrency)}
        if not expected_ids.issubset(self._worker_credential_hashes):
            raise RuntimeError("authenticated credentials are required for every worker identity")
        with self._lock:
            if any(thread.is_alive() for thread in self._threads):
                raise RuntimeError("worker runtime is already running")
            self._stop_event.clear()
            self._threads = []
            for index in range(self.config.max_concurrency):
                worker_id = f"{self.config.worker_name}-{index + 1}"
                thread = threading.Thread(
                    target=self._worker_loop,
                    args=(worker_id,),
                    name=worker_id,
                    daemon=False,
                )
                self._threads.append(thread)
                thread.start()

    def stop(self, *, graceful: bool = True, timeout: float | None = None) -> bool:
        """Stop claiming work and drain in-flight tasks, or request cancellation.

        A graceful stop lets current handlers finish while heartbeats continue.
        If the drain timeout expires, cancellation is requested cooperatively.
        Python threads are never force-killed. False means a handler is still
        running and the caller must not assume shutdown completed.
        """
        wait_seconds = timeout if timeout is not None else self.config.shutdown_timeout_seconds
        if wait_seconds <= 0:
            raise ValueError("timeout must be > 0")

        with self._lock:
            threads = tuple(self._threads)
            if not threads:
                return True
            self._stop_event.set()
            if not graceful:
                for context in self._active.values():
                    context._cancel_event.set()

        deadline = time.monotonic() + wait_seconds
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))

        alive = [thread for thread in threads if thread.is_alive()]
        if alive and graceful:
            with self._lock:
                for context in self._active.values():
                    context._cancel_event.set()
            cancel_deadline = time.monotonic() + wait_seconds
            for thread in alive:
                thread.join(max(0.0, cancel_deadline - time.monotonic()))

        return not any(thread.is_alive() for thread in threads)

    def run_once(self, worker_id: str | None = None, *, credential: str | None = None) -> bool:
        """Claim and execute at most one task synchronously (manual/test mode)."""
        if not self.config.enabled:
            raise RuntimeError("worker runtime is disabled by default; set enabled=True explicitly")
        if self.is_running:
            raise RuntimeError("run_once cannot be mixed with a started worker pool")
        resolved_id = worker_id or f"{self.config.worker_name}-manual"
        supplied = credential if credential is not None else self._worker_credential_for(resolved_id)
        self._authenticate_worker(resolved_id, supplied)
        return self._run_once(resolved_id)

    def _worker_credential_for(self, worker_id: str) -> str:
        # Secrets are injected by the host process and are never persisted or logged.
        credential = getattr(self, "_worker_credentials", {}).get(worker_id)
        if credential is None:
            raise RuntimeError("worker credential is not configured")
        return credential

    def _authenticate_worker(self, worker_id: str, credential: str) -> None:
        expected = self._worker_credential_hashes.get(worker_id)
        supplied = hashlib.sha256(credential.encode("utf-8")).hexdigest() if isinstance(credential, str) else ""
        if expected is None or not hmac.compare_digest(expected, supplied):
            raise PermissionError("worker authentication failed")

    def _worker_loop(self, worker_id: str) -> None:
        self._authenticate_worker(worker_id, self._worker_credential_for(worker_id))
        logger.info("worker started worker_id=%s", worker_id)
        try:
            while not self._stop_event.is_set():
                try:
                    claimed = self._run_once(worker_id, respect_stop=True)
                except Exception as exc:
                    logger.error("worker iteration failed worker_id=%s error_type=%s",
                                 worker_id, type(exc).__name__)
                    claimed = False
                if not claimed:
                    self._stop_event.wait(self.config.poll_interval_seconds)
        finally:
            logger.info("worker stopped worker_id=%s", worker_id)

    def _run_once(self, worker_id: str, *, respect_stop: bool = False) -> bool:
        lease: TaskLease | None = None
        handler: TaskHandler | None = None

        # A stop request must prevent a new claim, including a stop racing this loop.
        if respect_stop and self._stop_event.is_set():
            return False

        # Rotate the first task type on every poll so a busy queue cannot
        # indefinitely starve other registered task types.
        with self._lock:
            task_types = tuple(self._handlers)
            offset = self._task_type_cursor % len(task_types)
            self._task_type_cursor = (offset + 1) % len(task_types)
        ordered_types = task_types[offset:] + task_types[:offset]

        # Only task types with explicitly registered handlers are claimable.
        for task_type in ordered_types:
            if respect_stop and self._stop_event.is_set():
                return False
            candidate = self._handlers[task_type]
            with self._session_factory.begin() as db:
                lease = claim_next_task(
                    db,
                    worker_id,
                    lease_seconds=self.config.lease_seconds,
                    task_type=task_type,
                )
            if lease is not None:
                handler = candidate
                break

        if lease is None or handler is None:
            return False

        context = TaskContext(
            task_id=lease.task_id,
            worker_id=worker_id,
            lease_generation=lease.lease_generation,
            _deadline_monotonic=time.monotonic() + self.config.handler_timeout_seconds,
        )
        with self._lock:
            self._active[lease.task_id] = context

        heartbeat_stop = threading.Event()
        heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            args=(lease, context, heartbeat_stop),
            name=f"heartbeat-{lease.task_id}",
            daemon=True,
        )
        heartbeat_thread.start()

        result: dict[str, Any] | None = None
        failure: BaseException | None = None
        try:
            result = handler(lease.payload, context)
            context.raise_if_cancelled()
            if result is None:
                result = {}
            if not isinstance(result, dict):
                raise TypeError("task handlers must return a dict or None")
        except BaseException as exc:
            failure = exc
            if not isinstance(exc, TaskCancelled):
                logger.error("task handler failed task_id=%s worker_id=%s error_type=%s",
                             lease.task_id, worker_id, type(exc).__name__)
        finally:
            # Stop and join heartbeat before finalization to avoid racing a
            # heartbeat UPDATE against completion/failure of the same lease.
            heartbeat_stop.set()
            heartbeat_thread.join(timeout=self.config.heartbeat_interval_seconds + 1.0)
            if heartbeat_thread.is_alive():
                context._lease_lost_event.set()
                context._cancel_event.set()
            with self._lock:
                self._active.pop(lease.task_id, None)

        # Process-control exceptions must never be swallowed as task failures.
        # Let the worker thread/process terminate; lease recovery will reconcile
        # the still-running task after its lease expires.
        if isinstance(failure, (KeyboardInterrupt, SystemExit, GeneratorExit)):
            raise failure

        if context.lease_lost:
            logger.warning("task result discarded after lease loss task_id=%s", lease.task_id)
        elif isinstance(failure, TaskTimedOut):
            self._record_failure(lease, context, "TaskTimedOut: configured execution deadline exceeded",
                                 immediate=False, retryable=True, failure_code="TASK_TIMEOUT")
        elif isinstance(failure, TaskCancelled):
            self._record_failure(lease, context, "TaskCancelled: cooperative cancellation requested",
                                 immediate=True, retryable=True, failure_code="TASK_CANCELLED")
        elif failure is not None:
            # Exception messages may contain credentials or request data.
            message = f"{type(failure).__name__}: handler raised an exception"
            retryable = isinstance(failure, Exception) and not isinstance(failure, NonRetryableTaskError)
            code = "HANDLER_NON_RETRYABLE" if not retryable else "HANDLER_EXCEPTION"
            self._record_failure(lease, context, message, immediate=False,
                                 retryable=retryable, failure_code=code)
        else:
            try:
                with self._session_factory.begin() as db:
                    finish_task(
                        db,
                        lease.task_id,
                        worker_id=lease.worker_id,
                        lease_token=lease.lease_token,
                        lease_generation=lease.lease_generation,
                        result=result or {},
                    )
            except Exception as exc:
                # A lost/fenced lease must never be reported as successful.
                logger.error("task completion was not committed task_id=%s error_type=%s",
                             lease.task_id, type(exc).__name__)

        return True

    def _heartbeat_loop(
        self,
        lease: TaskLease,
        context: TaskContext,
        stop_event: threading.Event,
    ) -> None:
        while not stop_event.wait(self.config.heartbeat_interval_seconds):
            if context._deadline_monotonic is not None and time.monotonic() >= context._deadline_monotonic:
                context._timeout_event.set()
                context._cancel_event.set()
                logger.warning("task handler deadline exceeded task_id=%s", lease.task_id)
                return
            try:
                with self._session_factory.begin() as db:
                    renewed = heartbeat_task(
                        db,
                        lease.task_id,
                        lease.worker_id,
                        lease.lease_token,
                        lease.lease_generation,
                        lease_seconds=self.config.lease_seconds,
                    )
            except Exception as exc:
                logger.error("heartbeat failed; abandoning task result task_id=%s error_type=%s",
                             lease.task_id, type(exc).__name__)
                context._lease_lost_event.set()
                context._cancel_event.set()
                return
            if not renewed:
                logger.warning("lease rejected; fencing worker task_id=%s", lease.task_id)
                context._lease_lost_event.set()
                context._cancel_event.set()
                return
            context._heartbeat_count += 1
            try:
                with self._session_factory() as db:
                    cancelled = task_cancellation_requested(db, lease.task_id)
            except Exception as exc:
                logger.error("cancellation check failed; abandoning task result task_id=%s error_type=%s",
                             lease.task_id, type(exc).__name__)
                context._lease_lost_event.set()
                context._cancel_event.set()
                return
            if cancelled:
                context._cancel_event.set()
                return

    def _record_failure(
        self,
        lease: TaskLease,
        context: TaskContext,
        message: str,
        *,
        immediate: bool,
        retryable: bool = True,
        failure_code: str = "HANDLER_EXCEPTION",
    ) -> None:
        if context.lease_lost:
            return
        try:
            with self._session_factory.begin() as db:
                finish_task(
                    db,
                    lease.task_id,
                    worker_id=lease.worker_id,
                    lease_token=lease.lease_token,
                    lease_generation=lease.lease_generation,
                    error=message[:4000],
                    retry_delay_seconds=0.0 if immediate else None,
                    retryable=retryable,
                    failure_code=failure_code,
                )
        except Exception as exc:
            logger.error("task failure state not committed task_id=%s error_type=%s",
                         lease.task_id, type(exc).__name__)
