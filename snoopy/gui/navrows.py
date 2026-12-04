"""Lignes d'aperçu du navigateur : toute la durée de l'enregistrement, alignées
sur la même zone (fenêtre visible) et le même curseur.

Une ligne = une voie (brute ou dérivée) + une MESURE + un MODE d'affichage.

Modes : « tf » (spectrogramme), « curve » (courbe), « color » (code couleur).

Mesures (courbe / code couleur) :
  * amp     : amplitude brute de la voie (enveloppe min/max) — température, lumière... ;
  * band    : puissance dans une bande [f1, f2] (depuis le temps-fréquence) ;
  * ratio   : rapport de puissance bande A / bande B (ex. θ/δ) ;
  * fpower  : puissance instantanée du signal filtré [f1, f2] (RMS glissante ou
              enveloppe de Hilbert), lue dans la pyramide de la voie dérivée.
Échelle de valeur : linéaire, dB, log10 ou % de la puissance totale (bande).
Lissage en secondes. Rien n'est chargé en RAM : amplitudes / puissances filtrées
viennent des pyramides min/max (la résolution suit le zoom du navigateur) ; les
puissances de bande viennent du temps-fréquence calculé en tâche de fond et mis
en cache sur disque (partagé avec les lignes TF de mêmes réglages).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import asdict, dataclass, field

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from ..core.derived import spec_str
from ..core.pyramid import cache_root, group_key, query
from ..core.spectral import FULL_TF_DEFAULT, METHODS, full_tf, tf_display
from .i18n import tr
from .theme import ink

KINDS = [("tf", "Temps-fréquence"), ("curve", "Courbe"), ("color", "Code couleur")]
MEASURES = [("amp", "Amplitude brute"), ("band", "Puissance dans une bande"),
            ("ratio", "Ratio de bandes (A / B)"), ("fpower", "Puissance instantanée (signal filtré)")]
VSCALES = [("lin", "Linéaire"), ("db", "dB (10·log10)"), ("log", "log10"), ("pct", "% puissance totale")]
SCALES = [("db", "dB"), ("white", "dB blanchi (× f^α)"), ("zscore", "z-score par fréquence"),
          ("lin", "Linéaire"), ("relative", "% puissance totale")]      # = voies spectrogramme (+ %)
FP_METHODS = [("rms", "RMS glissante"), ("hilbert", "Enveloppe de Hilbert")]
FP_OUT = [("amp", "Amplitude"), ("power", "Puissance (amplitude²)")]
NAV_CMAPS = ["inferno", "viridis", "magma", "plasma", "turbo", "cividis", "CET-L4", "CET-D1", "CET-R4", "grey"]
GREEK = {"delta": "δ", "theta": "θ", "alpha": "α", "sigma": "σ", "beta": "β", "gamma": "γ"}


@dataclass
class NavRow:
    kind: str = "tf"
    spec: dict = field(default_factory=dict)     # spec de la voie (comme les lanes)
    name: str = ""
    height: int = 4                              # hauteur relative (en « lignes » de 16 px)
    cmap: str = "inferno"
    levels: list | None = None                   # [min, max] ou None = auto
    color: str = "#e0af68"                       # courbe
    tf: dict = field(default_factory=lambda: dict(FULL_TF_DEFAULT))
    scale: str = "db"                            # ligne TF : dB / dB blanchi / z-score / linéaire / %
    alpha: float = 1.0                           # ligne TF, dB blanchi : exposant α de f^α
    band: object = None                          # ligne TF : None | "stack" | [nom, fmin, fmax]
    smooth: int = 15                             # ligne TF : lissage de la courbe de bande (pas de temps)
    # --- courbe / code couleur
    measure: str = "amp"
    fa: list = field(default_factory=lambda: ["delta", 0.5, 4.0])     # bande A (ou filtre)
    fb: list = field(default_factory=lambda: ["theta", 6.0, 9.0])     # bande B (ratio)
    fp_method: str = "rms"
    fp_win: float = 1.0
    fp_out: str = "power"
    vscale: str = "lin"
    smooth_s: float = 0.0

    def to_json(self):
        return asdict(self)

    @classmethod
    def from_json(cls, d):
        ok = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        r = cls(**ok)
        r.tf = dict(FULL_TF_DEFAULT, **(r.tf or {}))
        return r

    # ------------------------------------------------------------------
    def uses_tf(self):
        return self.kind == "tf" or self.measure in ("band", "ratio")

    def tf_params(self, fs=None):
        """Réglages du TF ; pour une mesure de bande, f max couvre les bandes."""
        p = dict(self.tf)
        if self.kind != "tf":
            need = max(self.fa[2], self.fb[2] if self.measure == "ratio" else 0)
            if self.vscale == "pct":
                need = max(need, p["fmax"])
            if need > p["fmax"]:
                p["fmax"] = float(np.ceil(need))
            if fs:
                p["fmax"] = min(p["fmax"], 0.49 * fs)
        return p

    def source_spec(self):
        """Voie effectivement lue (fpower : filtre passe-bande + RMS / Hilbert)."""
        if self.kind == "tf" or self.measure != "fpower":
            return self.spec
        f = {"op": "filter", "args": [self.spec], "p": {"type": "bp", "f1": float(self.fa[1]),
                                                        "f2": float(self.fa[2]), "order": 4}}
        if self.fp_method == "hilbert":
            return {"op": "hilbert", "args": [f], "p": {}}
        return {"op": "rms", "args": [f], "p": {"win": float(self.fp_win)}}

    def auto_name(self, base):
        def bn(b):
            n = str(b[0] or "")
            return GREEK.get(n.lower(), n) if n else f"{b[1]:g}–{b[2]:g}"
        if self.kind == "tf":
            return base
        if self.measure == "band":
            return f"{base} {bn(self.fa)}"
        if self.measure == "ratio":
            return f"{base} {bn(self.fa)}/{bn(self.fb)}"
        if self.measure == "fpower":
            return f"{base} P{self.fa[1]:g}–{self.fa[2]:g}"
        return base


def tf_cache_path(channel, spec, params):
    h = hashlib.sha1((group_key(channel.group) + spec_str(spec) + json.dumps(params, sort_keys=True)).encode())
    return os.path.join(cache_root(), f"tf_{h.hexdigest()[:20]}.npz")


def load_tf(path):
    d = np.load(path)
    return {"t": d["t"], "f": d["f"], "S": d["S"], "params": json.loads(str(d["params"]))}


class _Sig(QObject):
    progress = Signal(float)
    done = Signal(object, str)


class TFJob(QRunnable):
    def __init__(self, channel, params, path, cancel):
        super().__init__()
        self.channel, self.params, self.path, self.cancel = channel, params, path, cancel
        self.sig = _Sig()

    def run(self):
        try:
            r = full_tf(self.channel, self.params, progress=self.sig.progress.emit, cancel=self.cancel)
            if r is not None:
                np.savez(self.path, t=r["t"], f=r["f"], S=r["S"], params=json.dumps(r["params"]))
        except Exception as e:      # noqa: BLE001
            print(f"[TF nuit entière] {e}")
            r = None
        try:
            self.sig.done.emit(r, self.path)
        except RuntimeError:        # fenêtre fermée pendant le calcul
            pass


def cmap_of(name):
    from .levelbar import get_cmap
    return get_cmap(name)


def smooth1d(y, k):
    if k <= 1 or len(y) < 3:
        return y
    from scipy.ndimage import uniform_filter1d
    yy = np.nan_to_num(y, nan=np.nanmean(y) if np.isfinite(y).any() else 0)
    out = uniform_filter1d(yy, int(k), mode="nearest")
    out[~np.isfinite(y)] = np.nan
    return out


def apply_vscale(y, vscale):
    if vscale == "db":
        return 10 * np.log10(np.maximum(y, 1e-30))
    if vscale == "log":
        return np.log10(np.maximum(y, 1e-30))
    return y


def row_value_unit(ctx, row) -> str:
    """Unité physique des valeurs tracées par une ligne de courbe / code couleur :
    unité de la voie (amplitude), son carré (puissance), ou "" (dB, %, ratio, TF)."""
    if row.kind == "tf" or row.measure in ("band", "ratio") or row.vscale in ("db", "log", "pct"):
        return ""
    f = getattr(ctx, "factory", None)
    ch = f.channel(row.spec) if f is not None and row.spec else None
    u = (getattr(ch, "unit", "") or "").strip()
    if row.measure == "fpower" and row.fp_out == "power" and u:
        return u + "²"
    return u


def level_factor(ctx, row, levels) -> tuple[float, str]:
    """(facteur, unité affichée) pour saisir / afficher des limites : µV, mV… pour des volts."""
    from .display import unit_prefix
    if row.kind == "tf" or row.measure in ("band", "ratio") or row.vscale in ("db", "log", "pct"):
        return 1.0, ""                             # dB, %, ratio : pas de préfixe
    u = row_value_unit(ctx, row)
    lo, hi = levels
    if not u:
        return 1.0, ""                             # voie sans unité : le nombre seul (clic droit ▸ Unité)
    return unit_prefix(max(abs(lo), abs(hi)) or 1.0, u)


# ---------------------------------------------------------------------------
class RowRenderer:
    """Éléments graphiques d'une ligne d'aperçu, dans la ViewBox du navigateur."""

    def __init__(self, nav, row: NavRow):
        self.nav, self.row = nav, row
        self.items = []
        self.tf = None              # résultat TF chargé
        self.data = None            # (x, ymin, ymax) — ymin is ymax : série simple
        self.data_span = None
        self.status = ""            # « calcul… 40 % », « non calculé »…
        self.job = None
        self.cancel = threading.Event()
        self.y0 = self.y1 = 0.0
        self.auto_levels = (0.0, 1.0)
        self.sitems = []            # éléments de l'échelle (colonne de droite)
        self.lbar = None            # barre de couleur à deux limites (TF / code couleur)
        self.img = None             # image principale (TF / code couleur) : niveaux modifiables sans redessin
        self._dcache = None         # (clé, D, niveaux auto) du TF affiché

    # -------------------------------------------------------------- données
    def channel(self, spec=None):
        f = self.nav.ctx.factory
        spec = spec or self.row.spec
        return f.channel(spec) if f is not None and spec else None

    def tf_path(self):
        ch = self.channel()
        return tf_cache_path(ch, self.row.spec, self.row.tf_params(ch.fs)) if ch is not None else None

    def ensure_tf(self, compute=True):
        path = self.tf_path()
        if path is None:
            self.status = tr("voie introuvable")
            return
        if self.tf is not None and self.tf.get("_path") == path:
            return
        if os.path.isfile(path):
            try:
                self.tf = load_tf(path)
                self.tf["_path"] = path
                self.status = ""
                if self.row.kind != "tf":
                    self.data = None
                return
            except Exception as e:  # noqa: BLE001
                self.status = str(e)
        self.tf = None
        if compute and self.job is None:
            ch = self.channel()
            self.cancel = threading.Event()
            self.job = TFJob(ch, self.row.tf_params(ch.fs), path, self.cancel)
            self.job.sig.progress.connect(self._progress)
            self.job.sig.done.connect(self._done)
            self.status = tr("calcul…")
            QThreadPool.globalInstance().start(self.job)

    def _progress(self, f):
        self.status = f"{tr('calcul…')} {100 * f:.0f} %"
        self.nav.row_status_changed()

    def _done(self, _r, path):
        self.job = None
        self.status = "" if os.path.isfile(path) else tr("annulé")
        self.data = None
        self.nav.redraw_rows()

    def stop(self):
        if self.job is not None:
            self.cancel.set()

    def update_data(self, a, b, npx):
        """(Re)calcule la série affichée (courbe / code couleur)."""
        r = self.row
        if r.measure in ("band", "ratio"):
            self.ensure_tf()
            if self.tf is None:
                self.data = None
                return
            t, f, S = self.tf["t"], self.tf["f"], self.tf["S"]

            def bp(b_):
                m = (f >= b_[1]) & (f < b_[2])
                return np.nansum(S[m], axis=0) if m.any() else np.full(len(t), np.nan)
            y = bp(r.fa)
            if r.measure == "ratio":
                y = y / np.maximum(bp(r.fb), 1e-30)
            elif r.vscale == "pct":
                y = 100 * y / np.maximum(np.nansum(S, axis=0), 1e-30)
            dt = (t[-1] - t[0]) / max(1, len(t) - 1) if len(t) > 1 else 1.0
            y = smooth1d(y, int(round(r.smooth_s / dt)) if r.smooth_s > 0 else 1)
            y = apply_vscale(y, r.vscale)
            self.data = (np.asarray(t, float), y, y)
            self.data_span = None
            return
        ch = self.channel(r.source_spec())
        if ch is None:
            self.status = tr("voie introuvable")
            self.data = None
            return
        pyr = self.nav.ctx.pyramid_for(ch)
        derived = r.source_spec().get("op") != "ch"
        if derived and not pyr.ready and (b - a) * ch.fs > 2_000_000:
            # puissance filtrée sur une longue durée : on attend l'index (calculé en tâche de fond)
            self.status = tr("préparation (index)…")
            self.data = None
            self.data_span = (a, b, npx)
            return
        q = query(ch, max(0.0, a), b, max(50, int(npx)), pyr, per_px=1)
        if q["mode"] == "raw":
            x, y = q["x"], q["y"]
            if len(x) > 4 * npx:            # aperçu sous-échantillonné : on regroupe en min/max
                k = int(len(x) // npx)
                m = len(x) // k * k
                yy = np.asarray(y[:m], float).reshape(-1, k)
                x = np.asarray(x[:m]).reshape(-1, k).mean(1)
                lo, hi = np.nanmin(yy, 1), np.nanmax(yy, 1)
            else:
                lo = hi = np.asarray(y, float)
        else:
            x, lo, hi = q["x"], np.asarray(q["ymin"], float), np.asarray(q["ymax"], float)
        x = np.asarray(x, float)
        if r.measure == "fpower":
            y = (lo + hi) / 2 if lo is not hi else lo
            if r.fp_out == "power":
                y = y * y
            lo = hi = y
        dx = (x[-1] - x[0]) / max(1, len(x) - 1) if len(x) > 1 else 1.0
        if r.smooth_s > 0:
            k = int(round(r.smooth_s / dx))
            if lo is hi:
                lo = hi = smooth1d(lo, k)
            else:
                lo, hi = smooth1d(lo, k), smooth1d(hi, k)
        if r.vscale in ("db", "log"):
            if lo is hi:
                lo = hi = apply_vscale(lo, r.vscale)
            else:
                lo, hi = apply_vscale(lo, r.vscale), apply_vscale(hi, r.vscale)
        self.data = (x, lo, hi)
        self.data_span = (a, b, npx)
        self.status = ""

    # -------------------------------------------------------------- dessin
    def clear(self):
        vb = self.nav.vb
        for it in self.items:
            vb.removeItem(it)
        self.items = []
        self.img = None
        self.clear_scale()

    def clear_scale(self):
        for it in self.sitems:
            self.nav.svb.removeItem(it)
        self.sitems = []
        if self.lbar is not None and not self.lbar.dragging:
            self.lbar.clear()

    def _lb_change(self, lo, hi):
        self.row.levels = [float(lo), float(hi)]
        if self.img is not None:
            self.img.setLevels((lo, hi))

    def _lb_done(self, lo, hi):
        self.nav.rows_changed()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.draw_scale)          # étiquettes et barre à jour (limites gardées)

    def _range_values(self):
        if self.row.kind == "tf":
            return self._dcache[1] if self._dcache is not None else np.zeros(0)
        if self.data is None:
            return np.zeros(0)
        return np.concatenate([self.data[1], self.data[2]])

    def unit(self):
        r = self.row
        if r.kind == "tf":
            return {"db": " dB", "white": " dB", "relative": " %", "zscore": " z"}.get(r.scale, "")
        return {"db": " dB", "pct": " %"}.get(r.vscale, "")

    def draw_scale(self):
        """Colonne de droite : barre de couleur (TF, code couleur) ou axe Y (courbe),
        avec les limites. Molette / glisser / double-clic / clic droit pour les régler."""
        from PySide6.QtGui import QFont
        self.clear_scale()
        sv = self.nav.svb
        y0, y1 = self.y0, self.y1
        h = y1 - y0
        if h <= 0:
            return
        lo, hi = self.levels()
        r = self.row
        has_data = (self.tf is not None) if r.kind == "tf" else (self.data is not None)
        if not has_data:
            return
        yr = sv.viewRange()[1]
        ppu = sv.height() / max(1e-9, yr[1] - yr[0])          # pixels par unité
        if r.kind in ("tf", "color"):
            # barre à deux limites (poignées) : même réglage que les voies TF de la vue principale
            from .levelbar import LevelBar, data_range
            if self.lbar is None:
                self.lbar = LevelBar(sv, self._lb_change, self._lb_done)
            from .display import ygrid_on
            shift = r.kind == "tf" and ygrid_on("nav")       # fréquences contre le tracé, couleurs à côté
            self.lbar.x0, self.lbar.sx = (0.34, 0.62) if shift else (0.0, 1.0)
            if not self.lbar.dragging:
                key = (id(self.tf), id(self.data), r.scale, float(r.alpha), r.kind)
                if getattr(self, "_drkey", None) != key:
                    self._drange = data_range(self._range_values(), (lo, hi))
                    self._drkey = key
                dr = (min(self._drange[0], lo), max(self._drange[1], hi))
                pad = 0.06 * h
                self.lbar.set(y0 + pad, y1 - pad, dr, (lo, hi), cmap_of(r.cmap), labels=h * ppu >= 40)
            if h * ppu < 40:                                    # ligne basse : limites en une étiquette
                from PySide6.QtGui import QFont
                f = QFont()
                f.setPointSizeF(7.0)
                t = pg.TextItem(f"{lo:.3g}…{hi:.3g}", color=ink("#a9b1d6"), anchor=(0, 0.5))
                t.setFont(f)
                t.setPos(0.40, (y0 + y1) / 2)
                sv.addItem(t)
                self.sitems.append(t)
            self._grid_scale_labels()
            return
        else:
            ln = pg.PlotDataItem([0.12, 0.12], [y0 + 0.06 * h, y0 + 0.94 * h], pen=pg.mkPen(ink(r.color), width=2))
            sv.addItem(ln)
            self.sitems.append(ln)
            for yy in (y0 + 0.06 * h, y0 + 0.94 * h):
                tk = pg.PlotDataItem([0.06, 0.18], [yy, yy], pen=pg.mkPen(ink(r.color), width=1))
                sv.addItem(tk)
                self.sitems.append(tk)
            # poignées : glisser celle du haut = max, celle du bas = min, le milieu = décaler
            hd = pg.ScatterPlotItem([0.12, 0.12], [y0 + 0.94 * h, y0 + 0.06 * h], symbol="s", size=8,
                                    brush=pg.mkBrush(r.color), pen=pg.mkPen(ink("#1a1b26")))
            sv.addItem(hd)
            self.sitems.append(hd)
        yr = sv.viewRange()[1]
        ppu = sv.height() / max(1e-9, yr[1] - yr[0])          # pixels par unité
        f = QFont()
        f.setPointSizeF(7.5)
        u = self.unit()
        k, pu = level_factor(self.nav.ctx, r, (lo, hi))
        if pu:                                       # ex. 0.00005 V -> 50 µV
            lo, hi, u = lo / k, hi / k, " " + pu

        def txt(s_, y, anchor):
            t = pg.TextItem(s_, color=ink("#a9b1d6"), anchor=anchor)
            t.setFont(f)
            t.setPos(0.21, y)
            sv.addItem(t)
            self.sitems.append(t)
        top, bot = (y1, y0) if r.kind != "curve" else (y0 + 0.94 * h, y0 + 0.06 * h)
        if h * ppu >= 30:
            txt(f"{hi:.3g}{u}", top, (0, 0.15))
            txt(f"{lo:.3g}", bot, (0, 0.85))
        else:
            txt(f"{lo:.3g}…{hi:.3g}", (y0 + y1) / 2, (0, 0.5))
        self._grid_scale_labels()

    def apply_levels(self, lv):
        """Nouvelles limites (None = auto) : mise à jour immédiate."""
        self.row.levels = None if lv is None else [float(lv[0]), float(lv[1])]
        if self.img is not None and self.row.kind in ("tf", "color"):
            self.img.setLevels(self.levels())
            self.draw_scale()
        else:
            self.draw(self.y0, self.y1)

    def _add(self, it, z=1):
        it.setZValue(z)
        self.nav.vb.addItem(it)
        self.items.append(it)
        return it

    def levels(self):
        return tuple(self.row.levels) if self.row.levels else self.auto_levels

    def draw(self, y0, y1):
        """y0 = bas, y1 = haut de la ligne (unités de la ViewBox)."""
        self.clear()
        self.y0, self.y1 = y0, y1
        r = self.row
        bg = pg.QtWidgets.QGraphicsRectItem(QRectF(0, y0, max(1.0, self.nav.ctx.rec.duration), y1 - y0))
        bg.setPen(pg.mkPen(None))
        bg.setBrush(pg.mkBrush(255, 255, 255, 8))
        self._add(bg, -5)
        if r.kind == "tf":
            self._draw_tf(y0, y1)
            self.draw_grid()
        elif self.data is not None and len(self.data[0]):
            x, lo, hi = self.data
            npx = self.nav._px()
            if len(x) > 3 * npx:                        # série longue : partie visible, min/max par pixel
                va, vb_ = self.nav.vb.viewRange()[0]
                i0, i1 = np.searchsorted(x, [va, vb_])
                i0, i1 = max(0, i0 - 1), min(len(x), i1 + 1)
                k = max(1, (i1 - i0) // npx)
                if k > 1:
                    m = (i1 - i0) // k * k
                    xs = x[i0:i0 + m].reshape(-1, k).mean(1)
                    with np.errstate(all="ignore"):
                        lo_ = np.nanmin(lo[i0:i0 + m].reshape(-1, k), 1)
                        hi_ = np.nanmax(hi[i0:i0 + m].reshape(-1, k), 1)
                    fin_all = np.concatenate([lo[np.isfinite(lo)], hi[np.isfinite(hi)]])
                    x, lo, hi = xs, lo_, hi_
                    if r.kind == "color":
                        lo = hi = (lo + hi) / 2
                else:
                    fin_all = None
            else:
                fin_all = None
            fin = fin_all if fin_all is not None else (
                np.concatenate([lo[np.isfinite(lo)], hi[np.isfinite(hi)]]) if lo is not hi else lo[np.isfinite(lo)])
            self.auto_levels = ((float(np.percentile(fin, 0.5)), float(np.percentile(fin, 99.5)))
                                if fin.size else (0.0, 1.0))
            a, b = self.levels()
            if b <= a:
                b = a + 1e-9
            if r.kind == "curve":
                def mp(v):
                    return y0 + 0.06 * (y1 - y0) + np.clip((v - a) / (b - a), 0, 1) * 0.88 * (y1 - y0)
                if lo is hi:                                    # série simple
                    yy = mp(lo)
                    self._add(pg.PlotDataItem(x, np.nan_to_num(yy, nan=y0), connect=np.isfinite(yy),
                                              pen=pg.mkPen(ink(r.color), width=1.3)), 2)
                else:                                           # enveloppe min/max
                    xx = np.repeat(x, 2)
                    yy = np.empty(2 * len(x))
                    yy[0::2], yy[1::2] = mp(lo), mp(hi)
                    self._add(pg.PlotDataItem(xx, np.nan_to_num(yy, nan=y0), connect=np.isfinite(yy),
                                              pen=pg.mkPen(ink(r.color), width=1)), 2)
                self.draw_grid()
            else:
                v = lo if lo is hi else (lo + hi) / 2
                img = pg.ImageItem(axisOrder="row-major")
                img.setImage(np.nan_to_num(v, nan=a)[None, :], autoLevels=False, levels=(a, b))
                img.setColorMap(cmap_of(r.cmap))
                dx = (x[-1] - x[0]) / max(1, len(x) - 1) if len(x) > 1 else 1.0
                img.setRect(QRectF(x[0] - dx / 2, y0, dx * len(x), y1 - y0))
                self._add(img, 1)
                self.img = img
        self.draw_scale()
        if self.status:
            t = pg.TextItem(self.status, color=ink("#a9b1d6"), anchor=(0, 0.5))
            t.setPos(max(0.0, self.nav.vb.viewRange()[0][0]), (y0 + y1) / 2)
            self._add(t, 30)

    def _draw_tf(self, y0, y1):
        r, R = self.row, self.tf
        if R is None:
            return
        t, f, S = R["t"], R["f"], R["S"]
        key = (id(R), r.scale, float(r.alpha))
        if self._dcache is None or self._dcache[0] != key:      # calcul de l'image une seule fois
            D = tf_display(S, r.scale, f, r.alpha)
            fin = D[np.isfinite(D)]
            al = ((float(np.percentile(fin, 2)), float(np.percentile(fin, 99.5))) if fin.size else (0.0, 1.0))
            self._dcache = (key, np.ascontiguousarray(np.nan_to_num(D.T, nan=al[0])), al)
        _k, DT, self.auto_levels = self._dcache
        lo, hi = self.levels()
        dt = (t[-1] - t[0]) / max(1, len(t) - 1)
        img = pg.ImageItem(axisOrder="col-major")
        img.setImage(DT, autoLevels=False, levels=(lo, hi))
        img.setColorMap(cmap_of(r.cmap))
        img.setRect(QRectF(t[0] - dt / 2, y0, dt * len(t), y1 - y0))
        self._add(img, 1)
        self.img = img

        def fy(fr):                         # fréquence -> y dans la ligne
            return y0 + (fr - f[0]) / max(1e-9, f[-1] - f[0]) * (y1 - y0)
        b = r.band
        if not b:
            return
        from .panels.spectrum import BAND_COLORS
        from .process import get_bands
        k = int(r.smooth)
        if b == "stack":
            bands = [x for x in get_bands() if x[1] < f[-1]]
            P = np.array([np.nansum(S[(f >= a) & (f < c)], axis=0) for _n, a, c in bands])
            pct = P / np.maximum(P.sum(axis=0, keepdims=True), 1e-30)
            pct = np.array([smooth1d(p_, k) for p_ in pct])
            pct = pct / np.maximum(pct.sum(axis=0, keepdims=True), 1e-30)
            cum = np.zeros(len(t))
            prev = self._add(pg.PlotDataItem(t, y0 + cum * (y1 - y0), pen=pg.mkPen(None)), 3)
            for i, (_name, a, c) in enumerate(bands):
                cum = cum + pct[i]
                col = BAND_COLORS[i % len(BAND_COLORS)]
                cur = self._add(pg.PlotDataItem(t, y0 + cum * (y1 - y0),
                                                pen=pg.mkPen((col[0], col[1], col[2], 255), width=1.2)), 3)
                self._add(pg.FillBetweenItem(prev, cur, brush=pg.mkBrush(col[0], col[1], col[2], 45)), 3)
                prev = cur
        else:
            m = (f >= b[1]) & (f < b[2])
            bp = np.nansum(S[m], axis=0)
            y = smooth1d(10 * np.log10(np.maximum(bp, 1e-30)), k)
            fn = y[np.isfinite(y)]
            a, c = (float(np.percentile(fn, 1)), float(np.percentile(fn, 99))) if fn.size else (0, 1)
            yy = y0 + 0.05 * (y1 - y0) + np.clip((y - a) / max(1e-9, c - a), 0, 1) * 0.9 * (y1 - y0)
            self._add(pg.PlotDataItem(t, yy, pen=pg.mkPen(ink("#7dcfff"), width=1.4)), 3)
            for fb in (b[1], b[2]):
                if f[0] <= fb <= f[-1]:
                    ln = pg.InfiniteLine(pos=fy(fb), angle=0,
                                         pen=pg.mkPen((125, 207, 255, 140), width=1, style=Qt.DashLine))
                    self._add(ln, 3)

    def _ppu(self):
        """Pixels par unité Y du navigateur (hauteur actuelle)."""
        yr = self.nav.vb.viewRange()[1]
        return self.nav.vb.height() / max(1e-9, yr[1] - yr[0])

    def _yscale(self):
        """(lo, hi, valeur -> y) de l'axe Y de la ligne : fréquences (TF) ou niveaux (courbe) ;
        None si la ligne n'a pas d'axe Y."""
        r, y0, y1 = self.row, getattr(self, "y0", None), getattr(self, "y1", None)
        if y0 is None or y1 is None or y1 <= y0:
            return None
        if r.kind == "tf" and self.tf is not None and len(self.tf["f"]) > 1:
            f = self.tf["f"]
            lo, hi = float(f[0]), float(f[-1])
            return lo, hi, lambda v: y0 + (v - lo) / max(1e-9, hi - lo) * (y1 - y0)
        if r.kind == "curve" and self.data is not None:
            lo, hi = self.levels()
            if hi <= lo:
                return None
            return lo, hi, lambda v: y0 + 0.06 * (y1 - y0) + (v - lo) / (hi - lo) * 0.88 * (y1 - y0)
        return None

    def _grid_values(self):
        from .display import nice_ticks, ygrid_on
        sc = self._yscale()
        if sc is None or not ygrid_on("nav"):
            return []
        lo, hi, fy = sc
        px = (self.y1 - self.y0) * self._ppu()
        return [(v, fy(v)) for v in nice_ticks(lo, hi, max(2, min(6, int(px / 22))))]

    def draw_grid(self):
        """Sous-grille Y (option du navigateur) : traits pointillés aux valeurs rondes."""
        vals = self._grid_values()
        if not vals:
            return
        d = max(1.0, self.nav.ctx.rec.duration)
        ys = np.repeat([y for _v, y in vals], 2)
        xs = np.tile([0.0, d], len(vals))
        from .display import ygrid_pen
        it = pg.PlotCurveItem(xs, ys, connect="pairs", pen=ygrid_pen("nav", self.row.kind == "tf"))   # Options ▸ Navigateur
        self._add(it, 4)

    def y_ticks(self):
        """Échelle Y à gauche d'une ligne temps-fréquence : fréquence du haut et du bas (Hz),
        et celles de la sous-grille s'il y a la place."""
        from .display import ygrid_on
        sc = self._yscale()
        if sc is None or self.row.kind != "tf" or ygrid_on("nav"):
            return []                               # sous-grille : échelle à droite
        lo, hi, fy = sc
        px = (self.y1 - self.y0) * self._ppu()
        if px < 34:
            return []
        return [(self.y1 - 5 / max(self._ppu(), 1e-9), f"{hi:.3g} Hz"),
                (self.y0 + 5 / max(self._ppu(), 1e-9), f"{lo:.3g}")]

    def _grid_scale_labels(self):
        """Sous-grille active : ses valeurs dans la colonne d'échelle, à DROITE (Hz pour le
        temps-fréquence, valeurs de la courbe), loin des limites du haut et du bas."""
        from PySide6.QtGui import QFont
        vals = self._grid_values()
        if not vals:
            return
        tf = self.row.kind == "tf"
        if tf:                                      # TF : aussi le haut et le bas (Hz), contre le tracé
            lo_, hi_, fy = self._yscale()
            vals = [(lo_, fy(lo_)), *vals, (hi_, fy(hi_))]
        sv = self.nav.svb
        yr = sv.viewRange()[1]
        ppu = sv.height() / max(1e-9, yr[1] - yr[0])
        f = QFont()
        f.setPointSizeF(7.0)
        k, pu = (1.0, "") if self.row.kind == "tf" else level_factor(self.nav.ctx, self.row, self.levels())
        x_tick, x_txt = ((0.0, 0.035), 0.04) if tf else ((0.12, 0.18), 0.21)   # TF : bord du tracé ; courbe : son axe
        for i, (v, y) in enumerate(vals):
            edge = tf and i in (0, len(vals) - 1)
            if not edge and min(abs(y - self.y0), abs(y - self.y1)) * ppu < 12:
                continue
            tk = pg.PlotDataItem(list(x_tick), [y, y], pen=pg.mkPen((200, 205, 230, 120), width=1))
            sv.addItem(tk)
            self.sitems.append(tk)
            s_ = f"{v:.3g}" if tf else f"{v / k:g}"
            if tf and i == len(vals) - 1:
                s_ += " Hz"
            anchor = (0, 0.15) if tf and i == len(vals) - 1 else (0, 0.85) if edge else (0, 0.5)
            t = pg.TextItem(s_, color=ink("#a9b1d6" if edge else "#7f88b5"), anchor=anchor)
            t.setFont(f)
            t.setPos(x_txt, y)
            sv.addItem(t)
            self.sitems.append(t)

    def label(self):
        r = self.row
        if r.kind == "tf":
            return f"{r.name[:8]} TF"
        return r.name[:12]

    def tooltip(self):
        r = self.row
        lo, hi = self.levels()
        meas = dict(MEASURES).get(r.measure, "") if r.kind != "tf" else "TF"
        extra = ""
        if r.kind == "tf" and self.tf is not None:
            extra = f" · {self.tf['f'][0]:.3g}–{self.tf['f'][-1]:.3g} Hz"
        return f"{r.name} — {tr(meas)} · {lo:.4g} … {hi:.4g}{self.unit()}{extra}"


