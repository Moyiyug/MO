from mo_api.services import slot_report as sr


def _paper_slot():
    return sr.Slot(
        slot_id="S5-x", section_key="gaps_and_contradictions", kind="fact",
        template="论文《HNSW》写到：在5M条128维SIFT及10M条4维随机向量上测试，召回 0.95。",
        numbers=["5M", "10M", "0.95"], paper_scoped=True,
    )


def test_public_marks_paper_slots_only():
    assert _paper_slot().public()["paper"] is True
    plain = sr.Slot("S1", "conclusion", "fact", "x。")
    assert "paper" not in plain.public()


def test_numbers_inside_the_statement_are_allowed():
    text = "论文《HNSW》在 5M 条 128 维 SIFT 和 10M 条 4 维随机向量上测得召回 0.95。"
    reason = sr.check_sentence(text, [_paper_slot()], kind="fact", allowed_terms=set(), status="证据支持")
    assert not reason.startswith("number"), reason


def test_paper_slot_still_needs_citation_form():
    text = "在 5M 条 128 维 SIFT 和 10M 条 4 维随机向量上测得召回 0.95。"
    assert sr.check_sentence(text, [_paper_slot()], kind="fact", allowed_terms=set(), status="证据支持") == "paper_subject"
