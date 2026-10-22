import json

import pytest

from mo_api.agents.model_protocol import GatewayAgentModelClient


class _Turn:
    def __init__(self, content):
        self.content = content
        self.tool_calls = []


class _Gateway:
    def __init__(self, content):
        self.content = content

    async def complete_recipe_with_tools(self, *_a, **_k):
        return _Turn(self.content)


@pytest.mark.asyncio
async def test_prose_then_fenced_envelope_is_parsed():
    env = {"content": "答案 [S1.2]", "response_kind": "research",
           "claims": [{"task_id": "", "label": "fact", "text": "答案", "evidence_ids": ["S1.2"]}]}
    raw = "答案 [S1.2]\n\n```json\n" + json.dumps(env, ensure_ascii=False) + "\n```"
    turn = await GatewayAgentModelClient(_Gateway(raw)).complete(
        [{"role": "user", "content": "q"}], [], need_reasoning=False, long_context=False
    )
    assert turn.content == "答案 [S1.2]"
    assert "```" not in turn.content and len(turn.claims) == 1
