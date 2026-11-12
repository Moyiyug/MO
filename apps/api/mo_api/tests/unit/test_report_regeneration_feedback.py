import pytest

from mo_api.services.report_v3_regeneration import _changes_root_research_input

pytestmark = pytest.mark.pure_unit


@pytest.mark.parametrize(
    ("feedback", "changes_root"),
    [
        ("Update the research scope.", True),
        ("Redefine the research question.", True),
        ("Add research data sources.", True),
        ("Change only the research scope.", True),
        ("更新研究范围。", True),
        ("重新界定研究问题。", True),
        ("添加研究数据源。", True),
        ("Do not change citations; change research scope.", True),
        ("不要修改引用；更新研究范围。", True),
        ("Clarify the scope limitations.", False),
        ("Compare citations and sources.", False),
        ("Update the method limitations and constraints.", False),
        ("解释研究范围的限制。", False),
        ("比较引用来源并说明方法局限。", False),
        ("修改方法局限与约束说明。", False),
        ("Update the conclusion to clarify research scope limitations.", False),
        ("Do not change the research scope; clarify its limitations.", False),
        ("Do not ever change research scope.", False),
        ("更新结论以澄清研究范围限制。", False),
        ("不要修改研究范围；说明其限制。", False),
        ("不应修改研究范围。", False),
        ("请勿修改研究范围。", False),
    ],
)
def test_changes_root_research_input(feedback: str, changes_root: bool) -> None:
    assert _changes_root_research_input(feedback) is changes_root
