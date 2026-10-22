"""Citation faithfulness v1: does the cited chunk actually entail the sentence?

The label check (`validate_output`) only proves a ``[S#.#]`` label exists. This bounded
semantic pass asks a fast model, on the same system + sources prefix as the generation
(prompt cache), whether each cited sentence is supported by the chunks it cites, catching
reversed statements, invented causality and misattributed metrics. Unsupported or
contradicted sentences are kept but marked 「（待核实）」 and recorded.

Bounded: at most ``FAITH_MAX`` sentences per output, chosen by risk (numbers, causal or
comparative wording first), one call, temperature 0, JSON out.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

FAITH_MAX = 16
PENDING_MARK = "（待核实）"
_REF = re.compile(r"\[(S\d+\.\d+)\]")
_FENCE = re.compile(r"```.*?```", flags=re.S)
_TRAIL = re.compile(r"([。！？!?])((?:\s*\[S\d+\.\d+\])+)")
_SENT = re.compile(r"[^。！？!?\n]+(?:[。！？!?]|$)")
_RISK = [
    (re.compile(r"\d"), 3),
    (re.compile(r"因为|由于|导致|所以|因此|从而|使得|造成|because|leads? to|causes?", re.I), 3),
    (re.compile(r"比|优于|劣于|高于|低于|更|提升|降低|提高|减少|增加|outperform|faster|slower", re.I), 2),
    (re.compile(r"不|没有|无法|并非|never|not", re.I), 1),
]
VERDICTS = {"supported", "partial", "unsupported", "contradicted"}
ISSUES = {"reversed", "causality", "metric", "overreach", "other"}

INSTRUCTION = (
    "核对任务：下面每一句都带有来源标签。只根据该标签对应的来源片段判断这句话是否被支持。\n"
    "verdict 取值：supported（片段明确支持）、partial（只支持一部分或更弱的说法）、"
    "unsupported（片段没有说这件事）、contradicted（片段说的是相反的意思）。\n"
    "issue 取值（仅非 supported 时）：reversed（方向/比较说反）、causality（片段没有给出这种因果）、"
    "metric（数字、指标或归属对不上）、overreach（夸大）、other。\n"
    "只输出 JSON：{\"results\":[{\"id\":1,\"verdict\":\"...\",\"issue\":\"...\",\"note\":\"不超过30字\"}]}，"
    "supported 的句子可以省略。"
)


@dataclass
class CitedSentence:
    id: int
    sentence: str
    refs: list[str]


@dataclass
class Verdict:
    item: CitedSentence
    verdict: str
    issue: str = ""
    note: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


# 「hnswlib/hnswalg.h:363–374：在这里打印…」 is a hands-on instruction, not a claim about the
# source; checking it only produces "the excerpt does not say to print this" false alarms.
_INSTRUCTION = re.compile(
    r"^[-*\d.、\s]*(?:\*\*[^*]{1,20}\*\*[:：]?\s*)?(?:[\w./-]+(?::\d+(?:[–~-]\d+)?)?[:：]\s*)?"
    r"(?:在这里|在此处|在此)?\s*(?:打印|加(?:一个)?断点|设(?:一个)?断点|下断点|单步|运行|执行|试着|尝试把|把[^，。]{0,30}改成)"
)
# Kinds whose sentences paraphrase across sources on purpose (practices: 证据不必逐句对应).
# There only a reversed / wrong-metric / contradicted verdict is marked; the rest stays advisory.
STRICT_ISSUES = {"reversed", "metric"}


def is_instruction(sentence: str) -> bool:
    return bool(_INSTRUCTION.search(_REF.sub("", sentence).strip()))


def _risk(sentence: str) -> int:
    return sum(w for rx, w in _RISK if rx.search(sentence))


def cited_sentences(text: str, *, limit: int = FAITH_MAX) -> list[CitedSentence]:
    """Prose sentences carrying ``[S#.#]`` labels, highest risk first (stable by position)."""
    prose = _FENCE.sub(" ", text or "")
    # 「…检索。[S1.1][S3.3]」: labels after the full stop belong to the sentence before it.
    prose = _TRAIL.sub(lambda m: m.group(2).strip() + m.group(1), prose)
    found: list[tuple[int, int, str, list[str]]] = []
    for pos, m in enumerate(_SENT.finditer(prose)):
        sentence = m.group(0).strip()
        if sentence.startswith(("#", "|")):
            continue
        refs = list(dict.fromkeys(_REF.findall(sentence)))
        bare = _REF.sub("", sentence).strip(" 。，,;；:：-*")
        if refs and len(bare) >= 4 and not is_instruction(sentence):
            found.append((-_risk(bare), pos, sentence, refs))
    chosen = sorted(found)[:limit]
    chosen.sort(key=lambda r: r[1])
    return [CitedSentence(i + 1, s, refs) for i, (_r, _p, s, refs) in enumerate(chosen)]


def check_messages(system: str, context: str, items: list[CitedSentence]) -> list[dict[str, str]]:
    rows = "\n".join(f"[C{i.id}] ({'、'.join(i.refs)}) {_REF.sub('', i.sentence).strip()}" for i in items)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"来源片段（只能引用这些标签）：\n{context}\n\n{INSTRUCTION}\n\n待核对句子：\n{rows}"},
    ]


