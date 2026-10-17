"""Deterministic index selection (F-004/F-005/F-020).

``tiered`` is the quota selector. ``tiered-v1`` keeps the previous selector.
``full`` is still the default. Pure: no network, model, or database. A file
is kept whole or deferred. Generated and minified text stays in the material
and sorts last.
"""

from __future__ import annotations

import hashlib
import re

from ..models.repo import RepoDigest
from ..models.repo_ingest import IndexSelection
from ..storage.repo_chunking import chunk_file

INDEX_POLICY_VERSION = "index-policy-v1"
INDEX_POLICY_VERSION_TIERED = "index-policy-v2"


def index_policy_version(policy: str) -> str:
    """``tiered`` is v2. ``full`` and ``tiered-v1`` stay on v1."""
    if policy == "tiered":
        return INDEX_POLICY_VERSION_TIERED
    return INDEX_POLICY_VERSION

_README = re.compile(r"^readme(\.[^.]+)?$", re.IGNORECASE)
_LICENSE = re.compile(
    r"^(license|licence|copying|unlicense)(\.[^.]+)?$",
    re.IGNORECASE,
)
_GOAL_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,}|[\u4e00-\u9fff]{2,}")
_GOAL_LETTER = re.compile(r"[A-Za-z\u4e00-\u9fff]")

