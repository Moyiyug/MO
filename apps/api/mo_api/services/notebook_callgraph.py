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

    @property
    def code(self) -> dict[int, str]:
        """Line number -> code with comments and docstrings blanked (cached)."""
        cached = self.__dict__.get("_code")
        if cached is None:
            cached = _code_view(self.lines, self.path)
            self.__dict__["_code"] = cached
        return cached


def _strip_comment(line: str, marker: str) -> str:
    """Cut a trailing comment that is not inside a string literal."""
    quote: str | None = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif line.startswith(marker, i):
            return line[:i].rstrip()
        i += 1
    return line


_PY_DOC = re.compile(r"""^[rRbBuUfF]{0,2}(\"\"\"|''')""")


def _code_view(lines: list[tuple[int, str]], path: str | None) -> dict[int, str]:
    """Blank docstrings and comments so a symbol named only in prose is not an anchor."""
    python = (path or "").endswith((".py", ".pyi", ".pyx"))
    out: dict[int, str] = {}
    open_doc: str | None = None
    in_block = False
    for number, line in lines:
        stripped = line.strip()
        if python:
            if open_doc:
                if open_doc in stripped:
                    open_doc = None
                out[number] = ""
                continue
            doc = _PY_DOC.match(stripped)
            if doc:
                quote = doc.group(1)
                rest = stripped[doc.end() :]
                if quote not in rest:
                    open_doc = quote
                out[number] = ""
                continue
            out[number] = _strip_comment(line, "#")
            continue
        text = line
        if in_block:
            if "*/" not in text:
                out[number] = ""
                continue
            text = text.split("*/", 1)[1]
            in_block = False
        while "/*" in text:
            before, after = text.split("/*", 1)
            if "*/" in after:
                text = before + after.split("*/", 1)[1]
            else:
                text, in_block = before, True
                break
        out[number] = _strip_comment(text, "//")
    return out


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
_RETURN_LINE = re.compile(r"^\s*(return|yield|co_return)\b")
_ASSIGN_LINE = re.compile(r"^\s*[\w.\[\]\s,*()]+?\s*(?:[-+*/|&%]|//|<<|>>)?=(?!=)")
_OUTPUT = "output"
_BRANCH_LINE = re.compile(r"^\s*(if|elif|else if|switch|case)\b|\?\s*[^:]+:|\bif\s*\(")


def _find_line(
    info: ChunkInfo,
    names: list[str],
    near: int | None,
    prefer: re.Pattern[str] | str | None = None,
    avoid: set[int] | None = None,
) -> int | None:
    """Best real *code* line in the chunk where one of ``names`` occurs (comments/docstrings never count).

    Loop/branch nodes prefer the ``while``/``if`` line that mentions the symbol; output nodes the
    ``return`` line, then an assignment; otherwise the line nearest to the model's line, then a
    definition, then the first occurrence. Lines already used by another step are avoided.
    """
    if not info.lines:
        return None
    code = info.code
    for name in names:
        hits = [n for n, _line in info.lines if _contains(code.get(n, ""), name)]
        if avoid:
            hits = [n for n in hits if n not in avoid] or hits
        if not hits:
            continue
        if prefer == _OUTPUT:
            for shape in (_RETURN_LINE, _ASSIGN_LINE):
                shaped = [n for n in hits if shape.search(code[n])]
                if shaped:
                    return shaped[-1] if near is None else min(shaped, key=lambda n: (abs(n - near), -n))
        elif prefer is not None:
            shaped = [n for n in hits if prefer.search(code[n]) and (near is None or abs(n - near) <= 20)]  # type: ignore[union-attr]
            if shaped:
                return shaped[0] if near is None else min(shaped, key=lambda n: abs(n - near))
        if near is not None:
            close = [n for n in hits if abs(n - near) <= 3]
            if close:
                return min(close, key=lambda n: abs(n - near))
        defs = [n for n in hits if _is_def(code[n], name)]
        if defs:
            return defs[0] if near is None else min(defs, key=lambda n: abs(n - near))
        return hits[0] if near is None else min(hits, key=lambda n: abs(n - near))
    return None


def _is_def(line: str, name: str | None = None) -> bool:
    if _DEF_HINT.match(line):
        return True
    if name and re.search(rf"{re.escape(name)}\s*\(", line) and line.rstrip().endswith(("{", ":", "(", ",")):
        return not re.match(r"^\s*(if|for|while|return|elif|switch)\b", line)
    return False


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


def _validate_node(
    raw: dict[str, Any],
    index: int,
    chunks: dict[str, ChunkInfo],
    issues: list[str],
    taken: dict[tuple[str | None, int], str] | None = None,
) -> dict[str, Any] | None:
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
    prefer: re.Pattern[str] | str | None = _LOOP_LINE if kind == "loop" else _BRANCH_LINE if kind == "branch" else _OUTPUT if kind == "output" else None
    taken = taken or {}

    def rank(c: ChunkInfo) -> tuple[int, int, int, int]:
        exact = 0 if (c.symbol and symbol and (_same_symbol(c.symbol, symbol))) else 1
        owner = 0 if (qualifier and _contains(c.text, qualifier)) else 1
        here = 0 if (file is None or _path_matches(c.path, file)) else 1
        inside = 0 if (l0 and c.span and c.span[0] <= l0 <= c.span[1]) else 1
        return (exact, owner, here, inside)

    tiny = bool(re.fullmatch(r"[A-Za-z_]", symbol or ""))

    # a step the model itself marks as inferred is not visible in the fragments: never pin it to code
    if names and not inferred:
        for group in (code_chunks, same_file, others):
            ranked = sorted(group, key=rank)
            for info in ranked:
                avoid = {line for (path, line) in taken if path == info.path}
                usable = names
                bare = re.split(r"::|\.|->|#", re.sub(r"<[^<>]*>|\(.*$", "", symbol))[-1]
                if qualifier and bare in _GENERIC_CALLEES and not (_contains(info.text, qualifier) or (info.symbol and qualifier in info.symbol)):
                    # `BaseModel.forward` must not land on some other class's `forward`
                    usable = [n for n in names if qualifier in n]
                found = _find_line(info, usable, l0, prefer, avoid) if usable else None
                if found is not None:
                    anchor, line = info, found
                    break
            if anchor:
                break
    if anchor is None and not names and not inferred and l0 is not None and (l1 is None or l1 - l0 <= 40):
        # no usable symbol (a block such as "邻接表遍历", or a one-letter name like `x`): the cited
        # lines must exist and hold code; a whole-chunk range pins nothing, so it gets no snippet.
        for info in code_chunks + same_file:
            if not (info.span and info.span[0] <= l0 <= info.span[1] and (file is None or _path_matches(info.path, file))):
                continue
            code = info.code
            window = [n for n, _t in info.lines if abs(n - l0) <= 8 and code.get(n, "").strip()]
            if tiny:  # `x`, `y`, `p`: only where that name really occurs, close to the given line
                window = [n for n in window if _contains(code[n], symbol)]
            if isinstance(prefer, re.Pattern):  # a loop/branch given only by lines: snap to its while/if line
                window = [n for n in window if prefer.search(code[n])] or ([] if tiny else window)
            elif prefer == _OUTPUT:
                window = (
                    [n for n in window if _RETURN_LINE.search(code[n])]
                    or [n for n in window if _ASSIGN_LINE.search(code[n])]
                    or window
                )
            window = [n for n in window if (info.path, n) not in taken] or window
            if not window:
                continue
            anchor, line = info, min(window, key=lambda n: (abs(n - l0), n))
            break

    if anchor is None and not inferred and symbol and isinstance(prefer, re.Pattern) and (tiny or not names or len(symbol) <= 2):
        for info in code_chunks + same_file:
            code = info.code
            shaped = [
                n for n, _t in info.lines
                if prefer.search(code.get(n, "")) and _contains(code.get(n, ""), symbol) and (info.path, n) not in taken
            ]
            if shaped:
                anchor, line = info, (min(shaped, key=lambda n: abs(n - l0)) if l0 is not None else shaped[0])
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


