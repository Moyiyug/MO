# P5-02 论文来源层：接口、HTTP 客户端、注册表与探测

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`（从合入 P4 之后的 master 新建）。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.1、R4、R5。前置：P5-01。规模：M（2 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
建一个可插拔的来源层：所有来源实现同一个接口；所有请求走同一个有预算、有超时、有节流的 HTTP 客户端；注册表能并发探测各来源是否可用。**本任务不实现任何具体来源**（P5-03、P5-04 做），用一个测试用的假来源验证。

## 2. 背景
- 现有适配器风格见 `adapters/paper_research/base.py`（ABC + 脱敏错误）和 `benchmark_search.py`（`httpx.AsyncClient`、失败只 `logger.warning` 不抛）。
- 网络错误判断可参考 `services/mechanism/run.py` 的 `_is_network`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `adapters/paper_sources/__init__.py` | 新建，导出 `PaperSource`、`SourceHttp`、`SourceRegistry`、`SourceUnavailable`、`SourceBudgetExceeded` |
| `adapters/paper_sources/base.py` | 新建 |
| `adapters/paper_sources/http.py` | 新建 |
| `adapters/paper_sources/registry.py` | 新建 |
| `tests/unit/test_paper_source_layer.py` | 新建 |

## 4. 步骤
### 提交 1：接口与 HTTP
```python
# base.py
class SourceUnavailable(Exception): ...        # 连接失败、DNS、超时、5xx 两次
class SourceRateLimited(SourceUnavailable): ...
class SourceBudgetExceeded(Exception): ...

class PaperSource(ABC):
    name: str                                     # "arxiv" / "openalex" / ...
    def __init__(self, http: "SourceHttp"): self.http = http
    @abstractmethod
    async def probe(self) -> bool: ...            # 一次最轻的请求；True=可用
    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None: return None
    async def search(self, query: str, limit: int = 10) -> list[PaperRecord]: return []
    async def references(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]: return []
    async def citations(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]: return []
    async def fulltext(self, record: PaperRecord) -> tuple[str, str] | None: return None  # (kind, raw)

# http.py
class SourceHttp:
    def __init__(self, *, timeout_s: float, max_requests: int, contact_email: str = "",
                 transport: httpx.AsyncBaseTransport | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = time.monotonic): ...
    requests_used: int
    async def get(self, url: str, *, params: dict | None = None, headers: dict | None = None,
                  source: str, accept_bytes: bool = False) -> httpx.Response: ...
    async def aclose(self) -> None: ...
```
规则（全部要有测试）：
- 每次 `get` 先 `requests_used += 1`，超过 `max_requests` 抛 `SourceBudgetExceeded`。
- 统一 header：`User-Agent: MO-paper-scout/1.0`，有 `contact_email` 时追加 ` (mailto:<email>)`。
- 主机节流：`export.arxiv.org` 和 `arxiv.org` 两次请求间隔 ≥3 秒（用注入的 `clock`/`sleep`，测试里不真睡）。
- 429/503：读 `Retry-After`（秒，封顶 5），睡一次再试一次；仍失败抛 `SourceRateLimited`。
- `httpx.ConnectError`、`httpx.TimeoutException`、其他 5xx → 抛 `SourceUnavailable`（不重试）。
- 404 → 原样返回响应（调用方当"没找到"）。
- **日志只记 `source`、状态码、URL 路径（去掉 query string），不记响应正文和 header。**

### 提交 2：注册表与探测
```python
# registry.py
SOURCE_FACTORIES: dict[str, Callable[[SourceHttp, Settings], PaperSource]] = {}   # P5-03/04 往里注册

def register_source(name: str): ...               # 装饰器

class SourceRegistry:
    def __init__(self, sources: list[PaperSource]): ...
    @classmethod
    def from_settings(cls, settings, http: SourceHttp) -> "SourceRegistry": ...   # 按 settings.paper_scout_sources 顺序；未知名字跳过并 warning
    status: dict[str, str]                         # "ok"/"unavailable"/"rate_limited"/"skipped"
    async def probe_all(self, timeout_s: float) -> dict[str, str]: ...   # asyncio.gather；probe 抛 SourceRateLimited→rate_limited，其他异常/False/超时→unavailable
    def available(self) -> list[PaperSource]: ...  # 只返回 status=="ok" 的，保持顺序
    def mark(self, name: str, status: str) -> None: ...  # 运行中某来源出错时降级
    async def first(self, method: str, *args, **kw): ...  # 按顺序在 available() 上调用，返回第一个非空结果；单个来源抛 SourceUnavailable 时 mark 后继续下一个
```

## 5. 不要碰
不改 `adapters/paper_research/*`。不在本任务里写任何真实 URL 的请求逻辑。

## 6. 测试（`test_paper_source_layer.py`，用 `respx` 和 `httpx.MockTransport`）
- `test_budget_exceeded`：`max_requests=2`，第 3 次抛 `SourceBudgetExceeded`。
- `test_arxiv_throttle_uses_injected_sleep`：两次 arxiv 请求，假 `sleep` 被调用且参数≈3。
- `test_retry_after_once_then_rate_limited`：连续两个 429 → `SourceRateLimited`，假 `sleep` 只调用 1 次。
- `test_connect_error_unavailable`。
- `test_user_agent_mailto`。
- `test_logs_have_no_body_or_query`：用 `caplog`，响应正文含 "SECRET"、URL 带 `api_key=x`，日志里都不出现。
- `test_probe_all_mixed`：三个假来源分别返回 True / 抛 `SourceRateLimited` / 超时 → ok / rate_limited / unavailable。
- `test_first_skips_failing_source`：第一个抛 `SourceUnavailable`，第二个返回结果 → 拿到结果，第一个被 mark 成 unavailable。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_source_layer.py
```

## 7. 验收
- [ ] 8 个用例通过；没有任何测试真的联网（拔网也能过）。

## 8. 回滚
删除 `adapters/paper_sources/` 和测试文件。

## 9. Grok Build 提示词
```text
任务 P5-02：按 docs/maintenance/refactor-tasks/P5-02-paper-source-layer.md 新建 adapters/paper_sources/{base,http,registry}.py 和 8 个离线测试，分两个提交。不写具体来源，不联网，日志不记正文。提交 "P5-02 (1/2): ..." 和 "P5-02 (2/2): ..."。
```
