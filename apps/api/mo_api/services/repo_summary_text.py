"""Reader-facing repo summary text without ingest bookkeeping lines."""
from __future__ import annotations

import re

_RAW_SUMMARY_LINE = re.compile(
    r"^\s*(MO_TRIMMED:|Repository:|Commit:|Branch:|Tag:|Subpath:|Directory:|"
    r"Files analyzed:|Estimated tokens:)",
    re.I,
)


def readable_summary(text: str | None) -> str:
    """Drop gitingest/MO bookkeeping lines (trim counts, commit, token estimate)."""
    lines = [
        line
        for line in (text or "").splitlines()
        if line.strip() and not _RAW_SUMMARY_LINE.match(line)
    ]
    return "\n".join(lines).strip()


_README_NAMES = ("readme.md", "readme.rst", "readme.txt", "readme")
_NOISE_LINE = re.compile(
    r"^\s*(#|=+$|-+$|\[!\[|!\[|<|\||```|\.\. |:\w+:|\[.*\]:\s*http)", re.I
)


def readme_first_paragraph(content: dict[str, str] | None, limit: int = 400) -> str:
    """First prose paragraph of the top-level README (skips headings, badges, html)."""
    if not content:
        return ""
    text = None
    for path, body in content.items():
        if path.lower().lstrip("./") in _README_NAMES:
            text = body
            break
    if not text:
        return ""
    para: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            if para:
                break
            continue
        if in_code:
            continue
        if not line.strip():
            if para:
                break
            continue
        if _NOISE_LINE.match(line):
            if para:
                break
            continue
        para.append(line.strip())
    out = " ".join(para)
    out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)
    out = re.sub(r"[*_`]{1,3}([^*_`]+)[*_`]{1,3}", r"\1", out)
    out = re.sub(r"<[^>]+>", "", out).strip()
    if len(out) < 20:
        return ""
    return out[:limit]


def card_summary_text(summary: str | None, content: dict[str, str] | None) -> str:
    return readable_summary(summary) or readme_first_paragraph(content)
