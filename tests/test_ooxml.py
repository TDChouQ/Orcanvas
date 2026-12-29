"""Tests for the standard-library OOXML (.docx / .xlsx) writers."""

from __future__ import annotations

import math
import posixpath
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib

import pytest

from orcanvas.report.ooxml import Cell, Docx, Run, Xlsx

_NS = {
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
}
_W = f"{{{_NS['w']}}}"
_X = f"{{{_NS['x']}}}"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _make_png(width: int, height: int, rgb: tuple[int, int, int] = (30, 110, 190)) -> bytes:
    """Create a tiny valid RGB PNG using only the standard library."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _check_package(path) -> zipfile.ZipFile:
    """Assert every XML part parses, every relationship resolves, and every part has a content type."""
    zf = zipfile.ZipFile(path, "r")
    names = set(zf.namelist())
    assert "[Content_Types].xml" in names
    assert not any("thumbnail" in n.lower() for n in names)
    assert "docProps/custom.xml" not in names

    ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
    defaults = {el.attrib["Extension"].lower(): el.attrib["ContentType"] for el in ct_root.findall("ct:Default", _NS)}
    overrides = {
        el.attrib["PartName"].lstrip("/"): el.attrib["ContentType"] for el in ct_root.findall("ct:Override", _NS)
    }

    for name in sorted(names):
        if name.endswith((".xml", ".rels")):
            ET.fromstring(zf.read(name))
        if name != "[Content_Types].xml":
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            assert name in overrides or ext in defaults, f"Missing content type for {name}"
        if name.endswith(".rels"):
            rels_root = ET.fromstring(zf.read(name))
            base = posixpath.dirname(posixpath.dirname(name)) if name != "_rels/.rels" else ""
            for rel in rels_root.findall("rel:Relationship", _NS):
                target = rel.attrib["Target"].lstrip("/")
                resolved = posixpath.normpath(posixpath.join(base, target)) if base else target
                assert resolved in names, f"Broken relationship in {name}: {target} -> {resolved}"
    return zf


def _para_text(p: ET.Element) -> str:
    parts: list[str] = []
    for node in p.iter():
        if node.tag == f"{_W}t" and node.text:
            parts.append(node.text)
        elif node.tag == f"{_W}br":
            parts.append("\n")
    return "".join(parts)


def test_docx_package_metadata_styles_and_text(tmp_path):
    doc = Docx(title="Report & <Test>", lang="en-US", latin="Times New Roman", east_asia="SimSun", size_pt=10.5)
    doc.heading("Document Title", level=0)
    doc.heading("Section 1", level=1)
    doc.heading("Sub 1.1", level=2)
    doc.heading("Item 1.1.1", level=3)
    special = '  A & B < C > "D"\x0b 中文\nsecond line'
    doc.paragraph([special, " ", Run("H", bold=True), Run("2", sub=True), Run("O", italic=True), Run("+", sup=True)])
    doc.page_break()
    out = tmp_path / "sample.docx"
    doc.save(out)

    with _check_package(out) as zf:
        core = ET.fromstring(zf.read("docProps/core.xml"))
        assert core.findtext("dc:title", namespaces=_NS) == "Report & <Test>"
        assert (core.findtext("dc:creator", namespaces=_NS) or "") == ""
        assert (core.findtext("cp:lastModifiedBy", namespaces=_NS) or "") == ""
        created = core.findtext("dcterms:created", namespaces=_NS)
        modified = core.findtext("dcterms:modified", namespaces=_NS)
        assert created and created == modified and created.endswith("Z")

        app = ET.fromstring(zf.read("docProps/app.xml"))
        for forbidden in ("Application", "Company", "Template"):
            assert app.find(f"ep:{forbidden}", _NS) is None

        styles = ET.fromstring(zf.read("word/styles.xml"))
        rfonts = styles.find("w:docDefaults/w:rPrDefault/w:rPr/w:rFonts", _NS)
        assert rfonts is not None
        assert rfonts.attrib[f"{_W}ascii"] == "Times New Roman"
        assert rfonts.attrib[f"{_W}eastAsia"] == "SimSun"

        by_id = {s.attrib[f"{_W}styleId"]: s for s in styles.findall("w:style", _NS)}
        assert "Title" in by_id
        for lvl, sid in ((0, "Heading1"), (1, "Heading2"), (2, "Heading3")):
            s = by_id[sid]
            assert s.find(f"w:pPr/w:outlineLvl", _NS).attrib[f"{_W}val"] == str(lvl)
            assert s.find("w:rPr/w:b", _NS) is not None
            assert s.find("w:rPr/w:color", _NS).attrib[f"{_W}val"] == "000000"

        doc_xml = ET.fromstring(zf.read("word/document.xml"))
        paras = doc_xml.findall("w:body/w:p", _NS)
        text = _para_text(paras[4])
        assert text == '  A & B < C > "D" 中文\nsecond line H2O+'
        assert any(t.attrib.get(_XML_SPACE) == "preserve" for t in paras[4].findall(".//w:t", _NS))
        va = [el.attrib[f"{_W}val"] for el in paras[4].findall(".//w:vertAlign", _NS)]
        assert va == ["subscript", "superscript"]

        sect = doc_xml.find("w:body/w:sectPr", _NS)
        pg_sz = sect.find("w:pgSz", _NS)
        assert pg_sz.attrib[f"{_W}w"] == "11906" and pg_sz.attrib[f"{_W}h"] == "16838"
        pg_mar = sect.find("w:pgMar", _NS)
        assert pg_mar.attrib[f"{_W}left"] == "1417" and pg_mar.attrib[f"{_W}top"] == "1417"

        ftr = ET.fromstring(zf.read("word/footer1.xml"))
        assert ftr.find(".//w:jc", _NS).attrib[f"{_W}val"] == "center"
        assert "PAGE" in (ftr.findtext(".//w:instrText", namespaces=_NS) or "")


def test_docx_table_mono_pictures_and_letter(tmp_path):
    doc = Docx(page="Letter")
    doc.table(
        [["Name", "E (Eh)", "Delta"], ["H2O", "-76.38", "0.00"], ["CO2", "-188.5", "1.23"]],
        header_rows=1,
        caption="Table 1. Energies",
        note="Values in Hartree.",
        font_pt=9.0,
    )
    doc.mono(["  C  0.0  0.0  0.0", "  O  0.0  0.0  1.2", "  H  0.0  0.7 -0.5"], columns=2)
    doc.picture(_make_png(200, 100), width_cm=10.0, alt="Fig A", caption="Figure 1")
    doc.picture(_make_png(80, 160), width_cm=4.0, alt="Fig B")
    out = tmp_path / "rich.docx"
    doc.save(out)

    with _check_package(out) as zf:
        assert "word/media/image1.png" in zf.namelist()
        assert "word/media/image2.png" in zf.namelist()
        doc_xml = ET.fromstring(zf.read("word/document.xml"))
        assert doc_xml.find("w:body/w:sectPr/w:pgSz", _NS).attrib[f"{_W}w"] == "12240"

        # Caption before table (keepNext), Note after table
        children = list(doc_xml.find("w:body", _NS))
        assert children[0].find("w:pPr/w:pStyle", _NS).attrib[f"{_W}val"] == "Caption"
        assert children[0].find("w:pPr/w:keepNext", _NS) is not None
        tbl = children[1]
        assert tbl.tag == f"{_W}tbl"
        assert children[2].find("w:pPr/w:pStyle", _NS).attrib[f"{_W}val"] == "TableNote"

        # Three-line table borders & centering
        assert tbl.find("w:tblPr/w:jc", _NS).attrib[f"{_W}val"] == "center"
        tb = tbl.find("w:tblPr/w:tblBorders", _NS)
        assert tb.find("w:top", _NS).attrib[f"{_W}sz"] == "12"
        assert tb.find("w:bottom", _NS).attrib[f"{_W}sz"] == "12"
        assert tb.find("w:left", _NS).attrib[f"{_W}val"] == "none"
        assert tb.find("w:insideH", _NS).attrib[f"{_W}val"] == "none"
        assert tb.find("w:insideV", _NS).attrib[f"{_W}val"] == "none"

        rows = tbl.findall("w:tr", _NS)
        assert len(rows) == 3
        assert rows[0].find("w:trPr/w:tblHeader", _NS) is not None
        assert all(r.find("w:trPr/w:cantSplit", _NS) is not None for r in rows)
        hdr_bottom = rows[0].find("w:tc/w:tcPr/w:tcBorders/w:bottom", _NS)
        assert hdr_bottom is not None and hdr_bottom.attrib[f"{_W}sz"] == "6"
        aligns = [tc.find("w:p/w:pPr/w:jc", _NS).attrib[f"{_W}val"] for tc in rows[1].findall("w:tc", _NS)]
        assert aligns == ["left", "right", "right"]
        indents = [tc.find("w:p/w:pPr/w:ind", _NS).attrib[f"{_W}firstLine"] for tc in rows[1].findall("w:tc", _NS)]
        assert all(val == "0" for val in indents)

        # 2-column mono fills top-to-bottom in order and preserves leading spaces
        mono_tbl = children[3]
        mono_cols = mono_tbl.findall("w:tr/w:tc", _NS)
        assert len(mono_cols) == 2
        assert [_para_text(p) for p in mono_cols[0].findall("w:p", _NS)] == [
            "  C  0.0  0.0  0.0",
            "  O  0.0  0.0  1.2",
        ]
        assert [_para_text(p) for p in mono_cols[1].findall("w:p", _NS)] == ["  H  0.0  0.7 -0.5"]
        assert all(t.attrib.get(_XML_SPACE) == "preserve" for t in mono_tbl.findall(".//w:t", _NS))

        # Picture sizes preserve aspect ratio
        extents = doc_xml.findall(".//wp:extent", _NS)
        assert len(extents) == 2
        assert int(extents[0].attrib["cx"]) == 3600000
        assert int(extents[0].attrib["cy"]) == 1800000
        assert int(extents[1].attrib["cx"]) == 1440000
        assert int(extents[1].attrib["cy"]) == 2880000
        doc_prs = doc_xml.findall(".//wp:docPr", _NS)
        assert [d.attrib["descr"] for d in doc_prs] == ["Fig A", "Fig B"]


def test_xlsx_values_styles_sheet_names_and_metadata(tmp_path):
    wb = Xlsx(title="Energies & Results")
    ws1 = wb.sheet("Bad:Name/With*Chars?[1]ThatIsWayTooLongForExcelLimit")
    ws1_dup = wb.sheet("Bad:Name/With*Chars?[1]ThatIsWayTooLongForExcelLimit")
    ws_empty = wb.sheet("")
    ws_case = wb.sheet("sheet")
    ws1.freeze_rows = 1
    ws1.header(["Label", "Energy", "Flag", "FormulaText"])
    val = -76.3847291048231
    ws1.row([
        '  &<>"\x0b 中文',
        Cell(val, fmt="0.000000", bold=True, fill="FFF2CC"),
        True,
        "=1+1",
    ])
    ws1.row([None, math.nan, math.inf, Cell(val, fmt="0.000000", bold=True, fill="FFF2CC")])
    ws1_dup.row([1, 2])
    ws_empty.row(["ok"])
    ws_case.row(["case"])
    out = tmp_path / "sample.xlsx"
    wb.save(out)

    with _check_package(out) as zf:
        core = ET.fromstring(zf.read("docProps/core.xml"))
        assert core.findtext("dc:title", namespaces=_NS) == "Energies & Results"
        assert (core.findtext("dc:creator", namespaces=_NS) or "") == ""
        assert (core.findtext("cp:lastModifiedBy", namespaces=_NS) or "") == ""
        app = ET.fromstring(zf.read("docProps/app.xml"))
        assert app.find("ep:Application", _NS) is None

        wb_xml = ET.fromstring(zf.read("xl/workbook.xml"))
        names = [el.attrib["name"] for el in wb_xml.findall("x:sheets/x:sheet", _NS)]
        assert len(names) == 4
        assert len({n.lower() for n in names}) == 4
        assert all(len(n) <= 31 for n in names)
        for n in names:
            assert not any(ch in n for ch in "\\/*?:[]")

        styles = ET.fromstring(zf.read("xl/styles.xml"))
        assert styles.find("x:fonts/x:font/x:name", _NS).attrib["val"] == "Calibri"
        assert styles.find("x:fonts/x:font/x:sz", _NS).attrib["val"] == "11"
        assert styles.find("x:numFmts/x:numFmt", _NS).attrib["formatCode"] == "0.000000"
        xfs = styles.findall("x:cellXfs/x:xf", _NS)
        # Default + header bold/bottom + styled numeric cell => exactly 3 unique cellXfs
        assert len(xfs) == 3

        s1 = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        pane = s1.find("x:sheetViews/x:sheetView/x:pane", _NS)
        assert pane is not None and pane.attrib["ySplit"] == "1" and pane.attrib["state"] == "frozen"

        cells = {c.attrib["r"]: c for c in s1.findall(".//x:sheetData/x:row/x:c", _NS)}
        assert cells["A2"].attrib["t"] == "inlineStr"
        assert cells["A2"].findtext("x:is/x:t", namespaces=_NS) == '  &<>" 中文'
        assert cells["A2"].find("x:is/x:t", _NS).attrib.get(_XML_SPACE) == "preserve"
        assert cells["B2"].findtext("x:v", namespaces=_NS) == repr(val)
        assert cells["C2"].attrib["t"] == "b" and cells["C2"].findtext("x:v", namespaces=_NS) == "1"
        assert cells["D2"].attrib["t"] == "inlineStr"
        assert cells["D2"].find("x:f", _NS) is None
        assert cells["D2"].findtext("x:is/x:t", namespaces=_NS) == "=1+1"
        assert "A3" not in cells and "B3" not in cells and "C3" not in cells
        assert cells["D3"].attrib["s"] == cells["B2"].attrib["s"]

        cols = s1.findall("x:cols/x:col", _NS)
        assert all(8.0 <= float(c.attrib["width"]) <= 60.0 for c in cols)


def test_save_propagates_oserror(tmp_path):
    missing = tmp_path / "does_not_exist" / "file.docx"
    with pytest.raises(OSError):
        Docx().save(missing)
    with pytest.raises(OSError):
        Xlsx().save(tmp_path / "does_not_exist" / "file.xlsx")
