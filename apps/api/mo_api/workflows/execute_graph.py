"""ExecuteMode LangGraph：repo_ingest -> code_understanding -> paper_research -> reproducibility -> comparison_builder。"""

from __future__ import annotations

import asyncio
import os
from functools import lru_cache
from typing import Any

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from ..config import get_settings
from .nodes.code_understanding import code_understanding
from .nodes.comparison_builder import comparison_builder
from .nodes.paper_research import paper_research
from .nodes.report_writer import report_writer
from .nodes.reproducibility import reproducibility
from .nodes.repo_ingest import repo_ingest
from .nodes.sandbox_runner import sandbox_runner
from .state import MOState

_execute_graph: Any | None = None
_execute_checkpoint_conn: Any | None = None
_init_lock = asyncio.Lock()


EXECUTE_EDGES = (
    (START, "repo_ingest"),
    ("code_understanding", "paper_research"),
    ("paper_research", "reproducibility"),
    ("reproducibility", "sandbox_runner"),
    ("sandbox_runner", "comparison_builder"),
    ("comparison_builder", "report_writer"),
    ("report_writer", END),
)


async def route_repo_ingest(state: MOState) -> Any:
    """Keep repo ingest serial. A Command chooses the next node; a dict moves on."""
    result = await repo_ingest(state)
    if isinstance(result, Command):
        return result
    update = result if isinstance(result, dict) else {}
    return Command(update=update, goto="code_understanding")


def build_execute_graph(checkpointer: Any) -> Any:
    graph = StateGraph(MOState)
    graph.add_node(
        "repo_ingest",
        route_repo_ingest,
        destinations=("repo_ingest", "code_understanding"),
    )
    graph.add_node("code_understanding", code_understanding)
    graph.add_node("paper_research", paper_research)
    graph.add_node("reproducibility", reproducibility)
    graph.add_node("sandbox_runner", sandbox_runner)
    graph.add_node("comparison_builder", comparison_builder)
    graph.add_node("report_writer", report_writer)
    for source, target in EXECUTE_EDGES:
        graph.add_edge(source, target)
    return graph.compile(checkpointer=checkpointer)


async def ensure_execute_graph() -> Any:
    """懒加载 ExecuteGraph（AsyncSqliteSaver + astream）。

    使用双重检查锁防止并发初始化。"""
    global _execute_graph
    if _execute_graph is not None:
        return _execute_graph

    async with _init_lock:
        if _execute_graph is not None:
            return _execute_graph

        global _execute_checkpoint_conn

        settings = get_settings()
        db_path = settings.execute_checkpoint_db_path
        # aiosqlite 需要文件系统路径；剥离可能存在的 SQLAlchemy DSN 前缀
        for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
            if db_path.startswith(prefix):
                db_path = db_path[len(prefix):]
                break
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)

        # from_conn_string 是 @asynccontextmanager，会在退出时关闭连接，
        # 不适合长生命周期 graph；直接用 aiosqlite 连接构造 saver（对齐 graph.py 同步版）。
        _execute_checkpoint_conn = await aiosqlite.connect(db_path)
        checkpointer = AsyncSqliteSaver(_execute_checkpoint_conn)
        await checkpointer.setup()

        _execute_graph = build_execute_graph(checkpointer)
        return _execute_graph


@lru_cache
def get_execute_graph() -> Any:
    """同步访问已初始化的 graph（测试 fixture 注入后使用）。"""
    if _execute_graph is None:
        raise RuntimeError("execute graph not initialized; call ensure_execute_graph() first")
    return _execute_graph


def set_execute_graph(graph: Any) -> None:
    """测试用：注入预编译 graph。"""
    global _execute_graph
    _execute_graph = graph
    if hasattr(get_execute_graph, "cache_clear"):
        get_execute_graph.cache_clear()


def reset_execute_graph_cache() -> None:
    global _execute_graph
    _execute_graph = None
    if hasattr(get_execute_graph, "cache_clear"):
        get_execute_graph.cache_clear()
