"""Synchronisation vidéo ↔ signaux par paires de repères.

Une paire relie une image d'une vidéo à l'instant correspondant dans les signaux
(un groupe d'acquisition). Clic droit dans l'image : « Synchro : marquer cette image » ;
clic droit sur une voie : « Synchro : marquer ici ». L'ordre n'a pas d'importance.

Chaque moitié est repérée dans SON fichier (vidéo : temps local au fichier ; signaux :
n° d'échantillon dans le .bin) : un repère reste attaché à l'image / à l'échantillon
quand on recale. Les paires sont mémorisées dans le .pysleep.

La fenêtre « Synchronisation » (Signals ▸ Synchronisation…) choisit qui bouge :
  * chaque fichier vidéo repéré (1 paire : décalage ; ≥ 2 paires, sans fichier
    timer : décalage + correction de dérive = cadence effective) ;
  * toute la caméra (décalage commun) ;
  * les signaux (tous les groupes d'acquisition du logger, décalage commun).
"""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox,
                               QHeaderView, QLabel, QPushButton, QRadioButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QHBoxLayout)

from .i18n import tr
from .theme import css

SYNC_COLOR = "#bb9af7"


# ---------------------------------------------------------------------------
# Repères
# ---------------------------------------------------------------------------
class SyncPairs(QObject):
    changed = Signal()
    dialogRequested = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.pairs: list[dict] = []          # {"video": {...} | None, "signal": {...} | None}
        self.visible = False                 # repères dessinés : en cours de marquage / fenêtre ouverte

    def set_visible(self, on):
        if bool(on) != self.visible:
            self.visible = bool(on)
            self.changed.emit()

    # --- repères
    def _target(self, half):
        """Paire à compléter (dont la moitié `half` manque), sinon une nouvelle."""
        if self.pairs and self.pairs[-1].get(half) is None:
            return self.pairs[-1]
        p = {"video": None, "signal": None}
        self.pairs.append(p)
        return p

    def add_video(self, cam, f, v):
        p = self._target("video")
        p["video"] = {"cam": cam.name, "file": os.path.basename(f.path), "v": float(v)}
        self._done(p)

    def add_signal(self, group, seg, i):
        p = self._target("signal")
        p["signal"] = {"group": group.name, "file": os.path.basename(seg.path), "i": int(i)}
        self._done(p)

    def _done(self, p):
        self.visible = True                  # on marque : les repères se montrent
        n = self.pairs.index(p) + 1
        if p["video"] and p["signal"]:
            tv, ts = self.video_time(p), self.signal_time(p)
            if tv is not None and ts is not None:
                d = ts - tv
                self.ctx.status.emit(f"{tr('Paire')} {n} : {p['video']['cam']} "
                                     f"{tr('en retard de') if d > 0 else tr('en avance de')} {abs(d):.3f} s "
                                     f"— {tr('Signals > Synchronisation… pour recaler')}")
        else:
            other = tr("l'instant correspondant sur une voie (clic droit > Synchro : marquer ici)") if p["video"] \
                else tr("l'image correspondante dans la vidéo (clic droit sur l'image > Synchro : marquer cette image)")
            self.ctx.status.emit(f"{tr('Paire')} {n} : {tr('marquez maintenant')} {other}")
        self.changed.emit()

    def remove(self, k):
        if 0 <= k < len(self.pairs):
            self.pairs.pop(k)
            self.changed.emit()

    def clear(self):
        self.pairs = []
        self.changed.emit()

    def load(self, data):
        self.pairs = [p for p in (data or []) if isinstance(p, dict)]
        self.changed.emit()

    def to_json(self):
        return [p for p in self.pairs if p.get("video") or p.get("signal")]

    # --- résolution (positions actuelles, recalages compris)
    def video_file(self, p):
        h, rec = p.get("video"), self.ctx.rec
        if not h or rec is None:
            return None, None
        for cam in rec.videos:
            if cam.name == h["cam"]:
                for f in cam.files:
                    if os.path.basename(f.path) == h["file"]:
                        return cam, f
        return None, None

    def video_time(self, p):
        cam, f = self.video_file(p)
        return None if f is None else f.start + p["video"]["v"] * (f.scale or 1.0)

    def signal_time(self, p):
        h, rec = p.get("signal"), self.ctx.rec
        if not h or rec is None:
            return None
        for g in rec.groups:
            if g.name == h["group"]:
                for s in g.segments:
                    if os.path.basename(s.path) == h["file"]:
                        return (s.start_sample + h["i"]) / g.fs
        return None


