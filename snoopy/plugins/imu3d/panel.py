"""Panneau « Orientation 3D » : le logger à l'instant du curseur (ligne pointillée bleue), dans un
repère Est / Nord / Haut ; suit le curseur et la lecture vidéo. Clic droit : référence, réglages."""
from __future__ import annotations

import json
import os

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QActionGroup, QColor
from PySide6.QtWidgets import (QColorDialog, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QLabel, QMenu, QMessageBox, QVBoxLayout, QWidgetAction)

from snoopy.plugin import Panel, axis_colors, css, tr

from . import model as MD
from . import orientation as O
from . import state as S

APP = None                    # PluginAPI, donné par le plugin à l'activation
BOX = (1.6, 1.0, 0.35)        # boîtier par défaut : longueur (X), largeur (Y), épaisseur (Z)
MODEL_COLOR = "#e6e1d6"      # modèle importé : clair (os, ivoire), visible sur le fond sombre


def lit_shader():
    """Éclairage du modèle importé : lumière principale venant de l'observateur (en haut à gauche) +
    lumière d'appoint + ambiante, des deux côtés des faces (normales des STL souvent incohérentes).
    Le « shaded » de pyqtgraph éclaire par l'arrière : faces vues à 20 % seulement, modèle sombre.
    UN programme par vue 3D : compilé dans le contexte OpenGL de sa vue, il ne sert pas dans une autre."""
    from pyqtgraph.opengl import shaders as sh
    return sh.ShaderProgram(f"imu3d_lit_{id(object())}", [
            sh.VertexShader("""
                uniform mat4 u_mvp;
                uniform mat3 u_normal;
                attribute vec4 a_position;
                attribute vec3 a_normal;
                attribute vec4 a_color;
                varying vec4 v_color;
                varying vec3 v_normal;
                void main() {
                    v_normal = normalize(u_normal * a_normal);
                    v_color = a_color;
                    gl_Position = u_mvp * a_position;
                }
            """),
            sh.FragmentShader("""
                #ifdef GL_ES
                precision mediump float;
                #endif
                varying vec4 v_color;
                varying vec3 v_normal;
                void main() {
                    vec3 n = normalize(v_normal);
                    float key = abs(dot(n, normalize(vec3(-0.4, 0.5, 1.0))));
                    float fill = abs(dot(n, normalize(vec3(0.7, -0.4, 0.4))));
                    float k = 0.38 + 0.55 * key + 0.22 * fill;
                    gl_FragColor = vec4(min(v_color.rgb * k, vec3(1.0)), v_color.a);
                }
            """)])


def _box_mesh(lx, ly, lz):
    x, y, z = lx / 2, ly / 2, lz / 2
    v = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                  [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]], np.float32)
    f = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [2, 3, 7], [2, 7, 6], [1, 2, 6], [1, 6, 5], [0, 4, 7], [0, 7, 3]])
    col = np.array([[.25, .27, .33, 1]] * 4 + [[.42, .45, .55, 1]] * 4 + [[.3, .32, .4, 1]] * 4, np.float32)
    col[8:10] = (.75, .45, .3, 1)                 # face avant (+X) colorée : on voit où regarde le logger
    return v, f, col



def _axis_rgba():
    """Couleurs X, Y, Z (mêmes que partout dans SnooPy) en RGBA 0–1 pour les vues 3D."""
    return [(*QColor(axis_colors()[a]).getRgbF()[:3], 1.0) for a in "xyz"]

