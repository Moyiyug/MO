"""Bounded local source snapshots and credential-free HTTPS checkout."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import socket
import shutil
import stat
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic, sleep, time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

_EXCLUDED_NAMES = {
    ".git", ".hg", ".svn", ".mo", ".env", ".venv", "venv", "env", "__pycache__",
    ".cache", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules",
    ".tox", ".nox", ".ssh", ".aws", ".gnupg", ".npmrc", ".netrc", "_netrc", "runtime",
    ".pypirc", ".envrc", ".git-credentials", "secrets", "credentials", "id_rsa", "id_ed25519", "credentials.json",
}
_EXCLUDED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".pt", ".pth", ".onnx", ".ckpt", ".safetensors"}
_PUBLISH_RETRY_DELAYS = (0.05, 0.1, 0.2)
_PUBLISH_ERROR = "无法保存源快照。请检查存储权限，等待文件解除占用后重试。"
_GITHUB_REPO_PATH = re.compile(r"/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+/?")
_GITHUB_FAKE_IP_V6 = ipaddress.ip_network("2001:2::/48")


class SourceError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _reject_link(info: os.stat_result) -> None:
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise SourceError("SOURCE_UNSUPPORTED", "源目录包含符号链接、联接点或其他重解析点。")


def _local_root(raw: str | Path, *, create: bool = False) -> Path:
    text = str(raw)
    if text.replace("\\", "/").startswith("//"):
        raise SourceError("SOURCE_UNSUPPORTED", "暂不支持 UNC 或设备路径。")
    path = Path(text)
    if not path.is_absolute() or ".." in path.parts:
        raise SourceError("SOURCE_INVALID", "请提供本机目录的绝对路径。")
    for item in (*reversed(path.parents), path):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if not create:
                raise
            _local_root(item.parent)
            item.mkdir(exist_ok=True)
            info = item.lstat()
        _reject_link(info)
        if not stat.S_ISDIR(info.st_mode):
            raise SourceError("SOURCE_INVALID", "指定路径不是目录。")
    return path


def _fingerprint(entries: list[dict]) -> str:
    payload = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _open_source_file(path: Path):
    """Open a file without following a substituted ancestor into another directory."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    if os.name != "nt":
        # Pin each ancestor with openat; O_NOFOLLOW on only the last file is insufficient.
        parent = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                os.close(parent)
                parent = child
            fd = os.open(path.name, flags | os.O_NOFOLLOW, dir_fd=parent)
        finally:
            os.close(parent)
    else:
        import ctypes
        from ctypes import wintypes
        import msvcrt

        fd = os.open(path, flags)
        try:
            get_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
            get_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
            get_path.restype = wintypes.DWORD
            buffer = ctypes.create_unicode_buffer(32768)
            count = get_path(msvcrt.get_osfhandle(fd), buffer, len(buffer), 0)
            actual = buffer.value.removeprefix("\\\\?\\")
            if (not count or count >= len(buffer)
                    or os.path.normcase(actual) != os.path.normcase(os.path.abspath(path))):
                raise SourceError("SOURCE_CHANGED", "源目录已变化，请重新预览。")
        except BaseException:
            os.close(fd)
            raise
    return os.fdopen(fd, "rb")


