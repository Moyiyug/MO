"""P5-01 paper models and settings. Offline; does not read .env."""

from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from mo_api.config import Settings
from mo_api.models.research_artifact import ArtifactType
from mo_api.models.paper import (
    CardField,
    PaperIds,
    normalize_arxiv_id,
    normalize_doi,
    normalize_title,
    paper_url,
)
from mo_api.models.report_v3 import ReportSnapshot, ReportSnapshotProvenance, ReportSnapshotStatus


def test_normalize_arxiv_id():
    assert normalize_arxiv_id("arXiv:1603.09320v4") == "1603.09320"
    assert normalize_arxiv_id("https://arxiv.org/pdf/1603.09320v2.pdf") == "1603.09320"
    assert normalize_arxiv_id("https://arxiv.org/abs/1603.09320v2") == "1603.09320"
    assert normalize_arxiv_id("cs/0112017") == "cs/0112017"
    assert normalize_arxiv_id("hello") is None
    assert normalize_arxiv_id(None) is None
    assert normalize_arxiv_id("") is None


def test_normalize_doi():
    assert normalize_doi("https://doi.org/10.1109/TPAMI.2018.2889473.") == (
        "10.1109/tpami.2018.2889473"
    )
    assert normalize_doi("doi:10.1145/ABC") == "10.1145/abc"
    assert normalize_doi("not-a-doi") is None
    assert normalize_doi(None) is None


def test_normalize_title():
    assert normalize_title("  HNSW: Efficient  Graph-Search! ") == "hnsw efficient graph search"


def test_paper_ids_key_priority():
    ids = PaperIds(
        arxiv_id="arXiv:1603.09320v4",
        doi="https://doi.org/10.1145/ABC",
        openalex_id="W1",
        s2_id="abc",
    )
    assert ids.arxiv_id == "1603.09320"
    assert ids.doi == "10.1145/abc"
    assert ids.key == "arxiv:1603.09320"
    assert paper_url(ids) == "https://arxiv.org/abs/1603.09320"

    by_doi = PaperIds(doi="10.1145/ABC", openalex_id="W1", s2_id="abc")
    assert by_doi.key == "doi:10.1145/abc"
    assert paper_url(by_doi) == "https://doi.org/10.1145/abc"

    by_openalex = PaperIds(openalex_id="https://openalex.org/W9", s2_id="abc")
    assert by_openalex.key == "openalex:W9"
    assert paper_url(by_openalex) == "https://openalex.org/W9"

    by_s2 = PaperIds(s2_id="abc")
    assert by_s2.key == "s2:abc"
    assert paper_url(by_s2) == "https://www.semanticscholar.org/paper/abc"


def test_paper_ids_all_empty_rejected():
    with pytest.raises(ValidationError):
        PaperIds()
    with pytest.raises(ValidationError):
        PaperIds(arxiv_id="hello", doi="not-a-doi")
    with pytest.raises(ValidationError):
        PaperIds(arxiv_id="", doi=None, openalex_id="  ", s2_id="")


def test_card_field_lengths():
    CardField(text="x" * 400, quote="y" * 300, section="z" * 40)
    with pytest.raises(ValidationError):
        CardField(text="x" * 401, quote="ok", section="intro")
    with pytest.raises(ValidationError):
        CardField(text="ok", quote="y" * 301, section="intro")
    with pytest.raises(ValidationError):
        CardField(text="ok", quote="quote", section="s" * 41)


def test_settings_defaults(monkeypatch):
    for name in (
        "PAPER_SCOUT",
        "PAPER_SCOUT_MAX_CALLS",
        "SEMANTIC_SCHOLAR_API_KEY",
        "OPENALEX_API_KEY",
        "PAPER_SCOUT_CONTACT_EMAIL",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert settings.paper_scout is False
    assert settings.paper_scout_max_calls == 9
    assert settings.semantic_scholar_api_key == ""
    assert settings.openalex_api_key == ""
    assert settings.paper_scout_sources == [
        "arxiv",
        "openalex",
        "semantic_scholar",
        "crossref",
    ]
    assert "semantic_scholar_api_key" not in {
        "database_url",
        "checkpoint_db_path",
        "execute_checkpoint_db_path",
        "chroma_index_dir",
        "paper_index_dir",
        "runtime_dir",
        "model_profiles_path",
        "sandbox_workdir_base",
    }


def test_snapshot_papers_optional():
    payload = {
        "id": "s",
        "task_id": "t",
        "version": 1,
        "report_template": "method_selection",
        "artifact_references": [
            {"artifact_type": ArtifactType.RESEARCH_BRIEF.value, "artifact_id": "a1", "version": 1}
        ],
        "sections": [],
        "markdown": "# Report",
        "status": ReportSnapshotStatus.DRAFT.value,
        "provenance": {
            "renderer_name": "v3",
            "renderer_version": "1",
            "source_fingerprint": "sha256:x",
        },
        "created_at": datetime(2026, 10, 13, tzinfo=timezone.utc).isoformat(),
    }
    snapshot = ReportSnapshot.model_validate(payload)
    assert snapshot.papers is None
    assert snapshot.mechanism is None
    round_trip = ReportSnapshot.model_validate(snapshot.model_dump(mode="json"))
    assert round_trip.papers is None
    assert round_trip.provenance == ReportSnapshotProvenance(
        renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"
    )


def test_paper_model_module_has_no_network_imports():
    source = Path(__import__("mo_api.models.paper", fromlist=["paper"]).__file__).read_text(
        encoding="utf-8"
    )
    for banned in ("httpx", "requests", "urllib", "aiohttp", "socket"):
        assert banned not in source
