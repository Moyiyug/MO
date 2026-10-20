"""Pull paper seeds out of a repository snapshot. No network."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from mo_api.models.paper import PaperIds, normalize_arxiv_id, normalize_doi
from mo_api.services.mechanism.source import RepoSource

_ARXIV_LINK = re.compile(
    r"arxiv\.org/(?:abs|pdf|html)/([\w.\-/]+?)(?:v\d+)?(?:\.pdf)?\b",
    re.IGNORECASE,
)
_ARXIV_BARE = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(v\d+)?(?!\d)")
_DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>{}),\]]+")
_DATACITE = re.compile(r"^10\.48550/arxiv\.(.+)$", re.IGNORECASE)
_BIB_START = re.compile(
    r"@(?:article|inproceedings|misc|conference|techreport)\s*\{",
    re.IGNORECASE,
)
_CITE_HEADINGS = re.compile(
    r"^\s{0,3}(#{1,6}|\.\.\s|=+|-+)?\s*(citation|citing|cite|reference|bibtex|引用|论文|paper)",
    re.IGNORECASE | re.MULTILINE,
)
_MD_HEADING = re.compile(r"^(#{1,6})\s+\S", re.MULTILINE)
_DOCS_LIMIT = 30


@dataclass(frozen=True)
class RepoCitation:
    ids: PaperIds | None
    title: str | None
    path: str
    line: int
    primary: bool
    raw: str


def extract_repo_citations(src: RepoSource, max_seeds: int = 12) -> list[RepoCitation]:
    found: list[RepoCitation] = []
    for path in _candidate_paths(src):
        text = src.files.get(path) or ""
        if not text:
            continue
        hits = _hits_in_file(src, path, text)
        if "/" in path.replace("\\", "/"):
            # A "Citation" heading deep in docs/ (e.g. a dataset page) cites that dataset's
            # paper, not the repo's own. Only top-level files can name the repo's paper.
            hits = [replace(item, primary=False) if item.primary else item for item in hits]
        found.extend(hits)
    foreign = _foreign_paper_keys(src)
    if foreign:
        # A README that announces a paper with "source code: github.com/<other repo>" (pjreddie/darknet
        # citing YOLOv7 / YOLOv4) is advertising someone else's work: never this repo's own paper.
        found = [replace(item, primary=False) if item.primary and _is_foreign(item, foreign) else item for item in found]
    unique = _dedupe(found)
    unique.sort(key=_sort_key)
    if max_seeds < 0:
        max_seeds = 0
    return unique[:max_seeds]


_GITHUB_REPO = re.compile(r"github\.com/([\w.\-]+)/([\w.\-]+)", re.IGNORECASE)
_CODE_CUE = re.compile(r"(source\s*code|official\s+(?:code|implementation|repo)|implementation|代码|源码)", re.IGNORECASE)


def _repo_slug(uri: str) -> str:
    match = _GITHUB_REPO.search(uri or "")
    if not match:
        return ""
    return f"{match.group(1)}/{match.group(2)}".lower().removesuffix(".git")


def _id_keys(ids: PaperIds | None) -> set[str]:
    if ids is None:
        return set()
    keys = set()
    if ids.arxiv_id:
        keys.add(f"arxiv:{ids.arxiv_id}")
        keys.add(f"doi:10.48550/arxiv.{ids.arxiv_id}".lower())
    if ids.doi:
        keys.add(f"doi:{ids.doi}".lower())
        datacite = _DATACITE.match(ids.doi)
        if datacite:
            keys.add(f"arxiv:{normalize_arxiv_id(datacite.group(1))}")
    return keys


def _foreign_paper_keys(src: RepoSource) -> set[str]:
    """Paper ids that a top-level README section pairs with another repo's source code."""
    own = _repo_slug(src.source_uri)
    keys: set[str] = set()
    for path, text in src.files.items():
        if "/" in path.replace("\\", "/") or not path.lower().startswith("readme"):
            continue
        heads = [m.start() for m in _MD_HEADING.finditer(text)] + [len(text)]
        bounds = [(0, heads[0])] + list(zip(heads, heads[1:]))
        for start, end in bounds:
            section = text[start:end]
            others = {
                slug for line in section.splitlines() if _CODE_CUE.search(line)
                for slug in (_repo_slug(m.group(0)) for m in _GITHUB_REPO.finditer(line))
                if slug and slug != own
            }
            if not others or (own and own in section.lower()):
                continue
            for _s, _e, kind, value in _regex_matches(section):
                keys |= _id_keys(_ids_from_match(kind, value))
            heading = section.splitlines()[0] if section.startswith("#") else ""
            name = _title_key(heading.lstrip("#"))
            if len(name) >= 5:
                keys.add(f"title:{name}")
    return keys


