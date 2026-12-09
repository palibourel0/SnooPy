"""Generate docs/MANUAL.pdf (French) and docs/MANUAL_en.pdf (English) from
docs/MANUAL.md and docs/MANUAL_en.md (Qt only, nothing to install).

Usage: python tools/build_manual.py [--preview FOLDER]
  --preview: also writes each page as PNG (visual check without a PDF reader)."""
import os
import re
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":                         # hors écran, Qt ne trouve pas seul les polices Windows
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, QUrl  # noqa: E402
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QPageLayout, QPageSize, QPainter,  # noqa: E402
                           QPdfWriter, QTextCursor, QTextDocument, QTextFormat, QTextFrameFormat, QTextImageFormat,
                           QTextLength, QTextTableFormat)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DOCS = os.path.join(ROOT, "docs")
MANUALS = [("MANUAL.md", "MANUAL.pdf", "SnooPy — Manuel d'utilisation"),
           ("MANUAL_en.md", "MANUAL_en.pdf", "SnooPy — User manual")]
DPI = 96                                     # unités du document = pixels à 96 dpi
MARGIN_MM = 16
ACCENT = QColor("#3b5bdb")


def build(preview=None, SRC=None, OUT=None, title=""):
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # noqa: F841
    with open(SRC, encoding="utf-8") as f:
        md = f.read()
    md = re.sub(r"\]\((?!https?:)([^)]+\.md)\)", r"](\1)", md)
    # "<word>" outside `code` is read as an HTML tag: everything after it disappears from the PDF
    bad = []
    for n, line in enumerate(md.splitlines(), 1):
        plain = re.sub(r"`[^`]*`", "", line)
        if re.search(r"(?<![\\])<[A-Za-zÀ-ɏ][^<>]*>", plain):
            bad.append(f"  line {n}: {line.strip()[:100]}")
    if bad:
        raise SystemExit(f"{os.path.basename(SRC)}: '<…>' outside `code` (write \\<…\\> or `<…>`):\n"
                         + "\n".join(bad))

    writer = QPdfWriter(OUT)
    writer.setResolution(DPI)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait,
                                     QMarginsF(MARGIN_MM, MARGIN_MM, MARGIN_MM, MARGIN_MM),
                                     QPageLayout.Millimeter))
    writer.setTitle(title)
    writer.setCreator("SnooPy tools/build_manual.py")
    page = writer.pageLayout().paintRectPixels(DPI)
    width = page.width()

    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setBaseUrl(QUrl.fromLocalFile(DOCS + "/"))
    font = QFont("Segoe UI", 10)
    doc.setDefaultFont(font)
    doc.setDefaultStyleSheet("")
    doc.setMarkdown(md, QTextDocument.MarkdownDialectGitHub)
    doc.setPageSize(QSizeF(page.width(), page.height() - 30))   # bas de page : numéro

    # mise en forme : images à la largeur de la page, tableaux bordés, titres colorés
    block = doc.begin()
    cur = QTextCursor(doc)
    tables = []
    while block.isValid():
        lvl = block.blockFormat().headingLevel()
        if lvl:
            cur.setPosition(block.position())
            cur.setPosition(block.position() + block.length() - 1, QTextCursor.KeepAnchor)
            cf = cur.charFormat()
            cf.setForeground(ACCENT if lvl > 1 else QColor("#1a1b26"))
            cf.setFontPointSize({1: 22, 2: 15, 3: 12}.get(lvl, 11))
            cur.mergeCharFormat(cf)
            bf = block.blockFormat()
            bf.setTopMargin({1: 0, 2: 22, 3: 12}.get(lvl, 8))
            bf.setBottomMargin(6)
            cur.setBlockFormat(bf)
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            fmt = frag.charFormat()
            if fmt.isImageFormat():
                im = fmt.toImageFormat()
                img = QImage(os.path.join(DOCS, im.name()))
                if not img.isNull():
                    w = min(img.width() * 0.6, width)     # captures d'écran : ~ taille du texte
                    h = img.height() * w / img.width()
                    if h > page.height() * 0.62:          # images très hautes : bornées
                        h = page.height() * 0.62
                        w = img.width() * h / img.height()
                    nf = QTextImageFormat(im)
                    nf.setWidth(w)
                    nf.setHeight(h)
                    c = QTextCursor(doc)
                    c.setPosition(frag.position())
                    c.setPosition(frag.position() + frag.length(), QTextCursor.KeepAnchor)
                    c.setCharFormat(nf)
                else:
                    print("image introuvable :", im.name())
            it += 1
        tab = QTextCursor(block).currentTable()
        if tab is not None and all(tab is not x for x in tables):
            tables.append(tab)
        block = block.next()

    for tab in tables:                       # tableaux bordés, pleine largeur, en-tête grisé
        t = tab.format()
        t.setBorder(0.8)
        t.setBorderBrush(QColor("#9aa0b8"))
        t.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
        t.setBorderCollapse(True)
        t.setCellPadding(4)
        t.setCellSpacing(0)
        t.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        tab.setFormat(t)
        for c in range(tab.columns()):
            cell = tab.cellAt(0, c)
            f = cell.format()
            f.setBackground(QColor("#e8eaf3"))
            cell.setFormat(f)

    doc.print_(writer)                       # pagination + numéros de page
    print("PDF :", os.path.normpath(OUT), f"({doc.pageCount()} pages)")

    if preview:
        os.makedirs(preview, exist_ok=True)
        ps = doc.pageSize()
        for i in range(doc.pageCount()):
            img = QImage(int(ps.width()), int(ps.height()), QImage.Format_RGB32)
            img.fill(QColor("white"))
            p = QPainter(img)
            p.translate(0, -i * ps.height())
            doc.drawContents(p, QRectF(0, i * ps.height(), ps.width(), ps.height()))
            p.end()
            img.save(os.path.join(preview, f"page_{i + 1:02d}.png"))
        print("preview:", preview)


if __name__ == "__main__":
    pv = sys.argv[sys.argv.index("--preview") + 1] if "--preview" in sys.argv else None
    for src, out, title in MANUALS:
        if os.path.isfile(os.path.join(DOCS, src)):
            build(os.path.join(pv, os.path.splitext(src)[0]) if pv else None,
                  os.path.join(DOCS, src), os.path.join(DOCS, out), title)
