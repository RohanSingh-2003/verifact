from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import json
import logging
import os
from typing import Any
from uuid import uuid4

from sqlalchemy import exists, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.database.models import EvaluationRun, utcnow
from app.evaluation.dataset_loader import load_dataset
from app.llm.base import LLMQuotaExhaustedError

logger = logging.getLogger("verifact.evaluation.coordinator")


def _as_utc(dt: datetime | None) -> datetime | None:
    """Ensure datetime is UTC-aware for safe comparison across SQLite dialects."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def is_pid_alive(pid: int) -> bool:
    """Check whether a process with the given PID is currently alive on the local operating system."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED
        try:
            exit_code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (ProcessLookupError, OSError):
        return False


def extract_pid_from_worker_id(worker_id: str | None) -> int | None:
    """Extract integer PID from worker_id format 'coord-<pid>-<token>'."""
    if not worker_id or not worker_id.startswith("coord-"):
        return None
    parts = worker_id.split("-")
    if len(parts) >= 2 and parts[1].isdigit():
        return int(parts[1])
    return None


class EvaluationCoordinatorError(Exception):
    """Base exception for evaluation coordinator errors."""


class InvalidStateTransitionError(EvaluationCoordinatorError):
    """Raised when an invalid evaluation status transition is attempted."""


class EvaluationConcurrencyError(EvaluationCoordinatorError):
    """Raised when an evaluation is already owned by another active worker."""


VALID_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"running", "failed"},
    "running": {"paused", "quota_exhausted", "failed", "completed"},
    "paused": {"running"},
    "quota_exhausted": {"running"},
    "failed": set(),
    "completed": set(),
}


