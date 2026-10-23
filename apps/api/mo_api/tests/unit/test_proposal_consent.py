from mo_api.agents.runtime import _PROPOSAL_CONSENT, _PROPOSAL_CONSENT_TOOLS, _validation_hint
from pydantic import BaseModel, ValidationError


def test_consent_words_cover_move_on_and_choice() -> None:
    assert _PROPOSAL_CONSENT_TOOLS == {"proposal.advance", "proposal.choose_direction"}
    for text in ("好，进入下一步看看全景", "我选 D1", "可以了，继续", "move on"):
        assert _PROPOSAL_CONSENT.search(text), text
    for text in ("1 两类都分开统计；2 不知道", "L5 是什么意思？", "D1 的批评我不认同"):
        assert not _PROPOSAL_CONSENT.search(text), text


def test_validation_hint_names_fields_not_values() -> None:
    class M(BaseModel):
        items: list[int]

    try:
        M.model_validate({"items": "secret-value"})
    except ValidationError as exc:
        hint = _validation_hint(exc)
    assert "items" in hint and "secret-value" not in hint


def test_seed_papers_prefers_interested_cards_and_skips_code_hosts() -> None:
    from mo_api.services.proposal_service import _seed_papers

    state = {
        "scan": [
            {"id": "P1", "kind": "paper", "url": "https://arxiv.org/abs/1"},
            {"id": "P2", "kind": "paper", "url": "https://arxiv.org/abs/2"},
            {"id": "P3", "kind": "repo", "url": "https://github.com/a/b"},
            {"id": "P4", "kind": "paper", "url": "https://github.com/c/d"},
        ],
        "landscape": [
            {"id": "L1", "refs": ["P1"], "label": None},
            {"id": "L2", "refs": ["P2", "P3"], "label": "interested"},
        ],
    }
    assert _seed_papers(state) == ["https://arxiv.org/abs/2", "https://arxiv.org/abs/1"]
