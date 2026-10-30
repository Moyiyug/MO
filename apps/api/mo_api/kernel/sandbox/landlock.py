"""Linux Landlock backend (fallback when bwrap is unusable, e.g. user namespaces disabled).

The launcher (``python -m mo_api.kernel.sandbox.landlock``) restricts itself with Landlock
write rights limited to the granted roots, then ``exec``s the child. Reads are not
restricted (same as the bwrap backend). ABI < 3 leaves truncate (and < 2 cross-dir
rename/link "refer") ungoverned → enforcement ``partial``. Launcher contract (dsh
post-mortem 0004): fatal lines start ``mo-landlock:`` and exit 125 without running the
child; the partial notice is one exact informational line and the child still runs."""

from __future__ import annotations

import ctypes
import os
import sys
from typing import Sequence

from .platform import landlock_abi
from .policy import SandboxPolicy
from .seam import ConfinedArgv, RunnerFailureRule

NOTICE = "mo-landlock: partial enforcement (older Landlock ABI)"
DENIALS = ("permission denied",)
RUNNER_RULES = (RunnerFailureRule(fatal_signatures=("mo-landlock: ",), informational_lines=(NOTICE,),
                                  allowed_exit_codes=(125,)),)

WRITE_FILE, REMOVE_DIR, REMOVE_FILE = 1 << 1, 1 << 4, 1 << 5
MAKE_BITS = sum(1 << b for b in range(6, 13))  # char, dir, reg, sock, fifo, block, sym
REFER, TRUNCATE = 1 << 13, 1 << 14
NR = {"create": 444, "add": 445, "restrict": 446}


def handled_access(abi: int) -> int:
    bits = WRITE_FILE | REMOVE_DIR | REMOVE_FILE | MAKE_BITS
    if abi >= 2:
        bits |= REFER
    if abi >= 3:
        bits |= TRUNCATE
    return bits


class LandlockBackend:
    name = "landlock"

    def __init__(self) -> None:
        self.abi = landlock_abi()

    @property
    def enforcement(self) -> str:
        return "full" if self.abi >= 3 else "partial"

    def available(self) -> bool:
        return self.abi >= 1

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        import tempfile

        roots: list[str] = []
        env: dict[str, str] = {}
        if policy.mode == "workspace-write":
            tmp = os.path.join(tempfile.gettempdir(), f"mo-sbx-{policy.session_id or 'adhoc'}")
            os.makedirs(tmp, exist_ok=True)
            roots = [os.path.realpath(r) for r in (policy.workspace_root, *policy.extra_writable_roots)] + [tmp]
            env["TMPDIR"] = tmp
        # The child env is scrubbed (no PYTHONPATH) and cwd is the workspace, so put the
        # package root on sys.path explicitly instead of relying on ``-m`` resolution.
        pkg_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        boot = ("import runpy,sys;sys.path.insert(0,%r);"
                "runpy.run_module('mo_api.kernel.sandbox.landlock',run_name='__main__')" % pkg_root)
        # -I: the launcher runs unconfined; ignore PYTHONPATH (= workspace root) so a workspace
        # file cannot shadow stdlib modules here. The confined command still inherits it.
        launcher = [sys.executable, "-I", "-c", boot, *roots, "--", *argv]
        return ConfinedArgv(launcher, self.enforcement, DENIALS, RUNNER_RULES, self.name, env)


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def _fatal(msg: str) -> int:
    print(f"mo-landlock: {msg}", file=sys.stderr, flush=True)
    return 125


def main(args: list[str]) -> int:  # runs in the child process
    if "--" not in args:
        return _fatal("usage: <roots...> -- argv")
    split = args.index("--")
    roots, argv = args[:split], args[split + 1:]
    abi = landlock_abi()
    if abi < 1:
        return _fatal("Landlock unsupported by this kernel")
    libc = ctypes.CDLL(None, use_errno=True)
    handled = handled_access(abi)
    attr = ctypes.c_uint64(handled)
    fd = libc.syscall(NR["create"], ctypes.byref(attr), ctypes.c_size_t(8), ctypes.c_uint32(0))
    if fd < 0:
        return _fatal(f"create_ruleset failed errno={ctypes.get_errno()}")
    grants = [(r, handled) for r in roots] + [("/dev/null", WRITE_FILE | (TRUNCATE if abi >= 3 else 0))]
    for path, access in grants:
        try:
            pfd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except OSError as exc:
            return _fatal(f"cannot open {path}: {exc.strerror}")
        if not os.path.isdir(path):
            access &= WRITE_FILE | TRUNCATE  # file rules accept file rights only
        rule = _PathBeneath(access, pfd)
        if libc.syscall(NR["add"], ctypes.c_int(fd), ctypes.c_int(1), ctypes.byref(rule), ctypes.c_uint32(0)) != 0:
            return _fatal(f"add_rule {path} failed errno={ctypes.get_errno()}")
        os.close(pfd)
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        return _fatal("no_new_privs failed")
    if libc.syscall(NR["restrict"], ctypes.c_int(fd), ctypes.c_uint32(0)) != 0:
        return _fatal(f"restrict_self failed errno={ctypes.get_errno()}")
    os.close(fd)
    if abi < 3:
        print(NOTICE, file=sys.stderr, flush=True)
    try:
        os.execvp(argv[0], argv)
    except OSError as exc:
        return _fatal(f"exec {argv[0]} failed: {exc.strerror}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
