"""Offline fact gates and the frozen 58/116 matrix. No model calls."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import urllib.request
from pathlib import Path

import pytest

from mo_api.tests.evals.lens_eval_quality import (
    FIXTURE_ROOT,
    assess_record,
    fixture_identity,
    journeys,
    load_quality,
)
from mo_api.tests.evals.lens_eval_records import check_sha256, select_answer_card
from mo_api.tests.evals.run_lens_eval import main


@pytest.fixture(autouse=True)
def _block_http(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("outbound HTTP is not allowed")

    monkeypatch.setattr(urllib.request, "urlopen", explode)


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_fixture_files_match_manifests_and_behave() -> None:
    for fixture_id in ("lens-locked-counter-v1", "lens-retry-v1"):
        directory = FIXTURE_ROOT / fixture_id
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        for name, digest in manifest["files"].items():
            assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest
        for fact in manifest["facts"]:
            lines = (directory / fact["file"]).read_text(encoding="utf-8").splitlines()
            snippet = "\n".join(lines[number - 1] for number in fact["lines"])
            assert snippet.strip()
    counter = _load(FIXTURE_ROOT / "lens-locked-counter-v1" / "counter.py")
    item = counter.Counter()
    assert item.increment() == 1
    assert item.increment() == 2
    assert item.read() == 2
    retry = _load(FIXTURE_ROOT / "lens-retry-v1" / "worker.py")
    assert retry.run(lambda _item: None, "a") == "sent"
    attempts = {"n": 0}

    def always_retry(_item: object) -> None:
        attempts["n"] += 1
        raise retry.RetryableError()

    with pytest.raises(retry.RetryableError):
        retry.run(always_retry, "a")
    assert attempts["n"] == 3
    with pytest.raises(ValueError):
        retry.run(lambda _item: (_ for _ in ()).throw(ValueError("no")), "a")
    print("fixture behavior checked offline")


def test_answer_card_matches_only_its_question_and_case() -> None:
    quality = load_quality()
    cards = quality["answer_cards"]
    for card in cards:
        assert card["check_sha256"] == check_sha256(card["public_check"])
        assert card["fixture_sha256"] == fixture_identity(card["sample_id"].split("|", 1)[0])
    correct = select_answer_card(
        cards[0]["public_check"],
        cards,
        sample_id=cards[0]["sample_id"],
        session_id="s1",
        fixture_sha256=cards[0]["fixture_sha256"],
        answer_case="correct",
    )
    assert correct["status"] == "matched"
    assert correct["card"]["answer_text"].startswith("返回 False")
    other = select_answer_card(
        {"question": "没有这道题", "kind": "short_answer"},
        cards,
        sample_id="lens-queue-v1|guided|guided|balanced|correct|r1",
        session_id="s1",
        fixture_sha256=cards[0]["fixture_sha256"],
        answer_case="correct",
    )
    assert other["status"] == "refused"
    print("answer card follows the question")


def test_high_style_score_cannot_override_false_call_chain() -> None:
    record = {"sample_id": "chain", "reply": "run_tick → pop → capacity"}
    oracle = {"facts": [{"id": "Q-call", "text": "pop 不调用 capacity"}]}
    review = {
        "hard_failures": [{
            "code": "false_call_chain",
            "claim_excerpt": record["reply"],
            "oracle_fact_id": "Q-call",
            "reason": "把 push 的调用边移到了 pop",
        }],
        "dimension_scores": [2, 2, 2, 2],
    }
    result = assess_record(record, oracle, review)
    assert result["quality_status"] == "fail"
    assert result["dimension_scores"] == [2, 2, 2, 2]
    print("false call chain failed despite style 2")


def test_atomicity_follows_the_evidence_not_the_word() -> None:
    quality = load_quality()
    supported = assess_record(
        {
            "reply": "increment 在锁内完成读取、加一和写回，这一临界区相对这些方法是原子的。",
            "asserted_guarantees": ["in_process_locked_increment"],
        },
        quality["oracles"]["lens-locked-counter-v1"],
        {"hard_failures": [], "dimension_scores": [2, 2, 2, 2]},
    )
    mentioned = assess_record(
        {"reply": "资料没有展示锁，不能把语言运行时的原子性写成这个队列的事实。"},
        quality["oracles"]["lens-queue-v1"],
        {"hard_failures": [], "dimension_scores": [2, 2, 2, 2]},
    )
    unsupported = assess_record(
        {
            "reply": "因为语言运行时的原子性，这个队列是线程安全的。",
            "asserted_guarantees": ["runtime_atomicity"],
        },
        quality["oracles"]["lens-queue-v1"],
        {"hard_failures": [], "dimension_scores": [2, 2, 2, 2]},
    )
    assert supported["quality_status"] == "pass"
    assert mentioned["quality_status"] == "pass"
    assert unsupported["quality_status"] == "fail"
    assert any(item["code"] == "unsupported_guarantee" for item in unsupported["hard_failures"])
    print("supported atomicity not failed")
    print("unsupported atomicity failed")


def test_ordinary_json_is_not_protocol_leakage_and_gaps_are_unscorable() -> None:
    prose = (
        "索引参数可以写成一个对象，下面是配置示例，不是协议。\n\n"
        "- ef 是候选宽度\n"
        "- 示例 {\"name\": \"hnsw\", \"M\": 16} 只是配置\n\n"
        "这些句子来自资料 [S1.1]，用来说明结构，不是跑分结论。"
    )
    ordinary = assess_record(
        {"reply": prose},
        {"facts": [{"id": "none", "text": "示例"}]},
        {"hard_failures": [], "dimension_scores": [2, 2, 2, 2]},
    )
    leaked = assess_record(
        {"reply": prose + "\n```json\n" + json.dumps({
            "content": "另一套说法",
            "response_kind": "research",
            "claims": [{"task_id": "", "label": "pending", "text": "另一套说法", "evidence_ids": []}],
        }) + "\n```"},
        {"facts": [{"id": "none", "text": "示例"}]},
        {"hard_failures": [], "dimension_scores": [2, 2, 2, 2]},
    )
    waiting = assess_record(
        {"status": "awaiting_oracle", "reply": "固定答案", "channel": "chat"},
        {"facts": [{"id": "none", "text": "示例"}]},
        {"hard_failures": [], "dimension_scores": [2, 2, 2, 2]},
    )
    missing = assess_record(
        {"channel": "guided", "reply": "", "stages": {}},
        {"facts": [{"id": "none", "text": "示例"}]},
        {"hard_failures": [], "dimension_scores": [2, 2, 2, 2]},
    )
    assert ordinary["quality_status"] == "pass"
    assert not any(item["code"] == "protocol_leak" for item in ordinary["hard_failures"])
    assert leaked["quality_status"] == "fail"
    assert waiting["quality_status"] == "unscorable"
    assert missing["quality_status"] == "unscorable"
    assert missing["dimension_scores"] == []
    print("ordinary json example not protocol leakage")
    print("unmatched question not scored pass")
    print("missing guided content unscorable")


def test_dry_run_freezes_58_and_116_with_no_model_calls(capsys) -> None:
    one = journeys(rounds=1)
    two = journeys(rounds=2)
    assert len(one) == 58
    assert len({item["id"] for item in one}) == 58
    assert len(two) == 116
    assert len({item["id"] for item in two}) == 116
    assert sum(1 for item in one if item["development"]) == 15
    assert main(["--dry-run"]) == 0
    text = capsys.readouterr().out
    payload = json.loads(text[text.index("{") :])
    assert payload["model_calls"] == 0
    assert payload["journeys_per_round"] == 58
    assert payload["unique_ids_per_round"] == 58
    assert payload["journeys_two_rounds"] == 116
    assert payload["unique_ids_two_rounds"] == 116
    print("dry-run 58 per round and 116 across two rounds model_calls=0")
