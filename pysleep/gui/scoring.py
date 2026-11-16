"""Scorage et création d'événements.

* Piste active (Epoch / Event / Marker), choisie dans le panneau Scoring.
* Piste Epoch (hypnogramme) : la touche d'un état score l'époque sous le
  curseur (ou la 1re époque visible) puis avance à l'époque suivante.
* Piste Event (intervalles) : Maj+glisser sur les tracés crée un événement de
  l'état courant (touche d'état = changer d'état courant).
* Piste Marker (instants) : Maj+clic ajoute un marqueur ; Maj+clic droit
  (ou clic droit → Supprimer) l'enlève.
* Ctrl+Z annule ; Ctrl+S enregistre.

La surcouche colore le fond des tracés selon l'état de chaque époque, trace la
grille des époques, l'époque courante, les événements et les marqueurs.
"""
from __future__ import annotations

import os

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPicture
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout)

from ..io.exp import new_epoch_track, new_event_track, new_marker_track
from ..scoring.tracks import EpochTrack, EventTrack, MarkerTrack, State
from .i18n import tr
from .panels import Panel, register
from .timeaxis import fmt_clock, fmt_duration

DEFAULT_STATES = {
    "Epoch": [(0, "ND", "0", "#808080"), (1, "Wake", "1", "#f7768e"), (2, "N1", "2", "#7dcfff"),
              (3, "N2", "3", "#7aa2f7"), (4, "N3", "4", "#3d59a1"), (5, "REM", "5", "#9ece6a"),
              (6, "Artefact", "6", "#e0af68")],
    "Event": [(1, "Arousal", "1", "#f7768e"), (2, "Artefact", "2", "#e0af68"), (3, "Spindle", "3", "#bb9af7"),
              (4, "Apnea", "4", "#2ac3de")],
    "Marker": [(1, "Stim", "1", "#9ece6a"), (2, "Note", "2", "#e0af68")],
}


