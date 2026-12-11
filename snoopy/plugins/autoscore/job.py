"""Scorage automatique : apprentissage, modèle enregistrable, scorage de fichiers.

Sans interface (utilisé par Outils ▸ Scorage automatique et les scripts). Les données
(.bin, .H, .exp d'origine) ne sont jamais modifiées : les résultats sont des NOUVELLES
pistes (dans Events/ de l'enregistrement) ou un NOUVEAU fichier <nom>_autoscored.exp.
Noms écrits dans les fichiers : en anglais, sans abréviation (« Automatic hypnogram »…).
"""
from __future__ import annotations

import os
import pickle
import uuid
from dataclasses import dataclass, field

import numpy as np

from . import scorer as A
from snoopy.io.exp import unique_track_name  # noqa: F401  (nom de piste libre)

MODEL_EXT = ".psmodel"
LAST_MODEL = "last-trained-model" + MODEL_EXT    # copie du dernier modèle appris (cache du poste)


def default_cache_dir():
    """Dossier de cache du plugin (même convention que PluginAPI.cache_dir)."""
    d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PySleep", "cache", "plugins",
                     "autoscore")
    os.makedirs(d, exist_ok=True)
    return d


def save_last_model(model, path):
    """Copie du modèle juste appris (écrite à côté puis renommée : jamais de fichier à moitié écrit)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    model.save(tmp)
    os.replace(tmp, path)


def last_model_time(path):
    """Date de la copie du dernier modèle appris (« AAAA-MM-JJ hh:mm »), ou None s'il n'y en a pas."""
    try:
        from datetime import datetime
        return datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return None
MODEL_VERSION = 3          # 3 : toutes les mesures normalisées sur la référence, sans cohérence ;
#                            2 : chaîne commune, EMG / mouvement sur tout l'enregistrement ; 1 : anciennes mesures
#                            (2 et 1 refusés : réapprendre)
SLEEP_LABELS = {"SWS", "PS", "NREM", "REM", "SP", "SL", "SOL", "IS", "N1", "N2", "N3", "S", "SLEEP"}
WAKE_LABELS = ("AW", "WAKE", "W", "EA", "AWAKE", "ACTIVE WAKE")
QUIET_LABELS = {"QW", "EC", "QUIET WAKE"}
PS_LABELS = {"PS", "REM", "SP"}

DEFAULT_RULES = {
    # mesures, fenêtre (2 s), pas (1 s), contexte, filtres : FIXES (chaîne commune, snoopy/core/vigilance.py)
    "strength": 0.1,       # lissage HMM (même défaut que le scorage non supervisé)
    "n_trees": 400,        # forêt aléatoire (fixe : non proposé dans la fenêtre)
    "norm": "inactive",    # référence de la normalisation : phases d'inactivité / tout ("all")
    "activity_source": "compute",   # mouvement : "compute" calculé (VeDBA > 0,05 g, ≥ 1 s) / "track" lu dans la piste
    "activity_track": "Activity",   # piste d'événements de mouvement (outil Détection de l'activité)
    "activity_smooth_s": 10.0,      # s : lissage (chaque mouvement élargi d'autant de chaque côté)
    "qw": "split",         # éveil calme : "split" 4 états appris + éveil séparé par la piste d'activité /
                           # "learnt" 4 états appris / "activity" 3 états + piste d'activité /
                           # "wake" un seul éveil (AW et QW fusionnés), aucune séparation
    "pulse": [200.0, 700.0],   # bpm : plage du pouls attendu (voie PPG)
    "notch": 0,            # Hz : notch secteur de l'EEG (0, 50, 60)
    "resample": None,      # Hz : None = chaque voie à sa fréquence
}
QW_MODES = ("split", "learnt", "activity", "wake")
SPLIT_MODES = ("split", "activity")         # l'éveil prédit est séparé en AW / QW par la piste d'activité
# fixées à l'apprentissage : un modèle chargé garde les siennes
FIXED_RULES = ("n_trees", "norm", "qw", "activity_smooth_s", "pulse", "notch", "resample")


def norm_of(rules) -> str:
    return rules.get("norm", "inactive")


def qw_of(rules) -> str:
    """Éveil calme d'un modèle :
    « split » (défaut) : les 4 états appris, puis chaque seconde prédite AW ou QW devient AW si l'animal
    bouge pendant TOUTE cette seconde (mouvement : VeDBA > 0,05 g, ≥ 1 s), QW sinon : À LA SECONDE, aucune époque (décidé le
    2026-12-05 : la règle « ≥ 1 s de mouvement dans l'époque de 5 s » est la convention du scorage manuel
    par époques, appliquée seulement pour la comparaison, voir to_epochs) ; le PS reste appris à part du QW ;
    « learnt » : QW appris comme les autres états, rien de plus ;
    « activity » : modèle appris sur éveil / SWS / PS (QW fusionné avec AW), puis même séparation ;
    « wake » : un seul éveil, AW et QW fusionnés dans l'état d'éveil actif, AUCUNE séparation (2026-12-10,
    utilisateur : pour qui ne score pas le QW ; pas le défaut).
    Sans paire AW / QW parmi les états appris (un seul éveil, autres noms), « split » et « activity »
    deviennent « learnt » à l'apprentissage (fallback_qw), au lieu d'échouer."""
    return rules.get("qw", "learnt")


def needs_activity(rules) -> bool:
    return norm_of(rules) == "activity" or qw_of(rules) in SPLIT_MODES


def activity_events(rec, name):
    """[(début, fin)] en s (depuis le début de l'enregistrement) de la piste d'événements `name`
    (tous ses événements, quel que soit leur type). ValueError si elle manque."""
    t = next((t for t in rec.tracks if t.kind == "Event" and t.name == name), None)
    if t is None:
        raise ValueError(f"piste d'activité « {name} » absente : lancer d'abord Outils ▸ Détection de l'activité")
    off = float(getattr(t, "origin", 0.0) or 0.0)
    return [(e.start + off, e.end + off) for e in t.events]


def grid_offset(rec, epoch_s) -> float:
    """Premier bord d'époque (s depuis le début de l'enregistrement) de la grille ancrée à minuit."""
    st = getattr(rec, "start", None)
    if st is None:
        return 0.0
    s = (st - st.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    return (-s) % float(epoch_s)


def computed_activity(rec, progress=None, cancel=None):
    """Mouvements [(début, fin)] calculés comme Outils ▸ Détection de l'activité avec ses réglages par
    défaut : VeDBA de l'accéléromètre > 0,05 g, mouvements d'au moins 1 s. ValueError sans accéléromètre."""
    from snoopy.core import vigilance as V
    from snoopy.plugins.activity import detect as D
    acc = D.find_channels(rec)[0]
    if acc is None:
        raise ValueError("pas d'accéléromètre pour calculer le mouvement : choisir une piste d'activité")
    thr = {"acc": float(np.log10(D.DEFAULT_ACC_THRESHOLD_G / V.acc_to_g(acc[0].unit)))}
    ev, _info = D.detect(rec, D.ActivityParams(), progress=progress, cancel=cancel, thresholds=thr)
    return ev


def reference_from_events(ev, rules, n):
    from snoopy.plugins.activity.detect import inactive_seconds, per_second
    return {"inactive": inactive_seconds(ev, n, float(rules.get("activity_smooth_s", 10.0))),
            "active_s": per_second(ev, n)}


def reference(rec, rules, n):
    """Ce que la piste d'activité donne au modèle, pour n secondes : {"inactive": secondes
    inactives (normalisation), "active_s": temps de mouvement par seconde} ou None si le modèle ne
    s'en sert pas. Mouvement calculé (activity_source « compute », défaut) : {"compute": n}, à résoudre
    avec resolve_reference (calcul long : dans le fil de calcul)."""
    if not needs_activity(rules):
        return None
    if rules.get("activity_source", DEFAULT_RULES["activity_source"]) == "compute":
        return {"compute": int(n)}
    return reference_from_events(activity_events(rec, rules.get("activity_track", "Activity")), rules, n)


def resolve_reference(ref, path, rules, progress=None, cancel=None):
    """Référence {"compute": n} -> mouvement calculé sur l'enregistrement `path` ; autre : inchangée."""
    if not (isinstance(ref, dict) and "compute" in ref):
        return ref
    from snoopy.io.exp import load_exp
    return reference_from_events(computed_activity(load_exp(path), progress, cancel), rules, ref["compute"])


