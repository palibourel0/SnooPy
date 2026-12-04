"""Concordance de scorages (sans fenêtre) : un scorage de référence (manuel) et un ou plusieurs
scorages comparés (automatiques...), sur un ou plusieurs enregistrements.

Comptage :
  * « second » : chaque seconde [k, k+1) (état au milieu), scorée des deux côtés ;
  * « epoch »  : une valeur par époque de la référence (sa grille : origine + k · époque) ;
    l'état comparé est celui de la majorité des secondes de l'époque (égalité : le premier
    état dans l'ordre de la référence).
États : ceux de la référence (sans l'état par défaut / ND), moins ceux qu'elle n'a jamais
scorés (ex. Artf). Les secondes non scorées d'un côté ou de l'autre ne comptent pas.
Métriques (J.scoring_metrics) : matrice de concordance (effectifs, % de chaque état de
référence), kappa, exactitude, exactitude équilibrée, et par état sensibilité, spécificité,
valeur prédictive positive, F1, % du temps.
"""
from __future__ import annotations

import csv
import io
import os

import numpy as np

from snoopy.plugins.autoscore import job as J

UNITS = ("second", "epoch")


def epoch_tracks(rec):
    """Pistes d'époques d'un enregistrement, sans les hypnodensités."""
    return [t for t in rec.tracks if t.kind == "Epoch" and "hypnodensity" not in t.name.lower()]


def default_reference(tracks):
    """Piste de référence par défaut : un nom qui évoque le scorage manuel, sinon la première
    piste qui n'est pas automatique."""
    for t in tracks:
        if "manual" in t.name.lower() or "manuel" in t.name.lower():
            return t
    return next((t for t in tracks if not t.name.lower().startswith("automatic")), tracks[0] if tracks else None)


def ref_classes(ref):
    return [s.label.strip() for s in J.track_states(ref)]


def sequences(rec, ref, test, classes):
    """(états de référence, états comparés) par seconde : indices dans classes, -1 = non scoré."""
    n = int(np.floor(rec.duration))
    return J.track_labels(ref, n, classes), J.track_labels(test, n, classes)


def by_epoch(y_ref, y_test, origin, epoch, S):
    """Une valeur par époque de la référence : (référence, majorité des secondes comparées)."""
    n = len(y_ref)
    e = np.floor(np.round((np.arange(n) + 0.5 - origin) / epoch, 6)).astype(np.int64)
    ok = (e >= 0) & (y_ref >= 0) & (y_test >= 0)
    if not ok.any():
        return np.zeros(0, np.int32), np.zeros(0, np.int32)
    e0 = int(e[ok].min())
    m = int(e[ok].max()) - e0 + 1
    cr = np.zeros((m, S), np.int64)
    ct = np.zeros((m, S), np.int64)
    np.add.at(cr, (e[ok] - e0, y_ref[ok]), 1)
    np.add.at(ct, (e[ok] - e0, y_test[ok]), 1)
    has = cr.sum(1) > 0
    return cr.argmax(1)[has].astype(np.int32), ct.argmax(1)[has].astype(np.int32)