# ---------------------------------------------------------------------------
class Scoring(QObject):
    """Contrôleur : piste active, état courant, édition, annulation."""
    changed = Signal()               # données de scorage modifiées
    activeChanged = Signal()
    pendingChanged = Signal()        # début d'événement posé au clavier (ou annulé)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.active = None
        self.current_code = None         # état courant (pistes Event / Marker)
        self.pending = None              # (piste, code, début) : événement commencé au clavier
        self.auto_advance = True          # toujours : un scorage passe à l'époque suivante
        self.undo_stack = []
        ctx.recordingOpened.connect(self._on_open)

    @property
    def tracks(self):
        return self.ctx.rec.tracks if self.ctx.rec is not None else []

    def _on_open(self, rec):
        self.undo_stack.clear()
        self.set_active(next((t for t in rec.tracks if t.kind == "Epoch"), rec.tracks[0] if rec.tracks else None))

    def set_active(self, track):
        self.active = track
        if isinstance(track, EpochTrack) and self.ctx.rec is not None:
            track.ensure_covers(self.ctx.rec.duration)
        if track is not None and track.states:
            codes = [s.code for s in track.states]
            if self.current_code not in codes:
                self.current_code = codes[1] if len(codes) > 1 and track.kind == "Epoch" else codes[0]
        self.activeChanged.emit()
        self.changed.emit()

    def dirty(self):
        rec = self.ctx.rec
        return any(t.dirty for t in self.tracks) or bool(rec is not None and getattr(rec, "_tracks_meta_changed", False))

    # --- annulation
    def _snapshot(self, track):
        if isinstance(track, EpochTrack):
            self.undo_stack.append((track, track.values.copy()))
        elif isinstance(track, EventTrack):
            self.undo_stack.append((track, list(track.events)))
        elif isinstance(track, MarkerTrack):
            self.undo_stack.append((track, list(track.markers)))
        del self.undo_stack[:-200]

    def undo(self):
        if not self.undo_stack:
            return
        track, data = self.undo_stack.pop()
        if isinstance(track, EpochTrack):
            track.values = data
        elif isinstance(track, EventTrack):
            track.events = data
        else:
            track.markers = data
        track.dirty = True
        self.changed.emit()

    # --- clavier
    def state_for_key(self, text):
        t = self.active
        if t is None or not text:
            return None
        text = text.lower()
        return next((s for s in t.states if s.key and s.key.lower() == text), None)

    def press(self, text) -> bool:
        """Touche d'un état :
          piste d'époques    -> scorer l'époque puis avancer ;
          piste de marqueurs -> marqueur de cet état au curseur ;
          piste d'événements -> 1er appui = début au curseur, 2e appui = fin (événement créé)."""
        st = self.state_for_key(text)
        if st is None:
            return False
        t = self.active
        if isinstance(t, EpochTrack):
            self.score_epoch(st.code)
            return True
        self.current_code = st.code
        if isinstance(t, MarkerTrack):
            self.add_marker(self.ctx.cursor)
        elif isinstance(t, EventTrack):
            p = self.pending
            if p is None or p[0] is not t:
                self.pending = (t, st.code, self.ctx.cursor)
            else:
                a, b = sorted((p[2], self.ctx.cursor))
                self.pending = None
                if b - a < 1e-3:
                    self.ctx.status.emit(tr("Événement de durée nulle : déplacer le curseur avant le 2e appui"))
                else:
                    self.current_code = p[1]
                    self.add_event(a, b)
            self.pendingChanged.emit()
        self.activeChanged.emit()
        return True

    def cancel_pending(self) -> bool:
        if self.pending is None:
            return False
        self.pending = None
        self.pendingChanged.emit()
        return True

    def target_time(self):
        c = self.ctx
        return c.cursor if c.t0 <= c.cursor < c.t1 else c.t0 + 1e-6

    def score_epoch(self, code, t=None):
        tr_ = self.active
        if not isinstance(tr_, EpochTrack):
            return
        t = self.target_time() if t is None else t
        a, b = tr_.epoch_bounds(t)
        self._snapshot(tr_)
        tr_.set_range(a, b, code)
        self.changed.emit()
        if self.auto_advance:
            c = self.ctx
            # la vue défile d'une époque : l'époque suivante prend la place de celle qu'on vient de scorer ;
            # curseur (trait bleu) au MILIEU de l'époque à scorer = position de l'image vidéo affichée
            c.set_view(c.t0 + (b - a), c.t1 + (b - a))
            c.set_cursor(b + (b - a) / 2)

    def epoch_view(self):
        """Fenêtre = 1 époque, alignée sur la grille, curseur dedans."""
        tr_ = self.active
        if not isinstance(tr_, EpochTrack):
            return
        a, b = tr_.epoch_bounds(self.target_time())
        self.ctx.set_view(a, b)
        self.ctx.set_cursor((a + b) / 2)                  # milieu de l'époque

    # --- événements / marqueurs
    def add_event(self, t0, t1):
        tr_ = self.active
        if not isinstance(tr_, EventTrack) or self.current_code is None or abs(t1 - t0) < 1e-3:
            return None
        self._snapshot(tr_)
        e = tr_.add(min(t0, t1), max(t0, t1), self.current_code)
        self.changed.emit()
        return e

    def add_marker(self, t):
        tr_ = self.active
        if not isinstance(tr_, MarkerTrack) or self.current_code is None:
            return None
        self._snapshot(tr_)
        m = tr_.add(t, self.current_code)
        self.changed.emit()
        return m

    def remove_item(self, track, item):
        self._snapshot(track)
        track.remove(item)
        self.changed.emit()

    def items_at(self, t, tol):
        """(piste, élément) sous le temps t pour la piste active."""
        tr_ = self.active
        if isinstance(tr_, EventTrack):
            return [(tr_, e) for e in tr_.at(t)]
        if isinstance(tr_, MarkerTrack):
            m = tr_.nearest(t)
            return [(tr_, m)] if m is not None and abs(m.time - t) <= tol else []
        return []

    def item_menu(self, menu: QMenu, t, tol, parent=None):
        items = self.items_at(t, tol)
        if not items:
            return False
        for track, it in items:
            lab = track.label(it.code)
            sub = menu.addMenu(f"{track.name} : {lab}")
            sub.addAction(tr("Supprimer"), lambda track=track, it=it: self.remove_item(track, it))
            ch = sub.addMenu(tr("Changer d'état"))
            for s in track.states:
                ch.addAction(s.label, lambda s=s, it=it, track=track: self._set_code(track, it, s.code))

            def comment(track=track, it=it):
                txt, ok = QInputDialog.getText(parent, tr("Commentaire"), tr("Commentaire :"), text=it.comment)
                if ok:
                    self._snapshot(track)
                    it.comment = txt
                    track.dirty = True
                    self.changed.emit()
            sub.addAction(tr("Commentaire…"), comment)
        menu.addSeparator()
        return True

    def _set_code(self, track, it, code):
        self._snapshot(track)
        it.code = code
        track.dirty = True
        self.changed.emit()

    # --- création de piste
    def new_track(self, kind, name, states, epoch=30.0, rate=1.0):
        rec = self.ctx.rec
        if kind == "Epoch":
            t = new_epoch_track(rec, name, states, epoch=epoch, rate=rate)
            t.ensure_covers(rec.duration)
        elif kind == "Event":
            t = new_event_track(rec, name, states)
        else:
            t = new_marker_track(rec, name, states)
        self.ctx.tracksChanged.emit()
        self.set_active(t)
        return t

    def rename_track(self, track, parent=None):
        if track is None:
            return
        name, ok = QInputDialog.getText(parent, tr("Renommer la piste"), tr("Nom de la piste :"), text=track.name)
        if ok and name.strip() and name.strip() != track.name:
            track.name = name.strip()
            track.dirty = True
            self.ctx.rec._tracks_meta_changed = True
            self.ctx.tracksChanged.emit()
            self.activeChanged.emit()

    def set_epoch_length(self, track, parent=None):
        if not isinstance(track, EpochTrack):
            return
        v, ok = QInputDialog.getDouble(parent, tr("Durée d'époque"),
                                       f"{tr('Durée d’époque (s), multiple de')} {1 / track.rate:g} s :",
                                       track.epoch, 1 / track.rate, 3600, 3)
        if not ok:
            return
        n = round(v * track.rate)
        if n < 1 or abs(v * track.rate - n) > 1e-6:
            QMessageBox.warning(parent, tr("Durée d'époque"),
                                f"{tr('La durée doit être un multiple de')} {1 / track.rate:g} s.")
            return
        track.epoch = n / track.rate
        track.dirty = True
        self.ctx.rec._tracks_meta_changed = True
        self.ctx.tracksChanged.emit()
        self.activeChanged.emit()
        self.changed.emit()

    def delete_track(self, track, parent=None):
        if track is None:
            return
        r = QMessageBox.question(parent, tr("Retirer la piste"),
                                 f"{tr('Retirer la piste')} « {track.name} » ?\n"
                                 f"{tr('Ses fichiers restent sur le disque.')}")
        if r != QMessageBox.Yes:
            return
        self.ctx.rec.tracks.remove(track)
        self.ctx.rec._tracks_meta_changed = True
        self.ctx.tracksChanged.emit()
        self.set_active(next((t for t in self.tracks if t.kind == "Epoch"), self.tracks[0] if self.tracks else None))

    def fill_track_menu(self, m: QMenu, parent=None):
        """Pistes : tout se règle dans le gestionnaire (renommer, durée d'époque,
        dupliquer, supprimer) ; ici seulement l'accès et les préréglages d'états."""
        m.addAction(tr("Gestionnaire de pistes…") + "\tCtrl+T", lambda: TrackManager(self, parent).exec())
        self.fill_states_presets_menu(m.addMenu(tr("Préréglages d'états")), parent)
        return m

    def fill_states_presets_menu(self, m: QMenu, parent=None):
        from .presets import (ask_name, data_to_states, delete_preset, export_file, import_file, library,
                              save_preset, states_to_data)
        t = self.active
        lib = library("states")

        def save():
            name = ask_name(parent, tr("Enregistrer les états comme préréglage…"), t.name if t else "")
            if name and t is not None:
                save_preset("states", name, states_to_data(t.states))

        def apply(name):
            if t is None:
                return
            t.states = data_to_states(lib[name])
            t.states.sort(key=lambda s: s.code)
            t.dirty = True
            self.ctx.rec._tracks_meta_changed = True
            self.changed.emit()
            self.activeChanged.emit()
            self.ctx.tracksChanged.emit()

        def imp():
            r = import_file(parent, "states")
            if r:
                name = ask_name(parent, tr("Importer"), r[0])
                if name:
                    save_preset("states", name, r[1])
        a = m.addAction(tr("Enregistrer les états comme préréglage…"), save)
        a.setEnabled(t is not None)
        if lib:
            ap = m.addMenu(tr("Appliquer à la piste active"))
            ap.setEnabled(t is not None)
            dm = m.addMenu(tr("Supprimer un préréglage"))
            for name in sorted(lib):
                ap.addAction(f"{name}  ({len(lib[name])})", lambda n=name: apply(n))
                dm.addAction(name, lambda n=name: delete_preset("states", n))
        m.addSeparator()
        a = m.addAction(tr("Exporter les états…"),
                        lambda: export_file(parent, "states", states_to_data(t.states), t.name))
        a.setEnabled(t is not None)
        m.addAction(tr("Importer des états…"), imp)
        return m

    def save_tracks(self):
        n = 0
        for t in self.tracks:
            needs = t.dirty or (isinstance(t, EpochTrack) and any(not os.path.isfile(f.path) for f in t.files)) \
                or (not isinstance(t, EpochTrack) and t.path and not os.path.isfile(t.path))
            if needs:
                t.save()
                n += 1
        return n


