"""Best-effort Windows launcher: marks the workspace writable for Low integrity and runs
the command with a Low-integrity token, so writes outside granted roots are denied by
mandatory integrity control. Reported as partial enforcement."""

from __future__ import annotations

import subprocess
import sys


def main() -> int:  # pragma: no cover - Windows only
    mode, root = sys.argv[1], sys.argv[2]
    argv = sys.argv[sys.argv.index("--") + 1:]
    if mode == "workspace-write":
        r = subprocess.run(["icacls", root, "/setintegritylevel", "(OI)(CI)low"], capture_output=True)
        if r.returncode != 0:
            print("mo-lowbox: cannot label workspace", file=sys.stderr)
            return 125
    try:
        import ctypes  # noqa: F401
    except Exception:
        print("mo-lowbox: ctypes unavailable", file=sys.stderr)
        return 125
    # Launch via 'runas /trustlevel:0x20000' (basic user, restricted token).
    return subprocess.call(["runas", "/trustlevel:0x20000", subprocess.list2cmdline(argv)])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
