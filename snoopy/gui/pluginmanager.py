"""Découverte, chargement et gestion des plugins (voir snoopy/plugin.py, docs/PLUGINS.md).

Sources, dans cet ordre :
  1. plugins fournis : snoopy/plugins/<nom>/ (liste BUILTIN, incluse dans la version autonome) ;
  2. dossier de l'utilisateur : %APPDATA%\\SnooPy\\plugins\\ (un .py ou un dossier par plugin),
     plus les dossiers de la variable d'environnement SNOOPY_PLUGIN_PATH (séparés par « ; ») ;
  3. paquets installés (pip) déclarant le groupe d'entry points « snoopy.plugins ».

Un plugin qui échoue (import, version d'API, activate) est isolé : ses déclarations sont
retirées, l'erreur est affichée dans Outils ▸ Gérer les plugins, SnooPy continue.
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys
import traceback
from dataclasses import dataclass, field

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout)

from .. import plugin as P
from .i18n import add_translations, tr

USER_PACKAGE = "snoopy_user_plugins"           # espace de noms des plugins de l'utilisateur


def user_plugin_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "SnooPy", "plugins")


def plugin_dirs() -> list[str]:
    dirs = [user_plugin_dir()]
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    old = os.path.join(base, "PySleep", "plugins")           # ancien nom du logiciel
    if os.path.isdir(old):
        dirs.append(old)
    extra = os.environ.get("SNOOPY_PLUGIN_PATH", "")
    dirs += [d for d in extra.split(os.pathsep) if d.strip()]
    return dirs


SKIP_DIRS = {"tests", "test", "docs", "doc", ".github", "__pycache__", ".git"}
NOT_PLUGINS = {"conftest.py", "setup.py", "noxfile.py"}      # fichiers d'un dépôt de plugins


def zip_plugins(zip_path: str) -> dict[str, str]:
    """Plugins contenus dans un .zip -> {nom: préfixe dans l'archive}. Un plugin = un dossier
    avec __init__.py ou un fichier .py, à la racine de l'archive ou dans UN dossier englobant
    (archive d'un dépôt GitHub : « snoopy.plugin-main/<plugin>/… »). ValueError si l'archive
    contient un chemin dangereux (absolu, « .. »)."""
    import zipfile
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
    for n in names:
        parts = n.replace("\\", "/").split("/")
        if n.startswith(("/", "\\")) or ":" in parts[0] or ".." in parts:
            raise ValueError(f"chemin refusé dans l'archive : {n}")

    def found(prefix):
        out = {}
        for n in names:
            rest = n[len(prefix):] if n.startswith(prefix) else None
            if not rest:
                continue
            parts = rest.split("/")
            if len(parts) == 1 and parts[0].endswith(".py") and parts[0] != "__init__.py" \
                    and parts[0] not in NOT_PLUGINS and not parts[0].startswith(("test_", "_")):
                out[parts[0][:-3]] = prefix + parts[0]
            elif len(parts) == 2 and parts[1] == "__init__.py" and parts[0] not in SKIP_DIRS \
                    and not parts[0].startswith(("_", ".")):
                out[parts[0]] = prefix + parts[0] + "/"
        return out

    plugins = found("")
    if not plugins:
        tops = {n.split("/")[0] for n in names if "/" in n}
        if len(tops) == 1:
            plugins = found(tops.pop() + "/")
    return plugins


def install_zip(zip_path: str, dest: str | None = None, only=None) -> tuple[list[str], list[str]]:
    """Installe les plugins d'un .zip dans le dossier des plugins de l'utilisateur.
    only : noms à installer (défaut : tous). Une version déjà installée est déplacée dans
    « plugins_backup\\<nom>_<date> » (jamais supprimée). -> (installés, remplacés)."""
    import shutil
    import tempfile
    import time
    import zipfile
    dest = dest or user_plugin_dir()
    os.makedirs(dest, exist_ok=True)
    plugins = zip_plugins(zip_path)
    if only is not None:
        plugins = {k: v for k, v in plugins.items() if k in set(only)}
    if not plugins:
        raise ValueError("aucun plugin dans l'archive (dossier avec __init__.py, ou fichier .py)")
    backup = os.path.join(os.path.dirname(dest), "plugins_backup")
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    installed, replaced = [], []
    with zipfile.ZipFile(zip_path) as z, tempfile.TemporaryDirectory(dir=os.path.dirname(dest)) as tmp:
        for name, prefix in sorted(plugins.items()):
            is_dir = prefix.endswith("/")
            target = os.path.join(dest, name if is_dir else name + ".py")
            stage = os.path.join(tmp, name)
            if is_dir:
                for n in z.namelist():
                    if n.startswith(prefix) and not n.endswith("/") and "__pycache__" not in n:
                        out = os.path.join(stage, *n[len(prefix):].split("/"))
                        os.makedirs(os.path.dirname(out), exist_ok=True)
                        with z.open(n) as src, open(out, "wb") as f:
                            shutil.copyfileobj(src, f)
            else:
                os.makedirs(stage, exist_ok=True)
                stage = os.path.join(stage, name + ".py")
                with z.open(prefix) as src, open(stage, "wb") as f:
                    shutil.copyfileobj(src, f)
            others = [p for p in (os.path.join(dest, name), os.path.join(dest, name + ".py")) if os.path.exists(p)]
            for p in others:                         # ancienne version (dossier ou fichier) mise de côté
                os.makedirs(backup, exist_ok=True)
                base, ext = os.path.splitext(os.path.basename(p))
                shutil.move(p, os.path.join(backup, f"{base}_{stamp}{ext}"))
            if others:
                replaced.append(name)
            shutil.move(stage, target)
            installed.append(name)
    return installed, replaced


def installed_dirs() -> list[str]:
    """Dossiers où SnooPy INSTALLE les plugins (pas ceux de SNOOPY_PLUGIN_PATH : dossiers de développement)."""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return [user_plugin_dir(), os.path.join(base, "PySleep", "plugins")]


def uninstall_plugin(path: str, allowed: list[str] | None = None) -> str:
    """Désinstalle un plugin installé (dossier ou .py d'un des dossiers d'installation) : il est DÉPLACÉ
    dans « plugins_backup\\<nom>_<date>_uninstalled » (récupérable, jamais supprimé). Prend effet au
    prochain démarrage. Refusé pour un plugin fourni, d'un paquet ou d'un dossier de développement.
    -> chemin de la copie gardée."""
    import shutil
    import time
    path = os.path.abspath(path)
    parent = os.path.normcase(os.path.dirname(path))
    if not any(parent == os.path.normcase(os.path.abspath(d)) for d in (allowed or installed_dirs())) \
            or not os.path.exists(path):
        raise ValueError(f"pas un plugin installé dans le dossier des plugins : {path}")
    backup = os.path.join(os.path.dirname(os.path.dirname(path)), "plugins_backup")
    os.makedirs(backup, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(path))
    out = os.path.join(backup, f"{base}_{time.strftime('%Y-%m-%d_%H-%M-%S')}_uninstalled{ext}")
    shutil.move(path, out)
    return out


@dataclass
class PluginInfo:
    id: str
    name: str = ""
    version: str = ""
    author: str = ""
    description: str = ""
    source: str = ""            # builtin | user | package
    path: str = ""
    state: str = "active"       # active | disabled | error | incompatible
    error: str = ""
    instance: object = None
    api: object = None
    actions: list = field(default_factory=list)
    kinds: list = field(default_factory=list)       # types (P.KINDS) ; plugin inactif : derniers connus


class PluginManager:
    def __init__(self, ctx, window=None):
        self.ctx, self.window = ctx, window
        self.actions: list[P.Action] = []
        self.panels: list[type] = []
        self.menus: list[P.MenuDef] = []
        self.infos: list[PluginInfo] = []
        self._shortcuts: list[QAction] = []

    # ------------------------------------------------------------------ découverte
    def discover(self):
        """[(source, chemin, fonction d'import)] — l'import est fait par load_all."""
        from .. import plugins as builtin
        found = [("builtin", f"snoopy.plugins.{n}",
                  lambda n=n: importlib.import_module(f"snoopy.plugins.{n}")) for n in builtin.BUILTIN]
        for d in plugin_dirs():
            if not os.path.isdir(d):
                continue
            for name in sorted(os.listdir(d)):
                path = os.path.join(d, name)
                if name.startswith(("_", ".")) or name in SKIP_DIRS or name in NOT_PLUGINS \
                        or name.startswith("test_"):
                    continue                 # dossier de développement : tests, conftest, setup…
                if name.endswith(".py") and os.path.isfile(path):
                    found.append(("user", path, lambda path=path: _import_path(path)))
                elif os.path.isfile(os.path.join(path, "__init__.py")):
                    found.append(("user", path, lambda path=path: _import_path(path)))
        try:
            from importlib.metadata import entry_points
            for ep in entry_points(group="snoopy.plugins"):
                found.append(("package", ep.value, ep.load))
        except Exception:       # noqa: BLE001
            pass
        return found

    # ------------------------------------------------------------------ chargement
    def load_all(self, disabled: set[str] | None = None):
        if disabled is None:
            disabled = set(QSettings("SnooPy", "SnooPy").value("plugins/disabled", [], type=list) or [])
        for source, path, load in self.discover():
            try:
                obj = load()
                classes = _plugin_classes(obj)
                if not classes:
                    raise ImportError(tr("aucune classe dérivée de snoopy.plugin.Plugin"))
            except Exception:       # noqa: BLE001
                name = os.path.splitext(os.path.basename(path.rstrip("\\/")))[0]
                self.infos.append(PluginInfo(id=name, name=name, source=source, path=path, state="error",
                                             error=traceback.format_exc()))
                continue
            for cls in classes:
                self._activate(cls, source, path, disabled)
        self._check_requires()

    def _check_requires(self):
        """Plugins dont un plugin requis (Plugin.requires) n'est pas actif : retirés (en boucle,
        une dépendance retirée peut en entraîner d'autres)."""
        changed = True
        while changed:
            changed = False
            active = {i.id for i in self.infos if i.state == "active"}
            for i in self.infos:
                if i.state != "active":
                    continue
                missing = [r for r in getattr(i.instance, "requires", ()) or () if r not in active]
                if missing:
                    i.state = "error"
                    i.error = tr("nécessite le(s) plugin(s)") + " : " + ", ".join(missing)
                    if i.api is not None:
                        self._rollback(i.api)
                    i.instance, i.actions = None, []
                    changed = True

    def _activate(self, cls, source, path, disabled):
        pid = cls.id or cls.__module__.rsplit(".", 1)[-1]
        info = PluginInfo(id=pid, name=cls.name or pid, version=str(cls.version), author=cls.author,
                          description=cls.description, source=source, path=path)
        self.infos.append(info)
        if any(i.id == pid and i is not info and i.state == "active" for i in self.infos):
            info.state, info.error = "error", tr("identifiant déjà utilisé par un autre plugin")
            return
        if int(getattr(cls, "api", 1)) > P.API_VERSION:
            info.state = "incompatible"
            info.error = (tr("écrit pour l'API") + f" {cls.api} ; SnooPy : {P.API_VERSION}. "
                          + tr("Mettre SnooPy à jour."))
            return
        if pid in disabled:
            info.state = "disabled"
            info.kinds = list(QSettings("SnooPy", "SnooPy").value(f"plugins/kinds/{pid}", [], type=list) or [])
            return
        api = None
        try:
            inst = cls()
            inst.id = pid
            api = P.PluginAPI(self, inst)
            add_translations(getattr(inst, "translations", None))
            inst.activate(api)
            info.instance, info.api = inst, api
            info.actions = list(api._reg.actions)
            info.kinds = list(api._reg.kinds)
            st, key = QSettings("SnooPy", "SnooPy"), f"plugins/kinds/{pid}"
            if list(st.value(key, [], type=list) or []) != info.kinds:
                st.setValue(key, info.kinds)          # retrouvés quand le plugin est désactivé
        except Exception:       # noqa: BLE001
            info.state, info.error = "error", traceback.format_exc()
            if api is not None:
                self._rollback(api)

    def _rollback(self, api):
        r = api._reg
        self.actions = [a for a in self.actions if a not in r.actions]
        self.panels = [c for c in self.panels if c not in r.panels]
        self.menus = [m for m in self.menus if m not in r.menus]
        for undo in r.undo:
            try:
                undo()
            except Exception:       # noqa: BLE001
                pass

    # ------------------------------------------------------------------ menus
    def api_for(self, plugin_id):
        info = next((i for i in self.infos if i.id == plugin_id and i.instance is not None), None)
        return P.PluginAPI(self, info.instance) if info else None

    def actions_for(self, menu: str) -> list[P.Action]:
        return [a for a in self.actions if a.menu == menu]

    def fill_menu(self, m, menu: str, separator=True, actions=None):
        """Ajoute au menu Qt `m` les actions des plugins pour cet emplacement (ou `actions`) ;
        renvoie les paires (QAction, Action) (voir refresh, pour un menu construit une seule fois)."""
        acts = self.actions_for(menu) if actions is None else actions
        if acts and separator and not m.isEmpty():
            m.addSeparator()
        pairs = []
        for a in acts:
            label = tr(a.label) + (f"\t{a.shortcut}" if a.shortcut else "")
            q = m.addAction(label, lambda a=a: self.run(a))
            if a.tooltip:
                q.setToolTip(tr(a.tooltip))
            pairs.append((q, a))
        if acts:
            m.setToolTipsVisible(True)
        self.refresh(pairs)
        return pairs

    def tool_sections(self) -> tuple[dict, list]:
        """Menu Outils : (outils des plugins fournis par partie {catégorie: [Action]}, dans l'ordre
        de CATEGORIES ; outils des plugins ajoutés [Action], partie « Plugins »)."""
        info = {i.id: i for i in self.infos if i.instance is not None}
        parts, added = {c: [] for c in P.CATEGORIES}, []
        for a in self.actions_for(P.Menu.TOOLS):
            i = info[a.plugin]
            c = getattr(i.instance, "category", "other")
            (added if i.source != "builtin" else parts[c if c in parts else "other"]).append(a)
        return {c: acts for c, acts in parts.items() if acts}, added

    def refresh(self, pairs):
        """Grise les actions dont la condition (needs) n'est pas remplie."""
        for q, a in pairs:
            api = self.api_for(a.plugin)
            q.setEnabled(api is not None and self._enabled(a, api))

    def _enabled(self, a, api):
        try:
            return bool(P.NEEDS[a.needs](api))
        except Exception:       # noqa: BLE001
            return False

    def install_menus(self, menubar, before):
        """Menus principaux des plugins (add_menu), insérés avant l'action `before` (Outils)."""
        from PySide6.QtWidgets import QMenu
        for md in self.menus:
            m = QMenu(tr(md.title), menubar)
            m.aboutToShow.connect(lambda m=m, md=md: self._fill_own_menu(m, md))
            menubar.insertMenu(before, m)

    def _fill_own_menu(self, m, md):
        m.clear()
        api = self.api_for(md.plugin)
        if api is None:
            return
        try:
            md.fill(api, m)
        except Exception:       # noqa: BLE001
            m.addAction(tr("Erreur du plugin")).setEnabled(False)
            traceback.print_exc()

    def install_shortcuts(self, window):
        """Raccourcis clavier des actions (actifs même menu fermé)."""
        for a in self.actions:
            if not a.shortcut:
                continue
            q = QAction(window)
            q.setShortcut(QKeySequence(a.shortcut))
            q.triggered.connect(lambda _=False, a=a: self.run(a, check=True))
            window.addAction(q)
            self._shortcuts.append(q)

    def run(self, a: P.Action, check=False):
        api = self.api_for(a.plugin)
        if api is None or (check and not self._enabled(a, api)):
            return
        try:
            a.callback(api)
        except Exception:       # noqa: BLE001
            info = next((i for i in self.infos if i.id == a.plugin), None)
            name = info.name if info else a.plugin
            box = QMessageBox(QMessageBox.Warning, tr("Erreur du plugin"),
                              f"{tr('Le plugin')} « {name} » : {tr(a.label)}", parent=self.window)
            box.setDetailedText(traceback.format_exc())
            box.exec()


# ---------------------------------------------------------------------------
def _import_path(path: str):
    """Importe un plugin de l'utilisateur (fichier .py ou dossier avec __init__.py) sous
    snoopy_user_plugins.<nom> (imports relatifs possibles dans un dossier)."""
    if USER_PACKAGE not in sys.modules:
        import types
        pkg = types.ModuleType(USER_PACKAGE)
        pkg.__path__ = []
        sys.modules[USER_PACKAGE] = pkg
    path = path.rstrip("\\/")
    is_pkg = os.path.isdir(path)
    name = os.path.splitext(os.path.basename(path))[0]
    full = f"{USER_PACKAGE}.{name}"
    if is_pkg:
        spec = importlib.util.spec_from_file_location(full, os.path.join(path, "__init__.py"),
                                                      submodule_search_locations=[path])
    else:
        spec = importlib.util.spec_from_file_location(full, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:
        sys.modules.pop(full, None)
        raise
    return mod


def _plugin_classes(obj) -> list[type]:
    """Classes de plugin d'un module (définies dans ce module ou son paquet), ou la classe
    elle-même (entry point)."""
    if isinstance(obj, type):
        return [obj] if issubclass(obj, P.Plugin) and obj is not P.Plugin else []
    explicit = getattr(obj, "PLUGINS", None)
    if explicit:
        return list(explicit)
    base = obj.__name__
    return [v for v in vars(obj).values()
            if isinstance(v, type) and issubclass(v, P.Plugin) and v is not P.Plugin
            and (v.__module__ == base or v.__module__.startswith(base + "."))]


# ---------------------------------------------------------------------------
class PluginDialog(QDialog):
    """Outils ▸ Gérer les plugins : liste, activation (au prochain démarrage), erreurs, dossier."""
    STATE = {"active": "actif", "disabled": "désactivé", "error": "erreur", "incompatible": "incompatible"}
    SOURCE = {"builtin": "fourni", "user": "utilisateur", "package": "paquet"}
    KIND = {"import": "Import", "export": "Export", "process": "Traitement de voie", "analysis": "Analyse",
            "tool": "Outil", "menu": "Menu", "panel": "Panneau", "reader": "Lecteur"}

    def __init__(self, manager: PluginManager, parent=None):
        super().__init__(parent)
        self.m = manager
        self.setWindowTitle(tr("Plugins"))
        self.resize(820, 520)
        st = QSettings("SnooPy", "SnooPy")
        self._disabled0 = set(st.value("plugins/disabled", [], type=list) or [])
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Type") + " :"))
        self.kind_box = QComboBox()
        self.kind_box.addItem(tr("Tous"), "")
        present = {k for i in manager.infos for k in i.kinds}
        for k in P.KINDS:
            if k in present:
                self.kind_box.addItem(tr(self.KIND[k]), k)
        row.addWidget(self.kind_box)
        self.search = QLineEdit(placeholderText=tr("Rechercher…"), clearButtonEnabled=True)
        row.addWidget(self.search, 1)
        lay.addLayout(row)
        self.table = QTableWidget(len(manager.infos), 6)
        self.table.setHorizontalHeaderLabels([tr("Actif"), tr("Plugin"), tr("Type"), tr("Version"),
                                              tr("Source"), tr("Statut")])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        for r, i in enumerate(manager.infos):
            c = QTableWidgetItem()
            c.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            c.setCheckState(Qt.Unchecked if i.id in self._disabled0 else Qt.Checked)
            self.table.setItem(r, 0, c)
            for k, v in enumerate((tr(i.name), self.kinds_text(i), i.version,
                                   tr(self.SOURCE.get(i.source, i.source)),
                                   tr(self.STATE.get(i.state, i.state))), start=1):
                self.table.setItem(r, k, QTableWidgetItem(v))
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        for k in (0, 2, 3, 4, 5):
            h.setSectionResizeMode(k, QHeaderView.ResizeToContents)
        self.kind_box.currentIndexChanged.connect(self._filter)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.table, 2)
        self.detail = QTextEdit(readOnly=True)
        lay.addWidget(self.detail, 1)
        self.table.currentCellChanged.connect(lambda r, *_: self._show(r))
        lay.addWidget(QLabel(tr("Activer / désactiver un plugin prend effet au prochain démarrage de SnooPy.")))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b = QPushButton(tr("Ouvrir le dossier des plugins"))
        b.clicked.connect(self._open_dir)
        bb.addButton(b, QDialogButtonBox.ActionRole)
        b = QPushButton(tr("Installer un plugin (.zip)…"))
        b.clicked.connect(self._install_zip)
        bb.addButton(b, QDialogButtonBox.ActionRole)
        self.uninstall_btn = QPushButton(tr("Désinstaller"))
        self.uninstall_btn.setToolTip(tr("Retire le plugin choisi (il est gardé dans plugins_backup) ; "
                                         "prend effet au prochain démarrage"))
        self.uninstall_btn.clicked.connect(self._uninstall)
        self.uninstall_btn.setEnabled(False)
        bb.addButton(self.uninstall_btn, QDialogButtonBox.ActionRole)
        self._removed: set[int] = set()
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if manager.infos:
            self.table.selectRow(0)
            self._show(0)

    def kinds_text(self, i) -> str:
        return ", ".join(tr(self.KIND.get(k, k)) for k in i.kinds) or "—"

    def _filter(self, *_):
        kind, text = self.kind_box.currentData(), self.search.text().strip().lower()
        for r, i in enumerate(self.m.infos):
            hay = " ".join((tr(i.name), i.id, tr(i.description or ""), self.kinds_text(i))).lower()
            self.table.setRowHidden(r, bool(kind and kind not in i.kinds) or bool(text and text not in hay))

    def _show(self, r):
        if not 0 <= r < len(self.m.infos):
            return
        i = self.m.infos[r]
        self.uninstall_btn.setEnabled(self._can_uninstall(r))
        lines = [f"<b>{i.name}</b> {i.version}" + (f" — {i.author}" if i.author else ""),
                 tr(i.description) if i.description else "", f"<small>{tr('Identifiant')} : {i.id}<br>{i.path}</small>"]
        if i.actions:
            lines.append(tr("Ajoute") + " : " + ", ".join(tr(a.label) for a in i.actions))
        html = "<br>".join(x for x in lines if x)
        if i.error:
            from html import escape
            html += f"<pre style='color:#c33'>{escape(i.error)}</pre>"
        self.detail.setHtml(html)

    def _can_uninstall(self, r) -> bool:
        if not 0 <= r < len(self.m.infos) or r in self._removed:
            return False
        i = self.m.infos[r]
        parent = os.path.normcase(os.path.dirname(os.path.abspath(i.path))) if i.path else ""
        return i.source == "user" and any(parent == os.path.normcase(os.path.abspath(d)) for d in installed_dirs())

    def _uninstall(self):
        r = self.table.currentRow()
        if not self._can_uninstall(r):
            return
        i = self.m.infos[r]
        if QMessageBox.question(self, tr("Plugins"), tr("Désinstaller le plugin") + f" « {tr(i.name)} » "
                                f"({i.version}) ?\n\n{i.path}\n\n"
                                + tr("Il est déplacé dans plugins_backup (récupérable). "
                                     "Prend effet au prochain démarrage.")) != QMessageBox.Yes:
            return
        try:
            kept = uninstall_plugin(i.path)
        except Exception as e:                       # noqa: BLE001  (fichier ouvert, droits…)
            QMessageBox.warning(self, tr("Plugins"), f"{tr('Désinstallation impossible')} :\n{e}")
            return
        self._removed.add(r)
        self.table.item(r, 5).setText(tr("désinstallé (au prochain démarrage)"))
        self.uninstall_btn.setEnabled(False)
        QMessageBox.information(self, tr("Plugins"), tr("Désinstallé ; copie gardée") + f" :\n{kept}\n\n"
                                + tr("Les changements prendront effet au prochain démarrage."))

    def _open_dir(self):
        d = user_plugin_dir()
        os.makedirs(d, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(d))

    def _install_zip(self):
        from PySide6.QtWidgets import QFileDialog, QInputDialog
        st = QSettings("SnooPy", "SnooPy")
        path, _ = QFileDialog.getOpenFileName(self, tr("Installer un plugin (.zip)…"),
                                              st.value("plugins/zip_dir", os.path.expanduser("~")),
                                              tr("Archive de plugin") + " (*.zip)")
        if not path:
            return
        st.setValue("plugins/zip_dir", os.path.dirname(path))
        try:
            found = sorted(zip_plugins(path))
        except Exception as e:                       # noqa: BLE001  (archive illisible ou dangereuse)
            QMessageBox.warning(self, tr("Plugins"), f"{tr('Archive refusée')} :\n{e}")
            return
        if not found:
            QMessageBox.warning(self, tr("Plugins"), tr("Aucun plugin dans cette archive (dossier avec "
                                                        "__init__.py, ou fichier .py)."))
            return
        only = found
        if len(found) > 1:                           # archive d'un dépôt entier : choisir
            all_ = tr("Tous") + f" ({len(found)})"
            pick, ok = QInputDialog.getItem(self, tr("Installer un plugin (.zip)…"),
                                            tr("Plugin à installer :"), [all_] + found, 0, False)
            if not ok:
                return
            only = found if pick == all_ else [pick]
        dest = user_plugin_dir()
        present = [n for n in only if os.path.exists(os.path.join(dest, n)) or
                   os.path.exists(os.path.join(dest, n + ".py"))]
        if present and QMessageBox.question(
                self, tr("Plugins"), tr("Déjà installé(s), à remplacer (l'ancienne version est gardée dans "
                                        "plugins_backup)") + " :\n" + ", ".join(present)) != QMessageBox.Yes:
            return
        try:
            done, _replaced = install_zip(path, dest, only)
        except Exception as e:                       # noqa: BLE001
            QMessageBox.warning(self, tr("Plugins"), f"{tr('Installation impossible')} :\n{e}")
            return
        QMessageBox.information(self, tr("Plugins"), tr("Installé(s)") + " : " + ", ".join(done) + "\n\n"
                                + tr("Les changements prendront effet au prochain démarrage."))

    def accept(self):
        disabled = {i.id for r, i in enumerate(self.m.infos) if self.table.item(r, 0).checkState() != Qt.Checked}
        if disabled != self._disabled0:
            QSettings("SnooPy", "SnooPy").setValue("plugins/disabled", sorted(disabled))
            QMessageBox.information(self, tr("Plugins"), tr("Les changements prendront effet au prochain démarrage."))
        super().accept()
