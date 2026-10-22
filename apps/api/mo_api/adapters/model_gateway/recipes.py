"""Call-recipe catalog (PRD F-012).

Business callers pass a recipe id; they do not choose a model or vendor thinking fields.
timeout_seconds=None means the gateway default (Settings.model_call_timeout_seconds).
"""

from __future__ import annotations

from pydantic import BaseModel

from ...models.model import ModelRole, ThinkingLevel
from .profiles import ModelConfigError

_DEFAULT_TIMEOUT: float | None = None
_LONG_TIMEOUT_SECONDS = 120.0


class CallRecipe(BaseModel):
    id: str
    role: ModelRole
    thinking: ThinkingLevel
    json_mode: bool = False
    max_tokens: int
    timeout_seconds: float | None = None
    tool_calling: bool = False
    # None = provider default. Only honoured with thinking OFF (DeepSeek ignores it while thinking).
    temperature: float | None = None


def _recipe(
    recipe_id: str,
    *,
    role: ModelRole,
    thinking: ThinkingLevel,
    max_tokens: int,
    json_mode: bool = False,
    timeout_seconds: float | None = _DEFAULT_TIMEOUT,
    tool_calling: bool = False,
    temperature: float | None = None,
) -> CallRecipe:
    return CallRecipe(
        id=recipe_id,
        role=role,
        thinking=thinking,
        json_mode=json_mode,
        max_tokens=max_tokens,
        timeout_seconds=timeout_seconds,
        tool_calling=tool_calling,
        temperature=temperature,
    )


_RECIPE_LIST: tuple[CallRecipe, ...] = (
    _recipe("ops.ping", role=ModelRole.FAST, thinking=ThinkingLevel.OFF, max_tokens=32),
    _recipe(
        "discovery.brief",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
    ),
    _recipe(
        "discovery.paper_queries",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=512,
    ),
    _recipe(
        "discovery.paper_rerank",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
    ),
    _recipe(
        "discovery.rerank",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
    ),
    _recipe(
        "repo.card_infer",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=1024,
    ),
    _recipe(
        "code.understanding",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=1024,
    ),
    _recipe(
        "paper.classify_material",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=512,
    ),
    _recipe(
        "comparison.score_dimension",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=512,
    ),
    _recipe(
        "reproducibility.score_dimension",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=512,
    ),
    _recipe(
        "agent.select_skill",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=512,
    ),
    _recipe(
        "agent.turn_fast",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        # Source Q&A answers cite many file/line chunks plus a claims list;
        # 2048 tokens truncated the JSON envelope mid-claims.
        max_tokens=6144,
        tool_calling=True,
    ),
    _recipe(
        "agent.turn_thinking",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.HIGH,
        max_tokens=65536,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
        tool_calling=True,
    ),
    _recipe(
        "artifact.enhance",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=16384,
    ),
    _recipe(
        "report.execution_summary",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        max_tokens=1024,
    ),
    _recipe(
        "report.section_polish",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.HIGH,
        json_mode=True,
        max_tokens=65536,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.final_polish",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.HIGH,
        max_tokens=65536,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.research_synthesis",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.HIGH,
        json_mode=True,
        max_tokens=65536,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.outline",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=32768,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.section",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=32768,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.grounding",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=16384,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.comparison_table",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=16384,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.section_repair",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.HIGH,
        json_mode=True,
        max_tokens=65536,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.claim_stance",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=4096,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.grounding_precise",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.HIGH,
        json_mode=True,
        max_tokens=65536,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.pedagogy",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=16384,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "report.editor",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.HIGH,
        json_mode=True,
        max_tokens=65536,
        timeout_seconds=_LONG_TIMEOUT_SECONDS,
    ),
    _recipe(
        "mechanism.explain_path",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=4096,
    ),
    _recipe(
        "mechanism.summarize",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=3072,
    ),
    _recipe(
        "notebook.studio",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.LOW,
        max_tokens=16384,
        timeout_seconds=240.0,
    ),
    # 调用路径第二遍：把导览整理成结构化图。确定性优先（温度 0、不思考、JSON），同一组来源多次生成结果一致。
    _recipe(
        "notebook.callgraph",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=16384,
        timeout_seconds=240.0,
        temperature=0.0,
    ),
    # Studio 引用核对：没有引用标签的段落逐段判断来源是否支持（与 Studio 请求共用 system+来源前缀）。
    _recipe(
        "notebook.citecheck",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
        timeout_seconds=90.0,
        temperature=0.0,
    ),
    # P1-4 引用忠实度：带标签的句子是否被所引片段蕴含（反向/因果/指标错配），与 Studio 共用前缀。
    _recipe(
        "notebook.faithcheck",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
        timeout_seconds=90.0,
        temperature=0.0,
    ),
    # 论文树导航（MO_PAPER_TREE=1）：从章节树里挑节点，与对话请求分开，章节树在前便于缓存。
    _recipe(
        "notebook.papertree",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=256,
        timeout_seconds=30.0,
        temperature=0.0,
    ),
    _recipe(
        "notebook.callgraph_names",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
        timeout_seconds=60.0,
        temperature=0.0,
    ),
    # Guided learning: route planning thinks a little; lessons, checks, hints and grading are fast JSON.
    _recipe(
        "notebook.tutor_plan",
        role=ModelRole.THINKING,
        thinking=ThinkingLevel.LOW,
        json_mode=True,
        max_tokens=8192,
        timeout_seconds=180.0,
    ),
    _recipe(
        "notebook.tutor",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=4096,
        timeout_seconds=120.0,
    ),
    _recipe(
        "paper.query_fill",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=512,
    ),
    _recipe(
        "paper.extract_card",
        role=ModelRole.FAST,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
    ),
)

RECIPES: dict[str, CallRecipe] = {recipe.id: recipe for recipe in _RECIPE_LIST}


def get_recipe(recipe_id: str) -> CallRecipe:
    recipe = RECIPES.get(recipe_id)
    if recipe is None:
        raise ModelConfigError(f"unknown model recipe: {recipe_id}")
    return recipe
