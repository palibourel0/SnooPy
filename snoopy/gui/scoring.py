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
from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPicture
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout)

from ..io.exp import new_epoch_track, new_event_track, new_marker_track
from ..scoring.tracks import EpochTrack, EventTrack, MarkerTrack, Span, State
from .i18n import tr
from .panels import Panel, register
from .timeaxis import fmt_clock, fmt_duration
from .theme import css, ink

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
    """Contrôleur : pistes actives (scorées au clavier), piste courante, état courant,
    édition, annulation."""
    changed = Signal()               # données de scorage modifiées
    activeChanged = Signal()
    pendingChanged = Signal()        # début d'événement posé au clavier (ou annulé)
    lockChanged = Signal()           # pistes verrouillées (cadenas)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.active = None               # piste courante (affichée dans le panneau Scoring), toujours active
        self.actives = []                # pistes actives = scorées au clavier (plusieurs, sans touche en double)
        self.current_code = None         # état courant (pistes Event / Marker)
        self.pending = None              # (piste, code, début) : dernier événement ouvert au clavier (affichage)
        self.open_events = {}            # (id piste, code) -> début : événements ouverts (comme BORIS)
        self.auto_advance = True          # toujours : un scorage passe à l'époque suivante
        self.undo_stack = []
        self.locked = set()              # noms des pistes verrouillées (mémorisé avec la vue)
        self.styles = {}                 # affichage des hypnogrammes / marqueurs, par piste (mémorisé avec la vue)
        self.heights = {}                # hauteur (px) de la ligne d'une piste dans le bandeau (mémorisé avec la vue)
        ctx.recordingOpened.connect(self._on_open)

    @property
    def tracks(self):
        return self.ctx.rec.tracks if self.ctx.rec is not None else []

    def _on_open(self, rec):
        self.undo_stack.clear()
        self.locked = set()                         # rétabli ensuite depuis la vue mémorisée
        self.styles = {}                            # idem
        self.heights = {}                           # idem
        self.actives = []
        self.open_events = {}
        self.pending = None
        self.set_active(next((t for t in rec.tracks if t.kind == "Epoch"), rec.tracks[0] if rec.tracks else None))

    # --- pistes actives (scorées au clavier : plusieurs à la fois, sans touche en double)
    def keyboard_tracks(self):
        """Pistes que les touches scorent : la piste courante d'abord, puis les autres pistes actives."""
        tracks = self.tracks
        out = [self.active] if self.active is not None and self.active in tracks else []
        return out + [t for t in self.actives if t is not self.active and t in tracks]

    @staticmethod
    def key_conflicts(track, others, states=None):
        """[(touche, état, autre piste, état de l'autre piste)] : touches déjà prises ailleurs."""
        out = []
        for s in (states if states is not None else track.states):
            if not s.key:
                continue
            for o in others:
                if o is track:
                    continue
                for so in o.states:
                    if so.key and so.key.lower() == s.key.lower():
                        out.append((s.key, s.label, o.name, so.label))
        return out

    def is_active(self, track):
        return track is not None and (track is self.active or track in self.actives)

    def active_epoch(self):
        """L'hypnogramme actif — un seul à la fois : celui du cadre orange, des touches
        d'époque et de l'avance automatique (même si la piste courante est une autre)."""
        return next((t for t in self.keyboard_tracks() if isinstance(t, EpochTrack)), None)

    def _drop_other_epochs(self, keep):
        """Un seul hypnogramme actif : les autres sont désactivés (événements / marqueurs inchangés)."""
        others = [t for t in self.actives if isinstance(t, EpochTrack) and t is not keep]
        for t in others:
            self.actives.remove(t)
        if isinstance(self.active, EpochTrack) and self.active is not keep:
            others.append(self.active)
            self._set_current(keep)                       # la piste courante ne reste pas sur l'ancien
        if others:
            self.ctx.status.emit(f"{tr("Piste d'états active")} : {keep.name} — "
                                 f"{tr('une seule à la fois (cadre orange)')}")
        return others

    def set_track_active(self, track, on) -> list:
        """Active / désactive une piste (sans changer la piste courante, sauf si on la désactive).
        Activation refusée (renvoie les conflits) si une de ses touches est déjà utilisée par une
        piste active. La dernière piste active ne se désactive pas (renvoie [None])."""
        if track is None:
            return []
        if not on:
            if not self.is_active(track):
                return []
            rest = [t for t in self.keyboard_tracks() if t is not track]
            if not rest:
                return [None]
            if track in self.actives:
                self.actives.remove(track)
            if track is self.active:
                self._set_current(rest[0])
            self._drop_open(track)
            self.activeChanged.emit()
            self.changed.emit()
            return []
        if self.is_active(track):
            return []
        if isinstance(track, EpochTrack):                 # hypnogramme : remplace l'hypnogramme actif
            others = [t for t in self.keyboard_tracks() if not isinstance(t, EpochTrack)]
            conflicts = self.key_conflicts(track, others)
            if conflicts:
                return conflicts
            self._drop_other_epochs(track)
        else:
            conflicts = self.key_conflicts(track, self.keyboard_tracks())
            if conflicts:
                return conflicts
        self.actives.append(track)
        if self.active is None:
            self._set_current(track)
        self.activeChanged.emit()
        self.changed.emit()
        return []

    def _drop_open(self, track):
        if any(k[0] == id(track) for k in self.open_events):
            self.open_events = {k: v for k, v in self.open_events.items() if k[0] != id(track)}
            self._pending_changed(track)

    def _set_current(self, track):
        self.active = track
        if isinstance(track, EpochTrack) and self.ctx.rec is not None:
            track.cover([(s.start_sample / g.fs, (s.start_sample + s.n_samples) / g.fs)
                         for g in getattr(self.ctx.rec, "groups", [])[:1] for s in getattr(g, "segments", [])])
            track.ensure_covers(self.ctx.rec.duration)
        if track is not None and track.states:
            codes = [s.code for s in track.states]
            if self.current_code not in codes:
                self.current_code = codes[1] if len(codes) > 1 and track.kind == "Epoch" else codes[0]

    def set_active(self, track):
        """Rend la piste active ET courante (panneau Scoring) ; les pistes actives dont une
        touche est la même sont désactivées (la nouvelle prime)."""
        self.actives = [t for t in self.actives if t in self.tracks]
        if isinstance(track, EpochTrack):
            self._drop_other_epochs(track)
        if track is not None:
            clash = [t for t in self.actives if t is not track and self.key_conflicts(track, [t])]
            for t in clash:
                self.actives.remove(t)
                self._drop_open(t)
            if clash:
                self.ctx.status.emit(f"{tr('Désactivées (mêmes touches que la piste choisie)')} : "
                                     + ", ".join(t.name for t in clash))
            if track not in self.actives:
                self.actives.insert(0, track)
        self._set_current(track)
        self.activeChanged.emit()
        self.changed.emit()

    def dirty(self):
        rec = self.ctx.rec
        return any(t.dirty for t in self.tracks) or bool(rec is not None and getattr(rec, "_tracks_meta_changed", False))

    # --- annulation
    @staticmethod
    def _state_of(track):
        if isinstance(track, EpochTrack):              # place comprise : la piste a pu être prolongée depuis
            return track, (track.values.copy(), track.origin, track.origin_dt,
                           [(s.start, s.n) for s in track.spans], track.density)
        if isinstance(track, EventTrack):
            return track, list(track.events)
        return track, list(track.markers)

    # --- verrouillage (cadenas du panneau Voies) : une piste verrouillée ne se modifie pas
    def is_locked(self, track) -> bool:
        return track is not None and track.name in getattr(self, "locked", set())

    def set_locked(self, track, on):
        if not hasattr(self, "locked"):
            self.locked = set()
        (self.locked.add if on else self.locked.discard)(track.name)
        if on:                                     # états ouverts (touche d'événement) de cette piste : abandonnés
            self.open_events = {k: v for k, v in self.open_events.items() if k[0] != id(track)}
            self._pending_changed(track)
        self.lockChanged.emit()
        self.activeChanged.emit()

    def _refuse_locked(self, track) -> bool:
        """True (et message) si la piste est verrouillée."""
        if self.is_locked(track):
            self.ctx.status.emit(f"🔒 {track.name} : {tr('piste verrouillée (cadenas du panneau Voies)')}")
            return True
        return False

    def _snapshot(self, track):
        self.undo_stack.append(self._state_of(track))
        del self.undo_stack[:-200]

    def _snapshot_many(self, tracks):
        """Une seule étape d'annulation pour plusieurs pistes (Ctrl+Z les restaure ensemble)."""
        tracks = list(dict.fromkeys(tracks))
        if len(tracks) == 1:
            return self._snapshot(tracks[0])
        if tracks:
            self.undo_stack.append(("group", [self._state_of(t) for t in tracks]))
            del self.undo_stack[:-200]

    @staticmethod
    def _restore(track, data):
        if isinstance(track, EpochTrack):
            track.values, track.origin, track.origin_dt, spans, track.density = data
            track.spans = [Span(a, n) for a, n in spans]
        elif isinstance(track, EventTrack):
            track.events = data
            track._reindex()
        else:
            track.markers = data
        track.dirty = True

    def undo(self):
        if not self.undo_stack:
            return
        track, data = self.undo_stack[-1]
        for t, _d in (data if isinstance(track, str) else [(track, data)]):
            if self._refuse_locked(t):                 # annuler modifierait une piste verrouillée
                return
        track, data = self.undo_stack.pop()
        for t, d in (data if isinstance(track, str) else [(track, data)]):
            self._restore(t, d)
        self.changed.emit()

    # --- clavier
    def state_for_key(self, text):
        """(piste, état) de la touche, cherché dans la piste courante puis les autres pistes actives."""
        if not text:
            return None
        k = text.lower()
        for t in self.keyboard_tracks():
            s = next((s for s in t.states if s.key and s.key.lower() == k), None)
            if s is not None:
                return t, s
        return None

    def press(self, text, window=False) -> bool:
        """Touche d'un état (au curseur, donc aussi pendant la lecture) :
          piste d'époques    -> scorer l'époque puis avancer (pas pendant la lecture) ;
          piste de marqueurs -> marqueur de cet état au curseur ;
          piste d'événements -> comme BORIS : la touche d'un état l'ouvre au curseur, la même
                                touche le ferme (événement créé). Plusieurs états peuvent être
                                ouverts ensemble si la piste permet les chevauchements ; sinon
                                ouvrir un état ferme le précédent."""
        hit = self.state_for_key(text)
        if hit is None:
            return False
        t, st = hit
        if self._refuse_locked(t):
            return True                                # touche consommée : pas d'autre raccourci
        if t is not self.active:
            self.ctx.status.emit(f"{text} → {st.label} ({t.name})")
        if isinstance(t, EpochTrack):
            if window:                                 # Ctrl+Maj + touche : toute la fenêtre affichée
                self.score_window(st.code, track=t)
            else:
                self.score_epoch(st.code, track=t)
            return True
        if window:                                     # Ctrl+Maj + touche : hypnogrammes seulement
            return False
        if t is self.active:
            self.current_code = st.code
        if isinstance(t, MarkerTrack):
            self.add_marker(self.ctx.cursor, track=t, code=st.code)
        elif isinstance(t, EventTrack):
            now, key = self.ctx.cursor, (id(t), st.code)
            if key in self.open_events:
                self._close_event(t, st.code, self.open_events.pop(key), now)
            else:
                if not t.allow_overlap:                 # états exclusifs : le précédent se ferme ici
                    for k in [k for k in self.open_events if k[0] == id(t)]:
                        self._close_event(t, k[1], self.open_events.pop(k), now)
                self.open_events[key] = now
            self._pending_changed(t)
        self.activeChanged.emit()
        return True

    def _close_event(self, t, code, start, end):
        a, b = sorted((start, end))
        if b - a < 1e-3:
            self.ctx.status.emit(tr("Événement de durée nulle : déplacer le curseur avant le 2e appui"))
            return
        self.add_event(a, b, track=t, code=code)

    def _pending_changed(self, t):
        """Dernier événement ouvert (zone affichée) + liste des états ouverts (toutes pistes)."""
        by_id = {id(x): x for x in self.tracks}
        opened = [(by_id.get(k[0]), k[1], s) for k, s in self.open_events.items() if k[0] in by_id]
        self.pending = opened[-1] if opened else None
        if opened:
            self.ctx.status.emit(f"{tr('En cours')} : " + ", ".join(f"{tk.label(c)} ({tk.name})" for tk, c, _s in opened)
                                 + f"  — {tr('même touche pour fermer, Échap pour annuler')}")
        self.pendingChanged.emit()

    def cancel_pending(self) -> bool:
        if self.pending is None and not self.open_events:
            return False
        self.pending = None
        self.open_events = {}
        self.pendingChanged.emit()
        return True

    def target_time(self):
        c = self.ctx
        return c.cursor if c.t0 <= c.cursor < c.t1 else c.t0 + 1e-6

    def score_epoch(self, code, t=None, track=None):
        tr_ = track if track is not None else self.active_epoch()
        if not isinstance(tr_, EpochTrack):
            return
        if self._refuse_locked(tr_):
            return
        t = self.target_time() if t is None else t
        a, b = tr_.epoch_bounds(t)
        self._snapshot(tr_)
        tr_.set_range(a, b, code)
        self.changed.emit()
        if self.auto_advance and not getattr(self.ctx, "playing", False):   # pendant la lecture : on ne saute pas
            c = self.ctx
            # la vue défile d'une époque : l'époque suivante prend la place de celle qu'on vient de scorer ;
            # curseur (trait bleu) au MILIEU de l'époque à scorer = position de l'image vidéo affichée
            c.set_view(c.t0 + (b - a), c.t1 + (b - a))
            c.set_cursor(b + (b - a) / 2)

    def unscore_previous(self, track=None) -> bool:
        """Retour arrière : l'époque PRÉCÉDENT celle du curseur (celle qu'on vient de scorer, la
        touche d'état avançant d'une époque) redevient non scorée, et la vue recule d'une époque
        (inverse exact d'une touche d'état). Pendant la lecture, la vue ne bouge pas."""
        tr_ = track if track is not None else self.active_epoch()
        if not isinstance(tr_, EpochTrack) or self._refuse_locked(tr_):
            return False
        a, _b = tr_.epoch_bounds(self.target_time())
        pa, pb = a - tr_.epoch, a
        if pb <= tr_.origin + 1e-9:                    # première époque : rien avant
            return False
        self._snapshot(tr_)
        tr_.set_range(pa, pb, tr_.default)
        self.changed.emit()
        if not getattr(self.ctx, "playing", False):
            c = self.ctx
            c.set_view(c.t0 - tr_.epoch, c.t1 - tr_.epoch)
            c.set_cursor((pa + pb) / 2)
        return True

    def score_window(self, code, track=None):
        """Ctrl+Maj + touche d'un état : toutes les époques de la fenêtre affichée (celles dont le
        milieu est dans la fenêtre) prennent cet état, en une seule étape d'annulation ; la
        vue ne bouge pas."""
        tr_ = track if track is not None else self.active_epoch()
        if not isinstance(tr_, EpochTrack) or self._refuse_locked(tr_):
            return False
        c = self.ctx
        e = tr_.epoch
        a = tr_.epoch_bounds(c.t0 + e / 2)[0]
        b = tr_.epoch_bounds(c.t1 - e / 2)[1]
        if b <= a:                                     # fenêtre plus courte qu'une époque : celle du curseur
            a, b = tr_.epoch_bounds(self.target_time())
        self._snapshot(tr_)
        tr_.set_range(a, b, code)
        self.changed.emit()
        n = int(round((b - a) / e))
        c.status.emit(f"{n} {tr('époques')} → {tr_.label(code)} ({tr_.name})")
        return True

    def epoch_view(self):
        """Fenêtre = 1 époque (de l'hypnogramme actif), alignée sur la grille, curseur dedans."""
        tr_ = self.active_epoch()
        if not isinstance(tr_, EpochTrack):
            return
        a, b = tr_.epoch_bounds(self.target_time())
        self.ctx.set_view(a, b)
        self.ctx.set_cursor((a + b) / 2)                  # milieu de l'époque

    # --- événements / marqueurs
    def add_event(self, t0, t1, track=None, code=None):
        tr_ = track if track is not None else self.active
        code = self.current_code if code is None else code
        if not isinstance(tr_, EventTrack) or code is None or abs(t1 - t0) < 1e-3 or self._refuse_locked(tr_):
            return None
        self._snapshot(tr_)
        e = tr_.add(min(t0, t1), max(t0, t1), code)
        self.changed.emit()
        return e

    def add_marker(self, t, track=None, code=None):
        tr_ = track if track is not None else self.active
        code = self.current_code if code is None else code
        if not isinstance(tr_, MarkerTrack) or code is None or self._refuse_locked(tr_):
            return None
        self._snapshot(tr_)
        m = tr_.add(t, code)
        self.changed.emit()
        return m

    def remove_item(self, track, item):
        self.remove_items([(track, item)], notify_tracks=False)

    def remove_items(self, pairs, notify_tracks=True) -> int:
        """Supprime des événements / marqueurs [(piste, élément)] : une seule étape d'annulation,
        une seule passe par piste (rapide même pour des milliers d'éléments)."""
        by_track = {}
        locked = set()
        for t, it in pairs:
            if self.is_locked(t):                      # pistes verrouillées : rien n'est supprimé
                locked.add(t.name)
                continue
            by_track.setdefault(id(t), (t, set()))[1].add(id(it))
        if locked:
            self.ctx.status.emit(f"🔒 {', '.join(sorted(locked))} : {tr('piste verrouillée (cadenas du panneau Voies)')}")
        if not by_track:
            return 0
        self._snapshot_many([t for t, _ids in by_track.values()])
        n = 0
        for t, ids in by_track.values():
            if isinstance(t, EventTrack):
                before = len(t.events)
                t.events = [e for e in t.events if id(e) not in ids]
                t._reindex()
                n += before - len(t.events)
            elif isinstance(t, MarkerTrack):
                before = len(t.markers)
                t.markers = [m for m in t.markers if id(m) not in ids]
                n += before - len(t.markers)
            t.dirty = True
        self.changed.emit()
        if notify_tracks:                         # liste des événements, panneaux (pas au clavier : rapide)
            self.ctx.tracksChanged.emit()
        return n

    def edit_item(self, track, item, notify_tracks=True, **changes):
        """Modifie un événement / marqueur (code, start, end, time, channel, comment) : l'élément
        est REMPLACÉ par une copie modifiée, pour que Ctrl+Z restaure l'ancien. Début et fin sont
        remis dans l'ordre. Renvoie le nouvel élément (ou None si rien n'a changé)."""
        from dataclasses import replace
        allowed = ("code", "start", "end", "channel", "comment") if isinstance(track, EventTrack) \
            else ("code", "time", "comment")
        changes = {k: v for k, v in changes.items() if k in allowed and getattr(item, k) != v}
        if not changes or self._refuse_locked(track):
            return None
        new = replace(item, **changes)
        if isinstance(track, EventTrack):
            if new.end < new.start:
                new.start, new.end = new.end, new.start
            if new.end - new.start < 1e-3:
                return None
        lst = track.events if isinstance(track, EventTrack) else track.markers
        i = next((k for k, x in enumerate(lst) if x is item), None)
        if i is None:
            return None
        self._snapshot(track)
        lst = list(lst)                       # nouvelle liste : l'instantané garde l'ancienne intacte
        lst[i] = new
        if isinstance(track, EventTrack):
            track.events = lst
            if "start" in changes or "end" in changes:
                track._reindex()
            else:
                track._ver += 1
                track._arr = None
        else:
            track.markers = lst
            if "time" in changes:
                track.markers.sort(key=lambda m: m.time)
        track.dirty = True
        self.changed.emit()
        if notify_tracks:
            self.ctx.tracksChanged.emit()
        return new

    def items_at(self, t, tol):
        """(piste, élément) sous le temps t, dans les pistes actives (la courante d'abord)."""
        out = []
        for tr_ in self.keyboard_tracks():
            if isinstance(tr_, EventTrack):
                out += [(tr_, e) for e in tr_.at(t)]
            elif isinstance(tr_, MarkerTrack):
                m = tr_.nearest(t)
                if m is not None and abs(m.time - t) <= tol:
                    out.append((tr_, m))
        return out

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
                    self.edit_item(track, it, notify_tracks=False, comment=txt)
            sub.addAction(tr("Commentaire…"), comment)
        menu.addAction(tr("Liste des événements…"), lambda: show_event_list(self, parent))
        menu.addSeparator()
        return True

    def _set_code(self, track, it, code):
        self.edit_item(track, it, notify_tracks=False, code=code)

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

    def import_hypnogram(self, parent=None):
        """Scorage > Importer… : choisir un .exp, créer la liste de codes
        (préréglage d'états) et une nouvelle piste remplie avec ses .H."""
        rec = self.ctx.rec
        if rec is None:
            QMessageBox.information(parent, tr("Importer une piste d'états"), tr("Ouvrez d'abord un enregistrement."))
            return None
        from PySide6.QtWidgets import QFileDialog
        from ..io.exp import import_hypnogram, read_hypnograms
        from .presets import library, save_preset, states_to_data
        start_dir = os.path.dirname(rec.path) if rec.path else ""
        path, _ = QFileDialog.getOpenFileName(parent, tr("Importer une piste d'états (.exp)"), start_dir, "EXP (*.exp)")
        if not path:
            return None
        try:
            sources = read_hypnograms(path)
        except Exception as e:
            QMessageBox.critical(parent, tr("Importer une piste d'états"), f"{os.path.basename(path)} :\n{e}")
            return None
        if not sources:
            QMessageBox.warning(parent, tr("Importer une piste d'états"), tr("Aucune piste d'états dans ce .exp."))
            return None
        dlg = ImportHypnoDialog(sources, path, parent)
        if dlg.exec() != QDialog.Accepted:
            return None
        src = dlg.source()
        if not any(ok for *_x, ok in src.files):
            QMessageBox.warning(parent, tr("Importer une piste d'états"), tr("Aucun fichier .H trouvé."))
            return None
        list_name, track_name = dlg.list_name.text().strip(), dlg.track_name.text().strip()
        save_def = dlg.save_def.isChecked()
        if save_def and list_name in library("states") and QMessageBox.question(
                parent, tr("Importer une piste d'états"),
                f"{tr('La liste de codes')} « {list_name} » {tr('existe déjà. La remplacer ?')}") != QMessageBox.Yes:
            return None
        states = [State(s.code, s.label, s.key, s.color) for s in src.states]
        try:
            t, n, added = import_hypnogram(rec, src, track_name, states, dlg.epoch.value())
        except Exception as e:
            QMessageBox.critical(parent, tr("Importer une piste d'états"), str(e))
            return None
        if save_def:                                  # seulement si demandé (sinon : états dans la piste)
            save_preset("states", list_name, states_to_data(t.states))
        rec._tracks_meta_changed = True
        self.ctx.tracksChanged.emit()
        self.set_active(t)
        msg = f"{track_name} : {n} s {tr('importées')}"
        if save_def:
            msg += f" ; {tr('liste de codes')} « {list_name} » {tr('enregistrée')}"
        if added:
            msg += f" ({tr('codes ajoutés')} : {', '.join(map(str, added))})"
        if n == 0:
            QMessageBox.warning(parent, tr("Importer une piste d'états"),
                                tr("Les fichiers .H ne recouvrent pas cet enregistrement : piste vide."))
        self.ctx.status.emit(msg)
        return t

    def import_events(self, parent=None):
        """Scorage > Importer > Événements (.mat) : détections SlipAnalysis, affichées
        sur la voie où elles ont été détectées (convertis en .events.tsv dans Events/, le .mat n'est pas modifié)."""
        rec = self.ctx.rec
        if rec is None:
            return []
        from PySide6.QtWidgets import QFileDialog
        from ..io.exp import import_mat_events
        from ..io.matevents import read_mat_events
        paths, _ = QFileDialog.getOpenFileNames(parent, tr("Importer des événements (.mat)"),
                                                os.path.dirname(rec.path) if rec.path else "", "MAT (*.mat)")
        made = []
        chans = [c.name for g in rec.groups for c in g.channels]
        for path in paths:
            try:
                info = read_mat_events(path, chans)
            except Exception as e:                  # noqa: BLE001
                QMessageBox.warning(parent, tr("Importer des événements"), f"{os.path.basename(path)} :\n{e}")
                continue
            d = ImportEventsDialog(path, info, chans, parent)
            if d.exec() != QDialog.Accepted:
                continue
            t = import_mat_events(rec, path, d.name.text().strip() or "Events", d.display.currentData(),
                                  labels=d.labels())
            made.append(t)
            self.ctx.status.emit(f"{t.name} : {len(t.events)} {tr('événement(s) importé(s)')}")
        if made:
            self.ctx.tracksChanged.emit()
            self.set_active(made[-1])
        return made

    def import_track_files(self, parent=None):
        """Scorage > Importer > Pistes SnooPy : hypnogrammes (.epochs.tsv), événements,
        marqueurs écrits ailleurs (export, autre enregistrement, autre PC, script...),
        copiés dans Events/."""
        rec = self.ctx.rec
        if rec is None:
            return []
        from PySide6.QtWidgets import QFileDialog
        from ..io.exp import import_track_file
        paths, _ = QFileDialog.getOpenFileNames(parent, tr("Importer une piste SnooPy"),
                                                os.path.dirname(rec.path) if rec.path else "",
                                                tr("Pistes SnooPy (*.epochs.tsv *.events.tsv *.markers.tsv *.tsv);;"
                                                   "Tous (*.*)"))
        made = []
        for path in paths:
            try:
                t = import_track_file(rec, path)
            except Exception as e:                  # noqa: BLE001
                QMessageBox.warning(parent, tr("Importer une piste SnooPy"), f"{os.path.basename(path)} :\n{e}")
                continue
            made.append(t)
            if t.kind == "Epoch":
                self.ctx.status.emit(f"{t.name} : {getattr(t, 'imported', 0):.0f} s {tr('importées')}")
                if not getattr(t, "imported", 0):
                    QMessageBox.warning(parent, tr("Importer une piste SnooPy"),
                                        f"{t.name} : {tr('aucune époque scorée ne recouvre cet enregistrement')}")
            else:
                n = len(t.events) if t.kind == "Event" else len(t.markers)
                self.ctx.status.emit(f"{t.name} : {n} {tr('élément(s) importé(s)')}")
        if made:
            self.ctx.tracksChanged.emit()
            self.set_active(made[-1])
        return made

    def display_of(self, track) -> str:
        """Affichage d'une piste sur les signaux : shade (ombrage) / band (bandeau) / both.
        Événements : réglage de la piste (dans son fichier) ; hypnogrammes et marqueurs :
        réglage par piste mémorisé avec la vue (défaut : Options ▸ Scorage)."""
        from ..scoring.tracks import display_style
        if isinstance(track, EventTrack):
            return display_style(track.display)
        st = self.styles.get(track.name)
        if st in ("shade", "band", "both"):
            return st
        if isinstance(track, EpochTrack):
            from .dialogs import score_style
            return score_style()[0]
        return "both"                                   # marqueurs : trait + repère dans le bandeau

    def set_display(self, track, mode):
        if mode not in ("shade", "band", "both"):
            return
        if isinstance(track, EventTrack):
            if track.display == mode:
                return
            track.display = mode
            track.dirty = True
            if self.ctx.rec is not None:
                self.ctx.rec._tracks_meta_changed = True
        else:
            if self.styles.get(track.name) == mode:
                return
            self.styles[track.name] = mode
        self.ctx.tracksChanged.emit()
        self.changed.emit()

    BAND_HEIGHTS = (1, 2, 4, 7, 12, 20)

    def height_of(self, track):
        """Hauteur (px) de la ligne de la piste dans le bandeau ; None : hauteur commune
        (Options ▸ Scorage). Événements : hauteur de chaque ligne de type."""
        h = self.heights.get(track.name)
        return int(h) if h else None

    def set_height(self, track, px):
        """px : None (hauteur commune) ou 1 à 60."""
        px = None if not px else max(1, min(60, int(px)))
        if self.height_of(track) == px:
            return
        if px is None:
            self.heights.pop(track.name, None)
        else:
            self.heights[track.name] = px
        self.ctx.tracksChanged.emit()
        self.changed.emit()

    def set_state_color(self, track, code, color):
        """Couleur d'un état / type d'événement (enregistrée avec la piste)."""
        st = next((x for x in track.states if x.code == code), None)
        if st is None or st.color == color:
            return
        st.color = color
        if self.ctx.rec is not None:
            self.ctx.rec._tracks_meta_changed = True
        self.ctx.tracksChanged.emit()
        self.activeChanged.emit()
        self.changed.emit()

    def fill_track_display_menu(self, m: QMenu, track, parent=None):
        """Clic droit sur une piste (panneau Voies) : affichage sur les signaux, hauteur dans le
        bandeau, propriétés (les couleurs sont celles des états : Définitions des événements /
        Propriétés)."""
        from PySide6.QtGui import QActionGroup
        from PySide6.QtWidgets import QInputDialog
        m.addSection(tr("Affichage sur les signaux"))
        g = QActionGroup(m)
        for key, lab in DISPLAY_CHOICES:
            a = m.addAction(tr(lab), lambda k=key: self.set_display(track, k))
            a.setCheckable(True)
            a.setChecked(self.display_of(track) == key)
            g.addAction(a)

        from .dialogs import score_style
        hm = m.addMenu(tr("Hauteur dans le bandeau"))
        cur = self.height_of(track)
        hg = QActionGroup(hm)
        a = hm.addAction(f"{tr('Commune')} ({score_style()[1]} px)", lambda: self.set_height(track, None))
        a.setCheckable(True)
        a.setChecked(cur is None)
        hg.addAction(a)
        for v in self.BAND_HEIGHTS:
            a = hm.addAction(f"{v} px", lambda v=v: self.set_height(track, v))
            a.setCheckable(True)
            a.setChecked(cur == v)
            hg.addAction(a)

        def other():
            v, ok = QInputDialog.getInt(parent, tr("Hauteur dans le bandeau"), tr("Hauteur (px)"),
                                        cur or score_style()[1], 1, 60)
            if ok:
                self.set_height(track, v)
        a = hm.addAction(tr("Autre…") + (f" ({cur} px)" if cur and cur not in self.BAND_HEIGHTS else ""), other)
        a.setCheckable(True)
        a.setChecked(bool(cur) and cur not in self.BAND_HEIGHTS)
        hg.addAction(a)
        if isinstance(track, EventTrack):
            m.addSeparator()
            m.addAction(tr("Propriétés…"), lambda: self.edit_event_track(track, parent))
        return m

    def shift_track(self, track, parent=None):
        """Décale tous les temps d'une piste d'événements / de marqueurs (offset faux)."""
        if not isinstance(track, (EventTrack, MarkerTrack)):
            QMessageBox.information(parent, tr("Décaler les temps"),
                                    tr("Choisissez une piste d’événements ou de marqueurs."))
            return False
        d = ShiftDialog(track, self.ctx.rec, parent)
        if d.exec() != QDialog.Accepted or d.delta() == 0:
            return False
        track.shift(d.delta())
        self.ctx.rec._tracks_meta_changed = True
        self.ctx.tracksChanged.emit()
        self.activeChanged.emit()
        self.ctx.status.emit(f"{track.name} : {tr('temps décalés de')} {d.delta():+.3f} s")
        return True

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
        box = QMessageBox(QMessageBox.Question, tr("Retirer la piste"),
                          f"{tr('Retirer la piste')} « {track.name} » ?\n"
                          f"{tr('À l enregistrement, ses fichiers sont rangés dans Events/Deleted (récupérables).')}",
                          QMessageBox.Yes | QMessageBox.No, parent)
        comp = density_companions(self.ctx.rec, track)
        cb = None
        if comp:
            # case gardée en Python ET avec un parent : une case temporaire était détruite par Python
            # pendant que Qt s'en servait (plantage Windows 0xc0000374 en retirant un hypnogramme
            # automatique qui a son hypnodensité)
            cb = QCheckBox(tr("Retirer aussi son hypnodensité") + " : " + ", ".join(f"« {t.name} »" for t in comp), box)
            cb.setChecked(True)
            box.setCheckBox(cb)
        if box.exec() != QMessageBox.Yes:
            return
        gone = [track] + (comp if cb is not None and cb.isChecked() else [])
        for t in gone:
            if t in self.ctx.rec.tracks:
                self.ctx.rec.tracks.remove(t)
            self._drop_open(t)
        gid = {id(t) for t in gone}
        # annuler ne doit plus toucher une piste retirée
        self.undo_stack = [u for u in self.undo_stack
                           if (all(id(t) not in gid for t, _d in u[1]) if isinstance(u[0], str) else id(u[0]) not in gid)]
        self.actives = [t for t in self.actives if id(t) not in gid]
        self.ctx.rec._retired = getattr(self.ctx.rec, "_retired", []) + gone
        self.ctx.rec._tracks_meta_changed = True
        # nouvelle piste active AVANT d'annoncer le changement : les panneaux ne doivent jamais
        # chercher la piste retirée (plantage du panneau Scorage)
        self.set_active(next((t for t in self.tracks if t.kind == "Epoch"), self.tracks[0] if self.tracks else None))
        self.ctx.tracksChanged.emit()

    def fill_track_menu(self, m: QMenu, parent=None):
        """Pistes : tout se règle dans le gestionnaire (renommer, durée d'époque,
        dupliquer, supprimer) ; ici seulement l'accès et les préréglages d'états."""
        m.addAction(tr("Gestionnaire des pistes d'événements…") + "\tCtrl+T", lambda: TrackManager(self, parent).exec())
        from .eventdefs import EventDefinitionsDialog
        m.addAction(tr("Définitions des événements…"), lambda: EventDefinitionsDialog(self, parent).exec())
        self.fill_event_tracks_menu(m.addMenu(tr("Pistes d'événements et de marqueurs")), parent)
        self.fill_states_presets_menu(m.addMenu(tr("Préréglages d'états")), parent)
        return m

    def fill_event_tracks_menu(self, m: QMenu, parent=None):
        """Une entrée par piste d'événements (propriétés, décalage, affichage) et par piste
        de marqueurs (décalage)."""
        evs = [t for t in self.tracks if isinstance(t, EventTrack)]
        mks = [t for t in self.tracks if isinstance(t, MarkerTrack)]
        if not evs and not mks:
            a = m.addAction(tr("(aucune : Scorage > Importer > Événements)"))
            a.setEnabled(False)
            return m
        for t in mks:
            sm = m.addMenu(f"{t.name}  ({len(t.markers)})")
            sm.addAction(tr("Décaler les temps…"), lambda t=t: self.shift_track(t, parent))
        if evs and mks:
            m.addSeparator()
        for t in evs:
            sm = m.addMenu(f"{t.name}  ({len(t.events)})")
            sm.addAction(tr("Propriétés…"), lambda t=t: self.edit_event_track(t, parent))
            sm.addAction(tr("Décaler les temps…"), lambda t=t: self.shift_track(t, parent))
            sm.addSeparator()
            for key, lab in DISPLAY_CHOICES:
                a = sm.addAction(tr(lab), lambda t=t, k=key: self.set_display(t, k))
                a.setCheckable(True)
                a.setChecked(self.display_of(t) == key)
        return m

    def edit_event_track(self, track, parent=None):
        if isinstance(track, EventTrack):
            EventTrackDialog(self, track, parent).exec()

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
        # le plus courant d'abord : appliquer un préréglage, puis enregistrer
        if lib:
            ap = m.addMenu(tr("Appliquer à la piste active"))
            ap.setEnabled(t is not None)
            for name in sorted(lib):
                ap.addAction(f"{name}  ({len(lib[name])})", lambda n=name: apply(n))
        a = m.addAction(tr("Enregistrer les états comme préréglage…"), save)
        a.setEnabled(t is not None)
        m.addSeparator()
        m.addAction(tr("Importer des états…"), imp)
        a = m.addAction(tr("Exporter les états…"),
                        lambda: export_file(parent, "states", states_to_data(t.states), t.name))
        a.setEnabled(t is not None)
        if lib:
            dm = m.addMenu(tr("Supprimer un préréglage"))
            for name in sorted(lib):
                dm.addAction(name, lambda n=name: delete_preset("states", n))
        return m

    def event_list(self, parent=None):
        show_event_list(self, parent)

    def save_tracks(self):
        from ..io.exp import save_tracks
        return save_tracks(self.ctx.rec) if self.ctx.rec is not None else 0