def video_point(panel, gi):
    """(caméra, fichier, temps local) de l'image affichée par le panneau vidéo."""
    d = panel.decoders[gi]
    t = panel.video_time()
    f = d._file_at(t)
    if f is None:
        return None
    local = (t - f.start) / (f.scale or 1.0)
    if f.timestamps:                          # fichier timer : heure exacte de l'image affichée
        from ..io.videotimers import frame_at, read_timers
        times = read_timers(f.timestamps)
        if times is not None and len(times):
            local = float(times[frame_at(times, local)])
    return d.group, f, local


def signal_point(ctx, lane, t):
    """(groupe d'acquisition, fichier, n° d'échantillon) à l'instant t sur la voie."""
    from .dialogs import acq_group
    if lane is None:
        return None
    g = acq_group(ctx, lane)
    s = int(round(t * g.fs))
    for seg in g.segments:
        if seg.start_sample <= s < seg.start_sample + seg.n_samples:
            return g, seg, s - seg.start_sample
    return None


# ---------------------------------------------------------------------------
# Calcul
# ---------------------------------------------------------------------------
def compute(sync, mode: str, drift: bool):
    """Plan de recalage : (actions, lignes du tableau [(n, Δ, résidu)], texte, erreur)."""
    rec = sync.ctx.rec
    rows, actions, lines = [], [], []
    pts = []
    for n, p in enumerate(sync.pairs, 1):
        tv, ts = sync.video_time(p), sync.signal_time(p)
        cam, f = sync.video_file(p)
        if tv is None or ts is None:
            continue
        pts.append((n, p, cam, f, tv, ts))
    if not pts:
        return [], [], "", tr("Aucune paire complète (une image + un instant sur une voie).")
    res = {}
    if mode == "file":
        by = {}
        for it in pts:
            by.setdefault(id(it[3]), []).append(it)
        for items in by.values():
            cam, f = items[0][2], items[0][3]
            v = np.array([it[1]["video"]["v"] for it in items])
            ts = np.array([it[5] for it in items])
            sc = f.scale or 1.0
            stretch = drift and len(items) >= 2 and not f.timestamps and np.ptp(v) > 1.0
            if stretch:
                sc, start = np.polyfit(v, ts, 1)
            else:
                start = float(np.mean(ts - v * sc))
            orig = f.start - cam.shift - f.shift
            actions.append(("file", cam, f, float(start - orig - cam.shift), float(sc)))
            for it, r in zip(items, ts - (start + v * sc)):
                res[it[0]] = float(r)
            name = os.path.basename(f.path)
            txt = f"{name} : {tr('décalage')} {start - f.start:+.3f} s"
            if stretch:
                txt += f", {tr('cadence')} ×{sc:.6f} ({(sc - (f.scale or 1.0)) * 3600:+.2f} s/h)"
            elif drift and len(items) >= 2 and f.timestamps:
                txt += f"  ({tr('fichier timer : décalage seul')})"
            lines.append(txt)
    elif mode == "camera":
        by = {}
        for it in pts:
            by.setdefault(id(it[2]), []).append(it)
        for items in by.values():
            cam = items[0][2]
            d = np.array([it[5] - it[4] for it in items])
            m = float(np.mean(d))
            actions.append(("camera", cam, None, float(cam.shift + m), 1.0))
            for it, r in zip(items, d - m):
                res[it[0]] = float(r)
            lines.append(f"{cam.name} : {tr('décalage')} {m:+.3f} s")
    else:                                          # logger : les signaux vont sur la vidéo
        d = np.array([it[4] - it[5] for it in pts])
        m = float(np.mean(d))
        actions.append(("logger", None, None, m, 1.0))
        for it, r in zip(pts, d - m):
            res[it[0]] = float(r)
        lines.append(f"{tr('Signaux (tous les groupes d acquisition)')} : {tr('décalage')} {m:+.3f} s")
    for n, p, cam, f, tv, ts in pts:
        rows.append((n, ts - tv, res.get(n)))
    return actions, rows, "\n".join(lines), ""