_DEPENDENCY_BASENAMES = frozenset(
    {
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "requirements.txt",
        "pipfile",
        "pipfile.lock",
        "poetry.lock",
        "uv.lock",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "go.mod",
        "go.sum",
        "cargo.toml",
        "cargo.lock",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "gemfile",
        "gemfile.lock",
        "composer.json",
        "composer.lock",
        "environment.yml",
        "environment.yaml",
        "dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
    }
)
_ROOT_ENTRIES = frozenset(
    {
        "main.py",
        "app.py",
        "cli.py",
        "manage.py",
        "wsgi.py",
        "asgi.py",
        "__main__.py",
        "main.go",
        "main.rs",
        "lib.rs",
        "main.java",
        "main.ts",
        "main.js",
        "index.ts",
        "index.js",
        "program.cs",
    }
)
_NESTED_ENTRY_SUFFIXES = (
    "/main.py",
    "/cli.py",
    "/__main__.py",
    "/main.go",
    "/main.rs",
    "/lib.rs",
    "/main.java",
    "/main.ts",
    "/main.js",
    "/index.ts",
    "/index.js",
    "/program.cs",
)
_SOURCE_EXTS = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".mjs",
        ".cjs",
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".kts",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".swift",
        ".scala",
        ".lua",
        ".sh",
        ".sql",
        ".vue",
        ".svelte",
    }
)
_DOC_EXTS = frozenset({".md", ".rst", ".adoc", ".txt"})
_CONFIG_EXTS = frozenset({".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf"})
_TEST_SEGMENTS = frozenset({"test", "tests", "spec", "specs", "__tests__"})
_EXAMPLE_SEGMENTS = frozenset(
    {"example", "examples", "sample", "samples", "demo", "demos"}
)
_DOC_SEGMENTS = frozenset({"doc", "docs", "documentation"})
_CONFIG_SEGMENTS = frozenset({"config", "configs", "configuration", ".github"})
_SOURCE_ROOTS = frozenset(
    {
        "src",
        "lib",
        "app",
        "pkg",
        "internal",
        "cmd",
        "core",
        "packages",
        "source",
    }
)
_GENERATED_SEGMENTS = frozenset(
    {
        "generated",
        "gen",
        "dist",
        "build",
        "vendor",
        "node_modules",
        ".next",
        "target",
        "__pycache__",
    }
)
_COVERAGE = ("core", "docs", "examples", "tests", "config")
_MIN_CATEGORIES = ("core", "examples", "tests", "config", "data", "other")
_DOCS_BUDGET_NUMERATOR = 2
_DOCS_BUDGET_DENOMINATOR = 5
_PATH_TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./\\-]{0,240}")
_PATH_EDGE = re.compile(r"[A-Za-z0-9_/\\-]")
_PY_IMPORT = re.compile(
    r"(?m)^\s*(?:from\s+([A-Za-z_][A-Za-z0-9_.]*)\s+import|import\s+([A-Za-z_][A-Za-z0-9_.]*))"
)
_RUN_COMMAND = re.compile(
    r"(?<![A-Za-z0-9_])(?:pytest|python|npm|go[ \t]+test|cargo[ \t]+test)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


class IndexExpansionApprovalRequired(RuntimeError):
    """Indexing would pass the approved time budget. The node interrupts on this code."""

    def __init__(
        self,
        *,
        estimated_chunks: int = 0,
        shortfall_chunks: int = 0,
        shortfall_seconds: float = 0.0,
    ) -> None:
        self.code = "INDEX_EXPANSION_APPROVAL_REQUIRED"
        self.needs_review = True
        self.estimated_chunks = int(estimated_chunks)
        self.shortfall_chunks = int(shortfall_chunks)
        self.shortfall_seconds = float(shortfall_seconds)
        self.repo = ""
        self.attempt_id = ""
        super().__init__(self.code)


def _require_time(
    estimated: int,
    approved_seconds: float | None,
    seconds_per_chunk: float | None,
    elapsed_seconds: float,
) -> None:
    """Time gate for full, tiered, and fallback. Exact fit is allowed."""
    if approved_seconds is None:
        return
    if seconds_per_chunk is None:
        raise IndexExpansionApprovalRequired(estimated_chunks=estimated)
    remaining = float(approved_seconds) - float(elapsed_seconds)
    needed = estimated * float(seconds_per_chunk)
    if needed > remaining:
        raise IndexExpansionApprovalRequired(
            estimated_chunks=estimated,
            shortfall_seconds=needed - remaining,
        )


_LOW_VALUE_SEGMENTS = frozenset(
    {
        "test", "tests", "spec", "specs", "__tests__", "testing",
        "example", "examples", "sample", "samples", "demo", "demos",
        "doc", "docs", "documentation", "benchmark", "benchmarks", "bench",
        "vendor", "vendors", "third_party", "third-party", "thirdparty",
        "node_modules", "dist", "build", "generated", "fixtures", "assets",
    }
)
_LOW_VALUE_EXTS = frozenset(
    {
        ".lock", ".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".parquet",
        ".svg", ".ipynb", ".map", ".sql", ".xml", ".yaml", ".yml", ".txt",
    }
)
_LOW_VALUE_MAX_CHARS = 200_000


def is_low_value_path(path: str, text: str = "") -> bool:
    """True for files that add vector cost but little mechanism signal.

    Top-level README, license and dependency manifests are always kept.
    """
    lower_base = _base(path).lower()
    if lower_base.endswith((".lock", "-lock.json", "-lock.yaml", "go.sum")):
        return True
    if _is_readme(path) or _is_license(path) or _is_dependency(path):
        return False
    parts = [part.lower() for part in _parts(path)]
    if any(part in _LOW_VALUE_SEGMENTS for part in parts[:-1]):
        return True
    base = parts[-1] if parts else ""
    if base.startswith(("test_", "conftest")) or base.endswith(
        ("_test.py", "_test.go", ".test.ts", ".test.js", ".spec.ts", ".spec.js")
    ):
        return True
    if _is_generated(path) or _is_minified(path, text):
        return True
    ext = _ext(path)
    if ext in _LOW_VALUE_EXTS and "/" in _normal(path) and not _is_readme(path):
        return True
    if ext in {".lock", ".csv", ".tsv", ".jsonl", ".ndjson", ".parquet", ".map"}:
        return True
    if len(text) > _LOW_VALUE_MAX_CHARS and not _has_source_ext(path):
        return True
    return False


def _drop_low_value(content: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    kept = {k: v for k, v in content.items() if not is_low_value_path(k, v)}
    if not kept:  # never index nothing
        return content, {}
    return kept, {k: "low_value" for k in content if k not in kept}


def select_index_content(
    digest: RepoDigest,
    goal: str,
    max_chunks: int,
    policy: str,
    *,
    skip_low_value: bool = False,
    approved_seconds: float | None = None,
    seconds_per_chunk: float | None = None,
    elapsed_seconds: float = 0.0,
) -> IndexSelection:
    """Choose index paths. ``selected`` and ``deferred`` partition ``digest.content``."""
    content = dict(digest.content)
    if policy == "full":
        selection = _full_selection(content, requires_full=False)
        if skip_low_value:
            kept, reasons = _drop_low_value(content)
            paths = tuple(sorted(kept))
            selection = IndexSelection(
                paths,
                tuple(sorted(reasons)),
                reasons,
                _chunk_sum(content, paths),
                False,
            )
        _require_time(
            selection.estimated_chunks,
            approved_seconds,
            seconds_per_chunk,
            elapsed_seconds,
        )
        return selection
    if policy == "tiered-v1":
        return _select_tiered_v1(
            content,
            goal,
            max_chunks,
            approved_seconds,
            seconds_per_chunk,
            elapsed_seconds,
        )
    if policy != "tiered" or not _budget_is_int(max_chunks):
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)
    return _select_tiered(
        content,
        goal,
        max_chunks,
        approved_seconds,
        seconds_per_chunk,
        elapsed_seconds,
    )


def _select_tiered_v1(
    content: dict[str, str],
    goal: str,
    max_chunks: int,
    approved_seconds: float | None,
    seconds_per_chunk: float | None,
    elapsed_seconds: float,
) -> IndexSelection:
    """Previous path-ranked selector. Kept so older results stay reproducible."""
    if not _budget_is_int(max_chunks):
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)
    if not _goal_recognized(goal) or not _layout_recognized(content):
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)
    if _source_root_without_representative(content) or _suppressed_source_only(content):
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)

    copies = _duplicate_copies(content)
    selected = _mandatory_paths(content, goal)
    _add_coverage(content, copies, selected)
    _add_source_representatives(content, copies, selected)
    used = _chunk_sum(content, selected)
    if used > max_chunks:
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)
    _fill_remaining(content, goal, copies, selected, max_chunks - used)
    selection = _selection(content, copies, selected, requires_full=False)
    _require_time(
        selection.estimated_chunks,
        approved_seconds,
        seconds_per_chunk,
        elapsed_seconds,
    )
    return selection


