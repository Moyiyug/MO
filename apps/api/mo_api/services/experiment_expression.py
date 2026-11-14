"""Shared instructions for evidence-based experiment explanations."""

from __future__ import annotations

import json
import re
from typing import Literal


LengthException = Literal["user_requested_detail", "citations", "formulas", "necessary_conditions", "code"]
SHORT_ANSWER_TARGET = 400
SHORT_ANSWER_GUIDANCE = (
    f"简短模式以 150–{SHORT_ANSWER_TARGET} 个可见字符为默认目标。"
    "用户明确要展开时按要求回答，保留必要引用、公式、条件和代码。"
)
LONG_ANSWER_GUIDANCE = "详细模式：展开必要的解释和步骤，按当前问题组织。用户明确要求简短时按其要求回答。"
PROPOSAL_EXPERIMENT_GUIDANCE = (
    "用户请求最小实验时，遵循当前开题阶段，优先给一个方案。仅当存在实质取舍时补一个备选。"
    "用户明确请求实验设计且当前阶段允许 proposal.draft_contract 时，设置 experiment_design_required=true，"
    "通过 experiment_design 提交已知条件，未知项保留待确认。"
)

_RESULT_DISCUSSION_MARKER = "本轮只讨论已有结果。"
_PLAN_DISCUSSION_MARKER = "本轮先讨论方案，不修改提案。"
_RESULT_DISCUSSION_RUNS = re.compile(r"运行 ID[:：]\s*([a-f0-9]{12}(?:、[a-f0-9]{12})?)")
_RESULT_DISCUSSION_POINT = re.compile(r"数据点 x[:：]\s*([0-9]{1,8})")


def result_discussion_runs(message: str) -> set[str] | None:
    """No marker means ordinary chat. A marked turn can name up to two existing runs."""
    lines = message.strip().splitlines()
    if not lines or lines[0] != _RESULT_DISCUSSION_MARKER:
        return None
    matches = _RESULT_DISCUSSION_RUNS.fullmatch(lines[1].strip()) if len(lines) > 1 else None
    return set(matches[1].split("、")) if matches else set()


def plan_discussion_only(message: str) -> bool:
    return message.strip().split("\n", 1)[0].strip() == _PLAN_DISCUSSION_MARKER


def research_discussion_read_only(message: str) -> bool:
    return plan_discussion_only(message) or result_discussion_runs(message) is not None


def result_discussion_point(message: str) -> int | None:
    lines = message.strip().splitlines()
    matches = _RESULT_DISCUSSION_POINT.fullmatch(lines[2].strip()) if len(lines) >= 3 else None
    return int(matches[1]) if matches else None

