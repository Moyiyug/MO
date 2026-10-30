"""Text decoding that survives Windows PowerShell 5.1 output files.

By default 5.1's `>` / Out-File write UTF-16LE with a BOM (FF FE); its `utf8` writes a UTF-8
BOM. MO's 5.1 prelude forces utf8, and Tee-Object follows it (EF BB BF on 5.1.26100, retest3),
but files made outside the prelude (or by older builds) can still be UTF-16. Reading those as plain UTF-8 yields `\\ufeff` / NUL-interleaved garbage, so regex checks
and the read tool missed `Test set results: ... accuracy= 0.8340` in run logs."""
from __future__ import annotations

import codecs
import re
from pathlib import Path


def decode_bytes(data: bytes, errors: str = "replace") -> str:
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8", errors)
    if data.startswith(codecs.BOM_UTF16_LE):
        return data[2:].decode("utf-16-le", errors)
    if data.startswith(codecs.BOM_UTF16_BE):
        return data[2:].decode("utf-16-be", errors)
    head = data[:4096]
    if len(head) >= 4 and head[1::2].count(0) > len(head) // 4 and head[0::2].count(0) <= len(head) // 16:
        return data.decode("utf-16-le", errors)  # BOM-less UTF-16LE (ASCII text, every 2nd byte NUL)
    return data.decode("utf-8", errors)


def read_text_auto(path: Path | str, errors: str = "replace") -> str:
    return decode_bytes(Path(path).read_bytes(), errors)


def is_utf16(data: bytes) -> bool:
    return data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))


# PowerShell 5.1 wraps native stderr lines in ErrorRecords under 2>&1:
#   python : C:\...\utils.py:1: UserWarning: ...
#   At line:1 char:1
#   + python train.py 2>&1 | Tee-Object runs\log.txt
#   + ~~~~~~~~~~~~~~~~
#       + CategoryInfo          : NotSpecified: (...:String) [], RemoteException
#       + FullyQualifiedErrorId : NativeCommandError
_PS_NOISE = re.compile(r"^(?:At line:\d+ char:\d+|At [^\n]+:\d+ char:\d+|\s*\+ .*|\s*\+\s*~+\s*|\s*~+\s*)$")
_PS_PREFIX = re.compile(r"^[\w.\-]+(?:\.exe)? : (?=\S)")


def clean_ps_noise(text: str) -> str:
    out = []
    for line in text.replace("\ufeff", "").replace("\x00", "").splitlines():
        if _PS_NOISE.match(line):
            continue
        out.append(_PS_PREFIX.sub("", line, count=1))
    return "\n".join(out)


# A whole NativeCommandError record as 5.1 renders it (first stderr line carries position info,
# later ones may appear bare as "python : msg" + the CategoryInfo/FullyQualifiedErrorId pair).
_REC_HEAD = re.compile(r"^[\w.\-]+(?:\.exe)? : (.*)$")
_REC_POS = re.compile(r"^At (?:line:\d+|.+:\d+) char:\d+$")
_REC_CODE = re.compile(r"^\s*\+ (?:\.\.\. .*|.*)$")
_REC_CAT = re.compile(r"^\s+\+ CategoryInfo\s+: .*$")
_REC_FQID = re.compile(r"^\s+\+ FullyQualifiedErrorId : NativeCommandError\s*$")


def strip_native_error_records(text: str) -> str:
    """Turn PS 5.1 NativeCommandError renderings back into the native program's stderr text.

    Only complete records (ending in `FullyQualifiedErrorId : NativeCommandError`) are rewritten,
    so ordinary output that happens to start with "+ " or "x : " is left alone. The prelude
    (`...TCODE=$null;python -c ...`) only ever appears in the record's code-echo lines, which
    are dropped with the record."""
    if "NativeCommandError" not in text:
        return text
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        m = _REC_HEAD.match(lines[i].rstrip("\r"))
        if m:
            j = i + 1
            if j < len(lines) and _REC_POS.match(lines[j].rstrip("\r")):
                j += 1
                while j < len(lines) and _REC_CODE.match(lines[j].rstrip("\r")) and not _REC_CAT.match(lines[j]):
                    j += 1
            if (j + 1 < len(lines) and _REC_CAT.match(lines[j].rstrip("\r"))
                    and _REC_FQID.match(lines[j + 1].rstrip("\r"))):
                out.append(m.group(1))
                j += 2
                if j < len(lines) and lines[j].strip() == "" and j + 1 < len(lines):
                    j += 1  # the record's trailing " " line
                i = j
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)
