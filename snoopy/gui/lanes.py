"""Actions sur les bandes : combinaison (A−B, norme, moyenne, somme),
superposition sur un même axe, séparation, masquage, suppression.

Utilisé par la vue des signaux (Ctrl+clic / clic droit) et par le panneau Voies.
L'ordre des opérandes est l'ordre de sélection (le 1er cliqué = A).
"""
from __future__ import annotations

from PySide6.QtWidgets import QMenu

from ..core.derived import spec_label
from .display import OVERLAY_COLORS, Lane, Trace
from .i18n import tr

DERIVED_COLOR = "#ff9e64"


def _spec(lane):
    return lane.traces[0].spec


def combine(ctx, lanes, op):
    specs = [_spec(l) for l in lanes]
    spec = {"op": op, "args": specs}
    ch = ctx.factory.channel(spec)
    if ch is None:
        ctx.status.emit(tr("Combinaison impossible (voie introuvable)"))
        return None
    from .display import spec_color
    lane = Lane([Trace(ch, spec, spec_color(spec, ctx.factory, ctx.rec))], spec_label(spec), user=True)
    ctx.insert_lane(lane, after=max(lanes, key=ctx.lanes.index))
    ctx.set_selected([lane])
    return lane


def overlay(ctx, lanes):
    traces = []
    for l in lanes:
        for t in l.traces:
            traces.append(Trace(t.channel, t.spec, OVERLAY_COLORS[len(traces) % len(OVERLAY_COLORS)]))
    lane = Lane(traces, " + ".join(l.name for l in lanes), user=True)
    ctx.insert_lane(lane, after=max(lanes, key=ctx.lanes.index))
    ctx.set_selected([lane])
    return lane


def split(ctx, lane):
    new = [Lane([Trace(t.channel, t.spec, t.color, t.user_color)], t.name, user=True) for t in lane.traces]
    i = ctx.lanes.index(lane)
    ctx.lanes[i:i + 1] = new
    ctx.set_selected(new)
    ctx.channelsChanged.emit()


def rename(ctx, lane, parent=None):
    from PySide6.QtWidgets import QInputDialog
    name, ok = QInputDialog.getText(parent, tr("Renommer"), tr("Nom de la voie :"), text=lane.name)
    if ok and name.strip():
        lane.name = name.strip()
        lane.user_named = True
        ctx.channelsChanged.emit()


def duplicate(ctx, lanes):
    new = []
    for l in lanes:
        c = Lane([Trace(t.channel, t.spec, t.color, t.user_color) for t in l.traces], f"{l.name} (2)", True,
                 l.amp, l.base, l.clip, True)
        c.gain, c.mode, c.height, c.group = l.gain, l.mode, l.height, l.group
        c.tf = dict(l.tf) if l.tf else None
        ctx.insert_lane(c, after=l)
        new.append(c)
    ctx.set_selected(new)
    return new


def default_color(ctx, lane, i=0):
    """Couleur automatique d'une trace : groupe d'acquisition d'origine, ou palette des superpositions."""
    if len(lane.traces) > 1:
        return OVERLAY_COLORS[i % len(OVERLAY_COLORS)]
    from .display import spec_color
    return spec_color(lane.traces[i].spec, ctx.factory, ctx.rec)


def set_color(ctx, traces, color):
    """Couleur choisie (None = couleur automatique) pour des traces [(bande, indice)]."""
    for lane, i in traces:
        t = lane.traces[i]
        if color is None:
            t.color, t.user_color = default_color(ctx, lane, i), False
        else:
            t.color, t.user_color = color, True
    ctx.channelsChanged.emit()


def pick_color(ctx, traces, parent=None, title=""):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog
    lane, i = traces[0]
    c = QColorDialog.getColor(QColor(lane.traces[i].color), parent, title or tr("Couleur de la voie"))
    if c.isValid():
        set_color(ctx, traces, c.name())


