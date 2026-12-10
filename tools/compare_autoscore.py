"""Compare automatic-scoring variants on animals that are already scored.

Only READS the data folder: features and movement measure (cache), report and table are written
to <output folder> (must be outside the data folder).

Activity track: activity detection (activity plugin: accelerometer, threshold = background
noise + sensitivity) computed here for each animal.
Variants (normalisation x quiet wake):
  - norm : "inactive" (inactivity periods, automatic) / "activity" (seconds without movement in
           the activity track, smoothing --smooth s) / "all" (whole recording);
  - qw   : "learnt" (QW learnt: 4 states) / "activity" (3 learnt states: wake / SWS / PS, then
           each wake second is AW if it contains movement (--active s, default 1 s), QW
           otherwise; --epoch: epoch of the rule, default 5 s).
Evaluation: transfer (learnt on the OTHER animals, time slots of the recording clock each day,
--times, default "12:00-14:00, 00:00-02:00", tested on the 24 h of the animal) and held-out
hours (learnt on all). Plus the agreement of the manual AW / QW
scoring with the activity track alone (what the rule can reach).

To check on screen: a NEW recording per animal in the output folder,
<output folder>/<n>/<n>_comparison[_k].exp (never overwritten), which reads the original .bin
in place (relative paths, nothing copied or modified); its tracks (Events/): the copy of the
manual hypnogram, the activity track (events) and the hypnogram of each variant in transfer
("Automatic hypnogram (...)"). --no-exp: no such recordings.

Usage: python tools/compare_autoscore.py <animals folder> <output folder>
        [animals, e.g. 1,2,3,4,5] [--norm activity (default) | inactive,activity,all] [--qw learnt,activity]
        [--sens 3] [--smooth 10] [--epoch 5] [--active 1] [--trees 400] [--no-exp]
        [--times "12:00-14:00,00:00-02:00"]  (time slots learnt, recording clock, every day)
        [--thr 0.05] [--min-mvt 1]  (fixed VeDBA threshold in g and minimum movement duration in s;
                                     without --thr: learnt threshold, noise + --sens standard deviations)
        [--theta-delta] [--emg-ref] [--eeg-mean] [--rel-spectrum] [--flat-spectrum]   (trials: theta/delta
            ratio per EEG channel; EMG normalised on the reference like the EEG; EEG channels averaged into one)
        [--drop coherence,...]  (removed modalities: eeg, coherence, emg, movement, posture)
The report also gives the importance of each modality in the forest (model learnt on all).
One sub-folder per animal: <n>/<n>_v2.exp, <n>/Rat<n>.exp or <n>/<n>.exp (current format).
"""
import csv
import json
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
from snoopy.core import vigilance as V  # noqa: E402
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
DROP = [d for d in opt("--drop", "").split(",") if d]
THR = opt("--thr", "")
THR = float(THR) if THR else None
MIN_MVT = float(opt("--min-mvt", "0.1"))
CTX = opt("--ctx", "")
if CTX:
    V.CTX_S = tuple(float(x) for x in CTX.split(",") if float(x) > 0)
    V.context.__defaults__ = (V.STEP, V.CTX_S)
TRIALS = [t for t in ("--theta-delta", "--emg-ref", "--eeg-mean", "--rel-spectrum", "--flat-spectrum", "--all-ref")
          if t in sys.argv]
for t in TRIALS:
    sys.argv.remove(t)
if "--all-ref" in TRIALS:
    V.REF_MODALITIES = ("eeg", "coherence", "emg", "movement", "posture", "pulse")
elif "--emg-ref" in TRIALS:
    V.REF_MODALITIES = tuple(V.REF_MODALITIES) + ("emg",)


