"""Scorage automatique + détection des micro-éveils sur un dossier d'animaux (un sous-dossier
par animal contenant un ancien « .exp » ou un Rat<n>.exp), avec rapport de comparaison.

Même code que Outils ▸ Scorage automatique / Détection des micro-éveils (plugins pysleep.plugins.autoscore et microarousal) :
  1. conversion au format PySleep actuel si besoin : <n>/Rat<n>.exp (rien n'est modifié) ;
  2. descripteurs à 1 s (fenêtre spectrale de 2 s) ; cache dans <dossier cache> ;
  3. apprentissage : 2 h au milieu de la phase claire + 2 h au milieu de la phase sombre des
     animaux scorés (phase claire = 12 h les plus riches en sommeil) ;
  4. évaluation par animal scoré : heures non apprises, et transfert (appris sur les AUTRES
     animaux, testé sur les 24 h) ; matrices de confusion en %, kappa, F1, etc. ;
  5. nouveau fichier <n>/Rat<n>_autoscored.exp : « Automatic hypnogram », « Automatic
     hypnodensity » (probabilité de chaque état), et pour les animaux scorés la copie
     « Hypnogram (manual copy) » ;
  6. micro-éveils dans ce fichier, d'après l'hypnogramme automatique : piste « Micro-arousals » ;
  7. rapport : <dossier>/autoscoring_report.md + autoscoring_metrics.csv.

Usage : python tools/autoscore_rat.py <dossier> <dossier cache> [animaux scorés, ex. 1,2,3]
"""
import csv
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402

from pysleep.plugins.autoscore import scorer as A  # noqa: E402
from pysleep.plugins.autoscore import job as J  # noqa: E402
from pysleep.plugins.microarousal import detect as M  # noqa: E402
from pysleep.io.exp import convert_to_v2, load_exp, new_event_track, save_tracks  # noqa: E402
from pysleep.scoring.tracks import State  # noqa: E402

ROOT, CACHE = sys.argv[1], sys.argv[2]
SCORED = [s.strip() for s in (sys.argv[3] if len(sys.argv) > 3 else "1,2,3").split(",")]
CLASSES = ["AW", "QW", "SWS", "PS"]
SLEEP, WAKE, ACTIVE = ["SWS", "PS"], ["AW", "QW"], ["AW"]
MANUAL = "Hypnogram"
os.makedirs(CACHE, exist_ok=True)
t_start = time.perf_counter()


def say(*a):
    print(" ".join(str(x) for x in a), flush=True)


animals = sorted((d for d in os.listdir(ROOT) if os.path.isdir(os.path.join(ROOT, d))
                  and (os.path.isfile(os.path.join(ROOT, d, ".exp")) or os.path.isfile(os.path.join(ROOT, d, f"Rat{d}.exp")))),
                 key=lambda s: (len(s), s))
say("animaux :", animals, "| scorés :", SCORED)

# ---------------------------------------------------------------- 1-2. conversion, descripteurs
recs, X, names = {}, {}, None
for a in animals:
    conv = os.path.join(ROOT, a, f"Rat{a}.exp")
    if not os.path.isfile(conv):
        convert_to_v2(os.path.join(ROOT, a, ".exp"), conv)
        say(f"converti : {conv}")
    recs[a] = load_exp(conv)
    cp = os.path.join(CACHE, f"feat_w2i_{a}.npz")             # fenêtre 2 s, normalisation : inactivité
    if os.path.isfile(cp):
        d = np.load(cp, allow_pickle=True)
        X[a], names = d["X"], list(d["names"])
    else:
        t = time.perf_counter()
        X[a], names = A.features(recs[a])
        np.savez(cp, X=X[a], names=np.array(names, dtype=object))
        say(f"descripteurs rat {a} : {X[a].shape} en {time.perf_counter() - t:.0f} s")

# ---------------------------------------------------------------- étiquettes, périodes apprises
man, Y, TRAIN = {}, {}, {}
for a in animals:
    t = next((t for t in J.epoch_tracks(recs[a]) if t.name == MANUAL), None)
    man[a] = t if t is not None and np.any(np.asarray(t.values) != t.default) else None
    Y[a] = J.track_labels(man[a], len(X[a]), CLASSES)
for a in SCORED:
    TRAIN[a] = J.train_mask(Y[a], "phases", 2.0, sleep_idx=[CLASSES.index(c) for c in SLEEP])

states = [(s.code, s.label, s.key, s.color) for s in man[SCORED[0]].states]
default = man[SCORED[0]].default
rules = dict(J.DEFAULT_RULES)


def fit(train_animals):
    return J.Model(CLASSES, states, default, rules, names, has_acc=True).fit(
        [X[a] for a in train_animals], [np.where(TRAIN[a], Y[a], -1) for a in train_animals])


