"""Clic droit sur une piste (panneau Voies) : affichage sur les signaux, hauteur dans
le bandeau ; plus de liste des pistes dans Options ▸ Scorage."""
import os
import sys
from datetime import datetime

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(__file__))


def test_track_menu_display_colour_height(tmp_path, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QColorDialog, QMenu
    QApplication.instance() or QApplication([])
    from test_tracks import _make_rec
    from snoopy.gui.context import AppContext
    from snoopy.gui.mainwindow import build_lanes
    from snoopy.gui.traceview import TraceView
    from snoopy.scoring.tracks import State
    ctx = AppContext()
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=100)
    ctx.open(rec, build_lanes(rec))
    sc = ctx.scoring
    hyp = sc.new_track("Epoch", "Manual", [State(0, "ND"), State(1, "AW"), State(2, "SWS")], 5.0, 0.2)
    hyp.values[:] = np.resize(np.array([1, 2], np.int16), len(hyp.values))
    ev = sc.new_track("Event", "Activity", [State(1, "Movement", "", "#e0af68")])
    ev.add(10, 12, 1, "")
    view = TraceView(ctx)
    view.resize(800, 500)
    view._layout()                                       # géométrie des voies (sans fenêtre affichée)

    m = QMenu()
    sc.fill_track_display_menu(m, ev)
    texts = [a.text() for a in m.actions()]
    assert any("Ombrage" in x or "Shading" in x for x in texts), texts
    # affichage : bandeau
    sc.set_display(ev, "band")
    sc.set_display(hyp, "band")
    assert sc.display_of(ev) == "band"
    lay = view.band_layout()
    (t, c, a, b), = lay["rows"]
    assert t is ev and c == 1
    # hauteur propre : 1 px, puis 20 px (la ligne grandit) ; None = hauteur commune
    sc.set_height(ev, 1)
    h1 = view.band_layout()["rows"][0]
    sc.set_height(ev, 20)
    h20 = view.band_layout()["rows"][0]
    assert (h20[3] - h20[2]) > 10 * (h1[3] - h1[2]) > 0
    sc.set_height(hyp, 3)
    (_t, lo, hi), = view.band_layout()["hyps"]
    assert hi > lo
    sc.set_height(ev, None)
    assert sc.height_of(ev) is None and sc.height_of(hyp) == 3
    # pas de couleur dans ce menu (celles des états sont réglées ailleurs)
    for t_ in (ev, hyp):
        m2 = QMenu()
        sc.fill_track_display_menu(m2, t_)
        assert not any(a.text().startswith(("Couleur", "Colour")) for a in m2.actions())


