"""Structured call-path graphs for the Studio 「调用路径导览」 output.

The model proposes a graph per path (nodes + edges); this module checks every node against the
source chunks it cites and repairs or downgrades what does not hold up:

* a node's ``symbol`` must occur in the chunk it is anchored to, and its line range must fall
  inside that chunk's real line window;
* code snippets are cut here from the chunk's real source lines — the model never writes code;
* citations that do not mention the node (symbol, file or overlapping lines) are dropped;
* nodes whose symbol cannot be found in any provided chunk are kept as ``inferred`` (dashed),
  never shown with a fabricated location or snippet.

Old notes (only a linear ``steps`` list, or only Markdown) are converted into a simple chain
through the same validator, so the UI always gets one graph shape.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .lenient_json import load_lenient

GRAPH_VERSION = 2
MAX_PATHS = 4
MAX_NODES = 24
SNIPPET_LINES = 14

NODE_KINDS = ("entry", "step", "branch", "loop", "inferred", "output")
EDGE_KINDS = ("call", "branch", "loop_back", "return")

_REF = re.compile(r"\[(S\d{1,3}(?:\.\d{1,3})?)\]")
_REF_BARE = re.compile(r"\bS\d{1,3}\.\d{1,3}\b")
_FENCE_OPEN = re.compile(r"^(`{3,})[\w+#.-]*\s*$")
_IDENT = re.compile(r"[A-Za-z_~][\w~]*")


@dataclass
class ChunkInfo:
    """One citable source chunk with its real source lines (if it carries code)."""

    ref: str
    text: str
    path: str | None = None
    section: str = "text"
    lines: list[tuple[int, str]] = field(default_factory=list)
    symbol: str | None = None

    @property
    def span(self) -> tuple[int, int] | None:
        return (self.lines[0][0], self.lines[-1][0]) if self.lines else None


def source_lines(text: str, meta: dict[str, Any] | None) -> list[tuple[int, str]]:
    """Real numbered source lines inside the first code fence of a chunk, or [] when unknown."""
    meta = meta or {}
    start = None
    if isinstance(meta.get("snippet_lines"), (list, tuple)) and meta["snippet_lines"]:
        start = meta["snippet_lines"][0]
    elif meta.get("section") == "code" or (meta.get("start_line") and meta.get("section") not in {"call_step"}):
        start = meta.get("start_line")
    if not isinstance(start, int) or start < 1:
        return []
    rows = text.splitlines()
    for index, row in enumerate(rows):
        match = _FENCE_OPEN.match(row.strip())
        if not match:
            continue
        fence = match.group(1)
        body: list[tuple[int, str]] = []
        for offset, line in enumerate(rows[index + 1 :]):
            if line.strip() == fence:
                return body
            body.append((start + offset, line))
        return body
    return []


def chunk_infos(pairs: Iterable[tuple[Any, Any]], only: set[str] | None = None) -> dict[str, ChunkInfo]:
    """``S#.#`` label -> ChunkInfo for (chunk, source) rows, optionally restricted to ``only``."""
    out: dict[str, ChunkInfo] = {}
    for chunk, source in pairs:
        ref = f"S{source.ordinal}.{chunk.chunk_index + 1}"
        if only is not None and ref not in only:
            continue
        meta = chunk.meta or {}
        out[ref] = ChunkInfo(
            ref=ref,
            text=chunk.text or "",
            path=meta.get("path"),
            section=meta.get("section") or "text",
            lines=source_lines(chunk.text or "", meta),
            symbol=meta.get("symbol"),
        )
    return out


# ----------------------------------------------------------------------------- helpers


