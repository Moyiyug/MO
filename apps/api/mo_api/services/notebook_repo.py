"""Code-repository notebook sources.

A repo source is built, in order of preference, from:

1. MO's own analysis of that repository in an existing research task
   (repo card, mechanism explainer call paths with code locations, snapshot
   files, paper evidence). Works offline, so it is also the graceful
   fallback when GitHub is unreachable (e.g. from mainland China).
2. A bounded, read-only fetch of the public GitHub repository (metadata,
   README, tree, a few key source files) through the same SSRF guard as web
   sources.

Every chunk carries optional ``meta`` with a code location so answers that
cite ``[S2.5]`` can open the exact file/function/snippet.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable

import httpx
from sqlmodel import Session, select

from ..storage.tables import EvidenceTable, MechanismExplainerTable, RepoCardTable
from .notebook_ingest import (
    SourceIngestError,
    _client,
    _decode,
    chunk_text,
    fetch_bytes,
    normalize_text,
)

logger = logging.getLogger(__name__)

_GITHUB = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/(?:tree|blob)/[^\s?#]*)?/?(?:[?#].*)?$",
    re.IGNORECASE,
)
_SHORT = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")
SNIPPET_MAX_LINES = 48
FILE_WINDOW_LINES = 80
MAX_KEY_FILES = 8
MAX_KEY_FILE_BYTES = 160 * 1024
MAX_REPO_CHUNKS = 64
CODE_EXT = {
    ".py": "python", ".pyx": "python", ".pyi": "python",
    ".c": "c", ".h": "cpp", ".hpp": "cpp", ".hh": "cpp", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".cu": "cpp",
    ".rs": "rust", ".go": "go", ".ts": "typescript", ".tsx": "typescript", ".js": "javascript",
    ".java": "java", ".kt": "kotlin", ".scala": "scala", ".jl": "julia", ".m": "matlab",
}
_SKIP_DIRS = {
    "test", "tests", "testing", "example", "examples", "docs", "doc", "benchmark", "benchmarks", "bench",
    "third_party", "thirdparty", "vendor", "external", "extern", ".github", "scripts", "tools", "build",
    "dist", "node_modules", "site", "notebooks", "assets", "data",
}
_KEY_NAMES = (
    "main", "core", "model", "models", "index", "engine", "train", "predict", "api", "graph", "search",
    "layers", "module", "modules", "solver", "algorithm", "init", "__init__", "lib", "server",
)
_DEP_FILES = ("requirements.txt", "pyproject.toml", "setup.py", "setup.cfg", "CMakeLists.txt", "package.json", "Cargo.toml", "go.mod")


@dataclass
class RepoChunk:
    text: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class RepoMaterial:
    title: str
    url: str
    task_id: str | None
    chunks: list[RepoChunk]
    meta: dict[str, Any]


def parse_github_url(value: str) -> tuple[str, str, str]:
    """Return (owner, repo, canonical https URL). Raises SourceIngestError."""
    text = (value or "").strip()
    match = _GITHUB.match(text) or _SHORT.match(text)
    if not match:
        raise SourceIngestError("REPO_URL_INVALID", "请输入 GitHub 仓库地址，例如 https://github.com/nmslib/hnswlib。")
    owner, repo = match.group(1), match.group(2)
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    return owner, repo, f"https://github.com/{owner}/{repo}"


def _same_repo(a: str, b: str) -> bool:
    def norm(u: str) -> str:
        return u.strip().rstrip("/").lower().removesuffix(".git")

    return norm(a) == norm(b)


def language_of(path: str) -> str:
    return CODE_EXT.get(PurePosixPath(path).suffix.lower(), "")


def clean_readme(markdown: str) -> str:
    text = re.sub(r"<!--.*?-->", "", markdown, flags=re.S)
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", text, flags=re.S | re.I)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # images / badges
    text = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", "", text)
    text = re.sub(r"<img[^>]*>", "", text, flags=re.I)
    text = re.sub(r"</?(div|p|a|br|picture|source|span|img|h\d|details|summary|sup|sub|b|i|em|strong|center)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]{1,200}>", "", text)
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        # language switcher / pure link rows
        if stripped and re.fullmatch(r"[\s|·•\-]*(\[[^\]]{1,40}\]\([^)]*\)[\s|·•\-]*)+", stripped):
            continue
        lines.append(line.rstrip())
    return normalize_text("\n".join(lines))


def _snippet(files: dict[str, str], path: str, start: int, end: int) -> tuple[str, int, int] | None:
    text = files.get(path)
    if not text:
        return None
    rows = text.splitlines()
    if not rows:
        return None
    start = max(1, int(start or 1))
    end = min(len(rows), int(end or start))
    if end < start:
        end = start
    if end - start + 1 > SNIPPET_MAX_LINES:
        end = start + SNIPPET_MAX_LINES - 1
    body = "\n".join(rows[start - 1 : end])
    return body, start, end


def _fence(body: str, language: str) -> str:
    fence = "````" if "```" in body else "```"
    return f"{fence}{language}\n{body}\n{fence}"


def _trim_tree(tree: str, max_lines: int = 70) -> str:
    rows = [row for row in tree.splitlines() if row.strip()]
    if len(rows) <= max_lines:
        return "\n".join(rows)
    return "\n".join(rows[:max_lines] + [f"…（共 {len(rows)} 行，已截断）"])


# --------------------------------------------------------------------- from MO analysis


def find_analyzed_task(session: Session, canonical: str) -> str | None:
    """Most recent task with a usable analysis of this repository."""
    rows = session.exec(
        select(MechanismExplainerTable).order_by(MechanismExplainerTable.created_at.desc())
    ).all()
    for row in rows:
        if row.status == "ok" and _same_repo(row.source_uri, canonical):
            return row.task_id
    cards = session.exec(select(RepoCardTable).order_by(RepoCardTable.created_at.desc())).all()
    for card in cards:
        if _same_repo(card.repo_url, canonical):
            return card.task_id
    return None


def _default_loader(task_id: str, canonical: str) -> dict[str, str] | None:
    try:
        from .mechanism.source import load_source

        source = load_source(task_id, None, canonical)
    except Exception:  # pragma: no cover - defensive
        logger.warning("NOTEBOOK_REPO_SNAPSHOT_UNAVAILABLE task_id=%s", task_id)
        return None
    if source is None:
        return None
    files = dict(source.files)
    if source.tree:
        files["__tree__"] = source.tree
    return files


SnapshotLoader = Callable[[str, str], "dict[str, str] | None"]


def build_from_task(
    session: Session,
    task_id: str,
    canonical: str,
    *,
    loader: SnapshotLoader | None = None,
) -> RepoMaterial | None:
    loader = loader or _default_loader
    card_row = next(
        (
            row
            for row in session.exec(
                select(RepoCardTable).where(RepoCardTable.task_id == task_id).order_by(RepoCardTable.created_at.desc())
            ).all()
            if _same_repo(row.repo_url, canonical)
        ),
        None,
    )
    mech_row = next(
        (
            row
            for row in session.exec(
                select(MechanismExplainerTable)
                .where(MechanismExplainerTable.task_id == task_id)
                .order_by(MechanismExplainerTable.created_at.desc())
            ).all()
            if row.status == "ok" and _same_repo(row.source_uri, canonical)
        ),
        None,
    )
    files = loader(task_id, canonical) or {}
    if card_row is None and mech_row is None and not files:
        return None
    card = dict(card_row.card_data or {}) if card_row else {}
    try:
        mech = json.loads(mech_row.payload) if mech_row else {}
    except (TypeError, ValueError):
        mech = {}
    name = card.get("repo_name") or mech.get("repo_name") or canonical.rsplit("/", 1)[-1]
    chunks: list[RepoChunk] = []

    # 1. overview
    overview = [f"仓库：{name}（{canonical}）"]
    if mech.get("one_line"):
        overview.append(f"一句话机制：{mech['one_line']}")
    if card.get("project_type"):
        overview.append(f"项目类型（推断）：{card['project_type']}")
    if card.get("primary_language"):
        overview.append(f"主要语言：{card['primary_language']}")
    if card.get("entrypoints"):
        overview.append("入口脚本（推断）：" + "、".join(card["entrypoints"][:14]))
    deps = [d.split("#")[0].strip() for d in card.get("dependencies", []) if d.strip()]
    if deps:
        overview.append("主要依赖：" + "、".join(dict.fromkeys(deps[:16])))
    if card.get("test_commands"):
        overview.append("测试命令：" + "；".join(card["test_commands"][:4]))
    if card.get("license"):
        overview.append(f"许可证：{card['license']}")
    if card.get("risks"):
        overview.append("使用风险（推断）：" + "；".join(card["risks"][:5]))
    tree = files.get("__tree__")
    if tree:
        overview.append("目录结构：\n" + _trim_tree(tree))
    chunks.append(RepoChunk("\n".join(overview), {"section": "overview", "pin": True}))

    # 2. call paths (MO mechanism explainer) with real code snippets
    for path in mech.get("paths", [])[:4]:
        steps = path.get("steps", [])
        if not steps:
            continue
        entry = path.get("entry") or {}
        head = [f"调用路径「{path.get('title') or path.get('path_id')}」（阶段：{path.get('phase', '—')}）"]
        if entry.get("path"):
            head.append(f"入口：{entry['path']}:{entry.get('start_line', '?')} `{entry.get('symbol', '')}`")
        for step in steps:
            loc = (step.get("locations") or [{}])[0]
            where = f"{loc.get('path')}:{loc.get('start_line')}-{loc.get('end_line')}" if loc.get("path") else "位置未知"
            head.append(f"{step.get('order')}. {step.get('title')} — `{loc.get('symbol', '')}`（{where}）")
        chunks.append(
            RepoChunk(
                "\n".join(head),
                {"section": "call_path", "path_id": path.get("path_id"), "pin": True,
                 "title": path.get("title"), "steps": [
                     {"order": s.get("order"), "title": s.get("title"), "step_id": s.get("step_id"),
                      "symbol": ((s.get("locations") or [{}])[0]).get("symbol"),
                      "path": ((s.get("locations") or [{}])[0]).get("path")}
                     for s in steps
                 ]},
            )
        )
        for step in steps:
            loc = (step.get("locations") or [{}])[0]
            parts = [
                f"调用路径「{path.get('title')}」第 {step.get('order')} 步：{step.get('title')}",
            ]
            meta: dict[str, Any] = {"section": "call_step", "path_id": path.get("path_id"), "step_id": step.get("step_id")}
            if loc.get("path"):
                parts.append(f"位置：{loc['path']}:{loc.get('start_line')}-{loc.get('end_line')} · `{loc.get('symbol', '')}`")
                meta.update(
                    path=loc["path"], start_line=loc.get("start_line"), end_line=loc.get("end_line"),
                    symbol=loc.get("symbol"), language=loc.get("language") or language_of(loc["path"]),
                )
            if step.get("what"):
                parts.append(f"做什么：{step['what']}")
            if step.get("why"):
                parts.append(f"为什么这样设计：{step['why']}")
            if step.get("inputs"):
                parts.append("输入：" + "；".join(step["inputs"]))
            if step.get("outputs"):
                parts.append("输出：" + "；".join(step["outputs"]))
            if step.get("evidence_ids"):
                meta["evidence_ids"] = list(step["evidence_ids"])
            if loc.get("path"):
                snip = _snippet(files, loc["path"], loc.get("start_line") or 1, loc.get("end_line") or 1)
                if snip:
                    body, s0, s1 = snip
                    meta["snippet_lines"] = [s0, s1]
                    parts.append(f"代码（{loc['path']} 第 {s0}-{s1} 行）：\n" + _fence(body, meta.get("language") or ""))
            chunks.append(RepoChunk("\n".join(parts), meta))

    # 3. design highlights / misconceptions / parameters
    if mech.get("highlights"):
        rows = [f"- {h.get('title')}：{h.get('explanation')}" for h in mech["highlights"][:6]]
        chunks.append(RepoChunk("设计亮点（MO 机制分析）：\n" + "\n".join(rows), {"section": "design"}))
    if mech.get("misconceptions"):
        rows = [f"- 误解：{m.get('wrong')}\n  实际：{m.get('right')}" for m in mech["misconceptions"][:6]]
        chunks.append(RepoChunk("常见误解（MO 机制分析）：\n" + "\n".join(rows), {"section": "design"}))
    if mech.get("params"):
        rows = [
            f"- `{p.get('name')}`：{p.get('meaning')}；调大：{p.get('effect_up')}；调小：{p.get('effect_down')}"
            for p in mech["params"][:10]
        ]
        chunks.append(RepoChunk("关键参数：\n" + "\n".join(rows), {"section": "params"}))

    # 4. README
    readme_path = next((p for p in ("README.zh-CN.md", "README_zh.md", "README.md", "README.rst", "README") if files.get(p)), None)
    if readme_path:
        for index, piece in enumerate(chunk_text(clean_readme(files[readme_path]), size=1400, overlap=0)[:3]):
            chunks.append(RepoChunk(f"README（{readme_path}）片段 {index + 1}：\n{piece}", {"section": "readme", "path": readme_path}))

    # 5. key module signatures
    if mech.get("signature_map"):
        for piece in chunk_text(mech["signature_map"], size=1800, overlap=0)[:3]:
            chunks.append(RepoChunk("关键模块与函数签名：\n" + piece, {"section": "modules"}))

    # 6. paper evidence from the task's ledger
    papers = []
    for row in session.exec(select(EvidenceTable).where(EvidenceTable.task_id == task_id)).all():
        data = row.evidence_data or {}
        if data.get("source_type") != "paper":
            continue
        repo_url = data.get("repo_url")
        if repo_url and not _same_repo(repo_url, canonical):
            continue
        papers.append(data)
    papers.sort(key=lambda d: (0 if d.get("strength") == "strong" else 1, -(len(d.get("quote_or_summary") or ""))))
    for start in range(0, min(len(papers), 12), 4):
        group = papers[start : start + 4]
        rows = [
            f"- 《{(d.get('paper_title') or d.get('source_uri') or '论文')[:120]}》：{(d.get('quote_or_summary') or '')[:420]}"
            for d in group
        ]
        chunks.append(
            RepoChunk(
                "相关论文证据（来自研究任务证据账本）：\n" + "\n".join(rows),
                {"section": "paper", "evidence_ids": [d.get("id") for d in group if d.get("id")]},
            )
        )

    # 7. If the analysis had no call paths, fall back to key files from the snapshot.
    if not mech.get("paths") and files:
        chunks.extend(_key_file_chunks(files, name)[:16])

    return RepoMaterial(
        title=f"{name} 代码仓库",
        url=canonical,
        task_id=task_id,
        chunks=chunks[:MAX_REPO_CHUNKS],
        meta={
            "origin": "task_analysis",
            "repo_name": name,
            "summary": mech.get("one_line") or card.get("project_type") or "",
            "has_call_paths": bool(mech.get("paths")),
            "file_count": len([p for p in files if p != "__tree__"]),
            "entrypoints": list(card.get("entrypoints") or [])[:20],
        },
    )


def _score_key_file(path: str, repo: str) -> float:
    parts = PurePosixPath(path).parts
    if any(part.lower() in _SKIP_DIRS or part.startswith(".") for part in parts[:-1]):
        return -1
    stem = PurePosixPath(path).stem.lower()
    if stem.startswith("test") or stem.endswith("_test"):
        return -1
    if not language_of(path):
        return -1
    score = 4.0 - min(len(parts), 5) * 0.6
    if any(key == stem or stem.startswith(key) for key in _KEY_NAMES):
        score += 1.5
    if repo.lower().replace("-", "_") in path.lower().replace("-", "_"):
        score += 1.0
    # A file named after the project (hnswlib -> hnswalg.h, faiss -> faiss/IndexIVF) is usually
    # where the core algorithm lives.
    stem_key = re.sub(r"[^a-z0-9]", "", stem)
    repo_key = re.sub(r"[^a-z0-9]", "", repo.lower())
    if len(repo_key) >= 4 and stem_key[:4] == repo_key[:4]:
        score += 0.8
    return score


def _key_file_rank(path: str, text: str, repo: str) -> float:
    """Name/position score plus a size bonus: the core algorithm file is rarely the smallest."""
    lines = text.count("\n") + 1
    return _score_key_file(path, repo) + min(1.2, lines / 600)


# Line windows per key file by rank: the main file is read much deeper than helpers.
_WINDOWS_BY_RANK = (24, 8, 4)


def _key_file_chunks(files: dict[str, str], repo: str) -> list[RepoChunk]:
    ranked = sorted(
        (p for p in files if p != "__tree__" and _score_key_file(p, repo) > 0),
        key=lambda p: (-_key_file_rank(p, files[p], repo), p),
    )[:MAX_KEY_FILES]
    out: list[RepoChunk] = []
    for rank, path in enumerate(ranked):
        rows = files[path].splitlines()
        language = language_of(path)
        windows = _WINDOWS_BY_RANK[min(rank, len(_WINDOWS_BY_RANK) - 1)]
        for start in range(0, min(len(rows), FILE_WINDOW_LINES * windows), FILE_WINDOW_LINES):
            window = rows[start : start + FILE_WINDOW_LINES]
            if not any(line.strip() for line in window):
                continue
            s0, s1 = start + 1, start + len(window)
            defs = [
                line.strip()
                for line in window
                if re.match(r"\s*(def |class |struct |template|fn |func |public |static |[A-Za-z_][\w:<>,\s\*&]*\([^;]*\)\s*\{?$)", line)
            ][:6]
            header = f"源码 {path} 第 {s0}-{s1} 行" + (("；包含：" + "；".join(defs)) if defs else "")
            out.append(
                RepoChunk(
                    header + "\n" + _fence("\n".join(window), language),
                    {"section": "code", "path": path, "start_line": s0, "end_line": s1, "language": language},
                )
            )
    return out


# --------------------------------------------------------------------- from GitHub


def _github_error(exc: SourceIngestError) -> SourceIngestError:
    from . import network_config

    if "HTTP 404" in exc.message:
        return SourceIngestError("REPO_NOT_FOUND", "GitHub 上找不到这个仓库（可能不存在或是私有仓库）。")
    if "HTTP 403" in exc.message or "HTTP 429" in exc.message:
        return SourceIngestError(
            "REPO_RATE_LIMITED",
            "GitHub 接口暂时限流。可以稍后重试，或在「设置 → API 密钥」填写 GitHub Token 提高额度。",
        )
    if exc.code == "URL_FAKE_IP_BLOCKED":
        return SourceIngestError("REPO_FAKE_IP_BLOCKED", network_config.message("fake_ip_blocked"))
    if exc.code == "URL_BLOCKED":
        return SourceIngestError("REPO_URL_BLOCKED", "GitHub 域名被解析到了内网或本机地址，已被安全检查拦下。" + network_config.SETTINGS_HINT)
    if exc.code == "URL_PROXY_UNREACHABLE":
        return SourceIngestError("REPO_PROXY_UNREACHABLE", network_config.message("proxy_unreachable"))
    if exc.code == "URL_TIMEOUT":
        return SourceIngestError("REPO_TIMEOUT", network_config.message("timeout", "GitHub"))
    return SourceIngestError(
        "REPO_UNREACHABLE",
        network_config.message("unreachable", "GitHub")
        + "也可以选择已分析过该仓库的研究任务作为来源，或把 README 用「粘贴文本」添加。",
    )


async def _get_json(url: str, client: httpx.AsyncClient, max_bytes: int = 3 * 1024 * 1024) -> Any:
    fetched = await fetch_bytes(
        url, client=client, max_bytes=max_bytes, headers={"Accept": "application/vnd.github+json"}
    )
    try:
        return json.loads(_decode(fetched.data, fetched.charset))
    except ValueError as exc:
        raise SourceIngestError("REPO_FETCH_FAILED", "GitHub 返回了无法解析的内容。") from exc


async def _get_text(url: str, client: httpx.AsyncClient, max_bytes: int) -> str | None:
    try:
        fetched = await fetch_bytes(url, client=client, max_bytes=max_bytes)
    except SourceIngestError as exc:
        if exc.code == "URL_TOO_LARGE" or "HTTP 404" in exc.message:
            return None
        raise
    return _decode(fetched.data, fetched.charset)


async def fetch_github(url: str, *, client: httpx.AsyncClient | None = None) -> RepoMaterial:
    owner, repo, canonical = parse_github_url(url)
    own = client is None
    http = client or _client()
    try:
        try:
            info = await _get_json(f"https://api.github.com/repos/{owner}/{repo}", http)
            branch = info.get("default_branch") or "main"
            tree = await _get_json(
                f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1", http, max_bytes=6 * 1024 * 1024
            )
        except SourceIngestError as exc:
            raise _github_error(exc) from exc
        paths = [
            item["path"]
            for item in (tree.get("tree") or [])
            if item.get("type") == "blob" and isinstance(item.get("path"), str)
        ]
        raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/"
        files: dict[str, str] = {}
        readme = next(
            (p for p in paths if p.lower() in {"readme.zh-cn.md", "readme_zh.md"}),
            next((p for p in paths if p.lower() in {"readme.md", "readme.rst", "readme"}), None),
        )
        wanted = [readme] if readme else []
        wanted += [p for p in paths if p in _DEP_FILES][:3]
        wanted += sorted(
            (p for p in paths if _score_key_file(p, repo) > 0),
            key=lambda p: (-_score_key_file(p, repo), p),
        )[: MAX_KEY_FILES + 4]
        try:
            for path in wanted:
                text = await _get_text(raw + path, http, MAX_KEY_FILE_BYTES)
                if text is not None:
                    files[path] = text
        except SourceIngestError as exc:
            if not files:
                raise _github_error(exc) from exc
    finally:
        if own:
            await http.aclose()

    tree_lines = _tree_text(paths)
    overview = [f"仓库：{owner}/{repo}（{canonical}）"]
    if info.get("description"):
        overview.append(f"简介：{info['description']}")
    if info.get("language"):
        overview.append(f"主要语言：{info['language']}")
    if info.get("topics"):
        overview.append("主题：" + "、".join(info["topics"][:10]))
    if (info.get("license") or {}).get("spdx_id"):
        overview.append(f"许可证：{info['license']['spdx_id']}")
    if info.get("stargazers_count") is not None:
        overview.append(f"Star 数：{info['stargazers_count']}")
    overview.append(f"文件数：{len(paths)}；默认分支：{branch}")
    for dep in _DEP_FILES:
        if dep in files:
            overview.append(f"{dep}（节选）：\n" + "\n".join(files[dep].splitlines()[:30]))
            break
    overview.append("目录结构（节选）：\n" + tree_lines)
    chunks = [RepoChunk("\n".join(overview), {"section": "overview", "pin": True})]
    if readme and files.get(readme):
        for index, piece in enumerate(chunk_text(clean_readme(files[readme]), size=1400, overlap=0)[:4]):
            chunks.append(RepoChunk(f"README（{readme}）片段 {index + 1}：\n{piece}", {"section": "readme", "path": readme}))
    code_files = {p: t for p, t in files.items() if language_of(p)}
    chunks.extend(_key_file_chunks(code_files, repo))
    return RepoMaterial(
        title=f"{repo} 代码仓库",
        url=canonical,
        task_id=None,
        chunks=chunks[:MAX_REPO_CHUNKS],
        meta={
            "origin": "github",
            "repo_name": repo,
            "summary": info.get("description") or "",
            "has_call_paths": False,
            "file_count": len(paths),
            "branch": branch,
        },
    )


def _tree_text(paths: list[str], max_lines: int = 60) -> str:
    dirs: dict[str, int] = {}
    top_files: list[str] = []
    for path in paths:
        parts = path.split("/")
        if len(parts) == 1:
            top_files.append(path)
        else:
            dirs[parts[0]] = dirs.get(parts[0], 0) + 1
    rows = [f"{name}/（{count} 个文件）" for name, count in sorted(dirs.items())] + sorted(top_files)
    if len(rows) > max_lines:
        rows = rows[:max_lines] + [f"…（共 {len(rows)} 项）"]
    return "\n".join(rows)


# --------------------------------------------------------------------- tree + guide


def node_key(meta: dict[str, Any] | None) -> str:
    meta = meta or {}
    section = meta.get("section") or "other"
    if section in {"call_step", "code"} and meta.get("path"):
        return f"file:{meta['path']}"
    if section == "call_path":
        return f"path:{meta.get('path_id')}"
    return f"section:{section}"


_SECTION_LABEL = {
    "overview": ("仓库概览", "概览"),
    "readme": ("README", "文档"),
    "design": ("设计亮点与常见误解", "原理"),
    "params": ("关键参数", "原理"),
    "modules": ("关键模块签名", "代码"),
    "paper": ("相关论文证据", "论文"),
}


def build_tree(chunks: list[tuple[str, dict[str, Any]]], *, entrypoints: list[str], disabled: set[str]) -> list[dict[str, Any]]:
    """Group chunks (ref, meta) into checkable nodes with a small source guide each."""
    nodes: dict[str, dict[str, Any]] = {}
    step_index: list[dict[str, Any]] = []  # flattened call steps in order per path
    for ref, meta in chunks:
        key = node_key(meta)
        section = meta.get("section") or "other"
        node = nodes.get(key)
        if node is None:
            if key.startswith("file:"):
                path = meta["path"]
                top = path.split("/")[0] if "/" in path else "根目录"
                node = {"key": key, "kind": "file", "label": path, "group": f"代码 · {top}", "path": path,
                        "roles": [], "symbols": [], "callers": [], "callees": []}
            elif key.startswith("path:"):
                node = {"key": key, "kind": "call_path", "label": f"调用路径：{meta.get('title') or meta.get('path_id')}",
                        "group": "调用路径", "path": None, "roles": [], "symbols": [], "callers": [], "callees": []}
            else:
                label, group = _SECTION_LABEL.get(section, ("其他", "其他"))
                kind = section if section in {"overview", "readme", "design", "params", "modules", "paper"} else "other"
                node = {"key": key, "kind": kind, "label": label, "group": group, "path": meta.get("path"),
                        "roles": [], "symbols": [], "callers": [], "callees": []}
            node["refs"] = []
            nodes[key] = node
        node["refs"].append(ref)
        if section == "call_step":
            step_index.append({"key": key, "path_id": meta.get("path_id"), "symbol": meta.get("symbol"), "ref": ref})
            if meta.get("symbol") and meta["symbol"] not in node["symbols"]:
                node["symbols"].append(meta["symbol"])
        if section == "call_path":
            for step in meta.get("steps") or []:
                if step.get("path"):
                    target = nodes.get(f"file:{step['path']}")
                    if target is not None and step.get("title"):
                        target["roles"].append(step["title"])
    # roles for files that appeared after their call path chunk
    for ref, meta in chunks:
        if meta.get("section") == "call_path":
            for step in meta.get("steps") or []:
                target = nodes.get(f"file:{step.get('path')}")
                if target is not None and step.get("title") and step["title"] not in target["roles"]:
                    target["roles"].append(step["title"])
    by_path: dict[str, list[dict[str, Any]]] = {}
    for item in step_index:
        by_path.setdefault(str(item["path_id"]), []).append(item)
    for steps in by_path.values():
        for index, item in enumerate(steps):
            node = nodes[item["key"]]
            if index > 0:
                prev = steps[index - 1]
                if prev["key"] != item["key"] and prev.get("symbol") and prev["symbol"] not in node["callers"]:
                    node["callers"].append(prev["symbol"])
            if index + 1 < len(steps):
                nxt = steps[index + 1]
                if nxt["key"] != item["key"] and nxt.get("symbol") and nxt["symbol"] not in node["callees"]:
                    node["callees"].append(nxt["symbol"])
    out = []
    for node in nodes.values():
        roles = list(dict.fromkeys(node.pop("roles")))
        out.append(
            {
                **node,
                "role": "；".join(roles[:3]) or None,
                "is_entry": bool(node.get("path") and node["path"] in entrypoints),
                "enabled": node["key"] not in disabled,
            }
        )
    order = {"概览": 0, "调用路径": 1, "原理": 3, "文档": 4, "论文": 5}
    out.sort(key=lambda n: (order.get(n["group"], 2), n["group"], n["label"]))
    return out


def repo_guide(material: RepoMaterial) -> dict[str, Any]:
    """Instant (no model call) guide: summary, files to read first, suggested questions."""
    read_first: list[dict[str, str]] = []
    questions: list[str] = []
    paths = [c.meta for c in material.chunks if c.meta.get("section") == "call_path"]
    step_counts: dict[str, int] = {}
    for chunk in material.chunks:
        if chunk.meta.get("section") == "call_step" and chunk.meta.get("path"):
            step_counts[chunk.meta["path"]] = step_counts.get(chunk.meta["path"], 0) + 1
    readme = next((c.meta.get("path") for c in material.chunks if c.meta.get("section") == "readme"), None)
    if readme:
        read_first.append({"path": readme, "reason": "先弄清项目定位、安装和最小用法"})
    for meta in paths[:2]:
        steps = meta.get("steps") or []
        if steps and steps[0].get("path"):
            first = steps[0]
            read_first.append(
                {
                    "path": first["path"],
                    "reason": f"「{meta.get('title')}」流程入口 `{first.get('symbol') or first['path']}`，从这里顺着调用读",
                }
            )
            last = steps[-1]
            questions.append(
                f"「{meta.get('title')}」流程从 `{first.get('symbol') or first['path']}` 开始，依次经过哪些关键函数，每一步在做什么？"
            )
            if last.get("symbol") and last is not first:
                questions.append(f"`{last['symbol']}` 在「{meta.get('title')}」里解决了什么问题？为什么要这样设计？")
    if step_counts:
        core = max(step_counts, key=step_counts.get)
        if core not in {item["path"] for item in read_first}:
            read_first.append({"path": core, "reason": f"核心逻辑集中在这里（{step_counts[core]} 个关键步骤）"})
    if not paths:
        code = [c.meta.get("path") for c in material.chunks if c.meta.get("section") == "code" and c.meta.get("path")]
        for index, path in enumerate(list(dict.fromkeys(code))[:3]):
            reason = (
                "主体实现，核心算法大概率在这里（按文件名与规模推断）"
                if index == 0
                else "与主体实现配合的关键源码（按命名与位置推断）"
            )
            read_first.append({"path": path, "reason": reason})
    name = material.meta.get("repo_name") or material.title
    questions = [f"{name} 的核心算法是什么？它解决了什么问题？", "我应该从哪个文件开始读？按什么顺序读？", *questions]
    if any(c.meta.get("section") == "paper" for c in material.chunks):
        questions.append(f"{name} 的实现对应论文里的哪些方法？有哪些地方和论文不一致？")
    return {
        "summary": material.meta.get("summary") or "",
        "read_first": read_first[:4],
        "questions": list(dict.fromkeys(questions))[:5],
    }
