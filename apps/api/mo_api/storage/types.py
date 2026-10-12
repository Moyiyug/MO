"""UTC-aware datetime column type. Stores naive UTC (unchanged format), returns aware UTC."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import MetaData
from sqlalchemy.types import DateTime, TypeDecorator


class UTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def _impl_is_datetime(column_type: object) -> bool:
    """True for a DateTime column, including sqlmodel's own datetime TypeDecorator."""
    if isinstance(column_type, DateTime):
        return True
    impl = getattr(column_type, "impl", None)
    if isinstance(impl, DateTime):
        return True
    return isinstance(impl, type) and issubclass(impl, DateTime)


def apply_utc_datetime(metadata: MetaData) -> int:
    """Swap DateTime columns to UTCDateTime. Idempotent; returns the number changed.

    sqlmodel>=0.0.45 assigns its own UTCDateTime TypeDecorator, which is not a
    DateTime instance, rejects naive values, and is a different class. Replace
    that too so storage stays naive UTC and naive writes are still read as UTC.
    """
    changed = 0
    for table in metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, UTCDateTime):
                continue
            if _impl_is_datetime(column.type):
                column.type = UTCDateTime()
                changed += 1
    return changed
