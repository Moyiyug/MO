"""Versioned, source-checked explanations of the built-in experiment methods."""

import re

GUIDES = {
    "bandit-window": {
        "title": "固定窗口怎么看历史？",
        "definition": "所有臂共享最近 window 轮。每轮只保留实际选择和收到的奖励。估计每个臂时，只用窗口内选中过它的记录。",
        "example": "如果窗口是 60 轮，A 在最近 60 轮被选过 12 次，就用这 12 条记录估计 A。",
        "source": "templates/fixed_window.py.tmpl · candidate",
        "prediction": {"question": "环境刚变、最优臂换了。哪种方法会先忘掉变化前的奖励记录？",
                       "choices": ["固定窗口", "全历史"], "answer": 0,
                       "feedback": "固定窗口会移除超过窗口的旧记录。它能更快忘记历史，但换到新最优臂还取决于探索和实际收到的反馈。"},
    },
    "bandit-regret": {
        "title": "累计动态伪遗憾是什么意思？",
        "definition": "评估器把每轮最佳臂的期望奖励减去所选臂的期望奖励，再逐轮求和。它用期望奖励计分，策略选择和学习过程仍会随种子变化。",
        "example": "某轮最佳臂的期望奖励为 0.7，选中的臂为 0.4，这一轮就加 0.3。策略只能观察收到的奖励，真实均值由模拟评估器掌握。",
        "source": "evaluator.py · _bandit；protocol.py · METRICS",
        "prediction": {"question": "如果你选中的臂就是当前最佳臂，这一轮累计动态伪遗憾会增加多少？",
                       "choices": ["0", "实际获得的奖励"], "answer": 0,
                       "feedback": "最佳臂与所选臂的期望奖励相同，差为零。这项指标不直接加上当轮随机收到的奖励。"},
    },
    "coverage-resampling": {
        "title": "覆盖率实验为何有两层抽样？",
        "definition": "外层从合成总体抽取一个样本，两种方法共享它。Bootstrap 的内层只从这个样本有放回重采样。评估器再检查两个区间是否包含总体真实均值。",
        "example": "外层抽到 14 个数后，Bootstrap 每次从这 14 个数里有放回抽 14 次，用重采样均值的分位数构造区间。外层重复后，包含真实均值的次数除以外层次数就是覆盖率。",
        "source": "evaluator.py · _coverage；intervals.py · percentile_bootstrap",
        "prediction": {"question": "构造某次 Bootstrap 区间时，内层应该从哪里抽数？",
                       "choices": ["从整个合成总体重新抽", "从本次外层样本有放回地抽"], "answer": 1,
                       "feedback": "内层只能重用外层抽到的样本，因为方法本身只接触这个样本。总体真实均值由评估器拿来检查覆盖。"},
    },
}

PREFIX = "research-guide:"
_TOPICS = {
    "bandit-window": re.compile(r"固定窗口|滑动窗口|窗口(?:是|指|具体|怎么)|(?:什么叫|什么是)窗口|fixed window|sliding window", re.I),
    "bandit-regret": re.compile(r"动态.{0,2}遗憾|伪遗憾|pseudo.regret", re.I),
    "coverage-resampling": re.compile(r"覆盖率|重采样|Bootstrap", re.I),
}


def teaching_context(topics: set[str]) -> str:
    return "\n".join(f"{PREFIX}{key}｜{item['title']} {item['definition']}" for key, item in GUIDES.items() if key in topics)


def related_guides(query: str) -> list[str]:
    return [key for key, pattern in _TOPICS.items() if pattern.search(query)]