def merge_wake(classes):
    """Mode « wake » : (états appris sans l'éveil calme, {LIBELLÉ QW: libellé AW}) ; inchangé sans paire."""
    pair = wake_pair(classes)
    if pair is None:
        return list(classes), {}
    aw, qw = pair
    return [c for i, c in enumerate(classes) if i != qw], {classes[qw].strip().upper(): classes[aw]}


def fallback_qw(rules, classes):
    """Éveil calme réellement utilisable avec ces états : sans paire AW / QW, pas de séparation
    par le mouvement (« learnt »). -> (mode, True si repli)."""
    q = qw_of(rules)
    if q in SPLIT_MODES and wake_pair(classes) is None:
        return "learnt", True
    return q, False


def wake_pair(classes):
    """(indice AW, indice QW) parmi les classes, ou None s'il manque l'un des deux."""
    up = [c.strip().upper() for c in classes]
    aw = next((i for i, c in enumerate(up) if c in WAKE_LABELS), None)
    qw = next((i for i, c in enumerate(up) if c in QUIET_LABELS), None)
    return None if aw is None or qw is None else (aw, qw)


# ---------------------------------------------------------------------------
# voies
@dataclass
class ChannelMap:
    """Rôles des voies d'un enregistrement (par nom)."""
    eeg: list = field(default_factory=list)
    emg: str = ""
    acc: list = field(default_factory=list)      # [] ou [X, Y, Z]
    ppg: str = ""                                # pouls (facultatif)

    @classmethod
    def guess(cls, rec):
        chans = [c.name for g in rec.groups for c in g.channels]
        ppg = next((n for n in chans if any(k in n.lower() for k in ("ppg", "pleth"))
                    or n.lower().startswith("pulse")), "")
        try:
            eeg, emg, acc = A.find_channels(rec)
            return cls([c.name for c in eeg], emg.name, [c.name for c in acc] if acc else [], ppg)
        except ValueError:
            eeg = [n for n in chans if n.lower().startswith("eeg")]
            emg = next((n for n in chans if n.lower().startswith("emg")), "")
            return cls(eeg, emg, [], ppg)

    def copy(self):
        return ChannelMap(list(self.eeg), self.emg, list(self.acc), self.ppg)

    def resolve(self, rec, need_emg=True):
        """-> (voies EEG, voie EMG (None si absente et need_emg=False), [acc] ou None) ;
        ValueError si une voie choisie manque."""
        by = {}
        for g in rec.groups:
            for c in g.channels:
                by.setdefault(c.name, c)
        miss = [n for n in self.eeg + [self.emg] + list(self.acc) + [self.ppg] if n and n not in by]
        if miss:
            raise ValueError("voies introuvables : " + ", ".join(miss))
        if not self.eeg or (need_emg and not self.emg):
            raise ValueError("voies EEG / EMG non choisies")
        acc = [by[n] for n in self.acc] if len(self.acc) == 3 and all(self.acc) else None
        return [by[n] for n in self.eeg], (by[self.emg] if self.emg else None), acc

    def ppg_channel(self, rec):
        """Voie PPG choisie (None si aucune)."""
        if not self.ppg:
            return None
        return next((c for g in rec.groups for c in g.channels if c.name == self.ppg), None)

    def key(self):
        return (tuple(self.eeg), self.emg, tuple(self.acc), self.ppg)

    @property
    def has_ppg(self):
        return bool(self.ppg)

    @property
    def has_acc(self):
        return len(self.acc) == 3 and all(self.acc)


