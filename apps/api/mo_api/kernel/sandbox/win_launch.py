"""Windows restricted launcher (best effort; reported partial).

Run as a script (``python -I win_launch.py <mode> <roots...> -- argv``); stdlib only, so it
works without ``mo_api`` on ``sys.path``. dsh sandbox-windows-acl shape, via ctypes:
1. ``CreateRestrictedToken(DISABLE_MAX_PRIVILEGE)`` from our token, lowered to Low
   integrity, so mandatory integrity control denies writes outside labelled roots.
2. workspace-write only, and only after the token exists: label each root Low integrity
   via ``icacls`` so the child may write there; read-only grants nothing.
3. ``CreateProcessAsUserW`` (suspended) with inherited stdio, assigned to a job object with
   KILL_ON_JOB_CLOSE so the tree dies with us (``taskkill /T /F`` in the runner is the backstop).
Fatal lines start ``mo-lowbox:`` and exit 125 without running the child.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes as W

LOW_SID = "S-1-16-4096"


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount",
                                                  "OtherOperationCount", "ReadTransferCount",
                                                  "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32),
                ("SchedulingClass", ctypes.c_uint32)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):  # sizeof == 144 on x64
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", ctypes.c_uint32)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), ("lpReserved", ctypes.c_wchar_p), ("lpDesktop", ctypes.c_wchar_p),
                ("lpTitle", ctypes.c_wchar_p), ("dwX", ctypes.c_uint32), ("dwY", ctypes.c_uint32),
                ("dwXSize", ctypes.c_uint32), ("dwYSize", ctypes.c_uint32), ("dwXCountChars", ctypes.c_uint32),
                ("dwYCountChars", ctypes.c_uint32), ("dwFillAttribute", ctypes.c_uint32),
                ("dwFlags", ctypes.c_uint32), ("wShowWindow", ctypes.c_uint16), ("cbReserved2", ctypes.c_uint16),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", ctypes.c_void_p),
                ("hStdOutput", ctypes.c_void_p), ("hStdError", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", ctypes.c_void_p), ("hThread", ctypes.c_void_p),
                ("dwProcessId", ctypes.c_uint32), ("dwThreadId", ctypes.c_uint32)]


JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000


def _fatal(msg: str) -> int:
    print(f"mo-lowbox: {msg}", file=sys.stderr, flush=True)
    return 125


def _bind():  # pragma: no cover - Windows only
    """Declare restype/argtypes for every call: ctypes defaults to c_int, which truncates
    64-bit handles (GetCurrentProcess's pseudo handle -1 → OpenProcessToken error 6)."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    H, P, B, D = W.HANDLE, ctypes.c_void_p, W.BOOL, W.DWORD
    sigs = {
        (k32, "GetCurrentProcess"): (H, []),
        (k32, "CloseHandle"): (B, [H]),
        (k32, "LocalFree"): (P, [P]),
        (k32, "CreateJobObjectW"): (H, [P, W.LPCWSTR]),
        (k32, "SetInformationJobObject"): (B, [H, ctypes.c_int, P, D]),
        (k32, "AssignProcessToJobObject"): (B, [H, H]),
        (k32, "ResumeThread"): (D, [H]),
        (k32, "WaitForSingleObject"): (D, [H, D]),
        (k32, "GetExitCodeProcess"): (B, [H, ctypes.POINTER(D)]),
        (k32, "TerminateProcess"): (B, [H, ctypes.c_uint]),
        (adv, "OpenProcessToken"): (B, [H, D, ctypes.POINTER(H)]),
        (adv, "CreateRestrictedToken"): (B, [H, D, D, P, D, P, D, P, ctypes.POINTER(H)]),
        (adv, "ConvertStringSidToSidW"): (B, [W.LPCWSTR, ctypes.POINTER(P)]),
        (adv, "GetLengthSid"): (D, [P]),
        (adv, "SetTokenInformation"): (B, [H, ctypes.c_int, P, D]),
        (adv, "CreateProcessAsUserW"): (B, [H, W.LPCWSTR, W.LPWSTR, P, P, B, D, P, W.LPCWSTR,
                                            ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION)]),
    }
    for (dll, name), (res, args) in sigs.items():
        fn = getattr(dll, name)
        fn.restype, fn.argtypes = res, args
    return k32, adv


def _label(roots: list[str], level: str) -> str | None:
    for root in roots:
        r = subprocess.run(["icacls", root, "/setintegritylevel", f"(OI)(CI){level}"], capture_output=True)
        if r.returncode != 0:
            return root
    return None


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _save_acls(roots: list[str]) -> dict[str, str | None]:
    """Snapshot each root's own ACL (non-recursive) so a failed launch can restore it exactly.

    Maps root -> temp file written by ``icacls <root> /save``, or None when the snapshot failed.
    """
    import tempfile

    saved: dict[str, str | None] = {}
    for root in roots:
        fd, tmp = tempfile.mkstemp(prefix="mo-acl-", suffix=".txt")
        os.close(fd)
        r = subprocess.run(["icacls", os.path.normpath(root), "/save", tmp, "/C", "/Q"], capture_output=True)
        if r.returncode == 0:
            saved[root] = tmp
        else:
            _rm(tmp)
            saved[root] = None
    return saved


