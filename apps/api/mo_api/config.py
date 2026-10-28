"""应用配置。

所有配置来自环境变量 / .env，绝不在源码中硬编码密钥。
所有相对路径默认值均基于项目根目录解析，与 CWD 无关。
参见 docs/context/MO_Backend.md §3。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录：本文件位于 apps/api/mo_api/config.py，向上 4 层即为仓库根
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent

REPO_INGEST_CLONE_TIMEOUT_DEFAULT = 150
REPO_INGEST_CLONE_TIMEOUT_MIN = 30
REPO_INGEST_CLONE_TIMEOUT_MAX = 600

# Names present in gpt-researcher 0.16.1 get_retriever. Empty means upstream default.
_WEB_SEARCH_RETRIEVERS = frozenset(
    {
        "tavily",
        "duckduckgo",
        "searx",
        "arxiv",
        "semantic_scholar",
        "bing",
        "google",
        "serper",
        "serpapi",
        "searchapi",
        "brave",
        "exa",
    }
)


def _root(rel: str) -> str:
    """将 ./ 开头的相对路径转为基于项目根的绝对路径."""
    if rel.startswith("./"):
        return str(_PROJECT_ROOT / rel[2:])
    return rel


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 应用基础
    app_env: str = "dev"
    api_base_url: str = "http://localhost:8000"

    # CORS：允许的前端来源（逗号分隔）
    cors_allow_origins: str = "http://localhost:5173"
    # CORS 正则：开发环境允许本机任意端口（Vite 端口漂移，如 5173→5174）
    # 生产环境可通过 env 置空以收紧来源
    cors_allow_origin_regex: str = r"https?://(localhost|127\.0\.0\.1)(:\d+)?"

    # 存储（默认值经 _root() 基于项目根解析）
    database_url: str = "sqlite:///./runtime/mo.db"
    # 生产建议设为 false，并在发布流程中显式执行
    # python -m mo_api.storage.migrate upgrade
    db_auto_upgrade: bool = True
    # Daily VACUUM INTO snapshot of the SQLite DB; empty dir = "<db dir>/backups"; keep 0 = off.
    db_backup_dir: str = ""
    db_backup_keep: int = 7
    checkpoint_db_path: str = "./runtime/mo_checkpoints.db"
    execute_checkpoint_db_path: str = "./runtime/mo_execute_checkpoints.db"
    chroma_index_dir: str = "./runtime/indexes"
    paper_index_dir: str = "./runtime/indexes/paper"
    # paper-qa 是否联网查询论文元数据（Semantic Scholar/Crossref）。默认关闭，避免 429 限流。
    paperqa_use_doc_details: bool = False
    # PaperQA embeddings: Qwen text-embedding over DashScope compatible mode
    # (needs QWEN_API_KEY; falls back to sparse keyword retrieval without it).
    paperqa_embedding_model: str = "text-embedding-v4"
    paperqa_embedding_dimension: int = Field(default=1024, ge=64, le=2048)
    paperqa_evidence_k: int = Field(default=12, ge=2, le=40)
    paperqa_answer_max_sources: int = Field(default=6, ge=1, le=20)
    # 补论文证据: when the agent asks a gap question, PaperQA reads the top full-text scout papers.
    paperqa_gap_deep_read: bool = True
    paperqa_gap_top_n: int = Field(default=2, ge=1, le=4)
    paperqa_scout_original_read: bool = True  # PaperQA-read the scout's repo-own paper (results tables)
    web_search_retriever: str = ""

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

    # 仅在本机代理把公网域名解析到保留段（如 198.18.0.0/15）时开启。
    # 开启后 gpt-researcher 不再拒绝私有/保留地址，存在 SSRF 风险，只在可信网络使用。
    web_research_allow_private_urls: bool = False
    web_research_isolated_worker: bool = False
    web_research_worker_timeout_seconds: int = Field(default=900, ge=30, le=3600)
    runtime_dir: str = "./runtime"

    # RepoDiscovery（F-015：GitHub Search API 自动发现热门相关仓库）
    repo_discovery_enabled: bool = True
    github_api_base_url: str = "https://api.github.com"
    # 仅存放环境变量名（token 本身从 env 读取，绝不硬编码）
    github_token_env: str = "GITHUB_TOKEN"
    repo_discovery_max_candidates: int = 15
    repo_discovery_per_query: int = 5
    repo_discovery_timeout_seconds: int = 15
    # Hard floor for auto-discovered candidates. 0 disables the qualifier.
    # User-provided seed URLs are not filtered by this value.
    repo_discovery_min_stars: int = Field(default=200, ge=0)

    # RepoIngest（gitingest）
    repo_ingest_max_bytes: int = Field(
        default=50_000_000, ge=1, le=200_000_000
    )
    repo_ingest_exclude_patterns: str = (
        ".git,.env,node_modules,venv,__pycache__,*.pyc,*.bin,*.png,*.jpg"
    )
    repo_ingest_include_patterns: str = ""
    # 索引策略。默认 full；tiered 只作为显式试验，不截断必需材料。
    repo_index_policy: Literal["full", "tiered"] = "full"
    # 默认不向量化 tests/docs/examples/benchmarks/vendor/生成物/大数据文件。
    repo_index_skip_low_value: bool = True
    # 嵌入缓存：global 跨任务共享（runtime/cache/embeddings.sqlite3），task 为每任务独立。
    embedding_cache_scope: Literal["global", "task"] = "global"
    # 本地嵌入线程数。0 = 自动（核数的一半，至少 1）。
    embedding_threads: int = Field(default=0, ge=0, le=64)
    # 文档嵌入线程的 nice 值（0 = 不调整）。
    embedding_nice: int = Field(default=10, ge=0, le=19)
    embedding_cache_max_mb: int = Field(default=512, ge=16)
    # 仓库检索方式。search_first（默认）：摄取时只做本地关键词哈希向量（不跑神经模型），
    # 查询时 BM25 + 符号/路径索引先缩小候选，再只对候选按需嵌入重排。dense：旧行为，摄取时嵌入全部块。
    repo_retrieval_mode: Literal["search_first", "dense"] = "search_first"
    # search_first 查询时是否用稠密模型重排候选（关键词已足够时仍会跳过）。
    repo_retrieval_dense_rerank: bool = True
    repo_retrieval_candidates: int = Field(default=40, ge=5, le=400)
    # search_first 摄取的估算速率（秒/块），用于预算门；哈希向量远快于神经嵌入。
    repo_index_lexical_seconds_per_chunk: float = Field(default=0.002, gt=0)
    # 稠密嵌入来源。cloud 需显式开启：被嵌入的代码块文本会发送到该服务（离开本机）。
    repo_embedding_provider: Literal["local", "cloud"] = "local"
    repo_cloud_embedding_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    repo_cloud_embedding_model: str = "text-embedding-v4"
    repo_cloud_embedding_api_key_env: str = "QWEN_API_KEY"
    repo_cloud_embedding_dimensions: int = Field(default=1024, ge=64, le=4096)
    # tiered 的每仓软预算。必需层放不下时回退完整索引或审批。
    repo_index_max_chunks_per_repo: int = Field(default=5000, ge=1)
    # 每仓 BudgetGrant 的基础批准秒数。full、tiered 和完整回退都读本仓额度。
    repo_index_approved_seconds: float = Field(default=180, ge=1)
    # 估算速率。估算超过该仓剩余批准秒数时先 interrupt。
    repo_index_seconds_per_chunk: float = Field(default=0.05, gt=0)
    # 同时在途的仓库数。代码默认 1。clone / embedding / index 写仍各为单通道。
    repo_ingest_max_inflight: int = Field(default=1, ge=1, le=3)
    # 在途 digest 的 UTF-8 字节预算。单个超预算 digest 独占通道。
    repo_ingest_max_buffer_bytes: int = Field(default=67_108_864, ge=1_048_576)
    # 建卡模型请求并发。不随仓库在途数自动升高，也不增加付费重试。
    repo_card_concurrency: int = Field(default=1, ge=1, le=3)
    # 单次 Git 克隆等待。替换 gitingest 写死的 60 秒；应小于 worker 总预算。
    repo_ingest_clone_timeout_seconds: int = Field(
        default=REPO_INGEST_CLONE_TIMEOUT_DEFAULT,
        ge=REPO_INGEST_CLONE_TIMEOUT_MIN,
        le=REPO_INGEST_CLONE_TIMEOUT_MAX,
    )
    # 隔离 worker 的总预算秒数，还受任务剩余时间限制。
    repo_ingest_worker_timeout_seconds: int = Field(default=180, ge=30, le=600)
    # 可选的克隆批准秒数。设置后克隆截止时间取它和 worker 超时里更小的一个。
    # 索引批准秒数不占用这条克隆额度。
    repo_ingest_approved_clone_seconds: float | None = None

    # 模型 profile 表路径（M5 ModelGateway 使用，此处仅声明）
    model_profiles_path: str = "./apps/api/model_profiles.json"
    # F-012 角色槽：值为 model_profiles.json 中的 profile id（非上游模型名）
    model_role_thinking: str = "deepseek-flash"
    model_role_fast: str = "deepseek-flash"
    model_role_vision: str = "deepseek-vision"
    model_role_embedding: str = "qwen-embedding-vision-flash"
    model_call_timeout_seconds: int = 30
    model_call_max_retries: int = 2
    report_narrative_concurrency: int = Field(default=3, ge=1, le=8)
    report_outline_max_attempts: int = Field(default=3, ge=1, le=3)
    # New report operations only. Resume keeps the persisted manifest version.
    report_reader_contract_mode: Literal["legacy", "shadow", "v2"] = "legacy"
    report_evidence_gate_mode: Literal["legacy", "shadow", "enforce"] = "enforce"
    report_gap_publication_enabled: bool = True    # D6 已确认；false = 运维紧急关闭带缺口发布
    report_gap_ratio_default: float = Field(default=0.35, ge=0.0, le=0.8)
    report_gap_ratio_by_template: dict[str, float] = Field(default_factory=dict)  # JSON，覆盖 GAP_RATIO_BY_TEMPLATE
    report_claim_stance_judge: Literal["grounding", "llm"] = "llm"  # P1-18 c4：2026-10-11 真实验证后默认 DeepSeek
    report_claim_stance_max_pairs: int = Field(default=64, ge=1, le=64)
    report_section_write_contract: Literal["bindings", "prose_then_ids"] = "prose_then_ids"  # P1-20
    report_critical_claim_rewrite: Literal["off", "on"] = "on"  # enforce：关键论断未支持时一轮付费定点改写
    report_packet_max_claims: int = Field(default=4, ge=1, le=8)  # 每章证据包最多结论数（含大纲必选）
    report_packet_max_evidence_per_claim: int = Field(default=4, ge=1, le=8)
    report_method_comparison_table: Literal["off", "on"] = "on"  # P1-22 c4：2026-10-11 真实验证后默认开启
    # 2026-10-12 先写后引（write_first）。legacy = 旧的写时绑定 + 多轮复审/重写流程，仅作回退。
    # slot = 2026-10-12 混合方案：服务器定内容骨架，模型只负责措辞（P4 付费验证通过前不设为默认）。
    report_flow: Literal["slot", "write_first", "legacy"] = "slot"  # 2026-10-12 P4 复验通过后切为默认；write_first/legacy 仍可用
    # 报告各阶段共用一段稳定前缀（系统说明 + 研究资料），阶段说明放在其后（DeepSeek 前缀缓存）
    report_shared_prefix: bool = True
    # DeepSeek beta strict tool calling for report JSON (schema enforced by the provider);
    # falls back to json_object when the beta endpoint rejects the request.
    model_strict_tools: bool = True
    report_slot_max_calls: int = Field(default=18, ge=0, le=40)  # slot 流程每份报告付费调用硬上限
    report_final_polish: bool = True  # 终稿润色：一次调用，服务端核对数字/名词，不过关保留原句
    report_slot_verbalize: Literal["llm", "template"] = "llm"  # template = 纯模板，零模型调用（P0）
    report_slot_benchmark_backfill: bool = False  # 外部基准站补数（国内可能无法访问）：默认关闭
    report_slot_benchmark_timeout_s: float = Field(default=3.0, gt=0, le=15)
    report_slot_benchmark_urls: list[str] = Field(default_factory=list)
    # P4 仓库机制解读（默认关闭；见 docs/maintenance/2026-10-12-repo-workflow-explainer-design.md §6）
    mechanism_explainer: bool = False
    mechanism_max_repos: int = Field(default=2, ge=1, le=2)
    mechanism_max_paths: int = Field(default=2, ge=1, le=3)
    mechanism_max_files: int = Field(default=18, ge=1, le=40)
    mechanism_max_functions: int = Field(default=14, ge=1, le=24)
    mechanism_max_steps_per_path: int = Field(default=8, ge=2, le=12)
    mechanism_trace_depth: int = Field(default=6, ge=1, le=8)
    mechanism_max_calls: int = Field(default=6, ge=0, le=12)
    mechanism_signature_map_tokens: int = Field(default=2000, ge=200, le=4000)
    mechanism_snippet_chars: int = Field(default=2400, ge=400, le=6000)
    mechanism_entry_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)
    mechanism_export_mermaid: bool = False  # 导出图注后附 mermaid 文本；默认关闭
    # 笔记本网页来源：仅当部署在 fake-ip DNS 代理之后（所有域名都解析到 198.18.0.0/15）时开启。
    # 只对“域名”请求放行该基准测试网段，字面量 IP 仍被拦截；默认关闭。
    notebook_url_trust_fake_ip: bool = False
    # P5 论文调研（默认关闭；见 docs/maintenance/2026-10-14-paper-research-design.md §6）
    paper_scout: bool = False
    paper_scout_sources: list[str] = Field(
        default_factory=lambda: ["arxiv", "openalex", "semantic_scholar", "crossref"]
    )
    paper_scout_max_repos: int = Field(default=2, ge=1, le=4)
    paper_scout_max_papers_per_repo: int = Field(default=4, ge=1, le=8)
    paper_scout_max_papers_total: int = Field(default=8, ge=1, le=16)
    paper_scout_max_calls: int = Field(default=9, ge=0, le=30)
    paper_scout_http_timeout_s: float = Field(default=12, gt=0, le=120)
    paper_scout_probe_timeout_s: float = Field(default=5, gt=0, le=60)
    paper_scout_max_requests: int = Field(default=60, ge=1, le=500)
    paper_scout_citation_fanout: int = Field(default=50, ge=1, le=200)
    paper_scout_fulltext_chars: int = Field(default=24000, ge=1000, le=200_000)
    paper_scout_card_input_chars: int = Field(default=9000, ge=500, le=50_000)
    paper_scout_min_score: float = Field(default=0.45, ge=0.0, le=1.0)
    paper_scout_contact_email: str = ""
    # 全文回退链：arXiv 各域名共用 1 次/3 秒；可选镜像默认留空
    # （xxx.itp.ac.cn 在开发机不可达，用户网络未测试，需要时可手动加入）。
    paper_scout_pdf_mirrors: list[str] = Field(
        default_factory=lambda: ["arxiv.org", "export.arxiv.org", "cn.arxiv.org"]
    )
    paper_scout_html_mirrors: list[str] = Field(default_factory=lambda: ["arxiv.org", "ar5iv.labs.arxiv.org"])
    paper_scout_optional_mirrors: list[str] = Field(default_factory=list)
    paper_scout_fulltext_host_gap_s: float = Field(default=1.0, ge=0.0, le=30)
    paper_scout_read_top_n: int = Field(default=6, ge=1, le=12)
    paper_scout_min_good_papers: int = Field(default=2, ge=1, le=8)
    paper_scout_embed_keep_ratio: float = Field(default=0.6, gt=0.0, le=1.0)
    # 可选 key：只从环境读取，不进入路径白名单、日志或前端序列化。
    semantic_scholar_api_key: str = ""
    openalex_api_key: str = ""
    report_write_first_max_calls: int = Field(default=16, ge=4, le=40)  # 每份报告付费调用硬上限（不含命中缓存）
    report_write_first_min_support_rate: float = Field(default=0.5, ge=0.0, le=1.0)  # 发布前支持率下限
    report_benchmark_search_max_queries: int = Field(default=2, ge=0, le=4)  # 定向跑分检索最多查询数
    run_agent_live_model_tests: bool = Field(
        default=False, validation_alias="MO_RUN_AGENT_LIVE_MODEL_TESTS"
    )

    # 权限默认值（保守）
    default_allow_web_search: bool = False
    default_allow_repo_clone: bool = True
    default_allow_smoke_test: bool = False
    default_allow_dependency_install: bool = False

    # DemoMode（F-014）
    demo_mode: bool = False

    # Sandbox（R-004，默认关闭）
    sandbox_enabled: bool = False
    sandbox_command_whitelist: str = (
        "pytest,python -m pytest,python -m pytest .,python --version,pip --version,"
        "npm test,node --version,npm --version"
    )
    sandbox_timeout_seconds: int = 120
    sandbox_workdir_base: str = "./runtime/repos"

    # 报告恢复决策令牌的 HMAC 密钥。空则进程内随机生成，重启后旧令牌失效；多进程部署必须显式设置。
    decision_token_secret: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]

    @property
    def sandbox_whitelist_entries(self) -> list[str]:
        return [
            e.strip()
            for e in self.sandbox_command_whitelist.split(",")
            if e.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    # 将相对路径默认值转为基于项目根的绝对路径（FIX-1）
    for field in (
        "database_url",
        "checkpoint_db_path",
        "execute_checkpoint_db_path",
        "chroma_index_dir",
        "paper_index_dir",
        "runtime_dir",
        "model_profiles_path",
        "sandbox_workdir_base",
    ):
        val = getattr(settings, field)
        if val.startswith("sqlite:///./"):
            # sqlite:///./runtime/mo.db → sqlite:///<root>/runtime/mo.db
            object.__setattr__(
                settings, field,
                "sqlite:///" + _root(val[10:]),
            )
        elif val and val.startswith("./"):
            object.__setattr__(settings, field, _root(val))
    return settings