# ---------------------------------------------------------------------------
# étiquettes
def epoch_tracks(rec):
    return [t for t in rec.tracks if t.kind == "Epoch"]


def track_states(track):
    """États « réels » d'une piste (sans l'état par défaut / ND)."""
    return [s for s in track.states if s.code != track.default and s.label.strip().upper() not in ("ND", "")]


def track_labels(track, n, classes, aliases=None):
    """Étiquette de chaque seconde [k, k+1) (valeur au milieu) : indice dans `classes`
    (libellés, sans tenir compte de la casse), -1 si non scorée ou état non appris.
    aliases : {LIBELLÉ: état appris} (mode « wake » : QW compté comme AW, voir merge_wake)."""
    y = np.full(n, -1, np.int32)
    if track is None:
        return y
    idx = {c.upper(): i for i, c in enumerate(classes)}
    for k, v in (aliases or {}).items():
        if v.upper() in idx:
            idx[k.upper()] = idx[v.upper()]
    lut = {s.code: idx.get(s.label.strip().upper(), -1) for s in track.states}
    v = np.asarray(track.values)
    j = np.floor(np.round((np.arange(n) + 0.5 - track.origin) * track.rate, 6)).astype(np.int64)
    ok = (j >= 0) & (j < len(v))
    codes = v[j[ok]]
    y[ok] = np.array([lut.get(int(c), -1) for c in codes], np.int32) if len(codes) else []
    return y