class Comparison:
    """Comparaisons réunies : items[(enregistrement, scorage comparé)] = (y_ref, y_test, grille)."""

    def __init__(self, classes):
        self.all_classes = list(classes)
        self.items = []                 # (nom de l'enregistrement, nom du scorage, y_ref, y_test, origin, epoch)

    def add(self, rec_name, rec, ref, test):
        yr, yt = sequences(rec, ref, test, self.all_classes)
        self.items.append((rec_name, test.name, yr, yt, float(ref.origin), float(ref.epoch)))

    def classes(self):
        """États scorés au moins une fois dans la référence."""
        seen = set()
        for *_x, yr, _yt, _o, _e in self.items:
            seen |= {int(k) for k in np.unique(yr) if k >= 0}
        return [c for i, c in enumerate(self.all_classes) if i in seen]

    def scorings(self):
        return list(dict.fromkeys(it[1] for it in self.items))

    def recordings(self):
        return list(dict.fromkeys(it[0] for it in self.items))

    def _remap(self):
        keep = [i for i, c in enumerate(self.all_classes) if c in self.classes()]
        lut = np.full(len(self.all_classes) + 1, -1, np.int32)       # (indice -1 -> dernière case : -1)
        lut[keep] = np.arange(len(keep))
        return lut

    def pairs(self, scoring, unit="second"):
        """[(enregistrement, y_ref, y_test)] du scorage, au pas choisi (états renumérotés)."""
        lut = self._remap()
        S = len(self.classes())
        out = []
        for rec_name, name, yr, yt, origin, epoch in self.items:
            if name != scoring:
                continue
            a, b = lut[yr], lut[yt]
            if unit == "epoch":
                a, b = by_epoch(a, b, origin, epoch, S)
            out.append((rec_name, a, b))
        return out

    def metrics(self, scoring, unit="second", rec_name=None):
        """Métriques (J.scoring_metrics) du scorage, tous enregistrements réunis ou un seul."""
        rows = [p for p in self.pairs(scoring, unit) if rec_name is None or p[0] == rec_name]
        cl = self.classes()
        if not rows:
            return J.scoring_metrics(np.zeros(0, int), np.zeros(0, int), cl)
        return J.scoring_metrics(np.concatenate([r[1] for r in rows]), np.concatenate([r[2] for r in rows]), cl)

    def epoch_s(self):
        e = {it[5] for it in self.items}
        return e.pop() if len(e) == 1 else None


# ---------------------------------------------------------------------------- rapports
def short_name(name):
    """« Automatic hypnogram (x, y) » -> « x, y » (tableaux) ; autres noms inchangés."""
    if name.startswith("Automatic hypnogram (") and name.endswith(")"):
        return name[len("Automatic hypnogram ("):-1]
    return name


def _f(x, d=3):
    return f"{x:.{d}f}"


def unit_label(unit, epoch_s):
    if unit == "second":
        return "à la seconde"
    return f"par époque de {epoch_s:g} s" if epoch_s else "par époque de la référence"