# ---------------------------------------------------------------------------
class ScoringOverlay(pg.GraphicsObject):
    """Fond coloré par époque, grille d'époques, époque courante, événements,
    marqueurs. Une QPicture régénérée seulement si les données ou la zone
    tamponnée changent (pas à chaque image du défilement)."""

    def __init__(self, view, scoring):
        super().__init__()
        self.view, self.sc = view, scoring
        self.picture = QPicture()
        self._rect = QRectF()
        self._key = None
        self.setZValue(-30)
        self.frame = EpochFrame(self)

    def invalidate(self):
        self._key = None
        self.refresh()

    def refresh(self):
        ctx = self.sc.ctx
        if ctx.rec is None or not self.view.geo:
            return
        from .dialogs import score_style
        style, _px, shade_a = score_style()
        band_u = getattr(self.view, "_band_u", 0.0)
        t0, t1 = ctx.t0, ctx.t1
        w = t1 - t0
        top, bottom = 0.5, self.view.geo[-1][2]
        k = self._key
        if (k is not None and k[0] <= t0 and k[1] >= t1 and abs(k[2] - w) < 0.3 * w
                and k[3:] == (top, bottom, style, band_u, shade_a)):
            # même zone et même zoom : il suffit de déplacer le cadre de l'époque courante
            self._cur_epoch_only()
            return
        lo, hi = t0 - w, t1 + w
        self._key = (lo, hi, w, top, bottom, style, band_u, shade_a)
        self.picture = QPicture()
        p = QPainter(self.picture)
        p.setPen(Qt.NoPen)
        tracks = ctx.rec.tracks
        act = self.sc.active
        # fond : piste Epoch active (sinon la 1re)
        ep = act if isinstance(act, EpochTrack) else next((t for t in tracks if isinstance(t, EpochTrack)), None)
        if ep is not None:
            for a, b, code in ep.segments(lo, hi):
                st = ep.state(code)
                if st is None or (code == ep.default and st.label.upper() in ("ND", "")):
                    continue
                c = QColor(st.color)
                if style in ("shade", "both"):           # ombrage sur toutes les voies
                    c.setAlpha(shade_a)
                    p.setBrush(QBrush(c))
                    p.drawRect(QRectF(a, bottom, b - a, top - bottom))
                if style in ("band", "both") and band_u > 0:   # bandeau au-dessus des voies
                    c.setAlpha(255)
                    p.setBrush(QBrush(c))
                    p.drawRect(QRectF(a, top + 0.12 * band_u, b - a, 0.82 * band_u))
            if w / ep.epoch <= 120:                          # grille d'époques
                pen = QPen(QColor(122, 162, 247, 60))
                pen.setCosmetic(True)
                pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                k0 = int(np.floor((lo - ep.origin) / ep.epoch))
                k1 = int(np.ceil((hi - ep.origin) / ep.epoch))
                for kk in range(k0, k1 + 1):
                    x = ep.origin + kk * ep.epoch
                    p.drawLine(pg.QtCore.QPointF(x, bottom), pg.QtCore.QPointF(x, top))
                p.setPen(Qt.NoPen)
        # événements (toutes pistes Event ; l'active plus marquée)
        for tr_ in tracks:
            if isinstance(tr_, EventTrack):
                alpha = 70 if tr_ is act else 35
                for e in tr_.in_window(lo, hi):
                    st = tr_.state(e.code)
                    c = QColor(st.color if st else "#808080")
                    c.setAlpha(alpha)
                    p.setBrush(QBrush(c))
                    p.drawRect(QRectF(e.start, bottom, e.end - e.start, top - bottom))
        # marqueurs
        for tr_ in tracks:
            if isinstance(tr_, MarkerTrack):
                for m in tr_.in_window(lo, hi):
                    st = tr_.state(m.code)
                    pen = QPen(QColor(st.color if st else "#e0af68"))
                    pen.setCosmetic(True)
                    pen.setWidth(2 if tr_ is act else 1)
                    p.setPen(pen)
                    p.drawLine(pg.QtCore.QPointF(m.time, bottom), pg.QtCore.QPointF(m.time, top))
                p.setPen(Qt.NoPen)
        p.end()
        self._rect = QRectF(lo, bottom, hi - lo, top - bottom + band_u)
        self.prepareGeometryChange()
        self.frame.prepareGeometryChange()
        self._cur_epoch_only()
        self.update()

    def _cur_epoch_only(self):
        self.update()
        self.frame.update()

    def paint(self, p, *args):
        p.drawPicture(0, 0, self.picture)

    def boundingRect(self):
        return self._rect