def trial_features(F, blocks):
    """Variantes d'essai des mesures brutes (copie ; le cache n'est pas modifié)."""
    F = dict(F)
    blocks = list(blocks)
    if "--eeg-mean" in TRIALS:
        eb = [b for b in blocks if b[1] == "eeg"]
        if len(eb) > 1:
            pre = [b[0] + " " for b in eb]
            names = ["EEG " + nm[len(pre[0]):] for nm in eb[0][2]]
            F["EEG"] = np.nanmean(np.stack([np.asarray(F[b[0]], np.float64) for b in eb]), axis=0)
            i0 = blocks.index(eb[0])
            blocks = [b for b in blocks if b[1] != "eeg"]
            blocks.insert(i0, ("EEG", "eeg", names))
    if "--rel-spectrum" in TRIALS:              # forme du spectre : bande - niveau moyen 1-45 Hz, + niveau
        for j, (name, mod, names) in enumerate(blocks):
            if mod != "eeg":
                continue
            hz = [k for k, nm in enumerate(names) if nm.endswith("Hz")]
            X = np.asarray(F[name], np.float64).copy()
            lvl = X[:, hz].mean(axis=1)
            X[:, hz] -= lvl[:, None]
            F[name] = np.hstack([X, lvl[:, None]])
            blocks[j] = (name, mod, list(names) + [f"{name} level"])
    if "--flat-spectrum" in TRIALS:             # spectre sans 1/f : bande - droite log-log ajustée sur 1-45 Hz
        for j, (name, mod, names) in enumerate(blocks):
            if mod != "eeg":
                continue
            hz = [k for k, nm in enumerate(names) if nm.endswith("Hz")]
            f = np.array([float(names[k][len(name) + 1:-2]) for k in hz])
            fit = f >= 1.0
            X = np.asarray(F[name], np.float64).copy()
            A = np.vstack([np.log10(f[fit]), np.ones(fit.sum())]).T
            Yb = np.nan_to_num(X[:, hz][:, fit])
            coef = np.linalg.lstsq(A, Yb.T, rcond=None)[0]            # (2, n) : pente, niveau
            X[:, hz] -= (np.log10(f)[:, None] * coef[0] + coef[1]).T
            F[name] = np.hstack([X, coef[1][:, None]])
            blocks[j] = (name, mod, list(names) + [f"{name} 1/f offset"])
    if "--theta-delta" in TRIALS:
        for j, (name, mod, names) in enumerate(blocks):
            if mod != "eeg":
                continue
            col = {nm[len(name) + 1:]: k for k, nm in enumerate(names)}
            th = [col[f"{c:g}Hz"] for c in (6.5, 7.5, 8.5)]
            de = [col[f"{c:g}Hz"] for c in (1.5, 2.5, 3.5)]
            X = np.asarray(F[name], np.float64)
            td = X[:, th].mean(axis=1) - X[:, de].mean(axis=1)
            F[name] = np.hstack([X, td[:, None]])
            blocks[j] = (name, mod, list(names) + [f"{name} theta/delta"])
    return F, blocks
WIN = V.WIN                                     # s : fenêtre spectrale (fixe, chaîne commune)
WRITE_EXP = "--no-exp" not in sys.argv
if not WRITE_EXP:
    sys.argv.remove("--no-exp")
ROOT, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
if os.path.normcase(OUT).startswith(os.path.normcase(ROOT) + os.sep) or os.path.normcase(OUT) == os.path.normcase(ROOT):
    sys.exit("the output folder must be OUTSIDE the data folder")
os.makedirs(OUT, exist_ok=True)
CLASSES = ["AW", "QW", "SWS", "PS"]
TIMES = J.parse_times(opt("--times", J.DEFAULT_TIMES))   # plages apprises (heure de l'enregistrement)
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
say("animals:", animals, "| normalisations:", NORMS, "| quiet wake:", QWS)

# ---------------------------------------------------------------- descripteurs (lecture seule)
RAW, Y, TW = {}, {}, {}
for a in animals:
    rec = load_exp(exp_of(a))
    TW[a] = J.times_for(rec, TIMES)
    man = next((t for t in J.epoch_tracks(rec) if t.name == MANUAL), None)
    cp = os.path.join(OUT, f"raw_v2_{a}.npz")                 # mesures de la chaîne commune (avant normalisation)
    if os.path.isfile(cp):
        d = np.load(cp, allow_pickle=True)
        blocks = json.loads(str(d["blocks"]))
        RAW[a] = ({b[0]: d[f"b{i}"] for i, b in enumerate(blocks)}, [tuple(b) for b in blocks])
    else:
        t = time.perf_counter()
        eeg, emg, acc = A.find_channels(rec)
        ex = V.Extractor({"eeg": eeg, "emg": [emg], "acc": acc or []}, label="role")
        F = ex.compute(rec.duration, 0.0)
        RAW[a] = (F, ex.blocks())
        np.savez(cp, blocks=np.array(json.dumps(ex.blocks())), **{f"b{i}": F[b[0]] for i, b in enumerate(ex.blocks())})
        say(f"features rat {a} in {time.perf_counter() - t:.0f} s")
    Y[a] = J.track_labels(man, len(next(iter(RAW[a][0].values()))), CLASSES)
    say(f"rat {a}: {np.mean(Y[a] >= 0):.0%} scored | " +
        ", ".join(f"{c} {np.mean(Y[a] == k):.0%}" for k, c in enumerate(CLASSES)))