def density_companions(rec, track) -> list:
    """Pistes d'hypnodensité créées avec l'hypnogramme `track` : « nom (hypnodensity) » (et
    « Automatic hypnodensity » pour « Automatic hypnogram »), éventuellement suivi de « 2 », « 3 »…"""
    import re
    if getattr(track, "density", None) is not None:
        return []
    bases = [f"{track.name} (hypnodensity)"] + (["Automatic hypnodensity"] if track.name == "Automatic hypnogram" else [])
    pat = re.compile("(?:" + "|".join(re.escape(b) for b in bases) + r")(?: \d+)?")
    return [t for t in rec.tracks if t is not track and getattr(t, "density", None) is not None
            and pat.fullmatch(t.name)]


def toggle_active(scoring, track, on, parent=None) -> bool:
    """Active / désactive une piste depuis l'interface (panneau Voies, menu Scorage).
    Touche déjà prise par une autre piste active : proposer de désactiver celle-ci.
    Renvoie True si l'état a changé comme demandé."""
    res = scoring.set_track_active(track, on)
    if not res:
        return True
    if res == [None]:
        scoring.ctx.status.emit(tr("Il faut au moins une piste active"))
        return False
    r = QMessageBox.question(
        parent, tr("Pistes actives"),
        f"{track.name} : {tr('touches déjà utilisées par une piste active')}\n\n"
        + "\n".join(f"« {k} » {lab} — {tr('déjà')} « {ol} » ({on_})" for k, lab, on_, ol in res[:12])
        + f"\n\n{tr('Activer cette piste et désactiver les pistes en conflit ?')}")
    if r != QMessageBox.Yes:
        return False
    cur = scoring.active
    scoring.set_active(track)                       # désactive les pistes en conflit
    if cur is not None and scoring.is_active(cur) and cur is not track:
        scoring._set_current(cur)                   # la piste courante ne change pas
        scoring.activeChanged.emit()
    return True


