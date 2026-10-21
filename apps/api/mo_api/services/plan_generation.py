"""Process-wide bookkeeping for plan generation (PlanMode graph runs).

Why this exists: a task created by the notebook Agent (task_manage.create_task) used to
stay in PLANNING forever. Only the task form sent ``POST /api/tasks/{id}/plan``, which is
the one place the plan graph ran; the Agent then read ``plan not found`` and told the user
"计划还在生成中", and the plan page treated every 404 as "still generating" and polled
forever. Nothing could tell "running" from "never started".

This module gives every plan-graph run for a task one registry entry:

* ``run_or_join``: the synchronous path used by ``PlanService.generate``. If a run for the
  task is already in flight (e.g. the Agent's background start), the caller waits for it
  and gets the same plan instead of running the graph a second time.
* ``start_in_background``: used by the Agent right after it creates a task, and by the
  plan page's idempotent "ensure" call. Starts at most one run per task.
* ``snapshot``: truthful status for the Agent and the plan page:
  ``running`` / ``failed`` / ``idle`` (no run in this process). "ready" is decided by the
  caller from the plans table.

The registry is in memory on purpose: a run only exists while this API process is alive,
so after a restart a task with no plan reads ``idle`` (not started), never a phantom
``running``.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

logger = logging.getLogger(__name__)

RunState = Literal["running", "succeeded", "failed"]

#: How long a second caller waits for an in-flight run before giving up.
JOIN_TIMEOUT_SECONDS = 300.0


class PlanGenerationTimeout(Exception):
    """A concurrent caller waited too long for the in-flight run."""


@dataclass
class PlanGenerationRun:
    task_id: str
    origin: str
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_monotonic: float = field(default_factory=time.monotonic)
    finished_at: datetime | None = None
    state: RunState = "running"
    plan: Any = None
    error: BaseException | None = None
    error_message: str | None = None
    done: threading.Event = field(default_factory=threading.Event)

    def elapsed_seconds(self) -> float:
        if self.finished_at is not None:
            return max(0.0, (self.finished_at - self.started_at).total_seconds())
        return max(0.0, time.monotonic() - self.started_monotonic)


def _short_error(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    # Never surface long provider payloads (could echo request headers).
    return text.splitlines()[0][:240]


class PlanGenerationRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, PlanGenerationRun] = {}

    # -- introspection -------------------------------------------------
    def get(self, task_id: str) -> PlanGenerationRun | None:
        with self._lock:
            return self._runs.get(task_id)

    def is_running(self, task_id: str) -> bool:
        run = self.get(task_id)
        return run is not None and run.state == "running"

    def snapshot(self, task_id: str) -> dict[str, Any]:
        run = self.get(task_id)
        if run is None:
            return {"state": "idle", "origin": None, "started_at": None,
                    "finished_at": None, "elapsed_seconds": None, "error": None}
        return {
            "state": run.state,
            "origin": run.origin,
            "started_at": run.started_at.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "elapsed_seconds": round(run.elapsed_seconds(), 1),
            "error": run.error_message,
        }

    # -- running -------------------------------------------------------
    def _claim(self, task_id: str, origin: str) -> tuple[PlanGenerationRun, bool]:
        """Return (run, owner). owner=False means another caller is already running it."""
        with self._lock:
            current = self._runs.get(task_id)
            if current is not None and current.state == "running":
                return current, False
            run = PlanGenerationRun(task_id=task_id, origin=origin)
            self._runs[task_id] = run
            return run, True

    def _finish(self, run: PlanGenerationRun, *, plan: Any = None,
                error: BaseException | None = None) -> None:
        with self._lock:
            run.finished_at = datetime.now(timezone.utc)
            if error is None:
                run.state = "succeeded"
                run.plan = plan
            else:
                run.state = "failed"
                run.error = error
                run.error_message = _short_error(error)
        run.done.set()

    def run_or_join(
        self,
        task_id: str,
        fn: Callable[[], Any],
        *,
        origin: str = "request",
        join_timeout: float = JOIN_TIMEOUT_SECONDS,
    ) -> Any:
        run, owner = self._claim(task_id, origin)
        if not owner:
            logger.info("plan generation for %s already running (%s); joining", task_id, run.origin)
            if not run.done.wait(join_timeout):
                raise PlanGenerationTimeout(
                    f"plan generation for task {task_id} is still running"
                )
            if run.error is not None:
                raise run.error
            return run.plan
        try:
            plan = fn()
        except BaseException as exc:  # noqa: BLE001 - recorded, then re-raised
            self._finish(run, error=exc)
            raise
        self._finish(run, plan=plan)
        return plan

    def start_in_background(
        self,
        task_id: str,
        fn: Callable[[], Any],
        *,
        origin: str,
    ) -> tuple[PlanGenerationRun, bool]:
        """Start ``fn`` in a daemon thread unless a run is already in flight.

        Returns (run, started). ``fn`` must open its own DB session.
        """
        run, owner = self._claim(task_id, origin)
        if not owner:
            return run, False

        def _target() -> None:
            try:
                plan = fn()
            except BaseException as exc:  # noqa: BLE001
                logger.warning("background plan generation for %s failed: %s", task_id, exc,
                               exc_info=True)
                self._finish(run, error=exc)
                return
            self._finish(run, plan=plan)

        thread = threading.Thread(
            target=_target, name=f"plan-gen-{task_id[:8]}", daemon=True
        )
        thread.start()
        return run, True

    def wait(self, task_id: str, timeout: float) -> bool:
        run = self.get(task_id)
        if run is None:
            return True
        return run.done.wait(timeout)

    def wait_all(self, timeout: float) -> bool:
        """Tests only: wait for every in-flight run to finish."""
        with self._lock:
            runs = [run for run in self._runs.values() if run.state == "running"]
        deadline = time.monotonic() + timeout
        return all(run.done.wait(max(0.0, deadline - time.monotonic())) for run in runs)

    def clear(self) -> None:
        """Tests only."""
        with self._lock:
            self._runs.clear()


_REGISTRY = PlanGenerationRegistry()


def get_plan_generation_registry() -> PlanGenerationRegistry:
    return _REGISTRY
