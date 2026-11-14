"""Diagnose-and-repair for a Windows workspace root that cannot take a Low integrity label.

dsh idea (sandbox-windows-acl's bundled diagnose skill), reimplemented in MO's terms: rather
than silently living in a different directory forever, offer a one-shot, user-confirmed repair
of the *configured* root: back up its ACL (``icacls /save``), grant the signed-in user Full
control with inheritance (``(OI)(CI)F``), verify by labelling a probe child exactly like the
sandbox does, and restore the backup if anything fails. Only the configured root is touched
(never its ancestors), and reparse points (junctions/symlinks) anywhere on its path are
refused. Until a repair succeeds the %LOCALAPPDATA% fallback in ``workspace_root`` stays.
"""

from __future__ import annotations

import csv
import os
import re
import stat
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

FILE_ATTRIBUTE_REPARSE_POINT = 0x400


@dataclass
class RepairResult:
    ok: bool
    root: str
    steps: list[dict] = field(default_factory=list)
    backup: str | None = None
    rolled_back: bool = False
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _decode(data) -> str:
    from .windows import _decode as dec

    return dec(data if isinstance(data, (bytes, type(None))) else str(data).encode())


def is_reparse(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT) or os.path.islink(path)


def reparse_on_path(root: str, check=is_reparse) -> str | None:
    p = Path(root)
    for q in (p, *p.parents):
        if str(q) != q.anchor and check(str(q)):
            return str(q)
    return None


def repair_target_identity(root: str) -> tuple[int, int] | None:
    """An existing ordinary local directory whose ACL may be changed with exact consent."""
    path = Path(root)
    if (not path.is_absolute() or path == Path(path.anchor) or ".." in path.parts
            or str(path).startswith(("\\\\", "//")) or reparse_on_path(root)):
        return None
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        return None
    return info.st_dev, info.st_ino


def current_user_sid(run=subprocess.run) -> str | None:
    try:
        r = run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    row = next(csv.reader([_decode(r.stdout)]), [])
    return row[1] if len(row) == 2 and re.fullmatch(r"S-1-(?:[0-9]+-)*[0-9]+", row[1]) else None


def backup_dir(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return Path(base) / "MO" / "acl-backups"


def plan(root: str, sid: str = "<当前用户 SID>", backup: str = "<备份文件>") -> list[str]:
    """The exact commands a repair runs (shown to the user before they confirm)."""
    return [f'icacls "{root}" /save "{backup}"',
            f'icacls "{root}" /grant "*{sid}:(OI)(CI)F"',
            f'icacls "{root}\\<探测目录>" /setintegritylevel "(OI)(CI)low"  (验证，随后删除)',
            f'失败时：icacls "{Path(root).parent}" /restore "{backup}"']


def repair(root: str, *, run=subprocess.run, labelable=None, check_reparse=is_reparse,
           env: dict | None = None, sid: str | None = None,
           expected_identity: tuple[int, int] | None = None) -> RepairResult:
    from . import windows

    labelable = labelable or windows.root_labelable
    res = RepairResult(False, root)

    def step(name: str, argv: list[str]) -> bool:
        try:
            r = run(argv, capture_output=True, timeout=120)
            out = " ".join(x for x in (_decode(r.stdout), _decode(r.stderr)) if x)
            res.steps.append({"step": name, "cmd": " ".join(argv), "exit": r.returncode, "output": out[-600:]})
            return r.returncode == 0
        except Exception as exc:  # noqa: BLE001
            res.steps.append({"step": name, "cmd": " ".join(argv), "exit": None, "output": f"{type(exc).__name__}: {exc}"})
            return False

    if not os.path.isabs(root):
        res.message = "拒绝：只接受绝对路径"
        return res
    bad = reparse_on_path(root, check_reparse)
    if bad:
        res.message = f"拒绝：路径上有重解析点（联接/符号链接）{bad}，不修改它的权限"
        return res
    if expected_identity is None:
        try:
            os.makedirs(root, exist_ok=True)
        except OSError as exc:
            res.message = f"无法创建 {root}：{exc}"
            return res
    elif repair_target_identity(root) != expected_identity:
        res.message = "工作区已变化，请重新确认。"
        return res
    sid = sid or current_user_sid(run)
    if not sid:
        res.message = "无法确定当前用户 SID（whoami /user 失败）"
        return res
    bdir = backup_dir(env)
    bdir.mkdir(parents=True, exist_ok=True)
    backup = str(bdir / f"{Path(root).name or 'root'}-{time.strftime('%Y%m%d-%H%M%S')}.acl")
    res.backup = backup
    if not step("backup", ["icacls", root, "/save", backup]):
        res.message = "备份 ACL 失败，未做任何修改"
        return res
    if expected_identity is not None and repair_target_identity(root) != expected_identity:
        res.message = "工作区已变化，请重新确认。"
        return res
    granted = step("grant", ["icacls", root, "/grant", f"*{sid}:(OI)(CI)F"])
    ok = False
    detail = ""
    if granted:
        if expected_identity is not None and repair_target_identity(root) != expected_identity:
            res.message = "工作区已变化，请管理员核对原目录权限和备份。"
            return res
        windows.reset_probe()
        ok, detail = labelable(root)
        res.steps.append({"step": "verify", "cmd": "label probe", "exit": 0 if ok else 1, "output": detail})
    if ok:
        from ..workspace_root import reset_cache

        reset_cache()
        windows.reset_probe()
        res.ok = True
        res.message = f"已修复：当前用户对 {root} 有完全控制，低完整性标签验证通过；新的复现会使用这个目录。备份：{backup}"
        return res
    if granted:
        res.rolled_back = step("rollback", ["icacls", str(Path(root).parent), "/restore", backup])
        windows.reset_probe()
    res.message = ("授权失败" if not granted else f"授权后仍无法设置标签（{detail}）") + \
        ("，已按备份回滚" if res.rolled_back else ("" if not granted else "，回滚失败，请用备份手动恢复")) + \
        "。可能需要以管理员身份运行同样的命令，或继续使用 %LOCALAPPDATA% 下的工作区。"
    return res