def _select_tiered(
    content: dict[str, str],
    goal: str,
    max_chunks: int,
    approved_seconds: float | None,
    seconds_per_chunk: float | None,
    elapsed_seconds: float,
) -> IndexSelection:
    """Quota selector: category seats, a docs cap, then score. Path breaks ties."""
    if not _goal_recognized(goal) or not _layout_recognized(content):
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)
    if _source_root_without_representative(content):
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)

    lengths = {path: len(chunk_file(path, text)) for path, text in content.items()}
    refs = _path_refs(content)
    selected = _quota_mandatory(content, goal)
    used = sum(lengths[path] for path in selected)
    if used > max_chunks:
        return _expand(content, approved_seconds, seconds_per_chunk, elapsed_seconds)

    copies = _duplicate_copies(content)
    linked = _entry_linked(content, refs)
    inbound = _inbound(refs)
    categories = {path: _quota_category(path) for path in content}
    tokens = _goal_tokens(goal)
    scores = {
        path: _quota_score(path, content[path], tokens, linked) for path in content
    }
    penalties = {
        path: (
            1
            if path in copies or _is_generated(path) or _is_minified(path, content[path])
            else 0
        )
        for path in content
    }
    remaining = max_chunks - used
    docs_limit = max_chunks * _DOCS_BUDGET_NUMERATOR // _DOCS_BUDGET_DENOMINATOR
    docs_used = 0

    def ordered(paths: list[str]) -> list[str]:
        def sort_key(path: str) -> tuple:
            sources = inbound.get(path)
            bonus = 4 if sources and any(source in selected for source in sources) else 0
            return (penalties[path], -(scores[path] + bonus), path)

        return sorted(paths, key=sort_key)

    for category in _MIN_CATEGORIES:
        if any(categories[path] == category for path in selected):
            continue
        candidates = [
            path
            for path in content
            if path not in selected and categories[path] == category
        ]
        if not candidates:
            continue
        for path in ordered(candidates):
            need = lengths[path]
            if need > remaining or not _docs_fit(
                categories[path], need, docs_used, docs_limit
            ):
                continue
            selected.add(path)
            remaining -= need
            if categories[path] == "docs":
                docs_used += need
            break

    for path in ordered([path for path in content if path not in selected]):
        need = lengths[path]
        if need > remaining or not _docs_fit(categories[path], need, docs_used, docs_limit):
            continue
        selected.add(path)
        remaining -= need
        if categories[path] == "docs":
            docs_used += need
        if remaining <= 0:
            break

    selection = _quota_selection(content, copies, selected, categories, lengths)
    _require_time(
        selection.estimated_chunks,
        approved_seconds,
        seconds_per_chunk,
        elapsed_seconds,
    )
    return selection