states = [(s.code, s.label, s.key, s.color) for s in next(
    t for t in J.epoch_tracks(load_exp(exp_of(animals[0]))) if t.name == MANUAL).states]
TRAIN = {a: J.train_mask(Y[a], "times", times=TW[a]) for a in animals}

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
        say(f"movement measure rat {a} in {time.perf_counter() - t:.0f} s")
    fixed = None
    if THR is not None:
        g = V.acc_to_g(D.find_channels(rec)[0][0].unit)
        fixed = {"acc": float(np.log10(THR / g))}
    ev, info = D.detect(rec, D.ActivityParams(source="acc", sensitivity=SENS, min_s=MIN_MVT), meas=meas,
                        thresholds=fixed)
    n = len(Y[a])
    EVENTS[a], ACT_INFO[a] = ev, info
    REF[a] = {"inactive": D.inactive_seconds(ev, n, SMOOTH), "active_s": D.per_second(ev, n),
              "offset": J.grid_offset(rec, EPOCH)}
    mv = REF[a]["active_s"] > 0
    say(f"rat {a}: {info['n']} movements, {info['active_fraction']:.1%} of the time; seconds with movement: " +
        ", ".join(f"{c} {mv[Y[a] == k].mean():.0%}" for k, c in enumerate(CLASSES) if np.any(Y[a] == k)) +
        f"; inactive (smoothing {SMOOTH:g} s) {REF[a]['inactive'].mean():.0%}")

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
    say(f"rat {a}: manual AW/QW vs activity track: kappa {c['kappa']:.3f}, "
        f"QW F1 {c['per_class']['QW']['f1']:.3f}")


# ---------------------------------------------------------------- variantes
def fit(Xs, train_animals, norm, qw):
    rules = dict(J.DEFAULT_RULES, n_trees=TREES, norm=norm, qw="learnt" if qw == "split" else qw,
                 activity_smooth_s=SMOOTH,
                 qw_epoch_s=EPOCH, qw_active_s=ACTIVE)
    m = J.Model(CLASSES, states, 0, rules, Xs[0][1], has_acc=True).fit(
        [Xs[1][b] for b in train_animals], [np.where(TRAIN[b], Y[b], -1) for b in train_animals])
    m.rules["_split"] = qw == "split"
    return m


def predict(m, X, a, full=False):
    path, _conf, post = m.predict(X, full=True, ref=REF[a])
    if m.rules.get("_split"):                  # 4 états appris, puis éveil (AW ou QW prédit) séparé par l'activité
        path, post = A.split_wake_activity(path, post, REF[a]["active_s"], 0, 1, epoch_s=EPOCH,
                                           min_active_s=ACTIVE, offset_s=REF[a]["offset"])
    return (path, post) if full else path


results = []                    # (norm, qw, animal, eval, metrics)
MOD_OF = {}                     # descripteur -> modalité
IMPORTANCE = {}                 # (norm, qw) -> {modalité: part de l'importance}


def importance(m, names):
    imp = {}
    for nm, v in zip(names, m.scorer.rf.feature_importances_):
        ctx = nm.startswith("ctx±")
        base = nm.split(" ", 1)[1] if ctx else nm
        mod = MOD_OF.get(base, "?") + (" (contexte)" if ctx else "")
        imp[mod] = imp.get(mod, 0.0) + float(v)
    return dict(sorted(imp.items(), key=lambda kv: -kv[1]))