# ---------------------------------------------------------------------------
class _BandEdit(QWidget):
    """Bande de fréquence : préréglage (bandes définies) + f1 / f2 modifiables."""

    def __init__(self, value):
        super().__init__()
        from .process import get_bands
        self.preset = QComboBox()
        self.preset.addItem(tr("(personnalisée)"), None)
        for b in get_bands():
            self.preset.addItem(f"{b[0]} ({b[1]:g}–{b[2]:g} Hz)", list(b))
        self.f1 = QDoubleSpinBox(decimals=2, minimum=0.01, maximum=5000, value=float(value[1]), suffix=" Hz")
        self.f2 = QDoubleSpinBox(decimals=2, minimum=0.02, maximum=5000, value=float(value[2]), suffix=" Hz")
        i = next((k for k in range(1, self.preset.count())
                  if self.preset.itemData(k)[1:] == [value[1], value[2]]), 0)
        self.preset.setCurrentIndex(i)
        self.preset.currentIndexChanged.connect(self._preset)
        self.f1.valueChanged.connect(self._custom)
        self.f2.valueChanged.connect(self._custom)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.preset, 1)
        h.addWidget(self.f1)
        h.addWidget(QLabel("–"))
        h.addWidget(self.f2)
        self._busy = False

    def _preset(self):
        b = self.preset.currentData()
        if b:
            self._busy = True
            self.f1.setValue(b[1])
            self.f2.setValue(b[2])
            self._busy = False

    def _custom(self):
        if not self._busy:
            b = self.preset.currentData()
            if b and (b[1], b[2]) != (self.f1.value(), self.f2.value()):
                self.preset.blockSignals(True)
                self.preset.setCurrentIndex(0)
                self.preset.blockSignals(False)

    def value(self):
        b = self.preset.currentData()
        return [b[0] if b else "", self.f1.value(), max(self.f2.value(), self.f1.value() + 0.01)]


