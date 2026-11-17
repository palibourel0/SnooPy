"""Le manuel (docs/MANUAL.md -> docs/MANUAL.pdf) reste cohérent avec le dépôt."""
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DOCS = os.path.join(ROOT, "docs")


def test_manual_images_exist():
    md = open(os.path.join(DOCS, "MANUAL.md"), encoding="utf-8").read()
    imgs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", md)
    assert imgs
    missing = [p for p in imgs if not os.path.exists(os.path.join(DOCS, p))]
    assert not missing, f"captures manquantes (python tools/manual_shots.py) : {missing}"


def test_manual_pdf_present():
    pdf = os.path.join(DOCS, "MANUAL.pdf")
    assert os.path.exists(pdf), "python tools/build_manual.py"
    with open(pdf, "rb") as f:
        assert f.read(5) == b"%PDF-"


def test_manual_file_path_matches_spec():
    from pysleep.gui.about import MANUAL_FILE
    assert os.path.normcase(os.path.abspath(MANUAL_FILE)) == os.path.normcase(os.path.abspath(
        os.path.join(DOCS, "MANUAL.pdf")))
    spec = open(os.path.join(ROOT, "pysleep.spec"), encoding="utf-8").read()
    assert '"MANUAL.pdf"' in spec