TRANSFER = {}                   # (norm, qw, animal) -> (classe, hypnodensité) de chaque seconde (transfert)
for norm in NORMS:
    Xn = {}
    for a in animals:
        F, blocks = RAW[a]
        blocks = [b for b in blocks if b[1] not in DROP]
        F, blocks = trial_features(F, blocks)
        n = len(next(iter(F.values())))
        Fz, desc = V.normalize(F, blocks, V.reference_rows(F, blocks, n, norm, REF[a]["inactive"]))
        Xn[a], names = V.design_matrix(Fz, desc)
        MOD_OF.update({nm: mod for _b, mod, nn in desc for nm in nn})
    Xs = ((None, names), Xn)
    for qw in QWS:
        t = time.perf_counter()
        m_all = fit(Xs, animals, norm, qw)
        IMPORTANCE[(norm, qw)] = importance(m_all, names)
        say(f"[{norm} / {qw}] importance: " + ", ".join(f"{k} {v:.1%}" for k, v in IMPORTANCE[(norm, qw)].items()))
        for a in animals:
            held = J.scoring_metrics(Y[a], predict(m_all, Xn[a], a), CLASSES, mask=~TRAIN[a])
            results.append((norm, qw, a, "held_out", held))
            others = [b for b in animals if b != a]
            TRANSFER[(norm, qw, a)] = predict(fit(Xs, others, norm, qw), Xn[a], a, full=True)
            loo = J.scoring_metrics(Y[a], TRANSFER[(norm, qw, a)][0], CLASSES)
            results.append((norm, qw, a, "transfer", loo))
            say(f"[{norm} / {qw}] rat {a}: held-out hours kappa {held['kappa']:.3f} | "
                f"transfer kappa {loo['kappa']:.3f}, QW F1 {loo['per_class']['QW']['f1']:.3f}")
        say(f"[{norm} / {qw}] {time.perf_counter() - t:.0f} s")


def pooled(norm, qw, ev):
    C = sum(np.array(r[4]["confusion"]) for r in results if r[:2] == (norm, qw) and r[3] == ev)
    S = len(CLASSES)
    y = np.repeat(np.repeat(np.arange(S), S), C.ravel())
    p = np.repeat(np.tile(np.arange(S), S), C.ravel())
    return J.scoring_metrics(y, p, CLASSES)


