"""Minimal OOXML (.docx and .xlsx) writers using only the Python standard library.

These builders produce compact, predictable packages without external dependencies,
default library metadata, or unwanted Word/Excel styling.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import re
import struct
import tempfile
import unicodedata
from xml.sax.saxutils import escape, quoteattr
import zipfile

_XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_NS_DC = "http://purl.org/dc/elements/1.1/"
_NS_DCTERMS = "http://purl.org/dc/terms/"
_NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
_NS_EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
_NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_NS_X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

_REL_CORE = f"{_NS_REL}/metadata/core-properties"
_REL_DOC, _REL_APP, _REL_STYLES = f"{_NS_R}/officeDocument", f"{_NS_R}/extended-properties", f"{_NS_R}/styles"
_REL_FOOTER, _REL_IMAGE, _REL_SHEET = f"{_NS_R}/footer", f"{_NS_R}/image", f"{_NS_R}/worksheet"

_CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
_CT_CORE = "application/vnd.openxmlformats-package.core-properties+xml"
_CT_APP = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
_CT_DOC = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_CT_WSTYLES = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
_CT_FOOTER = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
_CT_WB = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
_CT_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
_CT_XSTYLES = "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"

# XML 1.0 forbids C0 controls other than tab, LF, CR, plus surrogates and FFFE/FFFF.
_BAD_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_BAD_SHEET_RE = re.compile(r"[\\/*?:\[\]\x00-\x1f]")
_HEX_COLOR_RE = re.compile(r"^[0-9A-F]{6}([0-9A-F]{2})?$")
_PAGE_TWIPS: dict[str, tuple[int, int]] = {"a4": (11906, 16838), "letter": (12240, 15840)}
_CM_TO_TWIPS = 1440.0 / 2.54
_CM_TO_EMU = 360000.0
_QUOT = {'"': "&quot;"}
_STYLE_ALIASES = {
    "Table Note": "TableNote",
    "Table Text": "TableText",
    "Table Header": "TableHeader",
    "Heading 1": "Heading1",
    "Heading 2": "Heading2",
    "Heading 3": "Heading3",
}


@dataclass(frozen=True)
class Run:
    """Styled text span accepted by Docx methods."""

    text: str
    bold: bool = False
    italic: bool = False
    sub: bool = False
    sup: bool = False


Text = str | Run | Sequence[str | Run]


@dataclass(frozen=True)
class Cell:
    """Spreadsheet cell value with optional formatting."""

    value: object
    fmt: str = ""
    bold: bool = False
    fill: str = ""


def _clean_text(text: str) -> str:
    """Drop characters illegal in XML 1.0 and normalize line endings."""
    return _BAD_XML_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


def _esc(text: str) -> str:
    return escape(_clean_text(text), _QUOT)


def _attr(text: str) -> str:
    return quoteattr(_clean_text(text))


def _preserve(text: str) -> str:
    if text and (text[0].isspace() or text[-1].isspace() or "  " in text or "\t" in text or "\n" in text):
        return ' xml:space="preserve"'
    return ""


def _half_pt(pt: float) -> int:
    return int(round(pt * 2.0))


def _twips(cm: float) -> int:
    return int(round(cm * _CM_TO_TWIPS))


def _as_runs(text: Text) -> tuple[Run, ...]:
    if isinstance(text, str):
        return (Run(text),) if text else ()
    if isinstance(text, Run):
        return (text,)
    return tuple(Run(item) if isinstance(item, str) else item for item in text)


def _plain_text(text: Text) -> str:
    return "".join(r.text for r in _as_runs(text))


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1 for ch in text)


def _png_size(data: bytes) -> tuple[int, int]:
    """Read pixel dimensions from a PNG IHDR chunk."""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("Expected a valid PNG image with an IHDR header.")
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        raise ValueError("PNG dimensions must be positive.")
    return width, height


def _core_xml(title: str) -> bytes:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    xml = (
        f'{_XML_HEAD}<cp:coreProperties xmlns:cp="{_NS_CP}" xmlns:dc="{_NS_DC}" '
        f'xmlns:dcterms="{_NS_DCTERMS}" xmlns:xsi="{_NS_XSI}">'
        f"<dc:title>{_esc(title)}</dc:title><dc:creator></dc:creator><cp:lastModifiedBy></cp:lastModifiedBy>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>'
    )
    return xml.encode("utf-8")


def _app_xml() -> bytes:
    return f'{_XML_HEAD}<Properties xmlns="{_NS_EP}"/>'.encode("utf-8")


def _rels_xml(items: Sequence[tuple[str, str, str]]) -> bytes:
    body = "".join(f'<Relationship Id="{rid}" Type="{rt}" Target="{tgt}"/>' for rid, rt, tgt in items)
    return f'{_XML_HEAD}<Relationships xmlns="{_NS_REL}">{body}</Relationships>'.encode("utf-8")


def _content_types_xml(defaults: Sequence[tuple[str, str]], overrides: Sequence[tuple[str, str]]) -> bytes:
    parts = [f'<Default Extension="{ext}" ContentType="{ct}"/>' for ext, ct in defaults]
    parts.extend(f'<Override PartName="{name}" ContentType="{ct}"/>' for name, ct in overrides)
    return f'{_XML_HEAD}<Types xmlns="{_NS_CT}">{"".join(parts)}</Types>'.encode("utf-8")


def _write_zip_atomic(path: str | os.PathLike[str], parts: Sequence[tuple[str, bytes]]) -> None:
    """Write a complete ZIP in the target folder, then replace the target atomically."""
    dest = Path(path)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".ooxml-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream, zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in parts:
                zf.writestr(name, data)
        os.replace(tmp_name, dest)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _w_rfonts(latin: str, east_asia: str, cs: str | None = None) -> str:
    cs_font = latin if cs is None else cs
    return (
        f'<w:rFonts w:ascii={_attr(latin)} w:hAnsi={_attr(latin)} '
        f'w:eastAsia={_attr(east_asia)} w:cs={_attr(cs_font)}/>'
    )


def _w_runs(runs: Sequence[Run], *, font_pt: float | None = None) -> str:
    chunks: list[str] = []
    sz = f'<w:sz w:val="{_half_pt(font_pt)}"/><w:szCs w:val="{_half_pt(font_pt)}"/>' if font_pt is not None else ""
    for run in runs:
        if run.sub and run.sup:
            raise ValueError("A Run cannot be both subscript and superscript.")
        rpr_parts = []
        if run.bold:
            rpr_parts.append("<w:b/><w:bCs/>")
        if run.italic:
            rpr_parts.append("<w:i/><w:iCs/>")
        if sz:
            rpr_parts.append(sz)
        if run.sub:
            rpr_parts.append('<w:vertAlign w:val="subscript"/>')
        elif run.sup:
            rpr_parts.append('<w:vertAlign w:val="superscript"/>')
        rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>" if rpr_parts else ""
        inner: list[str] = []
        for idx, line in enumerate(_clean_text(run.text).split("\n")):
            if idx > 0:
                inner.append("<w:br/>")
            if line:
                inner.append(f"<w:t{_preserve(line)}>{_esc(line)}</w:t>")
        if inner:
            chunks.append(f"<w:r>{rpr}{''.join(inner)}</w:r>")
    return "".join(chunks)


def _w_para(
    text: Text, *, style: str = "Normal", keep_next: bool = False, align: str = "",
    no_indent: bool = False, font_pt: float | None = None,
) -> str:
    ppr = [f'<w:pStyle w:val={_attr(_STYLE_ALIASES.get(style, style))}/>']
    if keep_next:
        ppr.append("<w:keepNext/>")
    if no_indent:
        ppr.append('<w:ind w:firstLine="0"/>')
    if align:
        ppr.append(f'<w:jc w:val="{align}"/>')
    return f"<w:p><w:pPr>{''.join(ppr)}</w:pPr>{_w_runs(_as_runs(text), font_pt=font_pt)}</w:p>"


def _border(name: str, val: str, sz: int = 0, color: str = "000000") -> str:
    if val == "none":
        return f'<w:{name} w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    return f'<w:{name} w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'


def _no_table_borders() -> str:
    return (
        "<w:tblBorders>"
        + "".join(_border(side, "none") for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
        + "</w:tblBorders>"
    )


class Docx:
    """Minimal Word (.docx) builder with styled headings, three-line tables, and PNG figures."""

    def __init__(
        self, *, title: str = "", lang: str = "en-US", latin: str = "Times New Roman",
        east_asia: str = "SimSun", size_pt: float = 10.5, page: str = "A4",
    ) -> None:
        key = page.lower()
        if key not in _PAGE_TWIPS:
            raise ValueError(f"Unsupported page size: {page!r}. Use 'A4' or 'Letter'.")
        self._title, self._lang, self._latin, self._east_asia = title, lang, latin, east_asia
        self._size_pt = size_pt
        self._page_w, self._page_h = _PAGE_TWIPS[key]
        self._margin = _twips(2.5)
        self._body_w = self._page_w - 2 * self._margin
        self._body: list[str] = []
        self._images: list[tuple[str, bytes]] = []

    def heading(self, text: Text, level: int = 1) -> None:
        """Add a title (level 0) or outline heading (levels 1-3)."""
        if level not in (0, 1, 2, 3):
            raise ValueError(f"Heading level must be 0, 1, 2, or 3; got {level}.")
        self._body.append(_w_para(text, style="Title" if level == 0 else f"Heading{level}"))

    def paragraph(self, text: Text, *, style: str = "Normal", keep_next: bool = False) -> None:
        """Add a paragraph using a named style from styles.xml."""
        self._body.append(_w_para(text, style=style, keep_next=keep_next))

    def page_break(self) -> None:
        """Insert an explicit page break."""
        self._body.append(
            '<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
            '<w:r><w:br w:type="page"/></w:r></w:p>'
        )

    def _col_widths(self, rows: Sequence[Sequence[Text]], ncols: int, widths_cm: Sequence[float]) -> list[int]:
        if widths_cm:
            if len(widths_cm) != ncols:
                raise ValueError(f"Expected {ncols} column widths, got {len(widths_cm)}.")
            return [_twips(w) for w in widths_cm]
        raw = [4.0] * ncols
        for row in rows:
            for idx, cell in enumerate(row):
                longest = max((_display_width(ln) for ln in _plain_text(cell).split("\n")), default=0)
                raw[idx] = max(raw[idx], float(min(longest + 2, 42)))
        total = sum(raw)
        widths = [max(480, int(round(self._body_w * (w / total)))) for w in raw]
        widths[-1] += self._body_w - sum(widths)
        return widths

    def table(
        self, rows: Sequence[Sequence[Text]], *, header_rows: int = 1, align: Sequence[str] = (),
        widths_cm: Sequence[float] = (), caption: Text = "", note: Text = "", font_pt: float | None = None,
    ) -> None:
        """Add a centered three-line table with repeating headers and unbreakable rows."""
        if not rows or (ncols := max(len(r) for r in rows)) == 0:
            return
        if not 0 <= header_rows <= len(rows):
            raise ValueError("header_rows must be between 0 and the number of rows.")
        if align:
            if len(align) != ncols:
                raise ValueError(f"Expected {ncols} alignments, got {len(align)}.")
            col_aligns = [a.lower() for a in align]
            if any(a not in ("left", "right", "center") for a in col_aligns):
                raise ValueError(f"Unsupported alignment in {align!r}.")
        else:
            col_aligns = ["left"] + ["right"] * (ncols - 1)
        col_w = self._col_widths(rows, ncols, widths_cm)
        if _plain_text(caption):
            self._body.append(_w_para(caption, style="Caption", keep_next=True))
        grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_w)
        borders = (
            "<w:tblBorders>"
            f'{_border("top", "single", 12)}{_border("left", "none")}{_border("bottom", "single", 12)}'
            f'{_border("right", "none")}{_border("insideH", "none")}{_border("insideV", "none")}</w:tblBorders>'
        )
        tbl_pr = (
            f'<w:tblPr><w:tblW w:w="{sum(col_w)}" w:type="dxa"/><w:jc w:val="center"/>{borders}'
            '<w:tblLayout w:type="fixed"/>'
            '<w:tblCellMar><w:top w:w="60" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
            '<w:bottom w:w="60" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr>'
        )
        nrows, tr_xml = len(rows), []
        for r_idx, row in enumerate(rows):
            is_hdr = r_idx < header_rows
            tr_pr = "<w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if is_hdr else "") + "</w:trPr>"
            edges = []
            if r_idx == 0:
                edges.append(_border("top", "single", 12))
            if is_hdr and r_idx == header_rows - 1 and r_idx < nrows - 1:
                edges.append(_border("bottom", "single", 6))
            elif r_idx == nrows - 1:
                edges.append(_border("bottom", "single", 12))
            b_xml = f"<w:tcBorders>{''.join(edges)}</w:tcBorders>" if edges else ""
            style = "TableHeader" if is_hdr else "TableText"
            cells = [
                f'<w:tc><w:tcPr><w:tcW w:w="{col_w[c]}" w:type="dxa"/>{b_xml}<w:vAlign w:val="center"/></w:tcPr>'
                + _w_para(row[c] if c < len(row) else "", style=style, align=col_aligns[c], no_indent=True,
                          font_pt=font_pt)
                + "</w:tc>"
                for c in range(ncols)
            ]
            tr_xml.append(f"<w:tr>{tr_pr}{''.join(cells)}</w:tr>")
        self._body.append(f"<w:tbl>{tbl_pr}<w:tblGrid>{grid}</w:tblGrid>{''.join(tr_xml)}</w:tbl>")
        if _plain_text(note):
            self._body.append(_w_para(note, style="TableNote"))

    def mono(self, lines: Sequence[str], *, columns: int = 1, font_pt: float = 8.5, keep: bool = False) -> None:
        """Add monospace lines; multiple columns fill top to bottom in a borderless table.

        ``keep``: a single column is not split between pages."""
        if columns < 1:
            raise ValueError("columns must be at least 1.")
        if not lines:
            return
        pt_ov = None if math.isclose(font_pt, 8.5) else font_pt
        if columns == 1:
            last = len(lines) - 1
            self._body.extend(_w_para(ln, style="Mono", no_indent=True, font_pt=pt_ov, keep_next=keep and i < last)
                              for i, ln in enumerate(lines))
            return
        per_col = (len(lines) + columns - 1) // columns
        col_w = [self._body_w // columns] * columns
        col_w[-1] += self._body_w - sum(col_w)
        grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_w)
        tbl_pr = (
            f'<w:tblPr><w:tblW w:w="{self._body_w}" w:type="dxa"/><w:jc w:val="center"/>{_no_table_borders()}'
            '<w:tblLayout w:type="fixed"/>'
            '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>'
            '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="120" w:type="dxa"/></w:tblCellMar></w:tblPr>'
        )
        cells = []
        for idx in range(columns):
            chunk = lines[idx * per_col : (idx + 1) * per_col] or [""]
            paras = "".join(_w_para(ln, style="Mono", no_indent=True, font_pt=pt_ov) for ln in chunk)
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{col_w[idx]}" w:type="dxa"/></w:tcPr>{paras}</w:tc>')
        tr_pr = "<w:trPr><w:cantSplit/></w:trPr>" if per_col <= 40 else ""
        self._body.append(f"<w:tbl>{tbl_pr}<w:tblGrid>{grid}</w:tblGrid><w:tr>{tr_pr}{''.join(cells)}</w:tr></w:tbl>")

    def picture(self, png: bytes, *, width_cm: float = 15.0, alt: str = "", caption: Text = "") -> None:
        """Embed a PNG keeping its aspect ratio, stored anonymously as word/media/imageN.png."""
        if width_cm <= 0:
            raise ValueError("width_cm must be positive.")
        px_w, px_h = _png_size(png)
        cx, cy = int(round(width_cm * _CM_TO_EMU)), max(1, int(round(width_cm * _CM_TO_EMU * px_h / px_w)))
        idx = len(self._images) + 1
        rel_name, rid, descr = f"media/image{idx}.png", f"rId{idx + 2}", _attr(alt)
        self._images.append((rel_name, png))
        drawing = (
            f'<w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{idx}" name="Picture {idx}" descr={descr}/>'
            '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{idx}" name="image{idx}.png" descr={descr}/>'
            f'<pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/>'
            '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            "</a:graphicData></a:graphic></wp:inline></w:drawing>"
        )
        keep = "<w:keepNext/>" if _plain_text(caption) else ""
        self._body.append(f'<w:p><w:pPr>{keep}<w:jc w:val="center"/></w:pPr><w:r>{drawing}</w:r></w:p>')
        if _plain_text(caption):
            self._body.append(_w_para(caption, style="Caption"))

    def _styles_xml(self) -> bytes:
        base, rf = self._size_pt, _w_rfonts(self._latin, self._east_asia)
        mono_rf = _w_rfonts("Consolas", self._east_asia, "Courier New")
        ea_lang = self._lang if self._lang.lower().startswith("zh") else "zh-CN"
        # Word sets Latin letters in the East Asian font when their language is Chinese
        latin_lang = "en-US" if self._lang.lower().startswith("zh") else self._lang

        def st(
            sid: str, name: str, sz: float, bold: bool = False, color: str = "000000", before: int = 0,
            after: int = 120, line: int = 276, jc: str = "", keep: bool = False, outline: int | None = None,
            fonts: str = rf, based: str = "Normal", dflt: bool = False, qf: bool = False,
        ) -> str:
            ppr = (["<w:keepNext/>"] if keep else []) + [
                f'<w:spacing w:before="{before}" w:after="{after}" w:line="{line}" w:lineRule="auto"/>',
                '<w:ind w:firstLine="0"/>',
            ]
            if jc:
                ppr.append(f'<w:jc w:val="{jc}"/>')
            if outline is not None:
                ppr.append(f'<w:outlineLvl w:val="{outline}"/>')
            b_xml = "<w:b/><w:bCs/>" if bold else ""
            dflt_attr = ' w:default="1"' if dflt else ""
            qf_xml = "<w:qFormat/>" if qf else ""
            rpr = (
                f'{fonts}{b_xml}<w:color w:val="{color}"/>'
                f'<w:sz w:val="{_half_pt(sz)}"/><w:szCs w:val="{_half_pt(sz)}"/>'
            )
            bo = f'<w:basedOn w:val="{based}"/>' if based else ""
            return (
                f'<w:style w:type="paragraph"{dflt_attr} w:styleId="{sid}">'
                f'<w:name w:val="{name}"/>{bo}{qf_xml}'
                f"<w:pPr>{''.join(ppr)}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>"
            )

        tbl_sz = max(base - 1.0, 9.0)
        styles = [
            st("Normal", "Normal", base, based="", dflt=True, qf=True),
            st("Title", "Title", base + 7.5, True, after=240, jc="center", keep=True, qf=True),
            st("Heading1", "heading 1", base + 3.5, True, before=280, keep=True, outline=0, qf=True),
            st("Heading2", "heading 2", base + 1.5, True, before=200, after=80, keep=True, outline=1, qf=True),
            st("Heading3", "heading 3", base, True, before=140, after=60, keep=True, outline=2),
            st("Caption", "caption", tbl_sz, True, before=160, after=60, line=240, jc="center"),
            st("TableNote", "Table Note", max(base - 2.0, 8.5), color="333333", before=40, after=160, line=240),
            st("TableText", "Table Text", tbl_sz, before=20, after=20, line=240),
            st("TableHeader", "Table Header", tbl_sz, True, before=20, after=20, line=240, based="TableText"),
            st("Mono", "Mono", 8.5, before=0, after=0, line=240, jc="left", fonts=mono_rf),
            st("Footer", "footer", max(base - 1.5, 9.0), before=0, after=0, line=240, jc="center"),
            '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
            '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/></w:tblPr></w:style>',
        ]
        defaults = (
            f'<w:docDefaults><w:rPrDefault><w:rPr>{rf}<w:color w:val="000000"/>'
            f'<w:sz w:val="{_half_pt(base)}"/><w:szCs w:val="{_half_pt(base)}"/>'
            f'<w:lang w:val={_attr(latin_lang)} w:eastAsia={_attr(ea_lang)}/></w:rPr></w:rPrDefault>'
            '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
            "</w:docDefaults>"
        )
        return f'{_XML_HEAD}<w:styles xmlns:w="{_NS_W}">{defaults}{"".join(styles)}</w:styles>'.encode("utf-8")

    def save(self, path: str | os.PathLike[str]) -> None:
        """Write the .docx package atomically to path."""
        defaults = [("rels", _CT_RELS), ("xml", "application/xml")] + ([("png", "image/png")] if self._images else [])
        overrides = [
            ("/word/document.xml", _CT_DOC), ("/word/styles.xml", _CT_WSTYLES),
            ("/word/footer1.xml", _CT_FOOTER), ("/docProps/core.xml", _CT_CORE), ("/docProps/app.xml", _CT_APP),
        ]
        doc_rels = [("rId1", _REL_STYLES, "styles.xml"), ("rId2", _REL_FOOTER, "footer1.xml")]
        footer = (
            f'{_XML_HEAD}<w:ftr xmlns:w="{_NS_W}"><w:p><w:pPr><w:pStyle w:val="Footer"/><w:jc w:val="center"/>'
            '</w:pPr><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE '
            '</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>'
        ).encode("utf-8")
        sect = (
            f'<w:sectPr><w:footerReference w:type="default" r:id="rId2"/>'
            f'<w:pgSz w:w="{self._page_w}" w:h="{self._page_h}"/>'
            f'<w:pgMar w:top="{self._margin}" w:right="{self._margin}" w:bottom="{self._margin}" '
            f'w:left="{self._margin}" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
        )
        document = (
            f'{_XML_HEAD}<w:document xmlns:w="{_NS_W}" xmlns:r="{_NS_R}" '
            f'xmlns:wp="{_NS_WP}" xmlns:a="{_NS_A}" xmlns:pic="{_NS_PIC}">'
            f"<w:body>{''.join(self._body)}{sect}</w:body></w:document>"
        ).encode("utf-8")
        parts: list[tuple[str, bytes]] = [
            ("[Content_Types].xml", _content_types_xml(defaults, overrides)),
            ("_rels/.rels", _rels_xml([
                ("rId1", _REL_DOC, "word/document.xml"), ("rId2", _REL_CORE, "docProps/core.xml"),
                ("rId3", _REL_APP, "docProps/app.xml"),
            ])),
            ("docProps/core.xml", _core_xml(self._title)), ("docProps/app.xml", _app_xml()),
            ("word/document.xml", document), ("word/styles.xml", self._styles_xml()), ("word/footer1.xml", footer),
        ]
        for idx, (rel_name, png) in enumerate(self._images, start=1):
            doc_rels.append((f"rId{idx + 2}", _REL_IMAGE, rel_name))
            parts.append((f"word/{rel_name}", png))
        parts.append(("word/_rels/document.xml.rels", _rels_xml(doc_rels)))
        _write_zip_atomic(path, parts)


def _col_letter(index: int) -> str:
    out = []
    while index > 0:
        index, rem = divmod(index - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out))


def _norm_fill(fill: str) -> str:
    if not fill:
        return ""
    raw = fill.strip().lstrip("#").upper()
    if not _HEX_COLOR_RE.match(raw):
        raise ValueError(f"Invalid hex fill color: {fill!r}.")
    return raw if len(raw) == 8 else f"FF{raw}"


class Sheet:
    """Worksheet storing plain values or Cell objects for Xlsx."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._rows: list[tuple[list[Cell], bool]] = []
        self.widths: list[float] = []
        self.freeze_rows: int = 0

    def row(self, values: Sequence[object]) -> None:
        """Append a data row of plain values or Cell instances."""
        self._rows.append(([v if isinstance(v, Cell) else Cell(v) for v in values], False))

    def header(self, values: Sequence[str]) -> None:
        """Append a bold header row with a thin bottom rule."""
        self._rows.append(([v if isinstance(v, Cell) else Cell(v, bold=True) for v in values], True))


