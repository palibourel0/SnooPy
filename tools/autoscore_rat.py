"""Essai du scorage automatique sur un dossier d'animaux (un sous-dossier par animal,
contenant un ancien .exp v1 nommé « .exp »).

Étapes :
  1. conversion au format PySleep actuel : <n>/Rat<n>.exp (nouveau fichier ; l'original,
     les .bin et les .H ne sont pas modifiés) ;
  2. descripteurs à 1 s (fenêtre spectrale de 5 s) pour chaque animal (cache temporaire) ;
  3. phase claire / sombre de chaque animal scoré : les 12 h les plus riches en sommeil ;
  4. apprentissage sur 2 h au milieu de la phase claire + 2 h au milieu de la phase sombre
     des animaux scorés ; évaluation sur le reste de leurs 24 h ;
  5. prédiction de tous les animaux -> <n>/Rat<n>_AUTO.exp (nouvel identifiant), pistes
     « Hypnogram AUTO » (1 s), « AUTO confiance » et, pour les animaux scorés, une COPIE
     « Hypnogram manuel » (le fichier converti garde sa propre piste).

Usage : python tools/autoscore_rat.py <dossier> <dossier cache> [animaux scorés, ex. 1,2,3]
"""
import json
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402

from pysleep.analysis import autoscore as A  # noqa: E402
from pysleep.io.exp import convert_to_v2, load_exp, new_epoch_track, save_exp  # noqa: E402
from pysleep.scoring.tracks import State  # noqa: E402

ROOT, CACHE = sys.argv[1], sys.argv[2]
SCORED = [s.strip() for s in (sys.argv[3] if len(sys.argv) > 3 else "1,2,3").split(",")]
CLASSES = ["AW", "QW", "SWS", "PS"]
os.makedirs(CACHE, exist_ok=True)
log = []


def say(*a):
    msg = " ".join(str(x) for x in a)
    print(msg, flush=True)
    log.append(msg)


animals = sorted(d for d in os.listdir(ROOT) if os.path.isfile(os.path.join(ROOT, d, ".exp")))
say("animaux :", animals, "| scorés :", SCORED)

# ---------------------------------------------------------------- 1. conversion
recs = {}
for a in animals:
    orig = os.path.join(ROOT, a, ".exp")
    conv = os.path.join(ROOT, a, f"Rat{a}.exp")
    if not os.path.isfile(conv):
        convert_to_v2(orig, conv)
        say(f"converti : {conv}")
    recs[a] = load_exp(conv)

# ---------------------------------------------------------------- 2. descripteurs
X, names = {}, None
for a in animals:
    cp = os.path.join(CACHE, f"feat_{a}.npz")
    if os.path.isfile(cp):
        d = np.load(cp, allow_pickle=True)
        X[a], names = d["X"], list(d["names"])
        continue
    t = time.perf_counter()
    X[a], names = A.features(recs[a])
    np.savez(cp, X=X[a], names=np.array(names, dtype=object))
    say(f"descripteurs rat {a} : {X[a].shape} en {time.perf_counter() - t:.0f} s "
        f"({recs[a].groups[0].fs:g} Hz)")


# ---------------------------------------------------------------- étiquettes (1 Hz)
def labels(rec, n):
    tr = next((t for t in rec.tracks if t.kind == "Epoch" and t.name == "Hypnogram"), None)
    y = np.full(n, -1, np.int32)
    if tr is None:
        return y, None
    code_of = {s.label.upper(): s.code for s in tr.states}
    v = np.asarray(tr.values)
    k0 = int(round(tr.origin * tr.rate))
    for ci, lab in enumerate(CLASSES):
        c = code_of.get(lab)
        if c is None:
            continue
        sel = np.zeros(n, bool)
        m = min(n, len(v) + k0) - k0
        sel[k0:k0 + m] = v[:m] == c
        y[sel] = ci
    return y, tr


Y, MAN = {}, {}
for a in animals:
    Y[a], MAN[a] = labels(recs[a], len(X[a]))

# ---------------------------------------------------------------- 3. jour / nuit
H = 3600


