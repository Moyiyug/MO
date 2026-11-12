from __future__ import annotations

import pytest


pytestmark = pytest.mark.pure_unit


@pytest.mark.parametrize(("question", "source_context"), [
    ("按这份记录，把两组观察值的比率和差值算出来。", ""),
    ("Work out the observed failure fraction from the counts in my note.", ""),
    ("这次精确率和召回率相等吗？按实测口径解释。", ""),
    ("按实际人数算成功率，列清每组的分母。", ""),
    ("对照记录里两种方案的总耗时，什么时候打平？", ""),
    ("Compare the measured latency with and without the one-time setup cost.", ""),
    ("How many requests do we need before the one-time setup pays off?", ""),
    ("这次的重采样区间能预测未来批次吗？", ""),
    ("Can the confidence interval in this table predict a future sample?", ""),
    ("区间里反映的是评估波动还是重训波动？", "使用固定分类器的 bootstrap 重采样。"),
    ("这个区间可以预测另一家工厂明年的良品率吗？", "现有区间来自逐批重采样。"),
    ("如果当前奖励变了，被选动作的估计会如何更新？", ""),
    ("被高估的动作一直被选，缺探索会让它停止更新吗？", "贪心策略按当前估计选择。"),
    ("Does the greedy bandit keep updating a selected arm after a reward shift?", ""),
    ("哪个估计可能长期无法被纠正？为什么？", "纯贪心只选择估计最高的动作，只有选中的动作更新。"),
    ("Which estimate stays frozen, and why?", "A greedy bandit updates only the selected arm."),
    ("两个方法下一步的估计各是多少？", "一种更新使用样本均值，另一种使用固定步长。"),
    ("两次都换了查询集，能把这次差异归因于库大小吗？", ""),
    ("这个速度差能只归因于线程数吗？", ""),
    ("能否与完整目录求交集来估计这个比例？", ""),
    ("Which controls make this a single-factor experiment?", ""),
    ("这组数据支持什么，下一步做什么？", "已经完成两种规模的对照，但每次都换了输入样本。"),
])
def test_routes_applied_quantitative_questions_to_reasoning(question, source_context):
    from mo_api.services.experiment_expression import experiment_needs_reasoning

    assert experiment_needs_reasoning(question, has_sources=True, source_context=source_context)


@pytest.mark.parametrize(("question", "source_context"), [
    ("", "The notes contain a bootstrap interval and a greedy bandit."),
    ("总结一下这篇报告的主要内容。", "The report contains measured precision, recall and latency."),
    ("这条记录的作者是谁？", "自助法计算了置信区间。"),
    ("这个实验做了什么？", "对照实验使用两个模型。"),
    ("What is the difference between precision and recall?", ""),
    ("什么是置信区间？", ""),
    ("What does bootstrap mean?", ""),
    ("What is a break-even point?", ""),
    ("解释一下这个计算图。", ""),
    ("Where does the repository calculate the hit rate?", ""),
    ("哪个文件更新了步长？", ""),
    ("不用计算，告诉我资料里记的吞吐量。", ""),
    ("Do not calculate anything. Quote the recorded latency.", ""),
    ("列出控制变量的定义和出处。", ""),
])
def test_keeps_ordinary_source_questions_fast(question, source_context):
    from mo_api.services.experiment_expression import experiment_needs_reasoning

    assert not experiment_needs_reasoning(question, has_sources=True, source_context=source_context)


def test_source_grounded_reasoning_requires_sources():
    from mo_api.services.experiment_expression import experiment_needs_reasoning

    assert not experiment_needs_reasoning("Calculate the break-even point.", has_sources=False)
