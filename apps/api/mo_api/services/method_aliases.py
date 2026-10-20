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
    "ultralytics": ("yolov8", "yolov11", "yolo11", "yolov10", "yolov3u"),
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
