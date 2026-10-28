"""Windows restricted launcher (best effort, UNVERIFIED on real Windows; reported partial).

dsh sandbox-windows-acl shape, reimplemented with ctypes:
1. workspace-write: grant the restricting SID write on each root via ``icacls`` (low
   integrity label ``(OI)(CI)M``); read-only grants nothing.
2. ``CreateRestrictedToken(DISABLE_MAX_PRIVILEGE)`` from our token, lowered to Low
   integrity, so mandatory integrity control denies writes outside labelled roots.
3. ``CreateProcessAsUserW`` with inherited stdio handles (output stays captured), placed
   in a job object with KILL_ON_JOB_CLOSE so the whole tree dies with us.
Fatal lines start ``mo-lowbox:`` and exit 125 without running the child. Reads are
unconfined and hard links ungoverned → always ``partial``.
"""

from __future__ import annotations

import subprocess
import sys


def _fatal(msg: str) -> int:
    print(f"mo-lowbox: {msg}", file=sys.stderr, flush=True)
    return 125


def main() -> int:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes as W

    mode, roots = sys.argv[1], sys.argv[2:sys.argv.index("--")]
    argv = sys.argv[sys.argv.index("--") + 1:]
    if mode == "workspace-write":
        for root in roots:
            r = subprocess.run(["icacls", root, "/setintegritylevel", "(OI)(CI)low"], capture_output=True)
            if r.returncode != 0:
                return _fatal(f"cannot label {root} low-integrity")
    k32, adv = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)
    tok, rtok = W.HANDLE(), W.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0002 | 0x0008 | 0x0001 | 0x0080 | 0x0100, ctypes.byref(tok)):
        return _fatal(f"OpenProcessToken {ctypes.get_last_error()}")
    if not adv.CreateRestrictedToken(tok, 0x1, 0, None, 0, None, 0, None, ctypes.byref(rtok)):  # DISABLE_MAX_PRIVILEGE
        return _fatal(f"CreateRestrictedToken {ctypes.get_last_error()}")
    sid = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)):  # Low mandatory level
        return _fatal("low integrity SID")

    class SIDAA(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", W.DWORD)]

    label = SIDAA(sid, 0x20)  # SE_GROUP_INTEGRITY
    if not adv.SetTokenInformation(rtok, 25, ctypes.byref(label), ctypes.sizeof(label) + adv.GetLengthSid(sid)):
        return _fatal(f"SetTokenInformation {ctypes.get_last_error()}")

    class STARTUPINFO(ctypes.Structure):
        _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR),
                    ("dwX", W.DWORD), ("dwY", W.DWORD), ("dwXSize", W.DWORD), ("dwYSize", W.DWORD),
                    ("dwXCountChars", W.DWORD), ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
                    ("dwFlags", W.DWORD), ("wShowWindow", W.WORD), ("cbReserved2", W.WORD),
                    ("lpReserved2", ctypes.c_void_p), ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE),
                    ("hStdError", W.HANDLE)]

    class PROCINFO(ctypes.Structure):
        _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE), ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]

    import msvcrt

    si = STARTUPINFO()
    si.cb = ctypes.sizeof(si)
    si.dwFlags = 0x100  # STARTF_USESTDHANDLES
    si.hStdInput, si.hStdOutput, si.hStdError = (msvcrt.get_osfhandle(f.fileno()) for f in
                                                  (sys.stdin, sys.stdout, sys.stderr))
    pi = PROCINFO()
    job = k32.CreateJobObjectW(None, None)

    class LIMIT(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64 * 2), ("LimitFlags", W.DWORD), ("rest", ctypes.c_byte * 128)]

    lim = LIMIT()
    lim.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(job, 9, ctypes.byref(lim), ctypes.sizeof(lim))
    cmd = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
    if not adv.CreateProcessAsUserW(rtok, None, cmd, None, None, True, 0x00000004 | 0x00000400, None, None,
                                    ctypes.byref(si), ctypes.byref(pi)):  # SUSPENDED | UNICODE_ENV
        return _fatal(f"CreateProcessAsUser {ctypes.get_last_error()}")
    k32.AssignProcessToJobObject(job, pi.hProcess)
    k32.ResumeThread(pi.hThread)
    k32.WaitForSingleObject(pi.hProcess, 0xFFFFFFFF)
    code = W.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    return int(code.value)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