def _title_key(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _is_foreign(item: RepoCitation, foreign: set[str]) -> bool:
    if _id_keys(item.ids) & foreign:
        return True
    title = _title_key(item.title)
    return bool(title) and any(key.startswith("title:") and title.startswith(key[6:]) for key in foreign)


def _candidate_paths(src: RepoSource) -> list[str]:
    chosen: list[str] = []
    docs: list[str] = []
    for path in src.files:
        kind = _file_kind(path)
        if kind is None:
            continue
        if kind == "docs":
            docs.append(path)
        else:
            chosen.append(path)
    docs.sort()
    chosen.extend(docs[:_DOCS_LIMIT])
    chosen.sort()
    return chosen


def _file_kind(path: str) -> str | None:
    posix = path.replace("\\", "/")
    name = posix.rsplit("/", 1)[-1].lower()
    if name.startswith("readme"):
        return "readme"
    if name == "citation.cff":
        return "cff"
    if name.endswith(".bib"):
        return "bib"
    if name.startswith("paper") and name.endswith(".md"):
        return "paper"
    lowered = posix.lower()
    if lowered.startswith("docs/") and name.endswith((".md", ".rst", ".txt")):
        return "docs"
    return None


def _hits_in_file(src: RepoSource, path: str, text: str) -> list[RepoCitation]:
    bib_spans: list[tuple[int, int]] = []
    hits: list[tuple[int, RepoCitation]] = []
    for start, end, citation in _bibtex_hits(src, path, text):
        bib_spans.append((start, end))
        hits.append((start, citation))
    kind = _file_kind(path)
    if kind == "cff":
        hits.extend((item.line, item) for item in _cff_hits(src, path, text))
    # CITATION.cff owns primary via preferred-citation vs references.
    # Its keys also match cite-heading words, so do not reuse those spans.
    cite_spans = [] if kind == "cff" else _cite_spans(text)
    for start, end, kind, value in _regex_matches(text):
        if any(span_start <= start < span_end for span_start, span_end in bib_spans):
            continue
        ids = _ids_from_match(kind, value)
        if ids is None:
            continue
        primary = any(span_start <= start < span_end for span_start, span_end in cite_spans)
        hits.append(
            (
                start,
                RepoCitation(
                    ids=ids,
                    title=None,
                    path=path,
                    line=src.line_of(path, start),
                    primary=primary,
                    raw=_clip(text[start:end]),
                ),
            )
        )
    hits.sort(key=lambda item: item[0] if isinstance(item[0], int) else 0)
    return [item for _, item in hits]


def _regex_matches(text: str) -> list[tuple[int, int, str, str]]:
    found: list[tuple[int, int, str, str]] = []
    for match in _ARXIV_LINK.finditer(text):
        found.append((match.start(1), match.end(1), "arxiv", match.group(1)))
    for match in _ARXIV_BARE.finditer(text):
        window = text[max(0, match.start() - 40) : match.end() + 40]
        if "arxiv" not in window.lower():
            continue
        token = match.group(1) + (match.group(2) or "")
        found.append((match.start(1), match.end(), "arxiv", token))
    for match in _DOI.finditer(text):
        found.append((match.start(), match.end(), "doi", match.group(0)))
    return found


def _ids_from_match(kind: str, value: str) -> PaperIds | None:
    if kind == "arxiv":
        arxiv_id = normalize_arxiv_id(value)
        if not arxiv_id:
            return None
        return PaperIds(arxiv_id=arxiv_id)
    doi = value.rstrip(".,;")
    if doi.lower().startswith("10.5281/zenodo"):
        return None
    datacite = _DATACITE.match(doi)
    if datacite:
        arxiv_id = normalize_arxiv_id(datacite.group(1))
        if arxiv_id:
            return PaperIds(arxiv_id=arxiv_id)
        return None
    normalized = normalize_doi(doi)
    if not normalized or normalized.lower().startswith("10.5281/zenodo"):
        return None
    return PaperIds(doi=normalized)


def _bibtex_hits(src: RepoSource, path: str, text: str) -> list[tuple[int, int, RepoCitation]]:
    hits: list[tuple[int, int, RepoCitation]] = []
    for match in _BIB_START.finditer(text):
        body_start = match.end()
        end = _matching_brace(text, match.end() - 1)
        body = text[body_start:end]
        title = _clean_bib(_bib_value(body, "title"))
        eprint = _bib_value(body, "eprint")
        doi = _bib_value(body, "doi")
        ids = _ids_from_bib(eprint, doi)
        if ids is None and not title:
            continue
        hits.append(
            (
                match.start(),
                end,
                RepoCitation(
                    ids=ids,
                    title=title or None,
                    path=path,
                    line=src.line_of(path, match.start()),
                    primary=True,
                    raw=_clip(text[match.start() : end]),
                ),
            )
        )
    return hits


def _ids_from_bib(eprint: str | None, doi: str | None) -> PaperIds | None:
    arxiv_id = normalize_arxiv_id(eprint) if eprint else None
    doi_ids = _ids_from_match("doi", doi) if doi else None
    if doi_ids and doi_ids.arxiv_id and not arxiv_id:
        arxiv_id = doi_ids.arxiv_id
    doi_value = doi_ids.doi if doi_ids else None
    if not arxiv_id and not doi_value:
        return None
    return PaperIds(arxiv_id=arxiv_id, doi=doi_value)


def _cff_hits(src: RepoSource, path: str, text: str) -> list[RepoCitation]:
    mode: str | None = None
    current: dict[str, str] = {}
    current_at: int | None = None
    hits: list[RepoCitation] = []

    def flush() -> None:
        nonlocal current_at
        if mode and current_at is not None and any(current.get(key) for key in ("doi", "title", "url")):
            hits.append(_cff_citation(src, path, text, current_at, dict(current), mode == "preferred"))
        current.clear()
        current_at = None

    offset = 0
    for line in text.splitlines(True):
        top = re.match(r"^([A-Za-z0-9_-]+)\s*:", line)
        if top:
            flush()
            key = top.group(1)
            mode = "preferred" if key == "preferred-citation" else "references" if key == "references" else None
            offset += len(line)
            continue
        if mode:
            bullet = re.match(r"^\s*-\s*(.*)$", line)
            if bullet:
                flush()
                current_at = offset
                _take_cff_field(current, bullet.group(1))
            else:
                field = re.match(r"^\s+(doi|title|url)\s*:\s*(.*)$", line, re.IGNORECASE)
                if field:
                    if current_at is None:
                        current_at = offset
                    current[field.group(1).lower()] = _unquote(field.group(2))
        offset += len(line)
    flush()
    return hits


def _take_cff_field(current: dict[str, str], rest: str) -> None:
    field = re.match(r"(doi|title|url)\s*:\s*(.*)$", rest, re.IGNORECASE)
    if field:
        current[field.group(1).lower()] = _unquote(field.group(2))


def _cff_citation(
    src: RepoSource,
    path: str,
    text: str,
    offset: int,
    fields: dict[str, str],
    primary: bool,
) -> RepoCitation:
    ids = _ids_from_bib(None, fields.get("doi"))
    url = fields.get("url") or ""
    arxiv_id = normalize_arxiv_id(url)
    if arxiv_id:
        ids = PaperIds(arxiv_id=arxiv_id, doi=None if ids is None else ids.doi)
    title = fields.get("title") or None
    return RepoCitation(
        ids=ids,
        title=title,
        path=path,
        line=src.line_of(path, offset),
        primary=primary,
        raw=_clip(text[offset : offset + 160]),
    )


def _cite_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for match in _CITE_HEADINGS.finditer(text):
        prefix = match.group(1) or ""
        level = len(prefix) if prefix.startswith("#") else 2
        end = len(text)
        for heading in _MD_HEADING.finditer(text, match.end()):
            if len(heading.group(1)) <= level:
                end = heading.start()
                break
        spans.append((match.start(), end))
    return spans


def _dedupe(items: list[RepoCitation]) -> list[RepoCitation]:
    kept: dict[str, RepoCitation] = {}
    for item in items:
        key = item.ids.key if item.ids is not None else f"title:{(item.title or '').casefold()}"
        if not key or key == "title:":
            continue
        previous = kept.get(key)
        if previous is None:
            kept[key] = item
            continue
        if item.primary and not previous.primary:
            kept[key] = RepoCitation(
                ids=previous.ids or item.ids,
                title=previous.title or item.title,
                path=previous.path,
                line=previous.line,
                primary=True,
                raw=previous.raw,
            )
    return list(kept.values())


def _sort_key(item: RepoCitation) -> tuple:
    name = item.path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return (not item.primary, not name.startswith("readme"), item.line, item.path)


def _matching_brace(text: str, open_at: int) -> int:
    depth = 0
    for index in range(open_at, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return len(text)


def _bib_value(body: str, name: str) -> str | None:
    match = re.search(rf"\b{name}\s*=\s*", body, re.IGNORECASE)
    if not match:
        return None
    rest = body[match.end() :].lstrip()
    if not rest:
        return None
    if rest.startswith("{"):
        end = _matching_brace(rest, 0)
        return rest[1:end]
    if rest.startswith('"'):
        close = rest.find('"', 1)
        return rest[1:close] if close > 0 else rest[1:]
    bare = re.match(r"[^,\n]+", rest)
    return bare.group(0).strip() if bare else None


def _clean_bib(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value.replace("{", "").replace("}", "")).strip()


def _unquote(value: str) -> str:
    text = value.split("#", 1)[0].strip().strip(",").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1]
    return text.strip()


def _clip(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()[:160]
