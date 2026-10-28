#!/usr/bin/env python3
"""Compare the DB (UI source of truth) with the kernel JSONL session logs.

Usage: apps/api/.venv/bin/python scripts/kernel_reconcile.py [--conversation ID ...] [--json]
Read-only: opens the configured DB and MO_KERNEL_SESSION_DIR, writes nothing.
Exit 0 when every checked session is consistent, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))


def main(argv: list[str] | None = None) -> int:
    from sqlmodel import Session

    from mo_api.kernel.session.reconcile import reconcile_conversation
    from mo_api.kernel.session.store import SessionStore
    from mo_api.storage.agent_repository import AgentRepository
    from mo_api.storage.db import get_engine

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--conversation", action="append", default=[])
    ap.add_argument("--session-dir", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    store = SessionStore(args.session_dir, fsync=False)
    ids = args.conversation or sorted(p.stem for p in store.directory.glob("*.jsonl"))
    bad = 0
    with Session(get_engine()) as session:
        repo = AgentRepository(session)
        for cid in ids:
            try:
                report = reconcile_conversation(repo, store, cid)
            except Exception as exc:  # noqa: BLE001 - e.g. JSONL for a deleted conversation
                print(f"{cid}: skipped ({type(exc).__name__}: {exc})")
                continue
            bad += not report.consistent
            if args.json:
                print(json.dumps(report.to_dict(), ensure_ascii=False))
            else:
                print(f"{cid}: {'OK' if report.consistent else 'MISMATCH'} ({len(report.turns)} turns)")
                for t in report.turns:
                    if not t.consistent:
                        print(f"  {t.turn_id}: missing={t.missing_in_jsonl} extra={t.extra_in_jsonl}")
                if report.no_session_start:
                    print(f"  no session/start: {report.no_session_start}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
