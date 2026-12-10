"""Rapport Markdown -> PDF (A4, tableaux bordés, titres colorés) avec Qt seul (QTextDocument +
QPdfWriter) : pas de dépendance. Paysage automatique si un tableau a beaucoup de colonnes."""
from __future__ import annotations

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import (QColor, QFont, QPageLayout, QPageSize, QPdfWriter, QTextCursor, QTextDocument,
                           QTextFrameFormat, QTextLength)

DPI = 96                                  # unités du document = pixels à 96 dpi (polices en points)
MARGIN_MM = 15
ACCENT = QColor("#3d59a1")
WIDE_COLUMNS = 9                          # au-delà : page en paysage


def _max_columns(md: str) -> int:
    return max((ln.count("|") - 1 for ln in md.splitlines() if ln.lstrip().startswith("|")), default=0)


def markdown_pdf(md: str, path: str, title: str = "", landscape: bool | None = None) -> int:
    """Écrit `md` (Markdown GitHub) en PDF dans `path` ; renvoie le nombre de pages.
    landscape None : paysage si un tableau dépasse WIDE_COLUMNS colonnes."""
    if landscape is None:
        landscape = _max_columns(md) > WIDE_COLUMNS
    writer = QPdfWriter(path)
    writer.setResolution(DPI)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4),
                                     QPageLayout.Landscape if landscape else QPageLayout.Portrait,
                                     QMarginsF(MARGIN_MM, MARGIN_MM, MARGIN_MM, MARGIN_MM), QPageLayout.Millimeter))
    writer.setTitle(title)
    writer.setCreator("SnooPy")
    page = writer.pageLayout().paintRectPixels(DPI)

    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setDefaultFont(QFont("Segoe UI", 9))
    doc.setMarkdown(md, QTextDocument.MarkdownDialectGitHub)
    doc.setPageSize(QSizeF(page.width(), page.height() - 30))

    block, cur, tables = doc.begin(), QTextCursor(doc), []
    while block.isValid():
        lvl = block.blockFormat().headingLevel()
        if lvl:
            cur.setPosition(block.position())
            cur.setPosition(block.position() + block.length() - 1, QTextCursor.KeepAnchor)
            cf = cur.charFormat()
            cf.setForeground(ACCENT if lvl > 1 else QColor("#1a1b26"))
            cf.setFontPointSize({1: 18, 2: 13, 3: 11}.get(lvl, 10))
            cur.mergeCharFormat(cf)
            bf = block.blockFormat()
            bf.setTopMargin({1: 0, 2: 16, 3: 10}.get(lvl, 6))
            bf.setBottomMargin(5)
            cur.setBlockFormat(bf)
        tab = QTextCursor(block).currentTable()
        if tab is not None and all(tab is not x for x in tables):
            tables.append(tab)
        block = block.next()
    for tab in tables:
        t = tab.format()
        t.setBorder(0.8)
        t.setBorderBrush(QColor("#9aa0b8"))
        t.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
        t.setBorderCollapse(True)
        t.setCellPadding(3)
        t.setCellSpacing(0)
        t.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        tab.setFormat(t)
        for c in range(tab.columns()):
            cell = tab.cellAt(0, c)
            f = cell.format()
            f.setBackground(QColor("#e8eaf3"))
            cell.setFormat(f)
    doc.print_(writer)                        # pagination + numéros de page
    return doc.pageCount()
