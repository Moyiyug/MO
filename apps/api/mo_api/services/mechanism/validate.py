"""Turn a trace plus model text into a MechanismPath. Pure checks, no model calls."""
from __future__ import annotations

import re

from ...models.mechanism import (
    CodeLocation,
    Highlight,
    MechanismEdge,
    MechanismPath,
    MechanismStep,
    Misconception,
    ParamCard,
)
from ...services.slot_report import OVERCLAIM_RE, numbers_in
from .llm import ExplainResult
from .symbols import SymbolIndex
from .trace import StepDraft, TracePlan

LIMITS = {"title": 24, "what": 120, "why": 160, "io_item": 40, "io_items": 3}
EXTRA_ABSOLUTE = re.compile(r"(总是|永远|一定|最快|最好|完全|彻底|任何情况)")
BACKTICK = re.compile(r"`([^`]{1,80})`")
ENGLISH_RUN = re.compile(r"(?:\b[A-Za-z]{2,}\b[\s,]+){3,}")
_FIELDS = ("step_id", "title", "what", "inputs", "outputs", "why", "params", "chosen_candidate")


def _ident_tail(token: str) -> str:
    head = token.split("(", 1)[0].strip()
    return head.replace("::", ".").split(".")[-1].strip()


_CODE_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _blob(raw: dict) -> str:
    parts = [str(raw.get("title") or ""), str(raw.get("what") or ""), str(raw.get("why") or "")]
    for key in ("inputs", "outputs"):
        for item in raw.get(key) or []:
            parts.append(str(item))
    return "\n".join(parts)


def _display_len(text: str) -> int:
    return len(BACKTICK.sub(lambda m: _ident_tail(m.group(1)) or m.group(1), text or ""))


_PAREN = re.compile(r"\s*[（(][^（）()]{0,80}[）)]")


def _shorten_io(item: str) -> str:
    limit = LIMITS["io_item"]
    if _display_len(item) <= limit:
        return item
    shorter = _PAREN.sub("", item).strip()
    if shorter and _display_len(shorter) <= limit:
        return shorter
    shorter = shorter or item
    if shorter.count("`") % 2 == 0 and _display_len(shorter) > limit:
        cut = shorter[: limit - 1]
        if cut.count("`") % 2:
            cut = cut[: cut.rfind("`")].rstrip()
        return cut.rstrip("，,、；; ") + "…"
    return shorter


def step_problems(raw: dict | None, draft: StepDraft, index: SymbolIndex) -> list[str]:
    """Reason codes. An empty list means the model step can be kept."""
    if not raw or any(key not in raw for key in _FIELDS):
        return ["missing"]
    problems: list[str] = []
    title = str(raw.get("title") or "")
    what = str(raw.get("what") or "")
    why = str(raw.get("why") or "")
    # Length is what the reader sees: a dotted qualname in backticks counts as its tail
    # (FlashAttention: `flash_attn.flash_attn_interface._flash_attn_forward` alone used
    # up 50 of the 120 characters and every step fell back to the template).
    if _display_len(title) > LIMITS["title"]:
        problems.append("too_long:title")
    if _display_len(what) > LIMITS["what"]:
        problems.append("too_long:what")
    if _display_len(why) > LIMITS["why"]:
        problems.append("too_long:why")
    if len(why) < 8:
        problems.append("empty_why")
    for key in ("inputs", "outputs"):
        items = raw.get(key) or []
        if not isinstance(items, list):
            problems.append(f"too_long:{key}")
            continue
        if len(items) > LIMITS["io_items"]:
            # One extra input is not worth a template step; keep the first ones.
            items = items[: LIMITS["io_items"]]
            raw[key] = items
        # A long io item (tensor shape annotations from a docstring) is shortened,
        # not a reason to throw away the whole explanation.
        items = [_shorten_io(str(item)) for item in items]
        raw[key] = items
    # Names in the code excerpt the model was shown (members such as ef_, locals such
    # as top_candidates) are real code, as is the bound Python name of the entry.
    known = (
        set(index.by_name)
        | set(draft.params_candidates)
        | set(_CODE_IDENT.findall(draft.excerpt or ""))
        | {draft.qualname.replace("::", ".").split(".")[-1]}
    )
    for token in BACKTICK.findall(_blob(raw)):
        tail = _ident_tail(token)
        if tail and tail not in known:
            problems.append(f"unknown_ident:{tail}")
    excerpt_numbers = set(numbers_in(draft.excerpt))
    prose = "\n".join(
        [
            what,
            why,
            "\n".join(str(item) for item in raw.get("inputs") or []),
            "\n".join(str(item) for item in raw.get("outputs") or []),
        ]
    )
    if any(number not in excerpt_numbers for number in numbers_in(prose)):
        problems.append("number")
    if OVERCLAIM_RE.search(_blob(raw)) or EXTRA_ABSOLUTE.search(_blob(raw)):
        problems.append("absolute")
    without_code = BACKTICK.sub(" ", _blob(raw))
    if ENGLISH_RUN.search(without_code):
        problems.append("english")
    return problems


