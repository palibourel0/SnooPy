"""Scorage automatique d'un dossier d'animaux (un sous-dossier par animal), avec rapport de
comparaison au scorage manuel. Ne fait que LIRE le dossier des données : tout est écrit dans
<dossier de sortie> (hors du dossier des données).

Même code que Outils ▸ Scorage automatique (plugin snoopy.plugins.autoscore), réglages par défaut :
  1. descripteurs à 1 s (chaîne commune, fenêtre spectrale de 2 s) ; cache dans <sortie>/cache ;
  2. piste d'activité (Outils ▸ Détection de l'activité, défauts : VeDBA > 0,05 g, ≥ 1 s) ;
  3. apprentissage : 2 h au milieu de la phase claire + 2 h au milieu de la phase sombre de chaque
     animal ENTIÈREMENT scoré (phase claire = 12 h les plus riches en sommeil) ;
  4. hypnogramme écrit : animal entièrement scoré -> modèle appris sur les AUTRES animaux
     (transfert : comparaison honnête aux 24 h du scorage manuel) ; autres animaux -> modèle appris
     sur tous les animaux entièrement scorés ;
  5. <sortie>/<n>/<n>_autoscore.exp : NOUVEL enregistrement qui lit les .bin d'origine sur place
     (rien n'est copié ni modifié) ; pistes : « Hypnogram (manual copy) » si scoré, « Automatic
     hypnogram », « Automatic hypnodensity » (probabilité de chaque état), « Activity » ;
     <sortie>/<n>/<n>_hypnogram.csv : seconde par seconde, manuel, automatique, probabilités ;
  6. <sortie>/autoscoring_report.md + autoscoring_metrics.csv : matrices de confusion,
     sensibilité / spécificité par état, kappa (secondes scorées à la main).

Usage : python tools/autoscore_rat.py <dossier des animaux> <dossier de sortie> [animaux, ex. 1,2,3]
Un sous-dossier par animal : <n>/<n>_v2.exp, <n>/Rat<n>.exp ou <n>/<n>.exp (format actuel).
Animal « entièrement scoré » : au moins 95 % de l'enregistrement scoré dans « Hypnogram ».
"""
import csv
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:       # noqa: BLE001
    pass
import numpy as np  # noqa: E402

from snoopy.plugins.autoscore import scorer as A  # noqa: E402
from snoopy.plugins.autoscore import job as J  # noqa: E402
from snoopy.plugins.activity import detect as D  # noqa: E402
from snoopy.core import vigilance as V  # noqa: E402
from snoopy.io.exp import load_exp, new_epoch_track, new_event_track, save_exp, unique_path  # noqa: E402
from snoopy.scoring.tracks import State  # noqa: E402

ROOT, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
if os.path.normcase(OUT).startswith(os.path.normcase(ROOT) + os.sep) or os.path.normcase(OUT) == os.path.normcase(ROOT):
    sys.exit("le dossier de sortie doit être HORS du dossier des données")
CACHE = os.path.join(OUT, "cache")
os.makedirs(CACHE, exist_ok=True)
CLASSES = ["AW", "QW", "SWS", "PS"]
SLEEP = ["SWS", "PS"]
MANUAL = "Hypnogram"
FULL = 0.95
rules = dict(J.DEFAULT_RULES)
t_start = time.perf_counter()


def say(*a):
    print(" ".join(str(x) for x in a), flush=True)


def exp_of(a):
    for n in (f"{a}_v2.exp", f"Rat{a}.exp", f"{a}.exp"):
        p = os.path.join(ROOT, a, n)
        if os.path.isfile(p):
            return p
    return None


animals = (sys.argv[3].split(",") if len(sys.argv) > 3 else
           sorted((d for d in os.listdir(ROOT) if exp_of(d)), key=lambda s: (len(s), s)))
animals = [a.strip() for a in animals if exp_of(a.strip())]

# ---------------------------------------------------------------- 1. descripteurs, étiquettes
recs, X, names, man, Y = {}, {}, None, {}, {}
for a in animals:
    recs[a] = load_exp(exp_of(a))
    cp = os.path.join(CACHE, f"feat_v3_{a}.npz")
    if os.path.isfile(cp):
        d = np.load(cp, allow_pickle=True)
        X[a], names = d["X"], list(d["names"])
    else:
        t = time.perf_counter()
        cm = J.ChannelMap.guess(recs[a])
        X[a], names = A.features(recs[a], (*cm.resolve(recs[a]), cm.ppg_channel(recs[a])),
                                 norm=J.norm_of(rules))
        np.savez(cp, X=X[a], names=np.array(names, dtype=object))
        say(f"descripteurs rat {a} : {X[a].shape} en {time.perf_counter() - t:.0f} s")
    t = next((t for t in J.epoch_tracks(recs[a]) if t.name == MANUAL), None)
    man[a] = t if t is not None and np.any(np.asarray(t.values) != t.default) else None
    Y[a] = J.track_labels(man[a], len(X[a]), CLASSES)
