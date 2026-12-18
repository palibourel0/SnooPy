"""Modèle d'affichage : des bandes (Lane) empilées verticalement, chacune
contenant une ou plusieurs traces (Trace) partageant la même échelle.

* bande simple     : 1 trace = 1 voie brute
* bande dérivée    : 1 trace = voie dérivée (A−B, ‖x,y,z‖, moyenne...)
* bande superposée : plusieurs traces sur le même axe
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import count

import numpy as np

from ..core.derived import channel_key, channel_problem

GROUP_COLORS = ["#7aa2f7", "#9ece6a", "#e0af68", "#f7768e", "#bb9af7", "#2ac3de", "#73daca", "#c0caf5"]
DERIVED_COLOR = "#ff9e64"     # voie combinant PLUSIEURS groupes d'acquisition
OVERLAY_COLORS = ["#7aa2f7", "#f7768e", "#9ece6a", "#e0af68", "#bb9af7", "#2ac3de", "#ff9e64", "#c0caf5"]
# axes X, Y, Z : MÊME code partout (voies superposées, vues 3D, graphes de calibration) : RGB = XYZ
# (2026-12-11, utilisateur) : X rouge, Y vert, Z bleu
AXIS_COLORS = {"x": "#f7768e", "y": "#9ece6a", "z": "#7aa2f7"}
_AXIS_RE = re.compile(r"(?:^|[^a-z0-9])(?:acc\w*?|mag\w*?|gyr\w*?)?[ _.-]?([xyz])(?![a-z0-9])", re.I)


def axis_of(name: str):
    """Axe d'une voie d'après son nom (« AccX », « Acc X Onboard », « mag_y », « GyrZ cal », « X ») :
    « x », « y », « z », ou None (aucun axe, ou plusieurs : ‖AccX, AccY, AccZ‖)."""
    found = {m.lower() for m in _AXIS_RE.findall(str(name or ""))}
    return found.pop() if len(found) == 1 else None


def overlay_colors(names) -> list:
    """Couleurs des traces d'une superposition : celle de leur axe (X rouge, Y vert, Z bleu) si
    chaque trace a un axe différent reconnu ; les autres traces (et toutes, si deux traces ont le
    même axe : AccX + MagX) : palette SANS les couleurs d'axes, pour ne pas faire croire à un axe."""
    axes = [axis_of(n) for n in names]
    known = [a for a in axes if a]
    use_axes = len(known) == len(set(known)) and known
    rest = [c for c in OVERLAY_COLORS if not known or c not in AXIS_COLORS.values()]
    out, k = [], 0
    for a in axes:
        if use_axes and a:
            out.append(AXIS_COLORS[a])
        else:
            out.append(rest[k % len(rest)])
            k += 1
    return out


# voie « toutes les bandes » (aires empilées) : des basses vers les hautes fréquences
BAND_COLORS = ["#3d59a1", "#2ac3de", "#9ece6a", "#e0af68", "#ff9e64", "#f7768e", "#bb9af7", "#c0caf5"]
STACK_MODES = ("stack", "stackpct")     # aires empilées : puissance / % du total
_ids = count()


@dataclass(eq=False)
class Trace:
    channel: object                 # Channel (brut ou dérivé)
    spec: dict                      # description sérialisable
    color: str = "#c0caf5"
    user_color: bool = False        # couleur choisie par l'utilisateur (gardée telle quelle)
    uid: int = field(default_factory=lambda: next(_ids))

    @property
    def name(self):
        return self.channel.name