class SourceStore:
    """Preview tokens are short-lived. Imported snapshots can be reopened after restart."""

    def __init__(self, root: Path, *, max_bytes: int = 128 * 1024**2, max_files: int = 10_000) -> None:
        self.root = Path(root).absolute()
        self.max_bytes = max_bytes
        self.max_files = max_files
        self._previews: dict[str, tuple[float, Path, str]] = {}
        self._lock = Lock()

    def _scan(self, source: Path, destination: Path | None = None, *, environment: bool = False) -> dict:
        entries: list[dict] = []
        total_bytes = 0
        visited = 0
        excluded = 0
        ancestors: list[tuple[Path, os.stat_result]] = []

        def verify_ancestors() -> None:
            for directory, before in ancestors:
                latest = directory.lstat()
                _reject_link(latest)
                if not os.path.samestat(before, latest):
                    raise SourceError("SOURCE_CHANGED", "源目录已变化，请重新预览。")

        def scan_directory(directory: Path, depth: int = 0) -> None:
            nonlocal total_bytes, visited, excluded
            if depth > 64:
                raise SourceError("SOURCE_TOO_LARGE", "源目录层级超过导入限制。")
            before = directory.lstat()
            _reject_link(before)
            ancestors.append((directory, before))
            with os.scandir(directory) as items:
                verify_ancestors()
                for item in items:
                    verify_ancestors()
                    visited += 1
                    if visited > self.max_files:
                        raise SourceError("SOURCE_TOO_LARGE", "源目录条目数超过导入限制。")
                    path = Path(item.path)
                    name = item.name.lower()
                    if not environment and (name in _EXCLUDED_NAMES or name.startswith(".env.")
                            or path.suffix.lower() in _EXCLUDED_SUFFIXES):
                        excluded += 1
                        continue
                    relative = path.relative_to(source)
                    info = path.lstat()
                    if (environment and os.name != "nt" and relative.as_posix() == "lib64"
                            and stat.S_ISLNK(info.st_mode) and os.readlink(path) == "lib"):
                        # CPython creates this alias even with venv --copies. Its target
                        # is scanned independently as an ordinary directory below.
                        entries.append({"path": "lib64", "type": "link", "target": "lib"})
                        continue
                    _reject_link(info)
                    if stat.S_ISDIR(info.st_mode):
                        entries.append({"path": relative.as_posix(), "type": "directory"})
                        if destination is not None:
                            (destination / relative).mkdir()
                        scan_directory(path, depth + 1)
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
                        raise SourceError("SOURCE_UNSUPPORTED", "暂不支持硬链接或特殊文件。")
                    if total_bytes + info.st_size > self.max_bytes:
                        raise SourceError("SOURCE_TOO_LARGE", "源文件总大小超过导入限制。")
                    digest = hashlib.sha256()
                    size = 0
                    with _open_source_file(path) as stream:
                        verify_ancestors()
                        opened = os.fstat(stream.fileno())
                        if not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode):
                            raise SourceError("SOURCE_CHANGED", "源目录已变化，请重新预览。")
                        target = (destination / relative).open("xb") if destination is not None else None
                        try:
                            while chunk := stream.read(1024 * 1024):
                                size += len(chunk)
                                if total_bytes + size > self.max_bytes:
                                    raise SourceError("SOURCE_TOO_LARGE", "源文件总大小超过导入限制。")
                                digest.update(chunk)
                                if target is not None:
                                    target.write(chunk)
                        finally:
                            if target is not None:
                                target.close()
                        latest = path.lstat()
                        _reject_link(latest)
                        if (not os.path.samestat(opened, latest) or size != info.st_size
                                or latest.st_mtime_ns != info.st_mtime_ns):
                            raise SourceError("SOURCE_CHANGED", "源目录已变化，请重新预览。")
                    total_bytes += size
                    executable = bool(info.st_mode & stat.S_IXUSR)
                    if destination is not None and executable:
                        (destination / relative).chmod(0o755)
                    entries.append({"path": relative.as_posix(), "type": "file", "size": size,
                                    "sha256": digest.hexdigest(), "executable": executable})
                verify_ancestors()
            ancestors.pop()

        try:
            source = _local_root(source)
            scan_directory(source)
        except (OSError, ValueError) as exc:
            if isinstance(exc, SourceError):
                raise
            raise SourceError("SOURCE_UNREADABLE", "无法读取指定源目录或写入快照。") from exc
        entries.sort(key=lambda entry: entry["path"])
        return {"entries": entries, "entry_count": len(entries), "excluded_count": excluded,
                "total_bytes": total_bytes, "manifest_hash": _fingerprint(entries)}

    def preview(self, path: str | Path) -> dict:
        try:
            source = _local_root(path)
        except OSError as exc:
            raise SourceError("SOURCE_UNREADABLE", "无法读取指定源目录。") from exc
        if source == self.root or source in self.root.parents or self.root in source.parents:
            raise SourceError("SOURCE_INVALID", "源目录与快照存储目录必须分开。")
        result = self._scan(source)
        preview_id = uuid4().hex
        now = monotonic()
        with self._lock:
            self._previews = {key: val for key, val in self._previews.items() if val[0] > now}
            if len(self._previews) >= 128:
                self._previews.pop(next(iter(self._previews)))
            self._previews[preview_id] = (now + 15 * 60, source, result["manifest_hash"])
        return {"preview_id": preview_id, "display_name": source.name,
                "kind": "local", "repo_url": None, "commit": None, **result}

    def workspace_manifest(self, workspace: Path) -> dict:
        """Hash current source using the same exclusions as the approved import."""
        return self._scan(workspace)

    def workspace_manifest_hash(self, workspace: Path) -> str:
        return self.workspace_manifest(workspace)["manifest_hash"]

    def workspace_environment_manifest(self, workspace: Path) -> dict:
        """Fingerprint the entire workspace venv with its own bounded scan budget."""
        scanner = SourceStore(self.root, max_bytes=4 * 1024**3, max_files=100_000)
        return scanner._scan(workspace / ".venv", environment=True)

    def preview_https(self, repo_url: str) -> dict:
        repo_url = _https_url(repo_url)[0]
        previews = self.root / ".remote-previews"
        previews_identity = _local_root(previews, create=True).lstat()
        with self._lock:
            now = time()
            live = 0
            for candidate in previews.iterdir():
                if candidate.name.startswith("."):
                    continue
                if now - candidate.stat().st_mtime > 15 * 60:
                    shutil.rmtree(candidate)
                else:
                    live += 1
            if live >= 16:
                raise SourceError("SOURCE_PREVIEW_LIMIT", "待确认的远程预览过多，请稍后重试。")
        preview_id = uuid4().hex
        with TemporaryDirectory(dir=self.root, prefix=".checkout-", ignore_cleanup_errors=True) as temporary:
            checkout = Path(temporary) / "checkout"
            commit = clone_https(repo_url, checkout)
            staged = Path(temporary) / "preview"
            staged.mkdir()
            content = staged / "content"
            content.mkdir()
            result = self._scan(checkout, content)
            result.update(preview_id=preview_id, display_name=urlsplit(repo_url).path.rstrip("/").split("/")[-1],
                          kind="https", repo_url=repo_url, commit=commit)
            (staged / "manifest.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            self._publish_https_preview(staged, previews / preview_id, previews_identity)
        return result

    @staticmethod
    def _publish_https_preview(staged: Path, target: Path, parent_identity: os.stat_result) -> None:
        changed = "远程预览目录已变化，请重新预览。"
        staged_identity = None
        delays = (0, *_PUBLISH_RETRY_DELAYS) if os.name == "nt" else (0,)
        for attempt, delay in enumerate(delays):
            if delay:
                sleep(delay)
            try:
                current_staged = _local_root(staged).lstat()
                current_parent = _local_root(target.parent).lstat()
                try:
                    target.lstat()
                except FileNotFoundError:
                    pass
                else:
                    raise SourceError("SOURCE_CHANGED", changed)
            except OSError as exc:
                raise SourceError("SOURCE_CHANGED", changed) from exc
            if staged_identity is None:
                staged_identity = current_staged
            if not os.path.samestat(staged_identity, current_staged) or not os.path.samestat(parent_identity, current_parent):
                raise SourceError("SOURCE_CHANGED", changed)
            try:
                staged.rename(target)
            except OSError as exc:
                if attempt == len(delays) - 1 or getattr(exc, "winerror", None) not in {5, 32, 33}:
                    raise SourceError("SOURCE_PREVIEW_FAILED", "无法保存远程预览。请检查存储权限，等待文件解除占用后重试。") from exc
            else:
                try:
                    published = _local_root(target).lstat()
                    published_parent = target.parent.lstat()
                except OSError as exc:
                    raise SourceError("SOURCE_CHANGED", changed) from exc
                if not os.path.samestat(staged_identity, published) or not os.path.samestat(parent_identity, published_parent):
                    raise SourceError("SOURCE_CHANGED", changed)
                return

    def _existing_snapshot(self, source_id: str, manifest_hash: str) -> dict | None:
        try:
            self._snapshot(source_id).lstat()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SourceError("SOURCE_IMPORT_FAILED", _PUBLISH_ERROR) from exc
        try:
            existing = self.get(source_id)
        except SourceError as exc:
            if exc.code != "SOURCE_NOT_FOUND":
                raise
            raise SourceError("SOURCE_PREVIEW_INVALID", "已有源快照不可读，请重新预览。") from exc
        if existing.get("source_id") != source_id or existing.get("manifest_hash") != manifest_hash:
            raise SourceError("SOURCE_PREVIEW_INVALID", "预览已过期或不匹配，请重新预览。")
        return existing

    def _publish(self, staged: Path, source_id: str, manifest_hash: str) -> dict:
        target = self._snapshot(source_id)
        original_identity = None
        delays = (0, *_PUBLISH_RETRY_DELAYS) if os.name == "nt" else (0,)
        for attempt, delay in enumerate(delays):
            if delay:
                sleep(delay)
            try:
                _local_root(staged)
                current_identity = (staged.lstat(), self.root.lstat())
            except OSError as exc:
                raise SourceError("SOURCE_CHANGED", "快照暂存目录已变化，请重新预览。") from exc
            if original_identity is None:
                original_identity = current_identity
            elif not all(os.path.samestat(old, current) for old, current in zip(original_identity, current_identity)):
                raise SourceError("SOURCE_CHANGED", "快照暂存目录已变化，请重新预览。")
            if (existing := self._existing_snapshot(source_id, manifest_hash)) is not None:
                return existing
            try:
                staged.rename(target)
            except OSError as exc:
                if (existing := self._existing_snapshot(source_id, manifest_hash)) is not None:
                    return existing
                if attempt == len(delays) - 1 or getattr(exc, "winerror", None) not in {5, 32, 33}:
                    raise SourceError("SOURCE_IMPORT_FAILED", _PUBLISH_ERROR) from exc
            else:
                try:
                    published_identity = target.lstat()
                except OSError as exc:
                    raise SourceError("SOURCE_CHANGED", "源快照发布后已变化，请重新预览。") from exc
                published = self._existing_snapshot(source_id, manifest_hash)
                if published is None or not os.path.samestat(original_identity[0], published_identity):
                    raise SourceError("SOURCE_CHANGED", "源快照发布后已变化，请重新预览。")
                return published

    def _import_https(self, preview_id: str, manifest_hash: str) -> dict:
        if not self._valid_id(preview_id):
            raise SourceError("SOURCE_PREVIEW_INVALID", "预览已过期或不匹配，请重新预览。")
        preview = self.root / ".remote-previews" / preview_id
        try:
            _local_root(preview)
            if time() - preview.stat().st_mtime > 15 * 60:
                raise ValueError
            with _open_source_file(preview / "manifest.json") as stream:
                manifest = json.loads(stream.read().decode("utf-8"))
            if manifest["manifest_hash"] != manifest_hash:
                raise ValueError
        except (OSError, ValueError, KeyError) as exc:
            raise SourceError("SOURCE_PREVIEW_INVALID", "预览已过期或不匹配，请重新预览。") from exc
        source_id = preview_id
        _local_root(self.root)
        with TemporaryDirectory(dir=self.root, prefix=".import-", ignore_cleanup_errors=True) as temporary:
            staged = Path(temporary) / "snapshot"
            staged.mkdir()
            content = staged / "content"
            content.mkdir()
            result = self._scan(preview / "content", content)
            if result["manifest_hash"] != manifest_hash:
                raise SourceError("SOURCE_CHANGED", "远程预览快照校验失败，请重新预览。")
            manifest.pop("preview_id")
            manifest["source_id"] = source_id
            (staged / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            return self._publish(staged, source_id, manifest_hash)

    def import_source(self, preview_id: str, manifest_hash: str) -> dict:
        if not self._valid_id(preview_id):
            raise SourceError("SOURCE_PREVIEW_INVALID", "预览已过期或不匹配，请重新预览。")
        if (existing := self._existing_snapshot(preview_id, manifest_hash)) is not None:
            return existing
        with self._lock:
            preview = self._previews.get(preview_id)
        if preview is None:
            if (existing := self._existing_snapshot(preview_id, manifest_hash)) is not None:
                return existing
            return self._import_https(preview_id, manifest_hash)
        if preview[0] <= monotonic() or preview[2] != manifest_hash:
            raise SourceError("SOURCE_PREVIEW_INVALID", "预览已过期或不匹配，请重新预览。")
        _, source, expected = preview
        try:
            _local_root(self.root, create=True)
        except OSError as exc:
            raise SourceError("SOURCE_IMPORT_FAILED", _PUBLISH_ERROR) from exc
        source_id = preview_id
        with TemporaryDirectory(dir=self.root, prefix=".import-", ignore_cleanup_errors=True) as temporary:
            staged = Path(temporary) / "snapshot"
            staged.mkdir()
            content = staged / "content"
            content.mkdir()
            result = self._scan(source, content)
            if result["manifest_hash"] != expected:
                raise SourceError("SOURCE_CHANGED", "源目录已变化，请重新预览。")
            result.update(source_id=source_id, display_name=source.name, kind="local", repo_url=None, commit=None)
            (staged / "manifest.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            result = self._publish(staged, source_id, manifest_hash)
        with self._lock:
            self._previews.pop(preview_id, None)
        return result

    @staticmethod
    def _valid_id(value: str) -> bool:
        try:
            return UUID(hex=value).hex == value
        except (ValueError, AttributeError, TypeError):
            return False

    def _snapshot(self, source_id: str) -> Path:
        if self._valid_id(source_id):
            return self.root / source_id
        raise SourceError("SOURCE_NOT_FOUND", "未找到源快照。")

    def get(self, source_id: str) -> dict:
        path = self._snapshot(source_id) / "manifest.json"
        try:
            _local_root(path.parent)
            info = path.lstat()
            _reject_link(info)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise SourceError("SOURCE_UNSUPPORTED", "源快照清单不是普通文件。")
            with _open_source_file(path) as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    raise SourceError("SOURCE_CHANGED", "源快照清单已变化，请重新预览。")
                manifest = json.loads(stream.read().decode("utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError
            return manifest
        except SourceError:
            raise
        except (OSError, ValueError) as exc:
            raise SourceError("SOURCE_NOT_FOUND", "未找到可读取的源快照。") from exc

    def verify_snapshot(self, source_id: str) -> dict:
        manifest = self.get(source_id)
        scanned = self._scan(self._snapshot(source_id) / "content")
        if scanned["manifest_hash"] != manifest["manifest_hash"] or scanned["entries"] != manifest["entries"]:
            raise SourceError("SOURCE_CHANGED", "源快照校验失败，请重新导入。")
        return manifest

    def read_design_excerpt(self, source_id: str, entry: dict, start: int | None, end: int | None) -> str | None:
        limit = 64 * 1024
        if entry["type"] != "file" or entry["size"] > limit:
            return None
        name = entry["path"]
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or ":" in name or "\\" in name:
            return None
        try:
            path = self._snapshot(source_id) / "content" / Path(*relative.parts)
            _local_root(path.parent)
            info = path.lstat()
            _reject_link(info)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return None
            with _open_source_file(path) as stream:
                opened = os.fstat(stream.fileno())
                if not os.path.samestat(info, opened):
                    return None
                data = stream.read(limit + 1)
            if len(data) > limit or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                return None
            text = data.decode("utf-8-sig")
            if start is None:
                return text
            lines = text.splitlines()
            return "\n".join(lines[start - 1:end]) if end is not None and end <= len(lines) else None
        except (OSError, ValueError):
            return None

    def copy_to(self, source_id: str, destination: Path) -> Path:
        snapshot = self._snapshot(source_id)
        manifest = self.get(source_id)
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent, prefix=".source-") as temporary:
            staged = Path(temporary) / "content"
            staged.mkdir()
            copied = self._scan(snapshot / "content", staged)
            if copied["manifest_hash"] != manifest["manifest_hash"]:
                raise SourceError("SOURCE_CHANGED", "源快照校验失败，请重新导入。")
            if destination.exists() or destination.is_symlink():
                raise SourceError("SOURCE_DESTINATION_EXISTS", "运行目录已存在。")
            staged.rename(destination)
        return destination


def _https_url(url: str) -> tuple[str, str, int]:
    from ..services.notebook_ingest import SourceIngestError, validate_url_shape

    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment or any(c.isspace() or ord(c) < 32 for c in url)
                or "\\" in url or not parts.path or parts.path == "/"):
            raise SourceError("REPO_URL_INVALID", "请输入不含凭据的 HTTPS 仓库地址。")
        host, port = validate_url_shape(url)
        if not host.isascii() or "." not in host.rstrip(".") or "%" in host:
            raise SourceError("REPO_URL_INVALID", "请输入有效的公网域名。")
        return url, host, port
    except SourceIngestError as exc:
        raise SourceError(exc.code, "无法安全访问指定的 HTTPS 仓库地址。") from exc
    except ValueError as exc:
        if isinstance(exc, SourceError):
            raise
        raise SourceError("REPO_URL_INVALID", "HTTPS 仓库地址格式无效。") from exc


async def _pinned_addresses(host: str, port: int, *, allow_fake_ip: bool) -> list[str]:
    from ..services import network_config
    from ..services.notebook_ingest import _is_public_ip

    loop = asyncio.get_running_loop()
    rows = await asyncio.wait_for(loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout=5)
    addresses = sorted({row[4][0] for row in rows})
    if addresses and all(_is_public_ip(address) for address in addresses):
        return addresses
    # Do not treat private IPv4 or IPv6 ULA networks as Git destinations.
    if allow_fake_ip and addresses and all(
        _is_public_ip(address)
        or (
            not network_config.is_always_blocked(address)
            and (ipaddress.ip_address(address) in network_config.FAKE_IP_NET
                 or ipaddress.ip_address(address) in _GITHUB_FAKE_IP_V6)
        )
        for address in addresses
    ):
        return addresses
    raise SourceError("URL_BLOCKED", "HTTPS 仓库必须解析到公网地址。若使用代理，请核对 MO 的网络设置或改用本机目录。")


def clone_https(url: str, destination: Path) -> str:
    """Checkout a public HTTPS repository without redirects or recursive submodules."""
    from ..services import network_config

    url, host, port = _https_url(url)
    parts = urlsplit(url)
    github_repo = (
        host == "github.com" and port == 443
        and parts.netloc.lower() in {"github.com", "github.com:443"}
        and _GITHUB_REPO_PATH.fullmatch(parts.path) is not None
        and parts.path.rstrip("/").rsplit("/", 1)[-1] not in {".", ".."}
    )
    prefs = network_config.current()
    proxy = network_config.effective_proxy(prefs) if github_repo else None
    try:
        addresses = asyncio.run(_pinned_addresses(
            host, port,
            allow_fake_ip=github_repo and prefs.mode != "direct" and network_config.trust_fake_ip(prefs),
        ))
    except (OSError, TimeoutError) as exc:
        raise SourceError("URL_UNREACHABLE", "无法解析 HTTPS 仓库地址。") from exc
    git = shutil.which("git")
    if git is None:
        raise SourceError("GIT_MISSING", "本机没有 git。")
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("GIT_", "GCM_")) and not key.upper().endswith("_PROXY")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ALLOW_PROTOCOL="https", GIT_LFS_SKIP_SMUDGE="1",
               GIT_CEILING_DIRECTORIES=str(destination.parent.absolute()))
    pinned = ",".join(f"[{address}]" if ":" in address else address for address in addresses)
    command = [git, "-c", "http.followRedirects=false", "-c", "http.sslVerify=true",
               "-c", "credential.helper=", "-c", "core.hooksPath=" + os.devnull]
    if proxy:
        # The configured proxy may resolve the destination itself. Only the
        # canonical GitHub origin can use it, with TLS verification and no redirects.
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.proxy", GIT_CONFIG_VALUE_0=proxy)
    else:
        command += ["-c", f"http.curloptResolve={host}:{port}:{pinned}"]
    git_options = {"cwd": destination.parent, "capture_output": True, "check": True, "env": env}
    try:
        if not proxy:
            config = subprocess.run([git, "help", "-c"], timeout=5, **git_options)
            if b"http.curloptResolve" not in config.stdout.splitlines():
                raise SourceError("GIT_TOO_OLD", "当前 Git 版本缺少安全 HTTPS 传输能力。")
        subprocess.run([*command, "clone", "--depth", "1", "--no-recurse-submodules", "--",
                        url, str(destination.absolute())], timeout=110, **git_options)
        head = subprocess.run([*command, "-C", str(destination.absolute()), "rev-parse", "HEAD"],
                              timeout=5, **git_options)
    except subprocess.TimeoutExpired as exc:
        raise SourceError("CLONE_TIMEOUT", "获取 HTTPS 仓库超时，请检查代理连接后重试。") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise SourceError("CLONE_FAILED", "HTTPS 仓库克隆失败，请核对地址和网络。") from exc
    return head.stdout.decode("ascii").strip()