class NavRowDialog(QDialog):
    """Ajout / modification d'une ligne d'aperçu du navigateur.
    `changed` : émis à chaque modification (aperçu en direct dans le navigateur)."""
    changed = Signal()

    def __init__(self, ctx, row: NavRow | None = None, parent=None, auto_levels=None):
        super().__init__(parent)
        self.ctx = ctx
        self.row = NavRow.from_json(row.to_json()) if row else NavRow()
        self._name_auto = not (row and row.name)
        self.setWindowTitle(tr("Ligne du navigateur"))
        r = self.row
        self.kind = QComboBox()
        for k, lbl in KINDS:
            self.kind.addItem(tr(lbl), k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(r.kind)))
        self.source = QComboBox()
        for l in ctx.lanes:
            if l.mode == "tf":
                continue
            self.source.addItem(l.name + (" ƒ" if l.traces[0].spec["op"] != "ch" else ""),
                                (l.name, l.traces[0].spec))
        cur = next((i for i in range(self.source.count())
                    if spec_str(self.source.itemData(i)[1]) == spec_str(r.spec)), -1) if r.spec else -1
        if cur < 0 and ctx.selected:
            cur = self.source.findText(ctx.selected[0].name, Qt.MatchStartsWith)
        self.source.setCurrentIndex(max(0, cur))
        self.measure = QComboBox()
        for k, lbl in MEASURES:
            self.measure.addItem(tr(lbl), k)
        self.measure.setCurrentIndex(max(0, self.measure.findData(r.measure)))
        self.fa = _BandEdit(r.fa)
        self.fb = _BandEdit(r.fb)
        self.fp_method = QComboBox()
        for k, lbl in FP_METHODS:
            self.fp_method.addItem(tr(lbl), k)
        self.fp_method.setCurrentIndex(max(0, self.fp_method.findData(r.fp_method)))
        self.fp_win = QDoubleSpinBox(decimals=2, minimum=0.01, maximum=600, value=float(r.fp_win), suffix=" s")
        self.fp_win.setToolTip(tr("Fenêtre de la RMS glissante"))
        self.fp_out = QComboBox()
        for k, lbl in FP_OUT:
            self.fp_out.addItem(tr(lbl), k)
        self.fp_out.setCurrentIndex(max(0, self.fp_out.findData(r.fp_out)))
        fpw = QWidget()
        h = QHBoxLayout(fpw)
        h.setContentsMargins(0, 0, 0, 0)
        for w_ in (self.fp_method, self.fp_win, self.fp_out):
            h.addWidget(w_)
        self.vscale = QComboBox()
        for k, lbl in VSCALES:
            self.vscale.addItem(tr(lbl), k)
        self.vscale.setCurrentIndex(max(0, self.vscale.findData(r.vscale)))
        self.smooth_s = QDoubleSpinBox(decimals=1, minimum=0, maximum=86400, value=float(r.smooth_s), suffix=" s")
        self.smooth_s.setSpecialValueText(tr("aucun"))
        self.smooth_s.setToolTip(tr("Moyenne glissante des valeurs de la ligne (en secondes) avant affichage"))
        self.name = QLineEdit(r.name)
        self.name.setPlaceholderText(tr("(automatique)"))
        self.name.textEdited.connect(lambda *_: setattr(self, "_name_auto", False))
        self.cmap = QComboBox()
        self.cmap.addItems(NAV_CMAPS)
        self.cmap.setCurrentText(r.cmap)
        self.auto = QCheckBox(tr("Auto"), checked=r.levels is None)
        lv = r.levels or auto_levels or (0.0, 1.0)
        # limites dans l'unité de la voie avec un préfixe lisible (µV…) : sinon 0,00005 V s'affiche « 0,0000 »
        self._lv_factor, shown = level_factor(ctx, r, lv)
        suf = f" {shown}" if shown else ""
        self.vmin = QDoubleSpinBox(decimals=4, minimum=-1e12, maximum=1e12, value=float(lv[0]) / self._lv_factor,
                                   prefix="min ", suffix=suf)
        self.vmax = QDoubleSpinBox(decimals=4, minimum=-1e12, maximum=1e12, value=float(lv[1]) / self._lv_factor,
                                   prefix="max ", suffix=suf)
        self.auto.toggled.connect(lambda on: (self.vmin.setEnabled(not on), self.vmax.setEnabled(not on)))
        self.vmin.setEnabled(not self.auto.isChecked())
        self.vmax.setEnabled(not self.auto.isChecked())
        lvw = QWidget()
        h = QHBoxLayout(lvw)
        h.setContentsMargins(0, 0, 0, 0)
        for w_ in (self.auto, self.vmin, self.vmax):
            h.addWidget(w_)
        self.col_b = QPushButton()
        self._set_col(r.color)
        self.col_b.clicked.connect(self._pick_col)
        # temps-fréquence (ligne TF, ou source des puissances de bande) : champs selon la méthode
        from .livedlg import TFParamsEdit
        self.tfp = TFParamsEdit(r.tf)
        self.mw = self.tfp
        self.scale = QComboBox()
        for k, lbl in SCALES:
            self.scale.addItem(tr(lbl), k)
        self.scale.setCurrentIndex(max(0, self.scale.findData(r.scale)))
        self.alpha = QDoubleSpinBox(decimals=2, minimum=0.0, maximum=4.0, singleStep=0.25,
                                    value=float(r.alpha), prefix="α = ")
        self.alpha.setToolTip(tr("dB blanchi : dB + 10·α·log10(f) redresse la pente en 1/f^α (basses et hautes "
                                 "fréquences visibles dans la même palette)"))
        scw = QWidget()
        h = QHBoxLayout(scw)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.scale, 1)
        h.addWidget(self.alpha)
        self.scale.currentIndexChanged.connect(lambda *_: self.alpha.setVisible(self.scale.currentData() == "white"))
        self.alpha.setVisible(r.scale == "white")
        from .process import get_bands
        self.band = QComboBox()
        self.band.addItem(tr("(aucune)"), None)
        self.band.addItem(tr("Toutes les bandes (empilées, 100 %)"), "stack")
        for b in get_bands():
            self.band.addItem(f"{b[0]} ({b[1]:g}–{b[2]:g} Hz)", list(b))
        bi = 1 if r.band == "stack" else next((i for i in range(2, self.band.count())
                                                if r.band and self.band.itemData(i)[0] == r.band[0]), 0)
        self.band.setCurrentIndex(bi)
        self.smooth = QSpinBox(minimum=1, maximum=500, value=int(r.smooth), suffix=" " + tr("pas"))
        self.smooth.setToolTip(tr("Courbe de bande tracée sur le temps-fréquence : moyenne glissante sur N pas de "
                                  "temps (colonnes du temps-fréquence). 1 = pas de lissage. L'image n'est pas lissée."))
        self.band.currentIndexChanged.connect(lambda *_: self._update())

        self.form = QFormLayout()
        self.form.addRow(tr("Voie"), self.source)
        self.form.addRow(tr("Affichage"), self.kind)
        self.form.addRow(tr("Mesure"), self.measure)
        self.form.addRow(tr("Bande A") + " / " + tr("filtre"), self.fa)
        self.form.addRow(tr("Bande B"), self.fb)
        self.form.addRow(tr("Puissance"), fpw)
        self.form.addRow(tr("Temps-fréquence"), self.mw)
        self.form.addRow(tr("Échelle"), scw)
        self.form.addRow(tr("Courbe de bande"), self.band)
        self.form.addRow(tr("Lissage de la courbe de bande"), self.smooth)
        self.form.addRow(tr("Valeurs"), self.vscale)
        self.form.addRow(tr("Moyenne glissante"), self.smooth_s)
        self.form.addRow(tr("Palette"), self.cmap)
        self.form.addRow(tr("Couleur"), self.col_b)
        self.form.addRow(tr("Niveaux"), lvw)
        self.form.addRow(tr("Nom"), self.name)
        hint = QLabel(tr("Hauteur de la ligne : clic droit sur le navigateur ▸ Hauteur des lignes…"))
        hint.setStyleSheet("color:#7f88b5;")
        self.form.addRow(hint)
        self.fa_label = self.form.labelForField(self.fa)
        self.mw_label = self.form.labelForField(self.mw)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        lay.addWidget(bb)
        for sig in (self.kind.currentIndexChanged, self.measure.currentIndexChanged, self.fp_method.currentIndexChanged):
            sig.connect(self._update)
        for sig in (self.source.currentIndexChanged, self.measure.currentIndexChanged):
            sig.connect(self._auto_name)
        for be in (self.fa, self.fb):
            be.f1.valueChanged.connect(self._auto_name)
            be.f2.valueChanged.connect(self._auto_name)
            be.preset.currentIndexChanged.connect(self._auto_name)
        self._kind0 = r.kind
        self._update()
        if self._name_auto:
            self._auto_name()
        # tout changement -> aperçu en direct
        from PySide6.QtWidgets import QAbstractSpinBox
        for wd in self.findChildren(QComboBox):
            if wd is not self.tfp.method:
                wd.currentIndexChanged.connect(lambda *_: self.changed.emit())
        for wd in self.findChildren(QAbstractSpinBox):
            if wd.parent() is not self.tfp:
                wd.valueChanged.connect(lambda *_: self.changed.emit())
        self.tfp.changed.connect(self.changed.emit)
        self.auto.toggled.connect(lambda *_: self.changed.emit())
        self.name.editingFinished.connect(self.changed.emit)

    def _update(self):
        k, m = self.kind.currentData(), self.measure.currentData()
        tfk = k == "tf"
        vis = {
            self.measure: not tfk,
            self.fa: not tfk and m in ("band", "ratio", "fpower"),
            self.fb: not tfk and m == "ratio",
            self.fp_win.parentWidget(): not tfk and m == "fpower",
            self.mw: tfk or m in ("band", "ratio"),
            self.scale.parentWidget(): tfk, self.band: tfk, self.smooth: tfk and self.band.currentData() is not None,
            self.vscale: not tfk, self.smooth_s: not tfk,
            self.cmap: k in ("tf", "color"),
            self.col_b: k == "curve",
        }
        for w_, on in vis.items():
            self.form.setRowVisible(w_, on)
        self.fp_win.setEnabled(self.fp_method.currentData() == "rms")
        if self.fa_label is not None:
            self.fa_label.setText(tr("Filtre passe-bande") if m == "fpower" else tr("Bande A") if m == "ratio"
                                  else tr("Bande"))
        if self.mw_label is not None:                   # TF de la ligne, ou calcul de la puissance de bande
            self.mw_label.setText(tr("Temps-fréquence") if tfk else tr("Puissance calculée par"))
        if self.row.spec == {} and k != self._kind0:   # nouvelle ligne : hauteur par défaut selon l'affichage
            self.row.height = {"tf": 4, "curve": 2, "color": 1}[k]
        self._kind0 = k
        self.adjustSize()

    def _auto_name(self, *_):
        if not self._name_auto or not self.source.count():
            return
        tmp = NavRow(kind=self.kind.currentData(), measure=self.measure.currentData(),
                     fa=self.fa.value(), fb=self.fb.value())
        self.name.setText(tmp.auto_name(self.source.currentData()[0]))

    def _set_col(self, c):
        self._col = c
        self.col_b.setStyleSheet(f"background:{c}; min-width:60px;")

    def _pick_col(self):
        from PySide6.QtGui import QColor
        c = QColorDialog.getColor(QColor(self._col), self)
        if c.isValid():
            self._set_col(c.name())
            self.changed.emit()

    def result_row(self) -> NavRow:
        r = self.row
        r.kind = self.kind.currentData()
        nm, spec = self.source.currentData() if self.source.count() else ("", {})
        r.spec = spec
        r.measure = self.measure.currentData()
        r.fa, r.fb = self.fa.value(), self.fb.value()
        r.fp_method, r.fp_win, r.fp_out = self.fp_method.currentData(), self.fp_win.value(), self.fp_out.currentData()
        r.vscale = self.vscale.currentData()
        if r.vscale == "pct" and r.measure != "band":
            r.vscale = "lin"
        r.smooth_s = self.smooth_s.value()
        r.name = self.name.text().strip() or r.auto_name(nm)
        r.cmap = self.cmap.currentText()
        r.color = self._col
        k = getattr(self, "_lv_factor", 1.0)
        r.levels = None if self.auto.isChecked() else [self.vmin.value() * k, self.vmax.value() * k]
        r.tf = dict(r.tf, **self.tfp.values())
        r.scale = self.scale.currentData()
        r.alpha = self.alpha.value()
        r.band = self.band.currentData()
        r.smooth = self.smooth.value()
        return r