def clock_seconds(dt):
    """Heure d'une date (s depuis minuit, heure de l'enregistrement), ou None."""
    if dt is None:
        return None
    return dt.hour * 3600 + dt.minute * 60 + dt.second + dt.microsecond / 1e6


def parse_clock(txt):
    """« 07:00 » / « 7:30 » / « 19 » -> secondes depuis minuit ; ValueError sinon."""
    parts = str(txt).strip().split(":")
    if not 1 <= len(parts) <= 3:
        raise ValueError(f"heure illisible : {txt!r} (hh:mm)")
    h, m, sec = (list(map(float, parts)) + [0, 0])[:3]
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= sec < 60):
        raise ValueError(f"heure illisible : {txt!r} (hh:mm)")
    return h * 3600 + m * 60 + sec


DEFAULT_TIMES = "12:00-14:00, 00:00-02:00"      # plages d'apprentissage proposées par défaut


def parse_times(txt):
    """« 12:00-14:00, 00:00-02:00 » -> [(« 12:00 », « 14:00 »), …] (vérifiées) ; ValueError sinon."""
    out = []
    for part in str(txt).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        ab = [x.strip() for x in part.split("-")]
        if len(ab) != 2:
            raise ValueError(f"plage illisible : {part!r} (hh:mm-hh:mm)")
        a, b = (parse_clock(x) for x in ab)
        if a == b:
            raise ValueError(f"plage vide : {part!r}")
        out.append((ab[0], ab[1]))
    if not out:
        raise ValueError("aucune plage d'apprentissage")
    return out


def times_for(rec, times):
    """Plages pour train_mask : ([(début, fin) en s depuis minuit], heure de début de
    l'enregistrement). ValueError si l'heure de début est inconnue."""
    start = clock_seconds(getattr(rec, "start", None))
    if start is None:
        raise ValueError("heure de début de l'enregistrement inconnue : plages horaires impossibles")
    return [(parse_clock(a), parse_clock(b)) for a, b in times], start


def parse_days(txt):
    """Jours appris : « » / « tous » / « all » -> None (tous) ; « 2 », « 1, 3-4 » -> [1, 3, 4].
    Jour N = N-ième jour CALENDAIRE de l'enregistrement (jour 1 = date de son début, à l'heure
    de l'enregistrement) ; ValueError si illisible."""
    t = str(txt or "").strip().lower()
    if t in ("", "tous", "all", "*"):
        return None
    out = set()
    for part in t.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        ab = [x.strip() for x in part.split("-")]
        if len(ab) > 2 or not all(x.isdigit() for x in ab):
            raise ValueError(f"jour illisible : {part!r} (ex. 2 ou 1, 3-4)")
        a, b = int(ab[0]), int(ab[-1])
        if a < 1 or b < a:
            raise ValueError(f"jour illisible : {part!r} (jours comptés à partir de 1)")
        out.update(range(a, b + 1))
    if not out:
        raise ValueError("aucun jour d'apprentissage")
    return sorted(out)