def summarize_selection(digest: RepoDigest, selection: IndexSelection) -> dict[str, object]:
    """Category counts and deferral reasons. Does not choose a different set."""
    selected_counts: dict[str, int] = {}
    for path in selection.selected_paths:
        label = _summary_label(path, digest.content.get(path, ""))
        selected_counts[label] = selected_counts.get(label, 0) + 1
    deferred_counts: dict[str, int] = {}
    for reason in selection.reasons.values():
        deferred_counts[reason] = deferred_counts.get(reason, 0) + 1
    return {
        "selected_files": len(selection.selected_paths),
        "deferred_files": len(selection.deferred_paths),
        "estimated_chunks": selection.estimated_chunks,
        "selected_chars": sum(
            len(digest.content.get(path, "")) for path in selection.selected_paths
        ),
        "requires_full": selection.requires_full,
        "selected_by_category": selected_counts,
        "deferred_by_reason": deferred_counts,
    }


def _budget_is_int(max_chunks: object) -> bool:
    return type(max_chunks) is int and max_chunks >= 1


def _full_selection(content: dict[str, str], *, requires_full: bool) -> IndexSelection:
    paths = tuple(sorted(content))
    return IndexSelection(
        paths,
        (),
        {},
        _chunk_sum(content, paths),
        requires_full,
    )


def _expand(
    content: dict[str, str],
    approved_seconds: float | None,
    seconds_per_chunk: float | None,
    elapsed_seconds: float,
) -> IndexSelection:
    estimated = _chunk_sum(content, content)
    _require_time(estimated, approved_seconds, seconds_per_chunk, elapsed_seconds)
    return _full_selection(content, requires_full=True)


def _selection(
    content: dict[str, str],
    copies: set[str],
    selected: set[str],
    *,
    requires_full: bool,
) -> IndexSelection:
    selected_paths = tuple(sorted(selected))
    deferred_paths = tuple(sorted(set(content) - selected))
    reasons = {
        path: _defer_reason(path, content[path], copies) for path in deferred_paths
    }
    return IndexSelection(
        selected_paths,
        deferred_paths,
        reasons,
        _chunk_sum(content, selected_paths),
        requires_full,
    )


def _chunk_sum(content: dict[str, str], paths) -> int:
    return sum(len(chunk_file(path, content[path])) for path in paths)


def _normal(path: str) -> str:
    return path.replace("\\", "/")


def _parts(path: str) -> list[str]:
    return [part for part in _normal(path).split("/") if part]


def _base(path: str) -> str:
    parts = _parts(path)
    return parts[-1] if parts else ""


def _top(path: str) -> str:
    parts = _parts(path)
    return parts[0] if len(parts) > 1 else ""


def _ext(path: str) -> str:
    base = _base(path).lower()
    if "." not in base:
        return ""
    return "." + base.rsplit(".", 1)[1]


def _is_readme(path: str) -> bool:
    return _README.fullmatch(_base(path)) is not None


def _is_license(path: str) -> bool:
    return _LICENSE.fullmatch(_base(path)) is not None


def _is_dependency(path: str) -> bool:
    base = _base(path).lower()
    if base in _DEPENDENCY_BASENAMES:
        return True
    if base.startswith("requirements") and base.endswith(".txt"):
        return True
    if base == "dockerfile" or base.startswith("dockerfile."):
        return True
    if base.startswith("docker-compose.") and base.endswith((".yml", ".yaml")):
        return True
    return False


def _is_entrypoint(path: str) -> bool:
    normal = _normal(path).lower()
    base = normal.rsplit("/", 1)[-1]
    if base == "__init__.py" and "test" not in normal:
        return True
    if "/" not in normal and base in _ROOT_ENTRIES:
        return True
    return any(normal.endswith(suffix) for suffix in _NESTED_ENTRY_SUFFIXES)


def _is_generated(path: str) -> bool:
    parts = [part.lower() for part in _parts(path)]
    if any(part in _GENERATED_SEGMENTS for part in parts):
        return True
    base = parts[-1] if parts else ""
    return base.startswith("generated") or ".generated." in base


