"""Papers as notebook sources (PLAN §3): page/section-aware chunks, hybrid recall, optional tree path.

* Ingest: ``materialize_paper`` (shared download cache, SSRF-guarded ``fetch_bytes``), then
  ``parse_pdf_pages`` keeps page numbers. Every chunk carries
  ``{"section": "paper_text", "page": 5, "heading": "4.2 Search", "paper_key": ...}``; chunk 0 is a
  ≤1.5k-char guide (title, authors, abstract, section outline with pages) that sits in the stable
  orientation part of the conversation prefix.
* Abstract-only (Q10 A): when no full text can be fetched for an arXiv paper, the arXiv abstract is
  added as a single chunk and the source is marked 「仅摘要」.
* Not written to the task ledger (Q11 A).
* Recall: lexical ``rank_chunks`` fused (RRF) with multilingual-e5 cosine over paper chunks
  (vectors in ``<paper_index_dir>/nbvec/<source_id>.npy``), plus paper/code quotas.
* Tree: ``meta.tree`` is a section tree (PageIndex-style: title, page range, chunk range, gist).
  With ``MO_PAPER_TREE=1`` one fast-model call picks nodes from the outline before recall.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .notebook_ingest import CHUNK_CHARS, SourceIngestError, chunk_text, normalize_text
from .notebook_repo import RepoChunk

logger = logging.getLogger(__name__)

MAX_PAGES = 60
MAX_CHARS = 200_000
GUIDE_CHARS = 1500
_NUM_HEAD = re.compile(r"^(?P<num>(?:\d{1,2}|[IVX]{1,4}|[A-H])(?:\.\d{1,2}){0,2})\.?\s+(?P<title>[A-Z][^\n]{2,70})$")
_NAMED_HEAD = re.compile(
    r"^(?P<title>Abstract|Introduction|Related Work|Background|Method(?:s|ology)?|Experiments?|Results|"
    r"Discussion|Conclusions?|Limitations|References|Bibliography|Acknowledg(?:e)?ments?|Appendix(?: [A-Z])?)\.?$",
    re.IGNORECASE,
)
_BACK = re.compile(r"^(?:\d+\.?\s+)?(references|bibliography)$", re.IGNORECASE)


@dataclass
class PaperText:
    title: str
    pages: list[str]  # one entry per PDF page; a single entry (page None) for HTML text
    paged: bool
    outline: list[tuple[str, int]]  # PDF bookmarks (title, 1-based page)


def parse_pdf_pages(data: bytes) -> PaperText:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        pages: list[str] = []
        for page in reader.pages[:MAX_PAGES]:
            try:
                pages.append(normalize_text(page.extract_text() or ""))
            except Exception:  # noqa: BLE001
                pages.append("")
            if sum(len(p) for p in pages) > MAX_CHARS:
                break
        title = ""
        try:
            title = str((reader.metadata or {}).get("/Title") or "").strip()
        except Exception:  # noqa: BLE001
            pass
        outline = _outline(reader)
    except Exception as exc:  # noqa: BLE001
        raise SourceIngestError("FILE_UNREADABLE", "PDF 无法解析（文件可能损坏或加密）。") from exc
    if sum(len(p) for p in pages) < 200:
        raise SourceIngestError("FILE_EMPTY", "PDF 中没有可提取的文字（可能是扫描件）。")
    return PaperText(title, repair_pages(pages), True, outline)


# ---------------------------------------------------------------- PDF text repair

_WORD = re.compile(r"[A-Za-z]+")
_LINE_HYPHEN = re.compile(r"\b([A-Za-z]{1,})-\s*\n\s*([a-z]{2,})\b")
_SPACE_HYPHEN = re.compile(r"\b([A-Za-z]{2,})- +([a-z]{2,})\b")
_TRIPLE = re.compile(r"\b([A-Za-z]{1,10}) ([a-z]{1,3})-([a-z]{2,})\b")
_SPLIT = re.compile(r"\b(?=([A-Za-z]{1,8})[ \n]([a-z]{1,14})\b|([A-Z]{2,7}) ([A-Z]{2,9})\b)")


def repair_pages(pages: list[str]) -> list[str]:
    """Undo pypdf artefacts using the paper's own vocabulary.

    * line-end hyphenation ``ad-\\nvantage`` / ``Hi- erarchical`` -> ``advantage`` / ``Hierarchical``
      (kept as ``multi-layer`` when the paper itself spells it hyphenated);
    * kerning splits ``co mparison`` / ``numb er`` / ``t he`` -> joined when the joined word occurs
      elsewhere in the paper and at least one fragment is not itself a common word there.
    """
    text = "\n\f".join(pages)
    vocab: dict[str, int] = {}
    for w in _WORD.findall(text):
        vocab[w.lower()] = vocab.get(w.lower(), 0) + 1
    hyphenated = {m.lower() for m in re.findall(r"\b[A-Za-z]{2,}-[a-z]{2,}\b", text)}

    def dehyphen(m: re.Match) -> str:
        a, b = m.group(1), m.group(2)
        if vocab.get((a + b).lower(), 0) == 0 and (
            f"{a}-{b}".lower() in hyphenated or (vocab.get(a.lower(), 0) >= 2 and vocab.get(b.lower(), 0) >= 3)
        ):
            return f"{a}-{b}"  # a real compound (header-only, multi-layer)
        return a + b

    text = _LINE_HYPHEN.sub(dehyphen, text)
    text = _SPACE_HYPHEN.sub(dehyphen, text)
    vocab = {}
    for w in _WORD.findall(text):
        vocab[w.lower()] = vocab.get(w.lower(), 0) + 1

    def join(m: re.Match) -> str:
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        m_text = f"{a} {b}"
        whole = (a + b).lower()
        if vocab.get(whole, 0) < 1 or len(whole) < 3:
            return m_text
        if a.isupper() and b.isupper() and len(b) >= 2:
            return a + b  # identifier split (SEARCH-LA YER): the joined spelling occurs in the paper
        common = lambda w: vocab.get(w.lower(), 0) >= 4 and len(w) > 1 or w.lower() in {"a", "i"} and len(whole) < 4  # noqa: E731
        if common(a) and common(b) and vocab.get(whole, 0) < 2 * min(vocab.get(a.lower(), 0), vocab.get(b.lower(), 0)):
            return m_text  # "in to" (both real words, rarer joined) — but "Hiera rchical" ×6 vs "hierarchical" ×65 joins
        # the joined spelling must beat the split pair (e.g. "in to" vs "into")
        if vocab.get(whole, 0) < 2 and (common(a) or common(b)):
            return m_text
        return a + b

    # "conne c-tions" / "sol u-tions": a kerning split plus a stray hyphen
    text = _TRIPLE.sub(lambda m: m.group(1) + m.group(2) + m.group(3)
                       if vocab.get((m.group(1) + m.group(2) + m.group(3)).lower(), 0) >= 1 else m.group(0), text)
    # overlapping candidates ("a co mparison"): scan with a lookahead, apply left to right
    out, pos = [], 0
    for m in _SPLIT.finditer(text):
        if m.start() < pos:
            continue
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        joined = join(m)
        if joined != f"{a} {b}":
            end = m.start() + len(a) + 1 + len(b)
            if text[m.start() + len(a)] == "\n":
                joined += "\n"  # keep the line break after the rejoined word
            out.append(text[pos:m.start()] + joined)
            pos = end
    text = "".join(out) + text[pos:]
    return text.split("\n\f")


def _outline(reader) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []

    def walk(items):
        for item in items:
            if isinstance(item, list):
                walk(item)
                continue
            try:
                out.append((str(item.title).strip(), reader.get_destination_page_number(item) + 1))
            except Exception:  # noqa: BLE001
                continue

    try:
        walk(reader.outline or [])
    except Exception:  # noqa: BLE001
        return []
    return out[:80]


def _heading(line: str) -> str | None:
    s = line.strip().lstrip("#").strip()
    if not s or len(s) > 80 or s.endswith((".", ",", ";", ":")) and not _NAMED_HEAD.match(s):
        return None
    if _NAMED_HEAD.match(s):
        return s.rstrip(".")
    m = _NUM_HEAD.match(s)
    title = m.group("title") if m else ""
    if m and len(title.split()) <= 9 and not re.search(r"\d{3,}|[=<>←→(){}\[\]]", title) and not title.endswith("-"):
        return s
    return None


def running_lines(pages: list[str]) -> set[str]:
    """Short lines repeated on 3+ pages (running headers/footers), digits normalised."""
    seen: dict[str, int] = {}
    for page in pages:
        for key in {re.sub(r"\d+", "#", ln.strip()) for ln in page.split("\n") if 0 < len(ln.strip()) < 90}:
            seen[key] = seen.get(key, 0) + 1
    return {k for k, n in seen.items() if n >= 3} if len(pages) >= 3 else set()


def _top(head: str) -> int | None:
    m = re.match(r"^(\d{1,2})[.\s]", head)
    return int(m.group(1)) if m else None


def segments(paper: PaperText) -> list[tuple[int | None, str, str]]:
    """(page, heading, text) runs in reading order; stops at the reference list."""
    out: list[tuple[int | None, str, str]] = []
    heading = "Front matter"
    skip = running_lines(paper.pages) if paper.paged else set()
    last_top = 0
    for index, page in enumerate(paper.pages):
        page_no = index + 1 if paper.paged else None
        buf: list[str] = []
        for line in page.split("\n"):
            if skip and re.sub(r"\d+", "#", line.strip()) in skip:
                continue
            head = _heading(line) if len(line) < 90 else None
            top = _top(head) if head else None
            if top is not None and not (last_top <= top <= last_top + 3):
                head = None  # numbered list item or citation, not a section
            elif top is not None:
                last_top = top
            if head:
                if buf:
                    out.append((page_no, heading, "\n".join(buf).strip()))
                    buf = []
                if _BACK.match(head):
                    return [s for s in out if s[2]]
                heading = head
                continue
            buf.append(line)
        if buf:
            out.append((page_no, heading, "\n".join(buf).strip()))
    return [s for s in out if s[2]]


_CAPTION = re.compile(r"^(?P<label>(?:Fig\.|Figure|FIG\.)\s*(?P<n>\d{1,2})|(?:Table|TABLE)\s+(?P<t>[0-9IVX]{1,4})|Algorithm\s+(?P<a>\d{1,2}))\b[.:]?\s*(?P<rest>.*)$")
_NUMERIC = re.compile(r"\d")
PAPER_SECTIONS = frozenset({"paper_text", "paper_guide", "paper_figure", "paper_table", "paper_algorithm"})


def _table_row(line: str) -> bool:
    toks = line.split()
    return len(toks) >= 2 and sum(bool(_NUMERIC.search(t)) for t in toks) >= max(1, len(toks) // 3) and len(line) < 160


def figures_and_tables(paper: PaperText) -> list[dict[str, Any]]:
    """Figure captions and tables (caption + numeric rows) as separate retrievable items.

    A caption is "Fig. 3. ..." / "Figure 3:" / "TABLE 2" at a line start, continued until a blank
    line, a sentence end or 400 chars. A table keeps up to 30 following row-like lines (numbers).
    In-text mentions ("Fig. 5 for 1-NN ...") are dropped: a caption label is used once.
    """
    if not paper.paged:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, page in enumerate(paper.pages):
        lines = page.split("\n")
        i = 0
        while i < len(lines):
            m = _CAPTION.match(lines[i].strip())
            if not m:
                i += 1
                continue
            kind = "paper_table" if m.group("t") else ("paper_algorithm" if m.group("a") else "paper_figure")
            label = (f"Table {m.group('t')}" if m.group("t") else (f"Algorithm {m.group('a')}" if m.group("a") else f"Fig. {m.group('n')}"))
            rest = m.group("rest") or ""
            is_caption = kind in {"paper_table", "paper_algorithm"} or re.match(r"^[.:]", lines[i].strip()[len(m.group("label")):].lstrip()[:1] or "x") \
                or re.match(r"^(?:Fig\.|Figure|FIG\.)\s*\d{1,2}\s*[.:]", lines[i].strip())
            if not is_caption or label in seen:
                i += 1
                continue
            seen.add(label)
            cap = [rest.strip()]
            j = i + 1
            while j < len(lines) and len(" ".join(cap)) < 400 and lines[j].strip() and not _CAPTION.match(lines[j].strip()):
                if kind == "paper_table" and _table_row(lines[j]) and len(cap) >= 1 and cap[-1]:
                    break
                cap.append(lines[j].strip())
                if cap[-1].endswith(".") and kind == "paper_figure":
                    j += 1
                    break
                j += 1
            rows: list[str] = []
            if kind == "paper_algorithm":
                # pseudo-code: the following lines up to the next caption / long prose line / 40 lines
                k = j
                while k < len(lines) and len(rows) < 40:
                    ln = lines[k].strip()
                    if _CAPTION.match(ln) or (len(ln) > 70 and not re.match(r"^\d{1,2}\s", ln) and not ln.startswith(("Input", "Output", "//"))):
                        break
                    if ln:
                        rows.append(ln)
                    k += 1
                j = k
            if kind == "paper_table":
                k = j
                while k < len(lines) and len(rows) < 30:
                    ln = lines[k].strip()
                    if _CAPTION.match(ln) or (len(ln) > 90 and not _NUMERIC.search(ln)):
                        break
                    if ln:
                        rows.append(ln)
                    k += 1
                j = k
            caption = re.sub(r"\s+", " ", " ".join(c for c in cap if c)).strip(" -")
            text = f"{label}. {caption}" + ("\n" + "\n".join(rows) if rows else "")
            if len(caption) >= 8 or rows:
                out.append({"kind": kind, "label": label, "page": index + 1, "text": text[:CHUNK_CHARS]})
            i = max(j, i + 1)
    return out


def build_chunks(paper: PaperText, *, title: str, authors: list[str], year: str, paper_key: str,
                 abstract: str = "") -> tuple[list[RepoChunk], list[dict[str, Any]]]:
    """Guide chunk + page/heading chunks, and the section tree for ``meta.tree``."""
    segs = segments(paper)
    chunks: list[RepoChunk] = []
    tree: list[dict[str, Any]] = []
    for page, heading, text in segs:
        for piece in chunk_text(text, size=CHUNK_CHARS):
            if not tree or tree[-1]["title"] != heading:
                tree.append({"id": f"n{len(tree) + 1}", "title": heading, "page_start": page, "page_end": page,
                             "chunks": [len(chunks) + 1, len(chunks) + 1], "gist": ""})
            node = tree[-1]
            node["page_end"] = page
            node["chunks"][1] = len(chunks) + 1
            if len(node["gist"]) < 160:
                node["gist"] = (node["gist"] + " " + piece.replace("\n", " "))[:160].strip()
            meta = {"section": "paper_text", "heading": heading[:80], "paper_key": paper_key}
            if page is not None:
                meta["page"] = page
            chunks.append(RepoChunk(text=piece, meta=meta))
    for item in figures_and_tables(paper):
        # appended after the body so body chunk numbering (and older citations) stays unchanged
        chunks.append(RepoChunk(text=item["text"], meta={"section": item["kind"], "heading": item["label"],
                                                          "paper_key": paper_key, "page": item["page"]}))
    if not abstract:
        abstract = next((t for _p, h, t in segs if h.lower().startswith("abstract")), "")
        if not abstract and segs:
            abstract = segs[0][2]
    guide = guide_text(title, authors, year, abstract, tree)
    # chunk indices in the tree are 1-based labels after the guide (S#.1 is the guide)
    for node in tree:
        node["chunks"] = [node["chunks"][0] + 1, node["chunks"][1] + 1]
    return [RepoChunk(text=guide, meta={"section": "paper_guide", "paper_key": paper_key, "pin": True}), *chunks], tree


def guide_text(title: str, authors: list[str], year: str, abstract: str, tree: list[dict[str, Any]]) -> str:
    who = ", ".join(authors[:4]) + (" et al." if len(authors) > 4 else "")
    head = f"论文：{title}\n" + (f"作者：{who}" + (f"（{year}）" if year else "") + "\n" if who else "")
    outline = "；".join(
        f"{n['title']}" + (f" p.{n['page_start']}" if n.get("page_start") else "") for n in tree if n["title"] != "Front matter"
    )
    body = re.sub(r"\s+", " ", abstract or "").strip()
    room = GUIDE_CHARS - len(head) - min(len(outline), 500) - 20
    text = head + f"摘要：{body[:max(200, room)]}"
    if outline:
        text += f"\n章节：{outline[:500]}"
    return text[:GUIDE_CHARS]


# ---------------------------------------------------------------- semantic recall

_EMBEDDER: Any = None


def _vec_dir() -> Path:
    from ..config import get_settings

    path = Path(get_settings().paper_index_dir) / "nbvec"
    path.mkdir(parents=True, exist_ok=True)
    return path


def embedder():
    """multilingual-e5-small (Chinese questions vs English papers). None when unavailable."""
    global _EMBEDDER
    if _EMBEDDER is None:
        _EMBEDDER = False
        if os.environ.get("MO_PAPER_SEMANTIC", "1") == "0":
            return None
        try:
            from ..adapters.embeddings.paper_embedder import E5_SMALL, PaperEmbedder, download_model
            from ..config import get_settings

            folder = download_model(E5_SMALL, Path(get_settings().runtime_dir) / "models" / f"{E5_SMALL.name}-int8")
            if folder is not None:
                _EMBEDDER = PaperEmbedder(folder, E5_SMALL)
        except Exception as exc:  # noqa: BLE001
            logger.info("paper embedder unavailable: %s", type(exc).__name__)
    return _EMBEDDER or None


def embed_source(source_id: str, texts: list[str]) -> bool:
    model = embedder()
    if model is None or not texts:
        return False
    import numpy as np

    vectors = np.asarray(model.embed_documents(texts), dtype=np.float16)
    np.save(_vec_dir() / f"{source_id}.npy", vectors)
    return True


_VEC_CACHE: dict[str, Any] = {}


def source_vectors(source_id: str):
    import numpy as np

    path = _vec_dir() / f"{source_id}.npy"
    if not path.exists():
        return None
    key = f"{source_id}:{path.stat().st_mtime_ns}"
    if key not in _VEC_CACHE:
        _VEC_CACHE.clear() if len(_VEC_CACHE) > 64 else None
        _VEC_CACHE[key] = np.load(path).astype(np.float32)
    return _VEC_CACHE[key]


def embed_query(text: str):
    model = embedder()
    if model is None:
        return None
    import numpy as np

    return np.asarray(model.embed_query(text), dtype=np.float32)


CODE_WORDS = re.compile(r"代码|源码|实现|函数|调用|接口|类|变量|怎么写|哪一行|code|implement|function|class|method|source", re.I)


def code_vectors(source_id: str, chunks: list[Any]):
    """multilingual-e5 vectors for a repo source's code chunks (cross-lingual: a Chinese
    question still finds the English code). Cached on disk, keyed by the chunk ids."""
    import hashlib

    import numpy as np

    model = embedder()
    if model is None or not chunks:
        return None
    digest = hashlib.sha1("|".join(str(c.id) for c in chunks).encode()).hexdigest()[:12]
    path = _vec_dir() / f"{source_id}.code.{digest}.npy"
    key = f"code:{path.name}"
    if key in _VEC_CACHE:
        return _VEC_CACHE[key]
    if path.exists():
        vecs = np.load(path).astype(np.float32)
    else:
        try:
            vecs = np.asarray(model.embed_documents([c.text[:2000] for c in chunks]), dtype=np.float16)
            np.save(path, vecs)
            vecs = vecs.astype(np.float32)
        except Exception as exc:  # noqa: BLE001 - lexical ranking still works
            logger.info("code embedding failed: %s", type(exc).__name__)
            return None
    _VEC_CACHE[key] = vecs
    return vecs


LIT_WORDS = re.compile(r"论文|原理|为什么|证明|实验|复杂度|理论|作者|paper|proof|experiment|ablation|benchmark", re.I)


def hybrid_rank(query: str, chunks: list[Any], sources: dict[str, Any], *, limit: int) -> list[int]:
    """Indices into ``chunks``: lexical ∪ semantic (RRF), with paper/code quotas."""
    from .notebook_ingest import rank_chunks

    lexical = rank_chunks(query, [c.text for c in chunks], limit=max(limit * 3, 40))
    score: dict[int, float] = {}
    for rank, index in enumerate(lexical):
        score[index] = score.get(index, 0.0) + 1.0 / (60 + rank)
    paper_idx = [i for i, c in enumerate(chunks) if (c.meta or {}).get("section") in PAPER_SECTIONS - {"paper_guide"}]
    code_idx = [i for i, c in enumerate(chunks) if (c.meta or {}).get("section") == "code"]
    code_intent = bool(CODE_WORDS.search(query or ""))
    q = embed_query(query) if (paper_idx or (code_idx and code_intent)) else None
    if code_idx and code_intent and q is not None:
        by_code: dict[str, list[int]] = {}
        for i in code_idx:
            by_code.setdefault(chunks[i].source_id, []).append(i)
        code_sims: list[tuple[float, int]] = []
        for sid, idxs in by_code.items():
            vecs = code_vectors(sid, [chunks[i] for i in idxs])
            if vecs is None or len(vecs) != len(idxs):
                continue
            code_sims += [(float(vecs[k] @ q), i) for k, i in enumerate(idxs)]
        code_sims.sort(reverse=True)
        for rank, (_s, index) in enumerate(code_sims[: max(limit * 3, 40)]):
            score[index] = score.get(index, 0.0) + 1.0 / (60 + rank)
    if paper_idx:
        if q is not None:
            sims: list[tuple[float, int]] = []
            by_source: dict[str, list[int]] = {}
            for i in paper_idx:
                by_source.setdefault(chunks[i].source_id, []).append(i)
            for sid, idxs in by_source.items():
                vecs = source_vectors(sid)
                if vecs is None:
                    continue
                for i in idxs:
                    row = chunks[i].chunk_index - 1  # vectors exclude the guide chunk
                    if 0 <= row < len(vecs):
                        sims.append((float(vecs[row] @ q), i))
            sims.sort(reverse=True)
            for rank, (_s, index) in enumerate(sims[: max(limit * 3, 40)]):
                score[index] = score.get(index, 0.0) + 1.0 / (60 + rank)
    ordered = sorted(score, key=lambda i: (-score[i], i))
    def _kind(i: int) -> str:
        section = (chunks[i].meta or {}).get("section")
        if section in PAPER_SECTIONS:
            return "paper"
        return "code" if section == "code" and code_intent else "other"

    kind = {i: _kind(i) for i in ordered}
    has_paper = any(v == "paper" for v in kind.values())
    has_other = any(v != "paper" for v in kind.values())
    if not (has_paper and has_other):
        return ordered[:limit]
    lit = bool(LIT_WORDS.search(query or ""))
    # a code question about a paper+repo notebook gets real code excerpts, not only the
    # repo's README / ledger summaries (integration/1023 acceptance finding)
    quota = {"paper": (4 if code_intent else 6) if lit else 3, "code": 4 if code_intent else 0, "other": 2 if code_intent else 3}
    picked: list[int] = []
    for k, n in quota.items():
        picked += [i for i in ordered if kind[i] == k][:n]
    picked += [i for i in ordered if i not in picked]
    return picked[:limit]


def location(meta: dict[str, Any] | None) -> str:
    meta = meta or {}
    bits = []
    if meta.get("page"):
        bits.append(f"p.{meta['page']}")
    if meta.get("heading") and meta.get("heading") != "Front matter":
        bits.append(str(meta["heading"])[:60])
    return " · ".join(bits)


# ---------------------------------------------------------------- tree navigation (switch)


def tree_enabled() -> bool:
    return os.environ.get("MO_PAPER_TREE", "0") == "1"


def tree_outline(papers: list[tuple[int, str, list[dict[str, Any]]]]) -> str:
    lines = []
    for ordinal, title, tree in papers:
        lines.append(f"[S{ordinal}] {title}")
        for node in tree:
            pages = f"p.{node['page_start']}-{node['page_end']}" if node.get("page_start") else ""
            lines.append(f"  {ordinal}:{node['id']} {node['title']} {pages} — {node.get('gist', '')[:120]}")
    return "\n".join(lines)


TREE_PROMPT = (
    "下面是笔记本里论文的章节树（每个节点：编号、标题、页码、开头摘录）。根据用户问题，"
    "像人翻书一样选出最可能包含答案的节点（最多 4 个，越少越好）。"
    "只输出 JSON：{\"nodes\":[\"3:n5\",...]}。"
)


def tree_messages(outline: str, question: str) -> list[dict[str, str]]:
    # outline first (stable per notebook -> prompt cache), the question last
    return [
        {"role": "system", "content": "你是论文导航员。"},
        {"role": "user", "content": f"{TREE_PROMPT}\n\n章节树：\n{outline}\n\n问题：{question}"},
    ]


def focus_groups(picks: list[str], valid: dict[str, tuple[int, dict[str, Any]]]) -> list[list[str]]:
    """Chunk refs of each picked node, in pick order (one group per section)."""
    groups = []
    for key in picks:
        ordinal, node = valid[key]
        lo, hi = node["chunks"]
        groups.append([f"S{ordinal}.{k}" for k in range(lo, hi + 1)])
    return groups


def parse_tree_pick(raw: str, valid: set[str]) -> list[str]:
    m = re.search(r"\{.*\}", raw or "", flags=re.S)
    if not m:
        return []
    try:
        nodes = json.loads(m.group(0)).get("nodes") or []
    except ValueError:
        return []
    return [str(n) for n in nodes if str(n) in valid][:4]


async def arxiv_abstract(arxiv_id: str) -> tuple[str, list[str], str, str]:
    """(title, authors, year, abstract) from the arXiv API through the SSRF-guarded fetch."""
    from xml.etree import ElementTree

    from .notebook_ingest import fetch_bytes

    atom = "{http://www.w3.org/2005/Atom}"
    try:
        got = await fetch_bytes(f"https://export.arxiv.org/api/query?id_list={arxiv_id}", max_bytes=512 * 1024)
        entry = ElementTree.fromstring(got.data).find(f"{atom}entry")
        if entry is None:
            return "", [], "", ""
        clean = lambda v: " ".join((v or "").split())  # noqa: E731
        authors = [clean(a.findtext(f"{atom}name")) for a in entry.findall(f"{atom}author")]
        return (clean(entry.findtext(f"{atom}title")), [a for a in authors if a],
                (entry.findtext(f"{atom}published") or "")[:4], clean(entry.findtext(f"{atom}summary")))
    except Exception:  # noqa: BLE001
        return "", [], "", ""
