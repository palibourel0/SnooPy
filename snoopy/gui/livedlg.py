"""Dialogues de réglage « en direct » des voies : chaque changement est appliqué
immédiatement à l'affichage (Annuler rétablit l'état d'origine).

* TFLaneDialog   : voie temps-fréquence (méthode, fréquences, fenêtre, palette, limites) ;
* BandLaneDialog : voie « amplitude dans une bande » (bande, Hilbert / RMS, lissage,
                   affichage en courbe ou en code couleur, palette).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QVBoxLayout, QWidget)

from ..core.derived import base_spec, spec_label, wrap
from .i18n import tr
from .theme import css

LANE_CMAPS = ["inferno", "viridis", "magma", "plasma", "turbo", "cividis", "CET-L4", "CET-D1", "CET-R4", "grey"]


def run_dialog(d):
    """Point d'entrée unique (remplaçable dans les tests hors écran)."""
    return d.exec()


class _NoWheel(QObject):
    """Molette ignorée sur un champ qui n'a pas le focus : on ne change plus une valeur
    par accident en faisant défiler le dialogue (ex. f max passé à 0.6 Hz)."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Wheel and not obj.hasFocus():
            ev.ignore()
            return True
        return False


_NO_WHEEL = None


def no_wheel(*widgets):
    global _NO_WHEEL
    if _NO_WHEEL is None:
        _NO_WHEEL = _NoWheel()
    for w in widgets:
        w.setFocusPolicy(Qt.StrongFocus)
        w.installEventFilter(_NO_WHEEL)


def _hint():
    h = QLabel(tr("Les changements s'appliquent immédiatement."))
    h.setStyleSheet(css("color:#565f89;"))
    return h


def _row(*widgets):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        h.addWidget(x)
    return w


# ---------------------------------------------------------------------------
class TFParamsEdit(QWidget):
    """Formulaire COMMUN des réglages spectraux (TF des voies, TF de tout
    l'enregistrement, power spectrum). Seuls les paramètres de la méthode
    choisie sont affichés :
      MTT : fenêtre, pas, NW (tapers = 2·NW − 1, automatique) · Welch : fenêtre, pas,
      sous-fenêtre · Ondelettes : type (Morlet : cycles ; Paul / DOG : ordre), pas ·
      Superlets : cycles de base, ordre.
    context : "lane" (pas 0 = automatique), "full" (pas obligatoire), "psd" (pas inutile)."""
    changed = Signal()
    ALL = ("multitaper", "stft", "welch", "wavelet", "superlet")   # stft : anciens réglages
    WIN = ("multitaper", "stft", "welch")
    FIELDS = [  # clé, libellé, min, max, décimales (None = entier), méthodes
        ("fmin", "f min (Hz)", 0.01, 1000, 2, ALL),
        ("fmax", "f max (Hz)", 0.1, 5000, 2, ALL),
        ("win", "Fenêtre (s)", 0.05, 600, 2, WIN),
        ("step", "Pas temporel (s)", 0.0, 600, 2, ALL),
        ("nw", "Produit temps-bande NW", 0.5, 20, 1, ("multitaper",)),
        ("welch_sub", "Sous-fenêtre (s)", 0.05, 60, 2, ("welch",)),
        ("cycles", "Cycles", 1, 30, 1, ("wavelet", "superlet")),
        ("order", "Ordre de l'ondelette", 1, 20, None, ("wavelet",)),
        ("sl_order", "Ordre des superlets", 1, 30, None, ("superlet",)),
        ("df", "Pas en fréquence (Hz)", 0.01, 10, 2, ("wavelet", "superlet")),
    ]
    TIPS = {
        "win": "Longueur de chaque segment analysé",
        "step": "Décalage entre deux colonnes du temps-fréquence",
        "nw": "Produit temps-bande : résolution en fréquence = ±NW / fenêtre. Plus grand = spectre plus "
              "lisse (plus de tapers moyennés) mais moins fin. Tapers utilisés : 2·NW − 1",
        "welch_sub": "Longueur des sous-fenêtres moyennées dans chaque segment",
        "cycles": "Nombre d'oscillations dans l'ondelette (plus = meilleure résolution en fréquence)",
        "order": "Ordre m de l'ondelette de Paul (petit = plus localisée dans le temps)",
        "sl_order": "Nombre d'ondelettes combinées (cycles, 2×cycles, …) : plus = plus fin en fréquence, plus lent",
        "df": "Écart entre deux fréquences calculées. Plus petit = image plus fine verticalement mais calcul "
              "plus long ; la finesse réelle en fréquence dépend des cycles / de l'ordre",
    }

    def __init__(self, params, context="full", parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QSpinBox

        from ..core.spectral import FULL_TF_DEFAULT, TF_METHODS, WAVELETS
        self.context = context
        p = dict(FULL_TF_DEFAULT, **{k: v for k, v in (params or {}).items() if v is not None})
        self.method = QComboBox()
        for k, lbl in TF_METHODS:
            self.method.addItem(tr(lbl), k)
        self.method.setCurrentIndex(max(0, self.method.findData(p["method"])))
        self.wavelet = QComboBox()
        for k, lbl in WAVELETS:
            self.wavelet.addItem(tr(lbl), k)
        self.wavelet.setCurrentIndex(max(0, self.wavelet.findData(p.get("wavelet", "morlet"))))
        if self.method.findData(p["method"]) < 0:          # ancienne méthode (STFT) -> MTT
            self.method.setCurrentIndex(0)
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.addRow(tr("Méthode"), self.method)
        self.form.addRow(tr("Ondelette"), self.wavelet)
        self.w = {}
        for key, lbl, lo, hi, dec, _m in self.FIELDS:
            if key == "step" and context == "full":
                lo = 0.05
            if dec is None:
                sp = QSpinBox(minimum=int(lo), maximum=int(hi), value=int(p[key]))
            else:
                sp = QDoubleSpinBox(decimals=dec, minimum=lo, maximum=hi, value=float(p[key]))
            if key in ("fmin", "fmax", "df"):
                sp.setSuffix(" Hz")
            if key == "step" and context == "lane":
                sp.setSpecialValueText(tr("auto (selon le zoom)"))
            if key in self.TIPS:
                sp.setToolTip(tr(self.TIPS[key]))
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(lambda *_: self.changed.emit())
            self.form.addRow(tr(lbl), sp)
            self.w[key] = sp
        # résolution obtenue (MTT / Welch) : conséquence des réglages, pas un réglage en plus
        self.res = QLabel()
        self.res.setStyleSheet(css("color:#7f88b5;"))
        self.form.addRow(tr("Résolution"), self.res)
        for k_ in ("win", "nw", "welch_sub", "fmin", "fmax", "df"):
            self.w[k_].valueChanged.connect(lambda *_: self._res())
        no_wheel(self.method, self.wavelet, *self.w.values())
        self.method.currentIndexChanged.connect(lambda *_: (self._vis(), self.changed.emit()))
        self.wavelet.currentIndexChanged.connect(lambda *_: (self._vis(), self.changed.emit()))
        self._vis()

    def _vis(self):
        m, wv = self.method.currentData(), self.wavelet.currentData()
        self.form.setRowVisible(self.wavelet, m == "wavelet")
        for key, _l, _a, _b, _d, methods in self.FIELDS:
            on = m in methods
            if key == "cycles" and m == "wavelet":
                on = wv == "morlet"
            if key == "order":
                on = m == "wavelet" and wv == "paul"
            if key == "step" and self.context == "psd":
                on = False
            self.form.setRowVisible(self.w[key], on)
        lbl = self.form.labelForField(self.w["cycles"])
        if lbl is not None:
            lbl.setText(tr("Cycles de base") if m == "superlet" else tr("Cycles"))
        self._res()

    def n_freqs(self):
        """Nombre de fréquences entre f min et f max avec ces réglages."""
        m = self.method.currentData()
        span = self.w["fmax"].value() - self.w["fmin"].value()
        if m == "multitaper":
            step = 1 / max(self.w["win"].value(), 1e-9)
        elif m == "welch":
            step = 1 / max(min(self.w["welch_sub"].value(), self.w["win"].value()), 1e-9)
        else:
            step = max(self.w["df"].value(), 1e-9)
        return int(span / step) + 1 if span > 0 else 0

    def _res(self):
        from ..core.spectral import mt_tapers
        m = self.method.currentData()
        win = self.w["win"].value()
        txt = ""
        if m == "multitaper":
            nw = self.w["nw"].value()
            txt = f"± {nw / max(win, 1e-9):.3g} Hz · {mt_tapers(nw)} tapers"
        elif m == "welch":
            sub = min(self.w["welch_sub"].value(), win)
            txt = f"{1 / max(sub, 1e-9):.3g} Hz · {max(1, int(2 * win / max(sub, 1e-9)) - 1)} {tr('sous-fenêtres')}"
        n = self.n_freqs()
        bad = n < 2
        if bad:
            txt = f"⚠ {tr('moins de 2 fréquences entre f min et f max : rien à afficher')}"
        self.res.setText(txt)
        self.res.setStyleSheet("color:#f7768e;" if bad else "color:#7f88b5;")
        self.form.setRowVisible(self.res, bool(txt))

    def visible_keys(self):
        return [k for k, sp in self.w.items() if self.form.isRowVisible(sp)]

    def values(self):
        v = {k: sp.value() for k, sp in self.w.items()}
        v["method"] = self.method.currentData()
        v["wavelet"] = self.wavelet.currentData()
        if v["fmax"] <= v["fmin"]:
            v["fmax"] = v["fmin"] + 0.1
        return v

    def summary(self):
        v = self.values()
        m = dict(self.method.itemData(i) and (self.method.itemData(i), self.method.itemText(i))
                 for i in range(self.method.count()))[v["method"]]
        if v["method"] in self.WIN:
            return f"{m} · {v['win']:g} s"
        if v["method"] == "wavelet":
            return f"{self.wavelet.currentText()}"
        return f"{m}"


# ---------------------------------------------------------------------------
class TFLaneDialog(QDialog):
    """Voie temps-fréquence : réglages spectraux communs + affichage (dB, palette, limites)."""

    def __init__(self, ctx, lanes, view=None, parent=None, created=False):
        super().__init__(parent)
        from .process import TF_DEFAULT
        self.ctx, self.lanes, self.view, self.created = ctx, lanes, view, created
        self.orig = [dict(l.tf or {}) for l in lanes]
        p = dict(TF_DEFAULT, **(lanes[0].tf or {}))
        self.setWindowTitle(f"{tr('Temps-fréquence')} — {lanes[0].name if len(lanes) == 1 else f'{len(lanes)} voies'}")
        self.tfp = TFParamsEdit(p, context="lane")
        from ..core.spectral import TF_SCALES, tf_scale
        self.db = QComboBox()                      # échelle d'affichage
        for k, lbl in TF_SCALES:
            self.db.addItem(tr(lbl), k)
        self.db.setCurrentIndex(max(0, self.db.findData(tf_scale(p))))
        self.db.setToolTip(tr("dB blanchi : compense la décroissance en 1/f^α, les basses et les hautes "
                              "fréquences sont lisibles dans la même palette.\nz-score : chaque fréquence "
                              "par rapport à sa moyenne sur tout l'enregistrement (montre les changements)."))
        self.alpha = QDoubleSpinBox(decimals=2, minimum=0.0, maximum=4.0, singleStep=0.25,
                                    value=float(p.get("alpha", 1.0)), prefix="α = ")
        self.alpha.setKeyboardTracking(False)
        self.cmap = QComboBox()
        self.cmap.addItems(LANE_CMAPS)
        self.cmap.setCurrentText(p.get("cmap", "inferno"))
        clim = p.get("clim")
        self.auto = QCheckBox(tr("Auto"), checked=not clim)
        lo, hi = clim or self._auto_levels()
        self.vmin = QDoubleSpinBox(decimals=1, minimum=-1e6, maximum=1e6, value=float(lo), prefix="min ")
        self.vmax = QDoubleSpinBox(decimals=1, minimum=-1e6, maximum=1e6, value=float(hi), prefix="max ")
        for sp in (self.vmin, self.vmax):
            sp.setEnabled(not self.auto.isChecked())
            sp.setKeyboardTracking(False)          # valeur appliquée une fois tapée (pas à chaque chiffre)
        self.form = QFormLayout()
        self.form.addRow(self.tfp)
        self.form.addRow(tr("Échelle"), _row(self.db, self.alpha))
        self.form.addRow(tr("Palette"), self.cmap)
        self.form.addRow(tr("Limites couleur"), _row(self.auto, self.vmin, self.vmax))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        lay.addWidget(_hint())
        lay.addWidget(bb)
        # calcul : léger délai (on tape une valeur) ; couleurs : immédiat
        self._timer = QTimer(self, singleShot=True, interval=350)
        self._timer.timeout.connect(self._apply)
        self.tfp.changed.connect(lambda: (self.adjustSize(), self._timer.start()))
        self.db.currentIndexChanged.connect(self._scale_changed)
        self.alpha.valueChanged.connect(lambda *_: self._timer.start())
        self.cmap.currentTextChanged.connect(self._apply)
        self.vmin.valueChanged.connect(self._apply)
        self.vmax.valueChanged.connect(self._apply)
        self.auto.toggled.connect(self._auto_toggled)
        self._vis()

    def _vis(self):
        from ..core.spectral import TF_SCALE_UNIT
        k = self.db.currentData()
        self.alpha.setVisible(k == "white")
        for sp in (self.vmin, self.vmax):
            sp.setSuffix(TF_SCALE_UNIT.get(k, ""))

    def _scale_changed(self, *_):
        self._vis()
        if not self.auto.isChecked():          # d'autres unités : limites automatiques
            self.auto.setChecked(True)         # (applique et affiche les nouvelles limites)
        else:
            self._apply()
            QTimer.singleShot(600, self._show_auto)

    def _auto_levels(self):
        r = getattr(self.view, "tf", {}).get(self.lanes[0].uid) if self.view is not None else None
        return tuple(r["levels"]) if r else (-120.0, -60.0)

    def _auto_toggled(self, on):
        for sp in (self.vmin, self.vmax):
            sp.setEnabled(not on)
        self._apply()
        if on:
            QTimer.singleShot(400, self._show_auto)

    def _show_auto(self):
        lo, hi = self._auto_levels()
        for sp, v in ((self.vmin, lo), (self.vmax, hi)):
            sp.blockSignals(True)
            sp.setValue(v)
            sp.blockSignals(False)

    def params(self):
        lo, hi = self.vmin.value(), self.vmax.value()
        k = self.db.currentData()
        return dict(self.tfp.values(), scale=k, db=k != "lin", alpha=self.alpha.value(), cmap=self.cmap.currentText(),
                    clim=None if self.auto.isChecked() or hi <= lo else [lo, hi])

    def _apply(self, *_):
        self._timer.stop()
        p = self.params()
        for l in self.lanes:
            l.tf = dict(l.tf or {}, **p)
        self.ctx.channelsChanged.emit()

    def accept(self):
        self._apply()
        super().accept()

    def reject(self):
        self._timer.stop()
        if self.created:
            self.ctx.remove_lanes(self.lanes)
        else:
            for l, o in zip(self.lanes, self.orig):
                l.tf = o
            self.ctx.channelsChanged.emit()
        super().reject()


class SpectralDialog(QDialog):
    """Réglages spectraux en direct (power spectrum) : `apply(params)` à chaque changement."""

    def __init__(self, params, apply, title, context="psd", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.orig, self.apply_fn = dict(params), apply
        self.tfp = TFParamsEdit(params, context=context)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tfp)
        lay.addWidget(_hint())
        lay.addWidget(bb)
        self._timer = QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(lambda: self.apply_fn(self.tfp.values()))
        self.tfp.changed.connect(lambda: (self.adjustSize(), self._timer.start()))

    def accept(self):
        self._timer.stop()
        self.apply_fn(self.tfp.values())
        super().accept()

    def reject(self):
        self._timer.stop()
        self.apply_fn(self.orig)
        super().reject()


# ---------------------------------------------------------------------------
# voies « amplitude dans une bande » : filtre passe-bande -> Hilbert | RMS -> [lissage]
def band_spec(base, f1, f2, method="hilbert", win=1.0, smooth=0.0, power=False):
    s = wrap(base, "filter", type="bp", f1=float(f1), f2=float(f2), order=4)
    if method == "hilbert":
        s = wrap(s, "hilbert", win=float(win)) if win and win > 0 else wrap(s, "hilbert")
    else:
        s = wrap(s, "rms", win=float(win))
    if power:
        s = wrap(s, "sq")
    if smooth and smooth > 0:
        s = wrap(s, "movavg", win=float(smooth))
    return s


def parse_band_spec(spec):
    """Paramètres d'une voie de bande, ou None si la spec n'en est pas une."""
    s, smooth = spec, 0.0
    if s.get("op") == "movavg":
        smooth = float(s.get("p", {}).get("win", 0))
        s = s["args"][0]
    power = s.get("op") == "sq"
    if power:
        s = s["args"][0]
    if s.get("op") not in ("hilbert", "rms"):
        return None
    method = s["op"]
    win = float(s.get("p", {}).get("win", 0.0 if method == "hilbert" else 1.0) or 0.0)
    s = s["args"][0]
    p = s.get("p", {})
    if s.get("op") != "filter" or p.get("type") != "bp":
        return None
    return {"base": s["args"][0], "f1": float(p["f1"]), "f2": float(p["f2"]), "method": method,
            "win": win, "smooth": smooth, "power": power}


def is_band_lane(lane):
    return len(lane.traces) == 1 and parse_band_spec(lane.traces[0].spec) is not None


# ---------------------------------------------------------------------------
# voies « fréquence instantanée » : filtre passe-bande -> phase de Hilbert dérivée (Hz) -> lissage
def instfreq_spec(base, f1, f2, win=0.5):
    s = wrap(base, "filter", type="bp", f1=float(f1), f2=float(f2), order=4)
    return wrap(s, "instfreq", win=float(win)) if win and win > 0 else wrap(s, "instfreq")


def parse_instfreq_spec(spec):
    """Paramètres d'une voie de fréquence instantanée, ou None."""
    if spec.get("op") != "instfreq":
        return None
    win = float(spec.get("p", {}).get("win", 0.0) or 0.0)
    s = spec["args"][0]
    p = s.get("p", {})
    if s.get("op") != "filter" or p.get("type") != "bp":
        return None
    return {"base": s["args"][0], "f1": float(p["f1"]), "f2": float(p["f2"]), "win": win}


def is_instfreq_lane(lane):
    return len(lane.traces) == 1 and parse_instfreq_spec(lane.traces[0].spec) is not None


class InstFreqDialog(QDialog):
    """Fréquence instantanée : bande du filtre passe-bande et lissage, appliqués en direct
    (Annuler retire une voie qui vient d'être créée)."""

    def __init__(self, ctx, lanes, parent=None, created=False):
        super().__init__(parent)
        from .navrows import _BandEdit
        self.ctx, self.lanes, self.created = ctx, lanes, created
        self.orig = [(l.traces[0].spec, l.traces[0].channel, l.name, l.amp, l.base, l.gain) for l in lanes]
        info = parse_instfreq_spec(lanes[0].traces[0].spec)
        self.setWindowTitle(f"{tr('Fréquence instantanée')} — "
                            f"{lanes[0].name if len(lanes) == 1 else f'{len(lanes)} voies'}")
        self.band = _BandEdit(["", info["f1"], info["f2"]])
        self.win = QDoubleSpinBox(decimals=2, minimum=0.0, maximum=600, value=info["win"], suffix=" s")
        self.win.setSpecialValueText(tr("aucun"))
        self.win.setToolTip(tr("Moyenne glissante de la fréquence instantanée (0 = brute, très bruitée)"))
        form = QFormLayout()
        form.addRow(tr("Bande"), self.band)
        form.addRow(tr("Lissage"), self.win)
        note = QLabel(tr("Fréquence instantanée (Hz) = dérivée de la phase du signal analytique (Hilbert) du "
                         "signal filtré dans la bande. Elle n'a de sens que pour une bande étroite où une "
                         "oscillation domine (ex. thêta) ; hors oscillation, elle varie au hasard dans la bande."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(_hint())
        lay.addWidget(bb)
        self._timer = QTimer(self, singleShot=True, interval=350)
        self._timer.timeout.connect(self._apply_spec)
        for sp in (self.band.f1, self.band.f2, self.win):
            sp.valueChanged.connect(lambda *_: self._timer.start())
        self.band.preset.currentIndexChanged.connect(lambda *_: self._timer.start())

    def _apply_spec(self):
        self._timer.stop()
        name, f1, f2 = self.band.value()
        for l in self.lanes:
            info = parse_instfreq_spec(l.traces[0].spec)
            spec = instfreq_spec(info["base"], f1, f2, self.win.value())
            ch = self.ctx.factory.channel(spec)
            if ch is None:
                continue
            t = l.traces[0]
            t.spec, t.channel = spec, ch
            self.ctx._ensure_pyramid(ch.group)
            if not l.user_named:
                l.name = f"{spec_label(base_spec(spec))} f inst {name or f'{f1:g}–{f2:g} Hz'}"
            l.amp, l.gain = 0.0, 1.0
            from .display import acquisition_range
            r = acquisition_range(ch)
            if r is not None:
                l.set_range(*r)                  # plage = la bande (Hz)
        self.ctx.channelsChanged.emit()

    def accept(self):
        if self._timer.isActive():
            self._apply_spec()
        super().accept()

    def reject(self):
        self._timer.stop()
        if self.created:
            self.ctx.remove_lanes(self.lanes)
        else:
            for l, (spec, ch, name, amp, base, gain) in zip(self.lanes, self.orig):
                l.traces[0].spec, l.traces[0].channel = spec, ch
                l.name, l.amp, l.base, l.gain = name, amp, base, gain
            self.ctx.channelsChanged.emit()
        super().reject()


# ---------------------------------------------------------------------------
# voies de taux (fréquence cardiaque, respiratoire...) : franchissement de seuil, intervalle entre pics
RATE_OPS = ("xrate", "ipi")
RATE_DEFAULT = {"xrate": {"hyst": 0.0, "dir": 1, "dead": 100.0, "win": 10.0, "unit": "min"},
                "ipi": {"sign": 1, "dist": 100.0, "max": 5.0, "unit": "min"}}


def rate_spec(base, op, **p):
    return wrap(base, op, **dict(RATE_DEFAULT[op], **p))


def is_rate_lane(lane, op=None):
    if len(lane.traces) != 1:
        return False
    o = lane.traces[0].spec.get("op")
    return o in RATE_OPS and (op is None or o == op)


def rate_title(op):
    return tr("Taux de franchissement de seuil") if op == "xrate" else tr("Intervalle entre pics")


def view_threshold(ctx, spec, k=3.0, sign=1):
    """Seuil par défaut sur la portion visible : -> (médiane + k écarts robustes (ou −), écart robuste)."""
    from ..core.derived import robust_threshold
    ch = ctx.factory.channel(spec)
    if ch is None:
        return 0.0, 0.0
    a = max(0, int(ctx.t0 * ch.fs))
    b = min(ch.n_samples, max(a + 1, int(ctx.t1 * ch.fs)))
    step = max(1, (b - a) // 200000)
    return robust_threshold(ch.read(a, b, step), k, sign, with_sd=True)


class RateDialog(QDialog):
    """Taux de franchissement de seuil / intervalle entre pics, appliqués en direct
    (Annuler retire une voie qui vient d'être créée)."""

    def __init__(self, ctx, lanes, parent=None, created=False):
        super().__init__(parent)
        from PySide6.QtWidgets import QLineEdit, QPushButton
        self.ctx, self.lanes, self.created = ctx, lanes, created
        self.orig = [(l.traces[0].spec, l.traces[0].channel, l.name, l.amp, l.base, l.gain) for l in lanes]
        spec = lanes[0].traces[0].spec
        self.op, p = spec["op"], dict(RATE_DEFAULT[spec["op"]], **spec.get("p", {}))
        self.base = spec["args"][0]
        unit = getattr(ctx.factory.channel(self.base), "unit", "") or ""
        self.setWindowTitle(f"{rate_title(self.op)} — "
                            f"{lanes[0].name if len(lanes) == 1 else f'{len(lanes)} voies'}")
        sgn = int(p.get("dir" if self.op == "xrate" else "sign", 1))
        self.thr = QLineEdit(f"{float(p.get('thr', 0)):.6g}")
        self.thr.setToolTip(tr("Seuil, dans l'unité du signal (ex. 2e-4 pour 200 µV)"))
        self.auto_k = QDoubleSpinBox(decimals=1, minimum=0.0, maximum=50.0, value=3.0)
        self.auto_k.setPrefix("k = ")
        auto = QPushButton(tr("Auto (vue)"))
        auto.setToolTip(tr("Seuil = médiane + k écarts robustes du signal visible (− k pour « au-dessous »)"))
        if spec["op"] == "xrate":
            auto.setToolTip(auto.toolTip() + " ; " + tr("hystérésis = un écart robuste"))
        auto.clicked.connect(self._auto)
        self.sign = QComboBox()
        if self.op == "xrate":
            self.sign.addItem(tr("Montant (passage au-dessus)"), 1)
            self.sign.addItem(tr("Descendant (passage au-dessous)"), -1)
        else:
            self.sign.addItem(tr("Pics positifs (au-dessus du seuil)"), 1)
            self.sign.addItem(tr("Pics négatifs (au-dessous du seuil)"), -1)
        self.sign.setCurrentIndex(0 if sgn >= 0 else 1)
        form = QFormLayout()
        form.addRow(tr("Seuil") + (f" ({unit})" if unit else ""), _row(self.thr, self.auto_k, auto))
        form.addRow(tr("Sens"), self.sign)
        self.unit = QComboBox()
        self.unit.addItem(tr("par minute (bpm)"), "min")
        self.unit.addItem("Hz", "hz")
        if self.op == "xrate":
            self.dead = QDoubleSpinBox(decimals=0, minimum=0, maximum=60000, value=float(p["dead"]), suffix=" ms")
            self.dead.setToolTip(tr("Un seul passage compté dans cette durée (le bruit autour du seuil ne "
                                    "compte pas plusieurs fois le même battement)"))
            self.hyst = QLineEdit(f"{float(p.get('hyst', 0)):.6g}")
            self.hyst.setToolTip(tr("Un passage ne compte que si le signal est d'abord revenu à plus de cette "
                                    "distance de l'autre côté du seuil (0 = aucune)"))
            self.hyst.editingFinished.connect(self._timer_start)
            self.win = QDoubleSpinBox(decimals=1, minimum=0.1, maximum=3600, value=float(p["win"]), suffix=" s")
            self.win.setToolTip(tr("Les passages sont comptés sur cette fenêtre glissante"))
            form.addRow(tr("Hystérésis") + (f" ({unit})" if unit else ""), self.hyst)
            form.addRow(tr("Période réfractaire"), self.dead)
            form.addRow(tr("Fenêtre de comptage"), self.win)
            widgets = (self.dead, self.win)
            txt = tr("Taux = nombre de passages du seuil dans la fenêtre glissante, ramené à la minute "
                     "(ou à la seconde). Résultat lisse, mais en retard d'une demi-fenêtre sur les "
                     "changements brusques.")
        else:
            self.unit.addItem(tr("intervalle (s)"), "s")
            self.dist = QDoubleSpinBox(decimals=0, minimum=0, maximum=60000, value=float(p["dist"]), suffix=" ms")
            self.dist.setToolTip(tr("Deux pics plus proches : seul le plus grand est gardé"))
            self.max = QDoubleSpinBox(decimals=1, minimum=0.01, maximum=3600, value=float(p["max"]), suffix=" s")
            self.max.setToolTip(tr("Intervalle plus long : pas de valeur (pic manqué, artefact)"))
            form.addRow(tr("Écart minimal entre pics"), self.dist)
            form.addRow(tr("Intervalle maximal"), self.max)
            widgets = (self.dist, self.max)
            txt = tr("Entre deux pics successifs, la voie vaut leur intervalle, ou la fréquence "
                     "instantanée 1 / intervalle (battement par battement). Filtrer le signal avant "
                     "(Chaîne de prétraitement) rend la détection plus sûre.")
        self.unit.setCurrentIndex(max(0, self.unit.findData(p.get("unit", "min"))))
        form.addRow(tr("Sortie"), self.unit)
        note = QLabel(txt)
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(_hint())
        lay.addWidget(bb)
        no_wheel(self.auto_k, self.sign, self.unit, *widgets)
        self._timer = QTimer(self, singleShot=True, interval=350)
        self._timer.timeout.connect(self._apply_spec)
        for w in widgets:
            w.valueChanged.connect(lambda *_: self._timer.start())
        for cb in (self.sign, self.unit):
            cb.currentIndexChanged.connect(lambda *_: self._timer.start())
        self.thr.editingFinished.connect(self._timer.start)

    def _timer_start(self):
        if hasattr(self, "_timer"):
            self._timer.start()

    def _auto(self):
        thr, sd = view_threshold(self.ctx, self.base, self.auto_k.value(), self.sign.currentData())
        self.thr.setText(f"{thr:.6g}")
        if self.op == "xrate":
            self.hyst.setText(f"{sd:.6g}")
        self._timer.start()

    @staticmethod
    def _num(text):
        try:
            return float(text.strip().replace(",", ".").replace("µ", "e-6").replace("u", "e-6").replace("m", "e-3"))
        except ValueError:
            return 0.0

    def params(self):
        thr = self._num(self.thr.text())
        if self.op == "xrate":
            return {"thr": thr, "hyst": abs(self._num(self.hyst.text())), "dir": self.sign.currentData(), "dead": self.dead.value(), "win": self.win.value(),
                    "unit": self.unit.currentData()}
        return {"thr": thr, "sign": self.sign.currentData(), "dist": self.dist.value(), "max": self.max.value(),
                "unit": self.unit.currentData()}

    def _apply_spec(self):
        self._timer.stop()
        p = self.params()
        for l in self.lanes:
            spec = wrap(l.traces[0].spec["args"][0], self.op, **p)
            ch = self.ctx.factory.channel(spec)
            if ch is None:
                continue
            t = l.traces[0]
            t.spec, t.channel = spec, ch
            self.ctx._ensure_pyramid(ch.group)
            if not l.user_named:
                l.name = spec_label(spec)
            l.amp, l.gain = 0.0, 1.0
        self.ctx.channelsChanged.emit()

    def accept(self):
        if self._timer.isActive():
            self._apply_spec()
        super().accept()

    def reject(self):
        self._timer.stop()
        if self.created:
            self.ctx.remove_lanes(self.lanes)
        else:
            for l, (spec, ch, name, amp, base, gain) in zip(self.lanes, self.orig):
                l.traces[0].spec, l.traces[0].channel = spec, ch
                l.name, l.amp, l.base, l.gain = name, amp, base, gain
            self.ctx.channelsChanged.emit()
        super().reject()


class BandLaneDialog(QDialog):
    def __init__(self, ctx, lanes, parent=None, created=False):
        super().__init__(parent)
        from .navrows import _BandEdit
        self.ctx, self.lanes, self.created = ctx, lanes, created
        self.orig = [(l.traces[0].spec, l.traces[0].channel, l.mode, l.cmap, l.name, l.amp, l.base, l.gain, l.height)
                     for l in lanes]
        info = parse_band_spec(lanes[0].traces[0].spec)
        self.setWindowTitle(f"{tr('Bande')} — {lanes[0].name if len(lanes) == 1 else f'{len(lanes)} voies'}")
        self.band = _BandEdit(["", info["f1"], info["f2"]])
        self.method = QComboBox()
        self.method.addItem(tr("Enveloppe de Hilbert"), "hilbert")
        self.method.addItem(tr("RMS glissante"), "rms")
        self.method.setCurrentIndex(max(0, self.method.findData(info["method"])))
        self.win = QDoubleSpinBox(decimals=2, minimum=0.0, maximum=600, value=info["win"], suffix=" s")
        self.win.setToolTip(tr("Fenêtre glissante : RMS, ou moyenne de l'enveloppe de Hilbert (0 = enveloppe brute)"))
        self.out = QComboBox()
        self.out.addItem(tr("Puissance (amplitude²)"), True)
        self.out.addItem(tr("Amplitude"), False)
        self.out.setCurrentIndex(0 if info["power"] else 1)
        self.mode = QComboBox()
        self.mode.addItem(tr("Courbe"), "line")
        self.mode.addItem(tr("Code couleur"), "map")
        self.mode.setCurrentIndex(1 if lanes[0].mode == "map" else 0)
        self.cmap = QComboBox()
        self.cmap.addItems(LANE_CMAPS)
        self.cmap.setCurrentText(lanes[0].cmap or "inferno")
        self.form = QFormLayout()
        self.form.addRow(tr("Bande"), self.band)
        self.form.addRow(tr("Méthode"), _row(self.method, self.win))
        self.form.addRow(tr("Sortie"), self.out)
        self.form.addRow(tr("Affichage"), self.mode)
        self.form.addRow(tr("Palette"), self.cmap)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        lay.addWidget(_hint())
        lay.addWidget(bb)
        self._timer = QTimer(self, singleShot=True, interval=350)
        self._timer.timeout.connect(self._apply_spec)
        for sp in (self.band.f1, self.band.f2, self.win):
            sp.valueChanged.connect(lambda *_: self._timer.start())
        self.band.preset.currentIndexChanged.connect(lambda *_: self._timer.start())
        self.method.currentIndexChanged.connect(lambda *_: (self._vis(), self._apply_spec()))
        self.out.currentIndexChanged.connect(lambda *_: self._apply_spec())
        self.mode.currentIndexChanged.connect(self._apply_display)
        self.cmap.currentTextChanged.connect(self._apply_display)
        self._vis()

    def _vis(self):
        hil = self.method.currentData() == "hilbert"
        self.win.setMinimum(0.0 if hil else 0.01)
        self.win.setSpecialValueText(tr("aucune") if hil else "")
        self.form.setRowVisible(self.cmap, self.mode.currentData() == "map")

    def _apply_spec(self):
        self._timer.stop()
        name, f1, f2 = self.band.value()
        for l in self.lanes:
            info = parse_band_spec(l.traces[0].spec)
            spec = band_spec(info["base"], f1, f2, self.method.currentData(), self.win.value(), 0.0,
                             bool(self.out.currentData()))
            ch = self.ctx.factory.channel(spec)
            if ch is None:
                continue
            t = l.traces[0]
            t.spec, t.channel = spec, ch
            self.ctx._ensure_pyramid(ch.group)
            if not l.user_named:
                l.name = f"{spec_label(base_spec(spec))} {name or f'{f1:g}–{f2:g} Hz'}"
            l.amp, l.gain = 0.0, 1.0            # échelle recalculée
        self.ctx.channelsChanged.emit()

    def _apply_display(self, *_):
        self._vis()
        for l in self.lanes:
            l.mode = self.mode.currentData()
            l.cmap = self.cmap.currentText()
            if l.mode == "map" and l.height < 1:
                l.height = 1.0
        self.ctx.channelsChanged.emit()

    def accept(self):
        if self._timer.isActive():
            self._apply_spec()
        super().accept()

    def reject(self):
        self._timer.stop()
        if self.created:
            self.ctx.remove_lanes(self.lanes)
        else:
            for l, (spec, ch, mode, cmap, name, amp, base, gain, height) in zip(self.lanes, self.orig):
                l.traces[0].spec, l.traces[0].channel = spec, ch
                l.mode, l.cmap, l.name, l.amp, l.base, l.gain, l.height = mode, cmap, name, amp, base, gain, height
            self.ctx.channelsChanged.emit()
        super().reject()
