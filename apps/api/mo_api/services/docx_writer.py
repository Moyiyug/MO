"""Dependency-free Markdown → DOCX (WordprocessingML via zipfile).

Covers what MO reports/notes use: headings, paragraphs, bullet/numbered lists,
pipe tables, fenced code, **bold**, *italic*, `code`, and links (text kept).
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

_FONT = '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei" w:cs="Calibri"/>'
_MONO = '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:eastAsia="Microsoft YaHei"/>'
_INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)]+\))")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
# Markdown backslash escapes (e.g. "0\.85", "Real\-Time") are syntax, not text.
_MD_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>~])")


def _t(text: str) -> str:
    return escape(_CTRL.sub("", text))


def _run(text: str, *, bold=False, italic=False, mono=False, size: int | None = None, color: str | None = None) -> str:
    props = [_MONO if mono else _FONT]
    if bold:
        props.append("<w:b/>")
    if italic:
        props.append("<w:i/>")
    if color:
        props.append(f'<w:color w:val="{color}"/>')
    if size:
        props.append(f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')
    if not mono:
        text = _MD_ESCAPE.sub(r"\1", text)
    return f'<w:r><w:rPr>{"".join(props)}</w:rPr><w:t xml:space="preserve">{_t(text)}</w:t></w:r>'


def _inline_runs(text: str, **base) -> str:
    # Reports sometimes over-escape inline code ("\`build\_targets\`"); resolve
    # escapes first so the span renders as code instead of literal backslashes.
    text = _MD_ESCAPE.sub(r"\1", text)
    out = []
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append(_run(part[2:-2], bold=True, **{k: v for k, v in base.items() if k != "bold"}))
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            out.append(_run(part[1:-1], mono=True))
        elif part.startswith("[") and "](" in part:
            label = part[1:part.index("](")]
            out.append(_run(f"[{label}]" if label.isdigit() else label, color="2F4FD0", **base))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append(_run(part[1:-1], italic=True, **base))
        else:
            out.append(_run(part, **base))
    return "".join(out)


def _para(runs: str, *, style: str | None = None, indent: int = 0, spacing_after: int = 120) -> str:
    props = []
    if style:
        props.append(f'<w:pStyle w:val="{style}"/>')
    props.append(f'<w:spacing w:after="{spacing_after}" w:line="320" w:lineRule="auto"/>')
    if indent:
        props.append(f'<w:ind w:left="{indent}" w:hanging="280"/>')
    return f'<w:p><w:pPr>{"".join(props)}</w:pPr>{runs}</w:p>'


def _column_widths(rows: list[list[str]], width: int, total: int = 9000) -> list[int]:
    """Share the page width by typical cell length, so a short 类别 column does not take a fifth of the table."""
    weights = []
    for col in range(width):
        lengths = sorted(len(row[col].strip()) for row in rows if col < len(row))
        typical = lengths[len(lengths) // 2] if lengths else 1
        weights.append(min(max(typical, 4), 80) ** 0.5)
    raw = [total * w / sum(weights) for w in weights]
    floor = min(900, total // max(width, 1))
    raw = [max(floor, r) for r in raw]
    scale = total / sum(raw)
    return [int(r * scale) for r in raw]


def _table(rows: list[list[str]]) -> str:
    width = max(len(r) for r in rows)
    widths = _column_widths(rows, width)
    xml = ['<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/>'
           '<w:tblBorders>' + "".join(
               f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="9AA6C8"/>'
               for side in ("top", "left", "bottom", "right", "insideH", "insideV")
           ) + "</w:tblBorders></w:tblPr>"
           # tblGrid is required by the WordprocessingML schema; Word "repairs" files without it.
           + "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]
    for index, row in enumerate(rows):
        xml.append("<w:tr>")
        for col in range(width):
            text = row[col] if col < len(row) else ""
            shade = '<w:shd w:val="clear" w:color="auto" w:fill="E6EBFF"/>' if index == 0 else ""
            xml.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{widths[col]}" w:type="dxa"/>{shade}</w:tcPr>'
                + _para(_inline_runs(text.strip(), bold=index == 0, size=19), spacing_after=40)
                + "</w:tc>"
            )
        xml.append("</w:tr>")
    xml.append("</w:tbl>")
    return "".join(xml) + _para("", spacing_after=60)


def _style(style_id: str, name: str, *, size: int, color: str, level: int | None, after: int, before: int) -> str:
    outline = f'<w:outlineLvl w:val="{level}"/>' if level is not None else ""
    return (
        f'<w:style w:type="paragraph" w:styleId="{style_id}"><w:name w:val="{name}"/>'
        '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:uiPriority w:val="9"/><w:qFormat/>'
        f'<w:pPr><w:keepNext/><w:spacing w:before="{before}" w:after="{after}"/>{outline}</w:pPr>'
        f'<w:rPr>{_FONT}<w:b/><w:color w:val="{color}"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr>'
        "</w:style>"
    )


# Real Title / Heading 1-3 styles (with outline levels) so Word's navigation pane and TOC work.
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    f'<w:docDefaults><w:rPrDefault><w:rPr>{_FONT}<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="zh-CN" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="320" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
    + _style("Title", "Title", size=36, color="2F4FD0", level=None, after=240, before=0)
    + _style("Heading1", "heading 1", size=32, color="1F2A44", level=0, after=120, before=360)
    + _style("Heading2", "heading 2", size=28, color="1F2A44", level=1, after=120, before=240)
    + _style("Heading3", "heading 3", size=24, color="2F3B5C", level=2, after=80, before=200)
    + '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/></w:style>'
    "</w:styles>"
)


def markdown_to_docx(markdown: str, *, title: str | None = None) -> bytes:
    body: list[str] = []
    if title:
        body.append(_para(_run(title, bold=True, size=36, color="2F4FD0"), style="Title", spacing_after=240))
    lines = (markdown or "").replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            for code_line in code or [""]:
                body.append(_para(_run(code_line, mono=True, size=18), spacing_after=0))
            body.append(_para("", spacing_after=60))
            continue
        if stripped.startswith("|") and stripped.count("|") >= 2:
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r"\s*:?-{2,}:?\s*", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                body.append(_table(rows))
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = min(len(heading.group(1)), 3)
            size = {1: 32, 2: 28, 3: 24}[level]
            body.append(_para(_inline_runs(heading.group(2), bold=True, size=size), style=f"Heading{level}", spacing_after=120))
            i += 1
            continue
        bullet = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$", line)
        if bullet:
            depth = len(bullet.group(1).replace("\t", "  ")) // 2
            marker = "•" if bullet.group(2) in "-*+" else bullet.group(2)
            body.append(_para(_run(f"{marker} ") + _inline_runs(bullet.group(3)), indent=360 + depth * 360, spacing_after=60))
            i += 1
            continue
        if stripped.startswith(">"):
            body.append(_para(_inline_runs(stripped.lstrip("> "), italic=True, color="5A6478"), indent=360))
            i += 1
            continue
        if not stripped or re.fullmatch(r"-{3,}|\*{3,}", stripped):
            i += 1
            continue
        paragraph = [stripped]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#{1,6}\s|[-*+]\s|\d+[.)]\s|\||>|```)", lines[i].strip()):
            paragraph.append(lines[i].strip())
            i += 1
        body.append(_para(_inline_runs(" ".join(paragraph))))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>" + "".join(body) +
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1300" '
        'w:bottom="1440" w:left="1300" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        "</Relationships>"
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{_t(title or 'MO 导出')}</dc:title><dc:creator>MO</dc:creator></cp:coreProperties>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", _STYLES)
        archive.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>",
        )
        archive.writestr("docProps/core.xml", core)
    return buffer.getvalue()
