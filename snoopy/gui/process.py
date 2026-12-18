"""Traitements appliqués aux bandes (filtres, lissage, Hilbert, angles...),
modes d'affichage (ligne, carte d'intensité, temps-fréquence), bandes de
fréquence. Fournit les sous-menus utilisés par le clic droit ET la barre de
menus du haut (toujours sur les bandes sélectionnées)."""
from __future__ import annotations

import json

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QHBoxLayout, QMenu, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..core.derived import PROCESS, base_spec, spec_label, unwrap_last, wrap
from ..core.spectral import DEFAULT_BANDS
from .display import Lane, Trace
from .i18n import tr

# réglages TF d'une voie = réglages du moteur spectral commun + affichage
from ..core.spectral import FULL_TF_DEFAULT as _SPEC  # noqa: E402
TF_DEFAULT = dict(_SPEC, win=2.0, step=0.0, db=True, cmap="inferno", clim=None)   # step 0 = automatique
CMAPS = ["inferno", "viridis", "magma", "plasma", "turbo", "cividis", "CET-L4", "CET-D1", "CET-R4"]


# ---------------------------------------------------------------------------
# bandes de fréquence (réglage global)
def get_bands():
    raw = QSettings("SnooPy", "SnooPy").value("bands", "")
    try:
        b = json.loads(raw) if raw else None
        if b:
            return [(str(n), float(a), float(c)) for n, a, c in b]
    except (ValueError, TypeError):
        pass
    return list(DEFAULT_BANDS)


def set_bands(bands):
    QSettings("SnooPy", "SnooPy").setValue("bands", json.dumps([list(b) for b in bands]))


class BandsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Bandes de fréquence"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("Nom"), "f min (Hz)", "f max (Hz)"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        for b in get_bands():
            self._add(*b)
        add, rem, rst = QPushButton("+"), QPushButton("−"), QPushButton(tr("Par défaut"))
        add.clicked.connect(lambda: self._add("custom", 1.0, 2.0))
        rem.clicked.connect(lambda: [self.table.removeRow(r.row()) for r in
                                     sorted(self.table.selectionModel().selectedRows(), key=lambda r: -r.row())])
        rst.clicked.connect(self._reset)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        h = QHBoxLayout()
        for w in (add, rem, rst):
            h.addWidget(w)
        h.addStretch()
        h.addWidget(bb)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addLayout(h)
        self.resize(380, 320)

    def _add(self, name, a, b):
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, v in enumerate((name, f"{a:g}", f"{b:g}")):
            self.table.setItem(r, c, QTableWidgetItem(v))

    def _reset(self):
        self.table.setRowCount(0)
        for b in DEFAULT_BANDS:
            self._add(*b)

    def _ok(self):
        out = []
        for r in range(self.table.rowCount()):
            try:
                out.append((self.table.item(r, 0).text(), float(self.table.item(r, 1).text()),
                            float(self.table.item(r, 2).text())))
            except (AttributeError, ValueError):
                continue
        set_bands(sorted(out, key=lambda b: b[1]))
        self.accept()


