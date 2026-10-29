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


def _text(data: bytes | None) -> str:
    """icacls speaks the OEM/ANSI code page (cp936 on zh-CN), not UTF-8."""
    data = data or b""
    for enc in ("utf-8", "oem", "mbcs", "cp936"):
        try:
            return " ".join(data.decode(enc).split())
        except (UnicodeDecodeError, LookupError):
            continue
    return " ".join(data.decode("utf-8", "replace").split())


def _label(roots: list[str], level: str, run=subprocess.run) -> tuple[str, str] | None:
    """Label each root; on failure return (root, icacls exit code + stderr/stdout)."""
    for root in roots:
        r = run(["icacls", root, "/setintegritylevel", f"(OI)(CI){level}"], capture_output=True)
        if r.returncode != 0:
            detail = " | ".join(x for x in (_text(r.stderr), _text(r.stdout)) if x)
            return root, f"icacls exit {r.returncode}" + (f": {detail}" if detail else "")
    return None


def _validate(mode: str, argv: list[str]) -> str | None:
    """Reject bad launches before touching tokens or ACLs."""
    if mode not in ("read-only", "workspace-write", "danger-full-access"):
        return f"unknown mode {mode!r}"
    if not argv or not str(argv[0]).strip():
        return "empty argv"
    return None


# --- integrity-label snapshot/rollback -------------------------------------------------
# Why not ``icacls /save`` + ``/restore``: those round-trip the DACL only. The mandatory label
# lives in the SACL, so /restore "succeeds" and leaves the Low label behind (seen on a real
# Windows 11 retest of b622648). And ``/remove:g *S-1-16-4096`` removes trustee ACEs, never
# a label. So we snapshot/restore just the label (LABEL_SECURITY_INFORMATION) as SDDL via
# Get/SetNamedSecurityInfoW. Writing an empty SACL with LABEL_SECURITY_INFORMATION deletes the
# label; Windows re-propagates the root's (now absent) inheritable label to children.
# Verified only by mocks on Linux; real behaviour must be checked on Windows.
LABEL_SECURITY_INFORMATION = 0x10
SE_FILE_OBJECT = 1


def _label_sddl(path: str) -> str | None:  # pragma: no cover - Windows only
    """Current label as SDDL ("S:(ML;OICI;NW;;;LW)" or "" when unlabelled); None on error."""
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sd, s = ctypes.c_void_p(), ctypes.c_wchar_p()
    adv.GetNamedSecurityInfoW.restype = W.DWORD
    adv.GetNamedSecurityInfoW.argtypes = [W.LPCWSTR, ctypes.c_int, W.DWORD] + [ctypes.c_void_p] * 4 + [
        ctypes.POINTER(ctypes.c_void_p)]
    if adv.GetNamedSecurityInfoW(path, SE_FILE_OBJECT, LABEL_SECURITY_INFORMATION,
                                 None, None, None, None, ctypes.byref(sd)) != 0:
        return None
    try:
        adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
            ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.c_wchar_p), ctypes.c_void_p]
        if not adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                sd, 1, LABEL_SECURITY_INFORMATION, ctypes.byref(s), None):
            return None
        out = s.value or ""
        k32.LocalFree(s)
        return out if "ML;" in out else ""
    finally:
        k32.LocalFree(sd)


def _set_label_sddl(path: str, sddl: str) -> bool:  # pragma: no cover - Windows only
    """Apply a label SDDL; "" removes the label (empty SACL under LABEL_SECURITY_INFORMATION)."""
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sd = ctypes.c_void_p()
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        W.LPCWSTR, W.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl or "S:", 1, ctypes.byref(sd), None):
        return False
    try:
        present, dflt, sacl = W.BOOL(), W.BOOL(), ctypes.c_void_p()
        adv.GetSecurityDescriptorSacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(W.BOOL),
                                                  ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(W.BOOL)]
        if not adv.GetSecurityDescriptorSacl(sd, ctypes.byref(present), ctypes.byref(sacl), ctypes.byref(dflt)):
            return False
        if not sacl:  # "S:" may parse to a NULL SACL; build an explicit empty ACL instead
            buf = ctypes.create_string_buffer(64)
            adv.InitializeAcl.argtypes = [ctypes.c_void_p, W.DWORD, W.DWORD]
            if not adv.InitializeAcl(buf, 64, 2):
                return False
            sacl = ctypes.cast(buf, ctypes.c_void_p)
        adv.SetNamedSecurityInfoW.restype = W.DWORD
        adv.SetNamedSecurityInfoW.argtypes = [W.LPWSTR, ctypes.c_int, W.DWORD] + [ctypes.c_void_p] * 4
        return adv.SetNamedSecurityInfoW(path, SE_FILE_OBJECT, LABEL_SECURITY_INFORMATION,
                                         None, None, None, sacl) == 0
    finally:
        k32.LocalFree(sd)


def _sddl_to_icacls(sddl: str) -> str:
    """Map a label SDDL to an icacls /setintegritylevel spec (fallback path)."""
    import re

    m = re.search(r"\(ML;([A-Z]*);[A-Z]*;;;(LW|ME|MI|HI|SI)\)", sddl or "")
    lvl = {"LW": "low", "ME": "medium", "MI": "medium", "HI": "high", "SI": "high"}[m.group(2)] if m else "medium"
    fl = m.group(1) if m else ""
    pre = ("(OI)" if "OI" in fl else "") + ("(CI)" if "CI" in fl else "")
    return pre + lvl


def _snapshot_labels(roots: list[str]) -> dict[str, str | None]:
    """root -> original label SDDL ("" = unlabelled, None = unknown). Must run BEFORE _label."""
    return {r: _label_sddl(os.path.normpath(r)) for r in roots}


def _restore_labels(orig: dict[str, str | None]) -> list[str]:
    """Put each root's label back exactly. Returns roots left unrestored."""
    failed: list[str] = []
    for root, sddl in orig.items():
        norm = os.path.normpath(root)
        if sddl is None:  # unknown original: best effort is "no explicit label" (default medium)
            sddl = ""
        ok = _set_label_sddl(norm, sddl)
        if not ok and sddl:  # labelled originally: icacls can re-set a level, not delete one
            ok = subprocess.run(["icacls", norm, "/setintegritylevel", _sddl_to_icacls(sddl)],
                                capture_output=True).returncode == 0
        if not ok:
            failed.append(root)
    return failed


def main() -> int:  # pragma: no cover - Windows only
    import msvcrt

    try:
        mode, roots = sys.argv[1], sys.argv[2:sys.argv.index("--")]
        argv = sys.argv[sys.argv.index("--") + 1:]
    except (IndexError, ValueError):
        return _fatal("usage: win_launch.py <mode> <roots...> -- argv")
    err = _validate(mode, argv)
    if err:  # fail before any token or ACL work, so nothing on disk changes
        return _fatal(err)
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
    orig: dict[str, str | None] = {}
    if labelled:
        orig = _snapshot_labels(roots)
        bad = _label(roots, "low")
        if bad:
            _restore_labels(orig)
            return _fatal(f"cannot label {bad[0]} low-integrity ({bad[1]}); the current user needs "
                          "Full control there (e.g. a folder under %LOCALAPPDATA%)")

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
            _restore_labels(orig)  # roll back to the exact pre-launch label
        return _fatal(f"CreateProcessAsUser {err}")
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