def show_event_list(scoring, parent=None):
    """Scorage > Liste des événements : le panneau ancrable de la fenêtre principale
    (sinon une fenêtre non modale, réutilisée)."""
    main = parent.window() if parent is not None else None
    dock = getattr(main, "docks", {}).get("EventListPanel") if main is not None else None
    if dock is not None:
        dock.show()
        dock.raise_()
        dock.widget().body.view.setFocus()
        return dock.widget().body
    from .eventlist import EventListDialog
    w = getattr(scoring, "_event_list", None)
    if w is None:
        w = scoring._event_list = EventListDialog(scoring, parent.window() if parent is not None else None)
    w.show()
    w.raise_()
    w.activateWindow()
    return w


# ---------------------------------------------------------------------------
def event_slots(track) -> dict:
    """{code: (rang, nombre)} des états PRÉSENTS dans une piste d'événements, dans l'ordre de
    la liste d'états : chaque état a sa tranche de hauteur, deux états qui se chevauchent
    restent visibles. Mis en cache (recalculé quand la piste change)."""
    ver = getattr(track, "_ver", None)
    cache = getattr(track, "_slots_cache", None)
    if cache is not None and cache[0] == ver and ver is not None:
        return cache[1]
    import numpy as np
    present = set(np.unique(track.arrays()[2]).tolist()) if track.events else set()
    order = [s.code for s in track.states if s.code in present] + sorted(present - {s.code for s in track.states})
    slots = {c: (k, len(order)) for k, c in enumerate(order)}
    track._slots_cache = (ver, slots)
    return slots