def light_phase_start(y):
    """Début (s) des 12 h les plus riches en sommeil (SWS + PS), fenêtre circulaire."""
    sleep = np.isin(y, [2, 3]).astype(float)
    hours = [sleep[h * H:(h + 1) * H].mean() for h in range(len(y) // H)]
    n = len(hours)
    best = max(range(n), key=lambda h: sum(hours[(h + i) % n] for i in range(12)))
    return best * H, hours


train_mask, test_mask = {}, {}
for a in SCORED:
    L, hours = light_phase_start(Y[a])
    n = len(Y[a])
    day = ((L + 5 * H) % n, (L + 7 * H) % n)
    night = ((L + 17 * H) % n, (L + 19 * H) % n)
    m = np.zeros(n, bool)
    for s0, s1 in (day, night):
        if s1 > s0:
            m[s0:s1] = True
        else:
            m[s0:] = True
            m[:s1] = True
    train_mask[a] = m
    test_mask[a] = ~m & (Y[a] >= 0)
    say(f"rat {a} : phase claire (+ de sommeil) à partir de {L / H:.0f} h ; apprentissage "
        f"{day[0] / H:.0f}–{day[1] / H:.0f} h (jour) et {night[0] / H:.0f}–{night[1] / H:.0f} h (nuit) ; "
        f"sommeil/h : " + " ".join(f"{x:.0%}" for x in hours))

# ---------------------------------------------------------------- 4. apprentissage et évaluation
Xtr = [X[a] for a in SCORED]
ytr = [np.where(train_mask[a], Y[a], -1) for a in SCORED]
model = A.AutoScorer(CLASSES, n_trees=400).fit(Xtr, ytr)
counts = {c: int(sum((y == i).sum() for y in ytr)) for i, c in enumerate(CLASSES)}
say(f"apprentissage : {sum(counts.values()) / H:.1f} h ({counts}) ; OOB {model.rf.oob_score_:.3f}")
say("transitions apprises (par seconde) :\n" + "\n".join(
    "   " + c + " " + " ".join(f"{p:.4f}" for p in row) for c, row in zip(CLASSES, model.A)))


def short_bouts(p, cls=0, max_s=4):
    """Nombre d'épisodes de la classe cls de durée <= max_s secondes."""
    x = np.r_[False, p == cls, False].astype(int)
    d = np.diff(x)
    starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
    return int(((ends - starts) <= max_s).sum())


results = {}
for strength in (0.0, 0.3, 0.6, 1.0):
    C = np.zeros((4, 4), int)
    shorts = 0
    for a in SCORED:
        P = model.proba(X[a])
        if strength == 0:
            pred = P.argmax(1)
        else:
            model.strength = strength
            pred, _ = model.predict(X[a])
        C += A.confusion(np.where(test_mask[a], Y[a], -1), pred, 4)
        shorts += short_bouts(pred)
    k = A.kappa(np.repeat(np.arange(4), C.sum(1)), np.concatenate(
        [np.repeat(np.arange(4), C[i]) for i in range(4)]), 4)
    f1 = A.f1_per_class(C)
    acc = np.trace(C) / C.sum()
    results[strength] = (k, f1, acc, C, shorts)
    say(f"lissage {strength:.1f} : kappa {k:.3f} | exactitude {acc:.3f} | F1 " +
        " ".join(f"{c}={v:.2f}" for c, v in zip(CLASSES, f1)) +
        f" | épisodes d'AW <= 4 s : {shorts}")

best = max(results, key=lambda s: results[s][0])
k, f1, acc, C, _sh = results[best]
say(f"\nmeilleur lissage : {best} (kappa {k:.3f})\nmatrice de confusion (lignes = manuel, colonnes = auto), "
    f"en heures :\n        " + "  ".join(f"{c:>6s}" for c in CLASSES))
for i, c in enumerate(CLASSES):
    say(f"   {c:4s} " + "  ".join(f"{C[i, j] / H:6.2f}" for j in range(4)))

# transfert vers un nouvel animal : apprentissage sur 2 animaux, test sur le 3e (24 h)
if len(SCORED) >= 3:
    ks = []
    for out in SCORED:
        ins = [a for a in SCORED if a != out]
        m2 = A.AutoScorer(CLASSES, n_trees=400, strength=best).fit(
            [X[a] for a in ins], [np.where(train_mask[a], Y[a], -1) for a in ins])
        pred, _ = m2.predict(X[out]) if best > 0 else (m2.proba(X[out]).argmax(1), None)
        ks.append(A.kappa(Y[out], pred, 4))
        say(f"transfert (appris sur {'+'.join(ins)}, testé sur tout le rat {out}) : kappa {ks[-1]:.3f}")

# importance des descripteurs
imp = sorted(zip(model.rf.feature_importances_, names + []), reverse=True)[:15]
say("descripteurs les plus utiles : " + ", ".join(f"{n} ({v:.3f})" for v, n in imp))

# ---------------------------------------------------------------- 5. prédiction -> fichiers AUTO
model.strength = best
for a in animals:
    rec = load_exp(os.path.join(ROOT, a, f"Rat{a}.exp"))
    auto = os.path.join(ROOT, a, f"Rat{a}_AUTO.exp")
    if os.path.exists(auto):
        say(f"{auto} existe déjà : non remplacé")
        continue
    pred, conf = model.predict(X[a]) if best > 0 else (model.proba(X[a]).argmax(1),
                                                       model.proba(X[a]).max(1))
    man = next((t for t in rec.tracks if t.kind == "Epoch" and t.name == "Hypnogram"), None)
    states = [State(s.code, s.label, s.key, s.color) for s in man.states] if man else \
        [State(0, "ND", "", "#808080")] + [State(i + 1, c, "", col) for i, (c, col) in
                                           enumerate(zip(CLASSES, ["#7aa2f7", "#9ece6a", "#bb9af7", "#f7768e"]))]
    code_of = {s.label.upper(): s.code for s in states}
    # le fichier AUTO ne réutilise AUCUNE piste du fichier converti (sinon sa description dans
    # Events/ changerait de propriétaire) : le scorage manuel y est COPIÉ dans une piste à part
    manual = man if man is not None and np.any(np.asarray(man.values) != man.default) else None
    rec.tracks = []
    rec.path = os.path.abspath(auto)
    rec.meta["id"] = uuid.uuid4().hex                     # identifiant propre : pistes distinctes
    if manual is not None:
        cp = new_epoch_track(rec, "Hypnogram manuel", [State(s_.code, s_.label, s_.key, s_.color)
                                                       for s_ in manual.states],
                             epoch=manual.epoch, rate=manual.rate, default=manual.default, per_file=False)
        off = int(round((manual.origin - cp.origin) * cp.rate))
        m_ = min(len(manual.values), len(cp.values) - off)
        cp.values[off:off + m_] = manual.values[:m_]
        cp.dirty = True
    tr = new_epoch_track(rec, "Hypnogram AUTO", states, epoch=1.0, rate=1.0, default=0, per_file=False)
    codes = np.array([code_of[c.upper()] for c in CLASSES])

    def put(track, vals):
        """vals[k] = seconde k de l'enregistrement ; values[0] = seconde `origin` de la piste."""
        off = int(round(track.origin * track.rate))
        k = np.arange(len(vals))
        j = k - off
        ok = (j >= 0) & (j < len(track.values))
        track.values[j[ok]] = vals[ok]
        track.dirty = True
    put(tr, codes[pred])
    cs = [State(1, "sûr (> 0,9)", "", "#9ece6a"), State(2, "moyen (0,6–0,9)", "", "#e0af68"),
          State(3, "incertain (< 0,6)", "", "#f7768e")]
    tc = new_epoch_track(rec, "AUTO confiance", cs, epoch=1.0, rate=1.0, default=0, per_file=False)
    cc = np.where(conf >= 0.9, 1, np.where(conf >= 0.6, 2, 3))
    put(tc, cc)
    save_exp(rec, auto, save_tracks=True)
    share = {c: float((pred == i).mean()) for i, c in enumerate(CLASSES)}
    say(f"écrit : {auto} | " + ", ".join(f"{c} {v:.0%}" for c, v in share.items()) +
        f" | incertain {np.mean(cc == 3):.1%} | épisodes d'AW <= 4 s : {short_bouts(pred)}")

with open(os.path.join(CACHE, "rapport.txt"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(log))
json.dump({"best_strength": best}, open(os.path.join(CACHE, "params.json"), "w"))