@dataclass(eq=False)
class Lane:
    traces: list
    name: str = ""
    visible: bool = True
    amp: float = 0.0                # demi-hauteur de bande, unités physiques (0 = à calculer)
    base: float = 0.0               # valeur au centre de la bande
    clip: bool | None = None        # None = réglage global
    user: bool = False              # créée par l'utilisateur (supprimable)
    auto: bool = False              # échelle provisoire (à recalculer quand la pyramide est prête)
    gain: float = 1.0               # zoom d'amplitude (+ / -) par rapport à la plage définie
    mode: str = "line"              # line | map (carte d'intensité) | tf (temps-fréquence)
    #                                 | stack / stackpct (traces en aires empilées : valeurs / % du total)
    height: float = 1.0             # hauteur relative de la bande
    tf: dict | None = None          # réglages temps-fréquence
    user_named: bool = False        # nom choisi par l'utilisateur (non écrasé par les traitements)
    group: str | None = None        # groupe d'affichage
    cmap: str = "inferno"           # palette de la carte d'intensité
    amp_unit: str | None = None     # préfixe d'affichage : "auto" / "µ" / "m" / "" / "k" ; None = défaut de l'unité
    uid: int = field(default_factory=lambda: next(_ids))

    @property
    def range(self) -> tuple[float, float]:
        """Plage affichée effective (min, max) en unités physiques."""
        a = (self.amp if self.amp > 0 else 1.0) / (self.gain or 1.0)
        return self.base - a, self.base + a

    def set_range(self, lo: float, hi: float):
        if hi < lo:
            lo, hi = hi, lo
        self.base = (lo + hi) / 2
        self.amp = max((hi - lo) / 2, 1e-30)
        self.gain = 1.0
        self.auto = False

    @property
    def color(self):
        return self.traces[0].color if self.traces else "#c0caf5"

    @property
    def unit(self):
        u = {t.channel.unit for t in self.traces}
        return u.pop() if len(u) == 1 else ""

    @property
    def fs(self):
        return max(t.channel.fs for t in self.traces)

    @property
    def kind(self):
        if len(self.traces) > 1:
            return "overlay"
        return "derived" if self.traces[0].spec["op"] != "ch" else "raw"


def init_group_colors(rec):
    """Couleur de chaque groupe d'acquisition : choisie par l'utilisateur (mémorisée par
    nom de groupe, donc identique d'un enregistrement à l'autre) ou palette par défaut."""
    from PySide6.QtCore import QSettings
    st = QSettings("SnooPy", "SnooPy")
    for gi, g in enumerate(rec.groups):
        if not getattr(g, "color", None):
            g.color = st.value(f"group_color/{g.name}", "") or GROUP_COLORS[gi % len(GROUP_COLORS)]


def set_group_color(ctx, group, color):
    """Nouvelle couleur d'un groupe d'acquisition : voies brutes, liste, navigateur."""
    from PySide6.QtCore import QSettings
    group.color = color
    QSettings("SnooPy", "SnooPy").setValue(f"group_color/{group.name}", color)
    for l in ctx.lanes:
        if l.kind != "overlay" and len(l.traces) == 1 and not l.traces[0].user_color:
            l.traces[0].color = spec_color(l.traces[0].spec, ctx.factory, ctx.rec)
    ctx.channelsChanged.emit()
    ctx.settingsChanged.emit()                   # navigateur (lignes des groupes)


def spec_sources(spec) -> list[str]:
    """Clés des voies brutes utilisées par une spec (filtres et combinaisons compris)."""
    if spec.get("op") == "ch":
        return [spec["key"]]
    out = []
    for a in spec.get("args", []):
        out += spec_sources(a)
    return out


def spec_groups(spec, factory) -> list:
    groups = []
    for k in spec_sources(spec):
        ch = factory.raw_channel(k) if factory is not None else None
        if ch is not None and all(ch.group is not g for g in groups):
            groups.append(ch.group)
    return groups


def spec_color(spec, factory, rec=None) -> str:
    """Couleur d'une voie : celle de son groupe d'acquisition d'ORIGINE, même filtrée ou
    transformée (bande, TF, D1−D2 dans un même groupe...) ; « traitement » seulement si
    elle combine plusieurs groupes d'acquisition."""
    groups = spec_groups(spec, factory)
    if len(groups) == 1:
        return acq_color(groups[0], rec if rec is not None else getattr(factory, "rec", None))
    return DERIVED_COLOR


def trace_color(groups, lane, t) -> str:
    """Couleur affichée d'une trace : celle choisie par l'utilisateur ; sinon celle du
    groupe d'AFFICHAGE si la voie en fait partie (voie simple) ; sinon celle de son
    groupe d'acquisition (ou de la superposition)."""
    if t.user_color or not lane.group or len(lane.traces) != 1:
        return t.color
    g = next((g for g in groups or [] if g.name == lane.group), None)
    return g.color if g is not None and g.color else t.color


def acq_color(group, rec=None) -> str:
    """Couleur d'un groupe d'acquisition (même code partout : voies, navigateur, infos)."""
    if getattr(group, "color", None):
        return group.color
    groups = getattr(rec, "groups", None) or []
    gi = next((i for i, g in enumerate(groups) if g is group), None)
    if gi is None:
        gi = next((i for i, g in enumerate(groups) if g.name == getattr(group, "name", None)), None)
    if gi is None:
        return DERIVED_COLOR                          # voie calculée (combinaison de groupes)
    return GROUP_COLORS[gi % len(GROUP_COLORS)]


