"""PDF report with a common style (from geo-project-template): map, table and text.

A report is a list of blocks (heading, text, figure, table, page break)
laid out with the same header, footer, fonts, colours and page numbering in
every project. Table rows can be highlighted, for example the rows that
failed a check.

Informe PDF con una hoja de estilo común: encabezado, pie de página,
numeración "página X de Y" y tablas con filas resaltadas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)


@dataclass
class ReportStyle:
    """Everything that should look the same in every report of the portfolio."""

    pagesize: tuple[float, float] = A4
    margin: float = 18 * mm
    font: str = "Helvetica"
    font_bold: str = "Helvetica-Bold"
    accent: str = "#2f5d50"
    text: str = "#1f2a24"
    muted: str = "#5b6660"
    line: str = "#dfe2dc"
    header_fill: str = "#e6ece8"
    highlight_fill: str = "#f9d6d5"   # rows flagged by ``highlight``
    body_size: float = 9.5
    author: str = ""                  # written to the PDF metadata
    page_label: str = "Page {page} of {total}"

    def landscape(self) -> "ReportStyle":
        return ReportStyle(**{**self.__dict__, "pagesize": landscape(self.pagesize)})


# Blocks -------------------------------------------------------------------

@dataclass
class Heading:
    text: str


@dataclass
class Text:
    text: str                         # simple markup allowed: <b>, <i>, <br/>


@dataclass
class Figure:
    path: str | Path
    caption: str = ""
    width_fraction: float = 1.0       # share of the text width


@dataclass
class TableBlock:
    data: pd.DataFrame
    caption: str = ""
    highlight: Callable[[pd.Series], bool | str] | str | None = None  # row test (True or a colour) or boolean column
    number_format: str = "{:,.2f}"
    col_widths: list[float] | None = None  # fractions of the text width


class PageBreakBlock:
    pass


Block = Heading | Text | Figure | TableBlock | PageBreakBlock


# Page furniture -----------------------------------------------------------

class _NumberedCanvas(canvas.Canvas):
    """Canvas that knows the total page count, for "Page X of Y"."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self._draw_furniture(total)
            super().showPage()
        super().save()

    def _draw_furniture(self, total: int) -> None:
        s: ReportStyle = self._report_style
        width, height = self._pagesize
        m = s.margin
        self.setStrokeColor(colors.HexColor(s.accent))
        self.setLineWidth(1.2)
        self.line(m, height - m + 4 * mm, width - m, height - m + 4 * mm)
        self.setFont(s.font_bold, 8.5)
        self.setFillColor(colors.HexColor(s.accent))
        self.drawString(m, height - m + 6 * mm, self._report_title)
        self.setFont(s.font, 8.5)
        self.setFillColor(colors.HexColor(s.muted))
        self.drawRightString(width - m, height - m + 6 * mm, self._report_date)
        self.setStrokeColor(colors.HexColor(s.line))
        self.setLineWidth(0.6)
        self.line(m, m - 5 * mm, width - m, m - 5 * mm)
        self.drawString(m, m - 9 * mm, self._report_footer)
        self.drawRightString(width - m, m - 9 * mm, s.page_label.format(page=self._pageNumber, total=total))


def _canvas_maker(style: ReportStyle, title: str, footer: str, when: str):
    class _Canvas(_NumberedCanvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._report_style = style
            self._report_title = title
            self._report_footer = footer
            self._report_date = when
    return _Canvas


# Building -----------------------------------------------------------------

def _styles(s: ReportStyle) -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("body", fontName=s.font, fontSize=s.body_size, leading=s.body_size * 1.4,
                          textColor=colors.HexColor(s.text), alignment=TA_LEFT, spaceAfter=6)
    return {
        "title": ParagraphStyle("title", parent=base, fontName=s.font_bold, fontSize=20, leading=24,
                                textColor=colors.HexColor(s.accent), spaceAfter=4),
        "subtitle": ParagraphStyle("subtitle", parent=base, fontSize=11, leading=15,
                                   textColor=colors.HexColor(s.muted), spaceAfter=14),
        "heading": ParagraphStyle("heading", parent=base, fontName=s.font_bold, fontSize=13,
                                  leading=17, spaceBefore=10, spaceAfter=6),
        "body": base,
        "caption": ParagraphStyle("caption", parent=base, fontSize=8, leading=10.5,
                                  textColor=colors.HexColor(s.muted), spaceBefore=3, spaceAfter=10),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8, leading=10, spaceAfter=0),
        "cell_head": ParagraphStyle("cell_head", parent=base, fontName=s.font_bold, fontSize=8,
                                    leading=10, spaceAfter=0),
    }


