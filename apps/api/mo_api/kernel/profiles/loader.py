"""YAML agent profiles (dsh agent profiles: one declarative file per agent).

Each profile carries the legacy skill definition verbatim (id, version, purpose,
allowed_tools, stop_conditions, response_rules) plus kernel fields: flow (which
MO_KERNEL_<FLOW> flag routes it), model hints, sandbox preset and approval policy.
The catalog built from YAML is tested to equal ``build_skill_catalog()``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from ...agents.skills.catalog import SkillCatalog, SkillDefinition

PROFILE_DIR = Path(__file__).parent / "agents"


class ModelHints(BaseModel):
    model_config = ConfigDict(extra="forbid")
    need_reasoning: bool = False
    long_context: bool = False


class AgentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    version: str
    flow: Literal["proposal", "guided", "report", "qa", "repo"]
    purpose: str
    allowed_tools: list[str]
    stop_conditions: list[str]
    response_rules: list[str]
    model: ModelHints = ModelHints()
    sandbox_preset: Literal["read-only", "workspace-write", "danger-full-access"] = "read-only"
    approval_policy: Literal["ask", "never"] = "ask"

    def skill(self) -> SkillDefinition:
        return SkillDefinition(id=self.id, version=self.version, purpose=self.purpose,
                               allowed_tools=frozenset(self.allowed_tools),
                               stop_conditions=tuple(self.stop_conditions),
                               response_rules=tuple(self.response_rules))


@lru_cache(maxsize=4)
def load_profiles(directory: str | None = None) -> tuple[AgentProfile, ...]:
    root = Path(directory) if directory else PROFILE_DIR
    out = []
    for path in sorted(root.glob("*.yaml")):
        profile = AgentProfile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        if path.stem != profile.id:
            raise ValueError(f"profile file {path.name} must be named after its id {profile.id}")
        out.append(profile)
    return tuple(out)


def profile_catalog(directory: str | None = None) -> SkillCatalog:
    return SkillCatalog([p.skill() for p in load_profiles(directory)])


def flow_map(directory: str | None = None) -> dict[str, str]:
    return {p.id: p.flow for p in load_profiles(directory)}


def get_profile(skill_id: str) -> AgentProfile | None:
    return next((p for p in load_profiles() if p.id == skill_id), None)