class EvaluationCoordinator:
    """Centralized coordinator managing worker ownership, concurrency, and lifecycle transitions."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        lease_timeout_seconds: float = 300.0,
        heartbeat_interval_seconds: float = 30.0,
        coordinator_id: str | None = None,
    ) -> None:
        self._coordinator_id = coordinator_id or f"coord-{os.getpid()}-{uuid4().hex[:8]}"
        self._session_factory = session_factory
        self._lease_timeout_seconds = lease_timeout_seconds
        self._heartbeat_interval_seconds = heartbeat_interval_seconds
        self._active_tasks: dict[str, asyncio.Task[Any]] = {}
        self._pause_events: dict[str, asyncio.Event] = {}
        self._run_locks: dict[str, asyncio.Lock] = {}

    @property
    def coordinator_id(self) -> str:
        return self._coordinator_id

    def get_run_lock(self, run_id: str) -> asyncio.Lock:
        if run_id not in self._run_locks:
            self._run_locks[run_id] = asyncio.Lock()
        return self._run_locks[run_id]

    @staticmethod
    def validate_transition(current_status: str, target_status: str) -> None:
        """Validate whether a state machine transition is legally permitted."""
        allowed = VALID_TRANSITIONS.get(current_status, set())
        if target_status not in allowed:
            raise InvalidStateTransitionError(
                f"Invalid evaluation status transition from '{current_status}' to '{target_status}'. "
                f"Permitted transitions from '{current_status}': {sorted(allowed) if allowed else 'none'}."
            )

    def transition_state(
        self,
        db: Session,
        run_id: str,
        target_status: str,
        error_message: str | None = None,
    ) -> EvaluationRun:
        """Validate and apply a state transition in the database."""
        run = db.query(EvaluationRun).filter(EvaluationRun.id == run_id).first()
        if not run:
            raise EvaluationCoordinatorError(f"Evaluation '{run_id}' not found.")
        self.validate_transition(run.status, target_status)
        run.status = target_status
        if error_message is not None:
            run.error_message = error_message
        if target_status in ("completed", "failed"):
            run.completed_at = utcnow()
        db.commit()
        return run

    def claim_evaluation(self, db: Session, run_id: str) -> EvaluationRun:
        """Atomically claim worker ownership in the database for an evaluation.

        Guarantees that duplicate workers cannot concurrently execute the same evaluation.
        """
        stale_cutoff = utcnow() - timedelta(seconds=self._lease_timeout_seconds)

        # Check whether previous owner PID is verified dead on local host
        owner_dead_on_host = False
        run_record = db.query(EvaluationRun).filter(EvaluationRun.id == run_id).first()
        if run_record and run_record.worker_id and run_record.worker_id != self._coordinator_id:
            pid = extract_pid_from_worker_id(run_record.worker_id)
            if pid is not None and not is_pid_alive(pid):
                owner_dead_on_host = True

        stale_condition = (EvaluationRun.worker_lease_at < stale_cutoff) | owner_dead_on_host

        stmt = (
            update(EvaluationRun)
            .where(
                EvaluationRun.id == run_id,
                or_(
                    EvaluationRun.status.in_(["pending", "paused", "quota_exhausted"]),
                    (EvaluationRun.status == "running") & stale_condition,
                ),
                or_(
                    EvaluationRun.worker_id.is_(None),
                    EvaluationRun.worker_id == self._coordinator_id,
                    stale_condition,
                ),
                ~exists(
                    select(EvaluationRun.id).where(
                        EvaluationRun.status == "running",
                        EvaluationRun.id != run_id,
                    )
                ),
            )
            .values(
                worker_id=self._coordinator_id,
                worker_lease_at=utcnow(),
                status="running",
                error_message=None,
            )
            .execution_options(synchronize_session=False)
        )
        res = db.execute(stmt)
        db.commit()
        db.expire_all()

        if res.rowcount == 0:
            run = db.query(EvaluationRun).filter(EvaluationRun.id == run_id).first()
            if not run:
                raise EvaluationCoordinatorError(f"Evaluation '{run_id}' not found.")
            other_active = (
                db.query(EvaluationRun)
                .filter(EvaluationRun.status == "running", EvaluationRun.id != run_id)
                .first()
            )
            if other_active is not None:
                raise EvaluationConcurrencyError(
                    f"Another evaluation ('{other_active.id}') is currently running. "
                    "Pause or wait for it to finish before starting or resuming another."
                )
            run_lease = _as_utc(run.worker_lease_at)
            if (
                run.status == "running"
                and run.worker_id != self._coordinator_id
                and not owner_dead_on_host
                and run_lease is not None
                and run_lease >= stale_cutoff
            ):
                raise EvaluationConcurrencyError(
                    f"Evaluation '{run_id}' is already owned by active worker '{run.worker_id}' "
                    f"(lease active until {run.worker_lease_at})."
                )
            if run.status == "running" and run.worker_id == self._coordinator_id:
                raise EvaluationConcurrencyError(
                    f"Evaluation '{run_id}' is already running under this coordinator instance."
                )
            self.validate_transition(run.status, "running")
            raise EvaluationConcurrencyError(
                f"Could not claim worker ownership for evaluation '{run_id}' (status='{run.status}', worker='{run.worker_id}')."
            )

        claimed_run = db.query(EvaluationRun).filter(EvaluationRun.id == run_id).one()
        logger.info(
            "Worker '%s' claimed ownership of evaluation '%s' (status='running')",
            self._coordinator_id,
            run_id,
        )
        return claimed_run

    def release_evaluation(self, db: Session, run_id: str) -> None:
        """Release worker ownership of an evaluation in the database."""
        stmt = (
            update(EvaluationRun)
            .where(
                EvaluationRun.id == run_id,
                EvaluationRun.worker_id == self._coordinator_id,
            )
            .values(
                worker_id=None,
                worker_lease_at=None,
            )
            .execution_options(synchronize_session=False)
        )
        db.execute(stmt)
        db.commit()
        db.expire_all()
        logger.info(
            "Worker '%s' released ownership of evaluation '%s'",
            self._coordinator_id,
            run_id,
        )

    def heartbeat(self, db: Session, run_id: str) -> bool:
        """Renew worker lease timestamp in the database.

        Returns True if lease was successfully renewed.
        Returns False if worker ownership was transferred or lost.
        """
        stmt = (
            update(EvaluationRun)
            .where(
                EvaluationRun.id == run_id,
                EvaluationRun.worker_id == self._coordinator_id,
                EvaluationRun.status == "running",
            )
            .values(
                worker_lease_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        res = db.execute(stmt)
        db.commit()
        db.expire_all()
        if res.rowcount == 0:
            logger.warning(
                "Heartbeat rejected: worker '%s' is no longer the active owner of evaluation '%s'.",
                self._coordinator_id,
                run_id,
            )
            return False
        return True

    async def _run_heartbeat_loop(
        self,
        run_id: str,
        stop_event: asyncio.Event,
        session_factory: sessionmaker[Session],
    ) -> None:
        """Independently renew worker lease in the database periodically until stop_event is set."""
        interval = self._heartbeat_interval_seconds
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
                break
            except TimeoutError:
                pass

            if stop_event.is_set():
                break

            try:
                with session_factory() as hb_db:
                    renewed = self.heartbeat(hb_db, run_id)
                    if not renewed:
                        logger.error(
                            "Worker '%s' lost lease ownership of evaluation '%s'. Halting worker task.",
                            self._coordinator_id,
                            run_id,
                        )
                        if run_id in self._pause_events:
                            self._pause_events[run_id].set()
                        break
            except (SQLAlchemyError, RuntimeError) as hb_err:
                logger.warning("Heartbeat database error for evaluation '%s': %s", run_id, hb_err)

    def request_pause(self, db: Session, run_id: str) -> EvaluationRun:
        """Signal an active evaluation to pause gracefully at the next question boundary."""
        run = db.query(EvaluationRun).filter(EvaluationRun.id == run_id).first()
        if not run:
            raise EvaluationCoordinatorError(f"Evaluation '{run_id}' not found.")

        if run.status != "running":
            raise InvalidStateTransitionError(
                f"Cannot pause evaluation '{run_id}' with status '{run.status}'. "
                f"Only 'running' evaluations can be paused."
            )

        if run_id in self._pause_events:
            self._pause_events[run_id].set()
            logger.info("Pause signal set for in-memory active task on evaluation '%s'", run_id)
        else:
            # If worker is not running in this process (e.g. stale or detached), pause directly in DB
            run.status = "paused"
            run.worker_id = None
            run.worker_lease_at = None
            db.commit()
            logger.info("Evaluation '%s' paused directly in database (no active in-memory task)", run_id)

        return run

    def is_pause_requested(self, run_id: str) -> bool:
        """Return True if an in-memory pause signal is pending for run_id."""
        event = self._pause_events.get(run_id)
        return bool(event and event.is_set())

    async def shutdown(self, timeout_seconds: float = 10.0) -> None:
        """Gracefully cancel and await all active background evaluation tasks."""
        active = [task for task in self._active_tasks.values() if not task.done()]
        if not active:
            return
        logger.info("Shutting down EvaluationCoordinator: cancelling %d active evaluation task(s)", len(active))
        for task in active:
            task.cancel()
        try:
            await asyncio.wait_for(asyncio.gather(*active, return_exceptions=True), timeout=timeout_seconds)
        except TimeoutError:
            logger.warning("Timed out waiting %.1fs for %d evaluation task(s) to shut down", timeout_seconds, len(active))

    def recover_interrupted_evaluations(
        self,
        db: Session,
        lease_timeout_seconds: float | None = None,
        force_orphaned: bool = False,
    ) -> list[str]:
        """Recover evaluations left in 'running' status after a backend restart or worker crash.

        Preserves committed question results, sets status to 'paused', and clears stale leases.
        """
        effective_timeout = (
            lease_timeout_seconds
            if lease_timeout_seconds is not None
            else self._lease_timeout_seconds
        )
        stale_cutoff = utcnow() - timedelta(seconds=effective_timeout)
        running_runs = db.query(EvaluationRun).filter(EvaluationRun.status == "running").all()
        recovered_ids: list[str] = []

        for run in running_runs:
            # 1. Skip if active in the current coordinator process
            if (
                run.id in self._active_tasks
                and not self._active_tasks[run.id].done()
                and run.worker_id == self._coordinator_id
            ):
                continue

            # 2. Check if owned by a demonstrably alive foreign worker
            if (
                not force_orphaned
                and lease_timeout_seconds is None
                and run.worker_id is not None
                and run.worker_id != self._coordinator_id
            ):
                owner_pid = extract_pid_from_worker_id(run.worker_id)
                run_lease = _as_utc(run.worker_lease_at)
                is_fresh_lease = run_lease is not None and run_lease >= stale_cutoff

                # If the owner PID is alive on this host and its lease is still fresh, protect it
                if owner_pid is not None and is_pid_alive(owner_pid) and is_fresh_lease:
                    continue

                # If PID is not parseable but lease is fresh and not timed out, protect it
                if owner_pid is None and is_fresh_lease:
                    continue

            # 3. Atomically recover run to paused state (verifying expected status and owner)
            stmt = (
                update(EvaluationRun)
                .where(
                    EvaluationRun.id == run.id,
                    EvaluationRun.status == "running",
                    or_(
                        EvaluationRun.worker_id == run.worker_id,
                        EvaluationRun.worker_id.is_(None),
                    ),
                )
                .values(
                    status="paused",
                    error_message=(
                        f"Evaluation interrupted by backend process restart. "
                        f"Preserved {run.completed_examples} completed questions. Ready to resume."
                    ),
                    worker_id=None,
                    worker_lease_at=None,
                )
                .execution_options(synchronize_session=False)
            )
            res = db.execute(stmt)
            db.commit()
            db.expire_all()
            if res.rowcount > 0:
                recovered_ids.append(run.id)
                logger.warning(
                    "Recovered interrupted evaluation '%s' on startup: set status='paused', completed=%d",
                    run.id,
                    run.completed_examples,
                )

        return recovered_ids

    async def run_in_background(
        self,
        *,
        run_id: str,
        eval_coro_fn: Callable[[Session, Callable[[], bool]], Any],
    ) -> asyncio.Task[Any]:
        """Launch background worker task with guaranteed ownership release."""
        if not self._session_factory:
            from app.database.db import SessionLocal
            session_factory = SessionLocal
        else:
            session_factory = self._session_factory

        pause_event = asyncio.Event()
        self._pause_events[run_id] = pause_event
        hb_stop_event = asyncio.Event()

        async def _worker() -> None:
            hb_task = asyncio.create_task(self._run_heartbeat_loop(run_id, hb_stop_event, session_factory))
            with session_factory() as worker_db:
                try:
                    await eval_coro_fn(worker_db, lambda: pause_event.is_set())
                except asyncio.CancelledError:
                    logger.warning("Evaluation '%s' background task received cancellation", run_id)
                    raise
                except LLMQuotaExhaustedError as quota_err:
                    logger.warning("Evaluation '%s' paused due to quota exhaustion: %s", run_id, quota_err)
                except Exception:
                    logger.exception("Evaluation '%s' background task failed", run_id)
                finally:
                    hb_stop_event.set()
                    hb_task.cancel()
                    try:
                        await hb_task
                    except asyncio.CancelledError:
                        pass
                    except (SQLAlchemyError, RuntimeError) as hb_err:
                        logger.debug("Heartbeat task cleanup notice: %s", hb_err)

                    try:
                        self.release_evaluation(worker_db, run_id)
                    except (SQLAlchemyError, RuntimeError) as release_exc:
                        logger.error("Failed to release evaluation '%s' ownership: %s", run_id, release_exc)
                    finally:
                        self._active_tasks.pop(run_id, None)
                        self._pause_events.pop(run_id, None)

        task = asyncio.create_task(_worker())
        self._active_tasks[run_id] = task
        return task

    async def _execute_with_heartbeat(
        self,
        *,
        run_id: str,
        eval_coro_fn: Callable[[Session, Callable[[], bool]], Any],
        db: Session,
        background: bool,
    ) -> EvaluationRun | asyncio.Task[Any]:
        """Execute evaluation coroutine in background or foreground with guaranteed heartbeat lifecycle."""
        if background:
            return await self.run_in_background(run_id=run_id, eval_coro_fn=eval_coro_fn)

        session_factory = self._session_factory
        if not session_factory:
            from app.database.db import SessionLocal
            session_factory = SessionLocal

        hb_stop_event = asyncio.Event()
        hb_task = asyncio.create_task(self._run_heartbeat_loop(run_id, hb_stop_event, session_factory))
        run_result: EvaluationRun | None = None
        try:
            run_result = await eval_coro_fn(db, lambda: False)
            return run_result
        finally:
            hb_stop_event.set()
            hb_task.cancel()
            try:
                await hb_task
            except asyncio.CancelledError:
                pass
            except (SQLAlchemyError, RuntimeError) as hb_err:
                logger.debug("Heartbeat task cleanup notice: %s", hb_err)
            try:
                self.release_evaluation(db, run_id)
                if run_result is not None:
                    db.refresh(run_result)
            except (SQLAlchemyError, RuntimeError) as release_exc:
                logger.error("Failed to release evaluation '%s' ownership: %s", run_id, release_exc)

    async def start_evaluation_job(
        self,
        *,
        db: Session,
        llm: Any,
        settings: Any,
        dataset: str = "hallucination_benchmark_frozen",
        split: str | None = None,
        threshold: float | None = None,
        name: str | None = None,
        max_questions: int | None = None,
        confirm_live_run: bool = False,
        generator_model: str | None = None,
        verifier_model: str | None = None,
        search_client: Any | None = None,
        evaluate_web_evidence: bool | None = None,
        evaluate_multi_model: bool | None = None,
        min_completed_verifiers: int | None = None,
        benchmark_mode: str = "legacy",
        evaluate_judge: bool | None = None,
        judge_client: Any | None = None,
        detect_fn: Any | None = None,
        background: bool = False,
        existing_run_id: str | None = None,
    ) -> tuple[EvaluationRun, EvaluationRun | asyncio.Task[Any]]:
        """Validate, create/claim, and start an evaluation, returning (run, run_or_task)."""
        from app.evaluation.evaluator import (
            EvaluationConfigError,
            estimate_evaluation_calls,
            run_evaluation,
        )
        from app.services.evaluation_service import refresh_evaluation_key_pools

        # Recover any orphaned/stale runs before checking active-evaluation conflicts
        if existing_run_id is None:
            self.recover_interrupted_evaluations(db)

        if existing_run_id:
            run = db.query(EvaluationRun).filter(EvaluationRun.id == existing_run_id).first()
            if not run:
                raise EvaluationCoordinatorError(f"Evaluation '{existing_run_id}' not found.")
            await refresh_evaluation_key_pools()
            self.claim_evaluation(db, run.id)
        else:
            if dataset.strip().lower() in {"pilot", "pilot.json"}:
                raise EvaluationConfigError(
                    "The legacy 40-question pilot dataset has been permanently removed. "
                    "Use the formal benchmark 'hallucination_benchmark_frozen'."
                )
            effective_benchmark_mode = (
                "formal" if "hallucination_benchmark" in dataset.lower() else benchmark_mode
            )
            if effective_benchmark_mode == "formal":
                if split is None or not str(split).strip():
                    effective_split: str | None = "test"
                elif str(split).strip().lower() in {"all", "combined"}:
                    raise EvaluationConfigError(
                        "Formal benchmark evaluation requires strict split isolation ('dev' or 'test'). "
                        "split='all' is disallowed to prevent test-set threshold contamination."
                    )
                elif str(split).strip().lower() not in {"dev", "test"}:
                    raise EvaluationConfigError(
                        f"Invalid split '{split}' for formal benchmark. Must be 'dev' or 'test'."
                    )
                else:
                    effective_split = str(split).strip().lower()
            else:
                effective_split = split

            bundle = load_dataset(dataset, split=effective_split)
            if not bundle.examples:
                raise EvaluationConfigError("Dataset cannot be empty.")

            chosen_threshold = settings.threshold if threshold is None else threshold
            limit = max_questions if max_questions is not None else getattr(settings, "max_questions", None)
            examples = bundle.examples[:limit]
            total = len(examples)
            synonym_count = settings.synonym_count
            antonym_count = settings.antonym_count
            generator = generator_model or getattr(settings, "generator_model", "gemma4:26b")
            verifier = verifier_model or getattr(settings, "verifier_model", "gemma4:26b")
            run_web = evaluate_web_evidence if evaluate_web_evidence is not None else (detect_fn is None)
            run_multi = evaluate_multi_model if evaluate_multi_model is not None else (detect_fn is None)
            run_judge = False if effective_benchmark_mode == "formal" else bool(evaluate_judge)

            if settings.llm_mode == "live":
                if not settings.api_key_configured:
                    raise EvaluationConfigError("Live evaluations require configured cloud LLM credentials.")
                try:
                    settings.require_model(generator)
                    settings.require_model(verifier)
                except ValueError as exc:
                    raise EvaluationConfigError(str(exc)) from exc
                estimate = estimate_evaluation_calls(
                    questions=total,
                    synonym_count=synonym_count,
                    antonym_count=antonym_count,
                    evaluate_web=run_web,
                    evaluate_multi=run_multi,
                )
                if total > settings.live_unconfirmed_max_questions and not confirm_live_run:
                    raise EvaluationConfigError(
                        f"Live evaluation of {total} questions is estimated at {estimate['total_calls']} LLM calls. "
                        "Set confirm_live_run=true to proceed, or lower max_questions."
                    )

            other_active = db.query(EvaluationRun).filter(EvaluationRun.status == "running").first()
            if other_active is not None:
                raise EvaluationConcurrencyError(
                    f"Another evaluation ('{other_active.id}') is currently running. "
                    "Pause or wait for it to finish before starting another."
                )

            await refresh_evaluation_key_pools()

            full_config = {
                "dataset": bundle.name,
                "dataset_version": bundle.version,
                "split": effective_split,
                "benchmark_mode": effective_benchmark_mode,
                "threshold": chosen_threshold,
                "max_questions": limit,
                "synonym_count": synonym_count,
                "antonym_count": antonym_count,
                "generator_model": generator,
                "verifier_model": verifier,
                "evaluate_web_evidence": run_web,
                "evaluate_multi_model": run_multi,
                "min_completed_verifiers": min_completed_verifiers,
                "evaluate_judge": run_judge,
            }
            run = EvaluationRun(
                name=name or f"{bundle.name} @ {chosen_threshold:.2f}",
                dataset_name=bundle.name,
                dataset_version=bundle.version,
                generator_model=generator,
                verifier_model=verifier,
                synonym_count=synonym_count,
                antonym_count=antonym_count,
                mutation_count=synonym_count + antonym_count,
                threshold=chosen_threshold,
                total_examples=total,
                completed_examples=0,
                status="pending",
                llm_mode=settings.llm_mode,
                config_json=json.dumps(full_config),
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            try:
                run = self.claim_evaluation(db, run.id)
            except EvaluationConcurrencyError:
                unstarted = db.get(EvaluationRun, run.id)
                if unstarted is not None and unstarted.status == "pending":
                    db.delete(unstarted)
                    db.commit()
                raise

        async def _eval_coro(worker_db: Session, pause_check: Callable[[], bool]) -> EvaluationRun:
            return await run_evaluation(
                llm=llm,
                db=worker_db,
                settings=settings,
                existing_run_id=run.id,
                dataset=dataset,
                split=split,
                threshold=threshold,
                name=name,
                max_questions=max_questions,
                confirm_live_run=confirm_live_run,
                generator_model=generator_model,
                verifier_model=verifier_model,
                search_client=search_client,
                evaluate_web_evidence=evaluate_web_evidence,
                evaluate_multi_model=evaluate_multi_model,
                min_completed_verifiers=min_completed_verifiers,
                benchmark_mode=benchmark_mode,  # type: ignore[arg-type]
                evaluate_judge=evaluate_judge,
                judge_client=judge_client,
                detect_fn=detect_fn,
                is_resume=False,
                worker_id=self._coordinator_id,
                pause_requested=pause_check,
            )

        result = await self._execute_with_heartbeat(
            run_id=run.id,
            eval_coro_fn=_eval_coro,
            db=db,
            background=background,
        )
        return run, result

    async def start_evaluation(
        self,
        *,
        db: Session,
        llm: Any,
        settings: Any,
        dataset: str = "hallucination_benchmark_frozen",
        split: str | None = None,
        threshold: float | None = None,
        name: str | None = None,
        max_questions: int | None = None,
        confirm_live_run: bool = False,
        generator_model: str | None = None,
        verifier_model: str | None = None,
        search_client: Any | None = None,
        evaluate_web_evidence: bool | None = None,
        evaluate_multi_model: bool | None = None,
        min_completed_verifiers: int | None = None,
        benchmark_mode: str = "legacy",
        evaluate_judge: bool | None = None,
        judge_client: Any | None = None,
        detect_fn: Any | None = None,
        background: bool = False,
        existing_run_id: str | None = None,
    ) -> EvaluationRun | asyncio.Task[Any]:
        """Start a genuinely new evaluation run, refreshing quota and tracking worker ownership."""
        _, result = await self.start_evaluation_job(
            db=db,
            llm=llm,
            settings=settings,
            dataset=dataset,
            split=split,
            threshold=threshold,
            name=name,
            max_questions=max_questions,
            confirm_live_run=confirm_live_run,
            generator_model=generator_model,
            verifier_model=verifier_model,
            search_client=search_client,
            evaluate_web_evidence=evaluate_web_evidence,
            evaluate_multi_model=evaluate_multi_model,
            min_completed_verifiers=min_completed_verifiers,
            benchmark_mode=benchmark_mode,
            evaluate_judge=evaluate_judge,
            judge_client=judge_client,
            detect_fn=detect_fn,
            background=background,
            existing_run_id=existing_run_id,
        )
        return result

    async def resume_evaluation_job(
        self,
        *,
        db: Session,
        run_id: str,
        llm: Any,
        settings: Any,
        search_client: Any | None = None,
        judge_client: Any | None = None,
        detect_fn: Any | None = None,
        background: bool = False,
    ) -> tuple[EvaluationRun, EvaluationRun | asyncio.Task[Any]]:
        """Resume an existing paused or quota_exhausted evaluation, returning (run, run_or_task)."""
        run = db.query(EvaluationRun).filter(EvaluationRun.id == run_id).first()
        if not run:
            raise EvaluationCoordinatorError(f"Evaluation '{run_id}' not found.")

        # Strict state machine transition validation
        self.validate_transition(run.status, "running")

        # Recover any other orphaned/stale runs before checking active-evaluation conflicts
        for other in db.query(EvaluationRun).filter(EvaluationRun.status == "running", EvaluationRun.id != run_id).all():
            if other.worker_id != self._coordinator_id:
                self.recover_interrupted_evaluations(db)
                break

        # Atomically claim worker ownership (enforcing single active evaluation)
        run = self.claim_evaluation(db, run_id)

        from app.evaluation.evaluator import run_evaluation

        async def _eval_coro(worker_db: Session, pause_check: Callable[[], bool]) -> EvaluationRun:
            return await run_evaluation(
                llm=llm,
                db=worker_db,
                settings=settings,
                existing_run_id=run_id,
                search_client=search_client,
                judge_client=judge_client,
                detect_fn=detect_fn,
                is_resume=True,
                worker_id=self._coordinator_id,
                pause_requested=pause_check,
            )

        result = await self._execute_with_heartbeat(
            run_id=run_id,
            eval_coro_fn=_eval_coro,
            db=db,
            background=background,
        )
        return run, result

    async def resume_evaluation(
        self,
        *,
        db: Session,
        run_id: str,
        llm: Any,
        settings: Any,
        search_client: Any | None = None,
        judge_client: Any | None = None,
        detect_fn: Any | None = None,
        background: bool = False,
    ) -> EvaluationRun | asyncio.Task[Any]:
        """Resume an existing paused or quota_exhausted evaluation without resetting quota."""
        _, result = await self.resume_evaluation_job(
            db=db,
            run_id=run_id,
            llm=llm,
            settings=settings,
            search_client=search_client,
            judge_client=judge_client,
            detect_fn=detect_fn,
            background=background,
        )
        return result


_COORDINATOR_SINGLETON: EvaluationCoordinator | None = None


def get_coordinator() -> EvaluationCoordinator:
    """Retrieve or initialize the global EvaluationCoordinator singleton."""
    global _COORDINATOR_SINGLETON
    if _COORDINATOR_SINGLETON is None:
        from app.database.db import SessionLocal
        _COORDINATOR_SINGLETON = EvaluationCoordinator(session_factory=SessionLocal)
    return _COORDINATOR_SINGLETON