def format_days(days):
    """[1, 2, 3, 5] -> « 1-3, 5 » ; None -> « » (tous)."""
    if not days:
        return ""
    out, run = [], [days[0], days[0]]
    for d in days[1:]:
        if d == run[1] + 1:
            run[1] = d
        else:
            out.append(run)
            run = [d, d]
    out.append(run)
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def train_mask(y, mode, hours=2.0, times=None, days=None, start=None):
    """Secondes utilisées pour l'apprentissage.
    mode : "all" (tout le scoré), "first" (les `hours` premières heures scorées), "times" (plages
    horaires choisies, CHAQUE JOUR de l'enregistrement : `times` = ([(début, fin) en s depuis
    minuit], début de l'enregistrement en s depuis minuit) ; une plage peut passer minuit).
    days : None (tous les jours) ou numéros de jours [1, 3…] (2026-12-11, utilisateur) : jour N =
    N-ième jour CALENDAIRE de l'enregistrement (jour 1 = date de son début) ; une plage horaire
    appartient au jour où elle COMMENCE (22:00-02:00 du jour 2 va jusqu'à 02:00 du jour 3) ;
    « first » : les N premières heures scorées de ces jours. start : début de l'enregistrement
    (s depuis minuit), requis avec days hors « times » (sinon pris dans times).
    Décidé le 2026-12-10 (utilisateur) : plages choisies au lieu d'une phase claire / sombre (le
    « jour = 12 h les plus riches en sommeil » ne vaut que pour les rongeurs)."""
    n = len(y)
    scored = y >= 0
    D = 86400
    if days is not None:
        days = {int(d) for d in days}
        if not days:
            raise ValueError("aucun jour d'apprentissage")
        if start is None and times and times[0]:
            start = times[1]
        if start is None:
            raise ValueError("heure de début de l'enregistrement inconnue : choix des jours impossible")
    if mode in ("all", "first"):
        if days is not None:                           # jour calendaire de chaque seconde
            day = (np.arange(n) + float(start)) // D + 1
            scored = scored & np.isin(day, list(days))
        if mode == "all":
            return scored
        m = np.zeros(n, bool)
        m[np.where(scored)[0][:int(hours * 3600)]] = True
        return m
    if mode != "times":
        raise ValueError(f"période apprise inconnue : {mode!r}")
    if not times or not times[0]:
        raise ValueError("aucune plage d'apprentissage")
    m = np.zeros(n, bool)
    wins, start = times
    for f, t in wins:
        dur = int((float(t) - float(f)) % D) or D
        a0 = int(float(f) - float(start)) % D - D      # la veille aussi : plage commencée avant le début
        for a in range(a0, n, D):
            if days is not None and int((a + float(start)) // D) + 1 not in days:
                continue                               # jour où la plage commence
            lo, hi = max(0, a), min(n, a + dur)
            if hi > lo:
                m[lo:hi] = True
    return m & scored


# ---------------------------------------------------------------------------
# modèle
# modèles enregistrés sous d'anciens noms de modules (PySleep, avant les plugins)
_OLD_MODULES = {
    "pysleep.analysis.autoscore_job": "snoopy.plugins.autoscore.job",
    "pysleep.analysis.autoscore": "snoopy.plugins.autoscore.scorer",
    "pysleep.plugins.autoscore.job": "snoopy.plugins.autoscore.job",
    "pysleep.plugins.autoscore.scorer": "snoopy.plugins.autoscore.scorer",
}


class _ModelUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        return super().find_class(_OLD_MODULES.get(module, module), name)


class Model:
    """Modèle appris : forêt aléatoire + HMM + règles + description des états."""

    def __init__(self, classes, states, default_code, rules, names, has_acc, has_ppg=False):
        self.classes = list(classes)                   # libellés appris, ordre des classes
        self.states = states                           # [(code, label, key, color)] de la piste de sortie
        self.default_code = int(default_code)
        self.rules = dict(rules)
        self.names = list(names)                       # descripteurs attendus
        self.has_acc = bool(has_acc)
        self.has_ppg = bool(has_ppg)
        self.scorer = None
        self.info = {}

    def fit(self, X_list, y_list):
        q, fell = fallback_qw(self.rules, self.classes)
        if fell:                                        # un seul éveil / autres noms : pas de séparation
            self.rules["qw"] = q
            self.info["qw_fallback"] = True
        if qw_of(self.rules) == "activity":
            pair = wake_pair(self.classes)
            if pair is None:
                raise ValueError("éveil calme par la piste d'activité : il faut un état d'éveil actif et un "
                                 "état d'éveil calme parmi les états appris")
            aw, qw = pair                               # QW appris comme de l'éveil : un seul état
            y_list = [np.where(np.asarray(y) == qw, aw, y) for y in y_list]
        self.scorer = A.AutoScorer(self.classes, n_trees=int(self.rules["n_trees"]),
                                   strength=float(self.rules["strength"])).fit(X_list, y_list)
        return self

    def predict(self, X, full=False, ref=None):
        """-> (indices de classes par seconde, probabilité de l'état choisi) ; full=True : +
        probabilités de tous les états (n, nb de classes) : l'hypnodensité.
        ref : job.reference(rec, rules, n) (piste d'activité), nécessaire si qw = « split » ou « activity »."""
        self.scorer.strength = float(self.rules["strength"])
        path, conf, post = self.scorer.predict(X, smooth=self.scorer.strength > 0, full=True)
        if qw_of(self.rules) in SPLIT_MODES:
            path, post = self.split_wake(path, post, ref)
            conf = post[np.arange(len(path)), path]
        return (path, conf, post) if full else (path, conf)

    def split_wake(self, path, post, ref):
        """Éveil séparé en AW / QW par la piste d'activité (voir scorer.split_wake_activity)."""
        pair = wake_pair(self.classes)
        if pair is None:
            raise ValueError("éveil calme par la piste d'activité : états AW / QW absents du modèle")
        if ref is None:
            raise ValueError("éveil calme par la piste d'activité : piste d'activité non fournie")
        return A.split_wake_activity(path, post, ref["active_s"], *pair)       # à la seconde

    def save(self, path):
        with open(path, "wb") as fh:
            pickle.dump({"version": MODEL_VERSION, "model": self}, fh, protocol=pickle.HIGHEST_PROTOCOL)

    @staticmethod
    def load(path):
        with open(path, "rb") as fh:
            d = _ModelUnpickler(fh).load()              # fichier de l'utilisateur (modèle SnooPy)
        if isinstance(d, dict) and isinstance(d.get("version"), int) and d["version"] < MODEL_VERSION:
            raise ValueError("modèle appris avec les anciennes mesures (version précédente de SnooPy) : "
                             "entraîner un nouveau modèle")
        if not isinstance(d, dict) or d.get("version") != MODEL_VERSION:
            raise ValueError("fichier de modèle SnooPy non reconnu")
        return d["model"]


def guess_classes(labels):
    """Libellés à apprendre par défaut : tous les états réels, dans l'ordre."""
    return list(dict.fromkeys(labels))


def kappa_report(y, pred, classes):
    S = len(classes)
    C = A.confusion(y, pred, S)
    if C.sum() == 0:
        return None
    k = A.kappa(np.repeat(np.arange(S), C.sum(1)), np.concatenate([np.repeat(np.arange(S), C[i]) for i in range(S)]), S)
    return {"kappa": float(k), "accuracy": float(np.trace(C) / C.sum()), "f1": A.f1_per_class(C).tolist(),
            "confusion": C.tolist()}


# ---------------------------------------------------------------------------
# écriture
def auto_path(path, suffix="autoscored"):
    """<dossier>/<nom>_autoscored.exp (un .exp sans nom prend le nom de son dossier) ; jamais écrasé."""
    from snoopy.io.exp import unique_path
    folder = os.path.dirname(os.path.abspath(path))
    stem = os.path.basename(path)
    if stem.lower().endswith(".exp"):
        stem = stem[:-4]
    if not stem.strip(" ."):
        stem = os.path.basename(folder) or "recording"
    return unique_path(os.path.join(folder, f"{stem}_{suffix}.exp"))


TRACK_NAME = "Automatic hypnogram"
DENSITY_NAME = "Automatic hypnodensity"


def density_name(name):
    """Nom de la piste d'hypnodensité qui accompagne la piste d'hypnogramme `name`."""
    return DENSITY_NAME if name == TRACK_NAME else f"{name} (hypnodensity)"


def class_codes(model):
    """Code d'état (piste de sortie) de chaque classe du modèle, dans l'ordre des classes."""
    code_of = {lab.upper(): code for code, lab, *_ in model.states}
    return np.array([code_of.get(c.upper(), model.default_code) for c in model.classes])


def result_arrays(model, pred):
    """Codes d'état par seconde."""
    return class_codes(model)[pred]


def put(track, vals):
    """vals[k] = seconde k de l'enregistrement ; values[0] = seconde `origin` de la piste."""
    off = int(round(track.origin * track.rate))
    k = np.arange(len(vals))
    j = k - off
    ok = (j >= 0) & (j < len(track.values))
    track.values[j[ok]] = vals[ok]
    track.dirty = True


def write_result(path, model, pred, post=None, mode="tracks", name=TRACK_NAME, copy_track=None, dest=None):
    """Écrit le résultat d'un fichier (pas l'enregistrement ouvert dans SnooPy).
    mode "tracks" : nouvelles pistes dans Events/ de l'enregistrement (format SnooPy actuel
    seulement ; le .exp n'est pas réécrit) ; "file" : nouveau fichier <nom>_autoscored.exp (avec, si
    copy_track est le nom d'une piste, sa COPIE), ou `dest` (chemin d'un .exp, ailleurs possible :
    il lit les .bin d'origine sur place ; jamais d'écrasement). post (n, nb de classes) : hypnodensité, dans une
    DEUXIÈME piste (« Automatic hypnodensity » : mêmes états, probabilités rattachées), à côté de
    l'hypnogramme. Renvoie le chemin du .exp qui porte les pistes."""
    from snoopy.io.exp import FORMAT_VERSION, load_exp, new_epoch_track, save_exp, save_tracks
    from snoopy.scoring.tracks import State
    rec = load_exp(path)
    states = [State(*s) for s in model.states]
    vals = result_arrays(model, pred)
    if mode == "tracks":
        if rec.meta.get("version", 1) < FORMAT_VERSION:
            raise ValueError("ancien format : choisir « nouveau fichier » ou convertir d'abord l'enregistrement")
        out = rec.path
    else:
        src = next((t for t in epoch_tracks(rec) if t.name == copy_track), None) if copy_track else None
        rec.tracks = []
        if dest:
            from snoopy.io.exp import unique_path
            os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
            out = unique_path(os.path.abspath(dest))
        else:
            out = auto_path(path)
        rec.path = os.path.abspath(out)
        rec.meta["id"] = uuid.uuid4().hex                 # identifiant propre : pistes distinctes
        if src is not None and np.any(np.asarray(src.values) != src.default):
            cp = new_epoch_track(rec, f"{src.name} (manual copy)", [State(s.code, s.label, s.key, s.color)
                                                              for s in src.states],
                                 epoch=src.epoch, rate=src.rate, default=src.default, per_file=False)
            off = int(round((src.origin - cp.origin) * cp.rate))
            m_ = max(0, min(len(src.values), len(cp.values) - off))
            if off >= 0:
                cp.values[off:off + m_] = src.values[:m_]
            cp.dirty = True
    tr = new_epoch_track(rec, unique_track_name(rec, name), states, epoch=1.0, rate=1.0,
                         default=model.default_code, per_file=False)
    put(tr, vals)
    if post is not None:
        td = new_epoch_track(rec, unique_track_name(rec, density_name(tr.name)), states, epoch=1.0, rate=1.0,
                             default=model.default_code, per_file=False)
        put(td, vals)
        td.set_density(post, class_codes(model))
    if mode == "tracks":
        save_tracks(rec)
    else:
        save_exp(rec, out, save_tracks=True)
    return out


# ---------------------------------------------------------------------------
# comparaison de deux scorages
def _episodes(y, k):
    """Durées (en pas) des épisodes de la classe k dans la séquence y."""
    x = np.r_[False, y == k, False].astype(np.int8)
    d = np.diff(x)
    return np.where(d == -1)[0] - np.where(d == 1)[0]


def track_grid(track):
    """(durée d'époque, décalage des bords) d'une piste d'hypnogramme : bords à décalage + k·époque (s).
    L'époque de SCORAGE (track.epoch, ex. 5 s) et non le pas de stockage (1/rate : un hypnogramme scoré
    par 5 s est souvent stocké à 1 valeur par seconde)."""
    ep = float(getattr(track, "epoch", 0) or 0) or 1.0 / float(track.rate)
    return ep, float(track.origin) % ep


def to_epochs(y, classes, epoch_s, offset_s=0.0, min_aw_s=1.0):
    """Hypnogramme à la seconde (indices de classes, -1 = non scoré) ramené aux époques d'un scorage de
    référence (epoch_s, bords à offset_s + k·epoch_s), POUR LA COMPARAISON seulement : chaque époque prend
    l'état majoritaire, l'éveil (AW + QW) compté comme un seul état ; une époque d'éveil est AW si elle
    contient au moins min_aw_s s d'AW, QW sinon (convention du scorage manuel par époques). -> même
    longueur que y (valeur de l'époque répétée sur ses secondes)."""
    y = np.asarray(y)
    n = len(y)
    if n == 0 or epoch_s <= 1.0:
        return y.copy()
    S = len(classes)
    k = np.floor((np.arange(n) + 0.5 - offset_s) / epoch_s).astype(np.int64)
    k -= k.min()
    ok = y >= 0
    cnt = np.zeros((k.max() + 1, S))
    np.add.at(cnt, (k[ok], y[ok]), 1.0)
    pair = wake_pair(classes)
    grp = cnt.copy()
    if pair is not None:
        aw, qw = pair
        grp[:, aw] += grp[:, qw]
        grp[:, qw] = 0.0
    lab = grp.argmax(axis=1)
    if pair is not None:
        lab = np.where(lab == aw, np.where(cnt[:, aw] >= min_aw_s - 1e-9, aw, qw), lab)
    lab = np.where(cnt.sum(1) > 0, lab, -1)
    return lab[k]


def scoring_metrics(y_ref, y_test, classes, mask=None, step=1.0):
    """Métriques de comparaison d'un scorage (y_test) à une référence (y_ref), par pas de `step` s.
    Indices de classes, -1 = non scoré ; mask : pas évalués (ex. heures non apprises).
    Renvoie un dict : confusion (pas et % par ligne = % de chaque état de référence), exactitude,
    kappa de Cohen, exactitude équilibrée, F1 macro, et par état : précision, sensibilité
    (rappel), spécificité, F1, % du temps (référence / test), nombre d'épisodes et durée
    moyenne (référence / test, sur la séquence entière)."""
    S = len(classes)
    y_ref, y_test = np.asarray(y_ref), np.asarray(y_test)
    ok = (y_ref >= 0) & (y_test >= 0)
    if mask is not None:
        ok &= mask
    C = np.zeros((S, S), np.int64)
    np.add.at(C, (y_ref[ok], y_test[ok]), 1)
    n = C.sum()
    out = {"classes": list(classes), "n": int(n), "hours": n * step / 3600, "confusion": C.tolist()}
    if n == 0:
        return out
    rows = C.sum(1, keepdims=True)
    out["confusion_pct"] = (100 * C / np.maximum(rows, 1)).tolist()
    tp = np.diag(C).astype(float)
    fp, fn = C.sum(0) - tp, C.sum(1) - tp
    tn = n - tp - fp - fn
    prec = tp / np.maximum(tp + fp, 1)
    rec = tp / np.maximum(tp + fn, 1)
    spec = tn / np.maximum(tn + fp, 1)
    f1 = 2 * prec * rec / np.maximum(prec + rec, 1e-12)
    po = tp.sum() / n
    pe = (C.sum(0) * C.sum(1)).sum() / n ** 2
    present = C.sum(1) > 0
    out.update({
        "accuracy": float(po), "kappa": float((po - pe) / (1 - pe)) if pe < 1 else 1.0,
        "balanced_accuracy": float(rec[present].mean()), "macro_f1": float(f1[present].mean()),
        "per_class": {}})
    for k, c in enumerate(classes):
        er, et = _episodes(np.where(ok, y_ref, -1), k), _episodes(np.where(ok, y_test, -1), k)
        out["per_class"][c] = {
            "precision": float(prec[k]), "recall": float(rec[k]), "specificity": float(spec[k]), "f1": float(f1[k]),
            "time_pct_ref": float(100 * C[k].sum() / n), "time_pct_test": float(100 * C[:, k].sum() / n),
            "episodes_ref": int(len(er)), "episodes_test": int(len(et)),
            "mean_episode_s_ref": float(er.mean() * step) if len(er) else 0.0,
            "mean_episode_s_test": float(et.mean() * step) if len(et) else 0.0}
    return out
