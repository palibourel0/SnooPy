"""Comparaison de variantes du scorage automatique sur des animaux déjà scorés.

Ne fait que LIRE le dossier des données : descripteurs et mesure du mouvement (cache), rapport et
tableau sont écrits dans <dossier de sortie> (à choisir hors du dossier des données).

Piste d'activité : détection de l'activité (plugin activity : accéléromètre, seuil = bruit de
fond + sensibilité) calculée ici sur chaque animal.
Variantes (normalisation x éveil calme) :
  - norm : « inactive » (phases d'inactivité, automatique) / « activity » (secondes sans
           mouvement de la piste d'activité, lissage --smooth s) / « all » (tout l'enregistrement) ;
  - qw   : « learnt » (QW appris : 4 états) / « activity » (3 états appris : éveil / SWS / PS,
           puis chaque seconde d'éveil est AW si elle contient du mouvement (--active s,
           défaut 1 s), QW sinon ; --epoch : époque de la règle, défaut 5 s).
Évaluation : transfert (appris sur les AUTRES animaux, 2 h de jour + 2 h de nuit chacun,
testé sur les 24 h de l'animal) et heures non apprises (appris sur tous). Plus l'accord du
scorage manuel AW / QW avec la piste d'activité seule (ce que la règle peut atteindre).

Pour vérifier à l'écran : un NOUVEL enregistrement par animal dans le dossier de sortie,
<dossier de sortie>/<n>/<n>_comparison[_k].exp (jamais d'écrasement), qui lit les .bin
d'origine sur place (chemins relatifs, rien n'est copié ni modifié) ; ses pistes (Events/) :
la copie de l'hypnogramme manuel, la piste d'activité (événements) et l'hypnogramme de chaque
variante en transfert (« Automatic hypnogram (…) »). --no-exp : pas de ces enregistrements.

Usage : python tools/compare_autoscore.py <dossier des animaux> <dossier de sortie>
        [animaux, ex. 1,2,3,4,5] [--norm activity (défaut) | inactive,activity,all] [--qw learnt,activity]
        [--sens 3] [--smooth 10] [--epoch 5] [--active 1] [--trees 400] [--win 2] [--no-exp]
Un sous-dossier par animal : <n>/<n>_v2.exp, <n>/Rat<n>.exp ou <n>/<n>.exp (format actuel).
"""
import csv
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:       # noqa: BLE001
    pass
import numpy as np  # noqa: E402

from snoopy.io.exp import load_exp  # noqa: E402
from snoopy.plugins.autoscore import job as J  # noqa: E402
from snoopy.plugins.autoscore import scorer as A  # noqa: E402
from snoopy.plugins.activity import detect as D  # noqa: E402


def opt(name, default):
    if name in sys.argv:
        i = sys.argv.index(name)
        v = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return v
    return default


NORMS = opt("--norm", "activity").split(",")
QWS = opt("--qw", "learnt,activity").split(",")
SENS = float(opt("--sens", "3"))
SMOOTH = float(opt("--smooth", "10"))
EPOCH = float(opt("--epoch", "5"))
ACTIVE = float(opt("--active", "1"))
TREES = int(opt("--trees", "400"))
WIN = float(opt("--win", "2"))                 # s : fenêtre spectrale (descripteurs)
WRITE_EXP = "--no-exp" not in sys.argv
if not WRITE_EXP:
    sys.argv.remove("--no-exp")
ROOT, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
if os.path.normcase(OUT).startswith(os.path.normcase(ROOT) + os.sep) or os.path.normcase(OUT) == os.path.normcase(ROOT):
    sys.exit("le dossier de sortie doit être HORS du dossier des données")
os.makedirs(OUT, exist_ok=True)
CLASSES = ["AW", "QW", "SWS", "PS"]
SLEEP_IDX = [2, 3]
MANUAL = "Hypnogram"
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
say("animaux :", animals, "| normalisations :", NORMS, "| éveil calme :", QWS)

# ---------------------------------------------------------------- descripteurs (lecture seule)
RAW, Y, names0 = {}, {}, None
for a in animals:
    rec = load_exp(exp_of(a))
    man = next((t for t in J.epoch_tracks(rec) if t.name == MANUAL), None)
    cp = os.path.join(OUT, f"raw_w{WIN:g}_{a}.npz")
    if os.path.isfile(cp):
        d = np.load(cp, allow_pickle=True)
        RAW[a], names0 = d["F"], list(d["names"])
    else:
        t = time.perf_counter()
        eeg, emg, acc = A.find_channels(rec)
        RAW[a], names0 = A.raw_features(rec, win=WIN, chans=(eeg, emg, acc))
        np.savez(cp, F=RAW[a], names=np.array(names0, dtype=object))
        say(f"descripteurs rat {a} : {RAW[a].shape} en {time.perf_counter() - t:.0f} s")
    Y[a] = J.track_labels(man, len(RAW[a]), CLASSES)
    say(f"rat {a} : {np.mean(Y[a] >= 0):.0%} scoré | " +
        ", ".join(f"{c} {np.mean(Y[a] == k):.0%}" for k, c in enumerate(CLASSES)))
