# P0-10 研究网络预检与 `ALLOW_PRIVATE_URLS` 配置

> 阶段：P0。对应：主文档 ARCH-014 的 P0 切片。前置：无。规模：S。

## 1. 目标

1. 新增 MO 配置 `WEB_RESEARCH_ALLOW_PRIVATE_URLS`（默认 `false`），为 `true` 时把上游需要的 `ALLOW_PRIVATE_URLS=true` 传给 gpt-researcher（仅在研究调用期间）。
2. 执行前预检：任务允许网页搜索时，解析一个公开域名；若解析到 `198.18.0.0/15` 等保留/私有段且未开启上述配置，记录明确警告（**不阻断执行**）。
3. `.env.example`、README 写清楚何时需要开启以及安全含义。

## 2. 背景

- gpt-researcher 0.16.1 的 SSRF 防护在 `gpt_researcher/utils/url_security.py:44-45` 读取进程环境 `ALLOW_PRIVATE_URLS`；默认拒绝私有、保留地址。
- 本机代理用“假 IP”DNS（全部解析到 `198.18.0.1`）时，所有网页被拒，结果 `status=partial`、`WEB_RESEARCH_CONTEXT_UNVERIFIED`（主文档 §4.14，已证实）。
- MO 适配器通过 `_swap_env` 在锁内临时设置环境变量：`apps/api/mo_api/adapters/paper_research/gpt_researcher_adapter.py:150-163`（交换/恢复）、`:441-448`（交换字典）。
- 预检服务：`apps/api/mo_api/services/preflight_service.py:24-94`；调用点 `apps/api/mo_api/routers/events.py:108-131`（`execute_task`）。
- 任务权限 `TaskPermissions.allow_web_search`：`apps/api/mo_api/models/task.py:17-25`。
- 配置类：`apps/api/mo_api/config.py`（`web_search_retriever` 在 `:51`）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/config.py` | 新字段 `web_research_allow_private_urls: bool = False` |
| `gpt_researcher_adapter.py` | 交换字典按配置加入 `ALLOW_PRIVATE_URLS` |
| `services/preflight_service.py` | 新方法 `check_research_network()` |
| `routers/events.py` | 任务允许网页搜索时调用，仅记录警告 |
| `.env.example`、`README.md` | 说明 |
| `tests/unit/test_preflight_service.py`、`tests/unit/test_gpt_researcher_adapter.py` | 新测试 |

## 4. 逐步修改

1. `config.py`（放在 `web_search_retriever` 附近）：

```python
    # 仅在本机代理把公网域名解析到保留段（如 198.18.0.0/15）时开启。
    # 开启后 gpt-researcher 不再拒绝私有/保留地址，存在 SSRF 风险，只在可信网络使用。
    web_research_allow_private_urls: bool = False
```

2. `gpt_researcher_adapter.py` 第 441-448 行附近：

```python
        extra_env: dict[str, str] = {}
        if getattr(get_settings(), "web_research_allow_private_urls", False):
            extra_env["ALLOW_PRIVATE_URLS"] = "true"
        async with _env_swap_lock():
            previous_env = _swap_env(
                {
                    "FAST_LLM": fast_llm,
                    "SMART_LLM": thinking_llm,
                    "STRATEGIC_LLM": thinking_llm,
                    **embedding_updates,
                    **extra_env,
                }
            )
```

   该模块目前没有导入 `get_settings`：在函数内 `from ...config import get_settings`（相对导入层级参照同目录 `paperqa_adapter.py` 的写法）。配置为 `false` 时**不写入**该变量（尊重用户自己在进程环境里的设置）。

3. `preflight_service.py` 新增：

```python
_PROBE_HOST = "example.com"
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")

    async def check_research_network(self) -> str | None:
        """Return a safe code when public DNS resolves to reserved space. Never blocks."""
        import asyncio
        import socket
        from ..config import get_settings

        if getattr(get_settings(), "web_research_allow_private_urls", False):
            return None
        try:
            infos = await asyncio.wait_for(
                asyncio.to_thread(socket.getaddrinfo, _PROBE_HOST, 443, type=socket.SOCK_STREAM),
                timeout=5,
            )
        except (OSError, asyncio.TimeoutError):
            return None   # 无网络不在本检查范围
        for info in infos:
            address = ipaddress.ip_address(info[4][0])
            if address in _FAKE_IP_NET or address.is_private or address.is_reserved:
                return "RESEARCH_DNS_RESERVED_RANGE"
        return None
```

   文件顶部加 `import ipaddress`。

4. `routers/events.py` `execute_task`，在 git 检查之后：

```python
    task_row = TaskRepository(session).get(task_id)
    if task_row is not None and task_row.permissions.allow_web_search:
        network_code = await preflight.check_research_network()
        if network_code:
            logger.warning(
                "preflight %s: public DNS resolves to a reserved range; "
                "web research will skip pages unless WEB_RESEARCH_ALLOW_PRIVATE_URLS=true",
                network_code,
            )