_SOURCE_LOOKUP = re.compile(
    r"哪个文件|文件路径|源代码(?:位置|在哪)|哪里(?:实现|定义)|列出[^。？！\n]{0,24}(?:定义|出处)|"
    r"\b(?:file path|(?:what|which) (?:file|function|line)|where (?:in the code|"
    r"(?:does|do) (?:the )?(?:repo(?:sitory)?|code|script|function)))\b", re.I,
)
_APPLIED_QUESTION = re.compile(
    r"这(?:个|次|批|组|条|份|里|两)|本(?:次|轮|题)|上面|记录|来源|实测|已知|根据|按(?:实际|给定|表中)|"
    r"\b(?:this|these|given|observed|measured|according to|based on|from my|"
    r"between (?:the|these|both|methods?|variants?))\b|(?<![A-Za-z0-9@])\d", re.I,
)
_CALCULATION = re.compile(
    r"计算(?!图|机|工具|模块|框架|资源)|算(?:出|一下|一算)|代入|推导|求(?:出|得)|"
    r"按(?:实际|已知|给定|记录|表中)[^。？！\n]{0,16}算|"
    r"\b(?:calculate|compute|derive|solve|work out)\b", re.I,
)
_DIRECT_CALCULATION = re.compile(
    r"^\s*(?:请|帮我|please\s+)?(?:计算|算(?:出|一下|一算)|代入|推导|求(?:出|得)|"
    r"(?:calculate|compute|derive|solve|work out)\b)", re.I,
)
_SKIP_CALCULATION = re.compile(r"(?:不用|无需|不必|不要)(?:再)?(?:计算|算|推导)|\b(?:don't|do not|no need to) (?:calculate|compute|derive|solve)\b", re.I)
_MEASUREMENT = re.compile(
    r"分子|分母|比率|比值|比例|精确率|查准率|召回率|查全率|准确率|命中率|耗时|总时间|时间(?:下限|上限|开销)|延迟|计时|吞吐量|成本|建索引|"
    r"\b(?:precision|recall|accuracy|fraction|rates?|ratio|latency|timing|runtime|run time|"
    r"query time|build cost|costs?|throughput|speedup)\b", re.I,
)
_COMPARISON = re.compile(
    r"比较|对比|对照|差异|不同|相等|相同|更快|更慢|高于|低于|下限|上限|翻倍|求(?:交集|并集)|"
    r"\b(?:compar(?:e|ison)|difference|equal|same|faster|slower|higher|lower|upper bound|trade[- ]off)\b", re.I,
)
_BREAK_EVEN = re.compile(r"打平|盈亏平衡|\b(?:break[- ]even|pay(?:s)? off)\b", re.I)
_THRESHOLD_QUESTION = re.compile(r"什么时候|何时|多少|至少|\b(?:when|how (?:many|much)|at what point)\b", re.I)
_STATISTICS = re.compile(
    r"置信区间|预测区间|可信区间|重采样|重抽样|自助法|\d+\s*%\s*区间|"
    r"\b(?:confidence interval|prediction interval|credible interval|bootstrap|resampling)\b", re.I,
)
_INTERVAL_REFERENCE = re.compile(r"区间|\binterval\b", re.I)
_STATISTICAL_INTERPRETATION = re.compile(
    r"解释|表示|意味着|反映|预测|覆盖|外推|波动|够不够|是否|能否|"
    r"\b(?:interpret|explain|mean|imply|predict|cover|reflect|estimate|enough|capture)\b", re.I,
)
_STATISTICAL_SCOPE = re.compile(
    r"重训|再训练|测试批次|未来|外推|覆盖率|抽样单位|分布漂移|评估波动|"
    r"\b(?:retrain(?:ing)?|training variability|future|new batch|coverage|sampling unit|distribution shift)\b", re.I,
)
_UPDATE_MODEL = re.compile(
    r"强化学习|老虎机|贪心|被选(?:中)?的?动作|步长|奖励|探索率|"
    r"\b(?:bandits?|greedy|selected (?:arm|action)|step size|rewards?|exploration rate)\b", re.I,
)
_UPDATE_OUTCOME = re.compile(
    r"(?:如何|怎么|会|是否|能否|能不能|不再|继续)[^。？！\n]{0,16}更新|纠正|修正|收敛|冻结|保持不变|"
    r"(?:估计|更新值|新值)[^。？！\n]{0,16}(?:多少|怎么变|是什么)|"
    r"\b(?:updating|(?:keep|still|continues? to) updates?|corrected|converg\w+|stays? frozen|"
    r"remains? unchanged|(?:new|next|updated) (?:estimate|value))\b", re.I,
)
_ESTIMATE_SUBJECT = re.compile(r"估计|高估|低估|动作|\b(?:estimate|estimators?|value|arm|action)\b", re.I)
_CONTROLLED_DESIGN = re.compile(
    r"严格对照|单(?:一)?(?:因素|变量)|控制变量|固定查询|归因|混杂|"
    r"\b(?:controlled experiment|single[- ]factor|control variables|confound\w*|attribut\w*|ablation)\b", re.I,
)
_DESIGN_QUESTION = re.compile(
    r"如何|怎么|能否|能不能|能把|是否|可否|吗|为什么|哪些|设计|比较|支持什么|"
    r"\b(?:how|which|can|does|why|design|compare|valid)\b", re.I,
)
_INTERPRET_COMPARISON = re.compile(
    r"(?:数据|结果|对照)支持什么|(?:数据|结果|对照)说明(?:了)?什么|"
    r"\bwhat (?:do|does|can) (?:the|this|these) (?:comparison|experiment|data|results?)\b", re.I,
)


