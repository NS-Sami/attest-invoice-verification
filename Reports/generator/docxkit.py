"""Small helpers over python-docx: styled paragraphs, tables, fields."""
from __future__ import annotations

import re

from docx import Document
from docx.enum.section import WD_ORIENT  # noqa: F401
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

NAVY = RGBColor(0x1F, 0x38, 0x64)
TOKEN = re.compile(r"(\*\*.+?\*\*|\[\[.+?\]\])")


class Doc:
    def __init__(self):
        self.d = Document()
        sec = self.d.sections[0]
        sec.page_height, sec.page_width = Pt(792), Pt(612)  # US Letter, as in the proposal
        for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
            setattr(sec, side, Pt(72))
        st = self.d.styles["Normal"]
        st.font.name = "Calibri"
        st.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
        st.font.size = Pt(11)
        st.paragraph_format.space_after = Pt(5)
        st.paragraph_format.line_spacing = 1.08
        for lvl, size in ((1, 13), (2, 12), (3, 11)):
            h = self.d.styles[f"Heading {lvl}"]
            rf = h.element.get_or_add_rPr().get_or_add_rFonts()
            for att in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
                rf.attrib.pop(qn(att), None)
            h.font.name = "Calibri"
            rf.set(qn("w:eastAsia"), "Calibri")
            h.font.size = Pt(size)
            h.font.color.rgb = RGBColor(0, 0, 0)
            h.font.bold = True
            h.font.italic = False
            h.paragraph_format.space_before = Pt(14 if lvl == 1 else 10)
            h.paragraph_format.space_after = Pt(4)
            h.paragraph_format.keep_with_next = True
        self.table_no = 0
        self.fig_no = 0

    # ── text ────────────────────────────────────────────────────────────────
    def _runs(self, par, text, size=None, italic=False, bold=False):
        for part in TOKEN.split(text):
            if not part:
                continue
            if part.startswith("**") and part.endswith("**"):
                r = par.add_run(part[2:-2])
                r.bold = True
            elif part.startswith("[[") and part.endswith("]]"):
                r = par.add_run("[" + part[2:-2] + "]")
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW
            else:
                r = par.add_run(part)
            if size:
                r.font.size = Pt(size)
            if italic:
                r.italic = True
            if bold:
                r.bold = True
        return par

    def h(self, text, level=1):
        return self.d.add_heading(text, level=level)

    def p(self, text, size=None, italic=False, align=None, after=None):
        par = self._runs(self.d.add_paragraph(), text, size=size, italic=italic)
        if align == "center":
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if after is not None:
            par.paragraph_format.space_after = Pt(after)
        return par

    def lead(self, lead, contributors):
        self.p(f"**Lead:** {lead}  |  **Contributors:** {contributors}", size=10, italic=True)

    def bullets(self, items, size=None):
        for it in items:
            it = full_stop(it)
            par = self.d.add_paragraph(style="List Bullet")
            par.paragraph_format.space_after = Pt(2)
            self._runs(par, it, size=size)

    def numbered(self, items):
        for it in items:
            it = full_stop(it)
            par = self.d.add_paragraph(style="List Number")
            par.paragraph_format.space_after = Pt(2)
            self._runs(par, it)

    def page_break(self):
        self.d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ── tables and figures ──────────────────────────────────────────────────
    def caption(self, text):
        par = self.d.add_paragraph()
        r = par.add_run(text)
        r.bold, r.font.size = True, Pt(11)
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.paragraph_format.space_after = Pt(4)
        par.paragraph_format.keep_with_next = True

    def table(self, title, headers, rows, widths=None, size=9.5, bold_last=False):
        self.table_no += 1
        cols = len(headers)
        size = 11 if cols <= 3 else (10.5 if cols <= 5 else max(size, 9))
        self.caption(f"Table {self.table_no}: {title}")
        t = self.d.add_table(rows=1, cols=len(headers))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, htxt in enumerate(headers):
            cell = t.rows[0].cells[i]
            cell.text = ""
            par = cell.paragraphs[0]
            r = par.add_run(htxt)
            r.bold, r.font.size = True, Pt(size)
            shade(cell, "F2F2F2")
        _repeat_header(t.rows[0])
        for ri, row in enumerate(rows):
            new_row = t.add_row()
            _no_split(new_row)
            cells = new_row.cells
            for i, val in enumerate(row):
                cells[i].text = ""
                par = cells[i].paragraphs[0]
                par.paragraph_format.space_after = Pt(0)
                self._runs(par, str(val), size=size, bold=bold_last and ri == len(rows) - 1)
        if widths:
            for row in t.rows:
                for i, w in enumerate(widths):
                    row.cells[i].width = Cm(w)
        self.d.add_paragraph().paragraph_format.space_after = Pt(2)
        return t

    def figure(self, path, title, width_cm=16):
        self.fig_no += 1
        par = self.d.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.add_run().add_picture(path, width=Cm(width_cm))
        par.paragraph_format.keep_with_next = True
        cap = self.d.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = cap.add_run(f"Figure {self.fig_no}: {title}")
        r.font.size = Pt(11)
        cap.paragraph_format.space_after = Pt(10)

    # ── fields ──────────────────────────────────────────────────────────────
    def toc(self):
        par = self.d.add_paragraph()
        _field(par, 'TOC \\o "1-2" \\h \\z \\u', "Right-click and choose Update Field to build the contents.")

    def page_numbers(self):
        footer = self.d.sections[0].footer
        par = footer.paragraphs[0]
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _field(par, "PAGE", "1", size=10)

    def save(self, path):
        self.d.save(path)


def full_stop(text):
    """Every list item ends with a full stop, as in the proposal."""
    t = text.rstrip()
    if t.endswith((".", "?", "!", ":")) or t.endswith(".]]"):
        return t
    return t + "."


def shade(cell, hex_fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


def _no_split(row):
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:cantSplit")
    el.set(qn("w:val"), "true")
    trPr.append(el)


def _repeat_header(row):
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trPr.append(el)


def _field(par, instr, placeholder, size=None):
    def run_with(child):
        r = OxmlElement("w:r")
        if size:
            rPr = OxmlElement("w:rPr")
            sz = OxmlElement("w:sz")
            sz.set(qn("w:val"), str(int(size * 2)))
            rPr.append(sz)
            r.append(rPr)
        r.append(child)
        par._p.append(r)

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    run_with(begin)
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = instr
    run_with(it)
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    run_with(sep)
    t = OxmlElement("w:t")
    t.text = placeholder
    run_with(t)
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_with(end)
