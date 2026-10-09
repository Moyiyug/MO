# P0-04 embedding 默认改用免费额度内的 `tongyi-embedding-vision-flash`，端点读 `QWEN_BASE_URL`

> 阶段：P0。对应：主文档 ARCH-010（步骤 1）。前置：无。规模：S。**模型选择已由项目负责人确认（2026-10-09）**：不再使用带日期的付费快照，改用免费额度内的 flash 模型。

## 1. 目标

1. 仓库内所有 embedding 默认值从带日期快照 `tongyi-embedding-vision-plus-2026-03-06` 改为 **`tongyi-embedding-vision-flash`**（默认 768 维，范围 64–768）。
2. `DashScopeEmbeddingModel` 的请求地址由 profile 的 `base_url_env`（`QWEN_BASE_URL`）决定，未配置时退回现有北京区地址。

## 2. 背景

### 2.1 选型依据（2026-10-09 实测 + 官方文档）

用 `QWEN_API_KEY`（仅从环境变量读取，未打印）对 `https://dashscope.aliyuncs.com` 每个模型各发一次一句话的 embedding 请求：

| 模型 | 端点 | 结果 |
|---|---|---|
| `tongyi-embedding-vision-flash` | multimodal-embedding | **200，768 维** ← 选定 |
| `tongyi-embedding-vision-plus`（无日期别名） | multimodal-embedding | 200，1152 维 |
| `tongyi-embedding-vision-plus-2026-03-06`（当前默认） | multimodal-embedding | **403 `AllocationQuota.FreeTierOnly`**（免费额度已用完） |
| `qwen3.7-text-embedding-flash` | text-embedding | 200，1024 维 |
| `qwen3.7-text-embedding` | text-embedding | 200 |
| `text-embedding-v4` / `v3` | text-embedding | 200，1024 维 |
| `text-embedding-v2` / `v1` | text-embedding | 200，1536 维 |