states = [(s.code, s.label, s.key, s.color) for s in next(
    t for t in J.epoch_tracks(load_exp(exp_of(animals[0]))) if t.name == MANUAL).states]
TRAIN = {a: J.train_mask(Y[a], "phases", 2.0, sleep_idx=SLEEP_IDX) for a in animals}

# ---------------------------------------------------------------- piste d'activité (lecture seule)
EVENTS, REF, ACT_INFO = {}, {}, {}
for a in animals:
    rec = load_exp(exp_of(a))
    cp = os.path.join(OUT, f"activity_vedba_{a}.npz")
    if os.path.isfile(cp):
        meas = {"acc": np.load(cp)["acc"]}
    else:
        t = time.perf_counter()
        meas = D.measure(rec, "acc")
        np.savez(cp, acc=meas["acc"])
        say(f"mesure du mouvement rat {a} en {time.perf_counter() - t:.0f} s")
    ev, info = D.detect(rec, D.ActivityParams(source="acc", sensitivity=SENS), meas=meas)
    n = len(RAW[a])
    EVENTS[a], ACT_INFO[a] = ev, info
    REF[a] = {"inactive": D.inactive_seconds(ev, n, SMOOTH), "active_s": D.per_second(ev, n),
              "offset": J.grid_offset(rec, EPOCH)}
    mv = REF[a]["active_s"] > 0
    say(f"rat {a} : {info['n']} mouvements, {info['active_fraction']:.1%} du temps ; secondes avec mouvement : " +
        ", ".join(f"{c} {mv[Y[a] == k].mean():.0%}" for k, c in enumerate(CLASSES) if np.any(Y[a] == k)) +
        f" ; inactives (lissage {SMOOTH:g} s) {REF[a]['inactive'].mean():.0%}")

# ---------------------------------------------------------------- accord manuel / piste d'activité
ceiling = {}
for a in animals:
    wake = (Y[a] == 0) | (Y[a] == 1)
    path = np.where(wake, 0, 2)
    post = np.zeros((len(path), 4))
    post[np.arange(len(path)), path] = 1
    split, _ = A.split_wake_activity(path, post, REF[a]["active_s"], 0, 1, epoch_s=EPOCH,
                                     min_active_s=ACTIVE, offset_s=REF[a]["offset"])
    ceiling[a] = J.scoring_metrics(np.where(wake, Y[a], -1), np.where(wake, split, -1), CLASSES[:2])
    c = ceiling[a]
    say(f"rat {a} : AW/QW manuel vs piste d'activité : kappa {c['kappa']:.3f}, "
        f"QW F1 {c['per_class']['QW']['f1']:.3f}")


# ---------------------------------------------------------------- variantes
def fit(Xs, train_animals, norm, qw):
    rules = dict(J.DEFAULT_RULES, win=WIN, n_trees=TREES, norm=norm, qw=qw, activity_smooth_s=SMOOTH,
                 qw_epoch_s=EPOCH, qw_active_s=ACTIVE)
    return J.Model(CLASSES, states, 0, rules, Xs[0][1], has_acc=True).fit(
        [Xs[1][b] for b in train_animals], [np.where(TRAIN[b], Y[b], -1) for b in train_animals])


def predict(m, X, a, full=False):
    path, _conf, post = m.predict(X, full=True, ref=REF[a])
    return (path, post) if full else path


results = []                    # (norm, qw, animal, eval, metrics)
TRANSFER = {}                   # (norm, qw, animal) -> (classe, hypnodensité) de chaque seconde (transfert)
for norm in NORMS:
    Xn = {}
    for a in animals:
        Xn[a], names = A.finish_features(RAW[a], names0, norm=norm, ref=REF[a]["inactive"])
    Xs = ((None, names), Xn)
    for qw in QWS:
        t = time.perf_counter()
        m_all = fit(Xs, animals, norm, qw)
        for a in animals:
            held = J.scoring_metrics(Y[a], predict(m_all, Xn[a], a), CLASSES, mask=~TRAIN[a])
            results.append((norm, qw, a, "held_out", held))
            others = [b for b in animals if b != a]
            TRANSFER[(norm, qw, a)] = predict(fit(Xs, others, norm, qw), Xn[a], a, full=True)
            loo = J.scoring_metrics(Y[a], TRANSFER[(norm, qw, a)][0], CLASSES)
            results.append((norm, qw, a, "transfer", loo))
            say(f"[{norm} / {qw}] rat {a} : heures non apprises kappa {held['kappa']:.3f} | "
                f"transfert kappa {loo['kappa']:.3f}, QW F1 {loo['per_class']['QW']['f1']:.3f}")
        say(f"[{norm} / {qw}] {time.perf_counter() - t:.0f} s")