def build_lanes(rec) -> list[Lane]:
    out = []
    init_group_colors(rec)
    for gi, g in enumerate(rec.groups):
        for c in g.channels:
            col = acq_color(g, rec)
            out.append(Lane([Trace(c, {"op": "ch", "key": channel_key(c)}, col)], c.name))
    return out


RAW_BOUNDS = {"int16": (-32768, 32767), "uint16": (0, 65535), "int24": (-2 ** 23, 2 ** 23 - 1),
              "uint24": (0, 2 ** 24 - 1), "int32": (-2 ** 31, 2 ** 31 - 1), "uint32": (0, 2 ** 32 - 1)}


def acquisition_range(channel) -> tuple[float, float] | None:
    """Plage d'acquisition (pleine échelle du convertisseur) en unités physiques.
    Voies traitées : même étendue, centrée sur 0 ; angles : ±180° / ±90°."""
    spec = getattr(channel, "spec", None)
    if spec is not None:
        op = spec["op"]
        if op == "roll":
            return -180.0, 180.0
        if op == "pitch":
            return -90.0, 90.0
        if op == "imucal" and float(spec.get("p", {}).get("norm", 0) or 0) > 0:   # voie calibrée : ±1,5 × norme
            n = 1.5 * float(spec["p"]["norm"])
            return -n, n
        if op in ("xrate", "ipi"):               # taux / intervalle : échelle automatique
            return None
        if op == "instfreq":                     # fréquence instantanée : la bande du filtre (Hz)
            inner = spec["args"][0]
            p = inner.get("p", {}) if inner.get("op") == "filter" else {}
            if p.get("type") == "bp":
                return float(p["f1"]), float(p["f2"])
            return 0.0, channel.fs / 2
        ops = getattr(channel.group, "operands", [])
        if not ops:
            return None
        r = acquisition_range(ops[0])
        if r is None:
            return None
        if op in ("filter", "dcremove", "diff", "grpmean", "grpmedian"):
            h = (r[1] - r[0]) / 2
            return -h, h
        if op in ("hilbert", "rms", "abs", "norm"):
            return 0.0, (r[1] - r[0]) / 2
        return r
    b = RAW_BOUNDS.get(channel.group.dtype)
    if b is None:
        return None
    lo, hi = b[0] * channel.scale + channel.offset, b[1] * channel.scale + channel.offset
    return (min(lo, hi), max(lo, hi))


def robust_scale(y: np.ndarray) -> tuple[float, float]:
    """(base, amp) robustes : médiane et 99,5e percentile de l'écart absolu."""
    y = y[np.isfinite(y)]
    if y.size == 0:
        return 0.0, 1.0
    base = float(np.median(y))
    amp = float(np.percentile(np.abs(y - base), 99.5))
    if amp <= 0:
        amp = float(np.max(np.abs(y - base))) or (abs(base) * 0.1 or 1.0)
    return base, amp


def scale_from_pyramid(channel, pyr) -> tuple[float, float] | None:
    """Échelle robuste sur TOUT l'enregistrement, à partir de la pyramide :
    blocs de ~1 s, base = médiane des centres, amp = 2 × médiane des
    demi-amplitudes (insensible aux artefacts, même fréquents)."""
    if pyr is None or not pyr.ready:
        return None
    target = channel.fs
    lvl = min(range(len(pyr.blocks)), key=lambda i: abs(np.log(pyr.blocks[i] / target)))
    L = np.asarray(pyr.levels[lvl][:, channel.index, :], dtype=np.float64)
    L = L[np.isfinite(L).all(axis=1)]
    if L.size == 0:
        return None
    lo = L[:, 0] * channel.scale + channel.offset
    hi = L[:, 1] * channel.scale + channel.offset
    lo, hi = np.minimum(lo, hi), np.maximum(lo, hi)
    base = float(np.median((lo + hi) / 2))
    half = (hi - lo) / 2
    amp = float(2 * np.median(half) + np.median(np.abs((lo + hi) / 2 - base)))
    return base, (amp if amp > 0 else 1.0)


_PREFIX = [(1e-6, "µ"), (1e-3, "m"), (1, ""), (1e3, "k")]


