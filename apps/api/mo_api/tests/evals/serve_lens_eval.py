"""Isolated ASGI wrapper. It records transport events and then calls the app."""

from __future__ import annotations

from typing import Any

from mo_api.adapters.model_gateway.cache_telemetry import current_call_site
from mo_api.adapters.model_gateway.gateway import (
    current_provider_meta,
    push_transport_observer,
    reset_transport_observer,
)


def wrap_app(app: Any, sink: list[dict[str, Any]]) -> Any:
    """Observe provider attempts for requests that name a sample. Other requests pass through."""

    async def application(scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await app(scope, receive, send)
            return
        headers = {
            key.decode("latin1").lower(): value.decode("latin1")
            for key, value in scope.get("headers") or []
        }
        sample_id = headers.get("x-lens-sample")
        if not sample_id:
            await app(scope, receive, send)
            return
        attempt_id = headers.get("x-lens-attempt")
        events: list[dict[str, Any]] = []

        def observer(phase: str, attempt: int) -> None:
            meta = current_provider_meta() or {}
            usage = meta.get("token_usage")
            events.append({
                "sample_id": sample_id,
                "attempt_id": attempt_id,
                "phase": phase,
                "attempt": attempt,
                "call_site": current_call_site(),
                "recipe": meta.get("recipe"),
                "usage": usage if isinstance(usage, dict) else None,
            })

        token = push_transport_observer(observer)
        try:
            await app(scope, receive, send)
        finally:
            reset_transport_observer(token)
            sink.extend(events)

    return application
