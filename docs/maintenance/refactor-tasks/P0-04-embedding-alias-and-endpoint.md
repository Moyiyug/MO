# P0-04 embedding 改用不带日期的别名，端点读 `QWEN_BASE_URL`

> 阶段：P0。对应：主文档 ARCH-010（步骤 1）。前置：无。规模：S。

## 1. 目标

1. 仓库内所有默认值从带日期快照 `tongyi-embedding-vision-plus-2026-03-06` 改为别名 `tongyi-embedding-vision-plus`（维度同为 1152）。
2. `DashScopeEmbeddingModel` 的请求地址由 profile 的 `base_url_env`（`QWEN_BASE_URL`）决定，未配置时退回现有北京区地址。

## 2. 背景

- 带日期名出现在：`apps/api/model_profiles.json:87-89`、`apps/api/mo_api/adapters/embeddings/dashscope_embedding.py:7`（文档串）、`:33`（维度表）、`:45`（类默认值）、`scripts/verify_paperqa_e2e.py:63`。
- 2026-10-09 实测：该快照免费额度耗尽（403 `AllocationQuota.FreeTierOnly`），别名 `tongyi-embedding-vision-plus` 与 `tongyi-embedding-vision-flash` 可用。
- 地址写死在 `dashscope_embedding.py:26-29`；`model_profiles.json` 的 Qwen profile 已声明 `"base_url_env": "QWEN_BASE_URL"`（`:91`、`:113`），`.env.example:79` 默认 `QWEN_BASE_URL=https://dashscope.aliyuncs.com`。
- 构造点：`apps/api/mo_api/adapters/paper_research/paperqa_adapter.py:139-143`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/model_profiles.json` | `qwen-embedding-vision-plus` 的 `model_name` 改为别名 |
| `apps/api/mo_api/adapters/embeddings/dashscope_embedding.py` | 类默认 `name` 改别名；新增 `base_url` 字段与 `_embedding_url()`；文档串更新；维度表保留旧键（兼容） |
| `apps/api/mo_api/adapters/paper_research/paperqa_adapter.py` | 构造时传 `base_url=store.resolve_base_url(profile)` |
| `scripts/verify_paperqa_e2e.py` | `name=` 改别名，传 `base_url=os.environ.get("QWEN_BASE_URL")` |
| `apps/api/mo_api/tests/unit/test_dashscope_embedding.py` | 新建（若已有同类测试文件则追加） |

## 4. 逐步修改

1. `dashscope_embedding.py`：

```python
_DEFAULT_DASHSCOPE_BASE = "https://dashscope.aliyuncs.com"
_EMBEDDING_PATH = "/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding"
# 保留旧常量名，供外部引用时不报错
_DASHSCOPE_EMBEDDING_URL = _DEFAULT_DASHSCOPE_BASE + _EMBEDDING_PATH