# --- unités et préfixes d'affichage -------------------------------------------------------
# Chaque voie a une unité physique (dans le .exp ; voies calculées : déduite). Le PRÉFIXE
# d'affichage (µ, m, aucun, k, auto) est un choix de vue : par voie (Lane.amp_unit), sinon le
# défaut de son unité (Options ▸ Affichage). Unités sans préfixe (°C, %, °, dB, /min…) : la
# valeur telle quelle ; voie sans unité : le nombre seul (jamais de préfixe deviné).
PREFIXABLE = ("V", "g", "T", "A", "Pa", "N", "m", "s", "Hz", "W", "Ω", "S", "F", "Wb", "lx")
PREFIX_FACTORS = {"µ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3}
PREFIX_CHOICES = ("auto", "µ", "m", "", "k")
DEFAULT_PREFIX = {"V": "µ", "T": "µ", "g": ""}       # sinon : automatique


# majuscule / minuscule acceptées pour ces unités (« v » = V ; « G » = g, accélération)
UNIT_ALIASES = {"v": "V", "G": "g"}
# préfixe déjà présent dans l'unité de la voie (données en mV, µV…) : µ (micro), μ (mu grec), u
UNIT_PREFIX_IN = {"µ": 1e-6, "μ": 1e-6, "u": 1e-6, "n": 1e-9, "m": 1e-3, "k": 1e3}


def unit_base(unit: str) -> tuple[str, bool]:
    """(unité sans le carré, au carré ?) : « V² » -> (« V », True)."""
    unit = (unit or "").strip()
    return (unit[:-1], True) if unit.endswith("²") else (unit, False)


def parse_unit(unit: str):
    """Unité d'une voie -> (unité de référence (PREFIXABLE) ou None, unité écrite sans préfixe,
    au carré ?, facteur des données). « mV » -> (« V », « V », False, 1e-3) ; « G » -> (« g », « G »,
    False, 1) ; « °C » -> (None, « °C », False, 1)."""
    b, sq = unit_base(unit)
    for cand, fac in ((b, 1.0),) + tuple((b[1:], f) for p_, f in UNIT_PREFIX_IN.items()
                                         if len(b) > 1 and b.startswith(p_)):
        canon = cand if cand in PREFIXABLE else UNIT_ALIASES.get(cand)
        if canon in PREFIXABLE:
            return canon, cand, sq, fac
    return None, b, sq, 1.0


def prefixable(unit: str) -> bool:
    return parse_unit(unit)[0] is not None


def _load_unit_defaults() -> dict:
    d = dict(DEFAULT_PREFIX)
    try:
        from PySide6.QtCore import QSettings
        s = QSettings("SnooPy", "SnooPy")
        v = s.value("amp_unit", None)                   # ancien réglage « Unité de tension »
        if v is not None:
            d["V"] = str(v)
        s.beginGroup("unit_prefix")
        for k in s.childKeys():
            if str(s.value(k)) in PREFIX_CHOICES:
                d[k] = str(s.value(k))
        s.endGroup()
    except Exception:       # noqa: BLE001
        pass
    return d


UNIT_DEFAULTS = _load_unit_defaults()


def default_prefix(unit: str) -> str:
    """Préfixe par défaut d'une unité (Options ▸ Affichage) : "auto", "µ", "m", "" ou "k"."""
    return UNIT_DEFAULTS.get(parse_unit(unit)[0] or "", "auto")


def set_unit_default(unit: str, prefix: str, save: bool = True):
    base = parse_unit(unit)[0]
    if prefix not in PREFIX_CHOICES or base is None:
        return
    UNIT_DEFAULTS[base] = prefix
    if save:
        from PySide6.QtCore import QSettings
        s = QSettings("SnooPy", "SnooPy")
        s.setValue(f"unit_prefix/{base}", prefix)
        if base == "V":
            s.setValue("amp_unit", prefix)          # (compatibilité : ancien réglage)


def set_amp_prefix(p):
    """Ancien réglage « Unité de tension » : défaut des voies en V."""
    set_unit_default("V", "auto" if p is None else p, save=False)


def unit_prefix(v: float, unit: str, prefix=None) -> tuple[float, str]:
    """(facteur, unité affichée) pour la grandeur v. prefix : choix de la voie ("auto", "µ",
    "m", "", "k" ; None = défaut de l'unité). Unité au carré (V²) : facteur au carré.
    Unité sans préfixe (°C, %…) ou voie sans unité : (1, unité)."""
    unit = unit or ""
    canon, written, sq, inh = parse_unit(unit)
    if canon is None:
        return 1.0, unit
    pp = default_prefix(unit) if prefix is None else prefix
    va = abs(v) * (inh * inh if sq else inh)              # grandeur dans l'unité de référence
    if pp not in PREFIX_FACTORS:                         # automatique : selon la grandeur
        pp = "µ"
        for p_ in ("k", "", "m", "µ"):
            f_ = PREFIX_FACTORS[p_]
            if va >= (f_ * f_ if sq else f_):
                pp = p_
                break
    f = PREFIX_FACTORS[pp] / inh                         # données en mV affichées en µV : × 1000
    return (f * f if sq else f), pp + written + ("²" if sq else "")


def fmt_amp(v: float, unit: str, ref: float | None = None, prefix=None) -> str:
    """Formate une valeur avec un préfixe SI adapté (ref : grandeur qui fixe le préfixe ;
    prefix : unité propre à la voie, cf. unit_prefix)."""
    f, u = unit_prefix(abs(ref if ref is not None else v), unit, prefix)
    return f"{fmt_num(v / f)} {u}".strip()


def fmt_num(x: float) -> str:
    """Nombre court pour les échelles : 3000, 241, 1.57, 0.0024, 2.4e-5."""
    if x == 0 or not np.isfinite(x):
        return "0" if x == 0 else str(x)
    ax = abs(x)
    if 1e3 <= ax < 1e5:
        return f"{x:.0f}"
    if 1e-3 <= ax < 1e3:
        return f"{x:.3g}"
    m, e = f"{x:.1e}".split("e")                 # très petit / très grand : 2.4e-4
    return f"{m.rstrip('0').rstrip('.')}e{int(e)}"


def nice_ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    """Valeurs « rondes » (1, 2, 2,5, 5 × 10^k) strictement entre lo et hi, environ n
    intervalles : sous-grille Y des voies et du navigateur."""
    import math
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo or n < 1:
        return []
    raw = (hi - lo) / n
    k = 10 ** math.floor(math.log10(raw))
    step = next(m * k for m in (1, 2, 2.5, 5, 10) if m * k >= raw * 0.999)
    v = math.ceil(lo / step) * step
    out = []
    while v < hi - 1e-9 * step and len(out) < 50:
        if v > lo + 1e-9 * step:
            out.append(round(round(v / step) * step, max(0, 2 - math.floor(math.log10(step)))))
        v += step
    return out


def ygrid_on(where: str) -> bool:
    """Sous-grille Y : where = "trace" (voies) ou "nav" (navigateur) ; Affichage ▸ Sous-grille Y."""
    from PySide6.QtCore import QSettings
    key = "nav/ygrid" if where == "nav" else f"ygrid/{where}"     # navigateur : options du navigateur
    return QSettings("SnooPy", "SnooPy").value(key, False, type=bool)


YGRID_COLORS = (("auto", "Discrète (thème)"), ("black", "Noire"), ("white", "Blanche"))


def ygrid_color(where: str) -> str:
    """Couleur de la sous-grille Y (Options ▸ Affichage / Navigateur) : auto, black, white.
    Noir ou blanc : lisible sur les palettes vives (turbo…) du temps-fréquence."""
    from PySide6.QtCore import QSettings
    key = "nav/ygrid_color" if where == "nav" else f"ygrid/{where}_color"
    v = QSettings("SnooPy", "SnooPy").value(key, "auto")
    return v if v in ("auto", "black", "white") else "auto"


def ygrid_pen(where: str, tf: bool = False):
    """Stylo pointillé de la sous-grille Y : discret par défaut, noir ou blanc bien visibles.
    Sur une image temps-fréquence (tf), le réglage discret serait invisible : blanc translucide."""
    import pyqtgraph as pg
    from PySide6.QtCore import Qt
    rgba = {"black": (0, 0, 0, 170), "white": (255, 255, 255, 170)}.get(
        ygrid_color(where), (255, 255, 255, 120) if tf else (200, 205, 230, 60) if where == "nav" else (122, 130, 170, 45))
    return pg.mkPen(rgba, width=1, style=Qt.DashLine)


def lane_problem(lane) -> str | None:
    """Raison (traduite) pour laquelle un traitement d'une voie ne peut pas être calculé (la voie
    est alors vide et marquée ⚠), None s'il n'y en a pas."""
    from .i18n import tr
    for t in lane.traces:
        p = channel_problem(t.channel)
        if p == "group":
            return tr("retrait de la moyenne / médiane du groupe impossible : la voie n'est dans aucun "
                      "groupe d'affichage, ou y est seule")
        if p:
            return tr("erreur de calcul d'un traitement") + " : " + p[6:]
    return None