def _loop_blocks(info: ChunkInfo) -> list[tuple[int, int, str]]:
    """(head line, last body line, head code) for every ``for``/``while`` loop visible in the chunk."""
    code = info.code
    numbers = [n for n, _ in info.lines]
    python = (info.path or "").endswith((".py", ".pyi", ".pyx"))
    out: list[tuple[int, int, str]] = []
    for pos, n in enumerate(numbers):
        line = code.get(n, "")
        if python:
            head = re.match(r"^(\s*)(?:async\s+)?(for|while)\b.*:\s*$", line)
            if not head:
                continue
            indent = len(head.group(1).expandtabs())
            last = None
            for m in numbers[pos + 1 :]:
                body = code.get(m, "")
                if not body.strip():
                    continue
                if len(body) - len(body.lstrip()) <= indent:
                    break
                last = m
            if last is not None:
                out.append((n, last, line.strip()))
            continue
        if not re.match(r"^\s*(for|while)\s*\(", line) or line.rstrip().endswith(";"):
            continue
        depth, opened, last = 0, False, None
        for m in numbers[pos:]:
            body = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "", code.get(m, ""))
            if not opened and m != n and ";" in body and "{" not in body:
                last = m  # single-statement body
                break
            for ch in body:
                if ch == "{":
                    depth += 1
                    opened = True
                elif ch == "}":
                    depth -= 1
            if opened and depth <= 0:
                last = m
                break
        else:
            last = numbers[-1] if opened else None  # loop runs past the chunk end
        if last is not None and last > n:
            out.append((n, last, line.strip()))
    return out


def _ancestors(node_id: str, parent_of: dict[str, str | None]) -> list[str]:
    out: list[str] = []
    cur = parent_of.get(node_id)
    while cur is not None and cur not in out:
        out.append(cur)
        cur = parent_of.get(cur)
    return out


def _is_function_node(node: dict[str, Any], chunks: dict[str, ChunkInfo]) -> bool:
    snip = node.get("snippet")
    if not snip or node.get("line_start") is None or snip.get("ref") not in chunks:
        return False
    info = chunks[snip["ref"]]
    line = info.code.get(node["line_start"], "")
    return _is_def(line, (symbol_variants(node.get("symbol") or "") or [None])[-1]) or bool(
        re.match(r"^\s*(class|struct)\b", line)
    )


def _apply_source_loops(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], chunks: dict[str, ChunkInfo], issues: list[str]
) -> None:
    """Make loops visible in the real source explicit: loop head node, body parents, loop-back and exit edges."""
    blocks: dict[tuple[str, int], tuple[int, str, str]] = {}
    for node in nodes:
        snip = node.get("snippet")
        if not snip or snip.get("ref") not in chunks:
            continue
        info = chunks[snip["ref"]]
        for head, last, text in _loop_blocks(info):
            blocks.setdefault((info.path or "", head), (last, text, info.ref))
    for (path, head), (last, text, ref) in sorted(blocks.items(), key=lambda kv: kv[0][1] - kv[1][0]):
        loop = next((n for n in nodes if (n["file"] or "") == path and n["line_start"] == head), None)
        body = [
            n
            for n in nodes
            if n is not loop and (n["file"] or "") == path and n["line_start"] is not None and head < n["line_start"] <= last
        ]
        if loop is None and len(body) < 2:
            continue
        order = {n["id"]: pos for pos, n in enumerate(nodes)}
        if loop is not None and body and order[loop["id"]] > order[body[0]["id"]]:
            continue
        body_ids = {n["id"] for n in body}
        if loop is None:
            # the model already drew this loop but pinned it to a weak line (a declaration) or left it
            # inferred: re-anchor that node on the real loop head instead of adding a second loop
            parent_of = {n["id"]: n["parent"] for n in nodes}
            shared = None
            for cand_id in _ancestors(body[0]["id"], parent_of):
                cand = next(n for n in nodes if n["id"] == cand_id)
                if cand["id"] in body_ids:
                    continue
                if cand["kind"] == "loop" and all(cand["id"] in _ancestors(n["id"], parent_of) for n in body):
                    head_code = ""
                    if cand.get("snippet") and cand["snippet"]["ref"] in chunks and cand["line_start"] is not None:
                        head_code = chunks[cand["snippet"]["ref"]].code.get(cand["line_start"], "")
                    if not _LOOP_LINE.search(head_code) and (cand["file"] in (None, path) or not cand["file"]):
                        shared = cand
                    break
            if shared is not None:
                info = chunks[ref]
                shared.update(
                    file=info.path, line_start=head, line_end=last, layer=info.path, inferred=False,
                    snippet=_snippet(info, head, None, head), refs=list(dict.fromkeys([ref, *shared["refs"]]))[:4],
                )
                issues.append(f"{shared['id']}: 循环头改到源码第 {head} 行")
                loop = shared
        if loop is None:
            first = body[0]
            info = chunks[ref]
            loop_id = f"loop{head}"
            while loop_id in order:
                loop_id += "_"
            parent = first["parent"] if first["parent"] not in body_ids else None
            loop = {
                "id": loop_id,
                "kind": "loop",
                "title": "循环",  # named after its body by name_source_loops()
                "symbol": None,
                "file": info.path,
                "line_start": head,
                "line_end": last,
                "layer": info.path,
                "parent": parent,
                "refs": [ref],
                "desc": f"源码第 {head}-{last} 行是一个循环，下面几步在每一轮里执行。",
                "debug_tip": None,
                "inferred": False,
                "snippet": _snippet(info, head, None, head),
                "source_loop": True,
            }
            nodes.insert(order[first["id"]], loop)
            for edge in edges:
                if edge["to"] == first["id"] and edge["from"] not in body_ids:
                    edge["to"] = loop_id
            edges.append({"from": loop_id, "to": first["id"], "kind": "call", "label": None, "auto": True})
            issues.append(f"{first['id']}: 源码第 {head} 行的循环未标出，已补循环节点 {loop_id}")
        elif loop["kind"] in ("step", "inferred", "entry"):
            if loop["kind"] != "entry":
                loop["kind"] = "loop"
        for node in body:
            if node["parent"] not in body_ids:
                node["parent"] = loop["id"]
        parent_of = {n["id"]: n["parent"] for n in nodes}
        inside = {n["id"] for n in nodes if loop["id"] in _ancestors(n["id"], parent_of)}
        if not inside:
            continue
        order = {n["id"]: pos for pos, n in enumerate(nodes)}
        if not any(e["kind"] == "loop_back" and e["to"] == loop["id"] for e in edges):
            tail = max((n for n in body if n["id"] in inside), key=lambda n: order[n["id"]], default=None)
            if tail is not None:
                edges.append({"from": tail["id"], "to": loop["id"], "kind": "loop_back", "label": "下一轮", "auto": True})
        after = [n for n in nodes[order[loop["id"]] + 1 :] if n["id"] not in inside]
        exits = [e for e in edges if e["from"] in inside and e["to"] not in inside and e["to"] != loop["id"] and e["kind"] == "call"]
        for edge in exits:
            edge["from"] = loop["id"]
            edge["label"] = edge["label"] or "循环结束"
        if not exits and after and not any(e["from"] == loop["id"] and e["to"] not in inside for e in edges):
            edges.append({"from": loop["id"], "to": after[0]["id"], "kind": "call", "label": "循环结束", "auto": True})


def _check_returns(nodes: list[dict[str, Any]], edges: list[dict[str, Any]], chunks: dict[str, ChunkInfo], issues: list[str]) -> list[dict[str, Any]]:
    """A return edge must go back to the caller of the function it leaves."""
    by_id = {n["id"]: n for n in nodes}
    parent_of = {n["id"]: n["parent"] for n in nodes}
    order = {n["id"]: pos for pos, n in enumerate(nodes)}
    out: list[dict[str, Any]] = []
    for edge in edges:
        if edge["kind"] != "return":
            out.append(edge)
            continue
        src, dst = edge["from"], edge["to"]
        if by_id[src]["kind"] in ("branch", "loop"):
            issues.append(f"边 {src}->{dst}: 判断/循环节点不会 return，已移除")
            continue
        chain = [src, *_ancestors(src, parent_of)]
        function = next((nid for nid in chain if _is_function_node(by_id[nid], chunks)), None)
        if function is None:  # unanchored: trust the nearest structure the model gave
            function = src
        callers = _ancestors(function, parent_of)
        caller = next((c for c in callers if by_id[c]["kind"] not in ("branch",)), None)
        if caller is None:
            if order[dst] > order[src]:
                edge = {**edge, "kind": "call"}
                issues.append(f"边 {src}->{dst}: 没有调用方可返回，改为顺序边")
                out.append(edge)
            else:
                issues.append(f"边 {src}->{dst}: 没有调用方可返回，已移除")
            continue
        if dst != caller:
            issues.append(f"边 {src}->{dst}: 返回边应回到调用方 {caller}，已改")
            edge = {**edge, "to": caller}
        if by_id[caller]["kind"] == "loop":
            edge = {**edge, "kind": "loop_back"}
        if edge["from"] != edge["to"]:
            out.append(edge)
    keys: set[tuple[str, str, str]] = set()
    unique = []
    for edge in out:
        key = (edge["from"], edge["to"], edge["kind"])
        if key not in keys:
            keys.add(key)
            unique.append(edge)
    return unique


