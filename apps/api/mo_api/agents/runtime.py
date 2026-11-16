"""Bounded autonomous Agent turn runtime (PRD F-016/F-017)."""

from __future__ import annotations

import json
import logging
import time
import re
import uuid
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from ..adapters.model_gateway.gateway import ModelCallError
from ..adapters.model_gateway.profiles import ModelConfigError
from ..models.agent import (
    AgentToolResult,
    AgentToolError,
    ConversationEventType,
    MessageRole,
    ToolCallStatus,
    TurnStatus,
)
from ..services.experiment_expression import (
    LONG_ANSWER_GUIDANCE,
    PROPOSAL_EXPERIMENT_GUIDANCE,
    SHORT_ANSWER_TARGET,
    experiment_answer_tail,
    experiment_needs_reasoning,
    plan_discussion_only,
    research_discussion_read_only,
    result_discussion_point,
    result_discussion_runs,
)
from .guards import TurnToolGuard
from .tools.result_budget import tool_context_content
from .model_protocol import UNCLASSIFIED_REPLY_TEXT, AgentModelClient, AgentModelTurn
from .policy import (
    tool_not_allowed,
    NOTEBOOK_EVIDENCE_SCOPE,
    PROPOSAL_BACKSTOP,
    AgentPolicyGuard,
    EvidenceDescriptor,
    PolicyContext,
    validate_assistant_claims,
)
from .skills.catalog import SkillCatalog
from .tools.contracts import AgentToolContext, AgentToolDefinition
from .tools.registry import AgentToolRegistry, sanitize_summary

_REASONING_SHOW_CHARS = 6000
_REASONING_KEEP_CHARS = 6000
# A sentence about missing / planned / hypothetical reproduction ("报告缺少实测数据", "需要复现")
# does not assert that a run succeeded (eval qa04, rd02, m01).
_NOT_DONE_WORDS = re.compile(
    r"缺少|缺乏|没有|无|未|非实测|而非|无法|不能|需要|需|应该|应当|建议|如果|若要|计划|待|是否|"
    r"难度|推断|静态|评估|估计|预计|"
    r"lack|missing|without|not yet|need|should|would|plan|if ",
    re.I,
)
# Positive wording of a run that happened; the model sets claims_reproduction_success on any
# sentence that merely mentions reproduction ("复现难度 0.53"), which used to fail the turn.
_REPRODUCTION_WORDS = re.compile(
    r"(复现|跑通|运行|实测|测试)已?(成功|通过|完成|了|结果为|得到)|成功(复现|跑通|运行)|已(经)?(复现|跑通|实测)|实测(得|为|显示)|"
    r"reproduced|replicated|ran successfully|successfully (ran|reproduc)",
    re.IGNORECASE,
)


_USER_FACING_CODES: dict[str, str] = {
    "CREATED": "已创建",
    "PLANNING": "计划生成中",
    "WAITING_USER_CLARIFICATION": "等待补充说明",
    "WAITING_USER_APPROVAL": "等待批准计划",
    "PLAN_APPROVED": "计划已批准",
    "EXECUTING": "执行中",
    "REPLANNING": "重新规划中",
    "REPORT_DRAFT": "报告草稿",
    "REVIEW_REQUIRED": "待复核",
    "GENERATION_NEEDS_REVIEW": "上一次生成未完成",
    "TASK_STATE_CONFLICT": "任务当前状态不允许该操作",
    "REPORT_EVIDENCE_GATE_BLOCKED": "证据核对未通过",
    "REPORT_BUDGET_EXHAUSTED": "报告生成预算已用完",
    "REPORT_BUDGET_UNAVAILABLE": "暂时读不到生成预算",
    "MODEL_QUOTA_EXHAUSTED": "模型账户余额不足",
    "MODEL_AUTH_FAILED": "模型服务认证失败",
    "VERSION_CONFLICT": "报告版本已更新",
    "REPORT_NOT_READY": "报告尚未就绪",
    "REPORT_SNAPSHOT_NOT_FOUND": "找不到报告",
    "ARTIFACT_NOT_FOUND": "找不到研究对象",
    "REGENERATION_APPROVAL_REQUIRED": "需要先批准再生成",
    "IDEMPOTENCY_CONFLICT": "重复提交",
    "DOMAIN_ACTION_FAILED": "操作失败",
    "RUN_LOG_REQUIRED": "缺少运行记录",
    "APPROVAL_REQUIRED": "需要审批",
    "FULL_REGEN_NOT_AVAILABLE": "需要按章节重新生成",
    "TASK_CHOICE_REQUIRED": "需要先选择任务",
    "PAPER_SCOUT_SKIPPED": "论文调研未执行",
}
_CODE_TOKEN = re.compile(
    r"`?\b(" + "|".join(sorted(_USER_FACING_CODES, key=len, reverse=True)) + r")\b`?"
)


_FORCED_ONLY_SKILLS = frozenset({"guided-tutor", "proposal-mentor", "research-discussion", "reproduction-workbench"})

# Deterministic routing for intents the LLM router gets wrong. A chapter rewrite asked
# in plain words went to task-workflow, which cannot regenerate: the model kept calling
# the forbidden tool until the turn's call budget ran out.
_PICK_CONTINUATION_RE = re.compile(r"^\s*就用「.+」这个任务[，,]\s*继续刚才的请求")
_REWRITE_VERB_RE = re.compile(r"改写|重写|重新生成|再生成|重新写|改成|改得|润色")
_WEAK_REWRITE_VERB_RE = re.compile(r"更新|修改|修正")
_REPORT_PART_RE = re.compile(r"章|章节|小节|段落|报告")
_CHAPTER_RE = re.compile(r"第.{1,3}章|一章|这章|该章|章节|小节|段落")
_EVIDENCE_FIRST_RE = re.compile(r"补.{0,6}证据|论文|调研|文献")
_NOT_REWRITE_RE = re.compile(r"新建|创建|开一个|开个新")
# The user explicitly holds off an action in this message ("先别重新生成", "不要去搜新论文",
# "计划先别批准", "先别真的改"; eval m01/m02/m03/m05): the matching mutating tools are refused
# before they run (dsh-style: a rule the model only learns by being denied comes too late, so
# it is also stated in the skill rules). Other actions in the same message stay available.
_HOLD_NEG = r"(?:先别|先不要|先不用|先不|暂时别|暂时不要|暂时不|还不要|不要|不用|(?<![区分类告差特识级个])别(?!人|的))"
_HOLD_GAP = r"[^，。,；;！!？?\n]{0,4}?"
_HOLD_NEG_RE = re.compile(_HOLD_NEG + _HOLD_GAP + r"$")
# "告诉我你会怎么改" describes the action, it does not ask for it.
_HOLD_DESCRIBE_RE = re.compile(r"(?:怎么|怎样|如何|打算|准备)$")
_HOLD_OFF: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = tuple(
    (re.compile(verbs), tools)
    for verbs, tools in (
        (r"(?:改|动|重写|重新生成|重生成|生成|修改|改写|润色)",
         frozenset({"report_manage.request_regeneration", "report_manage.rewrite_sentence"})),
        (r"(?:搜|找|检索|查)(?:新)?(?:的)?(?:论文|文献|资料|引用)", frozenset({"research_read.scout_papers"})),
        (r"(?:批准|审批|通过)", frozenset({"plan_manage.approve_plan"})),
        (r"(?:定稿|确认报告)", frozenset({"report_manage.confirm_report"})),
        (r"(?:开始|执行|启动|跑)", frozenset({"execution_manage.start_execution"})),
        (r"(?:建|创建|新建|开)(?:个|一个)?(?:新)?(?:研究)?任务", frozenset({"task_manage.create_task"})),
        (r"(?:重新规划|重规划|改计划)", frozenset({"plan_manage.request_replan"})),
    )
)


def held_off_tools(text: str) -> frozenset[str]:
    """Tools the user held off in this message. A verb counts as held off only when every
    mention of it is negated: "不用改代码，直接把第3章重写" and "不要改结论，只润色语言" still
    ask for the rewrite, while "先别重新生成，先说说问题" does not."""
    text = text or ""
    held: set[str] = set()
    for pattern, tools in _HOLD_OFF:
        mentions = [
            m.start() for m in pattern.finditer(text)
            if not _HOLD_DESCRIBE_RE.search(text[max(0, m.start() - 4):m.start()])
        ]
        if mentions and all(_HOLD_NEG_RE.search(text[max(0, i - 12):i]) for i in mentions):
            held |= tools
    return frozenset(held)
# Which skill to switch to when the model proposes a tool its skill may not call.
# Chinese copy for refusals the runtime raises itself (shown on the tool card, never to the model).
_USER_COPY: dict[str, tuple[str, str | None]] = {
    "TOOL_NOT_FOUND": ("这个操作暂不可用，Agent 会换一种做法。", None),
    "USER_CONSENT_REQUIRED": ("推进开题阶段需要你本人确认，这一步没有执行。", "回复“进入下一步”或“我选 D1”即可继续。"),
    "EXPERIMENT_DRAFT_REVIEW_REQUIRED": ("实验条件还有待核对，暂未生成带默认答案的澄清卡。", "请先确认草稿中的待核对条件。"),
    "INVALID_TOOL_ARGUMENTS": ("参数不符合要求，Agent 会修正后重试。", None),
    "FULL_REGEN_NOT_AVAILABLE": ("整份报告不能一次重写，改为按章节重新生成。", None),
    "TASK_CHOICE_REQUIRED": ("有多个同名任务，需要你先在候选卡里选一个。", None),
    "TOOL_CALL_LIMIT_REACHED": (
        "这一轮能调用的工具次数用完了，这一步没有执行。",
        "可以发一条新消息让我接着做剩下的部分。",
    ),
    "REGEN_RETRY_NOT_USEFUL": ("同样的修改刚刚没通过，没有再提交一次。", "可以收窄修改要求，或先补充证据。"),
    "REGEN_RETRY_LIMIT": ("这一章已经连续两次没通过证据核对，本轮不再重试。", "先补一轮证据，或换一处修改。"),
    "REGEN_RETRY_IDENTICAL": ("同样的修改刚刚没通过，没有再提交一次。", "可以收窄修改要求，或先补充证据。"),
    "REGEN_RETRY_NEEDS_EXPLANATION": ("需要先向你说明上次为什么没通过，再提新方案。", None),
    "REPEATED_TOOL_CALL": ("同样的操作已经做过，不再重复。", None),
    "MODEL_QUOTA_EXHAUSTED": ("模型账户余额不足，这一步没有执行。", "充值后再重新发起这一步。"),
    "MODEL_AUTH_FAILED": ("模型服务认证失败，这一步没有执行。", "检查模型 API Key 配置后再试。"),
    "PLAN_REVIEW_REQUIRED": ("新计划刚生成，需要你先看过再批准，我没有替你批准。", "在任务页查看新计划后批准。"),
    "USER_ASKED_TO_WAIT": ("你说了先不做这一步，所以没有执行。", None),
    "SKILL_SWITCH_UNAVAILABLE": ("这一步不需要切换处理方式。", None),
    "TOOL_NOT_AVAILABLE": ("笔记本里还没有来源，这一步没法检索。", "先添加来源，或直接提问。"),
    "NOT_EXECUTED": ("这一步在等待你审批时没有执行。", None),
}

SWITCH_SKILL_TOOL = "agent.switch_skill"


class SwitchSkillArgs(BaseModel):
    skill_id: str = Field(description="Target skill id from the list in the description")
    reason: str = Field(default="", description="One short sentence: what the request needs")


def _switch_skill_definition(current: Any, skills: list[Any]) -> AgentToolDefinition[Any, Any]:
    """A handoff the model can call when the request needs tools this skill does not have.

    dsh: a rule the model can only discover by being denied is one it corrects too late, so
    the other skills and what they can do are listed up front."""
    lines = [
        f"- {s.id}: {s.purpose.split('. ')[0].rstrip('.')}"
        for s in skills
        if s.id != current.id and s.id not in _FORCED_ONLY_SKILLS
    ]

    async def _never(context: Any, args: Any) -> Any:  # handled by the runtime
        raise RuntimeError("agent.switch_skill is handled by the runtime")

    return AgentToolDefinition(
        name=SWITCH_SKILL_TOOL,
        version="1",
        description=(
            f"You are in skill '{current.id}'. If the user's request needs a capability your "
            "listed tools do not cover, call this ONCE, alone, before anything else, to hand the "
            "request to the right skill; its tools then become available in this same turn. "
            "Before telling the user something cannot be done here, check the list: if another "
            "skill can do it, call this instead of refusing or guessing. "
            "Do not call it when your own tools suffice or when a plain answer is enough. "
            "Skills:\n" + "\n".join(lines)
        ),
        args_model=SwitchSkillArgs,
        data_model=SwitchSkillArgs,
        risk="low",
        mutating=False,
        handler=_never,
    )


_REGEN_QUALIFIED = frozenset(
    {"report_manage.request_regeneration@1", "report_manage.rewrite_sentence@1"}
)

_TOOL_HOME_SKILL = {
    "report_manage.request_regeneration": "report-critic",
    "report_manage.rewrite_sentence": "report-critic",
    "report_manage.confirm_report": "report-critic",
    "research_read.scout_papers": "literature-scout",
    "task_manage.create_task": "task-workflow",
    "execution_manage.start_execution": "task-workflow",
    "execution_manage.resolve_step_approval": "task-workflow",
}


def rewrite_intent_skill(text: str) -> str | None:
    """report-critic for a chapter/report rewrite, literature-scout when evidence comes first."""
    text = (text or "").strip()
    if not text or _NOT_REWRITE_RE.search(text):
        return None
    strong = _REWRITE_VERB_RE.search(text) and _REPORT_PART_RE.search(text)
    weak = _WEAK_REWRITE_VERB_RE.search(text) and _CHAPTER_RE.search(text)
    if not (strong or weak):
        return None
    return "literature-scout" if _EVIDENCE_FIRST_RE.search(text) else "report-critic"


def is_pick_continuation(text: str) -> bool:
    return bool(_PICK_CONTINUATION_RE.search(text or ""))


def scrub_internal_codes(text: str) -> str:
    """Last line of defence: never show internal status/error codes to users."""
    if not text:
        return text
    text = _RAW_ID_CITATION.sub("", text)
    return _CODE_TOKEN.sub(lambda m: _USER_FACING_CODES[m.group(1)], text)


# A raw evidence/task id the model pasted as a citation, e.g. "[cc3f85d9…]" (32 hex) or
# "[id1, id2]". The ids are already attached to the message as evidence chips.
_RAW_ID_CITATION = re.compile(
    r"\s?[\[【]\s*[0-9a-f]{32}(?:\s*[,，、;；]\s*[0-9a-f]{32})*\s*[\]】]"
)


class TurnOutcome(BaseModel):
    turn_id: str
    status: TurnStatus
    proposed_call_count: int
    error_code: str | None = None
    requires_approval: bool = False
    approval_id: str | None = None
    assistant_message_id: str | None = None


