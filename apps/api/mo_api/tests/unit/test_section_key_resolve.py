from mo_api.services.agent_research_facade import _resolve_section_key


def test_resolve_section_key_accepts_canonical_and_titles():
    assert _resolve_section_key("method_comparison") == "method_comparison"
    assert _resolve_section_key("方法对比：数字和条件") == "method_comparison"
    assert _resolve_section_key("方法对比") == "method_comparison"
    assert _resolve_section_key("Conclusion") == "conclusion"
    assert _resolve_section_key("not-a-section") is None
