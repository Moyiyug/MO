"""Keep sync DB sessions from starving the event loop in async code.

An ``async def`` route (or background job) that holds a pooled SQLite connection across an
``await`` keeps it while it waits on the network or a model. With enough of them in flight the
pool is empty, and the next *synchronous* checkout blocks the event loop itself, so nothing that
would free a connection can run: the whole API hangs (seen with ~16 parallel Studio clicks).
"""

from __future__ import annotations

import asyncio
import os

from sqlalchemy import event
from sqlmodel import Session

_FLUSHED = "_mo_flushed_uncommitted"


def track_flushes(session: Session) -> Session:
    """Remember flushed-but-uncommitted writes so release_idle never commits them early."""

    def _flushed(sess, _ctx) -> None:  # noqa: ANN001
        sess.info[_FLUSHED] = True

    def _ended(sess, *_a) -> None:  # noqa: ANN001
        sess.info.pop(_FLUSHED, None)

    event.listen(session, "after_flush", _flushed)
    event.listen(session, "after_commit", _ended)
    event.listen(session, "after_rollback", _ended)
    return session


def release_idle(session: Session | None) -> bool:
    """Give the connection back before a slow await when the session holds no unsaved work.

    Only a read-only transaction is ended (a commit that writes nothing); pending or flushed
    changes keep their transaction. Returns whether the connection was released.
    """
    if session is None or not session.in_transaction():
        return False
    if session.new or session.dirty or session.deleted or session.info.get(_FLUSHED):
        return False
    session.commit()
    return True


_SLOTS: dict[tuple[str, int], asyncio.Semaphore] = {}


def loop_slots(name: str, env: str, default: int = 4) -> asyncio.Semaphore:
    """One semaphore per (kind, event loop): background jobs queue *before* opening a session."""
    key = (name, id(asyncio.get_running_loop()))
    if key not in _SLOTS:
        _SLOTS[key] = asyncio.Semaphore(max(1, int(os.environ.get(env, str(default)))))
    return _SLOTS[key]