# ---------------------------------------------------------------- rapport
L = [f"# Automatic scoring: comparison of variants\n",
     f"Data: `{ROOT}` (read only). Animals: {', '.join(animals)}. States: {', '.join(CLASSES)}. "
     f"Training: time slots {', '.join(f'{a}-{b}' for a, b in TIMES)} (recording clock, every day) per animal; random forest {TREES} trees + HMM; spectral window {WIN:g} s; "
     f"activity track: accelerometer (VeDBA, moving mean {D.VEDBA_WIN:g} s), sensitivity {SENS:g}; \"activity\" normalisation: smoothing "
     f"{SMOOTH:g} s; \"activity\" quiet wake: AW if at least {ACTIVE:g} s of movement in the epoch "
     f"of {EPOCH:g} s.\n",
     "- **transfer**: learnt on the other animals, tested on the 24 h of the animal;",
     "- **held-out hours**: learnt on all, tested outside the learnt hours.\n",
     f"Common chain (snoopy/core/vigilance.py). Removed modalities: {', '.join(DROP) or 'none'}. Trials: {', '.join(TRIALS) or 'none'}; context +-{V.CTX_S} s. "
     f"Movement: {'learnt threshold' if THR is None else f'VeDBA > {THR:g} g'}, minimum duration {MIN_MVT:g} s.\n",
     "## Summary (all seconds of all animals pooled)\n",
     "| Normalisation | Quiet wake | Evaluation | kappa | accuracy | F1 AW | F1 QW | F1 SWS | F1 PS |",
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
L += ["\n## Importance of each modality (forest learnt on all animals)\n"]
for (norm, qw), imp in IMPORTANCE.items():
    L.append(f"- **{norm} / {qw}**: " + ", ".join(f"{k} {v:.1%}" for k, v in imp.items()))
L += ["\n## Per animal (transfer: kappa / F1 QW)\n",
      "| Normalisation | Quiet wake | " + " | ".join(f"rat {a}" for a in animals) + " |",
      "|---|---|" + "---|" * len(animals)]
for norm in NORMS:
    for qw in QWS:
        cells = []
        for a in animals:
            m = next(r[4] for r in results if r[:4] == (norm, qw, a, "transfer"))
            cells.append(f"{m['kappa']:.3f} / {m['per_class']['QW']['f1']:.3f}")
        L.append(f"| {norm} | {qw} | " + " | ".join(cells) + " |")
L += ["\n## Confusion matrices (transfer, % of each manual state; rows = manual)\n"]
for norm in NORMS:
    for qw in QWS:
        m = pooled(norm, qw, "transfer")
        L += [f"**{norm} / {qw}**\n", "| manual \\ auto | " + " | ".join(CLASSES) + " |",
              "|---|" + "---|" * len(CLASSES)]
        for k, c in enumerate(CLASSES):
            L.append(f"| {c} | " + " | ".join(f"{v:.1f}" for v in m["confusion_pct"][k]) + " |")
        L += ["", "| State | sensitivity | specificity | precision | F1 |", "|---|---|---|---|---|"]
        for c in CLASSES:
            q = m["per_class"][c]
            L.append(f"| {c} | {q['recall']:.3f} | {q['specificity']:.3f} | {q['precision']:.3f} | {q['f1']:.3f} |")
        L.append(f"\nkappa {m['kappa']:.3f}, accuracy {m['accuracy']:.3f}\n")
        say(f"[{norm} / {qw}] transfer, all seconds: kappa {m['kappa']:.3f}; confusion (rows = manual) "
            f"{m['confusion']}; " + "; ".join(
                f"{c} sens {m['per_class'][c]['recall']:.3f} spec {m['per_class'][c]['specificity']:.3f}" for c in CLASSES))
L += ["## Activity track\n",
      "| Rat | movements | % of time | " + " | ".join(f"seconds with movement in {c}" for c in CLASSES) +
      f" | inactive seconds (smoothing {SMOOTH:g} s) |", "|---|---|---|" + "---|" * len(CLASSES) + "---|"]
for a in animals:
    mv = REF[a]["active_s"] > 0
    L.append(f"| {a} | {ACT_INFO[a]['n']} | {ACT_INFO[a]['active_fraction']:.1%} | " +
             " | ".join(f"{mv[Y[a] == k].mean():.1%}" if np.any(Y[a] == k) else "-" for k in range(len(CLASSES))) +
             f" | {REF[a]['inactive'].mean():.1%} |")
L += ["\n## Manual AW / QW scoring compared with the activity track alone\n",
      f"Within manually scored wake: AW if the {EPOCH:g} s epoch contains at least {ACTIVE:g} s of "
      "movement, QW otherwise. Measures the agreement between this rule and the manual scoring.\n",
      "| Rat | kappa AW/QW | F1 QW | manual QW found (sensitivity) | rule QW confirmed (precision) |",
      "|---|---|---|---|---|"]
for a in animals:
    c = ceiling[a]
    q = c["per_class"]["QW"]
    L.append(f"| {a} | {c['kappa']:.3f} | {q['f1']:.3f} | {q['recall']:.3f} | {q['precision']:.3f} |")
L.append(f"\nDuration: {(time.perf_counter() - t_start) / 60:.0f} min.")
from snoopy.io.exp import unique_path  # noqa: E402
rep = unique_path(os.path.join(OUT, "comparison_report.md"))      # jamais d'écrasement
tab = os.path.splitext(rep)[0].replace("comparison_report", "comparison_metrics") + ".csv"
with open(rep, "w", encoding="utf-8") as fh:
    fh.write("\n".join(L) + "\n")
with open(tab, "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["norm", "qw", "animal", "evaluation", "kappa", "accuracy"] + [f"f1_{c}" for c in CLASSES])
    w.writerows(csv_rows)
say("report:", rep)

# ---------------------------------------------------------------- enregistrements de comparaison
NORM_TXT = {"inactive": "inactivity normalisation", "activity": "activity track normalisation",
            "all": "whole-recording normalisation"}
QW_TXT = {"learnt": "4 states learnt", "activity": "3 states + activity track",
          "split": "4 states learnt, wake split by activity track"}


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
        say("comparison recording:", write_comparison(a))