def _clean(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


_CJK_PUNCT_GAP = re.compile(r"\s+([。，；：！？、）】」])")


def _strip_refs(text: str) -> tuple[str, list[str]]:
    refs = _REF.findall(text)
    return _CJK_PUNCT_GAP.sub(r"\1", re.sub(r"\s{2,}", " ", _REF.sub("", text))).strip(), refs


def symbol_variants(symbol: str) -> list[str]:
    """Searchable names for a symbol: ``utils.loss.ComputeLoss.__call__`` -> [full, ``__call__``, ``ComputeLoss``...]."""
    raw = re.sub(r"<[^<>]*>", "", symbol or "")  # template args
    raw = re.sub(r"\(.*$", "", raw).strip().strip("`")
    raw = raw.replace("()", "")
    if not raw:
        return []
    parts = [p for p in re.split(r"::|\.|->|#", raw) if p]
    out = [raw]
    if len(parts) >= 2:
        out.append(parts[-2] + "." + parts[-1])
        out.append(parts[-2] + "::" + parts[-1])
    if parts:
        out.append(parts[-1])
    # an expression such as `final_vector[--sz]` or `top_candidates`: its leading identifier
    head = _IDENT.match(raw)
    if head:
        out.append(head.group(0))
    seen: list[str] = []
    for item in out:
        item = item.strip()
        if len(item) >= 2 and item not in seen:
            seen.append(item)
    return seen


def _contains(text: str, name: str) -> bool:
    if not name:
        return False
    if re.fullmatch(r"[\w~]+", name):
        return re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", text) is not None
    return name in text


_DEF_HINT = re.compile(r"^\s*(def |async def |class |struct |template|virtual |static |inline |public |private |protected |fn |func |function )")


_LOOP_LINE = re.compile(r"^\s*(while|for|do)\b|\bwhile\s*\(")
_BRANCH_LINE = re.compile(r"^\s*(if|elif|else if|switch|case)\b|\?\s*[^:]+:|\bif\s*\(")


def _find_line(info: ChunkInfo, names: list[str], near: int | None, prefer: re.Pattern[str] | None = None) -> int | None:
    """Best real line in the chunk where one of ``names`` occurs.

    Loop/branch nodes prefer the ``while``/``if`` line that mentions the symbol; otherwise the
    line nearest to the model's line, then a definition, then the first occurrence.
    """
    if not info.lines:
        return None
    text_of = dict(info.lines)
    for name in names:
        hits = [n for n, line in info.lines if _contains(line, name)]
        if not hits:
            continue
        if prefer is not None:
            shaped = [n for n in hits if prefer.search(text_of[n]) and (near is None or abs(n - near) <= 20)]
            if shaped:
                return shaped[0] if near is None else min(shaped, key=lambda n: abs(n - near))
        if near is not None:
            close = [n for n in hits if abs(n - near) <= 3]
            if close:
                return min(close, key=lambda n: abs(n - near))
        defs = [
            n
            for n, line in info.lines
            if n in hits and (_DEF_HINT.match(line) or re.search(rf"{re.escape(name)}\s*\(", line) and line.rstrip().endswith(("{", ":", "(", ",")))
        ]
        if defs:
            return defs[0] if near is None else min(defs, key=lambda n: abs(n - near))
        return hits[0] if near is None else min(hits, key=lambda n: abs(n - near))
    return None


def _qualifier(symbol: str) -> str | None:
    parts = [p for p in re.split(r"::|\.|->|#", re.sub(r"<[^<>]*>|\(.*$", "", symbol or "")) if p]
    return parts[-2] if len(parts) >= 2 and parts[-2][:1].isupper() else None


def _same_symbol(a: str, b: str) -> bool:
    a, b = a.strip("` "), b.strip("` ")
    return a == b or a.endswith("." + b) or b.endswith("." + a) or a.endswith("::" + b) or b.endswith("::" + a)


def _path_matches(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    a, b = a.strip().lstrip("./"), b.strip().lstrip("./")
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def _parse_lines(value: Any) -> tuple[int | None, int | None]:
    if isinstance(value, (list, tuple)) and value:
        nums = [int(v) for v in value if isinstance(v, (int, float)) or (isinstance(v, str) and v.strip().isdigit())]
        if nums:
            return nums[0], nums[-1] if len(nums) > 1 else nums[0]
        return None, None
    if isinstance(value, (int, float)):
        return int(value), int(value)
    if isinstance(value, str):
        nums = [int(n) for n in re.findall(r"\d+", value)]
        if nums:
            return nums[0], nums[1] if len(nums) > 1 else nums[0]
    return None, None


def _snippet(info: ChunkInfo, start: int, end: int | None, focus: int) -> dict[str, Any]:
    first_n, last_n = info.span  # type: ignore[misc]
    s0 = max(first_n, start)
    stop = end if end is not None and end >= s0 else s0 + SNIPPET_LINES - 1
    s1 = min(last_n, stop, s0 + SNIPPET_LINES - 1)
    if s1 - s0 < 2:  # always show a little context
        s1 = min(last_n, s0 + 5)
    lines = [{"n": n, "t": t.rstrip()} for n, t in info.lines if s0 <= n <= s1]
    while lines and not lines[-1]["t"].strip():
        lines.pop()
    return {"ref": info.ref, "file": info.path, "start": s0, "end": lines[-1]["n"] if lines else s1, "focus": focus, "lines": lines}


# ----------------------------------------------------------------------------- validation


def _validate_node(raw: dict[str, Any], index: int, chunks: dict[str, ChunkInfo], issues: list[str]) -> dict[str, Any] | None:
    title = _clean(raw.get("title") or raw.get("label"), 40)
    symbol = _clean(raw.get("symbol"), 80).strip("`")
    if not title and not symbol:
        issues.append(f"node#{index}: 没有标题，已丢弃")
        return None
    node_id = _clean(raw.get("id"), 24) or f"n{index + 1}"
    kind = raw.get("kind") if raw.get("kind") in NODE_KINDS else ("branch" if raw.get("kind") == "decision" else "step")
    inferred = kind == "inferred" or bool(raw.get("inferred"))
    desc, desc_refs = _strip_refs(_clean(raw.get("desc") or raw.get("description"), 400))
    tip, tip_refs = _strip_refs(_clean(raw.get("debug_tip") or raw.get("tip"), 300))
    claimed = [r for r in [raw.get("ref"), *(raw.get("refs") or []), *desc_refs, *tip_refs] if isinstance(r, str)]
    claimed = [r.strip().strip("[]") for r in claimed]
    claimed = list(dict.fromkeys(r for r in claimed if r))
    unknown = [r for r in claimed if r not in chunks]
    if unknown:
        issues.append(f"{node_id}: 引用 {','.join(unknown[:4])} 不在本次来源中，已移除")
    cited = [r for r in claimed if r in chunks]
    file = _clean(raw.get("file") or raw.get("path"), 200) or None
    l0, l1 = _parse_lines(raw.get("lines") if raw.get("lines") is not None else raw.get("line"))
    names = symbol_variants(symbol)

    # 1. anchor: the chunk whose real lines contain the symbol (cited chunks first, then same file, then any)
    anchor: ChunkInfo | None = None
    line: int | None = None
    code_chunks = [chunks[r] for r in cited if chunks[r].lines]
    same_file = [c for c in chunks.values() if c.lines and c.ref not in cited and _path_matches(c.path, file)]
    others = [c for c in chunks.values() if c.lines and c.ref not in cited and c not in same_file]
    qualifier = _qualifier(symbol)
    prefer = _LOOP_LINE if kind == "loop" else _BRANCH_LINE if kind == "branch" else None

    def rank(c: ChunkInfo) -> tuple[int, int, int]:
        exact = 0 if (c.symbol and symbol and (_same_symbol(c.symbol, symbol))) else 1
        owner = 0 if (qualifier and _contains(c.text, qualifier)) else 1
        inside = 0 if (l0 and c.span and c.span[0] <= l0 <= c.span[1]) else 1
        return (exact, owner, inside)

    # a step the model itself marks as inferred is not visible in the fragments: never pin it to code
    if names and not inferred:
        for group in (code_chunks, same_file, others):
            ranked = sorted(group, key=rank)
            for info in ranked:
                found = _find_line(info, names, l0, prefer)
                if found is not None:
                    anchor, line = info, found
                    break
            if anchor:
                break
    elif not inferred and l0 is not None and (l1 is None or l1 - l0 <= 40):
        # no symbol (a block such as "邻接表遍历"): the cited line range itself must exist;
        # a whole-chunk range ("第 241-320 行区间") pins nothing, so it gets no snippet.
        for info in code_chunks + same_file:
            if info.span and info.span[0] <= l0 <= info.span[1] and (file is None or _path_matches(info.path, file)):
                anchor, line = info, l0
                break

    node: dict[str, Any] = {
        "id": node_id,
        "kind": kind,
        "title": title or symbol,
        "symbol": symbol or None,
        "file": None,
        "line_start": None,
        "line_end": None,
        "layer": None,
        "parent": _clean(raw.get("parent") or raw.get("caller"), 24) or None,
        "refs": [],
        "desc": desc,
        "debug_tip": tip or None,
        "inferred": inferred,
        "snippet": None,
    }
    if anchor is not None and line is not None:
        if cited and anchor.ref not in cited:
            issues.append(f"{node_id}: `{symbol}` 不在所引片段里，已改为 {anchor.ref}")
        if l0 is not None and not (anchor.span[0] <= l0 <= anchor.span[1]):  # type: ignore[index]
            issues.append(f"{node_id}: 行号 {l0} 不在 {anchor.ref} 的范围内，已改为 {line}")
        elif l0 is not None and abs(l0 - line) > 3:
            issues.append(f"{node_id}: 行号 {l0} 与 `{symbol}` 实际位置不符，已改为 {line}")
        end = l1 if (l1 is not None and line <= l1 <= line + 40) else None
        snippet = _snippet(anchor, line, end, line)
        node.update(
            file=anchor.path,
            line_start=line,
            line_end=max(line, min(end or snippet["end"], anchor.span[1])),  # type: ignore[index]
            layer=anchor.path,
            snippet=snippet,
        )
        refs = [anchor.ref]
    else:
        matched = next((c for c in chunks.values() if _path_matches(c.path, file)), None) if file else None
        node["file"] = matched.path if matched else None
        node["layer"] = node["file"]
        refs = []
        if symbol or not cited:
            if symbol and not inferred:
                issues.append(f"{node_id}: 来源里找不到 `{symbol}`，标为推断")
            node["inferred"] = True
            if kind == "step":
                node["kind"] = "inferred"
        else:
            # a described block without a symbol: kept on its citations, located only by file
            refs = [r for r in cited if node["file"] is None or _path_matches(chunks[r].path, node["file"]) or not chunks[r].path][:4]
            if not refs:
                node["inferred"] = True
                node["kind"] = "inferred" if kind == "step" else kind

    # 2. remaining citations must actually mention this node (symbol, its file, or its lines)
    for ref in cited:
        if ref in refs:
            continue
        info = chunks[ref]
        if qualifier:
            mentions = _contains(info.text, qualifier) and any(_contains(info.text, n) for n in names)
        else:
            mentions = any(_contains(info.text, n) for n in names) if names else False
        same = (
            node["line_start"] is not None
            and _path_matches(info.path, node["file"])
            and (not info.span or info.span[0] - 40 <= node["line_start"] <= info.span[1] + 40)
        )
        if mentions or same or (not names and not node["symbol"]):
            refs.append(ref)
        else:
            issues.append(f"{node_id}: {ref} 与 `{symbol or title}` 无关，已移除")
    node["refs"] = refs[:4]
    return node


def _validate_path(raw: dict[str, Any], index: int, chunks: dict[str, ChunkInfo], issues: list[str]) -> dict[str, Any] | None:
    raw_nodes = [n for n in (raw.get("nodes") or raw.get("steps") or []) if isinstance(n, dict)][:MAX_NODES]
    nodes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pos, item in enumerate(raw_nodes):
        node = _validate_node(item, pos, chunks, issues)
        if node is None:
            continue
        if node["id"] in seen:
            node["id"] = f"{node['id']}_{pos}"
        seen.add(node["id"])
        nodes.append(node)
    if not nodes:
        return None
    ids = [n["id"] for n in nodes]
    order = {nid: pos for pos, nid in enumerate(ids)}
    # parents must exist and come earlier (no cycles)
    for node in nodes:
        parent = node["parent"]
        if parent is not None and (parent not in order or order[parent] >= order[node["id"]]):
            node["parent"] = None
    edges: list[dict[str, Any]] = []
    keys: set[tuple[str, str, str]] = set()
    for item in raw.get("edges") or []:
        if not isinstance(item, dict):
            continue
        src = _clean(item.get("from") or item.get("source") or item.get("s"), 24)
        dst = _clean(item.get("to") or item.get("target") or item.get("t"), 24)
        if src not in order or dst not in order or src == dst:
            if src or dst:
                issues.append(f"边 {src}->{dst}: 端点不存在，已丢弃")
            continue
        kind = item.get("kind") if item.get("kind") in EDGE_KINDS else ("loop_back" if item.get("kind") == "loop" else "call")
        if kind != "loop_back" and order[dst] < order[src] and kind != "return":
            kind = "loop_back"
        label, _r = _strip_refs(_clean(item.get("label") or item.get("condition"), 40))
        key = (src, dst, kind)
        if key in keys:
            continue
        keys.add(key)
        edges.append({"from": src, "to": dst, "kind": kind, "label": label or None})
    # every node after the first must be reachable from something: chain the orphans
    incoming = {e["to"] for e in edges if e["kind"] != "loop_back"}
    for pos in range(1, len(nodes)):
        nid = ids[pos]
        if nid not in incoming:
            edges.append({"from": ids[pos - 1], "to": nid, "kind": "call", "label": None, "auto": True})
    # a loop node needs its body: nodes whose parent chain reaches it
    title = _clean(raw.get("title"), 40) or f"路径 {index + 1}"
    summary, sum_refs = _strip_refs(_clean(raw.get("summary"), 300))
    files = list(dict.fromkeys(n["file"] for n in nodes if n["file"]))
    stats = {
        "steps": len(nodes),
        "files": len(files),
        "loops": sum(1 for n in nodes if n["kind"] == "loop"),
        "branches": sum(1 for n in nodes if n["kind"] == "branch"),
        "inferred": sum(1 for n in nodes if n["inferred"]),
        "citations": len({r for n in nodes for r in n["refs"]}),
    }
    return {
        "id": _clean(raw.get("id"), 24) or f"p{index + 1}",
        "title": title,
        "summary": summary or None,
        "refs": [r for r in sum_refs if r in chunks][:4],
        "nodes": nodes,
        "edges": edges,
        "files": files,
        "stats": stats,
    }


def validate_graph(data: Any, chunks: dict[str, ChunkInfo], *, origin: str = "model") -> dict[str, Any] | None:
    """Validate a model-proposed graph; return the stored v2 graph or None when nothing survives."""
    if not isinstance(data, dict):
        return None
    issues: list[str] = []
    paths = []
    for index, raw in enumerate([p for p in (data.get("paths") or []) if isinstance(p, dict)][:MAX_PATHS]):
        path = _validate_path(raw, index, chunks, issues)
        if path is not None:
            paths.append(path)
    if not paths:
        return None
    ids = [p["id"] for p in paths]
    for pos, path in enumerate(paths):
        if ids.count(path["id"]) > 1:
            path["id"] = f"{path['id']}_{pos}"
    summary, refs = _strip_refs(_clean(data.get("summary"), 300))
    return {
        "version": GRAPH_VERSION,
        "origin": origin,
        "summary": summary or None,
        "refs": [r for r in refs if r in chunks][:4],
        "paths": paths,
        "issues": issues[:40],
    }


def parse_graph(text: str) -> Any:
    match = re.search(r"\{.*\}", text or "", flags=re.S)
    if not match:
        return None
    try:
        value, _repaired = load_lenient(match.group(0))
    except ValueError:
        return None
    return value


# ----------------------------------------------------------------------------- old notes


_PATH_HEAD = re.compile(r"^##\s*(?:路径[:：]\s*)?(.+?)\s*$")
_STEP_HEAD = re.compile(r"^\*\*\s*(\d{1,2})\s*[.、]\s*(.+?)\*\*\s*(.*)$")
_LOC = re.compile(r"([\w./-]+\.[A-Za-z]{1,5})\s*[:：]\s*(\d+)(?:\s*[-–~]\s*(\d+))?")


def _strip_md(text: str) -> str:
    text = _REF.sub("", text)
    text = re.sub(r"[*`]", "", text)
    return _CJK_PUNCT_GAP.sub(r"\1", re.sub(r"\s{2,}", " ", text)).strip()


def markdown_paths(content: str) -> list[dict[str, Any]]:
    """Linear step lists from a Markdown 调用路径导览 (``## 路径：…`` + ``**N. `sym`**（file:line）``)."""
    paths: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    step: dict[str, Any] | None = None
    in_fence = False
    for line in (content or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        head = _PATH_HEAD.match(stripped) if stripped.startswith("## ") else None
        if head:
            title = _strip_md(head.group(1))
            title = re.split(r"[（(]", title)[0].strip() or title
            current = {"title": title[:40], "nodes": []}
            paths.append(current)
            step = None
            continue
        if stripped.startswith("#"):
            step = None if not stripped.startswith("### ") or "逐步" not in stripped else step
            continue
        match = _STEP_HEAD.match(stripped)
        if match and current is not None:
            label = match.group(2)
            symbols = re.findall(r"`([^`]+)`", label)
            rest = match.group(3)
            loc = _LOC.search(rest) or _LOC.search(label)
            title = re.sub(r"<[^<>]*>", "", _strip_md(label)).strip()
            step = {
                "id": f"n{len(current['nodes']) + 1}",
                "title": title[:40],
                "symbol": symbols[0] if symbols else None,
                "file": loc.group(1) if loc else None,
                "lines": [int(loc.group(2)), int(loc.group(3) or loc.group(2))] if loc else None,
                "refs": _REF.findall(stripped),
                "desc": "",
                "kind": "step",
            }
            if "推断" in rest and not symbols:
                step["kind"] = "inferred"
            current["nodes"].append(step)
            continue
        if step is not None and stripped:
            step["refs"] += _REF.findall(stripped)
            if not step["desc"]:
                sentence = re.split(r"(?<=[。；])", _strip_md(stripped))[0]
                step["desc"] = sentence[:160]
            if "推断" in stripped and step["kind"] == "step" and len(step["refs"]) == 0:
                step["kind"] = "inferred"
    return [p for p in paths if p["nodes"]]


def fallback_graph(content: str, meta: dict[str, Any] | None, chunks: dict[str, ChunkInfo]) -> dict[str, Any] | None:
    """Chain graph for old notes: from the v1 ``meta.graph.steps`` when present, else from the Markdown."""
    meta = meta or {}
    md_paths = markdown_paths(content)
    raw_paths: list[dict[str, Any]] = []
    for pos, path in enumerate(((meta.get("graph") or {}).get("paths")) or []):
        steps = path.get("steps") or []
        md = md_paths[pos] if pos < len(md_paths) else None
        nodes = []
        for i, s in enumerate(steps):
            extra = md["nodes"][i] if md and i < len(md["nodes"]) else {}
            nodes.append(
                {
                    "id": f"n{i + 1}",
                    "title": s.get("title") or s.get("symbol"),
                    "symbol": s.get("symbol"),
                    "file": s.get("path"),
                    "lines": extra.get("lines"),
                    "refs": [r for r in [s.get("ref"), *(extra.get("refs") or [])] if r],
                    "desc": extra.get("desc") or "",
                    "kind": "step",
                }
            )
        raw_paths.append({"title": path.get("title"), "nodes": nodes})
    if not raw_paths:
        raw_paths = md_paths
    for path in raw_paths:
        if path["nodes"]:
            path["nodes"][0]["kind"] = "entry" if path["nodes"][0]["kind"] == "step" else path["nodes"][0]["kind"]
    graph = validate_graph({"paths": raw_paths}, chunks, origin="fallback")
    if graph:
        graph["fallback"] = "linear"
    return graph


# ----------------------------------------------------------------------------- prompt


INSTRUCTION = """把下面这份「调用路径导览」和来源片段整理成结构化调用图。只输出一个 JSON 对象，不要任何额外文字。
格式：
{"summary":"一句话结论：整体上这些路径在做什么、耗时/关键在哪（≤60 字）",
 "paths":[{"id":"p1","title":"路径名（≤12 字，如 查询 k 近邻）","summary":"这条路径一句话结论（≤60 字）",
   "nodes":[{"id":"n1","kind":"entry|step|branch|loop|inferred|output","title":"中文概念名（≤16 字，说清这一步干什么，不要只写函数名）",
     "symbol":"一个标识符：函数/方法/变量名，原样照抄片段里的写法（如 searchBaseLayerST、ComputeLoss.__call__），不要写表达式或整行代码","file":"文件路径（照抄片段）","lines":[起始行,结束行],
     "ref":"代码所在片段标签，如 S1.10","refs":["S1.10"],"parent":"调用它的节点 id；循环体内的节点写所在循环节点 id；顶层写 null",
     "desc":"1-2 句：输入 → 做什么 → 输出给谁","debug_tip":"可选：调试时在这里看什么（一句话）"}],
   "edges":[{"from":"n1","to":"n2","kind":"call|branch|loop_back|return","label":"分支条件 / 循环条件 / 返回什么（≤16 字，可空）"}]}]}
规则：
1. 最多 3 条路径；每条 5-14 个节点，按真实执行顺序排列；第一个节点 kind=entry，最终产出结果的节点 kind=output。
2. 每个节点必须能在片段里找到：symbol 必须原样出现在 ref 指向的片段中，lines 必须落在该片段标注的行号范围内（看片段头「第 a-b 行」或代码块所在行）。找不到依据的调用关系写 kind=inferred，并且不要编 lines。
3. 判断/分叉写 kind=branch，它的出边 kind=branch 且 label 写条件（如「可用」「不可用」「是」「否」）。
4. 循环写一个 kind=loop 的节点表示循环头（检查是否继续），循环体节点的 parent 写这个循环节点；循环体最后一个节点到循环节点画一条 kind=loop_back 的边（label 写「下一轮」之类）；循环节点到循环后的节点画一条 call 边，label 写退出条件。
5. 函数调用下钻时，被调函数节点的 parent 写调用它的节点；返回值回到上层用 kind=return 的边，label 写返回什么。
6. edges 要覆盖执行顺序：没有分叉时就是前一步指向后一步。
7. 标题、描述、条件都用简体中文，不写代码；不要输出 Markdown。"""


def graph_messages(system: str, guide_markdown: str, context: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": f"任务：{INSTRUCTION}\n\n已生成的调用路径导览（以它为准，补充结构）：\n{guide_markdown[:24_000]}"
            f"\n\n来源片段（只能引用这些标签）：\n{context}",
        },
    ]