def _figure(block: Figure, frame_width: float, st) -> list:
    path = Path(block.path)
    if not path.exists():
        raise FileNotFoundError(path)
    img = Image(str(path))
    width = frame_width * block.width_fraction
    img.drawHeight = img.imageHeight * width / img.imageWidth
    img.drawWidth = width
    parts = [img]
    if block.caption:
        parts.append(Paragraph(block.caption, st["caption"]))
    return [KeepTogether(parts)]


def _table(block: TableBlock, frame_width: float, s: ReportStyle, st) -> list:
    df = block.data
    flagged = [False] * len(df)
    if isinstance(block.highlight, str):
        flagged = df[block.highlight].astype(bool).tolist()
    elif callable(block.highlight):
        flagged = [block.highlight(row) or False for _, row in df.iterrows()]

    def cell(value):
        if isinstance(value, float):
            text = "" if pd.isna(value) else block.number_format.format(value)
        else:
            text = "" if value is None else str(value)
        return Paragraph(text, st["cell"])

    rows = [[Paragraph(str(c), st["cell_head"]) for c in df.columns]]
    rows += [[cell(v) for v in record] for record in df.itertuples(index=False)]
    widths = ([frame_width * f for f in block.col_widths] if block.col_widths
              else [frame_width / len(df.columns)] * len(df.columns))
    table = Table(rows, colWidths=widths, repeatRows=1)
    commands = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(s.header_fill)),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor(s.line)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for i, flag in enumerate(flagged, start=1):
        if flag:
            colour = flag if isinstance(flag, str) else s.highlight_fill
            commands.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor(colour)))
    table.setStyle(TableStyle(commands))
    parts = [table]
    if block.caption:
        parts.append(Paragraph(block.caption, st["caption"]))
    return parts


def build_report(
    out_pdf: str | Path,
    title: str,
    blocks: Iterable[Block],
    *,
    subtitle: str = "",
    footer: str = "",
    when: date | str | None = None,
    style: ReportStyle | None = None,
) -> Path:
    """Write the report and return its path.

    ``footer`` is printed on every page next to the page number (for example
    the project name and the data source). ``when`` defaults to today.
    """
    style = style or ReportStyle()
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    when = (when or date.today())
    when = when.isoformat() if isinstance(when, date) else str(when)
    st = _styles(style)
    doc = SimpleDocTemplate(
        str(out_pdf), pagesize=style.pagesize,
        leftMargin=style.margin, rightMargin=style.margin,
        topMargin=style.margin + 6 * mm, bottomMargin=style.margin + 4 * mm,
        title=title, author=style.author, subject=subtitle,
    )
    frame_width = doc.width
    story = [Paragraph(title, st["title"])]
    if subtitle:
        story.append(Paragraph(subtitle, st["subtitle"]))
    for block in blocks:
        if isinstance(block, Heading):
            story.append(Paragraph(block.text, st["heading"]))
        elif isinstance(block, Text):
            story.append(Paragraph(block.text, st["body"]))
        elif isinstance(block, Figure):
            story += _figure(block, frame_width, st)
        elif isinstance(block, TableBlock):
            story += _table(block, frame_width, style, st)
        elif isinstance(block, PageBreakBlock):
            story.append(PageBreak())
        else:
            raise TypeError(f"Unknown block: {block!r}")
        story.append(Spacer(1, 2))
    doc.build(story, canvasmaker=_canvas_maker(style, title, footer, when))
    return out_pdf
