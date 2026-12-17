"""Plugin GPS : import de traces GPS (CSV), menu GPS et panneau carte.

Les traces GPS sont une modalité du cœur (snoopy/io/gps.py : lecture, enregistrement dans le
.exp, lignes du navigateur) ; ce plugin apporte l'import, la gestion et la carte.
Niveaux : menu principal (add_menu « GPS »), panneau (carte), import.
  dialog.py : import d'un CSV (colonnes, fuseau) converti en .gps.tsv, heure du fichier
  panel.py  : carte (fond de carte en tuiles, position au curseur, couleur par état)
"""
from ...plugin import Plugin, tr


class GpsPlugin(Plugin):
    id = "gps"
    name = "GPS"
    version = "1.0"
    author = "SnooPy"
    description = "Importe des traces GPS (CSV), les affiche sur une carte synchronisée avec les signaux."

    def activate(self, app):
        from .panel import GpsPanel
        app.add_menu("GPS", self.fill_menu)
        app.add_panel(GpsPanel)

    def fill_menu(self, app, m):
        rec = app.rec
        a = m.addAction(tr("Importer une trace GPS…"), lambda: self.import_gps(app))
        a.setEnabled(rec is not None)
        tracks = getattr(rec, "gps", []) if rec is not None else []
        if tracks:
            m.addSeparator()
            tz_lab = {"local": tr("heure locale"), "UTC": "UTC +0 h"}
            for g in tracks:
                sm = m.addMenu(g.name)
                sm.addAction(f"{tr('Heure du fichier…')}  ({tz_lab.get(g.tz, 'UTC ' + g.tz + ' h')})",
                             lambda g=g: self.edit_time(app, g))
                sm.addAction("⟷ " + tr("Synchro : marquer au curseur"),
                             lambda g=g: app.ctx.sync.add_at("gps:" + g.name, app.ctx.cursor))
                sm.addAction(tr("Retirer…"), lambda g=g: self.remove(app, g))

    def import_gps(self, app):
        from .dialog import import_gps
        g = import_gps(app.ctx, app.window)
        if g is not None:
            app.tracks_changed()                       # navigateur : ligne de la trace
            p = app.panel("GpsPanel", show=True)
            if p is not None:
                p.refresh_tracks(select=g)

    def edit_time(self, app, g):
        from .dialog import edit_gps_time
        if edit_gps_time(app.ctx, g, app.window):
            app.tracks_changed()
            p = app.panel("GpsPanel")
            if p is not None:
                p.refresh_tracks(select=g)

    def remove(self, app, g):
        from PySide6.QtWidgets import QMessageBox
        from snoopy.core.timesync import drop_single_links
        rec = app.rec
        if rec is None or g not in rec.gps:
            return
        if QMessageBox.question(app.window, "GPS", f"{tr('Retirer la trace')} « {g.name} » ?\n"
                                f"{tr('Le fichier reste sur le disque.')}") != QMessageBox.Yes:
            return
        rec.gps.remove(g)
        drop_single_links(rec)                           # source liée à elle seule : plus de lien
        app.recording_changed()
        p = app.panel("GpsPanel")
        if p is not None:
            p.refresh_tracks()