# Skills whose job is an approval-gated action. If the model only *describes* the
# action (asks for a textual 「确认」) the runtime nudges it once to call the tool,
# so a single user sentence yields an approval card.
_ACTION_SKILL_TOOLS: dict[str, frozenset[str]] = {
    "report-critic": frozenset(
        {"report_manage.rewrite_sentence", "report_manage.request_regeneration"}
    ),
    "literature-scout": frozenset({"research_read.scout_papers"}),
    "task-workflow": frozenset({"task_manage.create_task"}),
}
_CALL_BUDGET = 6

# A regeneration that stopped on the evidence check or the report budget must not be
# re-proposed unchanged: the same request fails the same way (or spends again for a
# coin flip) and the user gets a second approval card with no explanation.
_REGEN_TOOLS = frozenset(
    {"report_manage.request_regeneration", "report_manage.rewrite_sentence"}
)
_GATE_STOP_CODES = frozenset({"REPORT_EVIDENCE_GATE_BLOCKED"})
_BUDGET_STOP_CODES = frozenset({"REPORT_BUDGET_EXHAUSTED", "REPORT_BUDGET_UNAVAILABLE"})
# The model account itself refused (no balance / bad key): every paid step fails the same way.
_ACCOUNT_STOP_CODES = frozenset({"MODEL_QUOTA_EXHAUSTED", "MODEL_AUTH_FAILED"})
_REGEN_IDENTITY_IGNORED = frozenset({"idempotency_key", "base_version"})
_HAN_RE = re.compile(r"[\u3400-\u9fff]")


def _regen_identity(tool_name: str, arguments: dict[str, Any]) -> str:
    """What the request asks for, without per-attempt keys or whitespace differences."""
    core = {
        key: (re.sub(r"\s+", "", value) if isinstance(value, str) else value)
        for key, value in sorted((arguments or {}).items())
        if key not in _REGEN_IDENTITY_IGNORED
    }
    return tool_name + ":" + json.dumps(core, ensure_ascii=False, sort_keys=True, default=str)


def _explains_in_chinese(content: str | None) -> bool:
    text = (content or "").strip()
    if text.startswith("{"):
        return False
    return len(_HAN_RE.findall(text)) >= 12


def regeneration_retry_refusal(
    prior_calls: list[Any],
    *,
    current_call_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    content: str | None,
    requires_approval: bool,
) -> AgentToolError | None:
    """Refuse an approval card that would blindly retry a regeneration that just stopped.

    Rules after a regeneration in this turn stopped on the evidence check or the budget:
    - budget stop: no further regeneration in this turn (it cannot succeed now);
    - evidence-check stop: never the identical request again, and at most one changed
      retry (narrowed request) per turn;
    - any approval card that follows a stop must come with a short Chinese explanation
      in the same reply (what blocked, what this next step changes).
    """
    if not requires_approval:
        return None
    account_stops = [
        item for item in prior_calls
        if item.id != current_call_id and item.error_code in _ACCOUNT_STOP_CODES
    ]
    if account_stops:
        quota = any(item.error_code == "MODEL_QUOTA_EXHAUSTED" for item in account_stops)
        return AgentToolError(
            code=account_stops[-1].error_code,
            message=(
                "The model account has no balance; any paid step fails until the user tops up"
                if quota
                else "The model API key was rejected; any paid step fails until it is fixed"
            ),
            resolution=(
                "Do not call tools and do not propose a retry. In one or two short Chinese sentences "
                "tell the user nothing was changed and that they must "
                + ("top up the model account (模型账户余额不足，请充值后重试)" if quota
                   else "fix the model API key in settings")
                + ", then send the request again"
            ),
            retryable=False,
        )
    stops = [
        item
        for item in prior_calls
        if item.id != current_call_id
        and item.tool_name in _REGEN_TOOLS
        and (item.error_code in _GATE_STOP_CODES or item.error_code in _BUDGET_STOP_CODES)
    ]
    if not stops:
        return None
    task_id = (arguments or {}).get("task_id")
    same_task = [s for s in stops if not task_id or (s.arguments or {}).get("task_id") in (None, task_id)]
    if tool_name in _REGEN_TOOLS and same_task:
        if any(s.error_code in _BUDGET_STOP_CODES for s in same_task):
            return AgentToolError(
                code="REGEN_RETRY_NOT_USEFUL",
                message="The report budget stopped the previous regeneration; retrying now cannot succeed",
                resolution=(
                    "Do not call tools. In two or three short Chinese sentences tell the user the "
                    "report budget stopped the rewrite, nothing changed, and ask which next step they "
                    "want: wait and retry later, approve a new report budget on the task page, or "
                    "pick another task"
                ),
                retryable=False,
            )
        identity = _regen_identity(tool_name, arguments)
        if any(_regen_identity(s.tool_name, s.arguments) == identity for s in same_task):
            return AgentToolError(
                code="REGEN_RETRY_IDENTICAL",
                message="This is the same regeneration request that the evidence check just blocked",
                resolution=(
                    "Do not repeat it. First explain in one or two short Chinese sentences why it was "
                    "blocked (too many sentences without evidence support). Then either propose a "
                    "NARROWED request whose feedback limits the rewrite to claims the existing evidence "
                    "supports and say in Chinese what differs from the last request, or propose "
                    "research_read.scout_papers to collect evidence first, or stop and ask the user "
                    "which of these they want"
                ),
                retryable=True,
            )
        if len(same_task) >= 2:
            return AgentToolError(
                code="REGEN_RETRY_LIMIT",
                message="The evidence check blocked this section twice in this turn",
                resolution=(
                    "Do not call tools. Explain in two or three short Chinese sentences that the "
                    "rewrite was blocked twice and the report is unchanged, and ask the user whether "
                    "to collect more evidence first or narrow the request themselves"
                ),
                retryable=False,
            )
    if not _explains_in_chinese(content):
        return AgentToolError(
            code="REGEN_RETRY_NEEDS_EXPLANATION",
            message="An approval after a blocked regeneration needs an explanation for the user",
            resolution=(
                "Propose the call again together with reply text: one or two short Chinese sentences "
                "saying why the last rewrite was blocked and what this next step changes (for a "
                "narrowed request: what was removed or limited)"
            ),
            retryable=True,
        )
    return None


def _ambiguous_task_lookup(call: Any) -> bool:
    if getattr(call, "tool_name", None) != "task_manage.find_tasks":
        return False
    result = getattr(call, "result_summary", None)
    data = result.get("data") if isinstance(result, dict) else None
    candidates = data.get("candidates") if isinstance(data, dict) else None
    return isinstance(candidates, list) and len(candidates) > 1


def _model_tool_content(tool_name: str, result: Any) -> str:
    """What the model reads for an executed call: sanitized, without the Chinese user copy,
    and capped (the full result stays on the tool-call row)."""
    payload = sanitize_summary(result.model_dump(mode="json", warnings=False))
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        payload["error"] = {
            k: v for k, v in payload["error"].items() if k not in {"user_message", "user_next"}
        }
    return tool_context_content(tool_name, payload)


def _budget_note(productive: int) -> str | None:
    """Tell the model how many useful tool calls remain once half the per-turn budget is used.

    Counts productive calls only: refused/mistaken proposals do not eat the useful budget."""
    remaining = _CALL_BUDGET - 1 - productive
    if productive < 3:
        return None
    if remaining <= 0:
        return "本轮工具调用额度已用完：不要再调用任何工具，直接基于已读到的信息作答，并说明还缺什么。"
    return (
        f"本轮还可调用 {remaining} 次工具。把剩余调用留给最关键的一步（例如提交改写、发起需审批的动作）；"
        "信息已经足够时直接行动或作答，不要重复读取。"
    )


_NUDGES = {
    "report-critic": (
        "Runtime notice: your review above is already shown to the user. Do NOT ask the user to "
        "confirm in text. If the user asked to regenerate/rewrite a whole chapter or the whole report, "
        "now call report_manage.request_regeneration (target_kind='section', the most affected "
        "canonical section key, feedback from the user's request, task_id); otherwise call "
        "report_manage.rewrite_sentence for the single most important flawed sentence (exact "
        "original_sentence, rewritten_sentence, reason, canonical section_key, task_id). The approval "
        "card the user sees is the confirmation step."
    ),
    "literature-scout": (
        "Runtime notice: do NOT ask the user to confirm in text. Now call research_read.scout_papers "
        "with task_id, a focused gap_query, and focus_section (canonical section key). The approval "
        "card the user sees is the confirmation step."
    ),
    "task-workflow": (
        "Runtime notice: do NOT ask the user to confirm in text. If the research topic is known, call "
        "task_manage.create_task now with your best goal (including problem boundary and comparison "
        "targets) and repo_urls; the approval card the user sees is the confirmation step and lets "
        "them reject. Only if the topic itself is missing, reply with a short clarification."
    ),
}
_CONFIRM_MARKERS = (
    r"确认|是否|要不要|需要我|请回复|请告诉我|告诉我|同意|批准|审批|可以吗|继续吗|"
    r"confirm|approve|shall i|should i|would you like|let me know"
)
_PROPOSAL_MARKERS: dict[str, re.Pattern[str]] = {
    "report-critic": re.compile(_CONFIRM_MARKERS + r"|原句|改写|section_key|建议", re.IGNORECASE),
    "literature-scout": re.compile(_CONFIRM_MARKERS + r"|论文|检索|搜索|scout|补证据|补充证据", re.IGNORECASE),
    "task-workflow": re.compile(_CONFIRM_MARKERS + r"|创建任务|建任务|任务参数|goal|repo_urls", re.IGNORECASE),
}
_NUDGE_INTENT: dict[str, re.Pattern[str]] = {
    "report-critic": re.compile(r"审|评|改|重写|重新生成|重生成|重做|问题|不足|缺口|质量|证据|检查|挑|毛病|review|critique|regenerat", re.I),
    "literature-scout": re.compile(r"论文|文献|补证据|补充证据|引用|paper|scout", re.I),
    # Only a request for a NEW task may be nudged to create_task (eval tw03/hx05: status and
    # delete requests ended in a create_task card).
    "task-workflow": re.compile(r"新建|创建|建一个|建个|开一个|开个|立项|帮我研究|研究一下|new task", re.I),
}
# A pure question about the report ("what changed since the last version?") asks for an
# answer, not an action card, even though it contains a word like 改 (eval qa07).
_QUESTION_ONLY = re.compile(
    r"(什么|哪些|哪里|多少|吗|么|如何|怎么样|区别|差别)\s*[？?]?\s*$|[？?]\s*$"
)
_IMPERATIVE = re.compile(r"帮我|请|把|给我|改成|改写|重写|重新生成|修改一下|改一下|润色|补上|定稿")
def _unknown_section_key(tool_name: str, arguments: dict[str, Any]) -> AgentToolError | None:
    if tool_name == "report_manage.request_regeneration":
        if arguments.get("target_kind") != "section":
            return None
        raw = arguments.get("target_key")
    elif tool_name == "report_manage.rewrite_sentence":
        raw = arguments.get("section_key")
    else:
        return None
    from ..services.agent_research_facade import _resolve_section_key
    from ..services.report_v3_renderer import SECTION_ARTIFACT_OWNER

    if _resolve_section_key(raw) is not None:
        return None
    keys = ", ".join(SECTION_ARTIFACT_OWNER)
    return AgentToolError(
        code="INVALID_TOOL_ARGUMENTS",
        message=f"Unknown section key {raw!r}; valid keys: {keys}",
        resolution="Use one of the valid keys (sections[].key from get_report) and propose again",
        retryable=True,
    )


_GUIDED_ANSWER_NUDGE = (
    "Runtime notice: the learner's message is an attempt at the current check question. Call "
    "learning.record_answer with their exact words now and relay only the returned feedback; do not "
    "judge the answer yourself."
)
# A source answer that cites nothing (eval nb03 every run, nb02/nb04/qa01 sometimes): the
# notebook has excerpts, the reply makes research statements, but no [S#.#]/[E#] marker.
_FORMAT_REPAIR_NOTE = (
    "Your previous final reply could not be parsed: it mixed prose with a separate JSON object. "
    "Reply again with exactly one raw JSON object {content, response_kind, claims} and nothing "
    "outside it; put the whole answer (with its [S#.#] citations) inside content."
)
_CITE_NUDGE = (
    "Runtime notice: your answer above cites no source. Rewrite the same answer grounded in the "
    "notebook excerpts: end each point with its [S#.#] citation (or [E##] for task evidence). Plain-"
    "language or big-picture answers still cite the excerpts that show the idea; say 「推断」 for a "
    "point no excerpt supports. Keep the same structure and length."
)
_CITE_SKILLS = frozenset({"notebook-qa", "evidence-qa"})
_NO_CITE_WANTED = re.compile(r"不用查|不用资料|不需要引用|不用引用|通用概念|无关|闲聊|翻译|写一首|写个|写一个")
# Only a content question earns the citation nudge: an acknowledgement or "hold on, let me
# think" must not be pushed into decorating a meta reply with source refs.
_CITE_WANTED = re.compile(r"[？?]|什么|怎么|为什么|如何|哪|吗|讲|解释|说说|介绍|总结|对比|比较|分析|借鉴|区别|原理|机制|作用|影响")
# Questions and commands are not answer attempts (提示/跳过/直接告诉我 have their own actions).
_GUIDED_NOT_ANSWER = re.compile(r"[？?]\s*$|提示|跳过|直接告诉|下一步|换一题|开始|重新")
_E_REF = re.compile(r"\[(E\d{1,3}(?:\s*[,，;；、]\s*E\d{1,3})*)\]")
_PAGE_SAID = re.compile(r"第\s*\d+\s*(?:[-–—~、,，]\s*\d+\s*)?页|p\.\s?\d+", re.I)
_SENTENCE_END = re.compile(r"[。！？!?]")


def add_page_mentions(content: str, snapshot: dict[str, dict[str, Any]]) -> str:
    """Insert 「（第 N 页）」 into a sentence that cites paper excerpts but does not say a page.
    Code fences are left alone; a sentence names its pages at most once."""
    out: list[str] = []
    in_fence = False
    for line in content.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if in_fence or "[S" not in line:
            out.append(line)
            continue
        result, pos = "", 0
        for match in re.finditer(r"(?:" + _S_REF.pattern + r")(?:\s*(?:" + _S_REF.pattern + r"))*", line):
            result += line[pos:match.start()]
            pos = match.end()
            pages = sorted({
                page for group in _S_REF.findall(match.group(0)) for ref in _SPLIT.split(group)
                if isinstance(page := (snapshot.get(ref) or {}).get("page"), int)
            })
            body = result.rstrip()
            trail = body[-1:] if body[-1:] and _SENTENCE_END.match(body[-1:]) else ""
            core = body[: len(body) - len(trail)]
            # the sentence is everything after the previous sentence end (or a citation group)
            cut = max([m.end() for m in _SENTENCE_END.finditer(core)] + [core.rfind("]") + 1, 0])
            if pages and core.strip() and not _PAGE_SAID.search(core[cut:]):
                label = (
                    f"第 {pages[0]} 页" if len(pages) == 1
                    else f"第 {pages[0]}–{pages[-1]} 页" if pages[-1] - pages[0] == len(pages) - 1
                    else "第 " + "、".join(map(str, pages)) + " 页"
                )
                result = f"{core}（{label}）{trail}"
            result += match.group(0)
        out.append(result + line[pos:])
    return "\n".join(out)


