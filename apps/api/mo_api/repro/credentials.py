"""Secret answers (HF token, API keys, server passwords) → OS keychain; the DB, logs and the
model only ever see a reference ``cred:<name>``. Values are injected into one command's
environment at run time and redacted from its output.

Backend: ``keyring`` (Windows Credential Manager / macOS Keychain / Secret Service) when
importable, else an in-process store (lost on restart — reported as ``backend: memory``)."""

from __future__ import annotations

import re
import threading

SERVICE = "mo-repro"
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class CredentialStore:
    def __init__(self) -> None:
        self._mem: dict[str, str] = {}
        self._lock = threading.Lock()
        try:
            import keyring  # type: ignore

            keyring.get_keyring()
            self._kr = keyring
            self.backend = "keyring"
        except Exception:  # noqa: BLE001
            self._kr = None
            self.backend = "memory"

    @staticmethod
    def ref(name: str) -> str:
        return f"cred:{name}"

    def put(self, name: str, value: str) -> str:
        if not _NAME.match(name):
            raise ValueError("credential name must be [A-Za-z0-9_.-]{1,64}")
        if self._kr is not None:
            try:
                self._kr.set_password(SERVICE, name, value)
                return self.ref(name)
            except Exception:  # noqa: BLE001 - fall back to memory
                pass
        with self._lock:
            self._mem[name] = value
        return self.ref(name)

    def get(self, ref_or_name: str) -> str | None:
        name = ref_or_name.removeprefix("cred:")
        if self._kr is not None:
            try:
                val = self._kr.get_password(SERVICE, name)
                if val is not None:
                    return val
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            return self._mem.get(name)

    def has(self, ref_or_name: str) -> bool:
        return self.get(ref_or_name) is not None


def redact(text: str, secrets: list[str]) -> str:
    for s in secrets:
        if s and len(s) >= 4:
            text = text.replace(s, "***")
    return text


_store: CredentialStore | None = None


def get_credentials() -> CredentialStore:
    global _store
    if _store is None:
        _store = CredentialStore()
    return _store