class EpochFrame(pg.GraphicsObject):
    """Cadre de l'époque courante : AU-DESSUS des voies (temps-fréquence et cartes
    d'intensité comprises), alors que le fond coloré reste derrière."""

    def __init__(self, overlay):
        super().__init__()
        self.ov = overlay
        self.setZValue(95)
        self.setAcceptedMouseButtons(Qt.NoButton)

    def _bounds(self):
        ep, view = self.ov.sc.active, self.ov.view
        if not isinstance(ep, EpochTrack) or not view.geo:
            return None
        a, b = ep.epoch_bounds(self.ov.sc.target_time())
        top = 0.5 + getattr(view, "_band_u", 0.0)                   # le cadre englobe aussi le bandeau
        return QRectF(a, view.geo[-1][2], b - a, top - view.geo[-1][2])

    def paint(self, p, *args):
        r = self._bounds()
        if r is None:
            return
        pen = QPen(QColor("#ff9e64"))
        pen.setCosmetic(True)
        pen.setWidth(2)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)

    def boundingRect(self):
        return self.ov._rect


# ---------------------------------------------------------------------------
class NewTrackDialog(QDialog):
    def __init__(self, scoring, parent=None):
        super().__init__(parent)
        self.sc = scoring
        self.setWindowTitle(tr("Nouvelle piste de scorage"))
        self.kind = QComboBox()
        self.kind.addItem(tr("Époques (hypnogramme)"), "Epoch")
        self.kind.addItem(tr("Événements (de … à …)"), "Event")
        self.kind.addItem(tr("Marqueurs (instants)"), "Marker")
        self.name = QLineEdit(tr("Hypnogramme"))
        self.epoch = QDoubleSpinBox(decimals=2, minimum=0.1, maximum=3600, value=30, suffix=" s")
        self.rate = QDoubleSpinBox(decimals=3, minimum=0.001, maximum=1000, value=1, suffix=" Hz")
        self.states = QComboBox()
        self.form = QFormLayout()
        self.form.addRow(tr("Type"), self.kind)
        self.form.addRow(tr("Nom"), self.name)
        self.form.addRow(tr("Durée d'époque"), self.epoch)
        self.form.addRow(tr("Fréquence de stockage"), self.rate)
        self.form.addRow(tr("États"), self.states)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        lay.addWidget(bb)
        self.kind.currentIndexChanged.connect(self._update)
        self._update()

    def _update(self):
        k = self.kind.currentData()
        for w in (self.epoch, self.rate):
            self.form.setRowVisible(w, k == "Epoch")
        self.name.setText({"Epoch": tr("Hypnogramme"), "Event": tr("Événements"), "Marker": tr("Marqueurs")}[k])
        self.states.clear()
        self.states.addItem(tr("Par défaut"), None)
        for t in self.sc.tracks:
            self.states.addItem(f"{tr('Copier de')} {t.name}", t)
        from .presets import library
        for name, data in sorted(library("states").items()):
            self.states.addItem(f"{tr('Préréglage')} : {name}", ("preset", data))

    def create(self):
        k = self.kind.currentData()
        src = self.states.currentData()
        if isinstance(src, tuple) and src[0] == "preset":
            from .presets import data_to_states
            states = data_to_states(src[1])
        elif src is not None:
            states = [State(s.code, s.label, s.key, s.color) for s in src.states]
        else:
            states = [State(*s) for s in DEFAULT_STATES[k]]
        return self.sc.new_track(k, self.name.text().strip() or k, states, self.epoch.value(), self.rate.value())