def clean_params(raw_params: list[str], draft: StepDraft) -> list[str]:
    allowed = set(draft.params_candidates)
    kept: list[str] = []
    for name in raw_params:
        if name in allowed and name not in kept:
            kept.append(name)
        if len(kept) == 4:
            break
    return kept


def template_step(draft: StepDraft) -> dict:
    tail = draft.qualname.replace("::", ".").split(".")[-1]
    location = draft.locations[0]
    return {
        "step_id": draft.step_id,
        "title": f"调用 {tail}",
        "what": f"`{draft.qualname}`（{location.path} 第 {location.start_line}–{location.end_line} 行）在这一步被调用。",
        "inputs": [],
        "outputs": [],
        "why": "",
        "params": list(draft.params_candidates[:3]),
        "chosen_candidate": "",
    }


def _text_problems(text: str, excerpts: str) -> list[str]:
    problems: list[str] = []
    if any(number not in set(numbers_in(excerpts)) for number in numbers_in(text)):
        problems.append("number")
    if OVERCLAIM_RE.search(text) or EXTRA_ABSOLUTE.search(text):
        problems.append("absolute")
    if ENGLISH_RUN.search(BACKTICK.sub(" ", text)):
        problems.append("english")
    return problems


def _definition_location(index: SymbolIndex, qualname: str) -> CodeLocation | None:
    tail = _ident_tail(qualname)
    for item in index.by_name.get(tail, []):
        if item.qualname == qualname:
            return CodeLocation(
                path=item.path,
                start_line=item.start_line,
                end_line=item.end_line,
                symbol=item.qualname,
                language=item.language,
            )
    return None


def _to_step(draft: StepDraft, raw: dict, index: SymbolIndex, *, status: str, note: str | None) -> MechanismStep:
    locations = list(draft.locations)
    chosen = str(raw.get("chosen_candidate") or "")
    if chosen and chosen in draft.candidates:
        located = _definition_location(index, chosen)
        if located is not None:
            locations = [located, *[item for item in locations if item.locator != located.locator]]
        note = "按名称推断"
        status = "unconfirmed"
    return MechanismStep(
        step_id=draft.step_id,
        order=draft.order,
        phase=draft.phase,
        title=str(raw.get("title") or "")[:40],
        what=str(raw.get("what") or "")[:240],
        inputs=[str(item) for item in (raw.get("inputs") or [])][:3],
        outputs=[str(item) for item in (raw.get("outputs") or [])][:3],
        why=str(raw.get("why") or "")[:320],
        params=clean_params([str(item) for item in (raw.get("params") or [])], draft),
        locations=locations,
        status=status,  # type: ignore[arg-type]
        note=note,
    )


def assemble_path(
    plan: TracePlan,
    result: ExplainResult | None,
    repair: ExplainResult | None,
    index: SymbolIndex,
    *,
    title: str,
) -> tuple[MechanismPath, dict[str, list[str]]]:
    """Keep each model step that passes. A failed step falls back to the template alone."""
    failures: dict[str, list[str]] = {}
    steps: list[MechanismStep] = []
    excerpts = "\n".join(step.excerpt for step in plan.steps)
    for draft in plan.steps:
        first = None if result is None else result.by_step.get(draft.step_id)
        problems = step_problems(first, draft, index)
        chosen = first
        status = draft.status
        if problems:
            failures[draft.step_id] = problems
            second = None if repair is None else repair.by_step.get(draft.step_id)
            if second is not None and not step_problems(second, draft, index):
                chosen = second
                status = draft.status
            else:
                chosen = template_step(draft)
                status = "template"
        steps.append(_to_step(draft, chosen or template_step(draft), index, status=status, note=None))
    analogy = None
    if result is not None and result.analogy and not _text_problems(result.analogy, excerpts):
        analogy = result.analogy[:160]
    path = MechanismPath(
        path_id=plan.phase,
        phase=plan.phase,
        title=title[:60],
        entry=plan.entry,
        steps=steps,
        edges=list(plan.edges),
        analogy=analogy,
        uncovered=list(plan.uncovered),
    )
    return path, failures


