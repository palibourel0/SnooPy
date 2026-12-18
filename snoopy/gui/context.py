"""Bus central de l'application.

Toutes les briques (vue des signaux, hypnogramme, vidéo, filtres, scorage...)
partagent un seul AppContext et communiquent uniquement par ses signaux :
aucune brique ne connaît les autres. Ajouter une brique = s'abonner ici.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ..core.pyramid import Pyramid


class _PyramidJob(QRunnable):
    def __init__(self, ctx, pyr: Pyramid, cancel: threading.Event):
        super().__init__()
        self.ctx, self.pyr, self.cancel = ctx, pyr, cancel

    def run(self):
        name = self.pyr.group.name
        try:
            ok = self.pyr.build(progress=lambda f: self.ctx.pyramidProgress.emit(name, f), cancel=self.cancel)
        except Exception as e:      # noqa: BLE001
            print(f"[pyramide] {name} : {e}")
            ok = False
        if ok:
            self.ctx.pyramidReady.emit(name)


class AppContext(QObject):
    recordingOpened = Signal(object)        # Recording
    recordingClosed = Signal()
    viewChanged = Signal(float, float)      # t0, t1 (s) — la fenêtre visible
    cursorMoved = Signal(float)             # t (s) — curseur / position lecture vidéo
    channelsChanged = Signal()              # bandes : visibilité / ordre / échelles / contenu
    selectionChanged = Signal()             # bandes sélectionnées (Ctrl+clic)
    rangeDialogRequested = Signal(object)   # list[Lane] : ouvrir le dialogue de plage
    settingsChanged = Signal()
    panelRequested = Signal(str)            # afficher un panneau (nom d'objet du dock)
    tracksChanged = Signal()                # pistes de scorage modifiées
    pyramidProgress = Signal(str, float)
    pyramidReady = Signal(str)
    status = Signal(str)
    problemsChanged = Signal()              # voies marquées ⚠ (traitement impossible) : liste changée

    def __init__(self):
        super().__init__()
        self.rec = None
        self.pyramids: dict[int, Pyramid] = {}
        self.t0, self.t1 = 0.0, 30.0
        self.cursor = 0.0
        self.playing = False                 # lecture en cours (le scorage au clavier n'avance pas la vue)
        self.trace_hidden_tracks: set[str] = set()   # pistes de scorage masquées sur les signaux (panneau Voies)
        self.lanes = []                    # list[Lane], ordre d'affichage
        self.selected: list = []           # bandes sélectionnées (ordre de clic)
        self.groups: list = []             # groupes d'affichage (DisplayGroup)
        self.factory = None                # DerivedFactory
        self._cancel = threading.Event()
        self.pool = QThreadPool.globalInstance()
        from .scoring import Scoring
        self.scoring = Scoring(self)
        # retrait de moyenne / médiane de groupe : voies de référence = groupe d'affichage de la voie,
        # tenues à jour AVANT les autres abonnés (connecté en premier : l'affichage voit la bonne spec)
        self.channelsChanged.connect(self._sync_group_refs)
        from .sync import SyncMarkers
        self.sync = SyncMarkers(self)            # repères de synchronisation (groupes, vidéos, GPS)
        self.plugin_state: dict = {}             # réglages des plugins pour l'enregistrement ouvert (.pysleep)

    def _sync_group_refs(self):
        if self.factory is not None and self.lanes:
            from .groups import sync_group_refs
            sync_group_refs(self)

    # ------------------------------------------------------------------
    def open(self, rec, lanes=None, factory=None):
        from ..core.derived import DerivedFactory
        self.close()
        self.rec = rec
        self.factory = factory or DerivedFactory(rec)
        self._cancel = threading.Event()
        self.pyramids = {}
        self.selected = []
        if lanes is not None:
            self.lanes = lanes
        # les plus petits groupes d'abord : l'aperçu global devient vite disponible
        for g in sorted(rec.groups, key=lambda g: g.n_samples * g.n_chan):
            self._ensure_pyramid(g)
        for lane in self.lanes:
            for t in lane.traces:
                self._ensure_pyramid(t.channel.group)
        self.recordingOpened.emit(rec)

    def _ensure_pyramid(self, g):
        p = self.pyramids.get(id(g))
        if p is None:
            p = Pyramid(g)
            self.pyramids[id(g)] = p
            if not p.ready:
                self.pool.start(_PyramidJob(self, p, self._cancel))
        return p

    # ------------------------------------------------------------------ bandes
    def visible_lanes(self):
        return [l for l in self.lanes if l.visible]

    def set_selected(self, lanes):
        self.selected = list(lanes)
        self.selectionChanged.emit()

    def toggle_selected(self, lane):
        if lane in self.selected:
            self.selected.remove(lane)
        else:
            self.selected.append(lane)
        self.selectionChanged.emit()

    def move_lane(self, lane, before):
        """Déplace `lane` juste avant `before` (None = à la fin)."""
        if lane is before:
            return
        self.lanes.remove(lane)
        i = self.lanes.index(before) if before is not None else len(self.lanes)
        self.lanes.insert(i, lane)
        self.channelsChanged.emit()

    def insert_lane(self, lane, after=None):
        i = self.lanes.index(after) + 1 if after in self.lanes else len(self.lanes)
        self.lanes.insert(i, lane)
        for t in lane.traces:
            self._ensure_pyramid(t.channel.group)
        self.channelsChanged.emit()

    def remove_lanes(self, lanes):
        for l in lanes:
            if l in self.lanes:
                self.lanes.remove(l)
        self.selected = [l for l in self.selected if l in self.lanes]
        self.channelsChanged.emit()
        self.selectionChanged.emit()

    def close(self):
        if self.rec is not None:
            self._cancel.set()
            self.rec = None
            self.recordingClosed.emit()

    def pyramid_for(self, channel):
        return self._ensure_pyramid(channel.group)

    # ------------------------------------------------------------------
    def set_view(self, t0: float, t1: float):
        if self.rec is None:
            return
        w = t1 - t0
        dur = self.rec.duration
        if w >= dur:
            t0, t1 = 0.0, dur
        else:
            t0 = min(max(0.0, t0), dur - w)
            t1 = t0 + w
        if (t0, t1) != (self.t0, self.t1):
            o0, o1 = self.t0, self.t1
            self.t0, self.t1 = t0, t1
            self.viewChanged.emit(t0, t1)
            c = self.cursor
            # curseur (vidéo) qui sortirait de la fenêtre : il la suit, à la même position relative
            if not (t0 <= c < t1) and o1 > o0 and o0 <= c < o1:
                self.set_cursor(t0 + (c - o0) / (o1 - o0) * (t1 - t0))

    def set_cursor(self, t: float):
        self.cursor = t
        self.cursorMoved.emit(t)