def _is_minified(path: str, text: str) -> bool:
    lower = _normal(path).lower()
    if lower.endswith((".min.js", ".min.css", ".min.mjs")):
        return True
    if len(text) < 2000 or text.count("\n") > 2:
        return False
    longest = max((len(line) for line in text.splitlines()), default=0)
    return longest >= 2000


def _has_source_ext(path: str) -> bool:
    return _ext(path) in _SOURCE_EXTS


def _duplicate_copies(content: dict[str, str]) -> set[str]:
    groups: dict[str, list[str]] = {}
    for path, text in content.items():
        if not text:
            continue
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        groups.setdefault(digest, []).append(path)
    copies: set[str] = set()
    for paths in groups.values():
        if len(paths) < 2:
            continue
        copies.update(sorted(paths)[1:])
    return copies


def _goal_recognized(goal: str) -> bool:
    return bool(goal) and _GOAL_LETTER.search(goal) is not None


def _goal_tokens(goal: str) -> tuple[str, ...]:
    found: list[str] = []
    for match in _GOAL_TOKEN.finditer(goal or ""):
        text = match.group(0)
        found.append(text.lower())
        if len(text) >= 5 and all("\u4e00" <= char <= "\u9fff" for char in text):
            found.extend(text[index : index + 2] for index in range(len(text) - 1))
    return tuple(dict.fromkeys(found))


def _goal_names(goal: str, path: str) -> bool:
    if not goal or not path:
        return False
    normal = _normal(path)
    goal_norm = goal.replace("\\", "/")
    if normal in goal_norm:
        return True
    base = normal.rsplit("/", 1)[-1]
    if "." in base and re.search(
        rf"(?<![A-Za-z0-9_./-]){re.escape(base)}(?![A-Za-z0-9_./-])",
        goal_norm,
    ):
        return True
    for segment in normal.split("/")[:-1]:
        if segment and re.search(
            rf"(?<![A-Za-z0-9_.-]){re.escape(segment)}/(?![A-Za-z0-9_.-])",
            goal_norm,
        ):
            return True
    return False


def _structural_category(path: str) -> str | None:
    parts = [part.lower() for part in _parts(path)]
    segments = set(parts[:-1])
    base = parts[-1] if parts else ""
    if (
        segments & _TEST_SEGMENTS
        or base.startswith("test_")
        or base.endswith(("_test.py", "_test.go", ".test.js", ".test.ts", ".spec.js", ".spec.ts"))
    ):
        return "tests"
    if segments & _EXAMPLE_SEGMENTS:
        return "examples"
    ext = _ext(path)
    if segments & _DOC_SEGMENTS or ext in _DOC_EXTS:
        return "docs"
    if (
        segments & _CONFIG_SEGMENTS
        or ext in _CONFIG_EXTS
        or (ext == ".json" and ("config" in base or "settings" in base))
    ):
        return "config"
    if ext in _SOURCE_EXTS:
        return "core"
    return None


def _coverage_category(path: str, text: str) -> str | None:
    """Category seat. Generated and minified files still count, at a lower rank."""
    del text
    if (
        _is_readme(path)
        or _is_license(path)
        or _is_dependency(path)
        or _is_entrypoint(path)
    ):
        return None
    return _structural_category(path)


def _summary_label(path: str, text: str) -> str:
    if _is_readme(path):
        return "readme"
    if _is_license(path):
        return "license"
    if _is_dependency(path):
        return "dependency"
    if _is_entrypoint(path):
        return "entrypoint"
    if _ext(path) == ".json" and not _is_dependency(path):
        return "data"
    return _coverage_category(path, text) or "other"


def _layout_recognized(content: dict[str, str]) -> bool:
    for path, text in content.items():
        if (
            _is_readme(path)
            or _is_license(path)
            or _is_dependency(path)
            or _is_entrypoint(path)
        ):
            return True
        if _coverage_category(path, text):
            return True
    return False


def _source_root_without_representative(content: dict[str, str]) -> bool:
    grouped: dict[str, list[str]] = {}
    for path in content:
        top = _top(path)
        if top:
            grouped.setdefault(top.lower(), []).append(path)
    for top, paths in grouped.items():
        if any(_usable_source(path, content[path]) for path in paths):
            continue
        if top in _SOURCE_ROOTS and paths:
            return True
    return False