def markdown(cmp: Comparison, units=UNITS, title="Concordance des scorages", note="", ref_name=""):
    """Rapport Markdown : résumé, puis pour chaque scorage et chaque comptage la matrice de
    concordance (effectifs et %), les métriques par état et le détail par enregistrement."""
    cl = cmp.classes()
    S = len(cl)
    ep = cmp.epoch_s()
    L = [f"# {title}\n"]
    if note:
        L.append(note + "\n")
    L.append(f"Référence : **{ref_name}**" + (f" (époques de {ep:g} s)" if ep else "") + ". "
             f"Enregistrements : {', '.join(cmp.recordings())}. États : {', '.join(cl)}.\n")
    L.append("Comptage **à la seconde** : chaque seconde scorée des deux côtés. **Par époque** : une valeur "
             "par époque de la référence, l'état comparé étant celui de la majorité de ses secondes "
             "(égalité : le premier état dans l'ordre ci-dessus).\n")
    L.append("Pour chaque état (« positif » = cet état) : **sensibilité** = part de cet état (référence) "
             "retrouvée ; **spécificité** = part des autres états (référence) non classés dans cet état ; "
             "**VPP** (précision) = part de cet état (comparé) confirmée par la référence ; **F1** = moyenne "
             "harmonique de la sensibilité et de la VPP ; **kappa** de Cohen : accord corrigé du hasard.\n")
    L.append("## Résumé (enregistrements réunis)\n")
    L.append("| Scorage | Comptage | kappa | exactitude | exactitude équilibrée | "
             + " | ".join(f"sens. {c} | spéc. {c}" for c in cl) + " |")
    L.append("|---|---|---|---|---|" + "---|---|" * S)
    for sc in cmp.scorings():
        for u in units:
            m = cmp.metrics(sc, u)
            if not m.get("n"):
                continue
            pc = m["per_class"]
            L.append(f"| {short_name(sc)} | {unit_label(u, ep)} | {_f(m['kappa'])} | {_f(m['accuracy'])} | "
                     f"{_f(m['balanced_accuracy'])} | "
                     + " | ".join(f"{_f(pc[c]['recall'])} | {_f(pc[c]['specificity'])}" for c in cl) + " |")
    L.append("")
    for sc in cmp.scorings():
        L.append(f"## {sc}\n")
        for u in units:
            m = cmp.metrics(sc, u)
            if not m.get("n"):
                continue
            C = np.array(m["confusion"])
            P = np.array(m["confusion_pct"])
            what = "secondes" if u == "second" else "époques"
            step = 1.0 if u == "second" else (ep or 1.0)
            L.append(f"### Comptage {unit_label(u, ep)} ({m['n']} {what}, {m['n'] * step / 3600:.1f} h)\n")
            L.append(f"kappa **{_f(m['kappa'])}**, exactitude {_f(m['accuracy'])}, exactitude équilibrée "
                     f"{_f(m['balanced_accuracy'])}, F1 moyen {_f(m['macro_f1'])}.\n")
            L.append("Matrice de concordance (lignes = référence, colonnes = scorage comparé ; effectifs et % "
                     "de chaque état de référence) :\n")
            L.append("| référence \\ comparé | " + " | ".join(cl) + " | total |")
            L.append("|---|" + "---|" * (S + 1))
            for i, c in enumerate(cl):
                cells = [f"{C[i, j]} ({P[i][j]:.1f} %)" for j in range(S)]
                cells[i] = f"**{cells[i]}**"
                L.append(f"| **{c}** | " + " | ".join(cells) + f" | {C[i].sum()} |")
            L.append("| total | " + " | ".join(str(C[:, j].sum()) for j in range(S)) + f" | {C.sum()} |\n")
            L.append("| État | sensibilité | spécificité | VPP | F1 | % du temps (référence) | % du temps (comparé) |")
            L.append("|---|---|---|---|---|---|---|")
            for c in cl:
                p = m["per_class"][c]
                L.append(f"| {c} | {_f(p['recall'])} | {_f(p['specificity'])} | {_f(p['precision'])} | "
                         f"{_f(p['f1'])} | {p['time_pct_ref']:.1f} | {p['time_pct_test']:.1f} |")
            L.append("")
            if len(cmp.recordings()) > 1:
                L.append("Par enregistrement (kappa ; sensibilité / spécificité de chaque état) :\n")
                L.append("| Enregistrement | kappa | " + " | ".join(f"{c} sens. / spéc." for c in cl) + " |")
                L.append("|---|---|" + "---|" * S)
                for r in cmp.recordings():
                    ma = cmp.metrics(sc, u, r)
                    if not ma.get("n"):
                        continue
                    L.append(f"| {r} | {_f(ma['kappa'])} | " + " | ".join(
                        f"{_f(ma['per_class'][c]['recall'], 2)} / {_f(ma['per_class'][c]['specificity'], 2)}"
                        for c in cl) + " |")
                L.append("")
    return "\n".join(L)


def csv_text(cmp: Comparison, units=UNITS):
    """Une ligne par (scorage, comptage, enregistrement ou « all », état) : métriques par état,
    plus kappa et exactitude de l'ensemble."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["scoring", "count", "recording", "state", "kappa", "accuracy", "sensitivity", "specificity",
                "positive_predictive_value", "f1", "time_pct_reference", "time_pct_compared", "n"])
    for sc in cmp.scorings():
        for u in units:
            for r in [None] + cmp.recordings():
                m = cmp.metrics(sc, u, r)
                if not m.get("n"):
                    continue
                for c in cmp.classes():
                    p = m["per_class"][c]
                    w.writerow([sc, u, r or "all", c, f"{m['kappa']:.4f}", f"{m['accuracy']:.4f}",
                                f"{p['recall']:.4f}", f"{p['specificity']:.4f}", f"{p['precision']:.4f}",
                                f"{p['f1']:.4f}", f"{p['time_pct_ref']:.2f}", f"{p['time_pct_test']:.2f}", m["n"]])
    return buf.getvalue()


def recording_name(rec):
    p = getattr(rec, "path", "") or ""
    b = os.path.basename(p)
    return b[:-4] if b.lower().endswith(".exp") else (b or "recording")
