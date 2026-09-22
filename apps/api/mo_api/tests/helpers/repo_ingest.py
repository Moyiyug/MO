"""Synthetic repo digest generation and deterministic fake embeddings (T1)."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from mo_api.storage.vector_store import _chunk_text

_MANIFEST_PATH = (
    Path(__file__).resolve().parents[1] / "fixtures" / "repo_ingest" / "manifest.json"
)

_NL_SENTENCES = (
    "This synthetic fixture documents installation, entrypoints, and limits.",
    "Use the root dependency manifests rather than copying vendor trees.",
    "Known boundaries: no network clone, no paid API, and no GPU provider.",
    "Natural-language notes mix English and 中文 so retrieval is bilingual.",
    "Do not treat this generated corpus as a reconstructed historical digest.",
)

_SOURCE_STEMS = (
    "def handle_request(payload):\n    return {'ok': True, 'n': %d}\n",
    "class Worker:\n    def run(self, item):\n        return item + %d\n",
    "CONFIG = {'timeout': %d, 'retries': 2}\n",
)


@dataclass(frozen=True)
class SyntheticDigest:
    scenario: str
    seed: int
    content: dict[str, str]
    tree: str
    summary: str
    source_uri: str
    file_hashes: dict[str, str]
    content_hash: str
    file_count: int
    chunk_count: int
    kind_counts: dict[str, int]


class AllowExecutionGuard:
    """Test double whose checkpoint always succeeds."""

    def checkpoint(self) -> None:
        return None


class DeterministicFakeEmbeddingFunction(EmbeddingFunction[Documents]):
    """Fixed 384-d hash embedding for ordinary repo/vector tests. No ONNX."""

    DIM = 384

    def __init__(self) -> None:
        self._dim = self.DIM

    @staticmethod
    def name() -> str:
        return "mo_deterministic_fake"

    def get_config(self) -> dict[str, Any]:
        return {"dim": self.DIM}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> DeterministicFakeEmbeddingFunction:
        return DeterministicFakeEmbeddingFunction()

    def default_space(self) -> str:
        return "l2"

    def is_legacy(self) -> bool:
        return False

    def __call__(self, input: Documents) -> Embeddings:
        return [self._embed_one(text) for text in input]

    def _embed_one(self, text: str) -> np.ndarray:
        needed = self.DIM * 2
        raw = bytearray()
        material = text.encode("utf-8")
        counter = 0
        while len(raw) < needed:
            raw.extend(
                hashlib.sha256(material + counter.to_bytes(4, "little")).digest()
            )
            counter += 1
        ints = np.frombuffer(bytes(raw[:needed]), dtype=np.uint16).astype(np.float32)
        vec = (ints / 32767.5) - 1.0
        norm = float(np.linalg.norm(vec))
        if norm == 0.0:
            vec[0] = 1.0
        else:
            vec = vec / norm
        return vec.astype(np.float32)


def load_manifest() -> dict[str, Any]:
    return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))


def _rng(seed: int, *parts: str) -> random.Random:
    material = f"{seed}:" + ":".join(parts)
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return random.Random(int(digest[:16], 16))


def _target_chars(chunk_count: int) -> int:
    if chunk_count <= 1:
        return 720
    return 1500 + (chunk_count - 1) * 1300 - 40


def _allocate_chunks(file_count: int, chunk_count: int, rng: random.Random) -> list[int]:
    chunk_count = max(chunk_count, file_count)
    alloc = [1] * file_count
    remaining = chunk_count - file_count
    index = 0
    while remaining > 0:
        extra = min(remaining, rng.randint(1, 6))
        alloc[index % file_count] += extra
        remaining -= extra
        index += 1
    return alloc


def _nl_body(path: str, target: int, rng: random.Random) -> str:
    lines = [
        f"# {path}",
        "",
        f"Synthetic notes for `{path}`.",
        "安装依赖见 pyproject.toml 与 requirements.txt。",
        "Limits: offline fixture, no public clone, no paid model.",
    ]
    while sum(len(line) + 1 for line in lines) < target:
        lines.append(f"{rng.choice(_NL_SENTENCES)} token={rng.randrange(1 << 30)}.")
    text = "\n".join(lines)
    if len(text) < target:
        text += "\n" + ("padding-%s " % rng.randrange(1 << 20)) * (
            (target - len(text)) // 16 + 1
        )
    return text[:target]


def _source_body(path: str, target: int, rng: random.Random) -> str:
    lines = [
        f"# synthetic module {path}",
        f"MODULE_ID = {rng.randrange(1 << 30)!r}",
        "def main():",
        "    print('synthetic entry')",
        "",
    ]
    text = "\n".join(lines)
    while len(text) < target:
        text += _SOURCE_STEMS[rng.randrange(len(_SOURCE_STEMS))] % rng.randrange(1 << 20)
        text += f"marker_{rng.randrange(1 << 30)} = {path!r}\n"
    return text[:target]


def _json_body(path: str, target: int, rng: random.Random) -> str:
    records = []
    payload: dict[str, Any] = {"path": path, "kind": "json", "records": records}
    text = json.dumps(payload, ensure_ascii=False)
    index = 0
    while len(text) < target:
        records.append(
            {
                "i": index,
                "token": rng.randrange(1 << 30),
                "note": f"json fixture {path}",
            }
        )
        index += 1
        text = json.dumps(payload, ensure_ascii=False)
    return text


def _toml_body(path: str, target: int, rng: random.Random) -> str:
    header = (
        "[project]\n"
        'name = "synthetic-fixture"\n'
        'version = "0.0.1"\n'
        "dependencies = [\n"
        '  "httpx>=0.27",\n'
        '  "pydantic>=2.0",\n'
        "]\n\n"
        "[tool.pytest.ini_options]\n"
        "testpaths = [\"tests\"]\n"
    )
    comments = []
    text = header
    while len(text) < target:
        comments.append(f"# token {path} {rng.randrange(1 << 30)}")
        text = header + "\n".join(comments) + "\n"
    return text[:target]


def _body_for(path: str, kind: str, target: int, rng: random.Random) -> str:
    if path == "README.md":
        prefix = (
            "# Synthetic research fixture\n\n"
            "Install with `pip install -e .` using pyproject.toml.\n"
            "Entry is `src/main.py`; HTTP wrapper is `src/app.py`.\n"
            "See examples/quickstart.py. Tests: `python -m pytest`.\n"
            "限制：离线合成语料，不能当作历史任务的完整 digest。\n"
        )
        rest = _nl_body(path, max(target - len(prefix), 80), rng)
        return (prefix + rest)[:target]
    if path == "LICENSE":
        return ("MIT License\n\nCopyright (c) 2026 MO synthetic fixture\n" + _nl_body(path, target, rng))[:target]
    if path == "pyproject.toml":
        return _toml_body(path, target, rng)
    if path == "requirements.txt":
        text = "httpx>=0.27\npydantic>=2.0\n"
        while len(text) < target:
            text += f"unused-pkg-{rng.randrange(1 << 20)}==1.0.{rng.randrange(9)}\n"
        return text[:target]
    if path == "package.json":
        payload = {
            "name": "synthetic-fixture",
            "version": "0.0.1",
            "scripts": {"test": "pytest"},
            "dependencies": {"left-pad": "1.3.0"},
        }
        extra: list[str] = []
        text = json.dumps(payload, indent=2)
        while len(text) < target:
            extra.append(f"note-{rng.randrange(1 << 30)}")
            payload["notes"] = extra
            text = json.dumps(payload, indent=2)
        return text
    if path == "src/main.py":
        prefix = (
            "def main():\n"
            "    print('synthetic application entrypoint')\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    main()\n\n"
        )
        return (prefix + _source_body(path, target, rng))[:target]
    if path == "src/app.py":
        prefix = (
            "def handle_request(payload):\n"
            "    return {'ok': True, 'echo': payload}\n\n"
        )
        return (prefix + _source_body(path, target, rng))[:target]
    if path == "examples/quickstart.py":
        prefix = (
            "from src.main import main\n"
            "\n"
            "def quickstart():\n"
            "    main()\n\n"
        )
        return (prefix + _source_body(path, target, rng))[:target]
    if path == "tests/test_main.py":
        prefix = (
            "from src.main import main\n"
            "\n"
            "def test_main_entrypoint():\n"
            "    main()\n\n"
        )
        return (prefix + _source_body(path, target, rng))[:target]
    if kind == "json":
        return _json_body(path, target, rng)
    if kind == "source":
        return _source_body(path, target, rng)
    return _nl_body(path, target, rng)


def _plan_paths(
    *,
    file_count: int,
    must_have: list[str],
    rng: random.Random,
) -> list[tuple[str, str]]:
    planned: list[tuple[str, str]] = []
    used = set()
    must_kinds = {
        "README.md": "nl",
        "LICENSE": "nl",
        "pyproject.toml": "source",
        "requirements.txt": "source",
        "package.json": "json",
        "src/main.py": "source",
        "src/app.py": "source",
        "examples/quickstart.py": "source",
        "tests/test_main.py": "source",
    }
    for path in must_have:
        planned.append((path, must_kinds.get(path, "nl")))
        used.add(path)
    templates = (
        ("src/mod_%d.py", "source"),
        ("docs/topic_%d.md", "nl"),
        ("data/sample_%d.json", "json"),
        ("examples/ex_%d.py", "source"),
        ("tests/test_extra_%d.py", "source"),
    )
    index = 0
    while len(planned) < file_count:
        pattern, kind = templates[index % len(templates)]
        path = pattern % (index // len(templates))
        index += 1
        if path in used:
            continue
        used.add(path)
        planned.append((path, kind))
    return planned


def generate_synthetic_digest(
    *, scenario: str, seed: int | None = None
) -> SyntheticDigest:
    manifest = load_manifest()
    if seed is None:
        seed = int(manifest["seed"])
    scenarios = manifest["scenarios"]
    if scenario not in scenarios:
        raise ValueError(f"unknown synthetic scenario: {scenario}")
    spec = scenarios[scenario]
    if spec.get("declared") and spec.get("implemented") is False:
        raise ValueError(f"scenario {scenario} is declared for later tasks")
    file_count = int(spec["approx_files"])
    chunk_count = int(spec["approx_chunks"])
    must_have = list(manifest["must_have_paths"])
    rng = _rng(seed, scenario, "plan")
    paths = _plan_paths(file_count=file_count, must_have=must_have, rng=rng)
    alloc = _allocate_chunks(len(paths), chunk_count, rng)
    content: dict[str, str] = {}
    kind_counts: dict[str, int] = {"nl": 0, "source": 0, "json": 0}
    for (path, kind), chunks in zip(paths, alloc, strict=True):
        body_rng = _rng(seed, scenario, path, kind)
        content[path] = _body_for(path, kind, _target_chars(chunks), body_rng)
        kind_counts[kind] = kind_counts.get(kind, 0) + 1
    file_hashes = {
        path: hashlib.sha256(body.encode("utf-8")).hexdigest()
        for path, body in content.items()
    }
    fingerprint = "".join(f"{path}:{file_hashes[path]}\n" for path in sorted(file_hashes))
    actual_chunks = sum(len(_chunk_text(body)) for body in content.values())
    return SyntheticDigest(
        scenario=scenario,
        seed=seed,
        content=content,
        tree="\n".join(sorted(content)),
        summary=f"synthetic {scenario} seed={seed}",
        source_uri=f"synthetic://{scenario}/{seed}",
        file_hashes=file_hashes,
        content_hash=hashlib.sha256(fingerprint.encode("utf-8")).hexdigest(),
        file_count=len(content),
        chunk_count=actual_chunks,
        kind_counts=kind_counts,
    )


class _Clock:
    def __init__(self) -> None:
        from datetime import datetime, timezone

        self.value = datetime(2026, 9, 22, tzinfo=timezone.utc)

    def now(self):
        return self.value

    def advance(self, *, seconds: int) -> None:
        from datetime import timedelta

        self.value += timedelta(seconds=seconds)


class _CountingGateway:
    def __init__(self) -> None:
        self.call_count = 0
        self.profile_id = "fake-fast"
        self.result = (
            '{"project_type":"library","entrypoints":["main.py"],"risks":["low coverage"]}'
        )
        self.error: Exception | None = None
        self.on_call = None
        self.recipe_ids: list[str] = []

    def profile_id_for_role(self, _role: object) -> str:
        return self.profile_id

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.call_count += 1
        self.recipe_ids.append(recipe_id)
        if self.on_call is not None:
            self.on_call()
        if self.error is not None:
            raise self.error
        return self.result


def _harness_digest():
    from mo_api.models.repo import RepoDigest

    content = {
        "README.md": "# Fixture\nInstall from the manifests.\n",
        "LICENSE": "MIT License\nCopyright (c) 2026\n",
        "requirements.txt": "requests>=2.0\nflask==3.0\n",
        "src/main.py": "def main():\n    return 1\n",
        "pyproject.toml": (
            "[project]\n"
            'name = "fixture"\n'
            'version = "0.0.1"\n'
            "dependencies = [\"numpy>=1.0\", \"pandas\"]\n"
        ),
        "package.json": (
            '{"name":"fixture","scripts":{"test":"pytest"},'
            '"dependencies":{"left-pad":"1.0.0"}}\n'
        ),
        "docs/index.md": "# Docs\n",
        "tests/test_main.py": "def test_main():\n    assert True\n",
    }
    return RepoDigest(
        summary="Synthetic card fixture",
        tree="\n".join(sorted(content)),
        content=content,
        source_uri="https://github.com/o/r",
    )


class IngestHarness:
    """Wraps RepoIngestService. Failpoints stop at persistence boundaries only."""

    def __init__(self, engine, work_dir: Path) -> None:
        self.engine = engine
        self.work_dir = Path(work_dir)
        self.clock = _Clock()
        self.ttl = 120
        self.owner_id = "owner-card"
        self.task_id = "card-task"
        self.plan_version = 1
        from mo_api.agents.repo_card import CARD_PROMPT_VERSION

        self.gateway = _CountingGateway()
        self.digest = _harness_digest()
        self.prompt_version = CARD_PROMPT_VERSION
        self.static_fallback = False
        self.failpoint: str | None = None
        self.service = None
        self.repo = None
        self.store = None
        self.candidate = None
        self.record_id: str | None = None

    async def run_until(self, failpoint: str) -> None:
        from mo_api.models.repo_ingest import RepoIngestNeedsReview

        await self._ensure_ready()
        self.failpoint = failpoint
        self.service = self._service(failpoint)
        try:
            await self.service.run_serial_card()
        except RepoIngestNeedsReview:
            return

    async def restart_and_resume(self) -> None:
        await self._ensure_ready()
        self.failpoint = None
        self.service = self._service(None)
        await self.service.run_serial_card()

    def card_count(self) -> int:
        from sqlmodel import Session, select

        from mo_api.storage.tables import RepoCardTable

        with Session(self.engine) as session:
            rows = session.exec(
                select(RepoCardTable).where(RepoCardTable.task_id == self.task_id)
            ).all()
        return len(rows)

    def published_repo_count(self) -> int:
        records = self._records()
        return sum(
            1 for row in records if row.published_collection and row.card_id
        )

    def evidence_count(self) -> int:
        from sqlmodel import Session, select

        from mo_api.storage.tables import EvidenceTable

        with Session(self.engine) as session:
            rows = session.exec(
                select(EvidenceTable).where(EvidenceTable.task_id == self.task_id)
            ).all()
        return len(rows)

    def current_record(self):
        rows = self._records()
        if len(rows) != 1:
            raise AssertionError(f"expected one ingest record, found {len(rows)}")
        return rows[0]

    def approve_card_retry(self) -> None:
        if self.service is None:
            self.service = self._service(None)
        self.service.approve_card_retry()

    def _records(self):
        if self.repo is None:
            raise AssertionError("ingest harness is not ready")
        return self.repo.list_by_task(self.task_id)

    def _service(self, failpoint: str | None):
        from mo_api.agents.repo_card import CARD_PROMPT_VERSION
        from mo_api.services.repo_ingest_service import RepoIngestService

        return RepoIngestService(
            self.engine,
            gateway=self.gateway,
            vector_store=self.store,
            owner_id=self.owner_id,
            task_id=self.task_id,
            plan_version=self.plan_version,
            source_uri=self.digest.source_uri,
            digest=self.digest,
            candidate=self.candidate,
            prompt_version=self.prompt_version or CARD_PROMPT_VERSION,
            failpoint=failpoint,
            clock=self.clock,
            static_fallback=self.static_fallback,
            ttl_seconds=self.ttl,
        )

    async def _ensure_ready(self) -> None:
        if self.candidate is not None:
            return
        import hashlib

        from sqlmodel import Session

        from mo_api.models.repo_ingest import RepoIdentity
        from mo_api.config import get_settings
        from mo_api.services.repo_ingest_service import default_input_config
        from mo_api.storage.repo_chunking import iter_chunks
        from mo_api.storage.repo_ingest_repository import RepoIngestRepository
        from mo_api.storage.repositories import ExecutionLeaseRepository
        from mo_api.storage.tables import TaskTable
        from mo_api.storage.vector_store import TaskVectorStore

        with Session(self.engine) as session:
            session.add(
                TaskTable(
                    id=self.task_id,
                    goal="card ingest",
                    repo_urls=[self.digest.source_uri],
                    paper_urls=[],
                    output_language="zh",
                    permissions={},
                    status="EXECUTING",
                )
            )
            session.commit()
            ExecutionLeaseRepository(session, now=self.clock.now).acquire(
                self.task_id, self.owner_id, ttl_seconds=self.ttl
            )
        self.repo = RepoIngestRepository(self.engine, now=self.clock.now)
        record = self.repo.get_or_create(
            self.task_id,
            self.plan_version,
            self.digest.source_uri,
            default_input_config(get_settings()),
        )
        self.record_id = record.id
        digest_hash = hashlib.sha256(self.digest.summary.encode("utf-8")).hexdigest()
        identity = RepoIdentity(
            self.task_id,
            self.plan_version,
            self.digest.source_uri,
            digest_hash,
            None,
        )
        chunks = list(iter_chunks(identity, self.digest.content))
        self.store = TaskVectorStore(
            self.task_id,
            persist_dir=str(self.work_dir / "chroma"),
            plan_version=self.plan_version,
        )
        self.candidate = await self.store.build_candidate(
            record.id, identity, chunks, "cardbuild", guard=AllowExecutionGuard()
        )


def ingest_harness(engine, work_dir: Path) -> IngestHarness:
    return IngestHarness(engine, work_dir)