_GENERIC_CALLEES = {"forward", "__call__", "__init__", "run", "call", "main", "apply", "process"}


def _callee_names(node: dict[str, Any]) -> list[str]:
    symbol = node.get("symbol") or ""
    names = []
    qualifier = _qualifier(symbol)
    if qualifier:
        names.append(qualifier)
    parts = [p for p in re.split(r"::|\.|->|#", re.sub(r"<[^<>]*>|\(.*$", "", symbol)) if p]
    if parts and parts[-1] not in _GENERIC_CALLEES:
        names.append(parts[-1])
    return names


def _code_text(info: ChunkInfo | None) -> str:
    if info is None:
        return ""
    return "\n".join(info.code.values()) if info.lines else ""


def _inside_function(stmt: dict[str, Any], func: dict[str, Any], chunks: dict[str, ChunkInfo]) -> bool:
    """Is a statement node really in the body of ``func`` (same file, after its def, no other def in between)?"""
    if not _path_matches(stmt["file"], func["file"]) or stmt["line_start"] <= func["line_start"]:
        return False
    info = chunks.get(stmt["snippet"]["ref"])
    finfo = chunks.get(func["snippet"]["ref"])
    if info is None or finfo is None:
        return True
    def_line = finfo.code.get(func["line_start"], "")
    indent = len(def_line) - len(def_line.lstrip())
    for n, _t in info.lines:
        if func["line_start"] < n < stmt["line_start"]:
            code = info.code.get(n, "")
            if code.strip() and len(code) - len(code.lstrip()) <= indent and re.match(r"^\s*(def|async def|class|struct)\b", code):
                return False
    return True


def entry_conflicts(
    graph: dict[str, Any] | None, chunks: dict[str, ChunkInfo], files: dict[str, str] | None = None
) -> list[dict[str, str]]:
    """Call structure the source does not support.

    * a call edge into a function in another file whose name the caller's *code* never mentions
      (how a hub ``AutoShape`` wrapper gets stitched under ``detect.py``'s ``run()``);
    * a statement placed under a function it is not inside of.
    """
    found: list[dict[str, str]] = []
    for path in (graph or {}).get("paths") or []:
        by_id = {n["id"]: n for n in path["nodes"]}
        parent_of = {n["id"]: n["parent"] for n in path["nodes"]}
        for edge in path["edges"]:
            if edge["kind"] != "call" or edge.get("auto"):
                continue
            src, dst = by_id.get(edge["from"]), by_id.get(edge["to"])
            if not src or not dst or not src.get("snippet") or not dst.get("snippet"):
                continue
            if _path_matches(src["file"], dst["file"]) or not _is_function_node(dst, chunks):
                continue
            names = _callee_names(dst)
            if not names:
                continue
            # the caller's code is every excerpt of its file, not only the chunk its snippet sits in:
            # a function body often continues in the next window
            caller_refs = [r for r, c in chunks.items() if c.lines and _path_matches(c.path, src["file"])]
            caller_code = "\n".join(_code_text(chunks.get(r)) for r in dict.fromkeys([src["snippet"]["ref"], *src["refs"], *caller_refs]))
            if any(_contains(caller_code, n) for n in names):
                continue
            body = _full_body(files, src)
            if body is not None:
                if any(_contains(body, n) for n in names):
                    continue  # the call is there, just past the excerpt window
            elif _caller_truncated(src, chunks):
                continue  # the call may well be in the part of the body the excerpts do not show
            found.append(
                {
                    "path": path["id"],
                    "from": src["id"],
                    "to": dst["id"],
                    "text": f"{path['title']}：{src['id']}「{src['title']}」的代码里没有调用 `{dst['symbol']}`（也没有提到 {'/'.join(names)}），"
                    f"{dst['id']} 像是另一个入口，不应接在这条路径里",
                }
            )
        for node in path["nodes"]:
            if not node.get("snippet") or node["line_start"] is None or _is_function_node(node, chunks):
                continue
            func = next(
                (by_id[a] for a in _ancestors(node["id"], parent_of) if _is_function_node(by_id[a], chunks)),
                None,
            )
            if func is None or not _path_matches(func["file"], node["file"]) and node["kind"] not in ("branch", "loop"):
                continue
            if _inside_function(node, func, chunks):
                continue
            parent = node["parent"]
            found.append(
                {
                    "path": path["id"],
                    "from": parent or func["id"],
                    "to": node["id"],
                    "text": f"{path['title']}：{node['id']}「{node['title']}」在 {node['file']}:{node['line_start']}，"
                    f"不在 {func['id']} `{func['symbol']}` 的函数体里，挂错了调用方",
                }
            )
    return found


def mark_conflicts(graph: dict[str, Any], conflicts: list[dict[str, str]]) -> None:
    """Keep unverifiable call edges but draw them dashed, with the reason in issues."""
    for item in conflicts:
        for path in graph["paths"]:
            if path["id"] != item["path"]:
                continue
            for edge in path["edges"]:
                if edge["from"] == item["from"] and edge["to"] == item["to"] and edge["kind"] != "loop_back":
                    edge["inferred"] = True
        graph["issues"] = [*graph.get("issues", []), item["text"]][:40]