def _embedding_url(base_url: str | None) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return _DASHSCOPE_EMBEDDING_URL
    for suffix in ("/compatible-mode/v1", "/api/v1"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    return base + _EMBEDDING_PATH
```

   类中：`name: str = "tongyi-embedding-vision-plus"`，新增 `base_url: str | None = None`；`client.post(_DASHSCOPE_EMBEDDING_URL, ...)` 改为 `client.post(_embedding_url(self.base_url), ...)`。文档串第 7 行改为别名并注明“带日期快照可在 profile 中显式指定”。
2. `paperqa_adapter.py` `:139` 处：

```python
            self._embedding_model = DashScopeEmbeddingModel(
                name=profile.model_name,
                api_key=api_key,
                dimension=dimension,
                base_url=store.resolve_base_url(profile),
            )
```

3. `model_profiles.json` `:89`：`"model_name": "tongyi-embedding-vision-plus"`。
4. `scripts/verify_paperqa_e2e.py` `:63`：`name="tongyi-embedding-vision-plus"`，并加 `base_url=os.environ.get("QWEN_BASE_URL")`。

## 5. 不要改动

- `qwen-embedding-vision-flash` profile 与默认角色 `MODEL_ROLE_EMBEDDING`。
- 维度表中的旧键（保留以兼容用户自定义 profile）。
- gpt-researcher 适配器的 embedding 映射。
- 仓库 Chroma 的本地 MiniLM 逻辑。

## 6. 测试

新建 `test_dashscope_embedding.py`：

```python
import httpx, pytest, respx
from mo_api.adapters.embeddings.dashscope_embedding import DashScopeEmbeddingModel, _embedding_url

def test_embedding_url_defaults_and_strips_suffixes():
    assert _embedding_url(None).startswith("https://dashscope.aliyuncs.com/api/v1/services/embeddings/")
    assert _embedding_url("https://dashscope-intl.aliyuncs.com/compatible-mode/v1").startswith(
        "https://dashscope-intl.aliyuncs.com/api/v1/services/embeddings/")

@pytest.mark.asyncio
@respx.mock
async def test_embed_uses_configured_base_url():
    route = respx.post("https://example.test/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding").mock(
        return_value=httpx.Response(200, json={"output": {"embeddings": [{"index": 0, "embedding": [0.1, 0.2]}]}}))
    model = DashScopeEmbeddingModel(api_key="k", base_url="https://example.test", dimension=2)
    out = await model.embed_documents(["hi"])
    assert route.called and out == [[0.1, 0.2]]

def test_default_model_is_undated_alias():
    assert DashScopeEmbeddingModel().name == "tongyi-embedding-vision-plus"
```

（先读 `embed_documents` 后半段确认响应解析格式，再写 mock 响应。）

运行：

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_dashscope_embedding.py apps/api/mo_api/tests/unit/test_paperqa_adapter.py apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
```

然后全量离线回归。可选真实验证（需人确认）：`scripts/verify_paperqa_e2e.py`。

## 7. 验收清单

- [ ] `rg -n "2026-03-06" apps/api scripts` 只剩维度表中的兼容键。
- [ ] 配置 `QWEN_BASE_URL` 后请求发往该主机（单测证明）。
- [ ] 全量离线回归通过。

## 8. 回滚

单提交回退；无数据迁移。注意：若有人已用 1152 维别名建立了持久化索引，回退不会影响维度（快照与别名同维）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-04：embedding 默认改用不带日期的别名，并让 DashScope embedding 地址读取 profile 的 base_url（QWEN_BASE_URL）。

步骤：
1. apps/api/mo_api/adapters/embeddings/dashscope_embedding.py：
   - 新增常量 _DEFAULT_DASHSCOPE_BASE="https://dashscope.aliyuncs.com"、_EMBEDDING_PATH="/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding"，保留 _DASHSCOPE_EMBEDDING_URL = 两者拼接。
   - 新增函数 _embedding_url(base_url)：空则返回默认；否则去掉末尾 "/"，若以 "/compatible-mode/v1" 或 "/api/v1" 结尾则去掉该后缀，再拼 _EMBEDDING_PATH。
   - 类 DashScopeEmbeddingModel 默认 name 改为 "tongyi-embedding-vision-plus"，新增字段 base_url: str | None = None，请求地址改为 _embedding_url(self.base_url)。维度表 _MODEL_DIMENSIONS 保留所有现有键。更新模块文档串中的默认模型名。
2. apps/api/mo_api/adapters/paper_research/paperqa_adapter.py 构造 DashScopeEmbeddingModel 时增加 base_url=store.resolve_base_url(profile)。
3. apps/api/model_profiles.json 中 id 为 qwen-embedding-vision-plus 的 model_name 改为 "tongyi-embedding-vision-plus"。
4. scripts/verify_paperqa_e2e.py 中 name 改为 "tongyi-embedding-vision-plus"，并传 base_url=os.environ.get("QWEN_BASE_URL")。
5. 新建 apps/api/mo_api/tests/unit/test_dashscope_embedding.py：测试 _embedding_url 默认与后缀处理；用 respx 模拟 https://example.test 的 embedding 端点，断言 base_url 生效（先阅读 embed_documents 的响应解析代码，按其格式构造 mock 响应）；断言默认 name 是别名。
6. 不要修改 qwen-embedding-vision-flash、MODEL_ROLE_EMBEDDING、gpt-researcher 适配器、仓库 Chroma 逻辑。
7. 运行全量离线测试（apps/api/.venv/bin/python -m pytest -q -m "not live_model" -p no:cacheprovider），通过后给出改动摘要。不要运行真实脚本。
```
