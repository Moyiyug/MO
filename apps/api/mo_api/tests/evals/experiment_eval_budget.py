"""Durable send reservations shared by the before, after and retry batches."""

from __future__ import annotations

import json
import math
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from dataclasses import InitVar, dataclass
from pathlib import Path


class BudgetExceeded(RuntimeError):
    pass


DEFAULT_ATTEMPT_CAP = 240
MAX_ATTEMPT_CAP = 360


@dataclass(frozen=True)
class Limits:
    max_attempts: int = DEFAULT_ATTEMPT_CAP
    max_cost_usd: float = 2.0
    wall_time_s: int = 7200
    attempt_cap: InitVar[int] = DEFAULT_ATTEMPT_CAP

    def __post_init__(self, attempt_cap: int):
        if (type(attempt_cap) is not int or not DEFAULT_ATTEMPT_CAP <= attempt_cap <= MAX_ATTEMPT_CAP
                or type(self.max_attempts) is not int or not 1 <= self.max_attempts <= attempt_cap
                or isinstance(self.max_cost_usd, bool) or not 0 < self.max_cost_usd <= 2 or type(self.wall_time_s) is not int
                or not 1 <= self.wall_time_s <= 7200):
            raise ValueError("budgets must be positive and within the approved run caps")


SMOKE = Limits(60, 0.50, 1800)
TOTAL = Limits()