def parse_verdicts(raw: str, items: list[CitedSentence]) -> list[Verdict]:
    by_id = {i.id: i for i in items}
    match = re.search(r"\{.*\}", raw or "", flags=re.S)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return []
    out: list[Verdict] = []
    seen: set[int] = set()
    for row in data.get("results") or []:
        if not isinstance(row, dict):
            continue
        try:
            rid = int(str(row.get("id", "")).lstrip("Cc"))
        except ValueError:
            continue
        verdict = str(row.get("verdict") or "").lower()
        if rid not in by_id or rid in seen or verdict not in VERDICTS:
            continue
        seen.add(rid)
        issue = str(row.get("issue") or "").lower()
        out.append(Verdict(by_id[rid], verdict, issue if issue in ISSUES else ("other" if verdict in {"unsupported", "contradicted"} else ""), str(row.get("note") or "")[:80]))
    # omitted ids count as supported (the prompt allows it)
    for item in items:
        if item.id not in seen:
            out.append(Verdict(item, "supported"))
    return sorted(out, key=lambda v: v.item.id)


def apply_verdicts(text: str, verdicts: list[Verdict], *, lenient: bool = False) -> tuple[str, dict[str, Any]]:
    """Mark unsupported/contradicted sentences in place; return (text, summary for meta).

    ``lenient`` (practices): only contradicted, reversed or wrong-metric sentences are marked;
    other unsupported verdicts are kept in ``summary["advisory"]`` without touching the text.
    """
    flagged = [v for v in verdicts if v.verdict in {"unsupported", "contradicted"}]
    if lenient:
        bad = [v for v in flagged if v.verdict == "contradicted" or v.issue in STRICT_ISSUES]
    else:
        bad = flagged
    advisory = [v for v in flagged if v not in bad]
    for v in bad:
        s = v.item.sentence
        if s in text and PENDING_MARK not in s:
            text = text.replace(s, _insert_mark(s), 1)
    summary = {
        "checked": len(verdicts),
        "supported": sum(v.verdict == "supported" for v in verdicts),
        "partial": sum(v.verdict == "partial" for v in verdicts),
        "unsupported": [
            {"sentence": v.item.sentence[:240], "refs": v.item.refs, "verdict": v.verdict, "issue": v.issue, "note": v.note}
            for v in bad
        ],
    }
    if lenient:
        summary["lenient"] = True
        summary["advisory"] = [
            {"sentence": v.item.sentence[:240], "refs": v.item.refs, "verdict": v.verdict, "issue": v.issue, "note": v.note}
            for v in advisory
        ]
    return text, summary


def _insert_mark(sentence: str) -> str:
    m = re.search(r"((?:\[S\d+\.\d+\])*)([。！？!?]?)$", sentence)
    cut = m.start() if m else len(sentence)
    return sentence[:cut] + PENDING_MARK + sentence[cut:]
