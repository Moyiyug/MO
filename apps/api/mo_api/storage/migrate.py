"""python -m mo_api.storage.migrate {upgrade,current,stamp-baseline}"""

from __future__ import annotations

import argparse


def main(argv: list[str] | None = None) -> int:
    from .db import _legacy_upgrade, adopt_legacy_database, get_engine
    from .migrations import current_revision, head_revision, stamp_baseline, upgrade_to_head

    parser = argparse.ArgumentParser(prog="mo_api.storage.migrate")
    parser.add_argument("action", choices=["upgrade", "current", "stamp-baseline"])
    args = parser.parse_args(argv)
    engine = get_engine()
    if args.action == "current":
        print(f"current={current_revision(engine)} head={head_revision(engine)}")
    elif args.action == "upgrade":
        if adopt_legacy_database(engine):
            print(f"stamped legacy database at {current_revision(engine)}")
        upgrade_to_head(engine)
        print(f"upgraded to {head_revision(engine)}")
    else:
        _legacy_upgrade(engine)
        stamp_baseline(engine)
        print("stamped baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
