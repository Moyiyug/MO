"""UTCDateTime stores naive UTC and returns aware UTC."""

from datetime import datetime, timedelta, timezone

from sqlalchemy.types import DateTime
from sqlmodel import Session, SQLModel, create_engine

from mo_api.storage import agent_tables, repo_ingest_tables, tables  # noqa: F401
from mo_api.storage.tables import PendingInterruptTable
from mo_api.storage.types import UTCDateTime, apply_utc_datetime


def _interrupt(when: datetime) -> PendingInterruptTable:
    return PendingInterruptTable(
        id="i1",
        task_id="t1",
        node="report",
        kind="approval",
        status="pending",
        reason="wait",
        required_action="approve",
        risk="low",
        idempotency_key="k1",
        created_at=when,
    )


def _load(engine, when: datetime) -> datetime:
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(_interrupt(when))
        session.commit()
    with Session(engine) as session:
        loaded = session.get(PendingInterruptTable, "i1")
        assert loaded is not None
        assert loaded.created_at is not None
        return loaded.created_at


def test_east_eight_write_reads_back_as_utc():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    written = datetime(2026, 10, 9, 20, 0, tzinfo=timezone(timedelta(hours=8)))
    loaded = _load(engine, written)
    assert loaded == datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc)
    assert loaded.tzinfo is timezone.utc


def test_apply_utc_datetime_is_idempotent():
    assert apply_utc_datetime(SQLModel.metadata) == 0


def _datetime_column(column_type: object) -> bool:
    if isinstance(column_type, DateTime):
        return True
    impl = getattr(column_type, "impl", None)
    if isinstance(impl, DateTime):
        return True
    return isinstance(impl, type) and issubclass(impl, DateTime)


def test_every_datetime_column_is_utc():
    plain = [
        f"{table.name}.{column.name}"
        for table in SQLModel.metadata.tables.values()
        for column in table.columns
        if _datetime_column(column.type) and not isinstance(column.type, UTCDateTime)
    ]
    assert plain == []


def test_naive_write_is_treated_as_utc():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    loaded = _load(engine, datetime(2026, 6, 1, 12, 0))
    assert loaded == datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    assert loaded.tzinfo is timezone.utc
