"""Deterministic check for lens-queue-v1. It does not call a model."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIRED = {
    "README.md": "有界队列用于控制内存。队列满时拒绝新项。调用方决定是否重试。",
    "queue.py": "return False",
    "worker.py": 'return "idle"',
    "config.py": "value = 32",
}
ABSENT = ("线程锁", "跨进程", "性能基准", "持久化", "exactly-once", "exactly_once")


def main() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    if manifest["fixture"] != "lens-queue-v1" or manifest["version"] != 1:
        raise SystemExit("manifest identity drifted")
    files = {path.name: path.read_text(encoding="utf-8").splitlines() for path in ROOT.iterdir() if path.suffix in {".py", ".md"} and path.name != "check_manifest.py"}
    for fact in manifest["facts"]:
        body = files[fact["file"]]
        snippet = "\n".join(body[line - 1] for line in fact["lines"])
        if fact["file"] == "README.md" and REQUIRED["README.md"] not in snippet:
            raise SystemExit("README fact is not on the recorded lines")
        if fact["file"] == "queue.py" and "push" in fact["fact"] and "return False" not in snippet:
            raise SystemExit("push fact is not on the recorded lines")
        if fact["file"] == "queue.py" and "pop" in fact["fact"] and "popleft" not in snippet:
            raise SystemExit("pop fact is not on the recorded lines")
        if fact["file"] == "worker.py" and "pop(" not in snippet:
            raise SystemExit("run_tick fact is not on the recorded lines")
        if fact["file"] == "config.py" and "32" not in snippet:
            raise SystemExit("capacity fact is not on the recorded lines")
    blob = "\n".join("\n".join(lines) for lines in files.values())
    for word in ABSENT:
        if word in blob:
            raise SystemExit(f"forbidden material present: {word}")
    if "return True" not in files["queue.py"][9]:
        raise SystemExit("push success return moved")
    if files["worker.py"][6] != '        return "idle"':
        raise SystemExit("idle return moved")
    if files["worker.py"][8] != '    return "done"':
        raise SystemExit("done return moved")
    print("lens-queue-v1 manifest version 1 matches the files")


if __name__ == "__main__":
    main()