model = fit(SCORED)
say(f"modèle : appris sur {sum(int(TRAIN[a].sum()) for a in SCORED) / 3600:.1f} h ({'+'.join(SCORED)}) ; "
    f"précision hors échantillon {model.scorer.rf.oob_score_:.3f}")

# ---------------------------------------------------------------- évaluation
PRED = {a: model.predict(X[a], full=True) for a in animals}
evals = {}
for a in SCORED:
    p = PRED[a][0]
    held = J.scoring_metrics(Y[a], p, CLASSES, mask=~TRAIN[a])
    others = [b for b in SCORED if b != a]
    loo = J.scoring_metrics(Y[a], fit(others).predict(X[a])[0], CLASSES) if others else None
    evals[a] = {"held_out": held, "transfer": loo}
    say(f"rat {a} : heures non apprises kappa {held['kappa']:.3f}" +
        (f" | transfert (appris sur {'+'.join(others)}) kappa {loo['kappa']:.3f}" if loo else ""))
pool_y = np.concatenate([np.where(~TRAIN[a], Y[a], -1) for a in SCORED])
pool_p = np.concatenate([PRED[a][0] for a in SCORED])
pooled = J.scoring_metrics(pool_y, pool_p, CLASSES)

# ---------------------------------------------------------------- écriture + micro-éveils
outputs, ma = {}, {}
for a in animals:
    pred, _conf, post = PRED[a]
    out = J.write_result(os.path.join(ROOT, a, f"Rat{a}.exp"), model, pred, post, mode="file",
                         name=J.TRACK_NAME, copy_track=MANUAL if man[a] is not None else None)
    outputs[a] = out
    rec = load_exp(out)
    cp = os.path.join(CACHE, f"maF_{a}.npz")
    if os.path.isfile(cp):
        d = np.load(cp, allow_pickle=True)
        F, fn = d["F"], list(d["names"])
    else:
        F, fn = M.frame_features(rec, J.ChannelMap.guess(rec).resolve(rec, need_emg=False))
        np.savez(cp, F=F, names=np.array(fn, dtype=object))
    ma[a] = {}
    for src, label in ((J.TRACK_NAME, "automatic hypnogram"),):
        hyp = next((t for t in J.epoch_tracks(rec) if t.name == src), None)
        if hyp is None:
            continue
        by = {s.label.upper(): s.code for s in hyp.states}
        codes = M.frame_states(hyp, len(F))
        sl, wk, ac = ([by[c] for c in lst if c in by] for lst in (SLEEP, WAKE, ACTIVE))
        ev, info = M.detect(F, fn, codes, sl, wk, ac, **{k: v for k, v in M.DEFAULTS.items() if k != "micro"})
        st = M.summary(ev, info["context"], sl, labels={v: k for k, v in by.items()})
        trk = new_event_track(rec, M.TRACK_NAME, [State(*s) for s in M.TYPES])
        M.add_events(trk, ev)
        ma[a][label] = (ev, st)
    save_tracks(rec)
    say(f"écrit : {out} | " + " | ".join(
        f"{lab}: " + ", ".join(f"{k} {v['rate'][M.MA]:.0f} MA/h" for k, v in s[1].items()) for lab, s in ma[a].items()))

# ---------------------------------------------------------------- rapport
REP = os.path.join(ROOT, "autoscoring_report.md")
CSV = os.path.join(ROOT, "autoscoring_metrics.csv")
L = []


def table(head, rows):
    L.append("| " + " | ".join(head) + " |")
    L.append("|" + "|".join(["---"] * len(head)) + "|")
    for r in rows:
        L.append("| " + " | ".join(r) + " |")
    L.append("")


def block(m, title):
    L.append(f"#### {title}")
    L.append("")
    L.append(f"{m['hours']:.1f} h compared second by second. **Cohen's kappa {m['kappa']:.3f}**, accuracy "
             f"{100 * m['accuracy']:.1f} %, balanced accuracy {100 * m['balanced_accuracy']:.1f} %, "
             f"macro F1 {m['macro_f1']:.3f}.")
    L.append("")
    L.append("Confusion matrix in % of each manual state (rows: manual, columns: automatic; each row sums to 100 %):")
    L.append("")
    table(["manual \\ automatic"] + CLASSES + ["% of time (manual)"],
          [[c] + [f"{v:.1f}" for v in m["confusion_pct"][i]] + [f"{m['per_class'][c]['time_pct_ref']:.1f}"]
           for i, c in enumerate(CLASSES)])
    table(["state", "precision", "sensitivity (recall)", "specificity", "F1", "% time manual", "% time automatic",
           "episodes manual", "episodes automatic", "mean episode manual (s)", "mean episode automatic (s)"],
          [[c] + [f"{100 * pc['precision']:.1f} %", f"{100 * pc['recall']:.1f} %", f"{100 * pc['specificity']:.1f} %",
                  f"{pc['f1']:.3f}", f"{pc['time_pct_ref']:.1f}", f"{pc['time_pct_test']:.1f}",
                  str(pc["episodes_ref"]), str(pc["episodes_test"]), f"{pc['mean_episode_s_ref']:.0f}",
                  f"{pc['mean_episode_s_test']:.0f}"] for c, pc in m["per_class"].items()])