def _short(name, n=26):
    return name if len(name) <= n else name[:n // 2 - 1] + "…" + name[-(n // 2):]


class SyncDialog(QDialog):
    def __init__(self, ctx, apply_fn, parent=None):
        super().__init__(parent)
        self.ctx, self.sync, self.apply_fn = ctx, ctx.sync, apply_fn
        self.setWindowTitle(tr("Synchronisation"))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([tr("Paire"), tr("Vidéo (image)"), tr("Signaux"),
                                              tr("Écart (s)"), tr("Après (s)"), ""])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)            # noms de fichiers : abrégés, complets en bulle
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self._goto)

        self.modes = QButtonGroup(self)
        box = QVBoxLayout()
        box.addWidget(QLabel(f"<b>{tr('Que faut-il déplacer ?')}</b>"))
        for k, lbl in (("file", "La vidéo : chaque fichier repéré"),
                       ("camera", "La vidéo : toute la caméra (un décalage commun)"),
                       ("logger", "Les signaux : tous les groupes d'acquisition (un décalage commun)")):
            rb = QRadioButton(tr(lbl))
            rb.setProperty("mode", k)
            self.modes.addButton(rb)
            box.addWidget(rb)
            if k == "file":
                rb.setChecked(True)
        self.drift = QCheckBox(tr("Corriger aussi la dérive (cadence de la vidéo) — 2 paires ou plus par fichier, "
                                  "loin l'une de l'autre"))
        self.drift.setChecked(True)
        self.drift.setToolTip(tr("Impossible pour un fichier timer : la cadence est fixée par le timer "
                                 "(décalage seul)."))
        box.addWidget(self.drift)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setStyleSheet(css("color:#e0af68;"))
        hint = QLabel(tr("Marquer : clic droit dans l'image vidéo > « Synchro : marquer cette image », puis clic "
                         "droit sur une voie au même instant > « Synchro : marquer ici ». Double-clic sur une "
                         "paire : y aller."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        b_del, b_clear = QPushButton(tr("Supprimer la paire")), QPushButton(tr("Tout effacer"))
        b_del.clicked.connect(self._delete)
        b_clear.clicked.connect(self.sync.clear)
        tools = QHBoxLayout()
        tools.addWidget(b_del)
        tools.addWidget(b_clear)
        tools.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Close)
        self.b_apply = bb.button(QDialogButtonBox.Apply)
        self.b_apply.setText(tr("Recaler"))
        self.b_apply.clicked.connect(self._apply)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addLayout(tools)
        lay.addLayout(box)
        lay.addWidget(self.preview)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(820, 480)
        self.modes.buttonToggled.connect(lambda *_: self._refresh())
        self.drift.toggled.connect(lambda *_: self._refresh())
        self.sync.changed.connect(self._refresh)
        self._refresh()

    def showEvent(self, ev):
        super().showEvent(ev)
        self.sync.set_visible(True)

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.sync.set_visible(False)         # fenêtre fermée : repères masqués (gardés dans le .pysleep)

    def mode(self):
        b = self.modes.checkedButton()
        return b.property("mode") if b else "file"

    def _refresh(self):
        # dérive : seulement en « chaque fichier », et pas si tous les fichiers repérés ont un timer
        files = [f for f in (self.sync.video_file(p)[1] for p in self.sync.pairs) if f is not None]
        timer_only = bool(files) and all(f.timestamps for f in files)
        self.drift.setEnabled(self.mode() == "file" and not timer_only)
        self.drift.setText(tr("Corriger aussi la dérive (cadence de la vidéo) — 2 paires ou plus par fichier, "
                              "loin l'une de l'autre")
                           + (f"  — {tr('impossible : fichier timer (décalage seul)')}" if timer_only else ""))
        actions, rows, txt, err = compute(self.sync, self.mode(), self.drift.isChecked())
        self._actions = actions
        res = {n: (d, r) for n, d, r in rows}
        self.table.setRowCount(len(self.sync.pairs))
        for k, p in enumerate(self.sync.pairs):
            vh, sh = p.get("video"), p.get("signal")
            vfull = f"{vh['cam']} · {vh['file']} · {vh['v']:.3f} s" if vh else "—"
            sfull = f"{sh['group']} · {sh['file']} · {tr('éch.')} {sh['i']}" if sh else "—"
            vtxt = f"{vh['cam']} · {_short(vh['file'])} · {vh['v']:.3f} s" if vh else "—"
            stxt = f"{sh['group']} · {_short(sh['file'])} · {tr('éch.')} {sh['i']}" if sh else "—"
            d, r = res.get(k + 1, (None, None))
            vals = (str(k + 1), vtxt, stxt, "" if d is None else f"{d:+.3f}", "" if r is None else f"{r:+.3f}",
                    "" if vh and sh else tr("incomplète"))
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (1, 2):
                    it.setToolTip(vfull if c == 1 else sfull)
                self.table.setItem(k, c, it)
        self.preview.setText(err or txt)
        self.b_apply.setEnabled(bool(actions))

    def _delete(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.sync.remove(r)

    def _goto(self, r, _c):
        p = self.sync.pairs[r]
        t = self.sync.signal_time(p)
        if t is None:
            t = self.sync.video_time(p)
        if t is not None:
            w = self.ctx.t1 - self.ctx.t0
            self.ctx.set_view(t - w / 2, t + w / 2)
            self.ctx.set_cursor(t)

    def _apply(self):
        if self._actions:
            self.apply_fn(self._actions)
            self._refresh()