def test_band_follows_track_list_order(tmp_path):
    """Bandeau lu de haut en bas = ordre de la liste des pistes (panneau Voies), tous types
    mêlés ; types d'événement dans l'ordre des états de leur piste."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from test_tracks import _make_rec
    from snoopy.gui.context import AppContext
    from snoopy.gui.mainwindow import build_lanes
    from snoopy.gui.panels.channels import ChannelsPanel
    from snoopy.gui.traceview import TraceView
    from snoopy.scoring.tracks import State
    ctx = AppContext()
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=100)
    ctx.open(rec, build_lanes(rec))
    sc = ctx.scoring
    rec.tracks.clear()
    ev1 = sc.new_track("Event", "Ev1", [State(1, "A"), State(2, "B"), State(3, "absent")])
    hyp1 = sc.new_track("Epoch", "Hyp1", [State(0, "ND"), State(1, "AW")], 5.0, 0.2)
    mk = sc.new_track("Marker", "Mk", [State(1, "M")])
    ev2 = sc.new_track("Event", "Ev2", [State(1, "C")])
    hyp2 = sc.new_track("Epoch", "Hyp2", [State(0, "ND"), State(1, "AW")], 5.0, 0.2)
    ev1.add(10, 12, 2, "")
    ev1.add(20, 22, 1, "")
    ev2.add(30, 32, 1, "")
    mk.add(40, 1)
    rec.tracks[:] = [ev1, hyp1, mk, ev2, hyp2]
    for t in rec.tracks:
        sc.set_display(t, "band")
    view = TraceView(ctx)
    view.resize(800, 500)
    view._layout()

    def top_down():
        lay = view.band_layout()
        lines = [(a, b, t.name, c) for t, c, a, b in lay["rows"]]
        lines += [(a, b, t.name, None) for t, a, b in lay["markers"] + lay["hyps"]]
        lines.sort(reverse=True)
        assert all(hi[0] >= lo[1] for hi, lo in zip(lines, lines[1:]))      # sans chevauchement
        return [ln[2:] for ln in lines]
    assert top_down() == [("Ev1", 1), ("Ev1", 2), ("Hyp1", None), ("Mk", None), ("Ev2", 1), ("Hyp2", None)]
    rec.tracks.reverse()
    panel = ChannelsPanel(ctx)
    panel._build_tracks()
    shown = [panel.tracks.item(i).data(0x0100) for i in range(panel.tracks.count())]       # UserRole
    assert list(dict.fromkeys(n for n, _c in top_down())) == shown == ["Hyp2", "Ev2", "Mk", "Hyp1", "Ev1"]


def test_options_no_per_track_list(tmp_path):
    from PySide6.QtWidgets import QApplication, QComboBox
    QApplication.instance() or QApplication([])
    from snoopy.gui.dialogs import SettingsDialog
    d = SettingsDialog(None, "scoring")
    assert not hasattr(d, "_ev_combos")
    assert all(cb.findData("band") < 0 or cb is d.sstyle for cb in d.findChildren(QComboBox))


def test_layout_keeps_lanes_navigator_and_tracks(tmp_path):
    """Un layout enregistre l'ordre des voies, les voies affichées, les filtres, l'échelle Y,
    les lignes du navigateur et les pistes affichées ; il les rétablit au chargement."""
    import json
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from test_tracks import _make_rec
    from snoopy.gui.mainwindow import MainWindow
    from snoopy.gui.navrows import NavRow
    from snoopy.scoring.tracks import State
    st = QSettings("SnooPy", "SnooPy")
    saved = {k: st.value(k) for k in st.allKeys()}
    try:
        rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=100)
        w = MainWindow()
        w.save_view = lambda: None                       # rien d'écrit à côté des données
        w.open_file(rec.path, save_current=False)
        for _ in range(10):
            app.processEvents()
        ctx, sc = w.ctx, w.ctx.scoring
        t = sc.new_track("Event", "Activity", [State(1, "Movement", "", "#e0af68")])
        t.add(10, 12, 1, "")
        a, b = ctx.lanes[0], ctx.lanes[1]
        ctx.lanes[:2] = [b, a]                           # ordre
        a.visible = False                                # voie masquée
        b.set_range(-3.0, 5.0)                           # échelle Y
        b.traces[0].spec = {"op": "filter", "args": [b.traces[0].spec], "p": {"type": "hp", "f1": 1.0, "order": 4}}
        w.nav.set_rows([NavRow(kind="curve", spec=b.traces[0].spec, name=b.name, height=2).to_json()])
        w.nav.heights = {"x": 33}
        w.nav.hidden_tracks = {"Activity"}
        ctx.trace_hidden_tracks = {"Activity"}
        sc.set_display(t, "band")
        sc.set_height(t, 4)
        data = json.loads(json.dumps(w.layout_json()))
        p = tmp_path / "test.pslayout"
        p.write_text(json.dumps(data), encoding="utf-8")
        # tout remettre à zéro, puis charger le layout
        ctx.lanes[:2] = [a, b]
        a.visible = True
        w.nav.set_rows([])
        w.nav.heights, w.nav.hidden_tracks, ctx.trace_hidden_tracks = {}, set(), set()
        sc.set_display(t, "shade")
        sc.set_height(t, None)
        w.load_layout(str(p))
        L = ctx.lanes
        assert L[0].name == b.name and L[1].name == a.name and not L[1].visible
        assert L[0].range == (-3.0, 5.0)
        assert L[0].traces[0].spec["op"] == "filter"
        assert len(w.nav.rows) == 1 and w.nav.rows[0].row.kind == "curve"
        assert w.nav.heights == {"x": 33} and w.nav.hidden_tracks == {"Activity"}
        assert ctx.trace_hidden_tracks == {"Activity"}
        assert sc.display_of(t) == "band" and sc.height_of(t) == 4
        w.deleteLater()                                  # (close() demanderait d'enregistrer le scorage)
    finally:
        for k in [k for k in st.allKeys() if k not in saved]:
            st.remove(k)
        for k, v in saved.items():
            st.setValue(k, v)


def test_navigator_menu_stays_open_on_checkbox():
    """Menu du navigateur : cocher une piste ne ferme pas le menu (plusieurs d'affilée)."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QMenu
    QApplication.instance() or QApplication([])
    from snoopy.gui.navigator import keep_open_on_check
    m = keep_open_on_check(QMenu())
    a = m.addAction("Activity")
    a.setCheckable(True)
    m.show()
    pos = QPointF(m.actionGeometry(a).center())
    ev = QMouseEvent(QEvent.MouseButtonRelease, pos, pos, Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
    assert m._keep_open.eventFilter(m, ev) is True and a.isChecked()
    assert m._keep_open.eventFilter(m, ev) is True and not a.isChecked()
    m.close()


def test_nice_ticks_and_ygrid_setting():
    from PySide6.QtCore import QSettings
    from snoopy.gui.display import nice_ticks, ygrid_on
    assert nice_ticks(0.5, 30, 3) == [10, 20]
    assert nice_ticks(-0.197, 0.197, 8) == [-0.15, -0.1, -0.05, 0.0, 0.05, 0.1, 0.15]
    assert nice_ticks(0, 100, 4) == [25, 50, 75]
    assert nice_ticks(1, 1, 4) == [] and nice_ticks(0, float("nan"), 4) == []
    st = QSettings("SnooPy", "SnooPy")
    old = {k: st.value(k) for k in ("ygrid/trace", "nav/ygrid")}
    try:
        st.setValue("ygrid/trace", True)
        st.setValue("nav/ygrid", False)
        assert ygrid_on("trace") and not ygrid_on("nav")
    finally:
        for k, v in old.items():
            st.remove(k) if v is None else st.setValue(k, v)


def test_autoscale_visible_window_with_5_percent(tmp_path):
    """Échelle automatique : min − 5 % et max + 5 % de (max − min), sur la fenêtre affichée seulement."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from snoopy.gui.context import AppContext
    from snoopy.gui.mainwindow import build_lanes
    from snoopy.gui.traceview import TraceView, _Buf
    from test_tracks import _make_rec
    ctx = AppContext()
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=100)
    ctx.open(rec, build_lanes(rec))
    view = TraceView(ctx)
    view._refresh = lambda *a, **k: None                 # tampon fourni à la main
    lane = ctx.lanes[0]
    ctx.t0, ctx.t1 = 10.0, 20.0
    b = _Buf()
    b.x = np.linspace(0, 30, 301)
    b.y = np.where((b.x >= 10) & (b.x <= 20), np.sin(b.x) * 2 + 1, 100.0).astype(np.float32)   # hors fenêtre : 100
    b.env = False
    view.bufs[lane.traces[0].uid] = b
    lo, hi = view.window_range(lane)
    v = b.y[(b.x >= 10) & (b.x <= 20)]
    d = float(v.max() - v.min())
    assert abs(lo - (v.min() - 0.05 * d)) < 1e-5 and abs(hi - (v.max() + 0.05 * d)) < 1e-5
    view.autoscale([lane])
    assert np.allclose(lane.range, (lo, hi), atol=1e-5) and lane.gain == 1.0 and not lane.auto


def test_units_prefix_rules():
    """Préfixes : toutes les unités qui en acceptent (V, g, T…), k compris ; °C, % sans
    préfixe ; voie sans unité : jamais de préfixe deviné ; voie : son propre choix."""
    from snoopy.gui import display as D
    old = dict(D.UNIT_DEFAULTS)
    try:
        D.UNIT_DEFAULTS.update({"V": "µ", "g": ""})
        D.UNIT_DEFAULTS.pop("Pa", None)
        assert D.unit_prefix(3e-5, "V") == (1e-6, "µV")
        assert D.unit_prefix(3e-5, "V", "m") == (1e-3, "mV")
        assert D.unit_prefix(0.5, "g") == (1.0, "g")
        assert D.unit_prefix(0.5, "g", "m") == (1e-3, "mg")
        assert D.unit_prefix(2500.0, "Pa") == (1e3, "kPa")            # automatique
        assert D.unit_prefix(1e-10, "V²", "µ") == (1e-12, "µV²")
        assert D.unit_prefix(36.6, "°C", "m") == (1.0, "°C")          # sans préfixe
        assert D.unit_prefix(3e-6, "") == (1.0, "")                    # sans unité : le nombre seul
        assert D.fmt_amp(36.6, "°C") == "36.6 °C"
    finally:
        D.UNIT_DEFAULTS.clear()
        D.UNIT_DEFAULTS.update(old)


def test_channel_unit_menu_and_derived_units(tmp_path, monkeypatch):
    """Clic droit ▸ Unité : unité physique écrite dans le .exp (copie de test), voies calculées
    mises à jour ; préfixe par voie."""
    from PySide6.QtWidgets import QApplication, QInputDialog, QMenu
    QApplication.instance() or QApplication([])
    from snoopy.gui.context import AppContext
    from snoopy.gui.mainwindow import build_lanes
    from snoopy.gui.process import edit_channel_units, fill_unit_menu, set_amp_unit
    from snoopy.io.exp import load_exp
    ctx = AppContext()
    rec = _make_rec_v3(tmp_path)
    ctx.open(rec, build_lanes(rec))
    lanes = ctx.lanes[:2]
    sq = ctx.factory.channel({"op": "sq", "args": [lanes[0].traces[0].spec]})
    assert sq.unit == ""
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("g", True)))
    assert edit_channel_units(ctx, lanes)
    assert all(l.unit == "g" for l in lanes) and sq.unit == "g²"
    assert {c.unit for c in load_exp(rec.path).channels} == {"g"}      # écrit dans le .exp
    m = QMenu()
    fill_unit_menu(m, ctx, lanes)
    texts = [a.text() for a in m.actions()]
    assert "mg" in texts and "kg" in texts
    set_amp_unit(ctx, lanes, "m")
    assert all(l.amp_unit == "m" for l in lanes)
    # voies FILTRÉES en multi-sélection : l'unité change aussi (celle de leur voie brute)
    from snoopy.gui.process import _retarget
    from snoopy.core.derived import apply_chain, base_spec
    for l in lanes:
        _retarget(ctx, l, lambda s: apply_chain(base_spec(s), [{"op": "filter", "p": {"type": "hp", "f1": 1.0,
                                                                                         "order": 4}}]))
    assert all(l.traces[0].spec["op"] != "ch" for l in lanes)
    m = QMenu()
    fill_unit_menu(m, ctx, lanes)
    assert m.actions()[0].isEnabled()
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("V", True)))
    assert edit_channel_units(ctx, lanes)
    assert all(l.unit == "V" for l in lanes)
    assert {c.unit for c in load_exp(rec.path).channels} == {"V"}


def _make_rec_v3(tmp_path):
    """Enregistrement d'essai réécrit au format courant (le menu Unité refuse un .exp v1)."""
    from test_tracks import _make_rec
    from snoopy.io.exp import load_exp, save_exp
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=60)
    if rec.meta.get("version", 1) < 2:
        save_exp(rec, rec.path, save_tracks=False)
        rec = load_exp(rec.path)
    return rec


def test_ygrid_color_setting():
    """Couleur de la sous-grille Y (Options) : auto / noire / blanche, voies et navigateur."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from PySide6.QtCore import QSettings
    from snoopy.gui.display import ygrid_color, ygrid_pen
    st = QSettings("SnooPy", "SnooPy")
    keys = ("ygrid/trace_color", "nav/ygrid_color")
    saved = {k: st.value(k) for k in keys}
    try:
        for k in keys:
            st.remove(k)
        assert ygrid_color("trace") == "auto" and ygrid_color("nav") == "auto"
        st.setValue("ygrid/trace_color", "white")
        st.setValue("nav/ygrid_color", "black")
        assert ygrid_pen("trace").color().getRgb()[:3] == (255, 255, 255)
        assert ygrid_pen("nav").color().getRgb()[:3] == (0, 0, 0)
        st.setValue("nav/ygrid_color", "rouge")
        assert ygrid_color("nav") == "auto"
    finally:
        for k, v in saved.items():
            st.remove(k) if v is None else st.setValue(k, v)


def test_density_companions():
    from types import SimpleNamespace as NS
    from snoopy.gui.scoring import density_companions
    h = NS(name="Unsupervised hypnogram", density=None)
    d = NS(name="Unsupervised hypnogram (hypnodensity)", density=object())
    d2 = NS(name="Unsupervised hypnogram (hypnodensity) 2", density=object())
    other = NS(name="Unsupervised hypnogram 2 (hypnodensity)", density=object())
    a, ad = NS(name="Automatic hypnogram", density=None), NS(name="Automatic hypnodensity", density=object())
    rec = NS(tracks=[h, d, d2, other, a, ad])
    assert density_companions(rec, h) == [d, d2]
    assert density_companions(rec, a) == [ad]
    assert density_companions(rec, d) == []