L.append("# Automatic scoring and micro-arousal detection — report")
L.append("")
L.append(f"{time.strftime('%Y-%m-%d %H:%M')} — PySleep, folder `{ROOT}`.")
L.append("")
L.append("## Method")
L.append("")
L.append(f"- Automatic scoring: random forest + hidden Markov model, 1-s resolution, 2-s spectral window, temporal "
         f"smoothing {rules['strength']}, no signal threshold. States: {', '.join(CLASSES)}.")
L.append(f"- Training: 2 h in the middle of the light phase + 2 h in the middle of the dark phase of rats "
         f"{', '.join(SCORED)} (light phase = the 12 h with the most sleep); "
         f"{sum(int(TRAIN[a].sum()) for a in SCORED) / 3600:.1f} h in total.")
L.append("- Evaluation: (1) *held-out hours*: the scored hours of each rat not used for training; (2) *transfer*: "
         "model trained on the OTHER scored rats only, tested on the whole 24 h of the rat (new animal).")
L.append("- Manual scoring has 5-s epochs, automatic scoring 1-s: comparison second by second; episode counts and "
         "durations differ partly because of this resolution.")
L.append("- Micro-arousals: continuous detection (0.25-s steps), learned on each recording from its hypnogram; "
         "event types Micro-arousal (cortical, with or without movement) and Micro-movement (motor signature, "
         "detected independently of micro-arousals); minimum duration 1 s (micro-arousal) / 0.5 s "
         "(micro-movement), maximum 15 s; no stable-sleep requirement before; searched with the automatic "
         "hypnogram.")
L.append("- Hypnodensity: probability of each state, second by second, in its own track (Automatic "
         "hypnodensity), next to the automatic hypnogram (most probable sequence).")
L.append("")
L.append("## Agreement with manual scoring (pooled held-out hours, rats " + ", ".join(SCORED) + ")")
L.append("")
block(pooled, "All scored rats")
for a in SCORED:
    L.append(f"## Rat {a}")
    L.append("")
    block(evals[a]["held_out"], "Held-out hours (same model as the files)")
    if evals[a]["transfer"]:
        block(evals[a]["transfer"], "Transfer: trained on the other rats only, tested on 24 h")
L.append("## Time in each state (automatic scoring, 24 h)")
L.append("")
table(["rat"] + [f"{c} %" for c in CLASSES] + ["uncertain % (highest probability < 0.6)"],
      [[a] + [f"{100 * np.mean(PRED[a][0] == k):.1f}" for k in range(len(CLASSES))] +
       [f"{100 * np.mean(PRED[a][1] < 0.6):.1f}"] for a in animals])
L.append("## Micro-arousals")
L.append("")
rows = []
for a in animals:
    for lab, (ev, st) in ma[a].items():
        for state, v in st.items():
            n_ma = v["n"][M.MA]
            rows.append([a, lab, state, f"{v['hours']:.1f}", str(n_ma), f"{v['rate'][M.MA]:.1f}",
                         f"{100 * v['ma_motor'] / n_ma:.0f}" if n_ma else "–", f"{v['median_s']:.2f}",
                         f"{v['rate'][M.MICRO]:.1f}"])
table(["rat", "hypnogram", "state", "hours", "micro-arousals", "per hour", "% with movement", "median duration (s)",
       "micro-movements per hour"], rows)
L.append("## Files")
L.append("")
for a in animals:
    L.append(f"- `{outputs[a]}`")
L.append("")
L.append("Rats 4 and 7 use the same .bin file (identical data): their results are identical.")
open(REP, "w", encoding="utf-8").write("\n".join(L) + "\n")

with open(CSV, "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["rat", "evaluation", "state", "metric", "value"])
    for a in SCORED:
        for ev_name, m in evals[a].items():
            if not m:
                continue
            for k in ("kappa", "accuracy", "balanced_accuracy", "macro_f1", "hours"):
                w.writerow([a, ev_name, "", k, f"{m[k]:.4f}"])
            for c, pc in m["per_class"].items():
                for k, v in pc.items():
                    w.writerow([a, ev_name, c, k, f"{v:.4f}" if isinstance(v, float) else v])
            for i, c in enumerate(CLASSES):
                for j, c2 in enumerate(CLASSES):
                    w.writerow([a, ev_name, c, f"confusion_pct_to_{c2}", f"{m['confusion_pct'][i][j]:.2f}"])
say(f"rapport : {REP}\nmétriques : {CSV}\ndurée totale : {time.perf_counter() - t_start:.0f} s")
