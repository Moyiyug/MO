"""File graph, PageRank, and a budgeted signature map. No networkx."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .symbols import SymbolIndex

COMMON_NAMES = frozenset(
    {
        "size",
        "get",
        "set",
        "init",
        "begin",
        "end",
        "data",
        "push_back",
        "resize",
        "append",
        "len",
        "print",
        "assert",
        "malloc",
        "free",
        "memcpy",
        "min",
        "max",
        "str",
        "int",
        "float",
    }
)


@dataclass
class RepoMap:
    ranks: dict[str, float]
    edges: dict[str, dict[str, int]]
    text: str
    files_in_map: list[str]


def file_graph(index: SymbolIndex) -> dict[str, dict[str, int]]:
    """Edge A→B when a reference in A names a definition that lives only in B."""
    edges: dict[str, dict[str, int]] = {}
    for ref in index.references:
        name = ref.name
        if len(name) < 3 or name in COMMON_NAMES:
            continue
        definitions = index.by_name.get(name, [])
        destinations = {item.path for item in definitions}
        if len(destinations) > 8:
            continue
        for destination in destinations:
            if destination == ref.path:
                continue
            outgoing = edges.setdefault(ref.path, {})
            outgoing[destination] = outgoing.get(destination, 0) + 1
    return edges


def pagerank(
    edges: dict[str, dict[str, int]],
    nodes: Iterable[str],
    personalization: dict[str, float] | None = None,
    damping: float = 0.85,
    iters: int = 20,
) -> dict[str, float]:
    """Power iteration. Dangling mass is spread by the personalization vector."""
    ordered = list(dict.fromkeys(nodes))
    count = len(ordered)
    if count == 0:
        return {}
    if personalization is None:
        personal = {node: 1.0 / count for node in ordered}
    else:
        total = sum(max(0.0, personalization.get(node, 0.0)) for node in ordered)
        if total <= 0:
            personal = {node: 1.0 / count for node in ordered}
        else:
            personal = {
                node: max(0.0, personalization.get(node, 0.0)) / total for node in ordered
            }
    rank = dict(personal)
    known = set(ordered)
    for _ in range(iters):
        updated = {node: (1.0 - damping) * personal[node] for node in ordered}
        dangling = 0.0
        for node in ordered:
            outgoing = edges.get(node) or {}
            weight = sum(value for dest, value in outgoing.items() if dest in known and dest != node)
            if weight <= 0:
                dangling += rank[node]
                continue
            share = damping * rank[node] / weight
            for dest, value in outgoing.items():
                if dest in known and dest != node:
                    updated[dest] += share * value
        if dangling:
            for node in ordered:
                updated[node] += damping * dangling * personal[node]
        rank = updated
    total = sum(rank.values())
    if total <= 0:
        return {node: 1.0 / count for node in ordered}
    return {node: value / total for node, value in rank.items()}


def estimate_tokens(text: str) -> int:
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    return len(text) // 4 + cjk // 2


def _nodes(index: SymbolIndex, edges: dict[str, dict[str, int]]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(path: str) -> None:
        if path not in seen:
            seen.add(path)
            found.append(path)

    for item in index.definitions:
        add(item.path)
    for ref in index.references:
        add(ref.path)
    for source, destinations in edges.items():
        add(source)
        for destination in destinations:
            add(destination)
    return found


def build_repo_map(
    index: SymbolIndex,
    *,
    boost_paths: Iterable[str] = (),
    budget_tokens: int = 2000,
) -> RepoMap:
    """Rank files and emit signatures until the token budget is spent."""
    edges = file_graph(index)
    nodes = _nodes(index, edges)
    boost = {path for path in boost_paths if path in set(nodes)}
    personal = None
    if boost:
        personal = {node: 10.0 if node in boost else 1.0 for node in nodes}
    ranks = pagerank(edges, nodes, personal)
    ordered = sorted(nodes, key=lambda path: (-ranks.get(path, 0.0), path))
    lines: list[str] = []
    files_in_map: list[str] = []
    for path in ordered:
        definitions = sorted(index.defs_in(path), key=lambda item: (item.start_line, item.name))[:12]
        block = [f"{path}:"]
        for item in definitions:
            body = item.signature or item.qualname
            block.append(f"  {body}")
        candidate = "\n".join([*lines, *block]) if lines else "\n".join(block)
        if estimate_tokens(candidate) > budget_tokens:
            break
        lines.extend(block)
        files_in_map.append(path)
    return RepoMap(ranks=ranks, edges=edges, text="\n".join(lines), files_in_map=files_in_map)
