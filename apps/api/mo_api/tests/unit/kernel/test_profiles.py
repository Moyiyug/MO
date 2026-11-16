from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.kernel.adapter import SKILL_FLOW
from mo_api.kernel.profiles.loader import load_profiles, profile_catalog


def _key(cat):
    return sorted(((s.id, s.version), s.model_dump()) for s in cat.all())


def test_yaml_profiles_equal_legacy_catalog():
    assert _key(profile_catalog()) == _key(build_skill_catalog())
    assert len(load_profiles()) == 10


def test_flow_map_and_hints_match_runtime_literals():
    assert SKILL_FLOW == {"proposal-mentor": "proposal", "research-discussion": "proposal", "reproduction-workbench": "proposal", "guided-tutor": "guided", "task-workflow": "report",
                          "literature-scout": "report", "report-critic": "report", "research-design": "repo",
                          "evidence-qa": "qa", "notebook-qa": "qa"}
    hints = {p.id: p.model for p in load_profiles()}
    # mirrors need_reasoning / long_context sets inline in AgentTurnRuntime.run
    assert {k for k, h in hints.items() if h.need_reasoning} == {"research-design", "report-critic"}
    assert {k for k, h in hints.items() if h.long_context} == {"evidence-qa", "research-design", "report-critic"}


def test_business_profiles_never_get_exec_sandbox():
    assert {p.sandbox_preset for p in load_profiles()} == {"read-only"}
    assert {p.approval_policy for p in load_profiles()} == {"ask"}
