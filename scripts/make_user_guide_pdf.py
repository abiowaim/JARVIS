#!/usr/bin/env python3
"""Generate documentation/JARVIS-User-Guide.pdf from the Markdown source.

Uses reportlab (pip install reportlab). Deliberately simple: headings,
paragraphs, bullet/numbered lists and tables from the Markdown are rendered
with a clean JARVIS-blue style. Re-run after editing the .md:

    python scripts/make_user_guide_pdf.py
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "documentation" / "JARVIS-User-Guide.md"
DST = ROOT / "documentation" / "JARVIS-User-Guide.pdf"


def inline(text: str) -> str:
    """Markdown inline markup -> reportlab mini-HTML."""
    text = html.escape(text.strip())
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", text)
    text = re.sub(r"`([^`]+?)`", r"<font face='Courier'>\1</font>", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # links -> text
    return text


def parse(md: str):
    """Yield (kind, payload) blocks: h1/h2/h3, p, ul, ol, table, hr."""
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("### "):
            yield "h3", stripped[4:]
            i += 1
        elif stripped.startswith("## "):
            yield "h2", stripped[3:]
            i += 1
        elif stripped.startswith("# "):
            yield "h1", stripped[2:]
            i += 1
        elif re.fullmatch(r"-{3,}|\*{3,}", stripped):
            yield "hr", ""
            i += 1
        elif stripped.startswith("|") and i + 1 < len(lines) and \
                re.fullmatch(r"\|[\s:|-]+\|", lines[i + 1].strip()):
            rows = []
            header = [c.strip() for c in stripped.strip("|").split("|")]
            rows.append(header)
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            yield "table", rows
        elif re.match(r"^[-*] ", stripped):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*] ", lines[i]):
                items.append(re.sub(r"^\s*[-*] ", "", lines[i]).strip())
                i += 1
            yield "ul", items
        elif re.match(r"^\d+[.)] ", stripped):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+[.)] ", lines[i]):
                items.append(re.sub(r"^\s*\d+[.)] ", "", lines[i]).strip())
                i += 1
            yield "ol", items
        else:
            para = [stripped]
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(
                    r"^(#{1,3} |[-*] |\d+[.)] |\||-{3,}$)", lines[i].strip()):
                para.append(lines[i].strip())
                i += 1
            yield "p", " ".join(para)


def build() -> Path:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import (HRFlowable, ListFlowable, ListItem,
                                        Paragraph, SimpleDocTemplate, Spacer,
                                        Table, TableStyle)
    except ImportError:
        sys.exit("reportlab is required:  pip install reportlab")

    accent = colors.HexColor("#0e7490")
    dark = colors.HexColor("#0f172a")
    styles = {
        "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=24,
                             leading=29, textColor=dark, spaceAfter=4 * mm),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=15,
                             leading=19, textColor=accent,
                             spaceBefore=7 * mm, spaceAfter=2.5 * mm),
        "h3": ParagraphStyle("h3", fontName="Helvetica-Bold", fontSize=12,
                             leading=15, textColor=dark,
                             spaceBefore=5 * mm, spaceAfter=2 * mm),
        "p": ParagraphStyle("p", fontName="Helvetica", fontSize=10.5,
                            leading=15, alignment=TA_LEFT, spaceAfter=2.5 * mm),
        "li": ParagraphStyle("li", fontName="Helvetica", fontSize=10.5,
                             leading=15, spaceAfter=1.2 * mm),
        "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=10,
                               leading=13.5),
        "cellh": ParagraphStyle("cellh", fontName="Helvetica-Bold", fontSize=10,
                                leading=13.5, textColor=colors.white),
    }

    story = []
    for kind, payload in parse(SRC.read_text(encoding="utf-8")):
        if kind in ("h1", "h2", "h3", "p"):
            story.append(Paragraph(inline(payload), styles[kind]))
        elif kind in ("ul", "ol"):
            story.append(ListFlowable(
                [ListItem(Paragraph(inline(it), styles["li"])) for it in payload],
                bulletType="bullet" if kind == "ul" else "1",
                leftIndent=8 * mm, bulletFontSize=10.5))
            story.append(Spacer(1, 2 * mm))
        elif kind == "table":
            data = [[Paragraph(inline(c), styles["cellh" if r == 0 else "cell"])
                     for c in row] for r, row in enumerate(payload)]
            table = Table(data, colWidths=[62 * mm, 108 * mm], repeatRows=1)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), accent),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                 [colors.white, colors.HexColor("#ecfeff")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#a5f3fc")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]))
            story.append(table)
            story.append(Spacer(1, 3 * mm))
        elif kind == "hr":
            story.append(HRFlowable(width="100%", color=accent, spaceAfter=3 * mm))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(20 * mm, 12 * mm,
                          "JARVIS User Guide v2.0.0 - ClickLytics")
        canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(DST), pagesize=A4,
                            leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title="JARVIS User Guide v2.0.0",
                            author="ClickLytics")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return DST


if __name__ == "__main__":
    out = build()
    print(f"Wrote {out} ({out.stat().st_size:,} bytes)")
