"""Safe Agent failure presentation shared by REST and SSE (PRD F-017)."""

from ..adapters.model_gateway.gateway import ACCOUNT_ERROR_COPY
from ..models.agent import AgentTurnFailurePresentation


_FAILURES: dict[str, tuple[str, str, bool]] = {
    "TOOL_CALL_LIMIT_REACHED": (
        "这一轮能调用的工具次数（6 次有效调用）用完了，后面的操作没有执行，也没有改动任何内容。",
        "发一条新消息让我接着做剩下的部分；也可以把请求拆小一点，例如先只改一章。",
        True,
    ),
    "USER_CONSENT_REQUIRED": (
        "推进开题阶段或选定方向需要你本人确认，这一步没有执行，也没有改动任何内容。",
        "如果想继续，直接回复“进入下一步”或“我选 D1”这类明确的话即可。",
        True,
    ),
    "TOOL_MISTAKE_LIMIT": (
        "这一轮连续几次调用工具都没成功，为了不白白消耗，先停下了，没有改动任何内容。",
        "换个说法再描述一次请求，或告诉我具体要处理哪个任务、哪一章。",
        True,
    ),
    "SKILL_NOT_FOUND": (
        "这类请求暂时没有对应的处理方式，本轮没有执行。",
        "换个说法再描述一次请求；若持续出现，请联系管理员。",
        False,
    ),
    "CLAIMS_REQUIRED": (
        "回答里的研究结论没能对上证据，为避免误导，本轮没有给出结论。",
        "重新提问一次，或先在来源里补充相关资料。",
        True,
    ),
    "RESPONSE_METADATA_REQUIRED": (
        "这次回答的格式不完整，没有显示出来。",
        "重新发送一次同样的问题即可。",
        True,
    ),
    "PREFERENCE_SNAPSHOT_UNSUPPORTED": (
        "这一轮记录的关注视角无法识别，已停止生成，没有改动原来的记录。",
        "请新开一轮对话。这一轮不会自动改用当前设置。",
        False,
    ),
    "AGENT_INTERNAL_ERROR": (
        "这一轮处理中途出错停下了，没有改动任何内容。",
        "重新发送一次同样的请求；如果反复出现，请把时间点告诉管理员。",
        True,
    ),
    "TOOL_TIMEOUT": (
        "有一步操作太久没有返回，已经停止等待，没有改动任何内容。",
        "稍后重试；如果是重新生成报告，可以先只改一章。",
        True,
    ),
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
        ACCOUNT_ERROR_COPY["MODEL_AUTH_FAILED"][0] + "本轮没有改动任何内容。",
        ACCOUNT_ERROR_COPY["MODEL_AUTH_FAILED"][1],
        False,
    ),
    "MODEL_QUOTA_EXHAUSTED": (
        ACCOUNT_ERROR_COPY["MODEL_QUOTA_EXHAUSTED"][0] + "本轮没有改动任何内容。",
        ACCOUNT_ERROR_COPY["MODEL_QUOTA_EXHAUSTED"][1],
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
