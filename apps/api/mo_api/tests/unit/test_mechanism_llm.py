from mo_api.adapters.model_gateway.recipes import get_recipe
from mo_api.adapters.model_gateway.structured import strict_schema_problems
from mo_api.services.mechanism.llm import EXPLAIN_PATH_SCHEMA, SUMMARIZE_SCHEMA, load_prompt


def test_schemas_are_strict_clean():
    assert strict_schema_problems(EXPLAIN_PATH_SCHEMA) == []
    assert strict_schema_problems(SUMMARIZE_SCHEMA) == []


def test_recipes_registered():
    explain = get_recipe("mechanism.explain_path")
    summary = get_recipe("mechanism.summarize")
    assert explain.max_tokens == 4096
    assert summary.max_tokens == 3072
    assert explain.json_mode is True and summary.json_mode is True


def test_prompt_files_exist_and_mention_rules():
    explain = load_prompt("explain_path.v1.md")
    summary = load_prompt("summarize.v1.md")
    assert "只能解释给出的代码摘录" in explain
    assert "只能引用已经给出的步骤" in summary
