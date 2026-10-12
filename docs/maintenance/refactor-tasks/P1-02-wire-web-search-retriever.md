# P1-02 接线 `WEB_SEARCH_RETRIEVER`

> 阶段：P1。对应：主文档 ARCH-011 第 2 步。前置：P1-01（以及若已做 P0-10，复用其 `extra_env` 写法）。规模：S。

## 1. 目标

`WEB_SEARCH_RETRIEVER` 真正决定 gpt-researcher 使用的检索器：非空时在研究调用期间设置上游读取的 `RETRIEVER`；取值走白名单校验，非法值在启动时报错。空值保持现状（上游默认或用户自己设置的 `RETRIEVER`）。

## 2. 背景

- 字段声明：`apps/api/mo_api/config.py:53`（`web_search_retriever: str = ""`），生产代码无读取（P1-01 豁免表中）。
- `.env.example:145-148` 与 `README.md:95` 明确写着“当前未被 adapter 消费”。
- gpt-researcher 0.16.1 通过配置 `retriever`（环境变量 `RETRIEVER`，逗号分隔可多个）选择检索器：`gpt_researcher/actions/retriever.py:150-175`；可用名称见同文件 `get_retriever` 的 `case`（`:50-130`）。
- MO 在研究调用期间以 `_swap_env` 临时设置环境变量：`apps/api/mo_api/adapters/paper_research/gpt_researcher_adapter.py:446-454`。
- 已锁定的可选依赖：`duckduckgo-search==8.1.1`（`apps/api/constraints.txt:48`）；Tavily 需要 `TAVILY_API_KEY`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/config.py` | `web_search_retriever` 增加 `field_validator` |
| `gpt_researcher_adapter.py` | 交换字典中加入 `RETRIEVER` |
| `apps/api/mo_api/tests/unit/test_settings_consumption.py` | 从 `_EXEMPT` 删除 `web_search_retriever` |
| `.env.example`、`README.md`、`docs/context/MO_Backend.md`（如有相应说明） | 更新说明 |
| 测试：`tests/unit/test_config_web_search_retriever.py`（新建）、`tests/unit/test_gpt_researcher_adapter.py` | 新增用例 |

## 4. 逐步修改

> **提交划分**：单个提交（第 1–4 项，约 50 行）。

1. `config.py`：

```python
_WEB_SEARCH_RETRIEVERS = frozenset(
    {"tavily", "duckduckgo", "searx", "arxiv", "semantic_scholar", "bing", "google",
     "serper", "serpapi", "searchapi", "brave", "exa"}
)

    @field_validator("web_search_retriever", mode="before")
    @classmethod
    def _normalize_retriever(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        if not text:
            return ""
        names = [part.strip() for part in text.split(",") if part.strip()]
        unknown = [name for name in names if name not in _WEB_SEARCH_RETRIEVERS]
        if unknown:
            raise ValueError(f"unsupported WEB_SEARCH_RETRIEVER: {','.join(unknown)}")
        return ",".join(names)
```

   `config.py:14` 目前只有 `from pydantic import Field`，改为 `from pydantic import Field, field_validator`。白名单只放 gpt-researcher 0.16.1 `get_retriever` 中存在的名字。

2. `gpt_researcher_adapter.py` 交换字典（与 P0-10 的 `extra_env` 合并；若 P0-10 未做，新建 `extra_env`）：

```python
        from ...config import get_settings

        settings = get_settings()
        extra_env: dict[str, str] = {}
        retriever = getattr(settings, "web_search_retriever", "")
        if retriever:
            extra_env["RETRIEVER"] = retriever
        # (P0-10) ALLOW_PRIVATE_URLS 逻辑保留在这里
        logger.info("web research retriever: %s", retriever or "upstream-default")
```

   用 `getattr(..., "")` 兼容测试中的简化 settings 替身。该模块目前没有 `logger`：顶部加 `import logging` 与 `logger = logging.getLogger(__name__)`。

3. `test_settings_consumption.py`：删除 `"web_search_retriever"` 豁免项（否则 `test_exemptions_are_still_needed` 会失败，这正是预期提醒）。

4. 文档：
   - `.env.example:145-148` 改为：

```dotenv
# 网页检索器（gpt-researcher）。空 = 上游默认（Tavily）或进程环境 RETRIEVER。
# 可选：tavily、duckduckgo、searx、arxiv、semantic_scholar 等，逗号分隔可多选。
# 非白名单值会导致启动失败。Tavily 需要 TAVILY_API_KEY。
WEB_SEARCH_RETRIEVER=
```

   - `README.md:95` 改为“`WEB_SEARCH_RETRIEVER` 在研究调用期间作为 `RETRIEVER` 传给 gpt-researcher；空值沿用上游默认”。

## 5. 不要改动

- 空值时不写 `RETRIEVER`（不覆盖用户自己在环境中设置的值）。
- 不改 `_swap_env`/锁；不新增依赖。
- 不改变网页研究的权限门槛（`allow_web_search` 与计划审批）。

## 6. 测试

- `test_config_web_search_retriever.py`：

```python
import pytest
from pydantic import ValidationError
from mo_api.config import Settings

def test_retriever_normalized():
    assert Settings(web_search_retriever=" Tavily , duckduckgo ").web_search_retriever == "tavily,duckduckgo"

def test_retriever_empty_ok():
    assert Settings(web_search_retriever="").web_search_retriever == ""

def test_retriever_unknown_rejected():
    with pytest.raises(ValidationError):
        Settings(web_search_retriever="nope")
```

   注意：`Settings()` 会读取 `.env`；若本地 `.env` 干扰，用 `Settings(_env_file=None, ...)`。

- `test_gpt_researcher_adapter.py`：参照已有假 `GPTResearcher`，在 `conduct_research` 中记录 `os.environ.get("RETRIEVER")`；monkeypatch `mo_api.config.get_settings` 返回 `web_search_retriever="duckduckgo"` 的替身 → 记录值为 `"duckduckgo"`，调用后恢复原值；为空时不改写。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_config_web_search_retriever.py apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py apps/api/mo_api/tests/unit/test_settings_consumption.py
```

再按 README §3 第 1 级运行 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；仅当满足第 2 级触发条件（共享基础设施、testmon 选中 >300 例或验收明确要求）时，每个任务跑一次快速层（`-n 2`）；全量由 CI 负责。

## 7. 验收清单

- [x] 配置非空时研究调用期间 `RETRIEVER` 等于配置值，结束后恢复。
- [x] 非白名单值启动失败，错误信息不含其他配置。
- [x] P1-01 豁免表已删除该项，测试通过。
- [x] `.env.example`/README 不再写“未被消费”。
- [ ] （可选，需人工决定）真实运行一次网页研究，日志显示 `web research retriever: duckduckgo`。

## 8. 回滚

回退提交，并把豁免项加回 P1-01 测试。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-02：让 WEB_SEARCH_RETRIEVER 真正生效。

1. apps/api/mo_api/config.py：为 web_search_retriever 增加 field_validator(mode="before")：去空白、转小写、按逗号拆分；每项必须在白名单 {tavily, duckduckgo, searx, arxiv, semantic_scholar, bing, google, serper, serpapi, searchapi, brave, exa} 内，否则抛 ValueError；空字符串原样返回；结果用逗号连接。
2. apps/api/mo_api/adapters/paper_research/gpt_researcher_adapter.py 的 research()：在 _swap_env 字典中，当 getattr(get_settings(), "web_search_retriever", "") 非空时加入 "RETRIEVER": 值；空值时不写。记录一条 info 日志 "web research retriever: <值或 upstream-default>"。get_settings 在函数内从 ...config 导入。不要改 _swap_env 或锁。
3. 从 apps/api/mo_api/tests/unit/test_settings_consumption.py 的 _EXEMPT 删除 web_search_retriever。
4. 新建 apps/api/mo_api/tests/unit/test_config_web_search_retriever.py：规范化、空值、非法值三个测试（必要时 Settings(_env_file=None, ...)）。在 test_gpt_researcher_adapter.py 用已有假 GPTResearcher 验证 RETRIEVER 只在调用期间设置并恢复，空值不改写。
5. 更新 .env.example（WEB_SEARCH_RETRIEVER 说明）和 README.md 第 95 行附近的说明。
6. 运行这三个测试文件，再按 README §3 第 1 级运行 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；仅当满足第 2 级触发条件（共享基础设施、testmon 选中 >300 例或验收明确要求）时，每个任务跑一次快速层（`-n 2`）；全量由 CI 负责。
```