def pooled(norm, qw, ev):
    C = sum(np.array(r[4]["confusion"]) for r in results if r[:2] == (norm, qw) and r[3] == ev)
    S = len(CLASSES)
    y = np.repeat(np.repeat(np.arange(S), S), C.ravel())
    p = np.repeat(np.tile(np.arange(S), S), C.ravel())
    return J.scoring_metrics(y, p, CLASSES)


# ---------------------------------------------------------------- rapport
L = [f"# Scorage automatique : comparaison des variantes\n",
     f"Données : `{ROOT}` (lecture seule). Animaux : {', '.join(animals)}. États : {', '.join(CLASSES)}. "
     f"Apprentissage : 2 h de jour + 2 h de nuit par animal ; forêt aléatoire {TREES} arbres + HMM ; fenêtre spectrale {WIN:g} s ; "
     f"piste d'activité : accéléromètre (VeDBA, moyenne glissante {D.VEDBA_WIN:g} s), sensibilité {SENS:g} ; normalisation « activity » : lissage "
     f"{SMOOTH:g} s ; éveil calme « activity » : AW si au moins {ACTIVE:g} s de mouvement dans l'époque "
     f"de {EPOCH:g} s.\n",
     "- **transfert** : appris sur les autres animaux, testé sur les 24 h de l'animal ;",
     "- **heures non apprises** : appris sur tous, testé hors des heures apprises.\n",
     "## Résumé (toutes les secondes des animaux réunies)\n",
     "| Normalisation | Éveil calme | Évaluation | kappa | exactitude | F1 AW | F1 QW | F1 SWS | F1 PS |",
     "|---|---|---|---|---|---|---|---|---|"]
csv_rows = []
for norm in NORMS:
    for qw in QWS:
        for ev in ("transfer", "held_out"):
            m = pooled(norm, qw, ev)
            f1 = [m["per_class"][c]["f1"] for c in CLASSES]
            L.append(f"| {norm} | {qw} | {ev} | {m['kappa']:.3f} | {m['accuracy']:.3f} | " +
                     " | ".join(f"{v:.3f}" for v in f1) + " |")
for r in results:
    m = r[4]
    csv_rows.append([r[0], r[1], r[2], r[3], f"{m['kappa']:.4f}", f"{m['accuracy']:.4f}"] +
                    [f"{m['per_class'][c]['f1']:.4f}" for c in CLASSES])
L += ["\n## Par animal (transfert : kappa / F1 QW)\n",
      "| Normalisation | Éveil calme | " + " | ".join(f"rat {a}" for a in animals) + " |",
      "|---|---|" + "---|" * len(animals)]
for norm in NORMS:
    for qw in QWS:
        cells = []
        for a in animals:
            m = next(r[4] for r in results if r[:4] == (norm, qw, a, "transfer"))
            cells.append(f"{m['kappa']:.3f} / {m['per_class']['QW']['f1']:.3f}")
        L.append(f"| {norm} | {qw} | " + " | ".join(cells) + " |")
L += ["\n## Matrices de confusion (transfert, % de chaque état manuel ; lignes = manuel)\n"]
for norm in NORMS:
    for qw in QWS:
        m = pooled(norm, qw, "transfer")
        L += [f"**{norm} / {qw}**\n", "| manuel \\ auto | " + " | ".join(CLASSES) + " |",
              "|---|" + "---|" * len(CLASSES)]
        for k, c in enumerate(CLASSES):
            L.append(f"| {c} | " + " | ".join(f"{v:.1f}" for v in m["confusion_pct"][k]) + " |")
        L.append("")
L += ["## Piste d'activité\n",
      "| Rat | mouvements | % du temps | " + " | ".join(f"secondes avec mouvement en {c}" for c in CLASSES) +
      f" | secondes inactives (lissage {SMOOTH:g} s) |", "|---|---|---|" + "---|" * len(CLASSES) + "---|"]