SCORED = [a for a in animals if np.mean(Y[a] >= 0) >= FULL]
say("animaux :", animals, "| entièrement scorés :", SCORED, "| partiellement :",
    [f"{a} ({np.mean(Y[a] >= 0):.0%})" for a in animals if a not in SCORED and np.any(Y[a] >= 0)])
TRAIN = {a: J.train_mask(Y[a], "phases", 2.0, sleep_idx=[CLASSES.index(c) for c in SLEEP]) for a in SCORED}
ref_man = next(man[a] for a in animals if man[a] is not None)
states = [(s.code, s.label, s.key, s.color) for s in ref_man.states]
default = ref_man.default

# ---------------------------------------------------------------- 2. piste d'activité
EV, REF = {}, {}
for a in animals:
    acc = D.find_channels(recs[a])[0]
    if acc is None:
        raise SystemExit(f"rat {a} : pas d'accéléromètre pour la piste d'activité")
    thr = {"acc": float(np.log10(D.DEFAULT_ACC_THRESHOLD_G / V.acc_to_g(acc[0].unit)))}
    EV[a], _info = D.detect(recs[a], D.ActivityParams(), thresholds=thr)
    n = len(X[a])
    REF[a] = {"inactive": D.inactive_seconds(EV[a], n, float(rules["activity_smooth_s"])),
              "active_s": D.per_second(EV[a], n)}


# ---------------------------------------------------------------- 3-4. modèles, prédictions
def fit(train_animals):
    return J.Model(CLASSES, states, default, rules, names, has_acc=True).fit(
        [X[a] for a in train_animals], [np.where(TRAIN[a], Y[a], -1) for a in train_animals])


model_all = fit(SCORED)
say(f"modèle (tous) : {sum(int(TRAIN[a].sum()) for a in SCORED) / 3600:.1f} h de {'+'.join(SCORED)}")
PRED, HOW = {}, {}
for a in animals:
    if a in SCORED:
        others = [b for b in SCORED if b != a]
        PRED[a] = fit(others).predict(X[a], full=True, ref=REF[a])
        HOW[a] = f"transfer: trained on rats {', '.join(others)}"
    else:
        PRED[a] = model_all.predict(X[a], full=True, ref=REF[a])
        HOW[a] = f"trained on rats {', '.join(SCORED)}"
    say(f"rat {a} : {HOW[a]}")
# comparaison sur les époques du scorage manuel (époque d'éveil = AW si ≥ 1 s d'AW) : J.to_epochs
EP = {a: J.to_epochs(PRED[a][0], CLASSES, *J.track_grid(man[a])) if man[a] is not None else PRED[a][0] for a in animals}
METRICS = {a: J.scoring_metrics(Y[a], EP[a], CLASSES) for a in animals if np.sum(Y[a] >= 0) >= 3600}   # ≥ 1 h scoré
pooled = J.scoring_metrics(np.concatenate([Y[a] for a in SCORED]), np.concatenate([EP[a] for a in SCORED]),
                           CLASSES)

# ---------------------------------------------------------------- 5. fichiers
codes = np.array([next(s.code for s in ref_man.states if s.label.strip().upper() == c) for c in CLASSES])
sts = [State(*s) for s in states]
OUTS = {}
for a in animals:
    rec = load_exp(exp_of(a))
    m = next((t for t in J.epoch_tracks(rec) if t.name == MANUAL), None)
    folder = os.path.join(OUT, a)
    os.makedirs(folder, exist_ok=True)
    out = unique_path(os.path.join(folder, f"{a}_autoscore.exp"))
    rec.tracks = []
    rec.path = os.path.abspath(out)
    rec.meta["id"] = uuid.uuid4().hex                   # enregistrement distinct de l'original
    if man[a] is not None:
        cp = new_epoch_track(rec, "Hypnogram (manual copy)", sts, epoch=m.epoch, rate=m.rate,
                             default=m.default, per_file=False)
        off = int(round((m.origin - cp.origin) * cp.rate))
        k = max(0, min(len(m.values), len(cp.values) - off))
        if off >= 0:
            cp.values[off:off + k] = m.values[:k]
        cp.dirty = True
    pred, _conf, post = PRED[a]
    t = new_epoch_track(rec, J.TRACK_NAME, sts, epoch=1.0, rate=1.0, default=default, per_file=False)
    J.put(t, codes[pred])
    td = new_epoch_track(rec, J.DENSITY_NAME, sts, epoch=1.0, rate=1.0, default=default, per_file=False)
    J.put(td, codes[pred])
    td.set_density(post.astype(np.float32), [int(c) for c in codes])
    act = new_event_track(rec, D.TRACK_NAME, [State(*x) for x in D.STATES])
    for e0, e1, c, com in D.as_events(EV[a]):
        act.add(e0, e1, c, com)
    save_exp(rec, out, save_tracks=True)
    csv_p = os.path.join(folder, f"{a}_hypnogram.csv")
    with open(csv_p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["second", "manual", "automatic"] + [f"p_{c}" for c in CLASSES] + ["movement_s"])
        lab = np.array(CLASSES + [""])
        for i in range(len(pred)):
            w.writerow([i, lab[Y[a][i]] if Y[a][i] >= 0 else "", CLASSES[pred[i]]] +
                       [f"{p:.3f}" for p in post[i]] + [f"{REF[a]['active_s'][i]:.2f}"])
    OUTS[a] = (out, csv_p)
    say("écrit :", out)