class Budget:
    def __init__(self, path: Path, *, now=time.time, attempt_cap: int = DEFAULT_ATTEMPT_CAP):
        if type(attempt_cap) is not int or not DEFAULT_ATTEMPT_CAP <= attempt_cap <= MAX_ATTEMPT_CAP:
            raise ValueError("invalid evaluation attempt cap")
        self.path = path
        self.now = now
        self.attempt_cap = attempt_cap
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS batches (
                    id TEXT PRIMARY KEY, smoke INTEGER, started REAL, deadline REAL,
                    finished REAL, successful INTEGER DEFAULT 0, attempts_limit INTEGER, cost_limit REAL
                );
                CREATE TABLE IF NOT EXISTS transports (
                    id INTEGER PRIMARY KEY, batch_id TEXT, attempt_id TEXT, recipe TEXT, started REAL,
                    phase TEXT DEFAULT 'started', usage TEXT, cost REAL, reserved_cost REAL
                );
                CREATE TABLE IF NOT EXISTS commands (
                    id INTEGER PRIMARY KEY, attempt_id TEXT, started REAL
                );
                CREATE TABLE IF NOT EXISTS repro_run_scopes (
                    output TEXT, run_id TEXT, attempt_id TEXT,
                    PRIMARY KEY (output, run_id)
                );
                CREATE TABLE IF NOT EXISTS repro_execution_batches (
                    output TEXT, run_id TEXT, batch_id TEXT,
                    PRIMARY KEY (output, run_id)
                );
            """)

    @contextmanager
    def _db(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def _totals(self, db, *, smoke=False):
        query = """
            SELECT COUNT(*) AS attempts, COALESCE(SUM(cost), 0) AS known_cost,
                   COUNT(*) - COUNT(cost) AS unknown_cost,
                   COALESCE(SUM(CASE WHEN phase = 'started' AND batches.finished IS NULL
                                    THEN reserved_cost ELSE 0 END), 0) AS pending_cost
            FROM transports JOIN batches ON batches.id = transports.batch_id
        """
        if smoke:
            query += " WHERE smoke = 1"
        return db.execute(query).fetchone()

    def _elapsed(self, db, now, *, smoke=False):
        rows = db.execute("SELECT started, deadline, finished FROM batches" + (" WHERE smoke = 1" if smoke else ""))
        return sum(max(0.0, (row["finished"] if row["finished"] is not None else min(now, row["deadline"]))
                       - row["started"]) for row in rows)

    def begin(self, limits: Limits, *, smoke: bool) -> str:
        if limits.max_attempts > self.attempt_cap:
            raise BudgetExceeded("attempt_cap_not_enabled")
        now = self.now()
        with self._db(write=True) as db:
            db.execute("UPDATE batches SET finished = deadline WHERE finished IS NULL AND deadline <= ?", (now,))
            if db.execute("SELECT 1 FROM batches WHERE finished IS NULL").fetchone():
                raise BudgetExceeded("batch_active")
            if not smoke and not db.execute("SELECT 1 FROM batches WHERE smoke = 1 AND successful = 1").fetchone():
                raise BudgetExceeded("smoke_required")
            available = limits.wall_time_s - self._elapsed(db, now)
            if smoke:
                available = min(available, SMOKE.wall_time_s - self._elapsed(db, now, smoke=True))
            if available <= 0:
                raise BudgetExceeded("wall_time")
            batch = uuid.uuid4().hex
            db.execute(
                "INSERT INTO batches (id, smoke, started, deadline, attempts_limit, cost_limit) VALUES (?, ?, ?, ?, ?, ?)",
                (batch, smoke, now, now + available, limits.max_attempts, limits.max_cost_usd),
            )
            return batch

    def remaining(self, batch: str) -> float:
        with self._db() as db:
            row = db.execute("SELECT deadline FROM batches WHERE id = ? AND finished IS NULL", (batch,)).fetchone()
        return max(0.0, row["deadline"] - self.now()) if row else 0.0

    def reserve(self, batch: str, attempt_id: str, recipe: str | None, *, estimated_ceiling: float | None = None) -> int:
        """Reserve before provider I/O. Failed or ambiguous sends still use a reservation."""
        if estimated_ceiling is not None and (not math.isfinite(estimated_ceiling) or estimated_ceiling < 0):
            raise ValueError("invalid estimated cost ceiling")
        now = self.now()
        with self._db(write=True) as db:
            row = db.execute("SELECT * FROM batches WHERE id = ? AND finished IS NULL", (batch,)).fetchone()
            if row is None or row["deadline"] <= now:
                raise BudgetExceeded("wall_time")
            totals = self._totals(db)
            if totals["attempts"] >= min(row["attempts_limit"], self.attempt_cap):
                raise BudgetExceeded("attempts")
            spent = totals["known_cost"] + totals["pending_cost"]
            if spent >= row["cost_limit"] or spent + (estimated_ceiling or 0) > row["cost_limit"]:
                raise BudgetExceeded("cost")
            if row["smoke"]:
                smoke = self._totals(db, smoke=True)
                if smoke["attempts"] >= SMOKE.max_attempts:
                    raise BudgetExceeded("smoke_attempts")
                spent = smoke["known_cost"] + smoke["pending_cost"]
                if spent >= SMOKE.max_cost_usd or spent + (estimated_ceiling or 0) > SMOKE.max_cost_usd:
                    raise BudgetExceeded("smoke_cost")
            if attempt_id.startswith("repro:"):
                count = db.execute("SELECT COUNT(*) FROM transports WHERE attempt_id = ?", (attempt_id,)).fetchone()[0]
                if count >= 30:
                    raise BudgetExceeded("repro_model_calls")
            cursor = db.execute(
                "INSERT INTO transports (batch_id, attempt_id, recipe, started, reserved_cost) VALUES (?, ?, ?, ?, ?)",
                (batch, attempt_id, recipe, now, estimated_ceiling),
            )
            return cursor.lastrowid

    def record(self, transport: int, phase: str, *, usage: dict | None, cost: float | None) -> None:
        if cost is not None and (not math.isfinite(cost) or cost < 0):
            raise ValueError("invalid estimated cost")
        with self._db(write=True) as db:
            db.execute("UPDATE transports SET phase = ?, usage = ?, cost = ? WHERE id = ? AND phase = 'started'",
                       (phase, json.dumps(usage, sort_keys=True) if usage is not None else None, cost, transport))

    def reserve_command(self, batch: str, attempt_id: str) -> None:
        now = self.now()
        with self._db(write=True) as db:
            active = db.execute("SELECT 1 FROM batches WHERE id = ? AND finished IS NULL AND deadline > ?",
                                (batch, now)).fetchone()
            if not active:
                raise BudgetExceeded("wall_time")
            count = db.execute("SELECT COUNT(*) FROM commands WHERE attempt_id = ?", (attempt_id,)).fetchone()[0]
            if count >= 12:
                raise BudgetExceeded("repro_commands")
            db.execute("INSERT INTO commands (attempt_id, started) VALUES (?, ?)", (attempt_id, now))

    def register_repro_run(self, output: str, attempt_id: str, run_id: str) -> None:
        with self._db(write=True) as db:
            db.execute("INSERT OR IGNORE INTO repro_run_scopes VALUES (?, ?, ?)", (output, run_id, attempt_id))
            owner = db.execute("SELECT attempt_id FROM repro_run_scopes WHERE output = ? AND run_id = ?",
                               (output, run_id)).fetchone()
            if owner["attempt_id"] != attempt_id:
                raise ValueError("repro run already belongs to another evaluation attempt")

    def owns_repro_run(self, output: str, attempt_id: str, run_id: str) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM repro_run_scopes WHERE output = ? AND run_id = ? AND attempt_id = ?",
                              (output, run_id, attempt_id)).fetchone() is not None

    def bind_repro_execution(self, output: str, run_id: str, batch: str) -> None:
        with self._db(write=True) as db:
            db.execute("""INSERT INTO repro_execution_batches VALUES (?, ?, ?)
                          ON CONFLICT(output, run_id) DO UPDATE SET batch_id = excluded.batch_id""",
                       (output, run_id, batch))

    def repro_execution_in_batch(self, output: str, run_id: str, batch: str) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM repro_execution_batches WHERE output = ? AND run_id = ? AND batch_id = ?",
                              (output, run_id, batch)).fetchone() is not None

    def finish(self, batch: str, *, successful: bool):
        with self._db(write=True) as db:
            observed = db.execute(
                "SELECT 1 FROM transports WHERE batch_id = ? AND phase = 'response_recorded'", (batch,),
            ).fetchone()
            db.execute("""
                UPDATE batches SET finished = MIN(?, deadline), successful = (? AND deadline > ?)
                WHERE id = ? AND finished IS NULL
            """, (self.now(), bool(successful and observed), self.now(), batch))

    def for_attempt(self, attempt_id: str) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT recipe, phase, usage, cost FROM transports WHERE attempt_id = ? ORDER BY id",
                              (attempt_id,))
            return [{**dict(row), "usage": json.loads(row["usage"]) if row["usage"] is not None else None}
                    for row in rows]

    def summary(self) -> dict:
        with self._db() as db:
            totals = self._totals(db)
            return {"transport_attempts": totals["attempts"], "known_estimated_cost_usd": totals["known_cost"],
                    "unknown_cost_attempts": totals["unknown_cost"],
                    "estimated_cost_usd": None if totals["unknown_cost"] else totals["known_cost"],
                    "active_seconds": round(self._elapsed(db, self.now()), 3)}