# ---------------------------------------------------------------------------
class StateDialog(QDialog):
    """Un état de scorage : code (valeur stockée dans le fichier), nom, touche
    clavier et couleur, indépendants les uns des autres."""

    def __init__(self, track, state, parent=None, is_new=False):
        super().__init__(parent)
        from PySide6.QtWidgets import QSpinBox
        self.track, self.state, self.is_new = track, state, is_new
        self.setWindowTitle(tr("Nouvel état") if is_new else f"{tr('État')} — {state.label}")
        self.code = QSpinBox(minimum=-32768, maximum=32767, value=int(state.code))
        self.code.setToolTip(tr("Valeur enregistrée dans le fichier de scorage (.H)"))
        self.label = QLineEdit(state.label)
        self.key = QLineEdit(state.key)
        self.key.setMaxLength(1)
        self.key.setToolTip(tr("Touche du clavier qui score cet état (une lettre, un chiffre ou un signe)"))
        self.color = QPushButton()
        self._col = state.color
        self._paint()
        self.color.clicked.connect(self._pick)
        self.remap = QCheckBox(tr("Convertir les époques déjà scorées vers le nouveau code"), checked=True)
        self.remap.setVisible(not is_new and isinstance(track, EpochTrack))
        self.msg = QLabel()
        self.msg.setStyleSheet("color:#f7768e;")
        form = QFormLayout()
        form.addRow(tr("Code"), self.code)
        form.addRow(tr("Nom"), self.label)
        form.addRow(tr("Touche"), self.key)
        form.addRow(tr("Couleur"), self.color)
        form.addRow(self.remap)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.msg)
        lay.addWidget(bb)

    def _paint(self):
        self.color.setText(self._col)
        self.color.setStyleSheet(f"background:{self._col}; color:#1a1b26; min-height:20px;")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._col), self, self.label.text())
        if c.isValid():
            self._col = c.name()
            self._paint()

    def _ok(self):
        others = [s for s in self.track.states if s is not self.state]
        code, key, lab = self.code.value(), self.key.text().strip(), self.label.text().strip()
        if not lab:
            self.msg.setText(tr("Le nom est obligatoire."))
            return
        if any(s.code == code for s in others):
            self.msg.setText(f"{tr('Le code')} {code} {tr('est déjà utilisé par')} « {next(s.label for s in others if s.code == code)} ».")
            return
        if key and any(s.key and s.key.lower() == key.lower() for s in others):
            self.msg.setText(f"{tr('La touche')} « {key} » {tr('est déjà utilisée par')} "
                             f"« {next(s.label for s in others if s.key and s.key.lower() == key.lower())} ».")
            return
        old = self.state.code
        if not self.is_new and code != old and isinstance(self.track, EpochTrack) and self.remap.isChecked():
            self.track.values[self.track.values == old] = code
        self.state.code, self.state.label, self.state.key, self.state.color = code, lab, key, self._col
        self.accept()