def _validate_path(raw: dict[str, Any], index: int, chunks: dict[str, ChunkInfo], issues: list[str]) -> dict[str, Any] | None:
    raw_nodes = [n for n in (raw.get("nodes") or raw.get("steps") or []) if isinstance(n, dict)][:MAX_NODES]
    nodes: list[dict[str, Any]] = []
    seen: set[str] = set()
    taken: dict[tuple[str | None, int], str] = {}
    merged: dict[str, str] = {}
    for pos, item in enumerate(raw_nodes):
        node = _validate_node(item, pos, chunks, issues, taken)
        if node is None:
            continue
        if node["id"] in seen:
            node["id"] = f"{node['id']}_{pos}"
        where = (node["file"], node["line_start"]) if node["line_start"] is not None else None
        if where is not None and where in taken:
            # two steps on the same source line are one step
            keep = taken[where]
            merged[node["id"]] = keep
            if node["kind"] == "output":
                next(n for n in nodes if n["id"] == keep)["kind"] = "output"
            issues.append(f"{node['id']}: 与 {keep} 指向同一行（{node['file']}:{node['line_start']}），已合并")
            continue
        if where is not None:
            taken[where] = node["id"]
        seen.add(node["id"])
        nodes.append(node)
    if not nodes:
        return None
    ids = [n["id"] for n in nodes]
    order = {nid: pos for pos, nid in enumerate(ids)}
    # parents must exist and come earlier (no cycles); merged steps hand over to the kept one
    for node in nodes:
        parent = merged.get(node["parent"], node["parent"]) if node["parent"] else None
        node["parent"] = parent if parent in order and order[parent] < order[node["id"]] else None
    edges: list[dict[str, Any]] = []
    keys: set[tuple[str, str, str]] = set()
    for item in raw.get("edges") or []:
        if not isinstance(item, dict):
            continue
        src = _clean(item.get("from") or item.get("source") or item.get("s"), 24)
        dst = _clean(item.get("to") or item.get("target") or item.get("t"), 24)
        src, dst = merged.get(src, src), merged.get(dst, dst)
        if src not in order or dst not in order or src == dst:
            if (src or dst) and src != dst:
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
    _apply_source_loops(nodes, edges, chunks, issues)
    edges = _check_returns(nodes, edges, chunks, issues)
    ids = [n["id"] for n in nodes]
    # every node after the first must be reachable from something: chain the orphans
    incoming = {e["to"] for e in edges if e["kind"] != "loop_back"}
    for pos in range(1, len(nodes)):
        nid = ids[pos]
        if nid not in incoming:
            edges.append({"from": ids[pos - 1], "to": nid, "kind": "call", "label": None, "auto": True})
    if not any(n["kind"] == "entry" for n in nodes) and nodes[0]["kind"] in ("step", "output"):
        nodes[0]["kind"] = "entry"
    if not any(n["kind"] == "output" for n in nodes) and len(nodes) > 1 and nodes[-1]["kind"] in ("step",):
        nodes[-1]["kind"] = "output"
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
    # a path that is mostly guesswork (signatures only, nothing in the sources) adds noise, not insight
    solid = [p for p in paths if not (p["stats"]["steps"] >= 3 and p["stats"]["inferred"] / p["stats"]["steps"] > 0.6)]
    if solid and len(solid) < len(paths):
        for p in paths:
            if p not in solid:
                issues.append(f"路径「{p['title']}」{p['stats']['inferred']}/{p['stats']['steps']} 步来源里找不到，已去掉")
        paths = solid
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
            rest = match.group(3)
            symbols = re.findall(r"`([^`]+)`", label) or re.findall(r"`([^`]+)`", rest)
            loc = _LOC.search(rest) or _LOC.search(label)
            named = re.sub(r"`[^`]*`", "", label)
            title = re.sub(r"<[^<>]*>", "", _strip_md(named if len(_CJK.findall(named)) >= 2 else label)).strip(" ·:：-")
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
   "nodes":[{"id":"n1","kind":"entry|step|branch|loop|inferred|output","title":"中文动作名（4-12 字，动词开头，说清这一步干什么，如「按 M 剪枝候选」「计算候选距离」；不能写函数名、变量名或代码，标识符只写在 symbol 里）",
     "symbol":"一个标识符：函数/方法/变量名，原样照抄片段里的写法（如 searchBaseLayerST、ComputeLoss.__call__），不要写表达式或整行代码","file":"文件路径（照抄片段）","lines":[起始行,结束行],
     "ref":"代码所在片段标签，如 S1.10","refs":["S1.10"],"parent":"调用它的节点 id；循环体内的节点写所在循环节点 id；顶层写 null",
     "desc":"1-2 句：输入 → 做什么 → 输出给谁","debug_tip":"可选：调试时在这里看什么（一句话）"}],
   "edges":[{"from":"n1","to":"n2","kind":"call|branch|loop_back|return","label":"分支条件 / 循环条件 / 返回什么（≤16 字，可空）"}]}]}
规则：
1. 最多 3 条路径；每条 5-14 个节点，按真实执行顺序排列；第一个节点 kind=entry，最终产出结果的节点 kind=output。
   每条路径只有一个入口，路径里每个函数都必须是被上一层在片段代码里真实调用到的；两个不同的公开入口（例如命令行脚本的 run() 与 hub/封装类的 forward）不要拼进同一条路径，分成两条路径。
2. 每个节点必须能在片段里找到：symbol 必须原样出现在 ref 指向的片段中，lines 必须落在该片段标注的行号范围内（看片段头「第 a-b 行」或代码块所在行）。找不到依据的调用关系写 kind=inferred，并且不要编 lines。
3. 判断/分叉写 kind=branch，它的出边 kind=branch 且 label 写条件（如「可用」「不可用」「是」「否」）。
4. 循环写一个 kind=loop 的节点表示循环头（检查是否继续），循环体节点的 parent 写这个循环节点；循环体最后一个节点到循环节点画一条 kind=loop_back 的边（label 写「下一轮」之类）；循环节点到循环后的节点画一条 call 边，label 写退出条件。
5. 函数调用下钻时，被调函数节点的 parent 写调用它的节点；返回值回到上层用 kind=return 的边，只能回到直接调用方（parent 链上最近的函数节点），label 写返回什么。
   output 节点的 lines 指向真正产出结果的 return 行或赋值行，不要指向文档字符串或注释；不同节点不要指向同一行。