for a in animals:
    mv = REF[a]["active_s"] > 0
    L.append(f"| {a} | {ACT_INFO[a]['n']} | {ACT_INFO[a]['active_fraction']:.1%} | " +
             " | ".join(f"{mv[Y[a] == k].mean():.1%}" if np.any(Y[a] == k) else "-" for k in range(len(CLASSES))) +
             f" | {REF[a]['inactive'].mean():.1%} |")
L += ["\n## Scorage manuel AW / QW comparé à la piste d'activité seule\n",
      f"Dans l'éveil scoré à la main : AW si l'époque de {EPOCH:g} s contient au moins {ACTIVE:g} s de "
      "mouvement, QW sinon. Mesure l'accord entre cette règle et le scorage manuel.\n",
      "| Rat | kappa AW/QW | F1 QW | QW manuel retrouvé (sensibilité) | QW de la règle confirmé (précision) |",
      "|---|---|---|---|---|"]
for a in animals:
    c = ceiling[a]
    q = c["per_class"]["QW"]
    L.append(f"| {a} | {c['kappa']:.3f} | {q['f1']:.3f} | {q['recall']:.3f} | {q['precision']:.3f} |")
L.append(f"\nDurée : {(time.perf_counter() - t_start) / 60:.0f} min.")
from snoopy.io.exp import unique_path  # noqa: E402
rep = unique_path(os.path.join(OUT, "comparison_report.md"))      # jamais d'écrasement
tab = os.path.splitext(rep)[0].replace("comparison_report", "comparison_metrics") + ".csv"
with open(rep, "w", encoding="utf-8") as fh:
    fh.write("\n".join(L) + "\n")
with open(tab, "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["norm", "qw", "animal", "evaluation", "kappa", "accuracy"] + [f"f1_{c}" for c in CLASSES])
    w.writerows(csv_rows)
say("rapport :", rep)

# ---------------------------------------------------------------- enregistrements de comparaison
NORM_TXT = {"inactive": "inactivity normalisation", "activity": "activity track normalisation",
            "all": "whole-recording normalisation"}
QW_TXT = {"learnt": "4 states learnt", "activity": "3 states + activity track"}


def write_comparison(a):
    """<OUT>/<a>/<a>_comparison.exp : mêmes .bin (lus sur place), copie de l'hypnogramme manuel
    et un hypnogramme par variante. Rien n'est écrit dans le dossier des données."""
    import uuid
    from snoopy.io.exp import new_epoch_track, new_event_track, save_exp, unique_path
    from snoopy.scoring.tracks import State
    rec = load_exp(exp_of(a))
    man = next(t for t in J.epoch_tracks(rec) if t.name == MANUAL)
    folder = os.path.join(OUT, a)
    os.makedirs(folder, exist_ok=True)
    out = unique_path(os.path.join(folder, f"{a}_comparison.exp"))
    rec.tracks = []
    rec.path = os.path.abspath(out)
    rec.meta["id"] = uuid.uuid4().hex                   # enregistrement distinct de l'original
    sts = [State(s.code, s.label, s.key, s.color) for s in man.states]
    cp = new_epoch_track(rec, "Hypnogram (manual copy)", sts, epoch=man.epoch, rate=man.rate,
                         default=man.default, per_file=False)
    off = int(round((man.origin - cp.origin) * cp.rate))
    n = max(0, min(len(man.values), len(cp.values) - off))
    if off >= 0:
        cp.values[off:off + n] = man.values[:n]
    cp.dirty = True
    act = new_event_track(rec, D.TRACK_NAME, [State(*x) for x in D.STATES])
    for e0, e1, c, com in D.as_events(EVENTS[a]):
        act.add(e0, e1, c, com)
    code = {c: next(s.code for s in man.states if s.label.strip().upper() == c) for c in CLASSES}
    codes = np.array([code[c] for c in CLASSES])
    for norm in NORMS:
        for qw in QWS:
            pred, post = TRANSFER[(norm, qw, a)]
            name = f"Automatic hypnogram ({NORM_TXT[norm]}, {QW_TXT[qw]})"
            t = new_epoch_track(rec, name, sts, epoch=1.0, rate=1.0, default=man.default, per_file=False)
            J.put(t, codes[pred])
            td = new_epoch_track(rec, J.density_name(name), sts, epoch=1.0, rate=1.0, default=man.default,
                                 per_file=False)                  # hypnodensité : probabilités par état
            J.put(td, codes[pred])
            td.set_density(post.astype(np.float32), [int(c) for c in codes])
    save_exp(rec, out, save_tracks=True)
    return out


if WRITE_EXP:
    for a in animals:
        say("enregistrement de comparaison :", write_comparison(a))
