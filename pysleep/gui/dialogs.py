"""Dialogues : réglages de l'application, plage d'affichage des voies."""
from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from .display import unit_prefix
from .i18n import tr
from .theme import css


def settings() -> QSettings:
    return QSettings("PySleep", "PySleep")


# ---------------------------------------------------------------------------
SCORE_STYLES = [("band", "Bandeau coloré au-dessus des voies"), ("shade", "Ombrage coloré sur toutes les voies"),
                ("both", "Bandeau + ombrage")]


def show_density() -> bool:
    """Afficher l'hypnodensité des hypnogrammes qui en ont une (Options ▸ Scorage)."""
    return settings().value("score/density", True, type=bool)


def score_style():
    """Affichage du scorage : (style, hauteur du bandeau en px, opacité de l'ombrage 0-255)."""
    s = settings()
    st = s.value("score/style", "band")
    return (st if st in ("band", "shade", "both") else "band",
            int(s.value("score/band_px", 12, type=int)), int(round(2.55 * s.value("score/shade_pct", 13, type=int))))


PLAY_MODES = (("cursor", "Le curseur avance (la page tourne au bord)"),
              ("scroll", "Les signaux défilent (curseur fixe)"))


class SettingsDialog(QDialog):
    """Options générales, un onglet par menu : Général, Affichage, Scorage, Navigateur."""
    TABS = ("general", "display", "scoring", "navigator")

    def __init__(self, parent=None, tab=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QSpinBox, QTabWidget
        self.setWindowTitle(tr("Options"))
        s = settings()
        # --- Général
        self.lang = QComboBox()
        self.lang.addItem("English", "en")
        self.lang.addItem("Français", "fr")
        self.lang.setCurrentIndex(0 if s.value("language", "en") == "en" else 1)
        self._lang0 = self.lang.currentData()
        from .theme import THEMES
        self.theme = QComboBox()
        for k, lbl in THEMES:
            self.theme.addItem(tr(lbl), k)
        self.theme.setCurrentIndex(max(0, self.theme.findData(s.value("theme", "dark"))))
        self._theme0 = self.theme.currentData()
        self.play_mode = QComboBox()                 # lecture : le curseur avance, ou les signaux défilent
        for k, lbl in PLAY_MODES:
            self.play_mode.addItem(tr(lbl), k)
        self.play_mode.setCurrentIndex(max(0, self.play_mode.findData(s.value("play_mode", "cursor"))))
        self.details = QCheckBox(tr("Afficher fréquence et plage dans la liste des voies"))
        self.details.setChecked(s.value("show_details", False, type=bool))
        # --- Affichage
        self.amp = QComboBox()
        for k, lbl in (("auto", "Automatique (µV / mV / V selon l'amplitude)"), ("µ", "µV"), ("m", "mV"), ("", "V")):
            self.amp.addItem(tr(lbl), k)
        self.amp.setCurrentIndex(max(0, self.amp.findData(s.value("amp_unit", "µ"))))
        self.label_px = QSpinBox(minimum=36, maximum=200, value=int(s.value("lane_label_px", 80, type=int)),
                                 suffix=" px")
        self.label_px.setToolTip(tr("Les noms plus longs sont abrégés à la fin"))
        self.rscale = QCheckBox(tr("Échelle Y à droite des tracés"))
        self.rscale.setChecked(s.value("right_scale", True, type=bool))
        self.gl = QCheckBox(tr("Accélération OpenGL (expérimental)"))
        self.gl.setChecked(s.value("opengl", False, type=bool))
        # --- Scorage
        st, bpx, _a = score_style()
        self.sstyle = QComboBox()
        for k, lbl in SCORE_STYLES:
            self.sstyle.addItem(tr(lbl), k)
        self.sstyle.setCurrentIndex(max(0, self.sstyle.findData(st)))
        self.band_px = QSpinBox(minimum=4, maximum=40, value=bpx, suffix=" px")
        self.shade = QSpinBox(minimum=3, maximum=60, value=int(s.value("score/shade_pct", 13, type=int)), suffix=" %")
        self.density = QCheckBox(tr("Afficher l'hypnodensité quand elle existe (probabilité de chaque état)"))
        self.density.setChecked(s.value("score/density", True, type=bool))
        self.density.setToolTip(tr("Scorage automatique : aires empilées aux couleurs des états, dans le bandeau "
                                   "et le navigateur ; sinon, la couleur de l'état choisi."))
        self.autosave = QCheckBox(tr("Enregistrement automatique du scorage"))
        self.autosave.setChecked(s.value("score/autosave", True, type=bool))
        self.autosave_s = QSpinBox(minimum=2, maximum=600, value=int(s.value("score/autosave_s", 10, type=int)),
                                   suffix=" s")
        self.autosave_s.setToolTip(tr("Enregistré après ce délai sans nouvelle modification ; en scorage continu, "
                                      "au moins une fois par minute"))
        self.autosave.toggled.connect(self.autosave_s.setEnabled)
        self.autosave_s.setEnabled(self.autosave.isChecked())
        # --- Navigateur
        self.hyp = QComboBox()
        for k, lbl in (("both", "Couleur + hypnogramme chiffré"), ("colors", "Couleur seule"),
                       ("steps", "Hypnogramme chiffré seul"), ("none", "Masqué")):
            self.hyp.addItem(tr(lbl), k)
        cur = {(True, True): "both", (True, False): "colors", (False, True): "steps", (False, False): "none"}[
            (s.value("nav/hyp_colors", True, type=bool), s.value("nav/hyp_steps", True, type=bool))]
        self.hyp.setCurrentIndex(self.hyp.findData(cur))
        self.nav_files = QCheckBox(tr("Fichiers de données (.bin)"), checked=s.value("nav/files", True, type=bool))
        self.nav_videos = QCheckBox(tr("Fichiers vidéo"), checked=s.value("nav/videos", True, type=bool))

        def page(rows):
            w = QWidget()
            f = QFormLayout(w)
            for lbl, wd in rows:
                if lbl:
                    f.addRow(tr(lbl), wd)
                else:
                    f.addRow(wd)
            return w
        self.tabs = QTabWidget()
        self.tabs.addTab(page([("Langue (au prochain démarrage)", self.lang),
                                ("Thème (au prochain démarrage)", self.theme),
                                ("Lecture", self.play_mode), ("", self.details)]), tr("Général"))
        self.tabs.addTab(page([("Unité de tension", self.amp), ("Largeur max. des noms de voies", self.label_px),
                               ("", self.rscale), ("", self.gl)]), tr("Affichage"))
        sp = page([])
        self._track_rows(sp.layout())
        self.tabs.addTab(sp, tr("Scorage"))
        self.tabs.addTab(page([("Hypnogramme", self.hyp), ("", self.nav_files),
                               ("", self.nav_videos)]), tr("Navigateur"))
        if tab in self.TABS:
            self.tabs.setCurrentIndex(self.TABS.index(tab))
        self.sstyle.currentIndexChanged.connect(self._vis)
        self._vis()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addWidget(bb)

    def _track_rows(self, form):
        """Onglet Scorage : 1) affichage de CHAQUE piste (hypnogrammes, événements, marqueurs)
        sur les signaux : ombrage / bandeau / les deux ; 2) apparence commune à toutes les
        pistes : hauteur du bandeau, intensité de l'ombrage."""
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton
        from .scoring import DISPLAY_CHOICES
        self._ev_combos = []
        ctx = getattr(self.parent(), "ctx", None)
        self._ctx = ctx
        rec = getattr(ctx, "rec", None)
        tracks = list(rec.tracks) if rec is not None else []
        kinds = {"Epoch": tr("hypnogramme"), "Event": tr("événements"), "Marker": tr("marqueurs")}
        form.addRow(QLabel(f"<b>{tr('Affichage des pistes sur les signaux')}</b>"))
        if not tracks:
            lab = QLabel(tr("Aucune piste : ouvrez un enregistrement."))
            lab.setStyleSheet(css("color:#7f88b5;"))
            form.addRow(lab)
        for t in tracks:
            cb = QComboBox()
            for key, lbl in DISPLAY_CHOICES:
                cb.addItem(tr(lbl), key)
            cb.setCurrentIndex(max(0, cb.findData(ctx.scoring.display_of(t))))
            h = QHBoxLayout()
            h.addWidget(cb, 1)
            if t.kind == "Event":
                b = QPushButton(tr("Propriétés…"))
                b.clicked.connect(lambda _=False, t=t: ctx.scoring.edit_event_track(t, self))
                h.addWidget(b)
            form.addRow(f"{t.name}  ({kinds.get(t.kind, t.kind)})", h)
            self._ev_combos.append((t, cb))
        note = QLabel(tr("Ombrage : couleur sur les signaux (événements : sur leur voie s'ils en ont une ; "
                         "marqueurs : trait vertical). Bandeau : ligne colorée au-dessus des voies."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))
        form.addRow(note)
        sep = QLabel(f"<b>{tr('Apparence (toutes les pistes)')}</b>")
        sep.setStyleSheet("margin-top:10px;")
        form.addRow(sep)
        form.addRow(tr("Hauteur du bandeau"), self.band_px)
        form.addRow(tr("Intensité de l'ombrage"), self.shade)
        form.addRow(tr("Nouveaux hypnogrammes"), self.sstyle)
        self.sstyle.setToolTip(tr("Affichage par défaut d'un hypnogramme qui n'a pas encore de réglage"))
        form.addRow(self.density)
        sep2 = QLabel(f"<b>{tr('Enregistrement')}</b>")
        sep2.setStyleSheet("margin-top:10px;")
        form.addRow(sep2)
        form.addRow(self.autosave)
        form.addRow(tr("après"), self.autosave_s)

    def _vis(self):
        pass                                          # hauteur et intensité : toujours (toutes les pistes)

    def save(self) -> bool:
        """Enregistre ; renvoie True si la langue a changé."""
        s = settings()
        s.setValue("language", self.lang.currentData())
        s.setValue("theme", self.theme.currentData())
        self.theme_changed = self.theme.currentData() != self._theme0
        s.setValue("show_details", self.details.isChecked())
        s.setValue("play_mode", self.play_mode.currentData())
        s.setValue("right_scale", self.rscale.isChecked())
        s.setValue("opengl", self.gl.isChecked())
        s.setValue("amp_unit", self.amp.currentData())
        s.setValue("lane_label_px", self.label_px.value())
        from .display import set_amp_prefix
        set_amp_prefix(self.amp.currentData())
        s.setValue("score/style", self.sstyle.currentData())
        s.setValue("score/band_px", self.band_px.value())
        s.setValue("score/shade_pct", self.shade.value())
        s.setValue("score/density", self.density.isChecked())
        s.setValue("score/autosave", self.autosave.isChecked())
        s.setValue("score/autosave_s", self.autosave_s.value())
        h = self.hyp.currentData()
        s.setValue("nav/hyp_colors", h in ("both", "colors"))
        s.setValue("nav/hyp_steps", h in ("both", "steps"))
        s.setValue("nav/files", self.nav_files.isChecked())
        s.setValue("nav/videos", self.nav_videos.isChecked())
        for t, cb in getattr(self, "_ev_combos", []):           # affichage de chaque piste
            if cb.currentData() != self._ctx.scoring.display_of(t):
                self._ctx.scoring.set_display(t, cb.currentData())
        return self.lang.currentData() != self._lang0


# ---------------------------------------------------------------------------
def acq_group(ctx, lane):
    """Groupe d'acquisition d'ORIGINE d'une voie, même filtrée (sa voie calculée a son propre groupe)."""
    from .display import spec_groups
    gs = spec_groups(lane.traces[0].spec, ctx.factory)
    return gs[0] if len(gs) == 1 else lane.traces[0].channel.group


def add_group_targets(combo, ctx, lane):
    """Cibles élargies communes (plage d'affichage, filtres) : groupe d'affichage,
    groupe d'acquisition, unité, toutes les voies."""
    if lane.group:                                   # groupe d'affichage (créé par l'utilisateur)
        n_g = sum(1 for l in ctx.lanes if l.group == lane.group)
        combo.addItem(f"{tr('le groupe')} « {lane.group} » ({n_g})", "dgroup")
    g = acq_group(ctx, lane)
    n_a = sum(1 for l in ctx.lanes if acq_group(ctx, l) is g)
    combo.addItem(f"{tr('toutes les voies du groupe d acquisition')} {g.name} ({n_a})", "group")
    if lane.unit:
        combo.addItem(f"{tr('toutes les voies en')} {lane.unit}", "unit")
    combo.addItem(tr("toutes les voies"), "all")


def group_targets(ctx, lane, mode):
    """Voies visées par une cible de add_group_targets (None = cible non élargie)."""
    if mode == "dgroup":
        return [l for l in ctx.lanes if l.group == lane.group]
    if mode == "group":
        g = acq_group(ctx, lane)
        return [l for l in ctx.lanes if acq_group(ctx, l) is g]
    if mode == "unit":
        return [l for l in ctx.lanes if l.unit == lane.unit]
    if mode == "all":
        return list(ctx.lanes)
    return None


class RangeDialog(QDialog):
    """Plage d'affichage (min / max) d'une ou plusieurs voies.

    Les valeurs sont saisies avec un préfixe adapté (µV, mV...). « Appliquer à »
    permet d'affecter la même plage à la sélection, à tout un groupe
    d'acquisition, à toutes les voies d'une même unité, ou à toutes les voies.
    """

    def __init__(self, ctx, lanes, fit=None, parent=None):
        super().__init__(parent)
        self.ctx, self.lanes, self.fit = ctx, lanes, fit
        lane = lanes[0]
        self.setWindowTitle(f"{tr('Plage d\'affichage')} — {lane.name}")
        lo, hi = lane.range
        self.unit = lane.unit
        self.factor, shown = unit_prefix(max(abs(lo), abs(hi)), self.unit, lane.amp_unit)

        def spin(v):
            sp = QDoubleSpinBox()
            sp.setRange(-1e12, 1e12)
            sp.setDecimals(4)
            sp.setValue(v / self.factor)
            sp.setSuffix(f" {shown}" if shown else "")
            sp.setKeyboardTracking(False)
            return sp
        self.smin, self.smax = spin(lo), spin(hi)
        self.sym = QCheckBox(tr("Symétrique (±)"))
        self.sym.setChecked(abs(lo + hi) <= 1e-9 * max(1e-30, abs(hi - lo)))
        self.smax.valueChanged.connect(self._sym_from_max)
        self.sym.toggled.connect(lambda on: on and self._sym_from_max(self.smax.value()))

        self.target = QComboBox()
        self.target.addItem(tr("cette voie"), "one")
        sel = [l for l in ctx.selected if l is not lane]
        if len(ctx.selected) > 1 and lane in ctx.selected:
            self.target.addItem(f"{tr('les voies sélectionnées')} ({len(ctx.selected)})", "sel")
        add_group_targets(self.target, ctx, lane)
        if len(lanes) > 1 or (len(ctx.selected) > 1 and lane in ctx.selected):
            self.target.setCurrentIndex(1)                # plusieurs voies sélectionnées : toutes par défaut
        del sel

        fitb = QPushButton(tr("Valeurs actuelles (fenêtre)"))
        fitb.clicked.connect(self._fit)
        fitb.setEnabled(fit is not None)

        form = QFormLayout()
        form.addRow(tr("Maximum"), self.smax)
        form.addRow(tr("Minimum"), self.smin)
        form.addRow("", self.sym)
        form.addRow(tr("Appliquer à"), self.target)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        h = QHBoxLayout()
        h.addWidget(fitb)
        h.addStretch()
        h.addWidget(bb)
        lay = QVBoxLayout(self)
        from .display import spec_color
        info = QLabel(", ".join(f"<span style='color:{spec_color(t.spec, ctx.factory, ctx.rec)}'>■</span> "
                                f"{t.channel.name} ({t.channel.group.name}, {t.channel.fs:g} Hz)" for t in lane.traces))
        info.setStyleSheet(css("color: #565f89;"))
        info.setWordWrap(True)
        lay.addWidget(info)
        lay.addLayout(form)
        lay.addLayout(h)

    def _sym_from_max(self, v):
        if self.sym.isChecked():
            self.smin.blockSignals(True)
            self.smin.setValue(-abs(v))
            self.smin.blockSignals(False)

    def _fit(self):
        lo, hi = self.fit(self.lanes[0])
        self.sym.setChecked(False)
        self.smin.setValue(lo / self.factor)
        self.smax.setValue(hi / self.factor)

    def targets(self):
        lane = self.lanes[0]
        mode = self.target.currentData()
        if mode == "one":
            return [lane]
        if mode == "sel":
            return list(self.ctx.selected)
        return group_targets(self.ctx, lane, mode)

    def _apply(self):
        lo, hi = self.smin.value() * self.factor, self.smax.value() * self.factor
        if hi == lo:
            hi = lo + abs(lo or 1) * 1e-3
        for l in self.targets():
            l.set_range(lo, hi)
        if self.target.currentData() == "dgroup":        # plage imposée par le groupe : la mettre à jour aussi
            g = next((g for g in self.ctx.groups if g.name == self.lanes[0].group), None)
            if g is not None and g.use_range:
                g.lo, g.hi = lo, hi
        self.ctx.channelsChanged.emit()
        self.accept()