_NO_TOOL_NOTE = "Runtime notice: this message needs no tool call; reply directly and briefly. "
_TASK_WORDS = re.compile(r"任务|报告|证据|计划|task|report", re.I)
_PRODUCT_Q = re.compile(r"NotebookLM|ChatGPT|你能做什么|你会什么|你是谁|\bMO\b.{0,12}(区别|不同|对比|是什么|能做)", re.I)
_ADD_SOURCE = re.compile(r"(https?://\S+|github\.com/\S+).{0,20}(加到|加入|添加|导入|收录)|(加到|加入|添加|导入|收录).{0,20}(https?://|github\.com/)")
_CALLPATH_Q = re.compile(r"调用(路径|链|流程)|call ?path", re.I)
_ABOUT_SOURCES = re.compile(r"(资料|来源|笔记本).{0,8}(讲了|说了|有什么|是什么|内容)")
_S_REF = re.compile(r"\[(S\d{1,3}\.\d{1,4}(?:\s*[,，;；、]\s*S\d{1,3}\.\d{1,4})*)\]")
_SPLIT = re.compile(r"\s*[,，;；、]\s*")

# P1-3: model-visible history budget (characters of stored message bodies). The newest turns
# are always kept; older ones are cut in big steps so the request prefix stays stable for
# many turns between moves (DeepSeek prefix cache).
HISTORY_CHAR_BUDGET = 100_000


def _message_size(message: Any) -> int:
    return len(message.content or "") + 16


def history_window_start(messages: list[Any], current_user_message_id: str | None) -> int:
    """Index of the first stored message the model sees.

    Deterministic in the stored history: the cut only moves when the kept suffix grows past
    the budget, then jumps forward by about half a budget to the next user message, so
    consecutive requests stay append-only. The cut is always on a user message (a tool
    result is never separated from its call) and never after the current user message."""
    if not messages:
        return 0
    sizes = [_message_size(m) for m in messages]
    total = sum(sizes)
    budget = HISTORY_CHAR_BUDGET
    if total <= budget:
        return 0
    users = [i for i, m in enumerate(messages) if getattr(m.role, "value", m.role) == "user"]
    user_set = set(users)
    current = next((i for i, m in enumerate(messages) if m.id == current_user_message_id), None)
    limit = current if current is not None else (users[-1] if users else len(messages) - 1)
    cut, suffix = 0, total
    while suffix > budget:
        step, nxt = 0, None
        for index in range(cut, len(messages)):
            if index > cut and index in user_set and step >= budget // 2:
                nxt = index
                break
            step += sizes[index]
        if nxt is None or nxt > limit:
            nxt = next((u for u in reversed(users) if cut < u <= limit), None)
            if nxt is None:
                break
            suffix -= sum(sizes[cut:nxt])
            cut = nxt
            break
        suffix -= sum(sizes[cut:nxt])
        cut = nxt
    return min(cut, limit)


def history_projection_note(older: list[Any]) -> str:
    """Model-only projection of the trimmed history (no model call, deterministic)."""
    asked = [
        re.sub(r"\s+", " ", m.content or "").strip()[:80]
        for m in older
        if getattr(m.role, "value", m.role) == "user" and (m.content or "").strip()
    ]
    lines = [
        f"（较早的 {len(older)} 条消息、{len(asked)} 轮对话没有放进上下文，原文仍保存在对话里。"
        "如果用户提到这些轮次里的细节而下面没有，请直接说明并请用户补充，不要猜。）"
    ]
    if asked:
        lines.append("较早轮次里用户问过（最近 12 条）：")
        lines.extend(f"- {item}" for item in asked[-12:])
    return "\n".join(lines)


def _validation_hint(exc: Exception) -> str:
    """Name the failing fields (never values) so the model can fix the call in one retry."""
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return ""
    try:
        parts = [
            f"{'.'.join(str(x) for x in item.get('loc', ()))}: {item.get('msg', '')}"
            for item in errors()[:4]
        ]
    except Exception:
        return ""
    return ("; problems: " + " | ".join(parts))[:400] if parts else ""


_PROPOSAL_CONSENT_TOOLS = frozenset({"proposal.advance", "proposal.choose_direction"})
_PROPOSAL_CONSENT = re.compile(
    r"下一步|下一阶段|继续|进入|推进|往下|往前|可以了|差不多了|就这样|行吧|好的|没问题|开始吧|我选|选\s*D\d|就选|定了|next|go on|continue|move on",
    re.IGNORECASE,
)

PENDING_MARK = "（待核实）"
_SENTENCE_END = re.compile(r"[。！？!?；;\n]")


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"[\s\W_]+", "", text or "")
    return {compact[i : i + 2] for i in range(max(len(compact) - 1, 0))}


def mark_pending_sentences(content: str, claim_texts: list[str]) -> str:
    """Make claims the evidence gate downgraded visible in the answer body (P1-1).

    The sentence that states a downgraded claim gets 「（待核实）」 before its end mark; a claim
    no sentence matches is listed in a trailing 「待核实」 note so certainty is never shown
    for an unsupported statement."""
    text = content or ""
    unmatched: list[str] = []
    for claim in claim_texts:
        claim = (claim or "").strip()
        if not claim:
            continue
        spans: list[tuple[int, int]] = []
        start = 0
        for match in _SENTENCE_END.finditer(text):
            spans.append((start, match.start()))
            start = match.end()
        if start < len(text):
            spans.append((start, len(text)))
        key = re.sub(r"[。！？!?；;，,\s]+$", "", claim)
        target = None
        position = text.find(key) if key else -1
        if position >= 0:
            target = next((span for span in spans if span[0] <= position < max(span[1], span[0] + 1)), None)
        if target is None:
            want = _bigrams(claim)
            best, best_score = None, 0.0
            for span in spans:
                got = _bigrams(text[span[0] : span[1]])
                if not want or not got:
                    continue
                score = len(want & got) / len(want)
                if score > best_score:
                    best, best_score = span, score
            if best is not None and best_score >= 0.6:
                target = best
        if target is None:
            unmatched.append(claim)
            continue
        end = target[1]
        if PENDING_MARK in text[target[0] : end + len(PENDING_MARK)]:
            continue
        text = text[:end] + PENDING_MARK + text[end:]
    if unmatched:
        lines = "\n".join(f"> - {item}" for item in unmatched)
        text = text.rstrip() + "\n\n> **待核实**：以下说法暂时没有可核对的来源依据：\n" + lines
    return text


def _norm_e(ref: str) -> str:
    return f"E{int(ref[1:]):02d}"


