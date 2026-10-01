"""Atomic section revision requests. Servers keep unit ids; hashes follow the text."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .report_support import FrozenDTO
from .report_v3 import CanonicalSectionKey


class UnitReplacement(FrozenDTO):
    unit_id: str
    text: str
    support_ids: tuple[str, ...]


class SectionRevision(FrozenDTO):
    section_key: CanonicalSectionKey
    base_fingerprint: str
    replacements: tuple[UnitReplacement, ...]
    deleted_optional_unit_ids: tuple[str, ...] = ()
    resolves_issue_fingerprints: tuple[str, ...] = ()
    payload_version: int = 1
    authorized_unit_ids: tuple[str, ...] = ()
    prior_texts: tuple[str, ...] = ()


class NarrativeUnit(FrozenDTO):
    unit_id: str
    position: int = Field(ge=0)
    role: Literal[
        "assertion",
        "source_attribution",
        "scope",
        "proposal",
        "gap",
        "structural",
    ]
    text: str
    support_ids: tuple[str, ...] = ()
    optional: bool = False
