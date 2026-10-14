"""Build, probe, and fail over paper sources. No concrete source lives here."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from mo_api.adapters.paper_sources.base import (
    PaperSource,
    SourceRateLimited,
    SourceUnavailable,
)
from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.config import Settings

logger = logging.getLogger(__name__)

SOURCE_FACTORIES: dict[str, Callable[[SourceHttp, Settings], PaperSource]] = {}


def register_source(name: str):
    """Register a PaperSource class under `name` for SourceRegistry.from_settings."""

    def deco(cls: type[PaperSource]) -> type[PaperSource]:
        def factory(http: SourceHttp, settings: Settings) -> PaperSource:
            source = cls(http)
            source.settings = settings
            return source

        SOURCE_FACTORIES[name] = factory
        cls.name = name
        return cls

    return deco


class SourceRegistry:
    def __init__(self, sources: list[PaperSource]):
        self._sources = list(sources)
        self.status: dict[str, str] = {source.name: "skipped" for source in self._sources}

    @classmethod
    def from_settings(cls, settings: Settings, http: SourceHttp) -> SourceRegistry:
        sources: list[PaperSource] = []
        for name in settings.paper_scout_sources:
            factory = SOURCE_FACTORIES.get(str(name))
            if factory is None:
                logger.warning("paper source unknown name=%s", name)
                continue
            sources.append(factory(http, settings))
        return cls(sources)

    async def probe_all(self, timeout_s: float) -> dict[str, str]:
        results = await asyncio.gather(
            *(self._probe_one(source, timeout_s) for source in self._sources)
        )
        return {source.name: status for source, status in zip(self._sources, results, strict=True)}

    def available(self) -> list[PaperSource]:
        return [source for source in self._sources if self.status.get(source.name) == "ok"]

    def mark(self, name: str, status: str) -> None:
        self.status[name] = status

    async def first(self, method: str, *args, **kwargs):
        """Call `method` on available sources. Return the first non-empty result."""
        for source in self.available():
            call = getattr(source, method)
            try:
                result = await call(*args, **kwargs)
            except SourceRateLimited:
                self.mark(source.name, "rate_limited")
                continue
            except SourceUnavailable:
                self.mark(source.name, "unavailable")
                continue
            if result:
                return result
        return None

    async def _probe_one(self, source: PaperSource, timeout_s: float) -> str:
        try:
            ok = await asyncio.wait_for(source.probe(), timeout_s)
        except SourceRateLimited:
            status = "rate_limited"
        except Exception:
            status = "unavailable"
        else:
            status = "ok" if ok else "unavailable"
        self.status[source.name] = status
        return status
