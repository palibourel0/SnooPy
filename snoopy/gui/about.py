"""Help ▸ À propos de SnooPy : auteur, affiliation, licence, logo de l'équipe."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .. import __version__
from .i18n import tr
from .theme import css, is_light

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")
LICENSE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "LICENSE")
MANUAL_FILE = os.path.join(os.path.dirname(LICENSE_FILE), "docs", "MANUAL.pdf")
MANUAL_FILE_EN = os.path.join(os.path.dirname(LICENSE_FILE), "docs", "MANUAL_en.pdf")


def manual_file() -> str:
    """Manuel dans la langue de l'interface (l'autre s'il manque)."""
    from . import i18n
    first, other = (MANUAL_FILE_EN, MANUAL_FILE) if i18n.LANG == "en" else (MANUAL_FILE, MANUAL_FILE_EN)
    return first if os.path.exists(first) else other

AUTHOR = "Paul-Antoine Libourel"
EMAIL = "pa.libourel@cnrs.fr"
WEBSITE = "http://palibourel.cnrs.fr"
REPO = "https://github.com/palibourel0/PySleep"
AFFILIATION = "CNRS, Center for Functional and Evolutionary Ecology (CEFE)"
LICENSE_NAME = "GNU General Public License v3.0"
LICENSE_URL = "https://www.gnu.org/licenses/gpl-3.0.html"


def logo_path():
    """Logo de l'équipe SLEEEP, version adaptée au thème (clair / sombre)."""
    p = os.path.join(RES, "logo_sleeep.png" if is_light() else "logo_sleeep_dark.png")
    return p if os.path.exists(p) else os.path.join(RES, "logo_sleeep.png")


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("À propos de SnooPy"))
        logo = QLabel()
        pm = QPixmap(logo_path())
        if not pm.isNull():
            logo.setPixmap(pm.scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        credit = QLabel(f"{tr('Équipe SLEEEP')}<br><span style='font-size:small'>"
                        f"{tr('Logo')} : Aurélien Legrand</span>")
        credit.setAlignment(Qt.AlignHCenter)
        credit.setStyleSheet(css("color:#7f88b5;"))
        left = QVBoxLayout()
        left.addWidget(logo)
        left.addWidget(credit)
        left.addStretch()

        link = css("color:#7aa2f7;")
        a = f"style='{link}'"
        text = QLabel(
            f"<h2 style='margin-bottom:0'>SnooPy <span style='font-size:small; font-weight:normal'>"
            f"{tr('version')} {__version__}</span></h2>"
            f"<p>{tr('Analyse et scorage du sommeil sur des enregistrements électrophysiologiques, '
                     'accélérométriques et vidéo.')}</p>"
            f"<p><b>{tr('Auteur')}</b><br>{AUTHOR}<br>"
            f"<a {a} href='mailto:{EMAIL}'>{EMAIL}</a><br>"
            f"<a {a} href='{WEBSITE}'>{WEBSITE}</a></p>"
            f"<p><b>{tr('Affiliation')}</b><br>{AFFILIATION}</p>"
            f"<p><b>{tr('Licence')}</b><br>{LICENSE_NAME}<br>"
            f"<span style='font-size:small'>{tr('Logiciel libre : vous pouvez le redistribuer et le modifier selon '
                                                'les termes de la GPL v3. Il est fourni SANS AUCUNE GARANTIE.')}"
            f"</span><br><a {a} href='{LICENSE_URL}'>{LICENSE_URL}</a></p>"
            f"<p><b>{tr('Code source')}</b><br><a {a} href='{REPO}'>{REPO}</a></p>"
            f"<p><b>{tr('Développement')}</b><br>{tr('Outil de programmation : Claude Opus 5.5 (Anthropic).')}</p>"
            f"<p>© {AUTHOR}, CNRS</p>")
        text.setTextFormat(Qt.RichText)
        text.setOpenExternalLinks(True)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextBrowserInteraction)
        text.setMinimumWidth(380)

        top = QHBoxLayout()
        top.addLayout(left)
        top.addSpacing(12)
        top.addWidget(text, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        if os.path.exists(LICENSE_FILE):
            b = QPushButton(tr("Texte de la licence…"))
            b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(LICENSE_FILE)))
            bb.addButton(b, QDialogButtonBox.ActionRole)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(bb)
