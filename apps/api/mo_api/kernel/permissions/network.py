"""Network destination policy (MO addition; dsh's sandbox vocabulary is file-only).

Whitelisted hosts (GitHub, HuggingFace + hf-mirror, PyPI + common CN mirrors) are
auto-allowed; any other host needs approval. Hosts are extracted from the command text
(URLs, git remotes, pip index flags). This is a policy check, not packet filtering: it is
reported as advisory enforcement.
"""

from __future__ import annotations

import re

DEFAULT_WHITELIST = (
    "github.com", "*.github.com", "githubusercontent.com", "*.githubusercontent.com",
    "codeload.github.com", "huggingface.co", "*.huggingface.co", "hf.co", "*.hf.co", "hf-mirror.com",
    "pypi.org", "*.pypi.org", "files.pythonhosted.org", "pypi.python.org",
    "pypi.tuna.tsinghua.edu.cn", "mirrors.tuna.tsinghua.edu.cn", "mirrors.aliyun.com",
    "pypi.mirrors.ustc.edu.cn", "mirrors.ustc.edu.cn", "mirrors.cloud.tencent.com",
    "repo.huaweicloud.com", "download.pytorch.org", "download-r2.pytorch.org",
    # uv managed-Python downloads (python-build-standalone): Astral mirror first (uv >= Mar 2026),
    # then github.com release -> *.githubusercontent.com (already listed).
    "releases.astral.sh",
)
_URL = re.compile(r"\b(?:https?|git|ssh)://(?:[^@/\s]+@)?([A-Za-z0-9.-]+)", re.I)
_SCP = re.compile(r"\b[\w.-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,}):")


def hosts_in(command: str) -> set[str]:
    return {h.lower().rstrip(".") for h in (*_URL.findall(command), *_SCP.findall(command))}


def host_allowed(host: str, whitelist=DEFAULT_WHITELIST) -> bool:
    host = host.lower()
    for entry in whitelist:
        if entry.startswith("*."):
            if host.endswith(entry[1:]):
                return True
        elif host == entry:
            return True
    return False


def unlisted_hosts(command: str, whitelist=DEFAULT_WHITELIST) -> list[str]:
    return sorted(h for h in hosts_in(command) if not host_allowed(h, whitelist))
