"""Safe Agent failure presentation shared by REST and SSE (PRD F-017)."""

from ..models.agent import AgentTurnFailurePresentation


_FAILURES: dict[str, tuple[str, str, bool]] = {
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