def _usable_source(path: str, text: str) -> bool:
    return (
        _has_source_ext(path)
        and not _is_generated(path)
        and not _is_minified(path, text)
    )


def _suppressed_source_only(content: dict[str, str]) -> bool:
    """Source files exist, but every one is generated or minified."""
    saw_source = False
    for path, text in content.items():
        if not _has_source_ext(path):
            continue
        saw_source = True
        if _usable_source(path, text):
            return False
    return saw_source


def _mandatory_paths(content: dict[str, str], goal: str) -> set[str]:
    chosen: set[str] = set()
    for path in content:
        if (
            _is_readme(path)
            or _is_license(path)
            or _is_dependency(path)
            or _is_entrypoint(path)
            or _goal_names(goal, path)
        ):
            chosen.add(path)
    return chosen


def _docs_fit(category: str, need: int, docs_used: int, docs_limit: int) -> bool:
    if category != "docs":
        return True
    return docs_used + need <= docs_limit


def _quota_category(path: str) -> str:
    """Non-manifest JSON is data before folder or basename rules."""
    if _ext(path) == ".json" and not _is_dependency(path):
        return "data"
    if _is_dependency(path):
        return "config"
    structural = _structural_category(path)
    if structural is not None:
        return structural
    return "other"


def _basename_named_by_goal(goal: str, path: str) -> bool:
    base = _base(path).lower()
    if not base:
        return False
    stem = base.rsplit(".", 1)[0] if "." in base else base
    tokens = set(_goal_tokens(goal))
    return base in tokens or stem in tokens


def _contains_path(blob: str, path: str) -> bool:
    if not path:
        return False
    start = 0
    while True:
        index = blob.find(path, start)
        if index < 0:
            return False
        before_ok = index == 0 or _PATH_EDGE.match(blob[index - 1]) is None
        after_index = index + len(path)
        after_ok = after_index >= len(blob) or _PATH_EDGE.match(blob[after_index]) is None
        if before_ok and after_ok:
            return True
        start = index + 1


def _quota_mandatory(content: dict[str, str], goal: str) -> set[str]:
    anchors = [
        text
        for path, text in content.items()
        if text and (_is_readme(path) or _is_dependency(path))
    ]
    blob = "\n".join(anchors)
    referenced = {
        path for path in content if blob and _contains_path(blob, _normal(path))
    }
    chosen: set[str] = set()
    for path in content:
        if (
            _is_readme(path)
            or _is_license(path)
            or _is_dependency(path)
            or _is_entrypoint(path)
            or path in referenced
            or _basename_named_by_goal(goal, path)
        ):
            chosen.add(path)
    return chosen


def _mentioned_paths(text: str, paths: set[str]) -> set[str]:
    found: set[str] = set()
    if not text:
        return found
    for match in _PATH_TOKEN.finditer(text):
        token = match.group(0).replace("\\", "/").rstrip(".")
        if token in paths:
            found.add(token)
    for match in _PY_IMPORT.finditer(text):
        dotted = match.group(1) or match.group(2) or ""
        relative = dotted.replace(".", "/")
        module = relative + ".py"
        package = relative + "/__init__.py"
        if module in paths:
            found.add(module)
        elif package in paths:
            found.add(package)
    return found


def _path_refs(content: dict[str, str]) -> dict[str, set[str]]:
    """Path strings and Python imports. Self-mentions are not references."""
    known = set(content)
    refs: dict[str, set[str]] = {}
    for path, text in content.items():
        found = _mentioned_paths(text, known)
        found.discard(path)
        if found:
            refs[path] = found
    return refs


def _inbound(refs: dict[str, set[str]]) -> dict[str, set[str]]:
    incoming: dict[str, set[str]] = {}
    for source, dests in refs.items():
        for dest in dests:
            incoming.setdefault(dest, set()).add(source)
    return incoming


