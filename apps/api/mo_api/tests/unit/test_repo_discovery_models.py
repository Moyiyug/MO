"""Unit tests for RepoDiscovery schema extensions (PRD F-015)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mo_api.models.repo_discovery import DiscoveryBrief, RecalledProject, RepoCandidate


def test_discovered_by_accepts_model_recall() -> None:
    c = RepoCandidate(
        repo_url="https://github.com/ultralytics/ultralytics",
        repo_name="ultralytics/ultralytics",
        discovered_by="model_recall",
    )
    assert c.discovered_by == "model_recall"


def test_brief_rejects_too_many_queries() -> None:
    with pytest.raises(ValidationError):
        DiscoveryBrief(
            intent="algorithm_survey",
            domain="cv",
            named_in_user_text=[],
            recalled=[],
            fill_in_queries=["a", "b", "c", "d"],
        )


def test_brief_rejects_too_many_recalled() -> None:
    recalled = [
        RecalledProject(
            brand_name=f"brand-{i}",
            owner_repo=None,
            reason="known project",
            confidence="medium",
        )
        for i in range(9)
    ]
    with pytest.raises(ValidationError):
        DiscoveryBrief(
            intent="framework_comparison",
            domain="nlp",
            named_in_user_text=[],
            recalled=recalled,
            fill_in_queries=[],
        )