def fill_color_menu(m, ctx, lanes, parent=None):
    """Couleur de chaque voie affichée (toutes les traces sélectionnées, ou une trace d'une superposition)."""
    allt = [(l, i) for l in lanes for i in range(len(l.traces))]
    m.addAction(tr("Choisir…"), lambda: pick_color(ctx, allt, parent))
    if len(lanes) == 1 and len(lanes[0].traces) > 1:
        m.addSeparator()
        for i, t in enumerate(lanes[0].traces):
            m.addAction(_swatch(t.color), f"{t.name}…",
                        lambda i=i, t=t: pick_color(ctx, [(lanes[0], i)], parent, t.name))
    if any(l.traces[i].user_color for l, i in allt):
        m.addSeparator()
        m.addAction(tr("Couleur automatique"), lambda: set_color(ctx, allt, None))


def _swatch(color):
    from PySide6.QtGui import QColor, QIcon, QPixmap
    pm = QPixmap(12, 12)
    pm.fill(QColor(color))
    return QIcon(pm)


def hide(ctx, lanes):
    for l in lanes:
        l.visible = False
    ctx.set_selected([])
    ctx.channelsChanged.emit()


def _has_twin(ctx, lane):
    """Une voie d'origine peut être supprimée si une autre voie montre le même signal brut."""
    from ..core.derived import base_spec
    if len(lane.traces) != 1:
        return False
    key = repr(base_spec(lane.traces[0].spec))
    return any(o is not lane and len(o.traces) == 1 and repr(base_spec(o.traces[0].spec)) == key
               for o in ctx.lanes)


def build_menu(ctx, lanes, parent=None, view=None) -> QMenu:
    """Menu des voies sélectionnées (clic droit, et menu « Channels » du haut)."""
    from .groups import fill_group_menu
    from .process import fill_display_menu, fill_process_menu, fill_rate_menu
    m = QMenu(parent)
    n = len(lanes)
    if n == 0:
        return m
    names = [l.name for l in lanes]
    m.addSection(names[0] if n == 1 else f"{n} {tr('voies')} : " + ", ".join(names[:4]) + ("…" if n > 4 else ""))
    if n == 1:
        m.addAction(tr("Renommer…") + "\tF2", lambda: rename(ctx, lanes[0], parent))
    m.addAction(tr("Dupliquer"), lambda: duplicate(ctx, lanes))
    m.addAction(tr("Masquer"), lambda: hide(ctx, lanes))
    if all(l.user or _has_twin(ctx, l) for l in lanes):
        m.addAction(tr("Supprimer"), lambda: ctx.remove_lanes(lanes))
    if n == 1 and len(lanes[0].traces) > 1:
        m.addAction(tr("Séparer les traces"), lambda: split(ctx, lanes[0]))
    m.addSeparator()
    d = fill_display_menu(m.addMenu(tr("Affichage")), ctx, lanes, parent, view)
    if n >= 2:
        d.addAction(tr("Superposer sur un même axe"), lambda: overlay(ctx, lanes))
    d.addSeparator()
    c = d.addMenu(_swatch(lanes[0].color), tr("Couleur"))
    fill_color_menu(c, ctx, lanes, parent)
    acq = {id(l.traces[0].channel.group): l.traces[0].channel.group for l in lanes
           if l.kind == "raw" and l.traces[0].channel.group in getattr(ctx.rec, "groups", [])}
    if len(acq) == 1:
        from .navigator import pick_group_color
        g = next(iter(acq.values()))
        c.addSeparator()
        c.addAction(f"{tr('Couleur du groupe d acquisition')} {g.name}…", lambda: pick_group_color(parent, ctx, g))
    fill_group_menu(m.addMenu(tr("Groupe d'affichage")), ctx, lanes, parent)
    m.addSeparator()
    from .filterbank import FilterChainDialog
    m.addAction(tr("Chaîne de prétraitement…"), lambda: FilterChainDialog(ctx, lanes, parent).exec())
    from .process import fill_accel_menu, fill_combine_menu
    if n >= 2:
        fill_combine_menu(m.addMenu(tr("Combiner")), ctx, lanes)
    if n == 3:
        fill_accel_menu(m.addMenu(tr("Angles / activité (X, Y, Z)")), ctx, lanes)
    fill_process_menu(m.addMenu(tr("Spectral")), ctx, lanes, parent)
    fill_rate_menu(m.addMenu(tr("Taux")), ctx, lanes, parent)
    m.addSeparator()
    m.addAction(tr("Désélectionner") + "\tEsc", lambda: ctx.set_selected([]))
    return m