# ---------------------------------------------------------------------------
@register
class ScoringPanel(Panel):
    title = "Scoring"
    area = "right"
    visible_by_default = True

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.sc = ctx.scoring
        self.track = QComboBox()
        self.track.setToolTip(tr("Piste active"))
        b_new = QPushButton("+")
        b_new.setToolTip(tr("Nouvelle piste…"))
        b_new.setFixedWidth(28)
        b_new.clicked.connect(self.new_track)
        b_more = QToolButton(text="⋯")
        b_more.setToolTip(tr("Gestionnaire de pistes, préréglages d'états"))
        b_more.setPopupMode(QToolButton.InstantPopup)
        self.more_menu = QMenu(b_more)
        self.more_menu.aboutToShow.connect(lambda: (self.more_menu.clear(),
                                                    self.sc.fill_track_menu(self.more_menu, self)))
        b_more.setMenu(self.more_menu)
        self.info = QLabel()
        self.info.setStyleSheet("color:#565f89;")
        self.info.setWordWrap(True)

        self.states = QTableWidget(0, 4)
        self.states.setHorizontalHeaderLabels([tr("Code"), tr("Touche"), tr("État"), "%"])
        self.states.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.states.setToolTip(tr("Double-clic : modifier l'état (code, nom, touche, couleur)"))
        self.states.verticalHeader().hide()
        self.states.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.states.setSelectionMode(QAbstractItemView.SingleSelection)
        self.states.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.states.cellDoubleClicked.connect(self._edit_state)
        self.states.itemSelectionChanged.connect(self._state_selected)
        b_add, b_del = QPushButton(tr("+ état")), QPushButton(tr("− état"))
        b_add.clicked.connect(self._add_state)
        b_del.clicked.connect(self._del_state)

        self.events = QTableWidget(0, 4)
        self.events.setHorizontalHeaderLabels([tr("Début"), tr("Durée"), tr("État"), tr("Commentaire")])
        self.events.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.events.verticalHeader().hide()
        self.events.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.events.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.events.cellDoubleClicked.connect(self._goto_event)
        self.help = QLabel("ⓘ")
        self.help.setStyleSheet("color:#7f88b5;")
        for tbl in (self.states, self.events):
            tbl.setMinimumHeight(40)
            tbl.verticalHeader().setDefaultSectionSize(22)

        top = QHBoxLayout()
        top.addWidget(self.track, 1)
        top.addWidget(b_new)
        top.addWidget(b_more)
        row = QHBoxLayout()
        row.addWidget(self.info, 1)
        row.addWidget(self.help)
        srow = QHBoxLayout()
        srow.addStretch()
        srow.addWidget(b_add)
        srow.addWidget(b_del)
        from PySide6.QtWidgets import QSplitter
        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(True)
        split.addWidget(self.states)
        split.addWidget(self.events)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(3)
        lay.addLayout(top)
        lay.addLayout(row)
        lay.addWidget(split, 1)
        lay.addLayout(srow)
        self.setMinimumSize(160, 120)

        self._busy = False
        self.track.currentIndexChanged.connect(self._track_chosen)
        self.sc.activeChanged.connect(self._fill)
        self.sc.changed.connect(self._fill_dynamic)
        ctx.tracksChanged.connect(self._fill)
        ctx.recordingOpened.connect(lambda _r: self._fill())

    # ------------------------------------------------------------------
    def _fill(self):
        self._busy = True
        self.track.clear()
        for t in self.sc.tracks:
            self.track.addItem(f"{t.name}  ·  {tr({'Epoch': 'époques', 'Event': 'événements', 'Marker': 'marqueurs'}[t.kind])}", t)
        if self.sc.active is not None:
            self.track.setCurrentIndex(self.sc.tracks.index(self.sc.active))
        self._busy = False
        t = self.sc.active
        if t is None:
            self.info.setText(tr("Aucune piste : « + » pour en créer une."))
            self.help.setToolTip("")
        elif isinstance(t, EpochTrack):
            self.info.setText(f"{tr('Époque')} {t.epoch:g} s · {t.rate:g} Hz · {len(t.files)} {tr('fichier(s)')}")
            self.help.setToolTip(tr("Touche d'un état = scorer l'époque (cadre orange) puis avancer · Ctrl+Z annuler · Ctrl+S enregistrer"))
        elif isinstance(t, EventTrack):
            self.info.setText(tr("Événements : touche d'un état = début au curseur, même touche = fin · ou Maj+glisser "
                                 "sur les tracés · Échap = annuler · Maj+clic droit = supprimer"))
            self.help.setToolTip(tr("Clic droit sur un événement : modifier l'état / supprimer"))
        else:
            self.info.setText(tr("Marqueurs : touche d'un état = marqueur au curseur · ou Maj+clic sur les tracés "
                                 "· Maj+clic droit = supprimer"))
            self.help.setToolTip(tr("Clic droit sur un marqueur : modifier l'état / supprimer"))
        self.events.setVisible(not isinstance(t, EpochTrack) and t is not None)
        self._fill_dynamic()

    def _fill_dynamic(self):
        t = self.sc.active
        self._busy = True
        self.states.setRowCount(0)
        if t is not None:
            pct = {}
            if isinstance(t, EpochTrack) and len(t.values):
                codes, counts = np.unique(t.values, return_counts=True)
                pct = {int(c): 100 * n / len(t.values) for c, n in zip(codes, counts)}
            elif isinstance(t, EventTrack):
                for e in t.events:
                    pct[e.code] = pct.get(e.code, 0) + 1
            elif isinstance(t, MarkerTrack):
                for m in t.markers:
                    pct[m.code] = pct.get(m.code, 0) + 1
            self.states.setRowCount(len(t.states))
            for r, s in enumerate(t.states):
                code = QTableWidgetItem(str(s.code))
                k = QTableWidgetItem(s.key)
                lab = QTableWidgetItem(f"  {s.label}")
                lab.setBackground(QColor(s.color).darker(170))
                lab.setForeground(QColor(s.color).lighter(130))
                v = pct.get(s.code, 0)
                val = QTableWidgetItem(f"{v:.1f}" if isinstance(t, EpochTrack) else str(int(v)))
                for c, it in enumerate((code, k, lab, val)):
                    self.states.setItem(r, c, it)
                if s.code == self.sc.current_code and not isinstance(t, EpochTrack):
                    self.states.selectRow(r)
            self.states.setHorizontalHeaderLabels([tr("Code"), tr("Touche"), tr("État"),
                                                   "%" if isinstance(t, EpochTrack) else "n"])
        self._busy = False
        self._fill_events()

    def _fill_events(self):
        t = self.sc.active
        st = self.ctx.rec.start if self.ctx.rec else None
        items = t.events if isinstance(t, EventTrack) else (t.markers if isinstance(t, MarkerTrack) else [])
        self.events.setRowCount(len(items))
        for r, it in enumerate(items):
            start = it.start if isinstance(t, EventTrack) else it.time
            dur = fmt_duration(round(it.end - it.start, 3)) if isinstance(t, EventTrack) else ""
            vals = (fmt_clock(st, start), dur, t.label(it.code), it.comment)
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                cell.setData(Qt.UserRole, start)
                self.events.setItem(r, c, cell)

    def new_track(self):
        if self.ctx.rec is None:
            return
        d = NewTrackDialog(self.sc, self)
        if d.exec():
            d.create()

    def _track_chosen(self, i):
        if not self._busy and i >= 0:
            self.sc.set_active(self.track.itemData(i))

    def _state_selected(self):
        if self._busy:
            return
        t = self.sc.active
        r = self.states.currentRow()
        if t is not None and 0 <= r < len(t.states):
            self.sc.current_code = t.states[r].code

    def _edit_state(self, r, c=0):
        t = self.sc.active
        if t is None or not (0 <= r < len(t.states)):
            return
        if StateDialog(t, t.states[r], self).exec():
            self._state_changed(t)

    def _add_state(self):
        t = self.sc.active
        if t is None:
            return
        used_keys = {s.key.lower() for s in t.states if s.key}
        code = max((s.code for s in t.states), default=0) + 1
        key = next((k for k in "123456789abcdefghijklmnopqrstuvwxyz" if k not in used_keys), "")
        new = State(code, f"State {code}", key, "#c0caf5")
        if StateDialog(t, new, self, is_new=True).exec():
            t.states.append(new)
            t.states.sort(key=lambda s: s.code)
            self._state_changed(t)

    def _state_changed(self, t):
        t.dirty = True
        if self.ctx.rec is not None:
            self.ctx.rec._tracks_meta_changed = True
        self.sc.changed.emit()
        self.sc.activeChanged.emit()
        self.ctx.tracksChanged.emit()

    def _del_state(self):
        t = self.sc.active
        r = self.states.currentRow()
        if t is not None and 0 <= r < len(t.states):
            t.states.pop(r)
            t.dirty = True
            self.sc.changed.emit()

    def _goto_event(self, r, c):
        it = self.events.item(r, 0)
        if it is None:
            return
        t = float(it.data(Qt.UserRole))
        w = self.ctx.t1 - self.ctx.t0
        self.ctx.set_view(t - w / 4, t + 3 * w / 4)
        self.ctx.set_cursor(t)


