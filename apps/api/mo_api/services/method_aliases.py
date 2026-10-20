"""Repo <-> method name aliases for attributing paper numbers to a repo row.

A paper names the method ("HNSW", "Hierarchical NSW", "YOLOv8x"), the
comparison table names the repo ("hnswlib", "ultralytics"). Only names in
this map (or derived from the repo name) count as the same subject, so a
baseline in the same paper (Fast R-CNN, Faiss) never fills the repo's row.
"""

from __future__ import annotations

import re

# repo tail -> method families it implements (lowercase, compared without spaces/dashes)
KNOWN_REPO_METHODS: dict[str, tuple[str, ...]] = {
    "hnswlib": ("hnsw", "hierarchicalnsw", "hierarchicalnavigablesmallworld"),
    "nmslib": ("hnsw", "hierarchicalnsw", "sw-graph", "swgraph"),
    "faiss": ("faiss",),
    "annoy": ("annoy",),
    "darknet": ("yolo", "yolov1", "yolov2", "yolo9000", "yolov3", "fastyolo"),
    "yolov5": ("yolov5",),
    "yolov7": ("yolov7",),
    "yolov6": ("yolov6",),
    "yolox": ("yolox",),
    "ultralytics": ("yolov8", "yolov11", "yolo11", "yolo26", "yolov26", "yoloe26", "yolov3u"),
}

# model strings like "YOLOv8x" / "YOLOv5-s": variant suffixes that keep the family
_VARIANT_SUFFIX = re.compile(r"(?:[-_ ]?(?:n|s|m|l|x|tiny|nano|small|medium|large|xlarge|spp|p6|e6|u))+$")


def _key(text: str) -> str:
    return re.sub(r"[\s\-_./]+", "", (text or "").lower())


def repo_tail(name_or_url: str | None) -> str:
    tail = (name_or_url or "").strip().rstrip("/").split("/")[-1].lower()
    return tail[:-4] if tail.endswith(".git") else tail


def method_aliases(row_name: str | None, repo_url: str | None = None) -> set[str]:
    """Normalized method names that denote this repo row's method."""
    out: set[str] = set()
    for raw in (row_name, repo_url):
        tail = repo_tail(raw)
        if not tail:
            continue
        out.add(_key(tail))
        out.update(_key(m) for m in KNOWN_REPO_METHODS.get(tail, ()))
        if tail.endswith("lib") and len(tail) > 6:
            out.add(_key(tail[:-3]))
    return {a for a in out if len(a) >= 3}


def model_matches(model: str | None, aliases: set[str]) -> bool:
    """Is a paper's model/variant name one of the row's methods (variant suffixes allowed)?"""
    key = _key(model or "")
    if not key or not aliases:
        return False
    if key in aliases:
        return True
    stem = _VARIANT_SUFFIX.sub("", key)
    return bool(stem) and stem in aliases


def _alias_pattern(alias: str) -> re.Pattern[str]:
    body = r"[\s\-_./]*".join(re.escape(ch) for ch in alias)
    # "yolo" must not match inside "yolov7" / "yolo9000"; "hnsw" may sit in "hnswlib"
    return re.compile(rf"(?<![a-z0-9]){body}(?![0-9]|v\d)")


def alias_near(number: str, text: str, aliases: set[str], window: int = 160) -> str | None:
    """The alias found within ``window`` chars of ``number`` in ``text`` (None when absent)."""
    low = (text or "").lower()
    patterns = [(alias, _alias_pattern(alias)) for alias in sorted(aliases, key=len, reverse=True)]
    start = low.find(number)
    while start != -1:
        segment = low[max(0, start - window): start + len(number) + window]
        for alias, pattern in patterns:
            if pattern.search(segment):
                return alias
        start = low.find(number, start + 1)
    return None


# names that denote the same method (compared after _key)
_SYNONYMS: tuple[frozenset[str], ...] = (
    frozenset({"hnsw", "hierarchicalnsw", "hierarchicalnavigablesmallworld"}),
    frozenset({"yolov2", "yolo9000"}),
    frozenset({"yolo11", "yolov11"}),
    frozenset({"yolo26", "yolov26"}),
)


def _canon(key: str) -> str:
    for group in _SYNONYMS:
        if key in group:
            return min(group)
    return key


def model_owns_number(number: str, text: str, model: str, aliases: set[str], window: int = 160) -> bool:
    """Is ``model`` the closest method named before ``number`` in ``text``?

    A results table lists "Fast YOLO … 52.7 155" next to "YOLO … 63.4 45": both rows carry
    a darknet alias, so alias proximity alone filed 63.4 under Fast YOLO. Here the method
    mentioned last before the number (longest name at that spot, with its variant suffix,
    e.g. YOLOv8n vs YOLOv8x) must be the claimed model. With no method named before the
    number the check passes (the prose may name it afterwards).
    """
    low = (text or "").lower()
    target = _key(model)
    if not low or not target:
        return True
    names = {*aliases, target}
    patterns = [_alias_pattern(n) for n in names if len(n) >= 3]
    start = low.find(number)
    seen = False
    while start != -1:
        before = low[max(0, start - window): start]
        best: tuple[int, int, str] | None = None
        for pattern in patterns:
            for m in pattern.finditer(before):
                end = m.end()
                tail = re.match(r"[a-z0-9]*", before[end:])
                token = _key(m.group(0) + (tail.group(0) if tail else ""))
                cand = (end, end - m.start(), token)
                if best is None or cand[:2] > best[:2]:
                    best = cand
        if best is None:
            return True
        seen = True
        token = best[2]
        if token == target or _canon(token) == _canon(target) or _VARIANT_SUFFIX.sub("", token) == target:
            return True
        start = low.find(number, start + 1)
    return not seen