6. edges 要覆盖执行顺序：没有分叉时就是前一步指向后一步。
7. 标题、描述、条件都用简体中文，不写代码；不要输出 Markdown。
8. 路径的入口和主干以「源码静态骨架」为准（见下），节点 id 按执行顺序写 n1、n2…，路径 id 写 p1、p2…。"""


def graph_messages(system: str, guide_markdown: str, context: str, skeleton: str = "") -> list[dict[str, str]]:
    extra = f"\n\n{skeleton}" if skeleton else ""
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            # Sources first: the same system + excerpts prefix as the guide pass, so this second
            # pass reuses its prompt cache; the task, the (deterministic) skeleton and the guide follow.
            "content": f"来源片段（只能引用这些标签）：\n{context}"
            f"\n\n任务：{INSTRUCTION}{extra}\n\n已生成的调用路径导览（以它为准，补充结构）：\n{guide_markdown[:24_000]}",
        },
    ]


def repair_messages(messages: list[dict[str, str]], raw: str, conflicts: list[dict[str, str]]) -> list[dict[str, str]]:
    """Second try after the validator found call structure the source does not support."""
    problems = "\n".join(f"- {item['text']}" for item in conflicts[:8])
    return [
        *messages,
        {"role": "assistant", "content": (raw or "")[:16_000]},
        {
            "role": "user",
            "content": "对照源码核对后发现这些调用关系不成立：\n"
            + problems
            + "\n请只修这些地方，其余节点、路径名和顺序保持不变，重新输出完整 JSON（格式同上）：\n"
            "1. 「像是另一个入口」：把那个函数及只属于它的步骤从这条路径里移走——单独成一条以它为入口的路径（总数仍不超过 3 条），"
            "或直接删掉；原路径从入口到产出的主干要保留，不要缩成单个函数内部的细节。\n"
            "2. 「挂错了调用方」：把该步骤的 parent 改成它真正所在的函数节点；那个函数不在路径里就删掉这一步。\n只输出 JSON。",
        },
    ]


# ----------------------------------------------------------------------------- static skeleton
#
# Stability: the model used to pick a different set of entries/paths on every run. The skeleton
# is a deterministic static reading of the very excerpts the model sees (function definitions
# and the calls inside their bodies), ranked the same way every time. Both passes are told to
# follow its candidate order, and the validated graph is put into the same canonical order.

SKELETON_CANDIDATES = 5
SKELETON_CHAIN = 9
_CALL = re.compile(r"(?<![\w$])([A-Za-z_]\w*)\s*(?:\(|<<<)")  # f(...) and CUDA kernel launches f<<<...>>>(...)
_PY_DEF = re.compile(r"^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(")
_PY_CLASS = re.compile(r"^(\s*)class\s+([A-Za-z_]\w*)\b")
_C_DEF = re.compile(
    r"^\s*(?:template\s*<[^>]*>\s*)?(?:(?:static|inline|virtual|extern|explicit|constexpr|const|unsigned|signed|struct|enum|__global__|__device__|__host__)\s+)*"
    r"(?P<ret>[A-Za-z_][\w:<>,\s\*&]*?[\s\*&]+)?(?P<name>(?:[A-Za-z_]\w*::)*~?[A-Za-z_]\w*)\s*\((?P<args>[^;]*)$"
)
_NOT_CALLS = {
    "if", "for", "while", "switch", "return", "sizeof", "catch", "elif", "and", "or", "not", "in", "print",
    "len", "range", "int", "float", "str", "list", "dict", "tuple", "set", "isinstance", "super", "assert",
    "static_cast", "reinterpret_cast", "const_cast", "dynamic_cast", "decltype", "defined", "throw", "new",
    "delete", "typeid", "alignof", "lambda", "with", "except", "def", "class", "struct", "else", "do",
}
_ENTRY_HINT = re.compile(
    r"(?i)^(main|run|train|detect|predict|infer|inference|forward|__call__|search\w*|query\w*|add\w*|insert\w*|"
    r"build\w*|fit|encode|decode|generate|load\w*|init\w*|step|update)$"
)


_ACCESSOR = re.compile(r"(?i)^(get|set|is|has|read|write|save|load|print|free|check|to|from|dump|show|log)(_|[A-Z]|$)")
# platform probes and SIMD kernels: big bodies, but a reader wants the algorithm that uses them
_LOWLEVEL = re.compile(r"(?i)(avx|sse\d|simd|neon|cpuid|xgetbv|capable|intrin)")


@dataclass
class _Def:
    name: str  # bare name
    qual: str  # Class.name / Class::name when known
    file: str
    line: int
    end: int
    ref: str
    order: int  # first-seen order of the file in the excerpts, then line
    calls: list[tuple[int, str]] = field(default_factory=list)


def _file_lines(chunks: dict[str, ChunkInfo]) -> dict[str, dict[int, tuple[str, str]]]:
    """path -> line -> (code view, ref of the chunk that shows it); overlapping windows merge."""
    out: dict[str, dict[int, tuple[str, str]]] = {}
    for ref in sorted(chunks, key=_ref_key):
        info = chunks[ref]
        if not info.lines or not info.path:
            continue
        lines = out.setdefault(info.path, {})
        code = info.code
        for n, _t in info.lines:
            lines.setdefault(n, (code.get(n, ""), ref))
    return out


def _ref_key(ref: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", ref)) or (0,)


def _c_def_name(code: str, lines: dict[int, tuple[str, str]], n: int) -> str | None:
    stripped = code.strip()
    if not stripped or stripped.endswith(";") or stripped.startswith(("#", "return", "else", "}", "//", "*", "case ")):
        return None
    m = _C_DEF.match(code)
    if not m:
        return None
    name, ret = m.group("name"), (m.group("ret") or "").strip()
    bare = name.split("::")[-1]
    if bare in _NOT_CALLS or "=" in code.split("(")[0] or "." in code.split("(")[0] or "->" in code.split("(")[0]:
        return None
    if not ret and "::" not in name:
        # the return type may sit on the line(s) above: `std::priority_queue<...>` / `template <...>`
        prev = next((lines[k][0].strip() for k in range(n - 1, n - 4, -1) if lines.get(k, ("", ""))[0].strip()), "")
        if not prev or prev.endswith((";", "{", "}", ")", ",", ":")) or prev.startswith(("#", "return", "//")) or "=" in prev:
            return None  # a bare `foo(x)` statement, not a definition
    if ret.split()[:1] and ret.split()[0] in {"return", "else", "new", "delete", "throw"}:
        return None
    # the body must open on this line or within the next few lines (multi-line signatures)
    for k in range(n, n + 6):
        text = lines.get(k, ("", ""))[0]
        if k > n and text.strip().endswith(";") and "{" not in text:
            return None
        if "{" in text:
            return name
        if k > n and not text.strip() and k > n + 1:
            break
    return None


def _defs(chunks: dict[str, ChunkInfo]) -> list[_Def]:
    files = _file_lines(chunks)
    order_of = {path: pos for pos, path in enumerate(files)}
    out: list[_Def] = []
    for path, lines in files.items():
        numbers = sorted(lines)
        python = path.endswith((".py", ".pyi", ".pyx"))
        classes: list[tuple[int, str]] = []  # (indent, name) stack
        for pos, n in enumerate(numbers):
            code, ref = lines[n]
            if not code.strip():
                continue
            if python:
                indent = len(code) - len(code.lstrip())
                classes = [c for c in classes if c[0] < indent]
                cm = _PY_CLASS.match(code)
                if cm:
                    classes.append((indent, cm.group(2)))
                    continue
                dm = _PY_DEF.match(code)
                if not dm:
                    continue
                name = dm.group(2)
                end = n
                for m in numbers[pos + 1 :]:
                    if m != end + 1 and m - end > 1:
                        break  # gap in the excerpts: the body continues somewhere we cannot see
                    body = lines[m][0]
                    if body.strip() and len(body) - len(body.lstrip()) <= indent:
                        break
                    end = m
                owner = classes[-1][1] if classes else None
                out.append(_Def(name, f"{owner}.{name}" if owner else name, path, n, end, ref, order_of[path] * 100_000 + n))
                continue
            name = _c_def_name(code, lines, n)
            if not name:
                continue
            depth, opened, end = 0, False, n
            for m in numbers[pos:]:
                if m != n and m - end > 1:
                    break
                text = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "", lines[m][0])
                for ch in text:
                    if ch == "{":
                        depth += 1
                        opened = True
                    elif ch == "}":
                        depth -= 1
                end = m
                if opened and depth <= 0:
                    break
            bare = name.split("::")[-1]
            out.append(_Def(bare, name, path, n, end, ref, order_of[path] * 100_000 + n))
    # calls inside each body (nested defs own their own lines)
    for d in out:
        lines = files[d.file]
        inner = [o for o in out if o is not d and o.file == d.file and d.line < o.line <= d.end]
        for n in sorted(lines):
            if not d.line < n <= d.end or any(o.line <= n <= o.end for o in inner):
                continue
            for m in _CALL.finditer(lines[n][0]):
                name = m.group(1)
                if name not in _NOT_CALLS and name != d.name:
                    d.calls.append((n, name))
    return out


def static_skeleton(chunks: dict[str, ChunkInfo], ingest_paths: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Deterministic candidate paths: [{id, entry, file, line, ref, chain:[{symbol,file,line,ref,depth}]}].

    Ingest-time call paths (static analysis of the whole repo, already pinned as call_path
    chunks) come first; then entries found in the excerpts, ranked by how much of the excerpted
    code they reach. Same chunks in, same skeleton out.
    """
    defs = _defs(chunks)
    by_name: dict[str, list[_Def]] = {}
    for d in sorted(defs, key=lambda x: x.order):
        by_name.setdefault(d.name, []).append(d)

    def callee(d: _Def, name: str) -> _Def | None:
        cands = by_name.get(name) or []
        if not cands:
            return None
        same = [c for c in cands if c.file == d.file]
        return (same or cands)[0]

    def children(d: _Def) -> list[_Def]:
        seen: list[_Def] = []
        for _n, name in sorted(d.calls):
            c = callee(d, name)
            if c is not None and c is not d and c not in seen:
                seen.append(c)
        return seen

    def reach(d: _Def, depth: int = 3) -> set[int]:
        out: set[int] = set()
        frontier = [d]
        for _ in range(depth):
            nxt = []
            for f in frontier:
                for c in children(f):
                    if id(c) not in out and c is not d:
                        out.add(id(c))
                        nxt.append(c)
            frontier = nxt
        return out

    def chain(d: _Def) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        seen: set[int] = set()

        def walk(f: _Def, depth: int) -> None:
            if len(items) >= SKELETON_CHAIN or id(f) in seen or depth > 3:
                return
            seen.add(id(f))
            items.append({"symbol": f.qual, "file": f.file, "line": f.line, "ref": f.ref, "depth": depth})
            for c in children(f):
                walk(c, depth + 1)

        walk(d, 0)
        return items

    candidates: list[dict[str, Any]] = []
    ingest_defs: set[int] = set()
    for path in ingest_paths or []:
        steps = [s for s in path.get("steps") or [] if s.get("symbol")]
        if len(steps) < 2:
            continue
        items = []
        for s in steps[:SKELETON_CHAIN]:
            bare = re.split(r"::|\.", str(s["symbol"]))[-1]
            owner = _qualifier(str(s["symbol"]))
            same = [d for d in by_name.get(bare, []) if _path_matches(d.file, s.get("path"))]
            hit = (
                next((d for d in same if s.get("ref") and d.ref == s.get("ref")), None)
                or next((d for d in same if owner and d.qual.endswith(f"{owner}.{bare}")), None)
                or (same[0] if same else None)
            )
            if hit is not None:
                ingest_defs.add(id(hit))
            items.append(
                {
                    "symbol": ".".join(str(s["symbol"]).split(".")[-2:]) if "." in str(s["symbol"]) else str(s["symbol"]),
                    "file": s.get("path"),
                    "line": hit.line if hit else None,
                    "ref": s.get("ref") or (hit.ref if hit else None),
                    "depth": 0 if not items else 1,
                }
            )
        candidates.append({"entry": items[0]["symbol"], "title": path.get("title"), "chain": items, "origin": "ingest"})

    called: dict[int, int] = {}
    for d in defs:
        for c in children(d):
            called[id(c)] = called.get(id(c), 0) + 1
    size = {id(d): d.end - d.line + 1 for d in defs}
    scored = []
    min_reach = 2  # an entry must drive at least two excerpted functions to anchor a path
    for d in defs:
        r = reach(d)
        if len(r) < min_reach:
            continue
        # how much real code the entry drives (body lines of itself + what it reaches), so a
        # search/insert routine outranks an I/O helper that calls four one-line getters
        weight = size[id(d)] + sum(size[x] for x in r)
        if _ENTRY_HINT.match(d.name):
            weight *= 1.5
        if _ACCESSOR.match(d.name):
            weight *= 0.5
        if _LOWLEVEL.search(d.name):
            weight *= 0.3
        scored.append(((-weight, called.get(id(d), 0), d.order), d, r))
    scored.sort(key=lambda x: x[0])
    covered: set[int] = set(ingest_defs)
    taken_entries = {c["entry"].split(".")[-1].split("::")[-1] for c in candidates}
    for _key, d, r in scored:
        if len(candidates) >= SKELETON_CANDIDATES:
            break
        if d.name in taken_entries or id(d) in covered:
            continue  # already inside a stronger candidate's reach
        if r and len(r - covered) < max(min_reach, len(r) // 2):
            continue
        candidates.append({"entry": d.qual, "title": None, "chain": chain(d), "origin": "static"})
        covered |= r | {id(d)}
        taken_entries.add(d.name)
    for pos, cand in enumerate(candidates):
        cand["id"] = f"C{pos + 1}"
        first = cand["chain"][0]
        cand.update(file=first.get("file"), line=first.get("line"), ref=first.get("ref"))
    return candidates


def skeleton_text(skeleton: list[dict[str, Any]]) -> str:
    """Stable prompt rendering of the skeleton (empty when nothing was found)."""
    if not skeleton:
        return ""
    rows = [
        "源码静态骨架（程序从上面的片段里解析函数定义与调用关系得到；同一组来源每次都一样）：",
    ]
    for cand in skeleton:
        head = f"{cand['id']} 入口 `{cand['entry']}`"
        if cand.get("title"):
            head += f"（已有调用路径「{cand['title']}」）"
        rows.append(head)
        for item in cand["chain"]:
            where = item.get("file") or ""
            if item.get("line"):
                where += f":{item['line']}"
            ref = f" [{item['ref']}]" if item.get("ref") else ""
            rows.append(f"{'  ' * (item['depth'] + 1)}- `{item['symbol']}` {where}{ref}".rstrip())
    target = path_target(skeleton)
    rows.append(
        (
            f"路径选择：恰好画 {target} 条路径，依次对应 "
            + "、".join(c["id"] for c in skeleton[:target])
            + "，一个候选一条，不跳过、不合并、不另找骨架以外的入口；"
            if target
            else "路径选择：骨架只有 1 条候选，画它，再从片段里补 1–2 条；"
        )
        + "每条路径的入口就是该候选的入口函数，主干调用顺序以骨架为准，可以在骨架的调用之间补充循环、分支和关键语句。"
        "路径按所选候选的顺序排列。"
    )
    return "\n".join(rows)


def _bare(symbol: str | None) -> str:
    return re.split(r"::|\.|->|#", re.sub(r"<[^<>]*>|\(.*$", "", symbol or "").strip("` "))[-1] if symbol else ""


def canonical_order(graph: dict[str, Any] | None, skeleton: list[dict[str, Any]]) -> None:
    """Put paths in skeleton order and give nodes/paths positional ids (p1.., n1..)."""
    if not graph or not graph.get("paths"):
        return
    rank: dict[str, int] = {}
    for pos, cand in enumerate(skeleton):
        for item in cand["chain"]:
            rank.setdefault(_bare(item["symbol"]), pos * 100 + item["depth"])

    def key(item: tuple[int, dict[str, Any]]) -> tuple[int, int]:
        pos, path = item
        entry = next((n for n in path["nodes"] if n["kind"] == "entry"), path["nodes"][0])
        hits = [rank[_bare(n.get("symbol"))] for n in [entry, *path["nodes"]] if _bare(n.get("symbol")) in rank]
        return (hits[0] // 100 if hits else 10_000, pos)

    graph["paths"] = [p for _pos, p in sorted(enumerate(graph["paths"]), key=key)]
    for pos, path in enumerate(graph["paths"]):
        path["id"] = f"p{pos + 1}"
        ids = {n["id"]: f"n{i + 1}" for i, n in enumerate(path["nodes"])}
        for node in path["nodes"]:
            node["id"] = ids[node["id"]]
            if node.get("parent"):
                node["parent"] = ids.get(node["parent"])
        for edge in path["edges"]:
            edge["from"], edge["to"] = ids.get(edge["from"], edge["from"]), ids.get(edge["to"], edge["to"])


def path_target(skeleton: list[dict[str, Any]]) -> int | None:
    """How many paths a call-path note draws: exactly min(3, candidates) when the skeleton has
    two or more candidates; None (model decides, ≤3) when it has fewer."""
    return min(3, len(skeleton)) if len(skeleton) >= 2 else None


def _path_entry(path: dict[str, Any]) -> dict[str, Any]:
    return next((n for n in path["nodes"] if n["kind"] == "entry"), path["nodes"][0])


def _candidate_of(path: dict[str, Any], skeleton: list[dict[str, Any]]) -> int | None:
    """Skeleton candidate a path draws: its entry symbol is the candidate's entry, else the
    first candidate whose chain contains the path's entry."""
    entry = _bare(_path_entry(path).get("symbol"))
    if not entry:
        return None
    for pos, cand in enumerate(skeleton):
        if _bare(cand["entry"]) == entry:
            return pos
    for pos, cand in enumerate(skeleton):
        if any(_bare(item["symbol"]) == entry for item in cand["chain"]):
            return pos
    return None


def _skeleton_path(cand: dict[str, Any], chunks: dict[str, ChunkInfo]) -> dict[str, Any] | None:
    """A linear path built from a skeleton candidate's chain (deterministic fill)."""
    nodes = []
    for i, item in enumerate(cand["chain"][:14]):
        nodes.append({
            "id": f"n{i + 1}",
            "kind": "entry" if i == 0 else "step",
            "title": item["symbol"],
            "symbol": item["symbol"],
            "file": item.get("file"),
            "lines": [item["line"], item["line"]] if item.get("line") else None,
            "ref": item.get("ref"),
            "refs": [item["ref"]] if item.get("ref") else [],
            "parent": None,
            "desc": "",
        })
    if len(nodes) < 2:
        return None
    nodes[-1]["kind"] = "output"
    title = cand.get("title") or f"{_bare(cand['entry'])} 主干流程"
    graph = validate_graph({"paths": [{"title": title, "nodes": nodes}]}, chunks, origin="skeleton")
    if not graph:
        return None
    path = graph["paths"][0]
    path["filled_from"] = cand["id"]
    return path


def reconcile_paths(graph: dict[str, Any] | None, skeleton: list[dict[str, Any]], chunks: dict[str, ChunkInfo]) -> None:
    """Make the path set a function of the skeleton, not of the sampling run: one path per
    entry (duplicates dropped), with a target count, paths on the first ``target`` candidates
    kept, off-skeleton extras dropped, and missing candidates filled from their static chain."""
    if not graph or not graph.get("paths"):
        return
    seen: set[str] = set()
    unique = []
    for path in graph["paths"]:
        key = _bare(_path_entry(path).get("symbol")) or path.get("title") or ""
        if key in seen:
            graph.setdefault("issues", []).append(f"路径「{path.get('title')}」与前一条入口相同，已合并")
            continue
        seen.add(key)
        unique.append(path)
    target = path_target(skeleton)
    if target is None:
        graph["paths"] = unique[:3]
        return
    by_cand: dict[int, dict[str, Any]] = {}
    for path in unique:
        pos = _candidate_of(path, skeleton)
        if pos is not None and pos < target and pos not in by_cand:
            by_cand[pos] = path
        else:
            graph.setdefault("issues", []).append(f"路径「{path.get('title')}」不在源码骨架的前 {target} 个候选里，已去掉")
    for pos in range(target):
        if pos not in by_cand:
            filled = _skeleton_path(skeleton[pos], chunks)
            if filled is not None:
                by_cand[pos] = filled
                graph.setdefault("issues", []).append(f"候选 {skeleton[pos]['id']} 模型没画，按源码骨架补了一条主干路径")
    graph["paths"] = [by_cand[pos] for pos in sorted(by_cand)] or unique[:target]


def _guide_sections(content: str) -> list[tuple[int, int, str]]:
    """(start, end, text) of each ``## 路径`` section in a guide (fences respected)."""
    lines = (content or "").split("\n")
    heads, in_fence = [], False
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and line.startswith("## "):
            heads.append((i, bool(_PATH_HEAD.match(line.strip()))))
    out = []
    for pos, (i, is_path) in enumerate(heads):
        end = heads[pos + 1][0] if pos + 1 < len(heads) else len(lines)
        if is_path:
            out.append((i, end, "\n".join(lines[i:end])))
    return out


def align_guide(content: str, graph: dict[str, Any] | None) -> str:
    """Keep the Markdown guide in step with the reconciled graph: drop ``## 路径`` sections whose
    steps name no symbol of any kept path (an off-skeleton path the graph removed), and append a
    section for each path filled from the skeleton so the text and the flowchart list the same
    paths in the same order."""
    paths = (graph or {}).get("paths") or []
    if not paths or not content:
        return content
    kept_syms = {_bare(n.get("symbol")) for p in paths for n in p["nodes"] if n.get("symbol")}
    lines = content.split("\n")
    sections = _guide_sections(content)
    model_paths = [p for p in paths if not p.get("filled_from")]
    if len(sections) > len(model_paths):
        drop = []
        for start, end, text in sections:
            syms = {_bare(s) for s in re.findall(r"`([^`]+)`", text)}
            if syms and not (syms & kept_syms):
                drop.append((start, end))
        for start, end in reversed(drop[: len(sections) - len(model_paths)]):
            del lines[start:end]
    for path in paths:
        if not path.get("filled_from"):
            continue
        rows = [
            f"## 路径：{path['title']}",
            "",
            "> 这条路径来自源码静态骨架（文字导览没有展开它），按调用顺序列出主干，细节以流程图里的代码片段为准。",
            "",
        ]
        for i, node in enumerate(path["nodes"]):
            where = node.get("file") or ""
            if node.get("lines"):
                where += f":{node['lines'][0]}"
            refs = "".join(f"[{r}]" for r in (node.get("refs") or [])[:2])
            rows.append(f"**{i + 1}. `{node.get('symbol') or node.get('title')}`**（{where}）{refs}".replace("（）", ""))
        lines += ["", *rows]
    return "\n".join(lines)


# ----------------------------------------------------------------------------- step names
#
# A step title is what the reader scans in the tree and on the flowchart: it must say what the
# step does in Chinese (「按 M 剪枝候选」), never repeat the identifier (`getNeighborsByHeuristic2`),
# which the UI already shows as a code chip. Titles that look like code are rewritten by one
# small model call; whatever is still bad gets a deterministic name from the description.

_TITLE_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:(?:::|\.|->)[A-Za-z_~][A-Za-z0-9_]*)*(?:\(\))?")
_TITLE_TERMS = {
    "IoU", "GPU", "CPU", "CUDA", "SIMD", "AVX", "SSE", "NMS", "BCE", "HNSW", "YOLO", "API", "JSON", "BCHW",
    "NCHW", "FP16", "ONNX", "TensorRT", "PyTorch", "CLI", "IO", "ID", "id", "k", "ef", "M", "L2", "IP", "top",
    "batch", "anchor", "label", "mask", "softmax", "sigmoid", "ReLU", "SiLU", "Conv", "AMP", "EMA", "SGD", "Adam",
    "CIoU", "GIoU", "DIoU", "TorchScript", "OpenCV", "NumPy", "Python", "CoreML", "TensorFlow", "OpenVINO", "MPS",
    "YOLOv5", "YOLOv8", "YOLOv3", "YOLOv4", "Darknet", "darknet", "hnswlib", "ultralytics", "AdamW", "BatchNorm",
}
_CODE_PUNCT = re.compile(r"[(){};=<>!\[\]\"'`*&|#$@\\]|\+\+|--")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def identifier_like(title: str | None, symbol: str | None = None) -> bool:
    """Does a step title read like code (an identifier, an expression) rather than a Chinese action?"""
    text = (title or "").strip()
    if not text:
        return True
    if _CODE_PUNCT.search(text):
        return True
    if len(_CJK.findall(text)) < 2:
        return True
    bare = _bare(symbol).lower() if symbol else ""
    for token in _TITLE_TOKEN.findall(text):
        if token in _TITLE_TERMS:
            continue
        if any(mark in token for mark in ("_", "::", ".", "->", "()")):
            return True
        if re.search(r"[a-z][A-Z]", token) or len(token) > 12:
            return True
        if bare and len(token) >= 4 and token.lower() in {bare, (symbol or "").lower()}:
            return True
    return False


_TITLE_WORDS = {
    "search": "搜索", "knn": "k 近邻", "query": "查询", "add": "加入", "insert": "插入", "point": "数据点",
    "build": "构建", "init": "初始化", "setup": "准备", "load": "加载", "save": "保存", "read": "读取",
    "write": "写入", "get": "取出", "set": "设置", "update": "更新", "compute": "计算", "calc": "计算",
    "loss": "损失", "forward": "前向计算", "train": "训练", "predict": "预测", "detect": "检测",
    "scale": "缩放", "boxes": "框", "box": "框", "neighbors": "邻居", "neighbor": "邻居", "heuristic": "启发式",
    "connect": "连接", "layer": "层", "base": "底", "dist": "距离", "distance": "距离", "label": "标签",
    "data": "数据", "index": "索引", "resize": "扩容", "mark": "标记", "delete": "删除", "deleted": "已删除",
    "repair": "修复", "connections": "连接", "link": "链接", "list": "列表", "candidate": "候选",
    "candidates": "候选", "result": "结果", "results": "结果", "targets": "目标", "target": "目标",
    "run": "运行", "step": "单步", "optimizer": "优化器", "validate": "验证", "parse": "解析",
    "preprocess": "预处理", "postprocess": "后处理", "encode": "编码", "decode": "解码", "select": "选择",
    "sort": "排序", "merge": "合并", "filter": "过滤", "check": "检查", "create": "创建", "make": "生成",
    "free": "释放", "alloc": "分配", "copy": "复制", "level": "层级", "random": "随机", "export": "导出",
    "stop": "停止", "remove": "移除", "consider": "考虑", "model": "模型", "batch": "批次", "image": "图像",
    "images": "图像", "suppression": "抑制", "max": "最大", "min": "最小", "output": "输出", "input": "输入",
}


def fallback_title(node: dict[str, Any]) -> str:
    """Deterministic Chinese name: the 「做什么」 part of the description, else the symbol's words."""
    desc = re.sub(r"`[^`]*`", "", node.get("desc") or "")
    parts = [p for p in re.split(r"\s*(?:→|->|=>)\s*", desc) if p.strip()]
    candidates = [parts[1]] if len(parts) >= 3 else []
    candidates += re.split(r"[，。；,;：:]", parts[0] if parts else desc)
    for raw in candidates:
        text = re.sub(r"[A-Za-z_][\w.:>-]*(?:\(\))?", "", raw)
        text = re.sub(r"\s+", "", _CODE_PUNCT.sub("", text)).strip("，。；、的了 ")
        if len(_CJK.findall(text)) >= 3:
            return text[:14]
    words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", _bare(node.get("symbol")) or "")
    mapped = [_TITLE_WORDS[w.lower()] for w in words if w.lower() in _TITLE_WORDS]
    if mapped:
        verbs = [m for m in mapped if m in {"搜索", "查询", "加入", "插入", "构建", "初始化", "准备", "加载", "保存", "读取", "写入", "取出", "设置", "更新", "计算", "训练", "预测", "检测", "缩放", "连接", "扩容", "标记", "删除", "修复", "运行", "验证", "解析", "编码", "解码", "选择", "排序", "合并", "过滤", "检查", "创建", "生成", "释放", "分配", "复制", "导出", "停止", "移除", "考虑", "前向计算", "预处理", "后处理"}]
        rest = [m for m in mapped if m not in verbs]
        name = "".join(verbs[:1] + rest[:3]) or "".join(mapped[:3])
        if len(_CJK.findall(name)) >= 2:
            return name[:14]
    kind = node.get("kind")
    return {"loop": "循环处理", "branch": "条件判断", "entry": "进入流程", "output": "产出结果"}.get(kind, "执行这一步")


def bad_titles(graph: dict[str, Any] | None) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(path, node) pairs whose title reads like code."""
    out = []
    for path in (graph or {}).get("paths") or []:
        for node in path["nodes"]:
            if identifier_like(node.get("title"), node.get("symbol")):
                out.append((path, node))
    return out


TITLE_INSTRUCTION = """下面是调用流程图里名字不合格的步骤：名字直接写成了函数名、变量名或代码。请给每一步重新起名。
要求：4-12 个字的中文动作短语，动词开头，说清这一步在做什么（例如「按 M 剪枝候选」「计算候选距离」「逐层遍历预测」）；
不要出现任何函数名、变量名、代码符号或反引号；L2、SIMD、NMS、IoU、GPU 这类通用缩写可以保留。
只输出一个 JSON 对象：{"names":{"<key>":"中文名"}}，key 原样照抄。"""


def title_messages(items: list[tuple[dict[str, Any], dict[str, Any]]], chunks: dict[str, ChunkInfo]) -> list[dict[str, str]]:
    rows = []
    for path, node in items:
        head = ""
        snip = node.get("snippet")
        if snip and snip.get("ref") in chunks and node.get("line_start") is not None:
            head = chunks[snip["ref"]].code.get(node["line_start"], "").strip()[:120]
        rows.append(
            {
                "key": f"{path['id']}/{node['id']}",
                "path": path["title"],
                "name": node.get("title"),
                "symbol": node.get("symbol"),
                "kind": node.get("kind"),
                "desc": (node.get("desc") or "")[:160],
                "code": head,
            }
        )
    import json as _json

    return [
        {"role": "system", "content": "你是 MO 的代码阅读助手，负责给调用流程图的步骤起简短的中文名。"},
        {"role": "user", "content": TITLE_INSTRUCTION + "\n" + "\n".join(_json.dumps(r, ensure_ascii=False) for r in rows)},
    ]


def apply_titles(graph: dict[str, Any], items: list[tuple[dict[str, Any], dict[str, Any]]], raw: str | None) -> dict[str, int]:
    """Take the model's names that pass the check; everything else gets ``fallback_title``."""
    names: dict[str, Any] = {}
    data = parse_graph(raw or "") if raw else None
    if isinstance(data, dict) and isinstance(data.get("names"), dict):
        names = data["names"]
    stats = {"model": 0, "fallback": 0}
    for path, node in items:
        key = f"{path['id']}/{node['id']}"
        new = _clean(names.get(key), 16)
        old = node.get("title")
        if new and not identifier_like(new, node.get("symbol")):
            node["title"] = new
            stats["model"] += 1
        else:
            node["title"] = fallback_title(node)
            stats["fallback"] += 1
        if old and old != node["title"]:
            graph.setdefault("issues", []).append(f"{node['id']}: 步骤名「{old}」像代码，已改为「{node['title']}」")
    graph["issues"] = graph.get("issues", [])[:60]
    return stats


def name_source_loops(graph: dict[str, Any] | None) -> None:
    """Loop heads added from the source get 「循环：<first body step>」 once the steps have names."""
    for path in (graph or {}).get("paths") or []:
        for node in path["nodes"]:
            if not node.get("source_loop") or (node.get("title") not in (None, "", "循环") and not identifier_like(node["title"])):
                continue
            body = [n for n in path["nodes"] if n.get("parent") == node["id"]]
            first = body[0]["title"] if body and not identifier_like(body[0]["title"]) else None
            node["title"] = _clean(f"循环：{first}" if first else "循环处理下面几步", 16)


def _full_body(files: dict[str, str] | None, src: dict[str, Any]) -> str | None:
    """The caller function's whole body from the repo snapshot (comments blanked), when we have the file."""
    if not files or not src.get("file") or src.get("line_start") is None:
        return None
    # exact path first: `train.py` must not pick `classify/train.py` by suffix
    matches = sorted((k for k in files if _path_matches(k, src["file"])), key=lambda k: (k != src["file"], len(k), k))
    if not matches:
        return None
    rows = files[matches[0]].splitlines()
    start = src["line_start"]
    if not 1 <= start <= len(rows):
        return None
    numbered = list(enumerate(rows, 1))
    code = _code_view(numbered, src["file"])
    lines = {n: (code.get(n, ""), "") for n, _t in numbered}
    python = src["file"].endswith((".py", ".pyi", ".pyx"))
    out = []
    if python:
        head = code.get(start, "")
        indent = len(head) - len(head.lstrip())
        out.append(head)
        for n in range(start + 1, len(rows) + 1):
            body = code.get(n, "")
            if body.strip() and len(body) - len(body.lstrip()) <= indent:
                break
            out.append(body)
        return "\n".join(out)
    depth, opened = 0, False
    for n in range(start, min(len(rows), start + 2000) + 1):
        text_n = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "", lines[n][0])
        out.append(text_n)
        for ch in text_n:
            if ch == "{":
                depth += 1
                opened = True
            elif ch == "}":
                depth -= 1
        if opened and depth <= 0:
            break
    return "\n".join(out)