def _walk(starts: set[str], edges: dict[str, set[str]]) -> set[str]:
    seen = set(starts)
    stack = list(starts)
    while stack:
        current = stack.pop()
        for nxt in edges.get(current, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def _entry_linked(content: dict[str, str], refs: dict[str, set[str]]) -> set[str]:
    """Forward closure from entry points, plus files that reference an entry directly."""
    entries = {path for path in content if _is_entrypoint(path)}
    if not entries:
        return set()
    direct = {path for path, dests in refs.items() if dests & entries}
    return _walk(entries, refs) | direct


def _quota_score(
    path: str,
    text: str,
    tokens: tuple[str, ...],
    linked: set[str],
) -> int:
    score = 0
    if path in linked:
        score += 4
    if _RUN_COMMAND.search(text):
        score += 2
    if _structural_category(path) == "tests":
        score += 2
    hits = _goal_hits(tokens, path, text)
    if hits:
        score += 2 + min(hits - 1, 2)
    return score


def _quota_selection(
    content: dict[str, str],
    copies: set[str],
    selected: set[str],
    categories: dict[str, str],
    lengths: dict[str, int],
) -> IndexSelection:
    selected_paths = tuple(sorted(selected))
    deferred_paths = tuple(sorted(set(content) - selected))
    members: dict[str, list[str]] = {}
    for path, category in categories.items():
        members.setdefault(category, []).append(path)
    generated_only = {
        category
        for category, paths in members.items()
        if paths
        and not any(path in selected for path in paths)
        and all(
            _is_generated(path) or _is_minified(path, content[path]) for path in paths
        )
    }
    reasons = {}
    for path in deferred_paths:
        if path in copies:
            reasons[path] = "duplicate_text"
        elif categories[path] in generated_only:
            reasons[path] = "generated_only"
        else:
            reasons[path] = "over_budget"
    return IndexSelection(
        selected_paths,
        deferred_paths,
        reasons,
        sum(lengths[path] for path in selected_paths),
        False,
    )


def _rank(path: str, text: str, copies: set[str]) -> tuple:
    penalty = 1 if path in copies or _is_generated(path) or _is_minified(path, text) else 0
    return (penalty, _normal(path).count("/"), path)


def _add_coverage(content: dict[str, str], copies: set[str], selected: set[str]) -> None:
    for category in _COVERAGE:
        if any(_coverage_category(path, content[path]) == category for path in selected):
            continue
        candidates = [
            path
            for path in content
            if _coverage_category(path, content[path]) == category
        ]
        if not candidates:
            continue
        selected.add(min(candidates, key=lambda path: _rank(path, content[path], copies)))


def _add_source_representatives(
    content: dict[str, str],
    copies: set[str],
    selected: set[str],
) -> None:
    """One source file per top-level directory. Clean files outrank generated ones."""
    grouped: dict[str, list[str]] = {}
    for path, text in content.items():
        top = _top(path)
        if top and _has_source_ext(path):
            grouped.setdefault(top, []).append(path)
    for paths in grouped.values():
        clean = [path for path in paths if _usable_source(path, content[path])]
        pool = clean or paths
        if any(path in selected for path in pool):
            continue
        selected.add(min(pool, key=lambda path: _rank(path, content[path], copies)))


def _goal_hits(tokens: tuple[str, ...], path: str, text: str) -> int:
    if not tokens:
        return 0
    hay_path = path.lower()
    hay_text = text[:1500].lower()
    hits = 0
    for token in tokens:
        if token in hay_path:
            hits += 1
        if token in hay_text:
            hits += 1
    return hits


def _defer_reason(path: str, text: str, copies: set[str]) -> str:
    if path in copies:
        return "duplicate_text"
    if _is_minified(path, text):
        return "minified_deprioritized"
    if _is_generated(path):
        return "generated_deprioritized"
    return "over_budget"


def _fill_remaining(
    content: dict[str, str],
    goal: str,
    copies: set[str],
    selected: set[str],
    remaining: int,
) -> None:
    covered = {_top(path) for path in selected if _top(path)}
    tokens = _goal_tokens(goal)

    def sort_key(path: str) -> tuple:
        text = content[path]
        top = _top(path)
        uncovered = 0 if top and top not in covered else 1
        penalty = 1 if path in copies or _is_generated(path) or _is_minified(path, text) else 0
        return (penalty, -_goal_hits(tokens, path, text), uncovered, path)

    for path in sorted((path for path in content if path not in selected), key=sort_key):
        need = len(chunk_file(path, content[path]))
        if need > remaining:
            continue
        selected.add(path)
        remaining -= need
