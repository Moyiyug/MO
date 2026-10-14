from mo_api.services.mechanism.repo_map import (
    build_repo_map,
    estimate_tokens,
    file_graph,
    pagerank,
)
from mo_api.services.mechanism.symbols import Definition, Reference, SymbolIndex


def _definition(name: str, path: str, signature: str, line: int = 1) -> Definition:
    return Definition(
        name=name,
        qualname=f"{path}.{name}",
        kind="function",
        path=path,
        start_line=line,
        end_line=line,
        signature=signature,
        language="python",
    )


def _index(definitions: list[Definition], references: list[Reference]) -> SymbolIndex:
    by_name: dict[str, list[Definition]] = {}
    for item in definitions:
        by_name.setdefault(item.name, []).append(item)
    return SymbolIndex(
        definitions=definitions,
        references=references,
        by_name=by_name,
    )


def test_pagerank_sums_to_one_and_hub_wins():
    edges = {"a.py": {"c.py": 1}, "b.py": {"c.py": 1}}
    ranks = pagerank(edges, ["a.py", "b.py", "c.py"])
    assert abs(sum(ranks.values()) - 1.0) < 1e-9
    assert ranks["c.py"] > ranks["a.py"]
    assert ranks["c.py"] > ranks["b.py"]


def test_personalization_boost():
    nodes = ["a.py", "b.py"]
    base = pagerank({}, nodes)
    boosted = pagerank({}, nodes, {"a.py": 10.0, "b.py": 1.0})
    assert boosted["a.py"] > base["a.py"]
    assert abs(sum(boosted.values()) - 1.0) < 1e-9


def test_common_names_ignored():
    defined = _definition("size", "b.py", "def size()")
    index = _index(
        [defined],
        [Reference(name="size", path="a.py", line=1, enclosing=None, receiver=None)],
    )
    assert file_graph(index) == {}


def test_map_respects_budget():
    hub = _definition("hub", "c.py", "void hub()")
    left = _definition("left", "a.py", "void left()")
    right = _definition("right", "b.py", "void right()")
    extras = [
        _definition(f"tail{i}", f"z{i}.py", "x" * 160)
        for i in range(4)
    ]
    references = [
        Reference(name="hub", path="a.py", line=2, enclosing=None, receiver=None),
        Reference(name="hub", path="b.py", line=2, enclosing=None, receiver=None),
    ]
    index = _index([hub, left, right, *extras], references)
    mapped = build_repo_map(index, budget_tokens=50)
    ordered = sorted(mapped.ranks, key=lambda path: (-mapped.ranks[path], path))
    assert estimate_tokens(mapped.text) <= 50
    assert mapped.files_in_map == ordered[: len(mapped.files_in_map)]
    assert mapped.files_in_map
    assert len(mapped.files_in_map) < len(ordered)
    assert mapped.files_in_map[0] == "c.py"