# ---------------------------------------------------------------- 6. rapport
L = []


def table(head, rows):
    L.append("| " + " | ".join(head) + " |")
    L.append("|" + "|".join(["---"] * len(head)) + "|")
    for r in rows:
        L.append("| " + " | ".join(r) + " |")
    L.append("")


def block(m, title):
    L.append(f"### {title}")
    L.append("")
    L.append(f"{m['hours']:.1f} h compared on the manual epochs. **Cohen's kappa {m['kappa']:.3f}**, accuracy "
             f"{100 * m['accuracy']:.1f} %, balanced accuracy {100 * m['balanced_accuracy']:.1f} %.")
    L.append("")
    L.append("Confusion matrix, % of each manual state (rows: manual, columns: automatic):")
    L.append("")
    table(["manual \\ automatic"] + CLASSES + ["% time (manual)"],
          [[c] + [f"{v:.1f}" for v in m["confusion_pct"][i]] + [f"{m['per_class'][c]['time_pct_ref']:.1f}"]
           for i, c in enumerate(CLASSES)])
    table(["state", "sensitivity", "specificity", "precision", "F1", "% time manual", "% time automatic"],
          [[c, f"{pc['recall']:.3f}", f"{pc['specificity']:.3f}", f"{pc['precision']:.3f}", f"{pc['f1']:.3f}",
            f"{pc['time_pct_ref']:.1f}", f"{pc['time_pct_test']:.1f}"] for c, pc in m["per_class"].items()])


L += ["# Automatic scoring — all rats", "",
      f"{time.strftime('%Y-%m-%d %H:%M')} — SnooPy (`tools/autoscore_rat.py`), data `{ROOT}` (read only).", "",
      "Default settings of Tools ▸ Automatic scoring (see ALGORITHM.md). Each fully scored rat is scored by a "
      "model trained on the OTHER fully scored rats (transfer, new animal); the other rats by a model trained "
      f"on all fully scored rats ({', '.join(SCORED)}). The automatic scoring is per second (wake second = AW if the animal moves during the whole second); "
      "for the comparison it is brought to the epochs of the manual scoring (majority state, wake counted as one "
      "state; a wake epoch is AW if it holds at least 1 s of AW).", ""]
L += ["## All fully scored rats (transfer, 24 h each)", ""]
block(pooled, "Pooled")
for a in animals:
    L += [f"## Rat {a}", "", f"Model: {HOW[a]}.", ""]
    if a in METRICS:
        block(METRICS[a], "Agreement with manual scoring" +
              ("" if a in SCORED else f" (scored part only: {np.mean(Y[a] >= 0):.0%} of the recording)"))
    else:
        L += ["No manual scoring.", ""]
L += ["## Time in each state (automatic, 24 h)", ""]
table(["rat"] + [f"{c} %" for c in CLASSES] + ["uncertain % (highest probability < 0.6)"],
      [[a] + [f"{100 * np.mean(PRED[a][0] == k):.1f}" for k in range(len(CLASSES))] +
       [f"{100 * np.mean(PRED[a][1] < 0.6):.1f}"] for a in animals])
L += ["## Files", ""] + [f"- `{o}`, `{c}`" for o, c in OUTS.values()] + [""]
open(os.path.join(OUT, "autoscoring_report.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
with open(os.path.join(OUT, "autoscoring_metrics.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["rat", "state", "metric", "value"])
    for a, m in [("pooled", pooled)] + list(METRICS.items()):
        for k in ("kappa", "accuracy", "balanced_accuracy", "macro_f1", "hours"):
            w.writerow([a, "", k, f"{m[k]:.4f}"])
        for c, pc in m["per_class"].items():
            for k, v in pc.items():
                w.writerow([a, c, k, f"{v:.4f}" if isinstance(v, float) else v])
        for i, c in enumerate(CLASSES):
            for j, c2 in enumerate(CLASSES):
                w.writerow([a, c, f"confusion_pct_to_{c2}", f"{m['confusion_pct'][i][j]:.2f}"])
say(f"rapport : {os.path.join(OUT, 'autoscoring_report.md')} | durée {time.perf_counter() - t_start:.0f} s")