class Xlsx:
    """Minimal Excel (.xlsx) builder with deduplicated styles and literal text strings."""

    def __init__(self, *, title: str = "") -> None:
        self._title = title
        self._sheets: list[Sheet] = []
        self._used_lower: set[str] = set()

    def sheet(self, name: str) -> Sheet:
        """Create a worksheet with a valid, <=31-character, unique name."""
        base = (_BAD_SHEET_RE.sub("_", name).strip().strip("'") or "Sheet")[:31].rstrip("'") or "Sheet"
        candidate, counter = base, 2
        while candidate.lower() in self._used_lower:
            suffix = f"_{counter}"
            candidate = f"{base[: 31 - len(suffix)].rstrip(chr(39))}{suffix}"
            counter += 1
        self._used_lower.add(candidate.lower())
        ws = Sheet(candidate)
        self._sheets.append(ws)
        return ws

    def _build_styles_and_sheets(self) -> tuple[bytes, list[bytes]]:
        fmt_ids: dict[str, int] = {"": 0, "General": 0}
        custom_fmts: list[tuple[int, str]] = []
        fill_ids: dict[str, int] = {"": 0}
        custom_fills: list[str] = []
        xf_ids: dict[tuple[int, int, int, int], int] = {(0, 0, 0, 0): 0}
        xfs: list[tuple[int, int, int, int]] = [(0, 0, 0, 0)]

        def register_style(cell: Cell, is_hdr: bool) -> int:
            fmt = cell.fmt or ""
            if fmt not in fmt_ids:
                fmt_ids[fmt] = 164 + len(custom_fmts)
                custom_fmts.append((fmt_ids[fmt], fmt))
            argb = _norm_fill(cell.fill)
            if argb not in fill_ids:
                fill_ids[argb] = 2 + len(custom_fills)
                custom_fills.append(argb)
            key = (fmt_ids[fmt], 1 if (cell.bold or is_hdr) else 0, fill_ids[argb], 1 if is_hdr else 0)
            if key not in xf_ids:
                xf_ids[key] = len(xfs)
                xfs.append(key)
            return xf_ids[key]

        sheet_bytes: list[bytes] = []
        for ws in self._sheets:
            col_max: dict[int, float] = {}
            rows_xml: list[str] = []
            for r_idx, (cells, is_hdr) in enumerate(ws._rows, start=1):
                c_xml: list[str] = []
                for c_idx, cell in enumerate(cells, start=1):
                    xf = register_style(cell, is_hdr)
                    ref, val, s_attr = f"{_col_letter(c_idx)}{r_idx}", cell.value, (f' s="{xf}"' if xf else "")
                    width_est = 0
                    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
                        if xf:
                            c_xml.append(f'<c r="{ref}"{s_attr}/>')
                    elif isinstance(val, bool):
                        c_xml.append(f'<c r="{ref}"{s_attr} t="b"><v>{1 if val else 0}</v></c>')
                        width_est = 5
                    elif isinstance(val, int):
                        txt = str(val)
                        c_xml.append(f'<c r="{ref}"{s_attr}><v>{txt}</v></c>')
                        width_est = len(txt)
                    elif isinstance(val, float):
                        txt = repr(val)
                        c_xml.append(f'<c r="{ref}"{s_attr}><v>{txt}</v></c>')
                        width_est = min(len(txt), max(len(cell.fmt), 8)) if cell.fmt else len(txt)
                    else:
                        txt = _clean_text(str(val))
                        esc = _esc(txt)
                        c_xml.append(f'<c r="{ref}"{s_attr} t="inlineStr"><is><t{_preserve(txt)}>{esc}</t></is></c>')
                        width_est = max((_display_width(ln) for ln in txt.split("\n")), default=0)
                    col_max[c_idx] = max(col_max.get(c_idx, 0.0), float(width_est))
                rows_xml.append(f'<row r="{r_idx}">{"".join(c_xml)}</row>')

            ncols = max(max(col_max.keys(), default=0), len(ws.widths))
            cols_xml = ""
            if ncols:
                cols = []
                for c in range(1, ncols + 1):
                    auto_w = min(60.0, max(8.0, col_max.get(c, 0.0) + 2))
                    w = float(ws.widths[c - 1]) if c <= len(ws.widths) else auto_w
                    cols.append(f'<col min="{c}" max="{c}" width="{w:.2f}" customWidth="1"/>')
                cols_xml = f"<cols>{''.join(cols)}</cols>"
            if ws.freeze_rows > 0:
                tl = f"A{ws.freeze_rows + 1}"
                views = (
                    '<sheetViews><sheetView workbookViewId="0">'
                    f'<pane ySplit="{ws.freeze_rows}" topLeftCell="{tl}" activePane="bottomLeft" state="frozen"/>'
                    f'<selection pane="bottomLeft" activeCell="{tl}" sqref="{tl}"/></sheetView></sheetViews>'
                )
            else:
                views = '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
            sheet_bytes.append(
                f'{_XML_HEAD}<worksheet xmlns="{_NS_X}">{views}<sheetFormatPr defaultRowHeight="15"/>'
                f"{cols_xml}<sheetData>{''.join(rows_xml)}</sheetData>"
                '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
                "</worksheet>".encode("utf-8")
            )

        num_fmts = ""
        if custom_fmts:
            items = "".join(f'<numFmt numFmtId="{nid}" formatCode={_attr(code)}/>' for nid, code in custom_fmts)
            num_fmts = f'<numFmts count="{len(custom_fmts)}">{items}</numFmts>'
        fonts = (
            '<fonts count="2">'
            '<font><sz val="11"/><color rgb="FF000000"/><name val="Calibri"/><family val="2"/></font>'
            '<font><b/><sz val="11"/><color rgb="FF000000"/><name val="Calibri"/><family val="2"/></font></fonts>'
        )
        fill_items = [
            '<fill><patternFill patternType="none"/></fill>',
            '<fill><patternFill patternType="gray125"/></fill>',
        ] + [
            f'<fill><patternFill patternType="solid"><fgColor rgb="{a}"/>'
            '<bgColor indexed="64"/></patternFill></fill>'
            for a in custom_fills
        ]
        borders = (
            '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
            '<border><left/><right/><top/><bottom style="thin"><color auto="1"/></bottom><diagonal/></border></borders>'
        )
        xf_items = []
        for nid, fid, fill_id, bid in xfs:
            attrs = [f'numFmtId="{nid}"', f'fontId="{fid}"', f'fillId="{fill_id}"', f'borderId="{bid}"', 'xfId="0"']
            for flag, val in (("NumberFormat", nid), ("Font", fid), ("Fill", fill_id), ("Border", bid)):
                if val:
                    attrs.append(f'apply{flag}="1"')
            xf_items.append(f'<xf {" ".join(attrs)}/>')
        styles = (
            f'{_XML_HEAD}<styleSheet xmlns="{_NS_X}">{num_fmts}{fonts}'
            f'<fills count="{len(fill_items)}">{"".join(fill_items)}</fills>{borders}'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            f'<cellXfs count="{len(xfs)}">{"".join(xf_items)}</cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            '<dxfs count="0"/><tableStyles count="0"/></styleSheet>'
        ).encode("utf-8")
        return styles, sheet_bytes

    def save(self, path: str | os.PathLike[str]) -> None:
        """Write the .xlsx package atomically to path."""
        if not self._sheets:
            self.sheet("Sheet1")
        styles_bytes, sheet_bytes = self._build_styles_and_sheets()
        defaults = [("rels", _CT_RELS), ("xml", "application/xml")]
        overrides = [
            ("/xl/workbook.xml", _CT_WB), ("/xl/styles.xml", _CT_XSTYLES),
            ("/docProps/core.xml", _CT_CORE), ("/docProps/app.xml", _CT_APP),
        ]
        wb_rels = [("rId1", _REL_STYLES, "styles.xml")]
        sheet_tags: list[str] = []
        parts: list[tuple[str, bytes]] = [
            ("_rels/.rels", _rels_xml([
                ("rId1", _REL_DOC, "xl/workbook.xml"), ("rId2", _REL_CORE, "docProps/core.xml"),
                ("rId3", _REL_APP, "docProps/app.xml"),
            ])),
            ("docProps/core.xml", _core_xml(self._title)), ("docProps/app.xml", _app_xml()),
            ("xl/styles.xml", styles_bytes),
        ]
        for idx, (ws, data) in enumerate(zip(self._sheets, sheet_bytes), start=1):
            overrides.append((f"/xl/worksheets/sheet{idx}.xml", _CT_SHEET))
            wb_rels.append((f"rId{idx + 1}", _REL_SHEET, f"worksheets/sheet{idx}.xml"))
            sheet_tags.append(f'<sheet name={_attr(ws.name)} sheetId="{idx}" r:id="rId{idx + 1}"/>')
            parts.append((f"xl/worksheets/sheet{idx}.xml", data))
        workbook = (
            f'{_XML_HEAD}<workbook xmlns="{_NS_X}" xmlns:r="{_NS_R}"><sheets>{"".join(sheet_tags)}</sheets></workbook>'
        ).encode("utf-8")
        parts.extend([
            ("xl/workbook.xml", workbook), ("xl/_rels/workbook.xml.rels", _rels_xml(wb_rels)),
            ("[Content_Types].xml", _content_types_xml(defaults, overrides)),
        ])
        _write_zip_atomic(path, parts)
