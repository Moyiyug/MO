"""Live RepoDiscovery smoke + Brief parse diagnostics.

Run from repository root:
  apps\\api\\.venv\\Scripts\\python.exe scripts\\live_repo_discovery.py
  apps\\api\\.venv\\Scripts\\python.exe scripts\\live_repo_discovery.py --diagnose-brief
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "api"))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env", override=True)

SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|github_pat_[A-Za-z0-9_]+|ghp_[A-Za-z0-9]+|"
    r"Bearer\s+\S+)",
    re.I,
)

CASES: list[dict[str, str | None]] = [
    {
        "id": "rag_template",
        "goal": "RAG 架构调研：对比 LangChain、LlamaIndex、Haystack 的工程成熟度、RAG 管道设计与静态可复现性",
        "template": "rag_framework_comparison",
        "seed": None,
    },
    {
        "id": "rag_generic",
        "goal": "调研主流 RAG 框架在私有知识库场景中的选型建议",
        "template": None,
        "seed": None,
    },
    {
        "id": "cv_detection",
        "goal": "了解机器学习图像识别领域的前沿开源算法和框架如何实现",
        "template": None,
        "seed": None,
    },
    {
        "id": "chat_agent",
        "goal": "调研聊天智能体相关框架",
        "template": None,
        "seed": None,
    },
    {
        "id": "named_yolo",
        "goal": "评估 ultralytics/ultralytics 在目标检测中的工程成熟度，并找出同类开源实现",
        "template": None,
        "seed": None,
    },
    {
        "id": "rust_async",
        "goal": "对比 Rust 异步运行时 Tokio 与 async-std 的设计与生态成熟度",
        "template": None,
        "seed": None,
    },
]


def redact(text: object, limit: int = 400) -> str:
    return SECRET_RE.sub("[REDACTED]", str(text or ""))[:limit]


def row(candidate) -> dict:
    return {
        "repo": candidate.repo_name,
        "stars": candidate.stars,
        "language": candidate.language,
        "discovered_by": candidate.discovered_by,
        "selected": candidate.selected,
        "score": round(float(candidate.relevance_score or 0), 3),
        "reason": (candidate.relevance_reason or "")[:120],
        "desc": (candidate.description or "")[:100],
    }


async def run_case(case: dict[str, str | None]) -> dict:
    from mo_api.adapters.model_gateway.gateway import get_model_gateway
    from mo_api.adapters.repo_discovery import get_repo_discovery_adapter
    from mo_api.workflows.nodes.repo_discovery import discover_candidates

    adapter = get_repo_discovery_adapter()
    gateway = get_model_gateway()
    seeds = [case["seed"]] if case.get("seed") else []
    started = time.perf_counter()
    try:
        candidates, note = await asyncio.wait_for(
            discover_candidates(
                str(case["goal"]),
                seeds,
                adapter=adapter,
                gateway=gateway,
                template=case.get("template"),
            ),
            timeout=180,
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return {
            "id": case["id"],
            "goal": case["goal"],
            "template": case.get("template"),
            "ok": True,
            "elapsed_ms": elapsed_ms,
            "note": redact(note) if note else None,
            "count": len(candidates),
            "candidates": [row(c) for c in candidates],
        }
    except Exception as exc:  # noqa: BLE001 - live report must not crash the suite
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return {
            "id": case["id"],
            "goal": case["goal"],
            "template": case.get("template"),
            "ok": False,
            "elapsed_ms": elapsed_ms,
            "error": redact(f"{type(exc).__name__}: {exc}"),
            "count": 0,
            "candidates": [],
        }


def render_markdown(results: list[dict]) -> str:
    lines = [
        "# Live RepoDiscovery 结果",
        "",
        f"cases={len(results)} ok={sum(1 for r in results if r.get('ok'))}",
        "",
    ]
    for result in results:
        lines.append(f"## {result['id']}")
        lines.append("")
        lines.append(f"- goal: {result['goal']}")
        lines.append(f"- template: {result.get('template') or '(none)'}")
        lines.append(f"- ok: {result['ok']}  elapsed_ms: {result['elapsed_ms']}")
        if result.get("note"):
            lines.append(f"- note: {result['note']}")
        if result.get("error"):
            lines.append(f"- error: {result['error']}")
        lines.append(f"- count: {result.get('count', 0)}")
        lines.append("")
        if result.get("candidates"):
            lines.append("| repo | stars | lang | by | sel | score | reason |")
            lines.append("|---|---:|---|---|---|---:|---|")
            for cand in result["candidates"]:
                reason = (cand["reason"] or "").replace("|", "/")
                lines.append(
                    f"| `{cand['repo']}` | {cand['stars']} | {cand['language'] or ''} | "
                    f"{cand['discovered_by']} | {cand['selected']} | {cand['score']} | {reason} |"
                )
            lines.append("")
    return "\n".join(lines) + "\n"


DIAGNOSE_GOALS = [
    "对比 Rust 异步运行时 Tokio 与 async-std 的设计与生态成熟度",
    "调研聊天智能体相关框架",
    "了解机器学习图像识别领域的前沿开源算法和框架如何实现",
]

_OFFICIAL_EXAMPLE = """
EXAMPLE JSON OUTPUT:
{
  "intent": "framework_comparison",
  "domain": "rust async runtime",
  "named_in_user_text": ["Tokio", "async-std"],
  "recalled": [
    {
      "brand_name": "Tokio",
      "owner_repo": "tokio-rs/tokio",
      "reason": "canonical async runtime",
      "confidence": "high"
    }
  ],
  "fill_in_queries": ["rust async runtime", "tokio async-std"]
}
"""


def _preview(text: object, limit: int = 800) -> str:
    raw = redact(text or "")
    if len(raw) > limit:
        return raw[:limit] + f"...<{len(raw) - limit} more>"
    return raw


def _parse_stages(raw: str | None) -> dict:
    out: dict = {
        "json_loads": False,
        "pydantic_ok": False,
        "json_error": None,
        "pydantic_error": None,
        "keys": None,
    }
    if not raw:
        return out
    try:
        from mo_api.workflows.nodes.repo_discovery_brief import _strip_code_fence
        from mo_api.models.repo_discovery import DiscoveryBrief

        data = json.loads(_strip_code_fence(raw))
        out["json_loads"] = True
        out["keys"] = sorted(data.keys()) if isinstance(data, dict) else type(data).__name__
        try:
            DiscoveryBrief.model_validate(data)
            out["pydantic_ok"] = True
        except Exception as exc:
            out["pydantic_error"] = redact(f"{type(exc).__name__}: {exc}", 600)
    except json.JSONDecodeError as exc:
        out["json_error"] = redact(f"{exc}", 400)
    except Exception as exc:
        out["json_error"] = redact(f"{type(exc).__name__}: {exc}", 400)
    return out


async def _litellm_probe(*, prompt: str, extra: dict) -> dict:
    import litellm
    from mo_api.adapters.model_gateway.gateway import get_model_gateway

    litellm.suppress_debug_info = True
    gateway = get_model_gateway()
    profile = gateway.select(need_json=True)
    api_key = gateway.store.resolve_api_key(profile)
    base_url = gateway.store.resolve_base_url(profile)
    kwargs: dict = {
        "model": f"{profile.provider}/{profile.model_name}",
        "messages": [{"role": "user", "content": prompt}],
        "api_key": api_key,
        "max_tokens": extra.get("max_tokens", 1024),
        "timeout": 90,
        "num_retries": 0,
        "response_format": {"type": "json_object"},
    }
    if base_url:
        kwargs["api_base"] = base_url
    if extra.get("temperature") is not None:
        kwargs["temperature"] = extra["temperature"]
    if extra.get("reasoning_effort") is not None:
        kwargs["reasoning_effort"] = extra["reasoning_effort"]
    if extra.get("thinking") is not None:
        kwargs["extra_body"] = {"thinking": extra["thinking"]}
    started = time.perf_counter()
    try:
        resp = await asyncio.to_thread(litellm.completion, **kwargs)
        latency_ms = int((time.perf_counter() - started) * 1000)
        msg = resp.choices[0].message
        content = getattr(msg, "content", None) or ""
        reasoning = getattr(msg, "reasoning_content", None) or ""
        usage = getattr(resp, "usage", None)
        usage_dump = {}
        if usage is not None:
            usage_dump = {
                "prompt": getattr(usage, "prompt_tokens", None),
                "completion": getattr(usage, "completion_tokens", None),
                "total": getattr(usage, "total_tokens", None),
                "reasoning": getattr(usage, "reasoning_tokens", None)
                or ((getattr(usage, "completion_tokens_details", None) or {}) and None),
            }
            details = getattr(usage, "completion_tokens_details", None)
            if details is not None:
                usage_dump["reasoning"] = getattr(details, "reasoning_tokens", None)
        parsed = _parse_stages(content if isinstance(content, str) else str(content))
        return {
            "ok": True,
            "profile_id": profile.id,
            "model": kwargs["model"],
            "latency_ms": latency_ms,
            "finish_reason": getattr(resp.choices[0], "finish_reason", None),
            "served_as": getattr(resp, "model", None),
            "content_len": len(str(content)),
            "reasoning_len": len(str(reasoning)),
            "content_preview": _preview(content),
            "usage": usage_dump,
            **parsed,
        }
    except Exception as exc:
        return {
            "ok": False,
            "profile_id": profile.id,
            "model": kwargs["model"],
            "error": redact(f"{type(exc).__name__}: {exc}", 500),
        }


async def diagnose_brief() -> list[dict]:
    from mo_api.adapters.model_gateway.gateway import (
        ModelCallError,
        get_model_gateway,
        reset_model_gateway_cache,
    )
    from mo_api.adapters.model_gateway.profiles import reset_profiles_cache
    from mo_api.config import get_settings
    from mo_api.workflows.nodes.repo_discovery_brief import _DISCOVERY_BRIEF_PROMPT

    get_settings.cache_clear()
    reset_profiles_cache()
    reset_model_gateway_cache()
    gateway = get_model_gateway()

    rows: list[dict] = []
    for goal in DIAGNOSE_GOALS:
        prompt = _DISCOVERY_BRIEF_PROMPT.replace("{goal}", goal)
        official_prompt = prompt + _OFFICIAL_EXAMPLE

        # Production path: same as generate_discovery_brief
        prod: dict = {"variant": "production_gateway", "goal": goal}
        try:
            profile = gateway.select(need_json=True)
            prod["profile_id"] = profile.id
            prod["reasoning_effort"] = profile.reasoning_effort
            raw = await gateway.complete(
                profile,
                [{"role": "user", "content": prompt}],
                json_mode=True,
                max_tokens=1024,
            )
            prod["gateway"] = "returned_content"
            prod["content_len"] = len(raw or "")
            prod["content_preview"] = _preview(raw)
            prod.update(_parse_stages(raw))
        except ModelCallError as exc:
            prod["gateway"] = "ModelCallError"
            prod["error_code"] = getattr(exc, "code", None)
            prod["error_kind"] = str(getattr(exc, "kind", None))
            prod["error"] = redact(str(exc), 300)
        except Exception as exc:
            prod["gateway"] = type(exc).__name__
            prod["error"] = redact(f"{type(exc).__name__}: {exc}", 400)
        rows.append(prod)

        rows.append(
            {
                "variant": "litellm_same_as_prod",
                "goal": goal,
                **(
                    await _litellm_probe(
                        prompt=prompt,
                        extra={
                            "max_tokens": 1024,
                            "temperature": 0.3,
                            "reasoning_effort": "high",
                        },
                    )
                ),
            }
        )
        rows.append(
            {
                "variant": "official_example_in_prompt",
                "goal": goal,
                **(
                    await _litellm_probe(
                        prompt=official_prompt,
                        extra={
                            "max_tokens": 1024,
                            "temperature": 0.3,
                            "reasoning_effort": "high",
                        },
                    )
                ),
            }
        )
        rows.append(
            {
                "variant": "thinking_disabled",
                "goal": goal,
                **(
                    await _litellm_probe(
                        prompt=prompt,
                        extra={
                            "max_tokens": 1024,
                            "temperature": 0.3,
                            "reasoning_effort": "none",
                            "thinking": {"type": "disabled"},
                        },
                    )
                ),
            }
        )
        rows.append(
            {
                "variant": "official_example_and_thinking_off",
                "goal": goal,
                **(
                    await _litellm_probe(
                        prompt=official_prompt,
                        extra={
                            "max_tokens": 4096,
                            "temperature": 0.3,
                            "reasoning_effort": "none",
                            "thinking": {"type": "disabled"},
                        },
                    )
                ),
            }
        )
    return rows


async def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    ds = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    print("GITHUB_TOKEN present", bool(token), "DEEPSEEK_API_KEY present", bool(ds))
    if not token or not ds:
        print("missing required keys; abort")
        return 2

    from mo_api.adapters.model_gateway.gateway import reset_model_gateway_cache
    from mo_api.adapters.model_gateway.profiles import reset_profiles_cache
    from mo_api.adapters.repo_discovery import get_repo_discovery_adapter
    from mo_api.config import get_settings

    if hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()
    reset_profiles_cache()
    reset_model_gateway_cache()
    if hasattr(get_repo_discovery_adapter, "cache_clear"):
        get_repo_discovery_adapter.cache_clear()

    settings = get_settings()
    print(
        "min_stars",
        getattr(settings, "repo_discovery_min_stars", None),
        "max_candidates",
        settings.repo_discovery_max_candidates,
        "demo_mode",
        settings.demo_mode,
        "enabled",
        settings.repo_discovery_enabled,
    )

    results: list[dict] = []
    for case in CASES:
        print("\n" + "=" * 72)
        print("CASE", case["id"])
        result = await run_case(case)
        results.append(result)
        print(json.dumps({k: v for k, v in result.items() if k != "candidates"}, ensure_ascii=False, indent=2))
        for cand in result.get("candidates") or []:
            print(
                f"  {cand['stars']:>7} {cand['discovered_by']:<14} "
                f"{'SEL' if cand['selected'] else '   '} {cand['repo']}  {cand['score']}"
            )

    out_json = ROOT / "runtime" / "live_repo_discovery.json"
    out_md = ROOT / "runtime" / "live_repo_discovery.md"
    out_json.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    out_md.write_text(render_markdown(results), encoding="utf-8")
    print("\nWROTE", out_json)
    print("WROTE", out_md)
    return 0 if all(r.get("ok") for r in results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--diagnose-brief",
        action="store_true",
        help="Classify DiscoveryBrief parse failures against DeepSeek JSON Output docs",
    )
    args = parser.parse_args()
    if args.diagnose_brief:
        ds = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        print("DEEPSEEK_API_KEY present", bool(ds))
        if not ds:
            raise SystemExit(2)

        async def _run() -> int:
            rows = await diagnose_brief()
            out = ROOT / "runtime" / "live_brief_diagnose.json"
            out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            print("WROTE", out)
            return 0

        raise SystemExit(asyncio.run(_run()))
    raise SystemExit(asyncio.run(main()))