def base_channel_names(ch) -> set:
    """Voies d'origine d'une voie (dérivée = filtrée, combinée… : ses opérandes)."""
    ops = getattr(getattr(ch, "group", None), "operands", None)
    if ops:
        out = set()
        for o in ops:
            out |= base_channel_names(o)
        return out
    return {getattr(ch, "name", "")}


def lane_rows(geo) -> dict:
    """(bas, haut) de chaque bande -> noms de voies qu'elle affiche (son nom + voies d'origine de ses
    tracés), pour dessiner un événement sur la voie où il a été détecté, même filtrée. UNE entrée par
    bande : un événement y est dessiné une seule fois, même si la bande vient de plusieurs voies
    (roulis, norme : X, Y, Z) — sinon l'ombrage se superposait et paraissait plus clair."""
    out = {}
    for lane, top, bot, _c, _h in geo:
        names = {lane.name}
        for t in lane.traces:
            names |= base_channel_names(t.channel)
        out.setdefault((bot, top), set()).update(n for n in names if n)
    return out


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
        _style, _px, shade_a = score_style()
        band_u = getattr(self.view, "_band_u", 0.0)
        lay = getattr(self.view, "band_lay", None) or {"hyp": None, "hyps": [], "rows": []}
        hidden = getattr(ctx, "trace_hidden_tracks", set())
        t0, t1 = ctx.t0, ctx.t1
        w = t1 - t0
        top, bottom = 0.5, self.view.geo[-1][2]
        from .dialogs import show_density
        style = (tuple(self.sc.display_of(t) for t in ctx.rec.tracks) + (show_density(),)
                 + tuple(sorted(self.sc.heights.items())))                          # (cache)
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
        tracks = [t for t in ctx.rec.tracks if t.name not in hidden]     # cases du panneau Voies
        act = self.sc.active
        # fond : l'hypnogramme ACTIF (celui du cadre orange), sinon le 1er affiché
        ae = self.sc.active_epoch()
        ep = ae if ae is not None and ae in tracks else \
            next((t for t in tracks if isinstance(t, EpochTrack)), None)
        if ep is not None and self.sc.display_of(ep) in ("shade", "both"):
            # ombrage sur toutes les voies : l'hypnogramme ACTIF seulement (plusieurs ombrages
            # superposés seraient illisibles)
            for a, b, code in ep.segments(lo, hi):
                st = ep.state(code)
                if st is None or (code == ep.default and st.label.upper() in ("ND", "")):
                    continue
                c = QColor(st.color)
                c.setAlpha(shade_a)
                p.setBrush(QBrush(c))
                p.drawRect(QRectF(a, bottom, b - a, top - bottom))
        from .dialogs import show_density
        dens = show_density()
        npx = max(50, int(self.view.vb.width() or 800))
        for hy, y0, y1 in lay.get("hyps", []):          # bandeaux : une ligne par hypnogramme
            if dens and getattr(hy, "density", None) is not None:
                # hypnodensité : probabilités empilées (~3 cases par pixel de la zone tamponnée)
                cols = [QColor(hy.state(c).color if hy.state(c) else "#808080") for c in hy.density_codes]
                for c in cols:
                    c.setAlpha(255 if hy is ep else 200)
                for a, b, pr in hy.density_bins(lo, hi, 3 * npx):
                    y = y0
                    for c, v in zip(cols, pr):
                        if v <= 0:
                            continue
                        h = (y1 - y0) * float(v)
                        p.setBrush(QBrush(c))
                        p.drawRect(QRectF(a, y, b - a, h))
                        y += h
                continue
            for a, b, code in hy.segments(lo, hi):
                st = hy.state(code)
                if st is None or (code == hy.default and st.label.upper() in ("ND", "")):
                    continue
                c = QColor(st.color)
                c.setAlpha(255 if hy is ep else 200)
                p.setBrush(QBrush(c))
                p.drawRect(QRectF(a, y0, b - a, y1 - y0))
        if ep is not None:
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
        # événements (toutes pistes Event ; les actives plus marquées) : sur toute la
        # hauteur, sur la voie de l'événement, ou en bandeau en haut des voies
        rows = None
        band_rows = {}                                   # piste -> [(code, bas, haut)] : une ligne par type
        for t_, code, y0, y1 in lay["rows"]:
            band_rows.setdefault(id(t_), []).append((code, y0, y1))
        sh_act = min(255, int(round(shade_a * 3.3)))     # ombrage des événements : suit « Intensité de l'ombrage »
        for tr_ in tracks:
            if not isinstance(tr_, EventTrack) or not tr_.events:
                continue
            mode = self.sc.display_of(tr_)               # shade / band / both
            on = self.sc.is_active(tr_)
            brushes = {}

            def brush(code, alpha, tr_=tr_, brushes=brushes):
                b = brushes.get((code, alpha))
                if b is None:
                    st = tr_.state(code)
                    c = QColor(st.color if st else "#808080")
                    c.setAlpha(alpha)
                    b = brushes[(code, alpha)] = QBrush(c)
                return b
            many = tr_.count_in(lo, hi) > 4000          # vue très large : aperçu réduit (rapide)
            slot = event_slots(tr_)                     # états de la piste (aperçu : un par état)
            if mode in ("shade", "both"):
                # ombrage : sur la voie de l'événement s'il en a une, sinon sur toutes les voies
                if rows is None:
                    rows = lane_rows(self.view.geo)
                a_sh = sh_act if on else max(8, sh_act // 2)
                for (y0, y1), names in rows.items():   # une fois par bande
                    if many:                              # aperçu par état (sinon un état masque l'autre)
                        items = [(a, b, c) for c in slot for a, b, _c in
                                 tr_.overview(lo, hi, 3000, channels=sorted(names), codes=[c])]
                    else:
                        items = [(e.start, e.end, e.code) for e in tr_.in_window(lo, hi)
                                 if not e.channel or names & set(e.channel.split(","))]
                    for a, b, code in items:           # toute la hauteur de la voie (événements qui se
                        p.setBrush(brush(code, a_sh))  # chevauchent : les couleurs se superposent)
                        p.drawRect(QRectF(a, y0, b - a, y1 - y0))
            if mode in ("band", "both"):
                # au-dessus de la voie la plus haute, une ligne par type : pas de chevauchement
                ys = {code: (y0, y1) for code, y0, y1 in band_rows.get(id(tr_), [])}
                if many:                                  # aperçu : un aperçu par type (sinon un type masque l'autre)
                    items = [(a, b, c) for c in ys for a, b, _c in tr_.overview(lo, hi, 3000, codes=[c])]
                else:
                    items = [(e.start, e.end, e.code) for e in tr_.in_window(lo, hi)]
                for a, b, code in items:
                    if code in ys:
                        y0, y1 = ys[code]
                        p.setBrush(brush(code, 220 if on else 160))
                        p.drawRect(QRectF(a, y0, b - a, y1 - y0))
        # marqueurs : trait fin sur toute la hauteur des voies (ombrage) et / ou repère plein
        # dans leur ligne du bandeau au-dessus des voies (bandeau)
        mk_rows = {id(t_): (y0, y1) for t_, y0, y1 in lay.get("markers", [])}
        for tr_ in tracks:
            if isinstance(tr_, MarkerTrack):
                band = mk_rows.get(id(tr_))
                line = self.sc.display_of(tr_) in ("shade", "both")
                for m in tr_.in_window(lo, hi):
                    st = tr_.state(m.code)
                    col = QColor(st.color if st else "#e0af68")
                    pen = QPen(col)
                    pen.setCosmetic(True)
                    pen.setWidth(2 if self.sc.is_active(tr_) else 1)
                    p.setPen(pen)
                    if line:
                        p.drawLine(pg.QtCore.QPointF(m.time, bottom), pg.QtCore.QPointF(m.time, top))
                    if band is not None:
                        pen.setWidth(4 if self.sc.is_active(tr_) else 3)
                        p.setPen(pen)
                        p.drawLine(pg.QtCore.QPointF(m.time, band[0]), pg.QtCore.QPointF(m.time, band[1]))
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
        ep, view = self.ov.sc.active_epoch(), self.ov.view         # cadre = hypnogramme actif
        if not isinstance(ep, EpochTrack) or not view.geo:
            return None
        a, b = ep.epoch_bounds(self.ov.sc.target_time())
        top = 0.5 + getattr(view, "_band_u", 0.0)                   # le cadre englobe aussi le bandeau
        return QRectF(a, view.geo[-1][2], b - a, top - view.geo[-1][2])

    def paint(self, p, *args):
        r = self._bounds()
        if r is None:
            return
        pen = QPen(ink(QColor("#ff9e64")))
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
        self.kind.addItem(tr("États (par époques)"), "Epoch")
        self.kind.addItem(tr("Événements (de … à …)"), "Event")
        self.kind.addItem(tr("Marqueurs (instants)"), "Marker")
        self.name = QLineEdit(tr("États"))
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
        self.name.setText({"Epoch": tr("États"), "Event": tr("Événements"), "Marker": tr("Marqueurs")}[k])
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
class ImportHypnoDialog(QDialog):
    """Import d'un ancien hypnogramme (.H) décrit par un .exp : on demande le nom
    de la liste de codes (enregistrée en préréglage d'états) et celui de la piste."""

    def __init__(self, sources, exp_path, parent=None):
        super().__init__(parent)
        self.sources = sources
        self.setWindowTitle(tr("Importer une piste d'états"))
        self.src = QComboBox()
        for s in sources:
            self.src.addItem(s.name, s)
        stem = os.path.splitext(os.path.basename(exp_path))[0]
        # les états restent dans la piste importée ; les enregistrer aussi comme définition
        # (bibliothèque de SnooPy, pour d'autres enregistrements) est une option
        self.save_def = QCheckBox(tr("Enregistrer aussi ces états comme définition (pour d'autres enregistrements)"))
        self.save_def.setChecked(False)
        self.list_name = QLineEdit(stem)
        self.list_name.setEnabled(False)
        self.save_def.toggled.connect(self.list_name.setEnabled)
        self.track_name = QLineEdit(f"Hypno {stem}")
        self.epoch = QDoubleSpinBox(decimals=2, minimum=1, maximum=3600, suffix=" s")
        self.info = QLabel()
        self.info.setWordWrap(True)
        form = QFormLayout()
        form.addRow(tr("Fichier"), QLabel(os.path.basename(exp_path)))
        if len(sources) > 1:
            form.addRow(tr("Piste d'états"), self.src)
        form.addRow(tr("Nom de la piste d'états"), self.track_name)
        form.addRow(tr("Durée d'époque"), self.epoch)
        form.addRow(self.save_def)
        form.addRow(tr("Nom de la définition"), self.list_name)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.info)
        lay.addWidget(bb)
        self.src.currentIndexChanged.connect(self._update)
        self._update()

    def source(self):
        return self.src.currentData()

    def _update(self):
        s = self.source()
        self.epoch.setValue(max(1.0, s.epoch))
        n_ok = sum(ok for *_x, ok in s.files)
        codes = ", ".join(f"{st.code}={st.label}" for st in s.states) or tr("aucun")
        txt = f"{tr('Codes')} : {codes}\n{n_ok}/{len(s.files)} {tr('fichier(s) .H trouvé(s)')}"
        missing = [os.path.basename(p) for p, _dt, ok in s.files if not ok]
        if missing:
            txt += f"\n{tr('Introuvables')} : " + ", ".join(missing[:5]) + (" …" if len(missing) > 5 else "")
        self.info.setText(txt)

    def _ok(self):
        if not self.track_name.text().strip() or (self.save_def.isChecked() and not self.list_name.text().strip()):
            QMessageBox.warning(self, self.windowTitle(), tr("Donnez un nom à la liste de codes et à la piste d'états."))
            return
        self.accept()