```

   确认 `TaskRepository.get` 返回对象的权限字段访问方式（`rg -n "def get" -A8 apps/api/mo_api/storage/repositories.py` 找 TaskRepository），`events.py` 目前没有 `logger`：在文件顶部加 `import logging` 与 `logger = logging.getLogger(__name__)`。**不要**把该代码加入 `preflight_errors`。

5. `.env.example` 增加：

```dotenv
# 本机代理把公网域名解析到 198.18.0.0/15 等保留段时，网页研究会跳过全部页面。
# 仅在可信网络中设为 true（会关闭 gpt-researcher 对私有地址的 SSRF 防护）。
WEB_RESEARCH_ALLOW_PRIVATE_URLS=false
```

   README 配置章节加同样说明（2-3 行）。

## 5. 不要改动

- 不要默认开启；不要在全局 `os.environ` 永久写入。
- 不改 `_swap_env`/`_restore_env`/锁的实现（子进程化属于 P1-15）。
- 预检结果不阻断执行，不改变 409 `preflight_failed` 的内容。
- 不在日志里输出解析到的 IP 以外的主机信息、不输出密钥。

## 6. 测试

- `test_preflight_service.py`：
  - monkeypatch `socket.getaddrinfo` 返回 `[(None, None, None, None, ("198.18.0.1", 443))]` → `RESEARCH_DNS_RESERVED_RANGE`。
  - 返回 `93.184.215.14` → `None`。
  - 抛 `OSError` → `None`。
  - 配置为 true（monkeypatch `get_settings` 返回带该字段的对象，参照文件中已有 settings 替换方式）→ `None`，且不调用 `getaddrinfo`。
- `tests/unit/test_gpt_researcher_adapter.py`（参照其中已有的假 `GPTResearcher` 写法）：用假 `GPTResearcher` 在 `conduct_research` 内记录 `os.environ.get("ALLOW_PRIVATE_URLS")`；配置 true 时为 `"true"`，结束后恢复原值；配置 false 时不被改写。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_preflight_service.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
```

再跑全量后端离线回归。

## 7. 验收清单

- [ ] 默认行为不变（配置 false、不写环境变量）。
- [ ] 配置 true 时只在研究调用期间设置 `ALLOW_PRIVATE_URLS=true`，之后恢复。
- [ ] 假 IP DNS 下执行任务时日志出现 `RESEARCH_DNS_RESERVED_RANGE` 警告，执行不被阻断。
- [ ] `.env.example`/README 说明含安全提示。
- [ ] 全量回归通过。

## 8. 回滚

回退提交即可。`Settings` 使用 `extra="ignore"`（`config.py:33`），`.env` 中残留的新变量不会报错。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-10：研究网络预检与 ALLOW_PRIVATE_URLS 配置。

1. apps/api/mo_api/config.py 增加 web_research_allow_private_urls: bool = False，附中文注释说明 SSRF 风险。
2. apps/api/mo_api/adapters/paper_research/gpt_researcher_adapter.py 在 _swap_env 交换字典（约 441-448 行）中：仅当配置为 true 时加入 "ALLOW_PRIVATE_URLS": "true"；false 时不写该键。不要改 _swap_env、_restore_env、锁。
3. apps/api/mo_api/services/preflight_service.py 增加 async def check_research_network(self) -> str | None：配置为 true 直接返回 None；否则用 asyncio.to_thread(socket.getaddrinfo, "example.com", 443, type=socket.SOCK_STREAM) 并 wait_for 5 秒；OSError/超时返回 None；任一地址在 198.18.0.0/15 或 is_private 或 is_reserved 返回 "RESEARCH_DNS_RESERVED_RANGE"。
4. apps/api/mo_api/routers/events.py 的 execute_task：git 检查之后，如果任务 permissions.allow_web_search 为真，调用该检查，有结果就 logger.warning 一条固定英文提示，不加入 preflight_errors，不阻断执行。
5. .env.example 与 README 增加 WEB_RESEARCH_ALLOW_PRIVATE_URLS=false 及中文说明（仅可信网络开启，会关闭 SSRF 防护）。
6. 测试：test_preflight_service.py 中 monkeypatch socket.getaddrinfo，覆盖保留段、公网地址、OSError、配置为 true 四种情况；在 apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py 中用假 GPTResearcher 验证 ALLOW_PRIVATE_URLS 只在调用期间设置并恢复。
7. 运行 test_preflight_service.py 与 test_gpt_researcher_adapter.py，再跑全量后端离线测试。不要默认开启，不要永久修改 os.environ。
```