class AgentTurnRuntime:
    def __new__(cls, *args: Any, **kwargs: Any) -> "AgentTurnRuntime":
        # Kernel entry switch (docs/plans/2026-10-28-agent-kernel.md §3): with
        # MO_AGENT_KERNEL=on every construction yields the kernel-backed subclass, which keeps
        # this class's behaviour and adds kernel infrastructure. Off (default): unchanged.
        if cls is AgentTurnRuntime:
            from ..kernel.flags import kernel_enabled

            if kernel_enabled():
                from ..kernel.adapter import KernelTurnRuntime

                return super().__new__(KernelTurnRuntime)
        return super().__new__(cls)

    def __init__(
        self,
        *,
        repository: Any,
        skills: SkillCatalog,
        registry: AgentToolRegistry,
        model: AgentModelClient,
        evidence_loader: Callable[[str], dict[str, EvidenceDescriptor]],
        notebook: Any | None = None,
    ) -> None:
        self.repository = repository
        self.skills = skills
        self.registry = registry
        self.model = model
        self.evidence_loader = evidence_loader
        self.notebook = notebook
        self.policy = AgentPolicyGuard()
        self._runtime_notes: list[str] = []
        self._force_answer = False
        self._budget_note: str | None = None
        # turn_id -> frozen model context (blocks, retrieved refs, anchored notes)
        self._frozen: dict[str, dict[str, Any]] = {}

    async def run(self, turn_id: str) -> TurnOutcome:
        turn = self.repository.mark_turn_running(turn_id)
        from ..services.notebook_lens import PreferenceSnapshotUnsupported, parse_lens_snapshot

        try:
            parse_lens_snapshot((turn.continuation or {}).get("preference_snapshot"))
        except PreferenceSnapshotUnsupported:
            return self._fail(turn_id, "PREFERENCE_SNAPSHOT_UNSUPPORTED")
        self._runtime_notes = []
        self._budget_note = None
        if not research_discussion_read_only(self._turn_user_text(turn_id)):
            await self._paper_tree_focus(turn)
        messages = self._model_messages(turn)
        research_context = self._frozen.get(turn_id, {})
        discuss_only = research_context.get("plan_discussion_only") or "result_discussion_runs" in research_context
        try:
            forced = self._forced_skill(turn) if turn.skill_id is None else None
            if forced is None and turn.skill_id is None:
                forced = self._routed_skill(turn, messages)
            if forced is not None:
                self.skills.get(*forced)
                turn = self.repository.set_turn_skill(turn_id, skill_id=forced[0], skill_version=forced[1])
            if turn.skill_id is None or turn.skill_version is None:
                self.repository.begin_model_operation(
                    turn_id, kind="select_skill"
                )
                try:
                    skill_id, skill_version = await self.model.select_skill(
                        messages, [skill for skill in self.skills.all() if skill.id not in _FORCED_ONLY_SKILLS]
                    )
                except Exception:
                    self.repository.finish_model_operation(
                        turn_id, status="ambiguous"
                    )
                    raise
                self.repository.finish_model_operation(
                    turn_id, status="completed"
                )
                self.skills.get(skill_id, skill_version)
                turn = self.repository.set_turn_skill(
                    turn_id, skill_id=skill_id, skill_version=skill_version
                )
            skill = self.skills.get(turn.skill_id, turn.skill_version)
            nudges_used = 0
            format_repairs = 0
            interim_persisted = False
            switched_skill = False
            self._runtime_notes = []
            hint = self._no_tool_hint(turn_id, skill.id)
            if hint:
                self._runtime_notes.append(hint)
            self._force_answer = False

            self._force_code = "TOOL_NOT_ALLOWED"

            while True:
                turn = self.repository.get_turn(turn_id)
                guard = TurnToolGuard.from_calls(self.repository.list_tool_calls_for_turn(turn_id))
                if (
                    guard.productive >= _CALL_BUDGET
                    or turn.proposed_call_count >= PROPOSAL_BACKSTOP
                ):
                    return self._fail(turn_id, "TOOL_CALL_LIMIT_REACHED")
                if not self._force_answer:
                    forced = guard.force_answer()
                    if forced is not None:
                        self._runtime_notes.append(forced)
                        self._force_answer = True
                        self._force_code = "TOOL_MISTAKE_LIMIT"
                reminder = guard.reminder()
                if reminder is not None and reminder not in self._runtime_notes:
                    self._runtime_notes.append(reminder)
                # One visibility per step (dsh: one resolver feeds presentation, lookup and
                # dispatch): the schema the model sees, the policy check and the registry
                # invoke all use `visible`; prompt text only mentions tools in it.
                visible = self._visible_tools(turn, skill)
                self._budget_note = _budget_note(guard.productive)
                tools_off = self._force_answer or discuss_only
                if (
                    guard.productive >= _CALL_BUDGET - 1
                    or turn.proposed_call_count >= PROPOSAL_BACKSTOP - 1
                ):
                    # One more proposal would hit the hard limit: ask for an answer instead of failing.
                    tools_off = True
                    if not self._force_answer:
                        self._force_code = "TOOL_CALL_LIMIT_REACHED"
                # dsh: lexicographic tool order + constant tools array across the session.
                # When tools must be off, keep the same schemas and set tool_choice=none
                # (emptying tools would break the cached prefix at the tools field).
                allowed_definitions = self._wire_definitions(skill, visible, switched_skill)
                self.repository.begin_model_operation(turn_id, kind="complete")
                try:
                    messages = self._model_messages(turn, visible)
                    choice = self._thinking_choice(turn.conversation_id)
                    if (choice == "auto" and skill.id in {"notebook-qa", "evidence-qa", "proposal-mentor", "research-discussion"}
                            and self._frozen.get(turn_id, {}).get("experiment_reasoning")):
                        # Pin the auto decision for this turn, including its tool follow-ups.
                        choice = "high"
                    level_kw = {} if choice == "auto" else {"thinking_level": choice}
                    reply = await self.model.complete(
                        messages,
                        allowed_definitions,
                        need_reasoning=(choice != "off") if choice != "auto" else skill.id in {
                            "research-design",
                            "report-critic",
                        },
                        **level_kw,
                        long_context=skill.id in {
                            "evidence-qa",
                            "research-design",
                            "report-critic",
                        },
                        tool_choice="none" if tools_off else "auto",
                    )
                except Exception:
                    self.repository.finish_model_operation(
                        turn_id, status="ambiguous"
                    )
                    raise
                self.repository.finish_model_operation(
                    turn_id, status="completed"
                )
                self._show_reasoning(turn_id)
                normalized = (
                    reply
                    if isinstance(reply, AgentModelTurn)
                    else AgentModelTurn(
                        content=reply.content, tool_calls=reply.tool_calls
                    )
                )
                if tools_off and normalized.tool_calls:
                    # Tools are off: the model must answer, not call the refused tool again.
                    text = (normalized.content or "").strip()
                    if not text or text.startswith("{"):
                        if discuss_only and format_repairs < 1:
                            format_repairs += 1
                            self._runtime_notes.append("请直接用规定的 JSON 回应用户，本轮无需调用工具。")
                            continue
                        return self._fail(turn_id, self._force_code)
                    normalized = normalized.model_copy(
                        update={
                            "tool_calls": [],
                            "response_kind": (
                                "navigation"
                                if normalized.response_kind == "unstructured"
                                else normalized.response_kind
                            ),
                        }
                    )
                if not normalized.tool_calls:
                    if (
                        format_repairs < 1
                        and ((normalized.content or "").strip() == UNCLASSIFIED_REPLY_TEXT
                             or (skill.id == "research-discussion" and normalized.unwrapped_research))
                    ):
                        # dsh/Codex "respond to model": an unparsable final reply (prose plus a
                        # second, different envelope) gets one factual format note and a retry
                        # instead of the generic fallback reaching the user (eval cp01).
                        format_repairs += 1
                        self._runtime_notes.append(_FORMAT_REPAIR_NOTE)
                        continue
                    if nudges_used < 1 and skill.id == "guided-tutor" and self._guided_answer_unrecorded(turn_id):
                        # The learner answered the check question but the model judged it
                        # itself (eval gl04): the state machine never saw the answer.
                        nudges_used += 1
                        self._runtime_notes.append(_GUIDED_ANSWER_NUDGE)
                        continue
                    if nudges_used < 1 and self._should_nudge(
                        skill.id, turn_id, normalized.content or ""
                    ):
                        nudges_used += 1
                        if (normalized.content or "").strip() and normalized.response_kind != "unstructured":
                            self._persist_interim(turn_id, normalized)
                            interim_persisted = True
                        self._runtime_notes.append(_NUDGES[skill.id])
                        continue
                    if nudges_used < 1 and self._needs_citation(skill.id, turn_id, normalized):
                        nudges_used += 1
                        self._runtime_notes.append(_CITE_NUDGE)
                        continue
                    return self._complete_final(turn_id, normalized)
                if (
                    not interim_persisted
                    and any(
                        item.name in _ACTION_SKILL_TOOLS.get(skill.id, frozenset())
                        for item in normalized.tool_calls
                    )
                    and len((normalized.content or "").strip()) >= 40
                    and not (normalized.content or "").lstrip().startswith("{")
                ):
                    self._persist_interim(turn_id, normalized)
                    interim_persisted = True
                self._keep_reasoning(turn_id, normalized)
                for index, proposed in enumerate(normalized.tool_calls):
                    turn = self.repository.get_turn(turn_id)
                    call = self.repository.record_tool_call(
                        turn_id=turn_id,
                        skill_id=skill.id,
                        skill_version=skill.version,
                        tool_name=proposed.name,
                        tool_version="1",
                        arguments=proposed.arguments,
                        idempotency_key=proposed.id or uuid.uuid4().hex,
                    )
                    turn = self.repository.get_turn(turn_id)
                    guard = TurnToolGuard.from_calls(self.repository.list_tool_calls_for_turn(turn_id))
                    if (
                        guard.productive >= _CALL_BUDGET
                        or turn.proposed_call_count >= PROPOSAL_BACKSTOP
                    ):
                        self._reject(turn, call, AgentToolError(
                            code="TOOL_CALL_LIMIT_REACHED",
                            message="The turn reached its tool-call limit; this call was not executed",
                            resolution="Answer the user with what you have",
                            retryable=False,
                        ))
                        return self._fail(turn_id, "TOOL_CALL_LIMIT_REACHED")
                    if proposed.name == SWITCH_SKILL_TOOL:
                        target_id = str(proposed.arguments.get("skill_id") or "")
                        target = next(
                            (s for s in self.skills.all()
                             if s.id == target_id and s.id not in _FORCED_ONLY_SKILLS),
                            None,
                        )
                        if switched_skill or target is None or target.id == skill.id:
                            self._reject(turn, call, AgentToolError(
                                code="SKILL_SWITCH_UNAVAILABLE",
                                message=(
                                    "Already switched once this turn" if switched_skill
                                    else f"Unknown or current skill: {target_id!r}"
                                ),
                                resolution="Continue with the tools you have, or answer the user",
                                retryable=False,
                            ))
                            continue
                        self.repository.set_turn_skill(
                            turn_id, skill_id=target.id, skill_version=target.version
                        )
                        skill = target
                        switched_skill = True
                        visible = self._visible_tools(turn, skill)
                        switched = AgentToolResult[dict](
                            ok=True,
                            data={
                                "switched_to": target.id,
                                "summary": f"已切换到{target.id}",
                                "tools": sorted(t.split("@")[0] for t in visible),
                            },
                        )
                        self.repository.complete_tool_call(call.id, result=switched)
                        self.repository.append_message(
                            turn.conversation_id,
                            role=MessageRole.TOOL,
                            content=_model_tool_content(proposed.name, switched),
                            turn_id=turn_id,
                            tool_call_id=call.id,
                        )
                        self._skip_rest_of_batch(
                            turn, skill, normalized.tool_calls[index + 1:],
                            reason="the skill switched; use the new skill's tools",
                        )
                        break  # next step: the model sees the new skill's tools
                    try:
                        definition = self.registry.get(proposed.name, "1")
                    except LookupError:
                        error = AgentToolError(
                            code="TOOL_NOT_FOUND",
                            message="The model proposed an unregistered tool",
                            resolution="Select a registered tool",
                            retryable=True,
                        )
                        self._reject(turn, call, error)
                        continue
                    try:
                        parsed_args = definition.args_model.model_validate(
                            proposed.arguments
                        )
                    except Exception as exc:
                        error = AgentToolError(
                            code="INVALID_TOOL_ARGUMENTS",
                            message="Tool arguments did not match the registered schema",
                            resolution=(
                                "Correct the arguments using the published JSON schema"
                                + _validation_hint(exc)
                            ),
                            retryable=True,
                        )
                        self._reject(turn, call, error)
                        continue
                    if (
                        definition.qualified_name in skill.allowed_tools
                        and definition.qualified_name not in visible
                    ):
                        self._reject(turn, call, AgentToolError(
                            code="TOOL_NOT_AVAILABLE",
                            message=f"{proposed.name} is not available in this step (the notebook has no sources to search)",
                            resolution="Use the other listed tools, or answer and suggest adding a source",
                            retryable=False,
                        ))
                        continue
                    repeated = guard.check(proposed.name, proposed.arguments)
                    if repeated is not None:
                        self._reject(turn, call, repeated, force_answer=True)
                        continue
                    if proposed.name in held_off_tools(self._turn_user_text(turn_id)):
                        self._reject(turn, call, AgentToolError(
                            code="USER_ASKED_TO_WAIT",
                            message=f"The user asked in this message not to do this yet ({proposed.name})",
                            resolution="Do not call it. Answer the user's question; you may offer this action as "
                            "an optional next step in one sentence",
                            retryable=False,
                        ), force_answer=True)
                        continue
                    decision = self.policy.evaluate(
                        skill,
                        definition,
                        parsed_args,
                        self._policy_context(turn, proposed, definition, guard),
                    )
                    if decision.error is not None and decision.error.code == "TOOL_NOT_ALLOWED":
                        switched = self._switch_skill_for(turn_id, skill, definition, switched_skill)
                        if switched is not None:
                            # Re-evaluate the same call under the skill that owns the tool.
                            skill = switched
                            switched_skill = True
                            visible = self._visible_tools(turn, skill)
                            decision = self.policy.evaluate(
                                skill,
                                definition,
                                parsed_args,
                                self._policy_context(turn, proposed, definition, guard),
                            )
                        else:
                            refusal = tool_not_allowed(
                                skill.id, definition.qualified_name, self._tool_owners(definition)
                            )
                            self._reject(turn, call, refusal, force_answer=True)
                            continue
                    if (
                        proposed.name == "report_manage.request_regeneration"
                        and proposed.arguments.get("target_kind") == "full"
                    ):
                        # Whole-report rewrites need a separately approved regeneration plan
                        # and budget, which the chat flow cannot grant: steer to sections
                        # before the user ever sees an approval card that would then fail.
                        error = AgentToolError(
                            code="FULL_REGEN_NOT_AVAILABLE",
                            message="Whole-report regeneration is not available from chat",
                            resolution=(
                                "Regenerate ONE section instead: call report_manage.request_regeneration "
                                "with target_kind='section' and the most affected key from "
                                "get_report.section_keys; mention the user can update other sections next"
                            ),
                            retryable=True,
                        )
                        self._reject(turn, call, error)
                        continue
                    refusal = regeneration_retry_refusal(
                        self.repository.list_tool_calls_for_turn(turn_id),
                        current_call_id=call.id,
                        tool_name=proposed.name,
                        arguments=proposed.arguments,
                        content=normalized.content,
                        requires_approval=decision.requires_approval,
                    )
                    if refusal is not None:
                        # Budget stop / second gate block: the next reply must be the explanation.
                        self._reject(
                            turn, call, refusal,
                            force_answer=refusal.code in {"REGEN_RETRY_NOT_USEFUL", "REGEN_RETRY_LIMIT"},
                        )
                        continue
                    bad_key = (
                        _unknown_section_key(proposed.name, proposed.arguments)
                        if decision.requires_approval
                        else None
                    )
                    if bad_key is not None:
                        # Check before the card: a guessed key used to fail only after the
                        # user approved (real run: 'validation_plan' -> ARTIFACT_NOT_FOUND).
                        self._reject(turn, call, bad_key)
                        continue
                    if proposed.name in _PROPOSAL_CONSENT_TOOLS and not _PROPOSAL_CONSENT.search(
                        self._turn_user_text(turn_id)
                    ):
                        # Moving the stage or picking a direction is the user's decision; the
                        # model used to advance right after recording answers (role-play run 2).
                        self._reject(
                            turn,
                            call,
                            AgentToolError(
                                code="USER_CONSENT_REQUIRED",
                                message="The user has not asked to move on or named a choice in this message",
                                resolution=(
                                    "Do not call this tool now. Summarize the current stage in Chinese "
                                    "and ask the user whether to move on (or which direction to pick)."
                                ),
                                retryable=False,
                            ),
                        )
                        continue
                    if decision.requires_approval and self._unresolved_task_choice(
                        turn_id, proposed.arguments.get("task_id")
                    ):
                        error = AgentToolError(
                            code="TASK_CHOICE_REQUIRED",
                            message=(
                                "Several research tasks match the user's description and the "
                                "user has not picked one"
                            ),
                            resolution=(
                                "Do not guess. Stop calling tools and, in two or three Chinese "
                                "sentences, ask the user to pick a task from the candidate card, "
                                "saying how the candidates differ (status, report, time, topic)"
                            ),
                            retryable=False,
                        )
                        self._reject(turn, call, error)
                        continue
                    if decision.requires_approval:
                        if (
                            not interim_persisted
                            and _explains_in_chinese(normalized.content)
                            and any(
                                item.error_code in _GATE_STOP_CODES | _BUDGET_STOP_CODES
                                for item in self.repository.list_tool_calls_for_turn(turn_id)
                            )
                        ):
                            # The explanation must reach the user before the new card.
                            self._persist_interim(turn_id, normalized)
                            interim_persisted = True
                        self._skip_rest_of_batch(
                            turn, skill, normalized.tool_calls[index + 1:]
                        )
                        return self._request_approval(
                            turn, call, definition, proposed.arguments
                        )
                    if decision.error is not None:
                        self._reject(turn, call, decision.error)
                        continue
                    if proposed.name == "proposal.ask_frontier" and skill.id == "proposal-mentor" and (
                        self._experiment_publication_issue(turn) is not None
                        or any(self._is_experiment_draft(item.name, item.arguments)
                               for item in normalized.tool_calls[index + 1:])
                    ):
                        self._reject(turn, call, AgentToolError(
                            code="EXPERIMENT_DRAFT_REVIEW_REQUIRED",
                            message="An unresolved experiment draft cannot supply recommended defaults",
                            resolution="Resolve the draft review first, or ask about the unresolved condition in your reply",
                            retryable=False,
                        ))
                        continue
                    result = await self.registry.invoke(
                        skill_id=skill.id,
                        skill_version=skill.version,
                        allowed_tools=visible,
                        tool_name=proposed.name,
                        tool_version="1",
                        context=AgentToolContext(
                            conversation_id=turn.conversation_id,
                            turn_id=turn_id,
                            call_id=call.id,
                        ),
                        arguments=proposed.arguments,
                    )
                    self.repository.complete_tool_call(call.id, result=result)
                    self.repository.append_message(
                        turn.conversation_id,
                        role=MessageRole.TOOL,
                        content=_model_tool_content(proposed.name, result),
                        turn_id=turn_id,
                        tool_call_id=call.id,
                        task_id=result.task_id,
                        evidence_ids=result.evidence_ids,
                    )
        except ModelCallError as exc:
            return self._fail(turn_id, exc.code)
        except ModelConfigError:
            return self._fail(turn_id, "MODEL_CONFIG_INVALID")
        except LookupError:
            return self._fail(turn_id, "SKILL_NOT_FOUND")
        except _ClaimGateError as exc:
            # Interim claim gates raise here. Keep the gate code; do not rewrite it
            # into AGENT_INTERNAL_ERROR or continue into the proposed tools.
            return self._fail(turn_id, exc.code)
        except Exception:
            # Never leave a turn "running" forever (seen: a malformed model claim raised a
            # ValidationError mid-turn and the UI spun until restart).
            logging.getLogger(__name__).exception("agent turn %s crashed", turn_id)
            try:
                self.repository.session.rollback()
            except Exception:
                pass
            return self._fail(turn_id, "AGENT_INTERNAL_ERROR")

    async def resume(self, approval_id: str) -> TurnOutcome:
        approval = self.repository.get_approval(approval_id)
        turn = self.repository.get_turn(approval.turn_id)
        if turn.status is not TurnStatus.WAITING_USER:
            return TurnOutcome(
                turn_id=turn.id,
                status=turn.status,
                proposed_call_count=turn.proposed_call_count,
                error_code=turn.error_code,
            )
        if self._resume_must_parse_snapshot(approval) and self._snapshot_unsupported(turn):
            blocked = self._block_unsupported_resume(approval.id, turn.id)
            if blocked is not None:
                return blocked
            current = self.repository.get_turn(turn.id)
            if current.status is not TurnStatus.WAITING_USER:
                return TurnOutcome(
                    turn_id=current.id,
                    status=current.status,
                    proposed_call_count=current.proposed_call_count,
                    error_code=current.error_code,
                )
        call = (
            self.repository.claim_approved_tool_call(approval_id)
            if approval.status.value == "approved"
            else self.repository.reject_approved_tool_call(approval_id)
        )
        if call is None:
            current = self.repository.get_turn(approval.turn_id)
            return TurnOutcome(
                turn_id=current.id,
                status=current.status,
                proposed_call_count=current.proposed_call_count,
                error_code=current.error_code,
            )
        if approval.status.value == "approved":
            result = await self.registry.invoke(
                skill_id=call.skill_id,
                skill_version=call.skill_version,
                allowed_tools=self._resume_allowed_tools(call),
                tool_name=call.tool_name,
                tool_version=call.tool_version,
                context=AgentToolContext(
                    conversation_id=call.conversation_id,
                    turn_id=call.turn_id,
                    call_id=call.id,
                ),
                arguments=call.arguments,
            )
            self.repository.complete_tool_call(call.id, result=result)
            content = sanitize_summary(
                result.model_dump(mode="json", warnings=False)
            )
            model_content = _model_tool_content(call.tool_name, result)
            task_id = result.task_id
            evidence_ids = result.evidence_ids
        else:
            saved = self.repository.get_tool_call(call.id)
            error = dict((saved.result_summary or {}).get("error") or {})
            # The model reads message/resolution; the Chinese card copy is not its context.
            content = {"error": {k: v for k, v in error.items() if k not in {"user_message", "user_next"}}}
            model_content = json.dumps(content, ensure_ascii=False)
            task_id = None
            evidence_ids = []
        self.repository.append_message(
            call.conversation_id,
            role=MessageRole.TOOL,
            content=model_content,
            turn_id=call.turn_id,
            tool_call_id=call.id,
            task_id=task_id,
            evidence_ids=evidence_ids,
        )
        self.repository.resume_turn(call.turn_id)
        if approval.status.value != "approved" and "commented:" not in str(
            content.get("error", {}).get("message", "")
        ):
            # A plain "No" ends the turn (Codex Abort / Claude "No"): no further model step,
            # so no chance of re-raising the same card.
            return self._complete_final(
                call.turn_id,
                AgentModelTurn(
                    content="好的，这一步不做了，什么都没有改动。如果想换个改法，直接告诉我就行。",
                    response_kind="navigation",
                ),
            )
        if approval.status.value == "approved" and call.tool_name == "research_read.scout_papers":
            followup = self._propose_regeneration_after_scout(call, content)
            if followup is not None:
                return followup
        return await self.run(call.turn_id)

    def _resume_must_parse_snapshot(self, approval: Any) -> bool:
        if approval.status.value == "approved":
            return True
        if approval.status.value != "rejected":
            return False
        call = self.repository.get_tool_call(approval.tool_call_id)
        comment = str((call.result_summary or {}).get("rejection_comment") or "").strip()
        return bool(comment)

    def _snapshot_unsupported(self, turn: Any) -> bool:
        from ..services.notebook_lens import PreferenceSnapshotUnsupported, parse_lens_snapshot

        try:
            parse_lens_snapshot((turn.continuation or {}).get("preference_snapshot"))
        except PreferenceSnapshotUnsupported:
            return True
        return False

    def _block_unsupported_resume(self, approval_id: str, turn_id: str) -> TurnOutcome | None:
        from ..services.agent_failure_presentation import failure_presentation

        payload = failure_presentation(
            turn_id, "PREFERENCE_SNAPSHOT_UNSUPPORTED"
        ).model_dump(mode="json")
        blocked = self.repository.block_unsupported_approval_resume(
            approval_id, failure_payload=payload
        )
        if blocked is None:
            return None
        return TurnOutcome(
            turn_id=blocked.id,
            status=blocked.status,
            proposed_call_count=blocked.proposed_call_count,
            error_code=blocked.error_code,
        )

    def _request_approval(
        self, turn: Any, call: Any, definition: Any, arguments: dict[str, Any]
    ) -> TurnOutcome:
        approval, _token = self.repository.request_approval(
            call.id,
            reason="The proposed Agent action requires user approval",
            impact=definition.description,
            required_action="Approve or reject this tool call",
            risk=definition.risk,
        )
        payload: dict[str, Any] = {
            "approval_id": approval.id,
            "reason": approval.reason,
            "impact": approval.impact,
            "required_action": approval.required_action,
        }
        try:
            from ..services.agent_approval_details import approval_details

            title, details = approval_details(
                definition.name, arguments, getattr(self.repository, "session", None)
            )
            payload["action_title"] = title
            payload["details"] = [detail.model_dump() for detail in details]
        except Exception:
            pass
        self.repository.append_event(
            turn.conversation_id, ConversationEventType.WAITING_USER, payload
        )
        return TurnOutcome(
            turn_id=turn.id,
            status=TurnStatus.WAITING_USER,
            proposed_call_count=self.repository.get_turn(turn.id).proposed_call_count,
            requires_approval=True,
            approval_id=approval.id,
        )

    def _propose_regeneration_after_scout(
        self, call: Any, content: Any
    ) -> TurnOutcome | None:
        """Scout wrote new ledger evidence: propose the affected section regeneration now."""
        data = content.get("data") if isinstance(content, dict) else None
        if not isinstance(content, dict) or not content.get("ok") or not isinstance(data, dict):
            return None
        new_ids = data.get("new_evidence_ids") or []
        if not new_ids:
            return None
        skill = self.skills.get(call.skill_id, call.skill_version)
        if "report_manage.request_regeneration@1" not in skill.allowed_tools:
            return None
        turn = self.repository.get_turn(call.turn_id)
        if turn.proposed_call_count >= 5:
            return None
        # "只补证据、先别改报告": the user held off the rewrite in this turn. This follow-up
        # card is raised by the runtime, not proposed by the model, so it skips the
        # USER_ASKED_TO_WAIT gate and must check the hold itself.
        if "report_manage.request_regeneration" in held_off_tools(self._turn_user_text(call.turn_id)):
            return None
        from ..services.agent_research_facade import _resolve_section_key

        section = _resolve_section_key(call.arguments.get("focus_section")) or "research_landscape"
        gap = (call.arguments.get("gap_query") or "").strip()
        feedback = (
            f"本轮论文调研向证据账本新增了 {len(new_ids)} 条证据"
            + (f"（缺口：{gap[:300]}）" if gap else "")
            + "。请在本章吸收这些新证据：补充或修正相关论述并引用新证据；没有证据支撑的说法保持「推断」标注，其他内容尽量不变。"
        )
        arguments = {
            "task_id": call.arguments.get("task_id"),
            "target_kind": "section",
            "target_key": section,
            "feedback": feedback[:4000],
            "feedback_category": "evidence_boundary",
            "idempotency_key": f"scout-followup-{call.id}",
        }
        definition = self.registry.get("report_manage.request_regeneration", "1")
        followup = self.repository.record_tool_call(
            turn_id=call.turn_id,
            skill_id=skill.id,
            skill_version=skill.version,
            tool_name="report_manage.request_regeneration",
            tool_version="1",
            arguments=arguments,
            idempotency_key=f"scout-followup-{call.id}",
        )
        return self._request_approval(turn, followup, definition, arguments)

    def _unresolved_task_choice(self, turn_id: str, task_id: Any) -> bool:
        """True when this turn's find_tasks returned several candidates (including the
        targeted task) and the user has not picked one via the candidate card."""
        if not task_id:
            return False
        lister = getattr(self.repository, "list_tool_calls_for_turn", None)
        if lister is None:
            return False
        try:
            calls = lister(turn_id)
            if self._bound_task_id(self.repository.get_turn(turn_id)):
                return False
        except Exception:
            return False
        for item in calls:
            if not _ambiguous_task_lookup(item):
                continue
            data = (item.result_summary or {}).get("data") or {}
            candidates = [c for c in data.get("candidates") or [] if isinstance(c, dict)]
            target = next((c for c in candidates if c.get("task_id") == task_id), None)
            if target is None:
                continue
            # Same-named siblings cannot be told apart from the user's words: the user must
            # pick from the card. Differently named matches are left to the model.
            if any(
                c.get("task_id") != task_id and c.get("title") == target.get("title")
                for c in candidates
            ):
                return True
        return False

    def _needs_citation(self, skill_id: str, turn_id: str, reply: AgentModelTurn) -> bool:
        if skill_id not in _CITE_SKILLS or reply.response_kind != "research":
            return False
        content = reply.content or ""
        if len(content.strip()) < 60 or _S_REF.search(content) or _E_REF.search(content):
            return False
        user_text = self._turn_user_text(turn_id)
        if _NO_CITE_WANTED.search(user_text) or not _CITE_WANTED.search(user_text):
            return False
        if held_off_tools(user_text):
            return False
        try:
            turn = self.repository.get_turn(turn_id)
        except Exception:
            return False
        return bool(self._source_refs(turn.conversation_id))

    def _no_tool_hint(self, turn_id: str, skill_id: str) -> str | None:
        """Notebook-QA messages that need no tool (eval nb07, n06, hx06): a question about MO
        itself, a request to add a URL/repo as a source, or a question about the sources of a
        notebook that has none. The note goes after the history, so the cached prefix is untouched."""
        if skill_id != "notebook-qa":
            return None
        text = self._turn_user_text(turn_id)
        if _TASK_WORDS.search(text):
            return None
        if _PRODUCT_Q.search(text):
            return _NO_TOOL_NOTE + "This is a question about MO itself: answer from what MO is."
        if _CALLPATH_Q.search(text):
            return (
                "Runtime notice: for a call path, treat each entry point (a CLI run(), a hub/wrapper "
                "forward) as its own flow in its own bullet; never chain two entries unless an "
                "excerpt shows one calling the other."
            )
        if _ADD_SOURCE.search(text):
            return _NO_TOOL_NOTE + "Adding a source is done by the user with the composer +; say so."
        if self.notebook is not None and _ABOUT_SOURCES.search(text):
            try:
                empty = not self._has_notebook_sources(self.repository.get_turn(turn_id).conversation_id)
            except Exception:  # noqa: BLE001
                empty = False
            if empty:
                return _NO_TOOL_NOTE + "The notebook has no sources: say so and suggest adding one."
        return None

    def _turn_user_text(self, turn_id: str) -> str:
        try:
            turn = self.repository.get_turn(turn_id)
            getter = getattr(self.repository, "get_message", None)
            if getter is not None and turn.user_message_id:
                message = getter(turn.user_message_id)
                if message is not None:
                    return message.content or ""
            # page_messages returns the OLDEST messages: in a long conversation the
            # turn's message may be missing from this page (only a fallback now).
            messages, _ = self.repository.page_messages(turn.conversation_id, limit=200)
        except Exception:
            return ""
        return next((m.content or "" for m in messages if m.id == turn.user_message_id), "")

    def _guided_answer_unrecorded(self, turn_id: str) -> bool:
        """A check question is open, the learner wrote a statement, and no learning tool ran."""
        try:
            turn = self.repository.get_turn(turn_id)
            if not self._guided_on(turn.conversation_id):
                return False
            from ..services.notebook_guided import GuidedService

            state = GuidedService(self.notebook.session).compact_state(turn.conversation_id)
        except Exception:
            return False
        if "当前检查题" not in state or "阶段 checking" not in state:
            return False
        text = self._turn_user_text(turn_id).strip()
        if not text or _GUIDED_NOT_ANSWER.search(text):
            return False
        calls = self.repository.list_tool_calls_for_turn(turn_id)
        return not any(item.tool_name.startswith("learning.") for item in calls)

    def _should_nudge(self, skill_id: str, turn_id: str, content: str) -> bool:
        tools = _ACTION_SKILL_TOOLS.get(skill_id)
        if not tools:
            return False
        marker = _PROPOSAL_MARKERS.get(skill_id)
        if marker is None or not marker.search(content or ""):
            return False
        intent = _NUDGE_INTENT.get(skill_id)
        user_text = self._turn_user_text(turn_id)
        if tools & held_off_tools(user_text):
            return False  # "先别重新生成…" asks for an answer, not an action card
        if _QUESTION_ONLY.search(user_text) and not _IMPERATIVE.search(user_text):
            return False
        if intent is not None and not intent.search(user_text):
            # Only push toward the action card when the user asked for that kind of work
            # (a glossary request routed to report-critic must not end in a rewrite card).
            return False
        lister = getattr(self.repository, "list_tool_calls_for_turn", None)
        if lister is None:
            return False
        try:
            calls = lister(turn_id)
        except Exception:
            return False
        # The model is asking the user to pick among several matching tasks: let the
        # choice card do its job instead of pushing the model to guess one.
        if calls and any(_ambiguous_task_lookup(item) for item in calls):
            try:
                bound = self._bound_task_id(self.repository.get_turn(turn_id))
            except Exception:
                bound = None
            if not bound:
                return False
        # Never nudge after an approval-gated action already happened in this turn
        # (including resumes after approve/reject).
        return not any(
            item.tool_name in tools or item.approval_id is not None for item in calls
        )

    @staticmethod
    def _is_experiment_draft(tool_name: str, arguments: dict[str, Any]) -> bool:
        return tool_name == "proposal.draft_contract" and (
            arguments.get("experiment_design_required") is True or arguments.get("experiment_design") is not None
        )

    def _experiment_publication_issue(self, turn: Any) -> str | None:
        if turn.skill_id != "proposal-mentor" or not turn.proposed_call_count:
            return None
        attempt = next((call for call in reversed(self.repository.list_tool_calls_for_turn(turn.id))
                        if self._is_experiment_draft(call.tool_name, call.arguments)), None)
        if attempt is None:
            return None
        from ..services.proposal_service import ProposalService

        candidate = attempt.arguments.get("experiment_design")
        submitted = candidate if attempt.status == ToolCallStatus.COMPLETED and isinstance(candidate, dict) else None
        return ProposalService(self.repository.session).experiment_publication_issue(turn.conversation_id, submitted)

    def _persist_interim(self, turn_id: str, reply: AgentModelTurn) -> None:
        turn = self.repository.get_turn(turn_id)
        if turn.skill_id == "proposal-mentor" and (
            any(self._is_experiment_draft(call.name, call.arguments) for call in reply.tool_calls)
            or self._experiment_publication_issue(turn)
        ):
            return
        text, evidence_ids, _task = self._prepare_content(turn, reply, strict=False)
        if not text.strip():
            return
        self.repository.append_message(
            turn.conversation_id,
            role=MessageRole.ASSISTANT,
            content=scrub_internal_codes(text),
            turn_id=turn_id,
            evidence_ids=evidence_ids,
            **self._message_meta_kwargs(turn.conversation_id, text, reply),
        )

    def _complete_final(
        self, turn_id: str, reply: AgentModelTurn
    ) -> TurnOutcome:
        turn = self.repository.get_turn(turn_id)
        if issue := self._experiment_publication_issue(turn):
            reply = AgentModelTurn(content=issue, response_kind="clarification")
        if reply.response_kind == "unstructured":
            return self._fail(turn_id, "RESPONSE_METADATA_REQUIRED")
        if reply.response_kind == "research" and not reply.claims:
            if _S_REF.search(reply.content or ""):
                return self._fail(turn_id, "CLAIMS_REQUIRED")
            # An uncited general answer (e.g. "写个快速排序，和仓库无关") mislabelled as research.
            reply = reply.model_copy(update={"response_kind": "clarification"})
        reply = self._pick_prompt_instead_of_fallback(turn_id, reply)
        try:
            content, evidence_ids, message_task_id = self._prepare_content(turn, reply, strict=True)
        except _ClaimGateError as exc:
            return self._fail(turn_id, exc.code)
        content = self._with_page_mentions(turn.conversation_id, content)
        self._meta_turn_id = turn_id
        model_context = (turn.continuation or {}).get("model_context") or {}
        message = self.repository.append_message(
            turn.conversation_id,
            role=MessageRole.ASSISTANT,
            content=scrub_internal_codes(content),
            turn_id=turn_id,
            task_id=message_task_id,
            evidence_ids=evidence_ids,
            **self._message_meta_kwargs(
                turn.conversation_id,
                content,
                reply,
                shorter=model_context.get("response_length") == "shorter",
                guides=[topic for topic in model_context.get("research_guides", []) if f"research-guide:{topic}" not in evidence_ids],
            ),
        )
        if (model_context.get("research_draft") and "result_discussion_runs" not in model_context
                and not model_context.get("plan_discussion_only")):
            try:
                from ..memory.research import record_teaching_reply

                record_teaching_reply(turn.conversation_id, turn.user_message_id, message.id)
            except Exception:
                logging.getLogger(__name__).debug("research teaching note skipped", exc_info=True)
        saved = self.repository.finish_turn(turn_id, status=TurnStatus.COMPLETED)
        self.repository.append_event(
            turn.conversation_id,
            ConversationEventType.ASSISTANT_COMPLETED,
            {
                "message_id": message.id,
                "message_seq": message.seq,
                "turn_id": turn_id,
            },
        )
        return TurnOutcome(
            turn_id=turn_id,
            status=saved.status,
            proposed_call_count=saved.proposed_call_count,
            assistant_message_id=message.id,
        )

    def _pick_prompt_instead_of_fallback(self, turn_id: str, reply: AgentModelTurn) -> AgentModelTurn:
        """The model's reply could not be classified while several tasks matched and the user
        has not picked one: say what to do (pick from the card) instead of the generic fallback."""
        from .model_protocol import UNCLASSIFIED_REPLY_TEXT

        if (reply.content or "").strip() != UNCLASSIFIED_REPLY_TEXT:
            return reply
        lister = getattr(self.repository, "list_tool_calls_for_turn", None)
        if lister is None:
            return reply
        try:
            calls = lister(turn_id)
            if self._bound_task_id(self.repository.get_turn(turn_id)):
                return reply
        except Exception:
            return reply
        lookup = next((item for item in reversed(calls) if _ambiguous_task_lookup(item)), None)
        if lookup is None:
            return reply
        count = len(((lookup.result_summary or {}).get("data") or {}).get("candidates") or [])
        return AgentModelTurn(
            content=(
                f"找到 {count} 个可能相关的研究任务，标题很接近，我不替你猜。"
                "请在上面的候选卡里点选一个（卡片上标了报告版本、状态和创建时间，方便区分），"
                "选好后我会接着处理你刚才的请求。"
            ),
            response_kind="clarification",
        )

    # ------------------------------------------------------------ citations

    def _bound_task_id(self, turn: Any) -> str | None:
        bound = (turn.continuation or {}).get("bound_task_id")
        if bound:
            return bound
        if self.notebook is not None:
            try:
                tasks = self.notebook.enabled_task_ids(turn.conversation_id)
            except Exception:
                tasks = []
            if tasks:
                return tasks[0]
        return None

    def _ledger_refs(self, conversation_id: str) -> dict[str, str]:
        finder = getattr(self.repository, "latest_completed_tool_call", None)
        if finder is None:
            return {}
        try:
            call = finder(conversation_id, "research_read.list_evidence")
        except Exception:
            return {}
        if call is None:
            return {}
        data = (call.result_summary or {}).get("data") or {}
        refs: dict[str, str] = {}
        for item in data.get("items") or []:
            if isinstance(item, dict) and item.get("ref") and item.get("id"):
                refs[_norm_e(str(item["ref"]))] = str(item["id"])
        return refs

    def _source_refs(self, conversation_id: str) -> dict[str, str]:
        if self.notebook is None:
            return {}
        try:
            return dict(self.notebook.ref_to_evidence(conversation_id))
        except Exception:
            return {}

    def _prepare_content(
        self, turn: Any, reply: AgentModelTurn, *, strict: bool
    ) -> tuple[str, list[str], str | None]:
        """Resolve [E##]/[S#.#] refs to stable evidence ids and gate claims (R-003)."""
        from .policy import ClaimLabel
        from ..repro.research_examples.guides import GUIDES, PREFIX as GUIDE_PREFIX

        e_refs = self._ledger_refs(turn.conversation_id)
        s_refs = self._source_refs(turn.conversation_id)
        bound = self._bound_task_id(turn)
        content = reply.content or ""

        # 1. Claims: translate label-style evidence ids.
        for claim in reply.claims:
            resolved: list[str] = []
            for raw in claim.evidence_ids:
                key = str(raw).strip().strip("[]")
                if re.fullmatch(r"S\d{1,3}\.\d{1,4}", key):
                    resolved.append(s_refs.get(key, key))
                elif re.fullmatch(r"E\d{1,3}", key):
                    resolved.append(e_refs.get(_norm_e(key), key))
                else:
                    resolved.append(str(raw))
            claim.evidence_ids = resolved
            only_sources = bool(resolved) and all(
                item.startswith(("nbchunk:", "research-run:", "repro-run:", GUIDE_PREFIX)) for item in resolved
            )
            if not claim.task_id and bound and not only_sources:
                claim.task_id = bound

        # 2. Content: renumber ledger refs in order of appearance; expand lists.
        e_order: list[str] = []
        e_new: dict[str, str] = {}

        def _e_sub(match: re.Match[str]) -> str:
            out = []
            for ref in _SPLIT.split(match.group(1)):
                key = _norm_e(ref)
                evidence_id = e_refs.get(key)
                if evidence_id is None:
                    out.append(f"[{key}]")
                    continue
                if evidence_id not in e_new:
                    e_order.append(evidence_id)
                    e_new[evidence_id] = f"E{len(e_order):02d}"
                out.append(f"[{e_new[evidence_id]}]")
            return "".join(out)

        s_order: list[str] = []

        def _s_sub(match: re.Match[str]) -> str:
            out = []
            for ref in _SPLIT.split(match.group(1)):
                evidence_id = s_refs.get(ref)
                if evidence_id is not None and evidence_id not in s_order:
                    s_order.append(evidence_id)
                out.append(f"[{ref}]")
            return "".join(out)

        if e_refs:
            content = _E_REF.sub(_e_sub, content)
        content = _S_REF.sub(_s_sub, content)

        # 3. Claim gate.
        evidence: dict[str, EvidenceDescriptor] = {}
        for task_id in {claim.task_id for claim in reply.claims}:
            if task_id:
                evidence.update(self.evidence_loader(task_id))
        for evidence_id in s_refs.values():
            evidence[evidence_id] = EvidenceDescriptor(
                id=evidence_id, task_id=NOTEBOOK_EVIDENCE_SCOPE, source_type="notebook_source"
            )
        guide_refs = {ref for claim in reply.claims for ref in claim.evidence_ids
                      if ref.startswith(GUIDE_PREFIX) and ref.removeprefix(GUIDE_PREFIX) in GUIDES}
        if self._frozen.get(turn.id, {}).get("research_draft"):
            for ref in guide_refs:
                evidence[ref] = EvidenceDescriptor(id=ref, task_id=NOTEBOOK_EVIDENCE_SCOPE, source_type="document")
        if self.notebook is not None and any(ref.startswith("research-run:") for claim in reply.claims for ref in claim.evidence_ids):
            from ..services.research_experiments import ResearchExperiments

            run_ids = {key.split(":")[1] for claim in reply.claims for key in claim.evidence_ids
                       if key.startswith("research-run:") and key.count(":") == 2}
            discussion_runs = self._frozen.get(turn.id, {}).get("result_discussion_runs")
            if discussion_runs is not None:
                run_ids.intersection_update(discussion_runs)
            rows = ResearchExperiments(self.notebook.session).result_context(turn.conversation_id, run_ids) if run_ids else []
            for row in rows:
                if row["run_id"] in run_ids and (evidence_id := row.get("evidence_id")):
                    evidence[evidence_id] = EvidenceDescriptor(
                        id=evidence_id, task_id=NOTEBOOK_EVIDENCE_SCOPE, source_type="run_log",
                    )
        if self.notebook is not None:
            from ..services.proposal_repro import ProposalReproService
            from ..repro.service import ReproError

            refs = {ref for claim in reply.claims for ref in claim.evidence_ids if ref.startswith('repro-run:')}
            run_ids = {ref.split(':')[1] for ref in refs if ref.count(':') == 2}
            for run_id in run_ids:
                try:
                    checked = ProposalReproService(self.notebook.session).inspect(turn.conversation_id, run_id)
                except ReproError:
                    continue
                for ref in refs.intersection(checked['evidence_ids']):
                    evidence[ref] = EvidenceDescriptor(id=ref, task_id=NOTEBOOK_EVIDENCE_SCOPE, source_type='run_log')
        for claim in reply.claims:
            # The model sometimes sets claims_reproduction_success on a plain code-reading
            # claim ("loss is computed in ComputeLoss"). Without any reproduction wording the
            # flag is a protocol slip, not a reproduction claim: clear it instead of failing the
            # whole turn (eval cp02). A sentence that does claim reproduction is still refused.
            if claim.claims_reproduction_success and (
                not _REPRODUCTION_WORDS.search(claim.text or "")
                or _NOT_DONE_WORDS.search(claim.text or "")
            ):
                claim.claims_reproduction_success = False
        gate_errors = validate_assistant_claims(reply.claims, evidence=evidence)
        if any(error.code == "RUN_LOG_REQUIRED" for error in gate_errors):
            logging.getLogger(__name__).warning(
                "RUN_LOG_REQUIRED claims=%r",
                [c.text[:160] for c in reply.claims if c.claims_reproduction_success],
            )
            # Do this before the pending rewrite. Relabeling would hide a
            # reproduction-success sentence that no run log supports.
            raise _ClaimGateError("RUN_LOG_REQUIRED")
        # Prefer delivering the assistant draft over failing the whole turn: only the claims
        # that fail the gate are downgraded to pending, and the visible body says so (P1-1).
        downgraded: list[str] = []
        self._downgraded_claims = set()
        for claim in reply.claims:
            if validate_assistant_claims([claim], evidence=evidence):
                claim.label = ClaimLabel.PENDING
                claim.claims_reproduction_success = False
                downgraded.append(claim.text)
                self._downgraded_claims.add(id(claim))
        errors = validate_assistant_claims(reply.claims, evidence=evidence)
        if errors and strict:
            raise _ClaimGateError(errors[0].code)
        if downgraded:
            content = mark_pending_sentences(content, downgraded)

        claim_ledger = [
            evidence_id
            for claim in reply.claims
            for evidence_id in claim.evidence_ids
            if evidence_id in evidence and not evidence_id.startswith("nbchunk:")
        ]
        claim_sources = [
            evidence_id
            for claim in reply.claims
            for evidence_id in claim.evidence_ids
            if evidence_id.startswith("nbchunk:") and evidence_id in evidence
        ]
        ordered: list[str] = []
        for evidence_id in [*e_order, *claim_ledger, *s_order, *claim_sources]:
            if evidence_id not in ordered:
                ordered.append(evidence_id)
        task_ids = {claim.task_id for claim in reply.claims if claim.task_id}
        message_task = next(iter(task_ids)) if len(task_ids) == 1 else None
        if message_task is None and e_order and bound:
            message_task = bound
        return content, ordered, message_task

    def _with_page_mentions(self, conversation_id: str, content: str) -> str:
        """Say paper pages in the text (「（第 4 页）[S2.33]」) for points that cite a paper excerpt
        but do not name the page; applied to the stored answer, never to the prompt prefix."""
        if self.notebook is None or not content:
            return content
        refs = [ref for group in _S_REF.findall(content) for ref in _SPLIT.split(group)]
        if not refs:
            return content
        try:
            snapshot = self.notebook.citation_snapshot(conversation_id, refs)
        except Exception:  # noqa: BLE001 - the answer is fine without it
            return content
        return add_page_mentions(content, snapshot)

    def _message_meta_kwargs(
        self, conversation_id: str, content: str, reply: AgentModelTurn, *, shorter: bool = False,
        guides: list[str] | None = None,
    ) -> dict[str, Any]:
        """Claim labels after the gate + a snapshot of the [S#.#] sources the body cites."""
        meta: dict[str, Any] = {}
        if guides:
            meta["research_guides"] = guides
        if reply.claims:
            meta["claims"] = [
                {
                    "label": getattr(claim.label, "value", str(claim.label)),
                    "text": claim.text,
                    "evidence_ids": list(claim.evidence_ids),
                    "downgraded": id(claim) in getattr(self, "_downgraded_claims", set()),
                }
                for claim in reply.claims
            ]
        shown = getattr(self, "_shown_reasoning", {}).get(getattr(self, "_meta_turn_id", None) or "")
        if shown:
            meta["reasoning"] = shown[-8:]
        if self.notebook is not None:
            refs = [ref for group in _S_REF.findall(content or "") for ref in _SPLIT.split(group)]
            if refs:
                try:
                    snapshot = self.notebook.citation_snapshot(conversation_id, refs)
                except Exception:
                    snapshot = {}
                if snapshot:
                    meta["citations"] = snapshot
        if shorter:
            count = sum(not character.isspace() for character in content)
            if count > SHORT_ANSWER_TARGET:
                meta["answer_length"] = {
                    "non_whitespace_characters": count,
                    "reason": reply.length_exception or "unspecified",
                }
        if not meta:
            return {}
        try:
            import inspect

            if "meta" not in inspect.signature(self.repository.append_message).parameters:
                return {}
        except (TypeError, ValueError):
            return {}
        return {"meta": meta}

    def _fail(self, turn_id: str, code: str) -> TurnOutcome:
        turn = self.repository.fail_turn(turn_id, error_code=code)
        from ..services.agent_failure_presentation import failure_presentation

        failure = failure_presentation(turn.id, code)
        self.repository.append_event(
            turn.conversation_id,
            ConversationEventType.TURN_FAILED,
            failure.model_dump(mode="json"),
        )
        return TurnOutcome(
            turn_id=turn.id,
            status=turn.status,
            proposed_call_count=turn.proposed_call_count,
            error_code=code,
        )

    def _model_messages(
        self, turn: Any, visible: frozenset[str] | None = None
    ) -> list[dict[str, Any]]:
        """Request messages laid out for DeepSeek's prefix cache (dsh: append-only history).

        DeepSeek reuses a cached prefix only up to the first differing byte, so the request is
        built so that every request of a conversation is an append-extension of the previous one:

        - head: instructions and the *stable* notebook context (source list, orientation
          excerpts, user settings), identical for every turn while sources/settings are unchanged;
        - history, with each turn's *frozen* context (retrieved excerpts, bound task, guided
          state) right before that turn's user message: computed once when the turn first
          reaches the model, stored on the turn, replayed byte-for-byte afterwards;
        - runtime notes anchored where they were raised (stored on the turn too) instead of
          being re-appended after the newest message at every step.
        """
        if visible is None:
            visible = frozenset()
        db_messages = self._db_messages(turn.conversation_id)
        prefix: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are MO's research notebook assistant. Reply in the user's language "
                    "(default Chinese). Users never see task ids: refer to research tasks by "
                    "their title/topic, and resolve a task the user describes by name with "
                    "task_manage.find_tasks instead of asking for an id. If find_tasks returns "
                    "more than one plausible candidate and the user's words do not single one "
                    "out, stop and ask the user to pick from the candidate card — do not guess. "
                    "Keep that reply to two or three sentences (the card already lists every "
                    "candidate) and say how they differ in plain Chinese; never show internal "
                    "status codes such as REPORT_DRAFT, tool error codes such as "
                    "GENERATION_NEEDS_REVIEW / TASK_STATE_CONFLICT, ids, or English error "
                    "messages: explain any failure in plain Chinese together with what the "
                    "user can do next. "
                    "If a report rewrite/regeneration comes back blocked by "
                    "the evidence check or the report budget, first tell the user in one or two "
                    "short Chinese sentences why and that the report is unchanged; never "
                    "re-propose the identical request. Either propose a narrowed request (only "
                    "claims the existing evidence supports, saying what differs) or a paper "
                    "scout for evidence first, or ask the user which next step they want. "
                    "For approval-gated "
                    "actions call the tool directly: the approval card is the confirmation."
                ),
            }
        ]
        # Empty-notebook note is a per-turn block (not system head) so adding the first
        # source does not rewrite the cached prefix (dsh: system → tools → messages).
        turns = self._conversation_turns(turn)
        current = self._turn_model_state(turn, db_messages, turns)
        if self.notebook is not None:
            stable = current.pop("_stable", None)
            if stable:
                prefix.append({"role": "system", "content": stable})
            try:
                settings_prompt = getattr(self.notebook, "stable_settings_prompt", None)
                if settings_prompt is None:
                    settings_prompt = self.notebook.settings_prompt
                guidance = settings_prompt(turn.conversation_id)
            except Exception:
                guidance = None
            if guidance:
                prefix.append({"role": "system", "content": guidance})
        blocks_before: dict[str, list[str]] = {}
        notes_at: dict[int, list[str]] = {}
        for item in turns:
            state = current if item.id == turn.id else dict((item.continuation or {}).get("model_context") or {})
            if state.get("blocks"):
                blocks_before[item.user_message_id] = list(state["blocks"])
            for anchor, text in state.get("notes") or []:
                notes_at.setdefault(int(anchor), []).append(text)
        if current.get("research_draft"):
            from ..memory.research import research_memory_context

            blocks = blocks_before.setdefault(turn.user_message_id, [])
            blocks.append(current["research_context"])
            query = next((m.content for m in db_messages if m.id == turn.user_message_id), "")
            try:
                if memory := research_memory_context(turn.conversation_id, query):
                    blocks.append(memory["text"])
                    if current.get("research_memory") != memory["items"]:
                        current["research_memory"] = memory["items"]
                        self.repository.update_turn_continuation(turn.id, {"model_context": current})
            except Exception:
                logging.getLogger(__name__).debug("research memory context skipped", exc_info=True)
        reasoning: dict[str, dict[str, str]] = {
            item.id: dict(
                ((self.repository.get_turn(turn.id).continuation if item.id == turn.id and hasattr(self.repository, "get_turn")
                  else item.continuation) or {}).get("reasoning") or {}
            )
            for item in turns
        }
        messages: list[dict[str, Any]] = []
        start, note = self._history_projection(db_messages, turn)
        if start:
            messages.append({"role": "system", "content": note})
            for anchor in [a for a in notes_at if a < start]:
                notes_at.pop(anchor)
        for index, message in enumerate(db_messages):
            if index < start:
                continue
            for text in notes_at.pop(index, []):
                messages.append({"role": "system", "content": text})
            for text in blocks_before.get(message.id, []):
                messages.append({"role": "system", "content": text})
            messages.extend(self._normalize_message(
                message, reasoning,
                hide_learning_replay=bool(current.get("research_draft") and getattr(message, "turn_id", None) != turn.id),
            ))
        for anchor in sorted(notes_at):
            messages.extend({"role": "system", "content": text} for text in notes_at[anchor])
        return [*prefix, *messages]

    def _history_projection(self, db_messages: list[Any], turn: Any) -> tuple[int, str]:
        """(first visible stored message, model-only note standing in for the rest).

        Legacy: deterministic char-budget window + projection note. The agent kernel overrides
        this with append-only summary compaction (kernel/adapter.py)."""
        start = history_window_start(db_messages, turn.user_message_id)
        return start, (history_projection_note(db_messages[:start]) if start else "")

    def _db_messages(self, conversation_id: str) -> list[Any]:
        """Every stored message, oldest first (P1-3: never only the oldest 200)."""
        out: list[Any] = []
        cursor: str | None = None
        for _ in range(10_000):
            page, cursor = self.repository.page_messages(conversation_id, limit=500, cursor=cursor)
            out.extend(page)
            if not cursor:
                break
        return out

    def _conversation_turns(self, turn: Any) -> list[Any]:
        lister = getattr(self.repository, "list_conversation_turns", None)
        try:
            turns = list(lister(turn.conversation_id)) if callable(lister) else []
        except Exception:
            turns = []
        if not any(item.id == turn.id for item in turns):
            turns.append(turn)
        return turns

    async def _paper_tree_focus(self, turn: Any) -> None:
        """MO_PAPER_TREE=1: one fast call picks paper sections (PageIndex-style) before recall.

        Only on a turn's first request (the retrieved block is frozen afterwards), only when the
        notebook has paper sources with a section tree. Failures fall back to plain hybrid recall.
        """
        from ..services import notebook_paper as npp

        self._paper_focus: dict[str, list[list[str]]] = getattr(self, "_paper_focus", {})
        if not npp.tree_enabled() or self.notebook is None or turn.id in self._paper_focus:
            return
        try:
            stored = (self.repository.get_turn(turn.id).continuation or {}).get("model_context") if hasattr(self.repository, "get_turn") else None
            if stored:
                return
            papers = [
                (row.ordinal, row.title, (row.meta or {}).get("tree") or [])
                for row in self.notebook._source_rows(turn.conversation_id)
                if row.kind == "paper" and row.enabled and (row.meta or {}).get("tree")
            ]
            if not papers:
                return
            question = next((m.content or "" for m in self._db_messages(turn.conversation_id) if m.id == turn.user_message_id), "")
            valid = {f"{o}:{n['id']}": (o, n) for o, _t, tree in papers for n in tree}
            from ..adapters.model_gateway.gateway import get_model_gateway

            started = time.monotonic()
            raw = await get_model_gateway().complete_recipe(
                "notebook.papertree", npp.tree_messages(npp.tree_outline(papers), question)
            )
            picks = npp.parse_tree_pick(raw if isinstance(raw, str) else getattr(raw, "text", ""), set(valid))
            focus = npp.focus_groups(picks, valid)
            self._paper_focus[turn.id] = focus
            logging.getLogger(__name__).info("PAPER_TREE_PICK turn=%s nodes=%s refs=%d ms=%d", turn.id, picks, sum(map(len, focus)), int((time.monotonic() - started) * 1000))
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).info("PAPER_TREE_FAILED turn=%s error=%s", turn.id, type(exc).__name__)

    def _turn_model_state(self, turn: Any, db_messages: list[Any], turns: list[Any]) -> dict[str, Any]:
        """The current turn's frozen context blocks + anchored notes (created on first use)."""
        cached = self._frozen.get(turn.id)
        if cached is None:
            stored = dict((self.repository.get_turn(turn.id).continuation or {}).get("model_context") or {}) \
                if hasattr(self.repository, "get_turn") else {}
            cached = stored or None
        stable = None
        if self.notebook is not None:
            query = next(
                (m.content or "" for m in db_messages if m.id == turn.user_message_id),
                next((m.content or "" for m in reversed(db_messages) if m.role is MessageRole.USER), ""),
            )
            shown: set[str] = set()
            for item in turns:
                if item.id != turn.id:
                    shown.update(((item.continuation or {}).get("model_context") or {}).get("refs") or [])
            try:
                stable, retrieved, refs = self.notebook.build_context_parts(
                    turn.conversation_id, query, already_shown=shown,
                    focus=getattr(self, "_paper_focus", {}).get(turn.id),
                )
            except Exception:
                stable, retrieved, refs = None, None, []
        changed = False
        if cached is None:
            blocks: list[str] = []
            research: dict[str, Any] = {}
            response_length = "default"
            experiment_reasoning = False
            bound = self._bound_task_id(turn)
            if bound:
                blocks.append(
                    f"This turn is bound to research task_id={bound}. "
                    "Prefer this task_id for all tool calls unless the user explicitly names another."
                )
            if self.notebook is not None:
                has_sources = self._has_notebook_sources(turn.conversation_id)
                if not has_sources:
                    blocks.append("This notebook has no sources yet (nothing to search or cite).")
                experiment_reasoning = experiment_needs_reasoning(
                    query, has_sources=has_sources,
                    source_context="\n".join(part for part in (stable, retrieved) if part),
                )
                if retrieved:
                    blocks.append(retrieved)
                proposal_state = self._proposal_state(turn.conversation_id)
                if proposal_state:
                    research = self._research_context(turn.conversation_id, query)
                if proposal_state and not research:
                    blocks.append("开题项目状态（代码维护；以此为准）：\n" + proposal_state)
                if self._guided_on(turn.conversation_id):
                    try:
                        from ..services.notebook_guided import GuidedService

                        state = GuidedService(self.notebook.session).compact_state(turn.conversation_id)
                    except Exception:
                        state = None
                    if state:
                        blocks.append("引导学习状态（只含摘要）：\n" + state)
                from ..services.notebook_lens import parse_lens_snapshot, render_lens_instruction

                get_settings = getattr(self.notebook, "get_settings", None)
                settings = get_settings(turn.conversation_id) if callable(get_settings) else None
                response_length = getattr(settings, "response_length", "default")
                get_actions = getattr(self.notebook, "completed_experiment_actions", None)
                actions = get_actions(turn.conversation_id) if callable(get_actions) else []
                guidance = experiment_answer_tail(shorter=response_length == "shorter", completed_actions=actions)
                if response_length == "longer":
                    guidance += " " + LONG_ANSWER_GUIDANCE
                if proposal_state and not research:
                    guidance += " " + PROPOSAL_EXPERIMENT_GUIDANCE
                blocks.append(guidance)
                if not proposal_state:
                    blocks.append(
                        render_lens_instruction(
                            parse_lens_snapshot((turn.continuation or {}).get("preference_snapshot"))
                        )
                    )
            cached = {"v": 1, "blocks": blocks, "refs": list(refs) if self.notebook is not None else [], "notes": [],
                      "response_length": response_length, "experiment_reasoning": experiment_reasoning, **research}
            changed = True
        # Anchor new runtime notes where they are raised: after the messages that exist now.
        anchored = [text for _anchor, text in cached.get("notes") or []]
        pending = [note for note in self._runtime_notes if note not in anchored]
        if self._budget_note:
            last_budget = next((t for t in reversed(anchored) if t.startswith("本轮")), None)
            if last_budget != self._budget_note:
                pending.append(self._budget_note)
        if pending:
            cached = {**cached, "notes": [*(cached.get("notes") or []), *[[len(db_messages), text] for text in pending]]}
            changed = True
        if self.notebook is not None:
            # Pin the source block at the conversation head to what the first turn saw; later source
            # changes (user adds a source, 开题 discovery imports papers) become an anchored note at the
            # tail instead of rewriting the head, so the whole history prefix stays cacheable.
            head = seen = None
            for item in turns:
                st = cached if item.id == turn.id else ((item.continuation or {}).get("model_context") or {})
                if head is None and "stable_head" in st:
                    head = seen = st["stable_head"]
                if "stable_seen" in st:
                    seen = st["stable_seen"]
            now = stable or ""
            if head is None:
                cached = {**cached, "stable_head": now, "stable_seen": now}
                head = now
                changed = True
            elif now != seen:
                text = ("笔记本来源已更新（以下为当前完整来源说明，取代此前的来源列表）：\n" + now) if now \
                    else "笔记本当前没有启用的来源（此前列出的来源已移除或停用，不要再引用）。"
                cached = {**cached, "stable_seen": now,
                          "notes": [*(cached.get("notes") or []), [len(db_messages), text]]}
                changed = True
            stable = head or None
        self._frozen[turn.id] = cached
        if changed:
            updater = getattr(self.repository, "update_turn_continuation", None)
            if callable(updater):
                try:
                    updater(turn.id, {"model_context": cached})
                except Exception:
                    logging.getLogger(__name__).warning("TURN_CONTEXT_PERSIST_FAILED turn=%s", turn.id)
        return {**cached, "_stable": stable}

    def _thinking_choice(self, conversation_id: str) -> str:
        """User-selected reasoning effort (dsh reasoningEffort), sticky per conversation."""
        if self.notebook is None:
            return "auto"
        try:
            return str(getattr(self.notebook.get_settings(conversation_id), "thinking", "auto") or "auto")
        except Exception:
            return "auto"

    def _guided_on(self, conversation_id: str) -> bool:
        if self.notebook is None:
            return False
        try:
            return bool(self.notebook.get_settings(conversation_id).guided)
        except Exception:
            return False

    def _wire_definitions(self, skill: Any, visible: frozenset[str], switched_skill: bool) -> list[Any]:
        """Tool schemas sent to the model for one step (the agent kernel freezes these)."""
        allowed_definitions = sorted(
            (t for t in self.registry.all() if t.qualified_name in visible),
            key=lambda t: t.name,
        )
        if not switched_skill and skill.id not in _FORCED_ONLY_SKILLS:
            # Keep switch_skill last and always present so the tools array does not
            # grow/shrink after a handoff within the same turn.
            allowed_definitions = [
                *allowed_definitions,
                _switch_skill_definition(skill, list(self.skills.all())),
            ]
        return allowed_definitions

    def _visible_tools(self, turn: Any, skill: Any) -> frozenset[str]:
        # dsh #935 / #9190: cached prefix is system → tools → messages. Adding or removing
        # a tool mid-session re-prices the entire retained history. Keep the skill's full
        # tool set on the wire; dispatch refuses source_read.* with TOOL_NOT_AVAILABLE when
        # the notebook has nothing to search (or no full-text papers for ask_papers).
        return frozenset(skill.allowed_tools)

    def _has_fulltext_papers(self, conversation_id: str) -> bool:
        if self.notebook is None:
            return False
        try:
            return any(
                row.kind == "paper" and row.enabled and row.status == "ready" and not (row.meta or {}).get("abstract_only")
                for row in self.notebook._source_rows(conversation_id)
            )
        except Exception:
            return False

    def _tool_owners(self, definition: Any) -> tuple[str, ...]:
        return tuple(
            item.id
            for item in self.skills.all()
            if item.id not in _FORCED_ONLY_SKILLS and definition.qualified_name in item.allowed_tools
        )

    def _policy_context(
        self, turn: Any, proposed: Any, definition: Any, guard: TurnToolGuard
    ) -> PolicyContext:
        return PolicyContext(
            proposed_call_count=turn.proposed_call_count,
            productive_call_count=guard.productive,
            task_id=proposed.arguments.get("task_id"),
            tool_owner_skills=self._tool_owners(definition),
        )

    def _skip_rest_of_batch(
        self, turn: Any, skill: Any, rest: list[Any],
        reason: str = "the batch paused for user approval of an earlier call",
    ) -> None:
        """Calls after an approval pause in the same batch get a synthetic NOT_EXECUTED result
        (dsh: unstarted calls get an error result on interrupt), so the model knows they did not
        run and the replayed history stays complete."""
        for proposed in rest:
            skipped = self.repository.record_tool_call(
                turn_id=turn.id,
                skill_id=skill.id,
                skill_version=skill.version,
                tool_name=proposed.name,
                tool_version="1",
                arguments=proposed.arguments,
                idempotency_key=proposed.id or uuid.uuid4().hex,
            )
            self._reject(turn, skipped, AgentToolError(
                code="NOT_EXECUTED",
                message=f"Not executed: {reason}",
                resolution="If it is still needed after the approval, propose it again",
                retryable=True,
            ))

    def _reject(
        self, turn: Any, call: Any, error: AgentToolError, *, force_answer: bool = False
    ) -> None:
        """Every refused call gets a TOOL result the model can read (never only an audit row).

        A refusal that only lands in the audit log is invisible to the model: it repeats the
        call until the turn's budget is gone. ``force_answer`` turns tools off for the next
        step so the model has to explain instead of retrying.
        """
        if error.user_message is None and error.code in _USER_COPY:
            user_message, user_next = _USER_COPY[error.code]
            error = error.model_copy(update={"user_message": user_message, "user_next": user_next})
        self.repository.complete_tool_call(call.id, error=error)
        self.repository.append_message(
            turn.conversation_id,
            role=MessageRole.TOOL,
            # The model reads message/resolution; the Chinese user copy stays out of its context.
            content=json.dumps(
                error.model_dump(mode="json", exclude={"user_message", "user_next"}),
                ensure_ascii=False,
            ),
            turn_id=turn.id,
            tool_call_id=call.id,
        )
        if force_answer:
            self._runtime_notes.append(error.resolution)
            self._force_answer = True

    def _resume_allowed_tools(self, call: Any) -> frozenset[str]:
        """The call's skill, plus the turn's skill if the runtime switched it for this call."""
        allowed = set(self.skills.get(call.skill_id, call.skill_version).allowed_tools)
        try:
            turn = self.repository.get_turn(call.turn_id)
            if turn.skill_id and turn.skill_version:
                allowed |= set(self.skills.get(turn.skill_id, turn.skill_version).allowed_tools)
        except Exception:
            pass
        return frozenset(allowed)

    def _switch_skill_for(
        self, turn_id: str, skill: Any, definition: Any, already_switched: bool
    ) -> Any | None:
        """One switch per turn to the skill that owns a tool the model proposed."""
        if already_switched or skill.id in _FORCED_ONLY_SKILLS:
            return None
        home = _TOOL_HOME_SKILL.get(definition.name)
        candidates = [s for s in self.skills.all() if s.id not in _FORCED_ONLY_SKILLS]
        target = next(
            (s for s in candidates if s.id == home and definition.qualified_name in s.allowed_tools),
            None,
        ) or next((s for s in candidates if definition.qualified_name in s.allowed_tools), None)
        if target is None or target.id == skill.id:
            return None
        self.repository.set_turn_skill(turn_id, skill_id=target.id, skill_version=target.version)
        return target

    def _routed_skill(self, turn: Any, messages: list[dict[str, Any]]) -> tuple[str, str] | None:
        """Deterministic routes before the LLM router (see rewrite_intent_skill)."""
        text = next(
            (
                str(m.get("content") or "")
                for m in reversed(messages)
                if m.get("role") == "user" and isinstance(m.get("content"), str)
            ),
            "",
        )
        known = {skill.id: skill.version for skill in self.skills.all()}
        if is_pick_continuation(text):
            try:
                previous = self.repository.previous_turn(turn.conversation_id, turn.id)
            except Exception:
                previous = None
            if (
                previous is not None
                and previous.skill_id
                and previous.skill_id not in _FORCED_ONLY_SKILLS
                and previous.skill_id in known
            ):
                # The user just picked a task for the previous request: keep its skill.
                return previous.skill_id, previous.skill_version or known[previous.skill_id]
        target = rewrite_intent_skill(text)
        if target is not None and target in known:
            return target, known[target]
        return None

    def _forced_skill(self, turn: Any) -> tuple[str, str] | None:
        """Guided mode bypasses skill routing: every chat turn goes to the guided tutor."""
        state = self._proposal_state(turn.conversation_id)
        if state is not None:
            return ("research-discussion" if state.startswith("研究讨论") else "proposal-mentor", "1")
        return ("guided-tutor", "1") if self._guided_on(turn.conversation_id) else None

    def _proposal_state(self, conversation_id: str) -> str | None:
        """Compact 开题 state when this notebook is a proposal project, else None."""
        if self.notebook is None:
            return None
        try:
            from ..services.proposal_service import ProposalService

            service = ProposalService(self.notebook.session)
            row = service.get(conversation_id)
            return service.compact_state(row) if row is not None else None
        except Exception:
            return None

    def _research_context(self, cid: str, query: str) -> dict:
        from ..services.proposal_service import ProposalService
        from ..services.research_experiments import ResearchExperiments
        from ..repro.research_examples.guides import related_guides, teaching_context

        session = getattr(self.notebook, "session", None)
        if session is None:
            return {}
        proposals = ProposalService(session)
        row = proposals.get(cid)
        if row is None or row.state.get("mode") != "discussion":
            return {}
        draft = proposals.research_draft(row)
        proposal_state = proposals.compact_state(row)
        discussion_runs = result_discussion_runs(query)
        plan_only = plan_discussion_only(query)
        preferred_runs = discussion_runs if discussion_runs is not None else set(re.findall(r"\b[a-f0-9]{12}\b", query))
        results = (ResearchExperiments(session).result_context(cid, preferred_runs)
                   if not plan_only and (preferred_runs or discussion_runs is None) else [])
        suggested_guides = related_guides(query)
        supplied_guides = set(suggested_guides)
        guide = (
            "这是自由研究讨论。按用户希望理解、判断或推进的意图自然回答。直接解释时用当前研究举例；"
            "只问一个真正阻碍下一步的条件，允许跳过学习。以这轮研究摘要和实测证据为准。"
            "理解概念、读图、讨论结果和口头探索下一步时，先解答；需要时问一个可跳过的观察或判断问题。"
            "这些请求本身不表示同意修改摘要或创建实验卡。"
            "用户不熟悉技术参数时先解释比较目的、指标含义和一个关键取舍；用户委托后代拟运行参数并说明依据，不逐项索要种子或重复次数。"
            "实验前可邀请一句预测，结果后请用户尝试一句有范围的结论，都允许跳过。讲过不等于学会，不把预测写成实测。"
            "项目的研究简报会从已保存的问题、方案与运行记录整理，人工编辑会保留；提醒用户可在研究简报查看、修改和导出阶段性成果。"
            "入门、试跑和调参用 exploration，用户明确要求留出评估才用 evaluation。"
            "提案、代码准备、获批和开始实验是不同状态。内置实验使用原实验卡审批和开始。"
            "真实仓库可调用 repro.prepare 准备复现；用户在工作台批准计划后，可明确要求 repro.start 开始，仍需开始审批。"
            "基于结果讨论时指出对应运行的设定、观测、波动和限制。用给出的 research-run:… 值作为 claim evidence_ids，"
            "正文用实测卡指向证据。具体轮次值只能引用 samples 中实际存在的 x 和对应观测，不要插值或估算成实测。没有已验证结果时不能报实验数值。"
            "比较两次运行前检查各自的 protocol_hash。不同协议只解释条件差异和各自的观测；不要计算跨运行差值、提升或排序。"
            "入门问题默认用两三个短段，先回答，再举一个小例子；用户要求细讲时再展开。"
            "只用下列 research-guide:… 引用相应内置方法的定义，裸 ID 放入 claim evidence_ids，正文不要复述 ID。"
            "指南不能作为运行或效果的证据。区分背景知识、假设和实测，保留资料引用 [S#.#]。"
        )
        if discussion_runs is not None:
            results = [row for row in results if row["run_id"] in discussion_runs]
            selected_x = result_discussion_point(query) if len(discussion_runs) == 1 else None
            for row in results:
                result = row["result"]
                if result is None:
                    continue
                result = row["result"] = result.copy()
                samples = result.pop("samples", [])
                if selected_x is not None:
                    point = next((sample for sample in samples if sample["x"] == selected_x), None)
                    if point is not None:
                        result["selected_point"] = {
                            "x": selected_x,
                            "readings": [{"method": method["label"], "value": point["values"][method["id"]]}
                                         for method in result["methods"]],
                        }
                supplied_guides.update(related_guides(str(result.get("metric_label") or "")))
            guide += (
                "\n本轮只讨论选中的已有结果。先回应用户的观察，说明哪一点受证据支持、哪一点仍待判断；"
                "用户跳过观察时，直接带着读一处汇总指标或区间。具体图点以界面已经展示的读数为准；"
                "只有 selected_point 能支持对选中图点的解释。请解释它的含义，不复述图点数值，不推断未提供的走势。"
                "仅提供汇总时，介绍如何自己用图上的滑块核对观察，勿声称你已看到分段形状或逐轮读数。"
                "列出比较方法时只用该次实测中 methods 指定的两种方法。"
                "只改变了两种方法时，不把结果归因于某一个未单独改变的参数；例如没有改变重采样次数，就不能说是次数导致覆盖不足。"
                "若缺少某次选中运行的核对结果，就说明缺口，只解释手头证据，不用其他运行代替。"
                "最后可留一个用当前图表或结果卡就能回答的观察问题。不要创建提案、写入记忆或请求任何执行。"
            )
        else:
            supplied_guides.update(related_guides(draft["fields"]["question"]["value"]))
            guide += (
                "设计实验时，先说清要比较什么、为什么用这个指标，以及用户之后可以看哪处结果。还没选定比较目标时，"
                "优先问用户怎样判断结果（例如哪个指标优先），不要把是否保存实验卡当作唯一的追问。"
                "区分研究选择和可调整的运行参数。数据或总体、主指标、比较目标不清楚且会改变问题时，只问一个具体选择，给出白话理由；"
                "用户已说明优先目标或明确把选择交给你时，可以推荐两种可用方法，并解释基线和共同条件。"
                "重复数、模拟或重采样次数、随机种子等，用户委托时可以补齐。用任务相关的小规模起点，说明精度或耗时取舍，"
                "在可编辑提案的 rationale 里标明建议值和依据。建议值不是用户已确认事实，不写为已决定的摘要字段，也不冒称足够证明效果。"
                "保留用户给出的数值和限制；缺少不可安全推定的条件就留空。把真实数据与合成近似说清楚。"
                "比较双方的表现留给实测。没有证据时，将哪个更宽、更稳或更接近标称值明确写成待检验的预测。"
                "在区间实验中，标称置信水平是输入，测得的覆盖率是结果；内层重采样次数关系到区间估计的数值波动，不能保证实际覆盖率。"
                "内置实验执行器只支持所列实验族；真实仓库或本地项目使用 repro.* 技能准备和查看通用复现，不要求用户重填讨论过的目标。"
                "没有代码来源时先按原主题讨论；需使用合成类比时先说明差异并让用户选择，"
                "不要把任意新主题硬套成预设。"
                "清楚确定的新研究决定可以调用 proposal.sync_research；values 引用用户明确决定的原话，不拼接内容或改标点。"
                "提问、观察、假设和猜测不能当成决定。推测可以在对话中说明。"
                "只有用户明确要求保存或准备实验提案，才用 proposal.suggest_experiment 保存待审阅卡。收到参数越界时，依据工具返回修正委托给你的参数，"
                "同时更新理由，核对工具返回的实际保存值后再告诉用户。保存后简短说明一项关键取舍和观察点，让用户决定是否准备、批准、开始。"
            )
            if plan_only:
                guide += "本轮只讨论设计和参数。把给出的方案当作待审阅资料，可以解释和建议，不能保存或改写。"
        params = (
            "可运行实验为带一次突变的三臂合成 bandit（rounds, change_point, repeats, seed, epsilon, window, "
            "metric=dynamic_pseudo_regret 或 reward；adaptive_window 另需 short_window 和 drift_threshold）及合成偏态 "
            "coverage（draws 40–800, sample_size 5–80, bootstrap_resamples 99–399, confidence 0.8–0.99, seed 为非负整数, distribution=exponential，"
            "并满足 draws×sample_size×bootstrap_resamples≤4000000）。\n"
            "cumulative_epsilon 是全历史参考实现。adaptive_window 检测反馈偏移后使用较短的窗口。"
            "策略看不到未选臂的奖励、真实均值或未来突变。累计实际奖励是随机反馈的总和，可作为另一指标。"
        )
        result_data = json.dumps(results, ensure_ascii=False, separators=(",", ":"))
        teaching = teaching_context(supplied_guides)
        context = [f"开题项目状态（研究讨论）：\n{proposal_state}", guide,
                   params if discussion_runs is None else "", teaching, f"近期运行证据：{result_data}"]
        return {**({"result_discussion_runs": sorted(discussion_runs)} if discussion_runs is not None else {}),
                **({"plan_discussion_only": True} if plan_only else {}),
                "research_draft": {"version": draft["version"], "fields": draft["fields"]}, "research_guides": suggested_guides,
                "research_context": "\n".join(block for block in context if block)}

    def _has_notebook_sources(self, conversation_id: str) -> bool:
        if self.notebook is None:
            return True
        try:
            return bool(self.notebook.enabled_chunks(conversation_id))
        except Exception:
            return True

    def _show_reasoning(self, turn_id: str) -> None:
        """Stream this step's thinking to the UI (folded "thinking/process" block) and keep it
        for the final message's meta. Display only: never part of the model history."""
        text = (getattr(self.model, "last_reasoning", None) or "").strip()
        try:
            setattr(self.model, "last_reasoning", None)
        except Exception:  # noqa: BLE001 - read-only wrapper
            pass
        if not isinstance(text, str) or not text:
            return
        text = text[:_REASONING_SHOW_CHARS]
        log = self.__dict__.setdefault("_shown_reasoning", {})
        log.setdefault(turn_id, []).append(text)
        try:
            turn = self.repository.get_turn(turn_id)
            self.repository.append_event(
                turn.conversation_id, ConversationEventType.MODEL_STATUS,
                {"kind": "reasoning", "turn_id": turn_id, "text": text},
            )
        except Exception:  # noqa: BLE001 - display only
            return

    def _keep_reasoning(self, turn_id: str, reply: AgentModelTurn) -> None:
        """Store a thinking step's reasoning under its first provider call id (DeepSeek
        thinking mode wants it back on that assistant message; dsh replays reasoning items in
        its wire history). Capped; bookkeeping only, never shown."""
        text = (reply.reasoning_content or "").strip()
        first = next((c.id for c in reply.tool_calls if c.id), None)
        updater = getattr(self.repository, "update_turn_continuation", None)
        if not text or not first or updater is None:
            return
        try:
            stored = dict((self.repository.get_turn(turn_id).continuation or {}).get("reasoning") or {})
            stored[first] = text[:_REASONING_KEEP_CHARS]
            updater(turn_id, {"reasoning": stored})
        except Exception:  # noqa: BLE001 - replay without reasoning still works
            return

    def _messages(self, conversation_id: str) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        reasoning: dict[str, dict[str, str]] = {}
        for message in self._db_messages(conversation_id):
            normalized.extend(self._normalize_message(message, reasoning))
        return normalized

    def _turn_reasoning(self, turn_id: str | None, cache: dict[str, dict[str, str]]) -> dict[str, str]:
        if not turn_id:
            return {}
        if turn_id not in cache:
            try:
                cache[turn_id] = dict((self.repository.get_turn(turn_id).continuation or {}).get("reasoning") or {})
            except Exception:  # noqa: BLE001
                cache[turn_id] = {}
        return cache[turn_id]

    def _normalize_message(self, message: Any, reasoning: dict[str, dict[str, str]] | None = None, *,
                           hide_learning_replay: bool = False) -> list[dict[str, Any]]:
        """One stored message as provider messages (a tool result is replayed with its call)."""
        normalized: list[dict[str, Any]] = []
        provider_call_id: str | None = None
        if message.role is MessageRole.TOOL and message.tool_call_id:
            call = self.repository.get_tool_call(message.tool_call_id)
            if hide_learning_replay and call.tool_name == "proposal.record_learning":
                return []
            provider_call_id = call.idempotency_key
            thought = (
                self._turn_reasoning(getattr(message, "turn_id", None), reasoning).get(provider_call_id or "")
                if reasoning is not None
                else None
            )
            normalized.append(
                {
                    "role": "assistant",
                    "content": None,
                    **({"reasoning_content": thought} if thought else {}),
                    "tool_calls": [
                        {
                            "id": provider_call_id,
                            "type": "function",
                            "function": {
                                "name": call.tool_name,
                                "arguments": json.dumps(call.arguments, ensure_ascii=False),
                            },
                        }
                    ],
                }
            )
        normalized.append(
            {
                "role": message.role.value,
                "content": message.content,
                **(
                    {"tool_call_id": provider_call_id or message.tool_call_id}
                    if message.tool_call_id
                    else {}
                ),
            }
        )
        return normalized


class _ClaimGateError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