# ---------------------------------------------------------------------------
class ParamDialog(QDialog):
    """Petit formulaire générique : fields = [(clé, libellé, valeur, min, max, décimales)]."""

    def __init__(self, title, fields, parent=None, choices=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        form = QFormLayout()
        self.w = {}
        for key, label, val, lo, hi, dec in fields:
            if dec is None:
                sp = QSpinBox()
                sp.setRange(int(lo), int(hi))
                sp.setValue(int(val))
            else:
                sp = QDoubleSpinBox()
                sp.setRange(lo, hi)
                sp.setDecimals(dec)
                sp.setValue(val)
            form.addRow(label, sp)
            self.w[key] = sp
        for key, label, opts, cur in (choices or []):
            cb = QComboBox()
            for o in opts:
                cb.addItem(o[1], o[0])
            cb.setCurrentIndex([o[0] for o in opts].index(cur))
            form.addRow(label, cb)
            self.w[key] = cb
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def values(self):
        return {k: (w.currentData() if isinstance(w, QComboBox) else w.value()) for k, w in self.w.items()}


def ask(parent, title, fields, choices=None):
    d = ParamDialog(title, fields, parent, choices)
    return d.values() if d.exec() else None


# ---------------------------------------------------------------------------
# application des traitements
# traitements qui gardent la nature du signal (même unité, même ordre de grandeur) :
# la plage choisie par l'utilisateur est conservée
SHAPE_OPS = {"filter", "movavg", "movmedian", "dcremove", "despike", "grpmean", "grpmedian"}


def _removes_dc(spec) -> bool:
    """Le traitement retire la composante continue (passe-haut, passe-bande, retrait DC)."""
    from ..core.derived import process_chain
    for c in process_chain(spec):
        if c["op"] == "dcremove" or (c["op"] == "filter" and (c.get("p") or {}).get("type") in ("hp", "bp")):
            return True
    return False


def keeps_scale(old_spec, new_spec) -> bool:
    from ..core.derived import process_chain
    ops = {c["op"] for c in process_chain(old_spec) + process_chain(new_spec)}
    return ops <= SHAPE_OPS


def _retarget(ctx, lane, fn, keep_scale=False):
    """Remplace la spec de chaque trace par fn(spec). Échelle recalculée, sauf keep_scale et
    traitements de même nature (filtre, retrait de pics...) : la plage de la voie est gardée
    (recentrée sur 0 si le traitement retire la composante continue)."""
    old = lane.traces[0].spec if lane.traces else None
    for t in lane.traces:
        spec = fn(t.spec)
        ch = ctx.factory.channel(spec)
        if ch is None:
            continue
        t.spec, t.channel = spec, ch
        ctx._ensure_pyramid(ch.group)
    if len(lane.traces) == 1 and not lane.traces[0].user_color:
        from .display import spec_color
        lane.traces[0].color = spec_color(lane.traces[0].spec, ctx.factory, ctx.rec)   # groupe d'origine
    if len(lane.traces) == 1 and not lane.user_named:
        lane.name = spec_label(base_spec(lane.traces[0].spec))      # nom court : les filtres sont signalés par « ƒ »
    if keep_scale and old is not None and lane.amp > 0 and keeps_scale(old, lane.traces[0].spec):
        if _removes_dc(lane.traces[0].spec):
            lane.base = 0.0                 # même amplitude, centrée (plus de composante continue)
        return
    lane.amp, lane.gain = 0.0, 1.0          # nouvelle échelle auto


def apply_process(ctx, lanes, op, **p):
    for l in lanes:
        _retarget(ctx, l, lambda s: wrap(s, op, **p))
    ctx.channelsChanged.emit()


def remove_last(ctx, lanes):
    for l in lanes:
        _retarget(ctx, l, unwrap_last)
    ctx.channelsChanged.emit()


def clear_processing(ctx, lanes):
    for l in lanes:
        _retarget(ctx, l, base_spec)
    ctx.channelsChanged.emit()


def new_lane_from(ctx, spec, after, name=None, mode="line", height=1.0, color=None):
    ch = ctx.factory.channel(spec)
    if color is None:
        from .display import spec_color
        color = spec_color(spec, ctx.factory, ctx.rec)        # couleur du groupe d'acquisition d'origine
    if ch is None:
        ctx.status.emit(tr("Combinaison impossible (voie introuvable)"))
        return None
    lane = Lane([Trace(ch, spec, color)], name or spec_label(spec), user=True)
    lane.mode, lane.height = mode, height
    ctx.insert_lane(lane, after=after)
    return lane


def band_amplitude(ctx, lanes, band, as_map=False, parent=None, dialog=False, power=False):
    """Nouvelle voie « amplitude dans une bande » (filtre passe-bande + Hilbert).
    dialog=True : ouvre ensuite les réglages en direct (Annuler supprime la voie)."""
    from .livedlg import BandLaneDialog, band_spec, run_dialog
    name, f1, f2 = band
    new = []
    for l in lanes:
        lane = new_lane_from(ctx, band_spec(l.traces[0].spec, f1, f2, power=power), l,
                             f"{l.name} {name or f'{f1:g}–{f2:g} Hz'}",
                             mode="map" if as_map else "line")
        if lane is not None:
            new.append(lane)
    ctx.channelsChanged.emit()
    if dialog and new:
        run_dialog(BandLaneDialog(ctx, new, parent, created=True))
    return new


def edit_band(ctx, lanes, parent=None):
    from .livedlg import BandLaneDialog, is_band_lane, run_dialog
    lanes = [l for l in lanes if is_band_lane(l)]
    if lanes:
        run_dialog(BandLaneDialog(ctx, lanes, parent))


VEDBA_WIN = 2.0       # s : moyenne glissante = composante statique (gravité, posture)


def vedba_spec(xyz, win=VEDBA_WIN):
    """VeDBA (vectorial dynamic body acceleration) : √Σ(Aᵢ − moyenne glissante de Aᵢ sur win s)²,
    soit la norme des 3 axes sans leur composante statique (traitements existants : dcremove + norm)."""
    return {"op": "norm", "args": [{"op": "dcremove", "args": [a], "p": {"win": float(win)}} for a in xyz]}


def accel_lanes(ctx, lanes, ops=("pitch", "roll", "vedba")):
    """Nouvelles voies depuis les 3 axes X, Y, Z (dans cet ordre) d'un accéléromètre :
    « pitch » élévation, « roll » inclinaison latérale (bank), en degrés, calculées sur les
    signaux BRUTS (aucun filtre : gravité + accélération dynamique) ; « vedba » (voir vedba_spec)."""
    xyz = [l.traces[0].spec for l in lanes[:3]]
    after = max(lanes[:3], key=ctx.lanes.index)
    names = {"pitch": tr("Élévation (pitch)"), "roll": tr("Inclinaison latérale (roll / bank)"),
             "vedba": f"VeDBA ({VEDBA_WIN:g} s)"}
    for op in ops:
        spec = vedba_spec(xyz) if op == "vedba" else {"op": op, "args": xyz}
        after = new_lane_from(ctx, spec, after, names[op]) or after


def set_mode(ctx, lanes, mode):
    for l in lanes:
        was = l.mode
        l.mode = mode
        if mode == "map" and l.height < 1:
            l.height = 1.0
        if mode == "stackpct":
            l.set_range(0.0, 100.0)
        elif was == "stackpct" or mode == "stack":
            l.amp = 0.0                                 # échelle à recalculer (valeurs)
    ctx.channelsChanged.emit()


def set_amp_unit(ctx, lanes, k):
    """Unité d'affichage des voies en V (None = réglage général)."""
    for l in lanes:
        l.amp_unit = k
    ctx.channelsChanged.emit()


def fill_unit_menu(um, ctx, lanes, parent=None):
    """Clic droit ▸ Unité : unité physique des voies (écrite dans le .exp), puis préfixe
    d'affichage (défaut de l'unité, automatique, µ, m, aucun, k) pour les unités qui en
    acceptent un ; °C, %, ° … : sans préfixe."""
    from .display import PREFIX_CHOICES, default_prefix, parse_unit, prefixable
    units = {l.unit for l in lanes}
    u = units.pop() if len(units) == 1 else None
    raw = [l for l in lanes if len(l.traces) == 1 and base_spec(l.traces[0].spec).get("op") == "ch"]   # filtrées comprises
    a = um.addAction(tr("Unité de la voie…") + (f"  ({u})" if u else ""),
                     lambda: edit_channel_units(ctx, raw, parent))
    a.setEnabled(bool(raw))
    if len(raw) < len(lanes):
        a.setToolTip(tr("Voies calculées : leur unité suit celle des voies sources"))
    if not any(prefixable(l.unit) for l in lanes):
        return
    um.addSection(tr("Affichage"))
    cur = {l.amp_unit for l in lanes}
    cur = cur.pop() if len(cur) == 1 else "?"
    if u is not None and prefixable(u):                  # « mV » -> « V » : le préfixe choisi le remplace
        _, written, sq, _ = parse_unit(u)
        shown = written + ("²" if sq else "")
    else:
        shown = "…"
    labels = {"auto": tr("Automatique"), "": shown}
    dflt = default_prefix(u) if u else None
    a = um.addAction(tr("Défaut de l'unité") + (f" ({labels.get(dflt, dflt + shown)})" if dflt is not None else ""),
                     lambda: set_amp_unit(ctx, lanes, None))
    a.setCheckable(True)
    a.setChecked(cur is None)
    for k in PREFIX_CHOICES:
        a = um.addAction(labels.get(k, k + shown), lambda k=k: set_amp_unit(ctx, lanes, k))
        a.setCheckable(True)
        a.setChecked(cur == k)


UNIT_SUGGESTIONS = ("V", "mV", "µV", "g", "G", "°C", "%", "°", "°/s", "T", "A", "Pa", "Hz", "s", "m", "dB", "bpm")


def edit_channel_units(ctx, lanes, parent=None):
    """Unité physique des voies brutes choisies : écrite dans le .exp (propriété des
    données) ; les voies calculées qui en dépendent suivent."""
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    rec = ctx.rec
    chans = []
    for l in lanes:                                     # voie filtrée : l'unité est celle de sa voie brute
        b = base_spec(l.traces[0].spec)
        c = ctx.factory.raw_channel(b["key"]) if b.get("op") == "ch" else None
        if c is not None and c not in chans:
            chans.append(c)
    if rec is None or not chans:
        return False
    if rec.meta.get("version", 1) < 2:
        QMessageBox.information(parent, tr("Unité de la voie"),
                                tr("Ancien .exp (v1) : convertissez-le d'abord (Fichier ▸ Informations)."))
        return False
    cur = {c.unit for c in chans}
    items = list(dict.fromkeys(([cur.pop()] if len(cur) == 1 else []) + list(UNIT_SUGGESTIONS)))
    names = ", ".join(c.name for c in chans[:6]) + (" …" if len(chans) > 6 else "")
    u, ok = QInputDialog.getItem(parent, tr("Unité de la voie"),
                                 names + "\n" + tr("Unité physique (vide : aucune) :"), items, 0, True)
    if not ok:
        return False
    u = u.strip()
    if all(c.unit == u for c in chans):
        return False
    from ..io.exp import save_exp
    old = {id(c): c.unit for c in chans}
    for c in chans:
        c.unit = u
    try:
        save_exp(rec, rec.path, save_tracks=False)
    except Exception as e:                              # noqa: BLE001
        for c in chans:
            c.unit = old[id(c)]
        QMessageBox.critical(parent, tr("Unité de la voie"), str(e))
        return False
    ctx.factory.refresh_units()
    ctx.channelsChanged.emit()
    ctx.status.emit(f"{tr('Unité')} « {u or '—'} » : {names}")
    return True


def set_height(ctx, lanes, h):
    for l in lanes:
        l.height = h
    ctx.channelsChanged.emit()


def add_tf(ctx, lanes, parent=None, view=None):
    """Voie temps-fréquence : créée tout de suite, réglages appliqués en direct
    (Annuler la supprime). Sur une voie TF existante : ses réglages."""
    from .livedlg import TFLaneDialog, run_dialog
    if lanes and all(l.mode == "tf" for l in lanes):      # déjà des voies TF : on les règle, sans en créer
        edit_tf(ctx, lanes, parent, view)
        return
    new = []
    for l in [l for l in lanes if l.mode != "tf"]:
        lane = new_lane_from(ctx, l.traces[0].spec, l, f"TF {l.name}", mode="tf", height=3.0)
        if lane is not None:
            lane.tf = dict(TF_DEFAULT, scale="db", alpha=1.0)      # nouvelle voie : dB par défaut (blanchi au choix)
            new.append(lane)
    if not new:
        return
    ctx.channelsChanged.emit()
    run_dialog(TFLaneDialog(ctx, new, view, parent, created=True))


def tf_colors(ctx, lanes, view=None, parent=None):
    edit_tf(ctx, lanes, parent, view)


def edit_tf(ctx, lanes, parent=None, view=None):
    from .livedlg import TFLaneDialog, run_dialog
    lanes = [l for l in lanes if l.mode == "tf"]
    if lanes:
        run_dialog(TFLaneDialog(ctx, lanes, view, parent))


# ---------------------------------------------------------------------------
# menus (mêmes sous-menus en clic droit et dans la barre du haut)
def _none(m):
    m.addAction(tr("(sélectionner des voies : clic / Ctrl+clic)")).setEnabled(False)
    return m


def original_range(ctx, lanes):
    from .display import acquisition_range
    for l in lanes:
        r = acquisition_range(l.traces[0].channel)
        if r is not None:
            l.set_range(*r)
    ctx.channelsChanged.emit()


def fill_process_menu(m: QMenu, ctx, lanes, parent=None):
    """Spectral ▸ : Band power / amplitude… (puissance / amplitude dans une bande) et
    Spectrogram… (temps-fréquence de la voie), chacune ouvre ses réglages (appliqués en
    direct). Sur une voie de bande ou TF, l'entrée modifie ses réglages au lieu de créer
    une nouvelle voie."""
    if not lanes:
        return _none(m)
    m.addAction(tr("Puissance / amplitude de bande…"), lambda: band_power(ctx, lanes, parent))
    m.addAction(tr("Toutes les bandes (aires empilées)"), lambda: all_bands(ctx, lanes))
    m.addAction(tr("Spectrogramme…"), lambda: add_tf(ctx, lanes, parent))
    m.addAction(tr("Fréquence instantanée…"), lambda: instant_frequency(ctx, lanes, parent))
    win = parent.window() if parent is not None else None
    if hasattr(win, "show_spectrum"):                # panneau Power spectrum (voie sélectionnée)
        m.addSeparator()
        m.addAction(tr("Power spectrum"), lambda: (ctx.set_selected(list(lanes)), win.show_spectrum()))
    return m


def all_bands(ctx, lanes, smooth=1.0):
    """Une voie par voie choisie : la puissance de CHAQUE bande définie (Hilbert, lissée sur
    `smooth` s), en aires empilées (% du total par défaut ; Affichage ▸ pour les valeurs)."""
    from .display import BAND_COLORS, Trace
    from .livedlg import band_spec, is_band_lane
    bands = get_bands()
    if not bands:
        ctx.status.emit(tr("Aucune bande de fréquence définie (Signals ▸ Définition des bandes)"))
        return []
    new = []
    for l in [l for l in lanes if l.mode != "tf" and not is_band_lane(l)]:
        traces = []
        for i, (name, f1, f2) in enumerate(bands):
            spec = band_spec(l.traces[0].spec, f1, f2, power=True, smooth=smooth)
            ch = ctx.factory.channel(spec)
            if ch is not None:
                traces.append(Trace(ch, spec, BAND_COLORS[i % len(BAND_COLORS)], True))
        if not traces:
            continue
        lane = Lane(traces, f"{l.name} : " + " / ".join(b[0] for b in bands), user=True)
        lane.user_named = True
        lane.mode = "stackpct"
        lane.height = max(1.5, l.height)
        lane.set_range(0.0, 100.0)
        ctx.insert_lane(lane, after=l)
        new.append(lane)
    if new:
        ctx.set_selected(new)
        ctx.channelsChanged.emit()
    return new


def rate_lanes(ctx, lanes, op, parent=None):
    """Taux ▸ : voie « franchissement de seuil » (op xrate) ou « intervalle entre pics » (ipi).
    Sur des voies de ce type : leurs réglages ; sinon nouvelle voie (seuil par défaut d'après
    la portion visible) avec ses réglages en direct."""
    from .livedlg import RateDialog, is_rate_lane, rate_spec, run_dialog, view_threshold
    if lanes and all(is_rate_lane(l, op) for l in lanes):
        run_dialog(RateDialog(ctx, lanes, parent))
        return []
    new = []
    for l in [l for l in lanes if l.mode != "tf" and not is_rate_lane(l)]:
        base = l.traces[0].spec
        thr, sd = view_threshold(ctx, base)
        lane = new_lane_from(ctx, rate_spec(base, op, thr=thr, **({"hyst": sd} if op == "xrate" else {})), l,
                             height=max(1.5, l.height))        # assez haute pour max / centre / min
        if lane is not None:
            new.append(lane)
    if new:
        ctx.channelsChanged.emit()
        run_dialog(RateDialog(ctx, new, parent, created=True))
    return new


def fill_rate_menu(m: QMenu, ctx, lanes, parent=None):
    """Taux ▸ (fréquence cardiaque, respiratoire... d'après les fluctuations du signal)."""
    if not lanes:
        return _none(m)
    m.addAction(tr("Taux de franchissement de seuil…"), lambda: rate_lanes(ctx, lanes, "xrate", parent))
    m.addAction(tr("Intervalle entre pics…"), lambda: rate_lanes(ctx, lanes, "ipi", parent))
    return m


def fill_accel_menu(sub: QMenu, ctx, lanes):
    """Angles / activité ▸ (3 voies X, Y, Z d'un accéléromètre, dans cet ordre)."""
    sub.addAction(tr("Élévation (pitch)"), lambda: accel_lanes(ctx, lanes, ("pitch",)))
    sub.addAction(tr("Inclinaison latérale (roll / bank)"), lambda: accel_lanes(ctx, lanes, ("roll",)))
    sub.addAction(tr("VeDBA (accélération dynamique, moyenne glissante 2 s)"),
                  lambda: accel_lanes(ctx, lanes, ("vedba",)))
    sub.addSeparator()
    sub.addAction(tr("Les trois"), lambda: accel_lanes(ctx, lanes))
    return sub


def fill_combine_menu(c: QMenu, ctx, lanes):
    """Combine ▸ (2 voies ou plus) : différences, norme, moyenne, somme (nouvelles voies
    calculées ; la superposition, un choix d'affichage, est dans clic droit ▸ Affichage)."""
    from .lanes import combine
    n = len(lanes)
    if n < 2:
        return c
    if n == 2:
        a, b = lanes[0].name, lanes[1].name
        c.addAction(f"{a} − {b}", lambda: combine(ctx, lanes, "diff"))
        c.addAction(f"{b} − {a}", lambda: combine(ctx, lanes[::-1], "diff"))
    c.addAction(tr("Norme  √(Σx²)"), lambda: combine(ctx, lanes, "norm"))
    c.addAction(tr("Moyenne"), lambda: combine(ctx, lanes, "mean"))
    c.addAction(tr("Somme"), lambda: combine(ctx, lanes, "sum"))
    return c


def band_power(ctx, lanes, parent=None):
    """Voie de bande : réglages de celles qui en sont déjà, sinon nouvelle voie
    (première bande définie, puissance) avec ses réglages en direct."""
    from .livedlg import is_band_lane
    if lanes and all(is_band_lane(l) for l in lanes):
        edit_band(ctx, lanes, parent)
        return
    src = [l for l in lanes if not is_band_lane(l) and l.mode != "tf"]
    if src:
        b = (get_bands() or [("delta", 0.5, 4.0)])[0]
        band_amplitude(ctx, src, b, parent=parent, dialog=True, power=True)


def instant_frequency(ctx, lanes, parent=None):
    """Voie « fréquence instantanée » (Hz) : réglages de celles qui en sont déjà, sinon
    nouvelle voie (bande thêta si elle est définie, sinon la 1re bande) avec réglages en direct."""
    from .livedlg import InstFreqDialog, instfreq_spec, is_instfreq_lane, run_dialog
    if lanes and all(is_instfreq_lane(l) for l in lanes):
        run_dialog(InstFreqDialog(ctx, lanes, parent))
        return
    bands = get_bands() or [("theta", 6.0, 9.0)]
    name, f1, f2 = next((b for b in bands if b[0].lower().startswith("theta")), bands[0])
    new = []
    for l in [l for l in lanes if l.mode != "tf" and not is_instfreq_lane(l)]:
        lane = new_lane_from(ctx, instfreq_spec(l.traces[0].spec, f1, f2, 0.5), l, f"{l.name} f inst {name}")
        if lane is not None:
            from .display import acquisition_range
            r = acquisition_range(lane.traces[0].channel)
            if r is not None:
                lane.set_range(*r)
            new.append(lane)
    if not new:
        return
    ctx.channelsChanged.emit()
    run_dialog(InstFreqDialog(ctx, new, parent, created=True))


def fill_display_menu(m: QMenu, ctx, lanes, parent=None, view=None):
    """Display ▸ : plage (sous-menu), mode d'affichage, unité, hauteur."""
    if not lanes:
        _none(m)
        return m
    r = m.addMenu(tr("Plage"))
    r.addAction(tr("Plage d'affichage…"), lambda: ctx.rangeDialogRequested.emit(lanes))
    r.addAction(tr("Plage d'origine (acquisition)"), lambda: original_range(ctx, lanes))
    if view is not None:
        r.addAction(tr("Échelle automatique"), lambda: view.autoscale(lanes))
        if any(abs(l.gain - 1) > 1e-9 for l in lanes):
            r.addAction(tr("Réinitialiser le zoom d'amplitude"), lambda: view.reset_amp(lanes))
    m.addSeparator()
    modes = [("line", "Tracé (ligne)"), ("map", "Carte d'intensité")]
    if all(len(l.traces) > 1 for l in lanes):         # plusieurs tracés : aires empilées possibles
        modes = [("line", "Tracés superposés"), ("stackpct", "Aires empilées (% du total)"),
                 ("stack", "Aires empilées (valeurs)")]
    for mode, label in modes:
        a = m.addAction(tr(label), lambda mode=mode: set_mode(ctx, lanes, mode))
        a.setCheckable(True)
        a.setChecked(all(l.mode == mode for l in lanes))
    fill_unit_menu(m.addMenu(tr("Unité")), ctx, lanes, parent)
    hm = m.addMenu(tr("Hauteur de la voie"))
    for h in (0.5, 1, 2, 3, 4, 6):
        a = hm.addAction(f"×{h:g}", lambda h=h: set_height(ctx, lanes, float(h)))
        a.setCheckable(True)
        a.setChecked(all(abs(l.height - h) < 1e-9 for l in lanes))
    return m