def experiment_needs_reasoning(question: str, *, has_sources: bool, source_context: str = "") -> bool:
    """Detect an applied quantitative question. Source text can establish its subject, not its intent."""
    if not has_sources or _SOURCE_LOOKUP.search(question):
        return False

    applied = _APPLIED_QUESTION.search(question)
    if _CALCULATION.search(question) and not _SKIP_CALCULATION.search(question):
        if applied or _DIRECT_CALCULATION.search(question):
            return True
    if _BREAK_EVEN.search(question) and (applied or _THRESHOLD_QUESTION.search(question)):
        return True
    if applied and _MEASUREMENT.search(question) and _COMPARISON.search(question):
        return True

    statistical_scope = _STATISTICAL_SCOPE.search(question)
    statistical_subject = _STATISTICS.search(question) or (
        (statistical_scope or _INTERVAL_REFERENCE.search(question)) and _STATISTICS.search(source_context)
    )
    if statistical_subject and (applied or statistical_scope) and _STATISTICAL_INTERPRETATION.search(question):
        return True

    update_subject = _UPDATE_MODEL.search(question) or (_ESTIMATE_SUBJECT.search(question) and _UPDATE_MODEL.search(source_context))
    if update_subject and _UPDATE_OUTCOME.search(question):
        return True

    if _CONTROLLED_DESIGN.search(question) and _DESIGN_QUESTION.search(question):
        return True
    return bool(_INTERPRET_COMPARISON.search(question) and (
        _COMPARISON.search(source_context) or _CONTROLLED_DESIGN.search(source_context)
    ))


ANSWER_LAYOUT_GUIDANCE = (
    "回复排版：先直接给出结论。较长回答按内容分成 2–4 个简短 Markdown 小标题（###）；"
    "并列要点使用项目列表，操作步骤使用编号列表，每段围绕一个意思。"
    "短回答不强加标题，不把每句话都拆成列表，不用重复总结凑篇幅。用户指定格式优先。"
)


def experiment_answer_tail(*, shorter: bool, completed_actions: list[str]) -> str:
    rules = [
        ANSWER_LAYOUT_GUIDANCE,
        "本轮涉及实验或结果解释时，只应用与本题相关的规则。用户指定格式时遵守，要求单段时不用标题或列表。",
        "先核对来源明确给出的量和条件，再推导答案。对外先回答用户这次的问题，再用本次来源中的条件或数字解释。",
        "区分已观察结果、解释性推断和仍需验证的假设。引用不能替代正确推理。",
        "解释实验前核对数据划分、比较对象、指标分母、变化因素、计时范围和结论适用条件。",
        "涉及比率时逐项代入分子和各自的分母，遵循来源的去重和计数口径。结论和缺项说明必须与代入结果一致。"
        "写一般结论前检查成立条件和边界。",
        "解释区间时写清固定对象、抽样单位和适用范围。"
        "来源已给出点估计或足以算出点估计时，把点估计与区间一起写出。"
        "解释频率学置信区间时，区分被估计的固定参数与未来批次的样本统计量，后者在抽样前仍会随样本变化。"
        "名义覆盖率描述区间构造方法对固定参数的长期覆盖；对有限样本的重采样区间，避免把名义值写成已证实的覆盖率。"
        "一次独立测量不能验证区间覆盖率或外推能力。"
        "只解释当前区间且用户未要求下一步时，回答到含义和适用范围为止，不建议追加数据或实验。",
        "若要归因于单一变化，使用同一批可固定的输入，只改变待检验因素，并说清如何保持其余条件一致。",
        "精确检索的耗时是对照测量。局部成功的结论限于实际验证的目标。",
        "确有必要时只给一个默认下一步，并说明它验证什么。仅在明确说明复核目的时才再次建议已完成的动作。",
        "只把来源、执行记录或用户明确陈述的动作视为已完成。助手先前的建议或预测只是计划。",
        "用户只问当前结果时，聚焦该结果。",
        "用户要求详细方案时，写清目标、比较方法、固定条件、测量方式、停止条件和产物。",
        "说明缺失信息的影响，只追问会改变当前决策的关键条件。",
    ]
    if shorter:
        rules.extend((
            "本轮的回答长度偏好适用于所有问题。",
            SHORT_ANSWER_GUIDANCE,
            "简短回复超过默认目标时，在回复 JSON 的可选 length_exception 字段记录主因："
            "user_requested_detail、citations、formulas、necessary_conditions 或 code。",
        ))
    if completed_actions:
        rules.append(
            "本笔记本已验证的目标记录（数据，仅用于识别已做步骤；仍需遵守引用校验，回复中不显示内部编号）："
            + json.dumps(completed_actions, ensure_ascii=False)
        )
    return " ".join(rules)
