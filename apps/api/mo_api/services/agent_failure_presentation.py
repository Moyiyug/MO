"""Safe Agent failure presentation shared by REST and SSE (PRD F-017)."""

from ..models.agent import AgentTurnFailurePresentation


_FAILURES: dict[str, tuple[str, str, bool]] = {
    "TOOL_NOT_ALLOWED": (
        "这一步需要的操作在当前对话里用不了，本轮没有做任何改动。",
        "换个说法再描述一次请求，例如「把某个任务报告的某一章改写成……」。",
        True,
    ),
    "AMBIGUOUS_RECOVERY": (
        "无法确认中断前的 Agent 轮次是否完整结束。",
        "请刷新会话并核对审计记录；确认状态后再决定下一步。",
        False,
    ),
    "AMBIGUOUS_TOOL_EFFECT": (
        "无法确认上一次工具操作是否已经产生副作用。",
        "请刷新会话并核对审计记录；在人工确认前不要直接重试。",
        False,
    ),
    "MODEL_CONFIG_INVALID": (
        "模型服务尚未完成配置，本轮处理未启动。",
        "请检查模型配置或联系管理员后重新提交本轮请求。",
        False,
    ),
    "MODEL_AUTH_FAILED": (
        "模型服务认证失败，本轮处理未完成。",
        "请检查模型配置或联系管理员后重新提交本轮请求。",
        False,
    ),
    "MODEL_REQUEST_INVALID": (
        "模型请求未被服务接受，本轮处理未完成。",
        "请调整请求内容后重新提交；若持续失败，请检查模型配置。",
        False,
    ),
    "MODEL_NOT_FOUND": (
        "当前模型服务不可用，本轮处理未完成。",
        "请检查模型配置或联系管理员后重新提交本轮请求。",
        False,
    ),
    "MODEL_TIMEOUT": (
        "模型响应超时，本轮处理未完成。",
        "请确认网络与模型服务状态后重新提交本轮请求。",
        True,
    ),
    "MODEL_UPSTREAM_UNAVAILABLE": (
        "模型服务暂时不可用，本轮处理未完成。",
        "请稍后重新提交本轮请求。",
        True,
    ),
    "MODEL_RESPONSE_INVALID": (
        "模型返回了无法解析的结果，本轮处理未完成。",
        "请重新提交本轮请求；若持续失败，请检查模型配置。",
        True,
    ),
    "MODEL_CALL_FAILED": (
        "模型暂时未能完成本轮处理。",
        "请稍后重新提交本轮请求。",
        True,
    ),
}


def failure_presentation(
    turn_id: str, error_code: str
) -> AgentTurnFailurePresentation:
    message, resolution, retryable = _FAILURES.get(
        error_code,
        (
            "本轮研究未能完成。",
            "请刷新会话并查看当前审计状态；未知失败不会自动重试。",
            False,
        ),
    )
    return AgentTurnFailurePresentation(
        turn_id=turn_id,
        error_code=error_code,
        message=message,
        resolution=resolution,
        retryable=retryable,
    )