DISPLAY_CHOICES = (("shade", "Ombrage sur les signaux"), ("band", "Bandeau en haut des voies"),
                   ("both", "Ombrage + bandeau"))    # mêmes 3 choix pour hypnogrammes, événements, marqueurs


class EventTrackDialog(QDialog):
    """Propriétés d'une piste d'événements (comme les états de l'hypnogramme) :
    nom, affichage, et pour chaque type : libellé, couleur, touche, voie(s).
    Affiche aussi d'où vient la piste (.mat lu sur place, TSV) et ce qu'elle contient."""

    def __init__(self, scoring, track, parent=None):
        super().__init__(parent)
        self.sc, self.t = scoring, track
        rec = scoring.ctx.rec
        self.channels = [c.name for g in rec.groups for c in g.channels] if rec is not None else []
        self.setWindowTitle(f"{tr('Propriétés de la piste')} — {track.name}")
        lay = QVBoxLayout(self)
        # --- informations
        n = len(track.events)
        counts = {}
        for e in track.events:
            counts[e.code] = counts.get(e.code, 0) + 1
        src = track.path or "—"
        kind = tr(".mat SlipAnalysis lu sur place (jamais réécrit)") if src.lower().endswith(".mat") else tr("fichier TSV SnooPy")
        span = ""
        if n:
            span = f"{fmt_clock(rec.start, track.events[0].start)} → {fmt_clock(rec.start, track.events[-1].end)}"
        info = QLabel(f"<b>{n}</b> {tr('événement(s)')}  {span}<br>"
                      f"{tr('Source')} : {os.path.basename(src)} <span style='color:#7f88b5'>({kind})</span><br>"
                      + (f"{tr('Si modifiée, enregistrée dans')} : {os.path.basename(track.save_path)}"
                         if src.lower().endswith(".mat") and track.save_path else ""))
        info.setToolTip(src)
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        self.name = QLineEdit(track.name)
        self.display = QComboBox()
        for key, lab in DISPLAY_CHOICES:
            self.display.addItem(tr(lab), key)
        from ..scoring.tracks import display_style
        self.display.setCurrentIndex(max(0, self.display.findData(display_style(track.display))))
        form.addRow(tr("Nom"), self.name)
        form.addRow(tr("Affichage sur les signaux"), self.display)
        lay.addLayout(form)
        # --- types
        chan_by_code = {}
        for e in track.events:
            chan_by_code.setdefault(e.code, e.channel)
        self.table = QTableWidget(len(track.states), 6)
        self.table.setHorizontalHeaderLabels([tr("Code"), tr("Libellé"), tr("Couleur"), tr("Touche"),
                                              tr("Voie(s)"), tr("Nombre")])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.colors = []
        self.chan_orig = []
        for r, st in enumerate(track.states):
            code = QTableWidgetItem(str(st.code))
            code.setFlags(code.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, 0, code)
            self.table.setItem(r, 1, QTableWidgetItem(st.label))
            b = QPushButton()
            b.setStyleSheet(css(f"background:{st.color};"))
            b.clicked.connect(lambda _=False, r=r: self._pick(r))
            self.colors.append(st.color)
            self.table.setCellWidget(r, 2, b)
            self.table.setItem(r, 3, QTableWidgetItem(st.key))
            ch = chan_by_code.get(st.code, "")
            self.chan_orig.append(ch)
            cb = QComboBox()
            cb.setEditable(True)
            cb.addItem(tr("(toutes les voies)"), "")
            for c in self.channels:
                cb.addItem(c, c)
            cb.setCurrentText(ch if ch else tr("(toutes les voies)"))
            cb.setToolTip(tr("Voie(s) où ce type est dessiné ; plusieurs : noms séparés par des virgules"))
            self.table.setCellWidget(r, 4, cb)
            cnt = QTableWidgetItem(str(counts.get(st.code, 0)))
            cnt.setFlags(cnt.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, 5, cnt)
        self.table.resizeColumnsToContents()
        lay.addWidget(QLabel(tr("Types d'événements")))
        lay.addWidget(self.table, 1)
        hint = QLabel(tr("Changer la voie d'un type modifie ses événements : la piste sera enregistrée "
                         "en TSV (le .mat d'origine n'est jamais modifié)."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#7f88b5;"))
        lay.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(720, 420)

    def _pick(self, r):
        c = QColorDialog.getColor(QColor(self.colors[r]), self, tr("Couleur"))
        if c.isValid():
            self.colors[r] = c.name()
            self.table.cellWidget(r, 2).setStyleSheet(f"background:{c.name()};")

    def _apply(self):
        t, rec = self.t, self.sc.ctx.rec
        meta = False
        name = self.name.text().strip()
        if name and name != t.name:
            t.name, meta = name, True
        disp = self.display.currentData()
        if disp != t.display:
            t.display, meta = disp, True
        moved = {}
        for r, st in enumerate(t.states):
            lab = (self.table.item(r, 1).text() or "").strip() or st.label
            key = (self.table.item(r, 3).text() or "").strip()[:1]
            if (lab, self.colors[r], key) != (st.label, st.color, st.key):
                st.label, st.color, st.key = lab, self.colors[r], key
                meta = True
            txt = self.table.cellWidget(r, 4).currentText().strip()
            ch = "" if txt in ("", tr("(toutes les voies)")) else ",".join(x.strip() for x in txt.split(",") if x.strip())
            if ch != self.chan_orig[r]:
                moved[st.code] = ch
        if moved:
            for e in t.events:
                if e.code in moved:
                    e.channel = moved[e.code]
            t._changed()                               # données modifiées : enregistrée en TSV
        if meta or moved:
            if rec is not None:
                rec._tracks_meta_changed = True
            self.sc.ctx.tracksChanged.emit()
            self.sc.activeChanged.emit()
            self.sc.changed.emit()
        self.accept()


# ---------------------------------------------------------------------------
class ImportEventsDialog(QDialog):
    """Import d'un .mat d'événements : nom de la piste, libellé de chaque type,
    et où les afficher (sur leur voie, en bandeau en haut, ou sur toute la hauteur)."""

    def __init__(self, path, info, channels, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{tr('Importer des événements')} — {os.path.basename(path)}")
        stem = os.path.splitext(os.path.basename(path))[0]
        self.name = QLineEdit(stem)
        self.display = QComboBox()
        has_chan = any(info.types.values())
        for key, lab in DISPLAY_CHOICES:
            self.display.addItem(tr(lab), key)
        self.display.setCurrentIndex(0 if has_chan else 1)
        form = QFormLayout()
        form.addRow(tr("Nom de la piste"), self.name)
        form.addRow(tr("Affichage"), self.display)
        self.lab_edits = {}
        counts = {}
        for _a, _b, t, _c in info.events:
            counts[t] = counts.get(t, 0) + 1
        missing = set()
        for t, ch in sorted(info.types.items()):
            e = QLineEdit(f"{stem} {ch}" if ch else f"{stem} {t}")
            self.lab_edits[t] = e
            form.addRow(f"{tr('Type')} {t} · {ch or tr('sans voie')} · {counts.get(t, 0)}", e)
            missing |= {c for c in ch.split(",") if c and c not in channels}
        txt = f"{len(info.events)} {tr('événement(s)')}"
        if info.band:
            txt += f" · {tr('bande')} {info.band} Hz"
        if missing:
            txt += "\n" + tr("Voies absentes de l'enregistrement") + " : " + ", ".join(sorted(missing))
        txt += "\n" + tr("Converti en piste SnooPy (.events.tsv) ; le .mat n'est pas modifié") + "."
        info_l = QLabel(txt)
        info_l.setWordWrap(True)
        info_l.setStyleSheet(css("color:#808080;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(info_l)
        lay.addWidget(bb)

    def labels(self):
        return {t: e.text().strip() for t, e in self.lab_edits.items() if e.text().strip()}


# ---------------------------------------------------------------------------
class ShiftDialog(QDialog):
    """Décalage de tous les temps d'une piste : en secondes, ou en plaçant le
    premier événement à une date/heure donnée (les deux restent synchronisés)."""

    def __init__(self, track, rec, parent=None):
        super().__init__(parent)
        from datetime import timedelta
        from PySide6.QtCore import QDateTime
        from PySide6.QtWidgets import QDateTimeEdit, QDoubleSpinBox
        self.setWindowTitle(f"{tr('Décaler les temps')} — {track.name}")
        times = [e.start for e in track.events] if isinstance(track, EventTrack) else [m.time for m in track.markers]
        self.t_first = min(times) if times else 0.0
        self.start = rec.start if rec is not None else None
        self.sec = QDoubleSpinBox(minimum=-1e9, maximum=1e9, decimals=3, suffix=" s")
        self.sec.setToolTip(tr("Positif : plus tard ; négatif : plus tôt"))
        self.first = QDateTimeEdit()
        self.first.setDisplayFormat("dd/MM/yyyy HH:mm:ss.zzz")
        self.first.setCalendarPopup(True)
        self._busy = False

        def qdt(t):
            d = self.start + timedelta(seconds=t)
            return QDateTime.fromString(d.strftime("%d/%m/%Y %H:%M:%S.%f")[:-3], "dd/MM/yyyy HH:mm:ss.zzz")
        self._to_qdt = qdt
        form = QFormLayout()
        form.addRow(tr("Décalage"), self.sec)
        if self.start is not None and times:
            self._q0 = qdt(self.t_first)
            self.first.setDateTime(self._q0)
            form.addRow(tr("Premier événement à"), self.first)
            now = QLabel(f"{tr('actuellement')} : {self._q0.toString('dd/MM/yyyy HH:mm:ss.zzz')}")
            now.setStyleSheet(css("color:#7f88b5;"))
            form.addRow("", now)
            self.sec.valueChanged.connect(self._from_sec)
            self.first.dateTimeChanged.connect(self._from_date)
        n = QLabel(f"{len(times)} {tr('élément(s)')} · {tr('le fichier est réécrit à l’enregistrement du scorage')}")
        n.setStyleSheet(css("color:#7f88b5;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(n)
        lay.addWidget(bb)

    def _from_sec(self, v):
        if not self._busy:
            self._busy = True
            self.first.setDateTime(self._to_qdt(self.t_first + v))
            self._busy = False

    def _from_date(self, q):
        if not self._busy:
            self._busy = True
            self.sec.setValue(self._q0.msecsTo(q) / 1000.0)
            self._busy = False

    def delta(self):
        return float(self.sec.value())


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
        self.code.setToolTip(tr("Valeur enregistrée dans le fichier de scorage"))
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
        self.msg.setStyleSheet(css("color:#f7768e;"))
        form = QFormLayout()
        form.addRow(tr("Code"), self.code)
        form.addRow(tr("Nom"), self.label)
        form.addRow(tr("Touche"), self.key)
        form.addRow(tr("Couleur"), self.color)
        from PySide6.QtWidgets import QPlainTextEdit
        self.desc = QPlainTextEdit(state.description)
        self.desc.setFixedHeight(64)
        form.addRow(tr("Description"), self.desc)
        self.cat = QLineEdit(state.category)
        form.addRow(tr("Catégorie"), self.cat)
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
        self.color.setStyleSheet(css(f"background:{self._col}; color:#1a1b26; min-height:20px;"))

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
        self.state.description = self.desc.toPlainText().strip()
        self.state.category = self.cat.text().strip()
        self.accept()


# ---------------------------------------------------------------------------
@register
class ScoringPanel(Panel):
    title = "Scoring"
    area = "right"
    visible_by_default = True
    MAX_ROWS = 2000                 # au-delà : liste limitée aux événements autour de la vue

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.sc = ctx.scoring
        self.track = QComboBox()
        self.track.setToolTip(tr("Piste montrée ici (choisir une piste l'active) ; icône clavier = pistes actives"))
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
        self.b_prop = QToolButton(text="⚙")
        self.b_prop.setToolTip(tr("Propriétés de la piste d'événements (affichage, libellés, couleurs, voies)"))
        self.b_prop.clicked.connect(lambda: self.sc.edit_event_track(self.sc.active, self))
        self.info = QLabel()
        self.info.setStyleSheet(css("color:#565f89;"))
        self.info.setWordWrap(True)
        self.info.linkActivated.connect(lambda *_: self.sc.edit_event_track(self.sc.active, self))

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
        self.help.setStyleSheet(css("color:#7f88b5;"))
        for tbl in (self.states, self.events):
            tbl.setMinimumHeight(40)
            tbl.verticalHeader().setDefaultSectionSize(22)

        top = QHBoxLayout()
        top.addWidget(self.track, 1)
        top.addWidget(b_new)
        top.addWidget(self.b_prop)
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
        # pourcentages recalculés après une courte pause (pas à chaque touche : scorage rapide)
        from PySide6.QtCore import QTimer
        self._dyn_timer = QTimer(self, singleShot=True, interval=300)
        self._dyn_timer.timeout.connect(self._fill_dynamic)
        self.sc.changed.connect(self._dyn_timer.start)
        # très longue liste d'événements : on suit la vue (après une pause de navigation)
        self._ev_timer = QTimer(self, singleShot=True, interval=400)
        self._ev_timer.timeout.connect(self._fill_events)
        self.ctx.viewChanged.connect(self._view_moved)
        ctx.tracksChanged.connect(self._fill)
        ctx.recordingOpened.connect(lambda _r: self._fill())

    # ------------------------------------------------------------------
    def _fill(self):
        self._busy = True
        self.track.clear()
        from ..scoring.eventlist import is_read_only
        from .icons import track_icon
        self.track.setIconSize(QSize(30, 14))
        for i, t in enumerate(self.sc.tracks):
            self.track.addItem(track_icon(self.sc.is_active(t), False),     # clavier seul (pas de cadenas)
                               f"{t.name}  ·  {tr({'Epoch': 'époques', 'Event': 'événements', 'Marker': 'marqueurs'}[t.kind])}", t)
            tip = tr("Piste active : scorée au clavier") if self.sc.is_active(t) else tr("Choisir = activer cette piste")
            if is_read_only(t):
                tip += "\n" + tr("Source en lecture seule : les modifications sont enregistrées dans un fichier TSV")
            self.track.setItemData(i, tip, Qt.ToolTipRole)
        if self.sc.active is not None and self.sc.active in self.sc.tracks:
            self.track.setCurrentIndex(self.sc.tracks.index(self.sc.active))
        self._busy = False
        t = self.sc.active
        if t is None:
            self.info.setText(tr("Aucune piste : « + » pour en créer une."))
            self.help.setToolTip("")
        elif isinstance(t, EpochTrack):
            self.info.setText(f"{tr('Époque')} {t.epoch:g} s · {t.rate:g} Hz")
            self.help.setToolTip(tr("Touche d'un état = scorer l'époque (cadre orange) puis avancer · Ctrl+Z annuler · Ctrl+S enregistrer"))
        elif isinstance(t, EventTrack):
            disp = dict(DISPLAY_CHOICES).get(self.sc.display_of(t), "Ombrage sur les signaux")
            src = os.path.basename(t.path) if t.path else "—"
            self.info.setText(f"{len(t.events)} {tr('événement(s)')} · {src} · {tr('affichage')} : {tr(disp).lower()}"
                              f" · <a href='#'>{tr('propriétés…')}</a>")
            self.info.setToolTip(tr("Événements : touche d'un état = début au curseur, même touche = fin · ou "
                                    "Maj+glisser sur les tracés · Échap = annuler · Maj+clic droit = supprimer"))
            self.help.setToolTip(tr("Clic droit sur un événement : modifier l'état / supprimer"))
        else:
            self.info.setText(tr("Marqueurs : touche d'un état = marqueur au curseur · ou Maj+clic sur les tracés "
                                 "· Maj+clic droit = supprimer"))
            self.help.setToolTip(tr("Clic droit sur un marqueur : modifier l'état / supprimer"))
        self.events.setVisible(not isinstance(t, EpochTrack) and t is not None)
        self.b_prop.setVisible(isinstance(t, EventTrack))
        if not isinstance(t, EventTrack):
            self.info.setToolTip("")
        self._fill_dynamic()

    def _fill_dynamic(self):
        t = self.sc.active
        self._busy = True
        self.states.setRowCount(0)
        if t is not None:
            pct = {}
            if isinstance(t, EpochTrack) and len(t.values):
                lo = int(t.values.min())
                counts = np.bincount((t.values - lo).astype(np.intp))   # bien plus rapide que np.unique
                pct = {c + lo: 100 * n / len(t.values) for c, n in enumerate(counts.tolist()) if n}
            elif isinstance(t, EventTrack) and t.events:
                co = t.arrays()[2]
                lo = int(co.min())
                pct = {c + lo: n for c, n in enumerate(np.bincount(co - lo).tolist()) if n}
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
                    if s.description or s.category:
                        tip = f"<b>{s.label}</b>" + (f" <i>({s.category})</i>" if s.category else "")
                        it.setToolTip((tip + (f"<br>{s.description}" if s.description else "")).replace("\n", "<br>"))
                    self.states.setItem(r, c, it)
                if s.code == self.sc.current_code and not isinstance(t, EpochTrack):
                    self.states.selectRow(r)
            self.states.setHorizontalHeaderLabels([tr("Code"), tr("Touche"), tr("État"),
                                                   "%" if isinstance(t, EpochTrack) else "n"])
        self._busy = False
        self._fill_events()

    def _view_moved(self, *_):
        t = self.sc.active
        n = len(t.events) if isinstance(t, EventTrack) else (len(t.markers) if isinstance(t, MarkerTrack) else 0)
        if n > self.MAX_ROWS:
            self._ev_timer.start()

    def _fill_events(self):
        t = self.sc.active
        st = self.ctx.rec.start if self.ctx.rec else None
        items = t.events if isinstance(t, EventTrack) else (t.markers if isinstance(t, MarkerTrack) else [])
        self.events.setToolTip("")
        if len(items) > self.MAX_ROWS:
            # des centaines de milliers d'événements : seulement ceux autour de la vue
            c = self.ctx
            w = c.t1 - c.t0
            items = t.in_window(c.t0 - 20 * w, c.t1 + 20 * w)[:self.MAX_ROWS]
            self.events.setToolTip(f"{len(items)} {tr('événement(s) autour de la vue affichée')}")
        self.events.setRowCount(len(items))
        for r, it in enumerate(items):
            start = it.start if isinstance(t, EventTrack) else it.time
            dur = fmt_duration(round(it.end - it.start, 3)) if isinstance(t, EventTrack) else ""
            lab = t.label(it.code)
            if getattr(it, "channel", ""):
                lab += f" · {it.channel}"
            vals = (fmt_clock(st, start), dur, lab, it.comment)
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
class MergeDialog(QDialog):
    """Pistes à fusionner avec `base` : celles de même type ; seules celles de même
    définition (états : codes et noms) se cochent, les autres disent pourquoi."""

    def __init__(self, base, tracks, can_merge, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        self.setWindowTitle(tr("Fusionner des pistes"))
        self.list = QListWidget()
        self.items = []
        for t in tracks:
            if t.kind != base.kind:
                continue
            why = "" if t is base else can_merge(base, t)
            it = QListWidgetItem(t.name if not why else f"{t.name}  —  {tr('incompatible')} : {why}")
            it.setFlags((Qt.ItemIsEnabled | Qt.ItemIsUserCheckable) if not why else Qt.NoItemFlags)
            it.setCheckState(Qt.Checked if t is base else Qt.Unchecked)
            it.setToolTip(why or tr("Même type et même définition"))
            self.list.addItem(it)
            self.items.append((it, t))
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("(automatique : A + B)"))
        form = QFormLayout()
        form.addRow(tr("Nom de la nouvelle piste"), self.name)
        hint = QLabel(tr("Une NOUVELLE piste reçoit le scorage des pistes cochées (les pistes d'origine ne changent "
                         "pas). Pistes d'états : une époque scorée remplit une époque non scorée ; si deux pistes "
                         "diffèrent, la première de la liste est gardée. Événements / marqueurs : réunion, doublons "
                         "gardés une fois. Il faut le même type et la même définition (codes et noms des états)."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Fusionner"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"{tr('Pistes de même type que')} « {base.name} »"))
        lay.addWidget(self.list, 1)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(560, 380)

    def chosen(self):
        return [t for it, t in self.items if it.checkState() == Qt.Checked]

    def _ok(self):
        if len(self.chosen()) < 2:
            QMessageBox.information(self, self.windowTitle(), tr("Cochez au moins deux pistes compatibles."))
            return
        self.accept()


class TrackManager(QDialog):
    """Toutes les pistes de scorage dans un tableau : choisir celle à rendre
    active, renommer (double-clic sur le nom), changer la durée d'époque,
    dupliquer, supprimer, créer."""

    COLS = ["", "Nom", "Type", "Époque / stockage", "Contenu", "États", "Fichier"]

    def __init__(self, scoring, parent=None):
        super().__init__(parent)
        self.sc = scoring
        self.setWindowTitle(tr("Gestionnaire des pistes d'événements"))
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
                (tr("Propriétés…"), lambda: self._do(self.sc.edit_event_track)),
                (tr("Décaler les temps…"), lambda: self._do(self.sc.shift_track)),
                (tr("Dupliquer"), self._duplicate), (tr("Fusionner…"), self._merge),
                (tr("Supprimer…"), lambda: self._do(self.sc.delete_track))]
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
        hint.setStyleSheet(css("color:#565f89;"))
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
                path = t.path
            elif isinstance(t, EventTrack):
                kind, ep, content, path = tr("Événements"), "—", f"{len(t.events)} {tr('événement(s)')}", t.path
            else:
                kind, ep, content, path = tr("Marqueurs"), "—", f"{len(t.markers)} {tr('marqueur(s)')}", t.path
            vals = ["●" if t is self.sc.active else "", t.name, kind, ep, content, str(len(t.states)),
                    os.path.basename(path)]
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

    def _merge(self):
        """Fusionner la piste choisie avec d'autres pistes de même type et même définition
        dans une NOUVELLE piste (les pistes d'origine ne changent pas)."""
        from ..scoring.merge import can_merge, merge_into
        t = self.current()
        if t is None:
            return
        d = MergeDialog(t, self.tracks(), can_merge, self)
        if not d.exec():
            return
        srcs = d.chosen()
        if len(srcs) < 2:
            return
        states = [State(s.code, s.label, s.key, s.color, s.description, s.category) for s in t.states]
        name = d.name.text().strip() or " + ".join(s.name for s in srcs)
        if isinstance(t, EpochTrack):
            c = self.sc.new_track("Epoch", name, states, t.epoch, t.rate)
        else:
            c = self.sc.new_track(t.kind, name, states)
        st = merge_into(c, srcs)
        c.dirty = True
        self.sc.ctx.rec._tracks_meta_changed = True
        self.sc.changed.emit()
        self.sc.ctx.tracksChanged.emit()
        unit = {"Epoch": tr("époque(s)"), "Event": tr("événement(s)"), "Marker": tr("marqueur(s)")}[t.kind]
        msg = f"« {name} » : {st['items']} {unit}"
        if st["conflicts"]:
            msg += "\n" + f"{st['conflicts']} {tr('époque(s) scorée(s) différemment : la 1re piste de la liste est gardée')}"
        if st["duplicates"]:
            msg += "\n" + f"{st['duplicates']} {tr('doublon(s) gardé(s) une fois')}"
        QMessageBox.information(self, tr("Fusionner des pistes"), msg + "\n\n" + tr("Ctrl+S pour enregistrer."))
        self.fill(select=c)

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
        c.link = t.link
        self.sc.changed.emit()
        self.fill(select=c)
