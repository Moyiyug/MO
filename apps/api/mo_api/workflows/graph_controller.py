"""The only place that writes LangGraph checkpoint state outside graph execution."""

from __future__ import annotations

from typing import Any

from langgraph.graph import START
from langgraph.types import Command


class GraphController:
    def __init__(self, graph: Any, config: dict) -> None:
        self._graph = graph
        self._config = config

    async def snapshot(self) -> Any:
        return await self._graph.aget_state(self._config)

    async def patch_preserving_route(self, update: dict) -> None:
        """Write values without changing which node runs next.

        update_state without as_node recomputes successors from static edges only;
        nodes routed by Command would lose their route (see P1-04 contract test).
        """
        snapshot = await self.snapshot()
        pending = [str(node) for node in (snapshot.next or ())]
        if pending:
            await self._graph.aupdate_state(
                self._config, Command(update=update, goto=pending)
            )
        else:
            await self._graph.aupdate_state(self._config, update)

    async def restart_from_start(self, values: dict) -> None:
        """Replace inputs and run the whole graph again on resume."""
        await self._graph.aupdate_state(self._config, values, as_node=START)

    async def reenter_report_node(self) -> None:
        """Schedule report_writer again after a terminal checkpoint without a report."""
        await self._graph.aupdate_state(
            self._config, {}, as_node="comparison_builder"
        )