def _caller_truncated(src: dict[str, Any], chunks: dict[str, ChunkInfo]) -> bool:
    """The caller's body runs past a window-sized excerpt, so a missing call proves nothing.

    Only for long windows (ingest cuts code into ~48/80-line windows); a short excerpt that ends
    with the function is taken as the whole function.
    """
    if src.get("line_start") is None or not src.get("file"):
        return False
    files = _file_lines(chunks)
    lines = next((v for k, v in files.items() if _path_matches(k, src["file"])), None)
    if not lines:
        return False
    start = src["line_start"]
    defs = [d for d in _defs(chunks) if _path_matches(d.file, src["file"]) and d.line <= start <= d.end]
    if not defs:
        return False
    func = max(defs, key=lambda d: d.line)  # innermost
    first = last = func.line
    while last + 1 in lines:
        last += 1
    while first - 1 in lines:
        first -= 1
    return func.end >= last and last - first + 1 >= 40  # body still open where a window stops


# ---- runtime layer (agent kernel, plan task 3.4) -------------------------------------------
def runtime_layer(events: Iterable[dict[str, Any]], *, max_paths: int = MAX_PATHS) -> dict[str, Any] | None:
    """Call-path graph built from a kernel JSONL session (what the agent *actually* ran), in the
    same v2 shape as the static/model graph (``origin="runtime"``): one path per turn, one node
    per tool call in execution order. Static graphs are unchanged; this is an extra layer."""
    from ..kernel.session.trace import trace

    turns: dict[str, list[Any]] = {}
    for step in trace(events):
        turns.setdefault(step.turn_id or "session", []).append(step)
    if not turns:
        return None
    paths: list[dict[str, Any]] = []
    for index, (turn_id, steps) in enumerate(list(turns.items())[-max_paths:]):
        nodes, edges = [], []
        for pos, step in enumerate(steps[:MAX_NODES]):
            nid = f"r{step.step}"
            kind = "entry" if pos == 0 else ("output" if pos == len(steps) - 1 else "step")
            status = "ok" if step.ok else (step.error_code or ("pending" if step.ok is None else "failed"))
            nodes.append({
                "id": nid, "kind": kind, "title": step.tool, "symbol": (step.symbols or [None])[0],
                "file": (step.files or [None])[0], "line_start": None, "line_end": None, "layer": "runtime",
                "parent": None, "refs": [], "desc": step.args or None,
                "debug_tip": None if step.ok in (True, None) else f"调用失败：{status}",
                "inferred": False, "snippet": None,
                "runtime": {"step": step.step, "status": status, "ms": step.ms, "files": step.files},
            })
            if pos:
                edges.append({"from": nodes[pos - 1]["id"], "to": nid, "kind": "call", "label": None})
        files = list(dict.fromkeys(f for s in steps for f in s.files))
        paths.append({
            "id": f"t{index + 1}", "title": f"第 {index + 1} 轮实际调用", "summary": None, "refs": [],
            "nodes": nodes, "edges": edges, "files": files,
            "stats": {"steps": len(nodes), "files": len(files), "loops": 0, "branches": 0, "inferred": 0,
                      "citations": 0, "failed": sum(1 for s in steps if s.ok is False)},
            "turn_id": None if turn_id == "session" else turn_id,
        })
    return {"version": GRAPH_VERSION, "origin": "runtime", "summary": None, "refs": [], "paths": paths, "issues": []}