# ---------------------------------------------------------------------------
class TrackManager(QDialog):
    """Toutes les pistes de scorage dans un tableau : choisir celle à rendre
    active, renommer (double-clic sur le nom), changer la durée d'époque,
    dupliquer, supprimer, créer."""

    COLS = ["", "Nom", "Type", "Époque / stockage", "Contenu", "États", "Fichier"]

    def __init__(self, scoring, parent=None):
        super().__init__(parent)
        self.sc = scoring
        self.setWindowTitle(tr("Gestionnaire de pistes"))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr(c) for c in self.COLS])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.itemChanged.connect(self._renamed)
        self.table.cellDoubleClicked.connect(self._double)
        btns = [(tr("Nouvelle…"), self._new), (tr("Rendre active"), self._activate),
                (tr("Renommer…"), lambda: self._do(self.sc.rename_track)),
                (tr("Durée d'époque…"), lambda: self._do(self.sc.set_epoch_length)),
                (tr("Dupliquer"), self._duplicate), (tr("Supprimer…"), lambda: self._do(self.sc.delete_track))]
        row = QHBoxLayout()
        for label, fn in btns:
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        hint = QLabel(tr("Double-clic sur le nom = renommer · sur une autre colonne = rendre active"))
        hint.setStyleSheet("color:#565f89;")
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addWidget(hint)
        lay.addLayout(row)
        self.resize(900, 360)
        self._busy = False
        self.fill()

    def tracks(self):
        return self.sc.tracks

    def current(self):
        r = self.table.currentRow()
        t = self.tracks()
        return t[r] if 0 <= r < len(t) else None

    def fill(self, select=None):
        self._busy = True
        tracks = self.tracks()
        self.table.setRowCount(len(tracks))
        for r, t in enumerate(tracks):
            if isinstance(t, EpochTrack):
                kind, ep = tr("Époques"), f"{t.epoch:g} s · {t.rate:g} Hz"
                scored = 100 * float(np.mean(t.values != t.default)) if len(t.values) else 0.0
                content = f"{scored:.1f} % {tr('scoré')}"
                path = t.files[0].path if t.files else ""
                extra = f" (+{len(t.files) - 1})" if len(t.files) > 1 else ""
            elif isinstance(t, EventTrack):
                kind, ep, content, path, extra = tr("Événements"), "—", f"{len(t.events)} {tr('événement(s)')}", t.path, ""
            else:
                kind, ep, content, path, extra = tr("Marqueurs"), "—", f"{len(t.markers)} {tr('marqueur(s)')}", t.path, ""
            vals = ["●" if t is self.sc.active else "", t.name, kind, ep, content, str(len(t.states)),
                    os.path.basename(path) + extra]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                flags = it.flags() & ~Qt.ItemIsEditable
                if c == 1:
                    flags |= Qt.ItemIsEditable
                it.setFlags(flags)
                if c == 6:
                    it.setToolTip(path)
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.Stretch)
        if select is not None and select in tracks:
            self.table.selectRow(tracks.index(select))
        elif self.sc.active in tracks:
            self.table.selectRow(tracks.index(self.sc.active))
        self._busy = False

    def _renamed(self, it):
        if self._busy or it.column() != 1:
            return
        t = self.tracks()[it.row()]
        name = it.text().strip()
        if name and name != t.name:
            t.name = name
            t.dirty = True
            self.sc.ctx.rec._tracks_meta_changed = True
            self.sc.ctx.tracksChanged.emit()
            self.sc.activeChanged.emit()

    def _double(self, r, c):
        if c != 1:
            self.table.selectRow(r)
            self._activate()

    def _do(self, fn):
        t = self.current()
        if t is not None:
            fn(t, self)
            self.fill(select=t if t in self.tracks() else None)

    def _activate(self):
        t = self.current()
        if t is not None:
            self.sc.set_active(t)
            self.fill(select=t)

    def _new(self):
        d = NewTrackDialog(self.sc, self)
        if d.exec():
            t = d.create()
            self.fill(select=t)

    def _duplicate(self):
        t = self.current()
        if t is None:
            return
        from copy import deepcopy
        states = [State(s.code, s.label, s.key, s.color) for s in t.states]
        name = f"{t.name} ({tr('copie')})"
        if isinstance(t, EpochTrack):
            c = self.sc.new_track("Epoch", name, states, t.epoch, t.rate)
            off = int(round((t.origin - c.origin) * t.rate))
            src = t.values
            if off < 0:
                src, off = src[-off:], 0
            n = min(len(c.values) - off, len(src))
            if n > 0:
                c.values[off:off + n] = src[:n]
        else:
            c = self.sc.new_track(t.kind, name, states)
            if isinstance(t, EventTrack):
                c.events = deepcopy(t.events)
            else:
                c.markers = deepcopy(t.markers)
        c.dirty = True
        self.sc.changed.emit()
        self.fill(select=c)
