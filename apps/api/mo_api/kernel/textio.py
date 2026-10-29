"""Text decoding that survives Windows PowerShell 5.1 output files.

5.1's `>` / Tee-Object / Out-File write UTF-16LE with a BOM (FF FE); its `utf8` writes a UTF-8
BOM. Reading those as plain UTF-8 yields `\\ufeff` / NUL-interleaved garbage, so regex checks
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