class OrientationPanel(Panel):
    title = "Orientation 3D"
    area = "right"
    visible_by_default = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._t = None
        self.gl = self._body = None
        self._model_key = None                 # modèle affiché (chemin, rotation)
        self._mesh = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        try:
            import pyqtgraph.opengl as gl
            self._gl = gl
            self.gl = gl.GLViewWidget()
            self.gl.setBackgroundColor((22, 22, 30))
            self.gl.setCameraPosition(distance=6, elevation=22, azimuth=-60)
            self._build_scene()
            lay.addWidget(self.gl, 1)
        except Exception as e:      # noqa: BLE001
            lay.addWidget(QLabel(f"{tr('Vue 3D indisponible (OpenGL)')} : {e}"), 1)
        self.info = QLabel()
        self.info.setStyleSheet(css("color:#a9b1d6;"))
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        if self.gl is not None:
            self.gl.setContextMenuPolicy(Qt.CustomContextMenu)
            self.gl.customContextMenuRequested.connect(self._menu)
        self._timer = QTimer(self, singleShot=True, interval=40)      # au plus ~25 images/s
        self._timer.timeout.connect(self.refresh)
        self._poll = QTimer(self, interval=400)                       # fusion en cours : avancement
        self._poll.timeout.connect(self._poll_fusion)
        ctx.recordingClosed.connect(S.cancel_all)
        ctx.cursorMoved.connect(lambda _t: self._timer.start())
        ctx.recordingOpened.connect(lambda *_: self.refresh())
        ctx.channelsChanged.connect(lambda: self._timer.start())

    # ------------------------------------------------------------------ scène
    def _build_scene(self):
        gl = self._gl
        grid = gl.GLGridItem()
        grid.setSize(6, 6)
        grid.setSpacing(0.5, 0.5)
        grid.translate(0, 0, -1.2)
        self.gl.addItem(grid)
        for txt, pos in (("N", (0, 2.9, -1.2)), ("E", (2.9, 0, -1.2))):         # repère du monde
            try:
                self.gl.addItem(gl.GLTextItem(pos=pos, text=txt, color=(200, 200, 210, 255)))
            except Exception:       # noqa: BLE001
                pass
        self._north = gl.GLLinePlotItem(pos=np.array([[0, 0, -1.2], [0, 2.6, -1.2]], np.float32),
                                        color=(.9, .9, .95, .8), width=2, antialias=True)
        self.gl.addItem(self._north)
        v, f, col = _box_mesh(*BOX)
        self._mesh = gl.GLMeshItem(vertexes=v, faces=f, faceColors=col, smooth=False, drawEdges=True,
                                   edgeColor=(.8, .8, .9, .6))
        self._body = [self._mesh]
        for i, c in enumerate(_axis_rgba()):              # axes X, Y, Z du logger (rouge, vert, bleu)
            e = np.zeros((2, 3), np.float32)
            e[1, i] = (1.4, 1.0, 0.9)[i]
            self._body.append(gl.GLLinePlotItem(pos=e, color=c, width=3, antialias=True,
                                                glOptions="additive"))    # visibles à travers le modèle
        for it in self._body:
            self.gl.addItem(it)

    def _lit(self):
        if getattr(self, "_shader", None) is None:
            self._shader = lit_shader()
        return self._shader

    def _set_model(self, st):
        """Modèle importé (ou boîtier par défaut) ; refait seulement s'il a changé."""
        if self.gl is None:
            return
        md = model_of(st)
        key = None if md is None else (md["path"], repr(md["rot"]), md.get("color", MODEL_COLOR))
        if key == self._model_key:
            return
        gl = self._gl
        try:
            if md is None:
                v, f, col = _box_mesh(*BOX)
                item = gl.GLMeshItem(vertexes=v, faces=f, faceColors=col, smooth=False, drawEdges=True,
                                     edgeColor=(.8, .8, .9, .6))
            else:
                v, f = MD.read(md["path"])
                c = QColor(md.get("color", MODEL_COLOR))
                item = gl.GLMeshItem(meshdata=gl.MeshData(vertexes=MD.prepare(v, md["rot"]), faces=f),
                                     shader=self._lit(), color=(c.redF(), c.greenF(), c.blueF(), 1), smooth=False)
        except (OSError, ValueError) as e:
            self.info.setText(f"{tr('Modèle 3D illisible')} : {e}")
            st["model"] = None                      # boîtier par défaut
            return self._set_model(st)
        tr_ = self._mesh.transform() if self._mesh is not None else None
        if self._mesh is not None:
            self.gl.removeItem(self._mesh)
            self._body.remove(self._mesh)
        self._mesh = item
        if tr_ is not None:
            item.setTransform(tr_)
        self.gl.addItem(item)
        self._body.insert(0, item)
        self._model_key = key

    def _place(self, R):
        from PySide6.QtGui import QMatrix4x4
        m = QMatrix4x4(*[float(x) for x in np.r_[np.c_[R, np.zeros(3)], [[0, 0, 0, 1]]].ravel()])
        for it in self._body:
            it.setTransform(m)
            it.setVisible(True)

    # ------------------------------------------------------------------ mise à jour
    def refresh(self):
        app = APP
        if app is None or app.rec is None:
            self.info.setText(tr("Aucun enregistrement."))
            return
        st = S.ensure_defaults(app)
        self._set_model(st)
        if not S.configured(st):
            self.info.setText(tr("Accéléromètre introuvable : clic droit ▸ Réglages…"))
            return
        t = app.ctx.cursor
        if S.uses_gyro(st) and not S.fused_ready(app, st):
            if S.start_fusion(app, st) is not None and not self._poll.isActive():
                self._poll.start()
        R = S.matrix_at(app, st, t)
        if R is None:
            self.info.setText(tr("Pas de données à cet instant."))
            if self._body:
                for it in self._body:
                    it.setVisible(False)
            return
        if self._body:
            self._place(R)
            self._north.setVisible(bool(st.get("mag")))
        fused = bool(S.fused_ready(app, st))
        kind = S.heading_kind(st, fused)
        ang = O.compute(R[None], ("roll", "pitch", "heading", "tilt"), st.get("conv", "snoopy"),
                        rel_heading=bool((kind or "").startswith("yaw")))
        parts = [f"Roll {ang['roll'][0]:+.0f}°", f"{S.channel_name(st, 'pitch', fused)} {ang['pitch'][0]:+.0f}°"]
        if kind is not None:
            short = {"magnetic": "Heading", "yaw": "Relative yaw"}[kind]
            parts.append(f"{short} {ang['heading'][0]:{'+' if kind != 'magnetic' else ''}.0f}°")
        parts.append(f"Tilt {ang['tilt'][0]:.0f}°")
        j = S.job(app, st)
        if S.fused_ready(app, st):
            src = tr("fusion avec le gyroscope")
        elif j is not None and not j.error:
            src = f"{tr('fusion en cours')} : {100 * j.progress:.0f} %"
        else:
            src = tr("accéléromètre") + (" + " + tr("magnétomètre") if st.get("mag") else "")
        self.info.setText("   ".join(parts) + f"\n{src}")

    def _poll_fusion(self):
        app = APP
        if app is None or app.rec is None:
            self._poll.stop()
            return
        st = S.ensure_defaults(app)
        j = S.job(app, st)
        if j is None or j.done or j.error:
            self._poll.stop()
            if j is not None and j.error and j.error != "cancelled":
                app.message(f"{tr('Fusion impossible')} : {j.error}", 10000)
            elif S.fused_ready(app, st):
                S.update_angle_lanes(app, st)
                app.save_view()
                app.message(tr("Orientation calculée avec le gyroscope : voies d'angles mises à jour"), 8000)
        self.refresh()

    # ------------------------------------------------------------------ menu
    def _menu(self, pos):
        app = APP
        if app is None or app.rec is None:
            return
        st = S.ensure_defaults(app)
        m = QMenu(self)
        m.addAction(tr("Réglages…"), lambda: settings(app))
        self._model_menu(m.addMenu(tr("Modèle 3D")), model_of(st))
        if self.gl is not None:
            m.addAction(tr("Vue initiale"), lambda: self.gl.setCameraPosition(distance=6, elevation=22, azimuth=-60))
        m.exec(self.mapToGlobal(pos) if self.sender() is self else self.gl.mapToGlobal(pos))

    def _model_menu(self, sm, md):
        """Sous-menu « Modèle 3D », en trois parties titrées : le modèle affiché (un seul coché), son
        orientation, son apparence (grisées pour le boîtier)."""
        def title(text):
            if not sm.isEmpty():
                sm.addSeparator()
            head = QWidgetAction(sm)                     # (addSection : titre invisible avec le thème)
            lab = QLabel(text)
            lab.setStyleSheet(css("color:#7f88b5; font-weight:bold; padding:4px 12px 2px 12px;"))
            head.setDefaultWidget(lab)
            head.setEnabled(False)
            sm.addAction(head)

        def choice(text, on, slot=None):
            a = sm.addAction(text)
            a.setCheckable(True)
            a.setChecked(on)
            group.addAction(a)
            if slot is not None:
                a.triggered.connect(slot)

        path = md["path"] if md else None
        group = QActionGroup(sm)                         # un seul modèle à la fois
        title(tr("Modèle affiché"))
        choice(tr("Boîtier par défaut"), md is None, lambda: self.default_model())
        for name, label in MD.BUILTIN.items():
            choice(tr(label), path == MD.BUILTIN_PREFIX + name, lambda _=False, name=name: self.builtin_model(name))
        if md is not None and not MD.is_builtin(path):
            choice(os.path.basename(path), True)
        sm.addAction(tr("Importer un modèle (STL, OBJ)…"), self.import_model)
        if md is not None:                               # le fichier n'est pas supprimé
            sm.addAction(tr("Retirer le modèle (revenir au boîtier)"), self.default_model)
        n = len(sm.actions())
        title(tr("Orientation du modèle"))
        sm.addAction(tr("Orienter…"), self.orient_dialog)
        for ax in "xyz":
            sm.addAction(f"{tr('Tourner autour de')} {ax.upper()} +90°", lambda ax=ax: self.rotate_model(ax))
        sm.addAction(tr("Aligner sur ses axes (le plus long vers l'avant, le plus court vers le haut)"),
                     self.align_model)
        sm.addAction(tr("Orientation du fichier"), self.reset_rotation)
        title(tr("Apparence"))
        sm.addAction(tr("Couleur…"), self.color_model)
        for a in sm.actions()[n:]:
            if not isinstance(a, QWidgetAction):
                a.setEnabled(md is not None)

    # ------------------------------------------------------------------ modèle
    def builtin_model(self, name):
        """Modèle fourni, déjà orienté (X avant, Y gauche, Z haut) : aucune rotation au départ."""
        app = APP
        st = S.ensure_defaults(app)
        old = model_of(st)
        if old and old["path"] == MD.BUILTIN_PREFIX + name:
            return                                        # déjà affiché : son orientation est gardée
        self._store_model(app, st, {"path": MD.BUILTIN_PREFIX + name, "rot": np.eye(3).tolist(),
                                    "color": old.get("color", MODEL_COLOR) if old else MODEL_COLOR})

    def import_model(self):
        app = APP
        st = S.ensure_defaults(app)
        md = model_of(st)
        start = md["path"] if md and not MD.is_builtin(md["path"]) else (app.settings.value("model_dir", "") or "")
        p, _ = QFileDialog.getOpenFileName(self, tr("Importer un modèle 3D"), start,
                                           tr("Modèles 3D") + " (*.stl *.obj)")
        if not p:
            return
        try:
            v, f = MD.read(p)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Modèle 3D"), f"{p}\n\n{e}")
            return
        old = model_of(st)
        color = old.get("color", MODEL_COLOR) if old else MODEL_COLOR
        self._store_model(app, st, {"path": p, "rot": MD.principal_axes(v, f).tolist(), "color": color})
        app.settings.setValue("model_dir", os.path.dirname(p))
        app.message(f"{tr('Modèle 3D')} : {os.path.basename(p)} ({len(f)} {tr('faces')}) — "
                    + tr("aligné sur ses axes ; ajustez-le (clic droit ▸ Modèle 3D ▸ Orienter…)"), 10000)

    def rotate_model(self, axis):
        app = APP
        st = S.ensure_defaults(app)
        md = model_of(st)
        if md is None:
            return
        self._store_model(app, st, dict(md, rot=(MD.rot90(axis) @ np.asarray(md["rot"])).tolist()))

    def align_model(self):
        app = APP
        st = S.ensure_defaults(app)
        md = model_of(st)
        if md is None:
            return
        try:
            v, f = MD.read(md["path"])
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Modèle 3D"), f"{md['path']}\n\n{e}")
            return
        self._store_model(app, st, dict(md, rot=MD.principal_axes(v, f).tolist()))

    def reset_rotation(self):
        app = APP
        st = S.ensure_defaults(app)
        md = model_of(st)
        if md is not None:
            self._store_model(app, st, dict(md, rot=np.eye(3).tolist()))

    def color_model(self):
        app = APP
        st = S.ensure_defaults(app)
        md = model_of(st)
        if md is None:
            return
        c = QColorDialog.getColor(QColor(md.get("color", MODEL_COLOR)), self, tr("Couleur du modèle 3D"))
        if c.isValid():
            self._store_model(app, st, dict(md, color=c.name()))

    def orient_dialog(self):
        """Rotations libres (degrés) autour des axes X, Y, Z du logger, appliquées dans cet ordre à
        l'orientation actuelle ; aperçu immédiat, Annuler revient à l'orientation de départ."""
        app = APP
        st = S.ensure_defaults(app)
        md = model_of(st)
        if md is None:
            return
        base = np.asarray(md["rot"], np.float64)
        d = QDialog(self)
        d.setWindowTitle(tr("Orienter le modèle 3D"))
        lay = QFormLayout(d)
        lay.addRow(QLabel(tr("Axes du logger : X rouge (avant), Y vert, Z bleu (haut). "
                             "Rotations ajoutées à l'orientation actuelle.")))
        boxes = {}
        for ax in "xyz":
            b = QDoubleSpinBox(d)
            b.setRange(-180, 180)
            b.setDecimals(0)
            b.setSingleStep(5)
            b.setSuffix(" °")
            b.setWrapping(True)
            boxes[ax] = b
            lay.addRow(f"{tr('Autour de')} {ax.upper()}", b)

        def rot():
            R = base
            for ax in "xyz":
                R = MD.rot_deg(ax, boxes[ax].value()) @ R
            return R

        def preview():
            st["model"] = dict(md, rot=rot().tolist())
            self.refresh()
        for b in boxes.values():
            b.valueChanged.connect(preview)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=d)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addRow(bb)
        if d.exec():
            self._store_model(app, st, dict(md, rot=rot().tolist()))
        else:
            st["model"] = md
            self.refresh()

    def default_model(self):
        app = APP
        st = S.ensure_defaults(app)
        self._store_model(app, st, None)

    def _store_model(self, app, st, md):
        if md is None:
            st["model"] = None
        else:
            st["model"] = md
        app.settings.setValue("model", json.dumps(md) if md else "")      # proposé aux autres enregistrements
        app.save_view()
        self.refresh()


def model_of(st):
    """Modèle de l'enregistrement : le sien, sinon le dernier importé (autres enregistrements) ;
    None = boîtier par défaut."""
    md = st.get("model", "unset")
    if md == "unset":
        try:
            md = json.loads(APP.settings.value("model", "") or "null") if APP is not None else None
        except ValueError:
            md = None
    if md and not os.path.isfile(MD.file_of(md.get("path", ""))):
        return None
    return md or None


def settings(app):
    from .dialog import OrientationDialog
    if app.rec is None:
        return
    d = OrientationDialog(app, app.window)
    if d.exec():
        app.save_view()
        p = app.panel("OrientationPanel", show=True)
        if p is not None:
            p.refresh()
