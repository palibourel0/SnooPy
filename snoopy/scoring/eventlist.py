"""Index de tous les événements / marqueurs de plusieurs pistes, pour la fenêtre
« Liste des événements » : filtrer (piste, état) et trier (n'importe quelle colonne)
en numpy, sans parcourir les objets Python à chaque tri (≈ 45 000 artefacts).

Les lignes gardent une référence vers l'objet (Event / Marker) : l'affichage lit
l'objet lui-même, et les modifications le retrouvent par identité."""
from __future__ import annotations

import os

import numpy as np

from .tracks import EventTrack, MarkerTrack

COLS = ("track", "clock", "end", "start", "duration", "state", "channel", "comment")


def is_read_only(track) -> bool:
    """Source en lecture seule : .mat SlipAnalysis (jamais réécrit : une piste modifiée est
    enregistrée dans un TSV à côté) ou fichier protégé en écriture."""
    path = getattr(track, "path", "") or ""
    if path.lower().endswith(".mat"):
        return True
    return bool(path) and os.path.isfile(path) and not os.access(path, os.W_OK)


def signature(tracks) -> tuple:
    """Change dès qu'un événement est ajouté / supprimé / modifié ou qu'un état est renommé
    (coût : nombre de pistes, pas d'événements)."""
    out = []
    for t in tracks:
        if isinstance(t, EventTrack):
            out.append((id(t), t.name, id(t.events), len(t.events), t._ver,
                        tuple((s.code, s.label, s.color) for s in t.states)))
        elif isinstance(t, MarkerTrack):
            out.append((id(t), t.name, id(t.markers), len(t.markers),
                        tuple((s.code, s.label, s.color) for s in t.states)))
    return tuple(out)


class EventIndex:
    def __init__(self, tracks):
        self.tracks = [t for t in tracks if isinstance(t, (EventTrack, MarkerTrack))]
        objs, ti, st, en, co = [], [], [], [], []
        for k, t in enumerate(self.tracks):
            if isinstance(t, EventTrack):
                items = t.events
                a = t.arrays()
                s, e, c = a[0], a[1], a[2]
            else:
                items = t.markers
                s = np.fromiter((m.time for m in items), float, len(items))
                e = s
                c = np.fromiter((m.code for m in items), np.int64, len(items))
            objs.extend(items)
            ti.append(np.full(len(items), k, np.int32))
            st.append(s)
            en.append(e)
            co.append(c)
        self.objs = objs
        cat = (lambda xs, dt: np.concatenate(xs).astype(dt, copy=False) if xs else np.empty(0, dt))
        self.ti = cat(ti, np.int32)
        self.start = cat(st, float)
        self.end = cat(en, float)
        self.code = cat(co, np.int64)
        self._labels = None
        self._ranks = {}

    def __len__(self):
        return len(self.objs)

    def track(self, i):
        return self.tracks[int(self.ti[i])]

    def labels(self) -> np.ndarray:
        """Libellé d'état de chaque ligne (une table code -> libellé par piste)."""
        if self._labels is None:
            out = np.empty(len(self.objs), dtype=object)
            for k, t in enumerate(self.tracks):
                m = self.ti == k
                if not m.any():
                    continue
                codes = self.code[m]
                uniq, inv = np.unique(codes, return_inverse=True)
                out[m] = np.array([t.label(int(c)) for c in uniq], dtype=object)[inv]
            self._labels = out
        return self._labels

    def label_set(self, tracks=None) -> list:
        """Libellés d'états présents (pour le filtre), triés."""
        rows = self.select(tracks=tracks)
        return sorted({str(x) for x in self.labels()[rows]}, key=str.lower)

    def select(self, tracks=None, labels=None) -> np.ndarray:
        """Indices des lignes des pistes `tracks` (None = toutes) dont l'état a un libellé de `labels`."""
        m = np.ones(len(self.objs), bool)
        if tracks is not None:
            keep = [k for k, t in enumerate(self.tracks) if any(t is x for x in tracks)]
            m &= np.isin(self.ti, keep)
        if labels is not None:
            m &= np.isin(self.labels(), list(labels))
        return np.flatnonzero(m)

    def _rank(self, col) -> np.ndarray:
        """Clé entière de tri d'une colonne texte (rang alphabétique, sans tenir compte de la casse)."""
        r = self._ranks.get(col)
        if r is None:
            if col == "state":
                vals = [str(x).lower() for x in self.labels()]
            elif col == "track":
                names = [t.name.lower() for t in self.tracks]
                order = np.argsort(np.array(names, dtype=str), kind="stable")
                pos = np.empty(len(order), np.int64)
                pos[order] = np.arange(len(order))
                r = self._ranks[col] = pos[self.ti] if len(self.ti) else np.empty(0, np.int64)
                return r
            else:
                vals = [(getattr(o, col, "") or "").lower() for o in self.objs]
            if vals:
                _u, r = np.unique(np.array(vals, dtype=str), return_inverse=True)
                r = r.astype(np.int64).ravel()
            else:
                r = np.empty(0, np.int64)
            self._ranks[col] = r
        return r

    def order(self, rows, col="clock", descending=False) -> np.ndarray:
        """Lignes `rows` triées par la colonne `col` (puis par début, croissant)."""
        rows = np.asarray(rows, dtype=np.int64)
        if not len(rows):
            return rows
        if col in ("clock", "start"):
            key = self.start[rows]
        elif col == "end":
            key = self.end[rows]
        elif col == "duration":
            key = self.end[rows] - self.start[rows]
        else:
            key = self._rank(col)[rows].astype(float)
        if descending:
            key = -key
        return rows[np.lexsort((self.start[rows], key))]

    def find(self, obj) -> int:
        """Indice de ligne de l'objet (identité), ou -1."""
        return next((i for i, o in enumerate(self.objs) if o is obj), -1)