def validate_summary(
    raw: dict,
    path_steps: list[MechanismStep],
    params_candidates: set[str],
) -> tuple[list[ParamCard], list[Highlight], list[Misconception], str | None]:
    """Drop cards and claims that point outside the confirmed steps or the candidate names."""
    confirmed = {step.step_id for step in path_steps if step.status == "confirmed"}
    excerpts = "\n".join(
        "\n".join(f"{location.path}" for location in step.locations) for step in path_steps
    )
    # Number checks for typical use the step text the model was allowed to see: the what/why.
    prose = "\n".join(f"{step.what}\n{step.why}" for step in path_steps)
    cards: list[ParamCard] = []
    for item in raw.get("params") or []:
        if not isinstance(item, dict) or item.get("name") not in params_candidates:
            continue
        text = " ".join(str(item.get(key) or "") for key in ("meaning", "effect_up", "effect_down"))
        if _text_problems(text, prose):
            continue
        typical = item.get("typical")
        if typical in ("", None):
            typical_value = None
        elif _text_problems(str(typical), prose):
            typical_value = None
        else:
            typical_value = str(typical)[:60]
        cards.append(
            ParamCard(
                name=str(item["name"]),
                meaning=str(item.get("meaning") or "")[:160],
                effect_up=str(item.get("effect_up") or "")[:120],
                effect_down=str(item.get("effect_down") or "")[:120],
                typical=typical_value,
            )
        )
        if len(cards) == 5:
            break
    highlights: list[Highlight] = []
    for item in (raw.get("highlights") or [])[:3]:
        if not isinstance(item, dict):
            continue
        ids = [str(value) for value in item.get("step_ids") or []]
        if not ids or any(step_id not in confirmed for step_id in ids):
            continue
        text = f"{item.get('title') or ''}\n{item.get('explanation') or ''}"
        if _text_problems(text, prose):
            continue
        highlights.append(
            Highlight(
                title=str(item.get("title") or "")[:40],
                explanation=str(item.get("explanation") or "")[:300],
                step_ids=ids,
            )
        )
    misconceptions: list[Misconception] = []
    for item in (raw.get("misconceptions") or [])[:4]:
        if not isinstance(item, dict):
            continue
        ids = [str(value) for value in item.get("step_ids") or []]
        if not ids or any(step_id not in confirmed for step_id in ids):
            continue
        text = f"{item.get('wrong') or ''}\n{item.get('right') or ''}"
        if _text_problems(text, prose):
            continue
        misconceptions.append(
            Misconception(
                wrong=str(item.get("wrong") or "")[:120],
                right=str(item.get("right") or "")[:200],
                step_ids=ids,
            )
        )
    one_line = raw.get("one_line")
    if not isinstance(one_line, str) or _text_problems(one_line, prose):
        one_line = None
    else:
        one_line = one_line[:160]
    return cards, highlights, misconceptions, one_line


def template_share(paths: list[MechanismPath]) -> float:
    total = sum(len(path.steps) for path in paths)
    if total == 0:
        return 0.0
    templated = sum(1 for path in paths for step in path.steps if step.status == "template")
    return templated / total


_CALL_ONLY = re.compile(r"^(?:调用|执行|进入)?\s*`?[\w:.~<>]+`?\s*(?:（[^）]*）)?\s*(?:在这一步)?(?:被)?调用[。.]?$")


def is_low_value_step(step: MechanismStep) -> bool:
    """A step that only says 'X is called' teaches nothing: a template step, or one whose
    what has no content beyond the identifier and whose why is empty."""
    if step.status == "template":
        return True
    what = re.sub(r"`[^`]*`", "", step.what or "").strip()
    if step.why.strip():
        return False
    return len(re.sub(r"[\s，。、,.：:（）()]", "", what)) < 10 or bool(_CALL_ONLY.match((step.what or "").strip()))


def prune_low_value_steps(
    steps: list[MechanismStep], edges: list[MechanismEdge]
) -> tuple[list[MechanismStep], list[MechanismEdge]]:
    """Fold low-value steps into the neighbouring substantive step (previous, else next).
    Deterministic; keeps code locations; a path made only of low-value steps is kept as is."""
    if not steps or all(is_low_value_step(step) for step in steps):
        return steps, edges
    kept: list[MechanismStep] = []
    target_of: dict[str, str] = {}
    pending: list[MechanismStep] = []
    for step in steps:
        if is_low_value_step(step):
            if kept:
                _absorb(kept[-1], step)
                target_of[step.step_id] = kept[-1].step_id
            else:
                pending.append(step)
            continue
        for early in pending:
            _absorb(step, early)
            target_of[early.step_id] = step.step_id
        pending = []
        kept.append(step)
    for order, step in enumerate(kept, start=1):
        step.order = order
    new_edges: list[MechanismEdge] = []
    seen: set[tuple[str, str, str]] = set()
    for edge in edges:
        source = target_of.get(edge.source, edge.source)
        target = target_of.get(edge.target, edge.target)
        key = (source, target, edge.kind)
        if source == target or key in seen:
            continue
        seen.add(key)
        new_edges.append(edge.model_copy(update={"source": source, "target": target}))
    return kept, new_edges


def _absorb(into: MechanismStep, low: MechanismStep) -> None:
    for location in low.locations:
        if location not in into.locations and len(into.locations) < 6:
            into.locations.append(location)
    for name in low.params:
        if name not in into.params and len(into.params) < 6:
            into.params.append(name)