官方文档（[百炼 Embedding 模型说明](https://help.aliyun.com/zh/model-studio/embedding)、Alibaba Cloud “Billing for text embedding”）：

- 每个 embedding 模型各有 **100 万 token 免费额度**，自开通百炼或模型发布起 **90 天**有效。额度按模型名（含快照）分别计算，所以带日期快照用完不影响别名和 flash。
- 本账号开启了“仅使用免费额度”：额度用完返回 403 `AllocationQuota.FreeTierOnly`，**不会产生费用**。上表的 403 就是这种保护。
- 额度外单价：vision-plus 0.09 美元/百万 token；vision-flash 图片 0.03、文本 0.09 美元/百万 token。

为什么选 `tongyi-embedding-vision-flash`：

1. 免费额度内可用（实测 200）。
2. 和现有适配器的多模态端点、请求格式完全一致，只改模型名和维度，无需新代码路径。
3. **已经是** `MODEL_ROLE_EMBEDDING` 的默认值（`apps/api/mo_api/config.py:106`、`apps/api/model_profiles.json:14`、`.env.example:44`、`README.md:68`、`docs/context/MO_Backend.md:82`），现在只是让类默认值和脚本也跟上，消除不一致。

如实说明：“免费”指**免费额度内 + 仅免费额度保护**，不是永久免费。额度用完后调用会 403 失败而不是扣费；到那时需要负责人决定是开通付费，还是换另一个仍有额度的模型。

备选（本任务不做）：`qwen3.7-text-embedding-flash` 是额度外最便宜的（0.000125 元/千 token），但它走 text-embedding 端点（`/api/v1/services/embeddings/text-embedding/text-embedding`，请求体 `{"model", "input": {"texts": [...]}}`），要在适配器里加一条新代码路径，并且维度变为 1024，需要重建索引。留作后续任务。

### 2.2 代码位置

- 带日期名出现在：`apps/api/model_profiles.json:87-89`（`qwen-embedding-vision-plus` profile）、`apps/api/mo_api/adapters/embeddings/dashscope_embedding.py:7`（文档串）、`:33`（维度表）、`:45`（类默认值）、`scripts/verify_paperqa_e2e.py:63-65`（`name=` 与 `dimension=1152`）。
- 地址写死在 `dashscope_embedding.py:26-29`；Qwen profile 已声明 `"base_url_env": "QWEN_BASE_URL"`（`model_profiles.json:91`、`:113`），`.env.example:79` 默认 `QWEN_BASE_URL=https://dashscope.aliyuncs.com`。
- 构造点：`apps/api/mo_api/adapters/paper_research/paperqa_adapter.py:139-143`（用 profile 的 `model_name`，所以 `MODEL_ROLE_EMBEDDING` 生效时已经是 flash）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/adapters/embeddings/dashscope_embedding.py` | 类默认 `name` 改为 `tongyi-embedding-vision-flash`；新增 `base_url` 字段与 `_embedding_url()`；文档串更新；维度表保留所有旧键（兼容） |
| `apps/api/model_profiles.json` | `qwen-embedding-vision-plus` 的 `model_name` 改为无日期别名 `tongyi-embedding-vision-plus`，`description` 注明“可选，不是默认，单独消耗自己的免费额度” |
| `apps/api/mo_api/adapters/paper_research/paperqa_adapter.py` | 构造时传 `base_url=store.resolve_base_url(profile)` |
| `scripts/verify_paperqa_e2e.py` | `name="tongyi-embedding-vision-flash"`、`dimension=768`，传 `base_url=os.environ.get("QWEN_BASE_URL")` |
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

   类中：`name: str = "tongyi-embedding-vision-flash"`，新增 `base_url: str | None = None`；`client.post(_DASHSCOPE_EMBEDDING_URL, ...)` 改为 `client.post(_embedding_url(self.base_url), ...)`。
   文档串“支持的模型”改为：

```text
- tongyi-embedding-vision-flash（默认，768 维，64-768；免费额度内可用）
- tongyi-embedding-vision-plus（可选，1152 维，64-1152；单独计免费额度）
- 带日期快照（如 tongyi-embedding-vision-plus-2026-03-06）可在 profile 中显式指定，额度单独计算
```

2. `paperqa_adapter.py` `:139` 处：

```python
            self._embedding_model = DashScopeEmbeddingModel(
                name=profile.model_name,
                api_key=api_key,
                dimension=dimension,
                base_url=store.resolve_base_url(profile),
            )
```

   先确认 `store.resolve_base_url` 存在（`rg -n "def resolve_base_url" apps/api/mo_api`）；不存在则用该文件里已有的 base_url 解析方式，不要新造配置项。
3. `model_profiles.json` `:89`：`"model_name": "tongyi-embedding-vision-plus"`；`_meta.description` 改为 `"Qwen3 多模态向量模型 (Plus)，可选，非默认；单独消耗自己的免费额度"`。
4. `scripts/verify_paperqa_e2e.py` `:63-65`：`name="tongyi-embedding-vision-flash"`、`dimension=768`，并加 `base_url=os.environ.get("QWEN_BASE_URL")`。

## 5. 不要改动

- `qwen-embedding-vision-flash` profile 与默认角色 `MODEL_ROLE_EMBEDDING`（已经是 flash）。
- 维度表中的旧键（保留以兼容用户自定义 profile）。
- gpt-researcher 适配器的 embedding 映射。
- 仓库 Chroma 的本地 MiniLM 逻辑。
- 不新增 text-embedding 端点支持（见 §2.1 备选，后续任务）。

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
    assert b"tongyi-embedding-vision-flash" in route.calls[0].request.content

def test_default_model_is_free_flash():
    assert DashScopeEmbeddingModel().name == "tongyi-embedding-vision-flash"
```

（先读 `embed_documents` 后半段确认请求体与响应解析格式，再写 mock 响应。）

运行：

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_dashscope_embedding.py apps/api/mo_api/tests/unit/test_paperqa_adapter.py apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
```

然后全量离线回归。可选真实验证（只在免费额度内，需人确认后再跑）：`scripts/verify_paperqa_e2e.py`。

## 7. 验收清单

- [ ] `rg -n "2026-03-06" apps/api scripts` 只剩维度表中的兼容键。
- [ ] `DashScopeEmbeddingModel().name == "tongyi-embedding-vision-flash"`，`scripts/verify_paperqa_e2e.py` 使用 flash + 768 维。
- [ ] 配置 `QWEN_BASE_URL` 后请求发往该主机（单测证明）。
- [ ] 全量离线回归通过。

## 8. 回滚

单提交回退；无数据迁移。注意维度：flash 为 768 维，plus 为 1152 维。实际运行时默认角色本来就是 flash，所以已有索引不受影响；只有显式用类默认值或验证脚本建过 1152 维索引的人，需要重建该索引。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-04：embedding 默认改为免费额度内的 tongyi-embedding-vision-flash（768 维），并让 DashScope embedding 地址读取 profile 的 base_url（QWEN_BASE_URL）。模型选择已由负责人确认，不要改成别的模型。

步骤：
1. apps/api/mo_api/adapters/embeddings/dashscope_embedding.py：
   - 新增常量 _DEFAULT_DASHSCOPE_BASE="https://dashscope.aliyuncs.com"、_EMBEDDING_PATH="/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding"，保留 _DASHSCOPE_EMBEDDING_URL = 两者拼接。
   - 新增函数 _embedding_url(base_url)：空则返回默认；否则去掉末尾 "/"，若以 "/compatible-mode/v1" 或 "/api/v1" 结尾则去掉该后缀，再拼 _EMBEDDING_PATH。
   - 类 DashScopeEmbeddingModel 默认 name 改为 "tongyi-embedding-vision-flash"，新增字段 base_url: str | None = None，请求地址改为 _embedding_url(self.base_url)。维度表 _MODEL_DIMENSIONS 保留所有现有键。模块文档串把 flash 写成默认。
2. apps/api/mo_api/adapters/paper_research/paperqa_adapter.py 构造 DashScopeEmbeddingModel 时增加 base_url=store.resolve_base_url(profile)（先用 rg 确认该方法存在）。
3. apps/api/model_profiles.json 中 id 为 qwen-embedding-vision-plus 的 model_name 改为 "tongyi-embedding-vision-plus"，description 注明可选、非默认。
4. scripts/verify_paperqa_e2e.py 中 name 改为 "tongyi-embedding-vision-flash"、dimension 改为 768，并传 base_url=os.environ.get("QWEN_BASE_URL")。
5. 新建 apps/api/mo_api/tests/unit/test_dashscope_embedding.py：测试 _embedding_url 默认与后缀处理；用 respx 模拟 https://example.test 的 embedding 端点，断言 base_url 生效且请求体里的模型是 flash（先阅读 embed_documents 的请求/响应代码，按其格式构造 mock）；断言默认 name 是 "tongyi-embedding-vision-flash"。
6. 不要修改 qwen-embedding-vision-flash profile、MODEL_ROLE_EMBEDDING、gpt-researcher 适配器、仓库 Chroma 逻辑；不要新增 text-embedding 端点。
7. 运行全量离线测试（apps/api/.venv/bin/python -m pytest -q -m "not live_model" -p no:cacheprovider），通过后给出改动摘要。不要运行真实脚本，不要打印任何密钥。
```