def _had_label(root: str) -> bool:
    """True when the root's ACL already carries an explicit mandatory label."""
    r = subprocess.run(["icacls", os.path.normpath(root)], capture_output=True)
    raw = r.stdout or b""
    out = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    if isinstance(raw, bytes) and "Mandatory" not in out:
        out += raw.decode("gbk", "replace")
    return "Mandatory Label" in out or "强制标签" in out


def _restore_acls(saved: dict[str, str | None], had_label: dict[str, bool]) -> list[str]:
    """Undo labelling: restore the saved ACL, else drop/reset the label. Returns roots left unrestored."""
    failed: list[str] = []
    for root, tmp in saved.items():
        norm = os.path.normpath(root)
        parent = os.path.dirname(norm.rstrip("\\/")) or norm
        ok = False
        if tmp:
            ok = subprocess.run(["icacls", parent, "/restore", tmp, "/C", "/Q"], capture_output=True).returncode == 0
            _rm(tmp)
        if not ok:
            if had_label.get(root, False):
                cmd = ["icacls", norm, "/setintegritylevel", "(OI)(CI)medium"]
            else:  # no label originally: remove the Low label we added
                cmd = ["icacls", norm, "/remove:g", "*S-1-16-4096"]
            ok = subprocess.run(cmd, capture_output=True).returncode == 0
            if not ok and not had_label.get(root, False):
                ok = subprocess.run(["icacls", norm, "/setintegritylevel", "(OI)(CI)medium"],
                                    capture_output=True).returncode == 0
        if not ok:
            failed.append(root)
    return failed


def _discard(saved: dict[str, str | None]) -> None:
    for tmp in saved.values():
        if tmp:
            _rm(tmp)


def main() -> int:  # pragma: no cover - Windows only
    import msvcrt

    mode, roots = sys.argv[1], sys.argv[2:sys.argv.index("--")]
    argv = sys.argv[sys.argv.index("--") + 1:]
    k32, adv = _bind()
    tok, rtok = W.HANDLE(), W.HANDLE()
    # QUERY | DUPLICATE | ASSIGN_PRIMARY | ADJUST_DEFAULT | ADJUST_SESSIONID
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008 | 0x0002 | 0x0001 | 0x0080 | 0x0100,
                                ctypes.byref(tok)):
        return _fatal(f"OpenProcessToken {ctypes.get_last_error()}")
    if not adv.CreateRestrictedToken(tok, 0x1, 0, None, 0, None, 0, None, ctypes.byref(rtok)):
        return _fatal(f"CreateRestrictedToken {ctypes.get_last_error()}")
    sid = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW(LOW_SID, ctypes.byref(sid)):
        return _fatal(f"low integrity SID {ctypes.get_last_error()}")
    label = SID_AND_ATTRIBUTES(sid, 0x20)  # SE_GROUP_INTEGRITY
    if not adv.SetTokenInformation(rtok, 25, ctypes.byref(label),  # TokenIntegrityLevel
                                   ctypes.sizeof(label) + adv.GetLengthSid(sid)):
        return _fatal(f"SetTokenInformation {ctypes.get_last_error()}")

    job = k32.CreateJobObjectW(None, None)
    if not job:
        return _fatal(f"CreateJobObject {ctypes.get_last_error()}")
    lim = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    lim.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job_ok = bool(k32.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                                              ctypes.byref(lim), ctypes.sizeof(lim)))
    if not job_ok:  # not fatal: the runner's taskkill /T /F still reaps the tree
        print(f"mo-lowbox-note: job limits unavailable ({ctypes.get_last_error()})", file=sys.stderr, flush=True)

    # Label roots only now that the token is ready, so a failed launch does not leave ACL changes.
    labelled = mode == "workspace-write"
    saved: dict[str, str | None] = {}
    had: dict[str, bool] = {}
    if labelled:
        had = {r: _had_label(r) for r in roots}
        saved = _save_acls(roots)
        bad = _label(roots, "low")
        if bad:
            _restore_acls(saved, had)
            return _fatal(f"cannot label {bad} low-integrity")

    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.dwFlags = 0x100  # STARTF_USESTDHANDLES
    si.hStdInput, si.hStdOutput, si.hStdError = (msvcrt.get_osfhandle(f.fileno()) for f in
                                                  (sys.stdin, sys.stdout, sys.stderr))
    pi = PROCESS_INFORMATION()
    cmd = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
    if not adv.CreateProcessAsUserW(rtok, None, cmd, None, None, True, 0x00000004 | 0x00000400, None, None,
                                    ctypes.byref(si), ctypes.byref(pi)):  # SUSPENDED | UNICODE_ENV
        err = ctypes.get_last_error()
        if labelled:
            _restore_acls(saved, had)  # roll back to the exact pre-launch ACL
        return _fatal(f"CreateProcessAsUser {err}")
    _discard(saved)
    if job_ok and not k32.AssignProcessToJobObject(job, pi.hProcess):
        print(f"mo-lowbox-note: AssignProcessToJobObject {ctypes.get_last_error()}", file=sys.stderr, flush=True)
    k32.ResumeThread(pi.hThread)
    k32.WaitForSingleObject(pi.hProcess, 0xFFFFFFFF)
    code = W.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    for h in (pi.hThread, pi.hProcess, rtok, tok):
        k32.CloseHandle(h)
    k32.LocalFree(sid)
    return int(code.value)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
