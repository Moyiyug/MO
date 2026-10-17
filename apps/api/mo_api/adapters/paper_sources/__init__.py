"""Paper source layer: interface, shared HTTP client, and registry."""

from mo_api.adapters.paper_sources.base import (
    PaperSource,
    SourceBudgetExceeded,
    SourceRateLimited,
    SourceUnavailable,
)
from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.registry import SourceRegistry

__all__ = [
    "PaperSource",
    "SourceBudgetExceeded",
    "SourceHttp",
    "SourceRateLimited",
    "SourceRegistry",
    "SourceUnavailable",
]
