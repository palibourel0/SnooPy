"""Scorage automatique EN LOT, sans interface : apprendre un modèle, scorer des enregistrements.

Même code et mêmes réglages par défaut que Outils ▸ Scorage automatique (plugin
snoopy.plugins.autoscore) ; le modèle (.psmodel) est le même : appris ici, utilisable dans SnooPy,
et inversement. Documentation : docs/AUTOSCORE.md.

  python tools/autoscore_batch.py train <modèle.psmodel> <entrées…> [options]
  python tools/autoscore_batch.py score <modèle.psmodel> <entrées…> [options]
  python tools/autoscore_batch.py info  <modèle.psmodel>

Entrées : fichiers .exp, dossiers (tous les .exp dessous, sauf les *_autoscored*.exp) ou
@liste.txt (un chemin par ligne, # = commentaire). Les données (.bin, .H, .exp d'origine) ne sont
jamais modifiées : le scorage écrit de NOUVELLES pistes (dans Events/ de l'enregistrement) ou un
NOUVEAU .exp. `python tools/autoscore_batch.py train -h` : toutes les options.
"""
from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:       # noqa: BLE001
    pass
import numpy as np  # noqa: E402

from snoopy.plugins.autoscore import job as J  # noqa: E402
from snoopy.plugins.autoscore import scorer as A  # noqa: E402
from snoopy.io.exp import load_exp  # noqa: E402

CACHE_VERSION = 1
MIN_TEST_S = 1800          # kappa d'un fichier : au moins 30 min scorées hors apprentissage


def say(*a):
    print(" ".join(str(x) for x in a), flush=True)


# ---------------------------------------------------------------------------- entrées
def find_exps(items):
    """Fichiers .exp des entrées (fichiers, dossiers parcourus en profondeur, @liste.txt), sans doublon."""
    out = []
    for it in items:
        if it.startswith("@"):                           # chemins relatifs : par rapport à la liste
            base = os.path.dirname(os.path.abspath(it[1:]))
            with open(it[1:], encoding="utf-8") as fh:
                out += find_exps([os.path.join(base, ln.strip().strip('"')) for ln in fh
                                  if ln.strip() and not ln.lstrip().startswith("#")])
        elif os.path.isdir(it):
            found = sorted(glob.glob(os.path.join(it, "**", "*.exp"), recursive=True))
            out += [p for p in found if "_autoscored" not in os.path.basename(p).lower()
                    and not os.path.basename(p).startswith(".")]   # « .exp » : anciens SlipAnalysis
        elif os.path.isfile(it):
            out.append(it)
        else:
            raise SystemExit(f"entrée introuvable : {it}")
    return list(dict.fromkeys(os.path.abspath(p) for p in out))


def names(s):
    return [x.strip() for x in s.split(",") if x.strip()] if s else []


def channel_map(rec, a):
    """Voies devinées d'après les noms (comme la fenêtre), remplacées par celles des options."""
    cm = J.ChannelMap.guess(rec)
    if a.eeg:
        cm.eeg = names(a.eeg)
    if a.emg:
        cm.emg = a.emg
    if a.acc:
        cm.acc = [] if a.acc.lower() == "none" else names(a.acc)
    if a.ppg:
        cm.ppg = "" if a.ppg.lower() == "none" else a.ppg
    return cm


def describe(cm):
    return (f"EEG {', '.join(cm.eeg) or '?'} | EMG {cm.emg or '?'} | acc {', '.join(cm.acc) or 'non'} | "
            f"PPG {cm.ppg or 'non'}")


# ---------------------------------------------------------------------------- calcul (fil ou processus)
def _key(*parts):
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:20]


def prepare(path, cm, rules, use_acc, use_ppg, cache):
    """Mouvement (si les règles s'en servent) et descripteurs d'un enregistrement, mis en cache dans
    `cache` (.npz). -> (chemin du .npz des descripteurs, chemin du .npz du mouvement ou None).
    Fonction de niveau module : appelée aussi dans des processus séparés (--jobs)."""
    t0 = time.perf_counter()
    stamp = [os.path.abspath(path), os.path.getmtime(path), CACHE_VERSION]
    rec = load_exp(path)
    n = int(rec.duration // 1)
    act_file = None
    act = None
    if J.needs_activity(rules):
        src = rules.get("activity_source", J.DEFAULT_RULES["activity_source"])
        act_file = os.path.join(cache, "act_" + _key(stamp, src, rules.get("activity_track"),
                                                     float(rules.get("activity_smooth_s", 10.0)), n) + ".npz")
        if os.path.isfile(act_file):
            d = np.load(act_file)
            act = {"inactive": d["inactive"], "active_s": d["active_s"]}
        else:
            act = J.resolve_reference(J.reference(rec, rules, n), path, rules)
            np.savez(act_file, **act)
    norm = J.norm_of(rules)
    inact = act["inactive"] if (norm == "activity" and act is not None) else None
    sig = [rules.get(k, J.DEFAULT_RULES.get(k)) for k in ("pulse", "notch", "resample")]
    feat_file = os.path.join(cache, "feat_" + _key(stamp, cm.key(), use_acc, use_ppg, norm, sig,
                                                   None if inact is None else hashlib.sha1(
                                                       np.ascontiguousarray(inact).tobytes()).hexdigest()) + ".npz")
    if not os.path.isfile(feat_file):
        eeg, emg, acc = cm.resolve(rec)
        if use_acc and acc is None:
            raise ValueError(f"{path} : voies de l'accéléromètre absentes ou non choisies (--acc)")
        ppg = cm.ppg_channel(rec) if use_ppg else None
        if use_ppg and ppg is None:
            raise ValueError(f"{path} : voie PPG absente ou non choisie (--ppg)")
        X, nm = A.features(rec, (eeg, emg, acc if use_acc else None, ppg),
                           pulse=rules.get("pulse", J.DEFAULT_RULES["pulse"]), resample=rules.get("resample"),
                           notch=rules.get("notch", 0), norm=norm, ref=inact)
        tmp = feat_file[:-4] + f".{os.getpid()}.part.npz"
        np.savez(tmp, X=X, names=np.array(nm, dtype=object))
        os.replace(tmp, feat_file)
        say(f"  descripteurs : {os.path.basename(path)} ({rec.duration / 3600:.1f} h) en "
            f"{time.perf_counter() - t0:.0f} s")
    return feat_file, act_file


def load_prepared(files):
    feat_file, act_file = files
    d = np.load(feat_file, allow_pickle=True)          # fichier écrit par ce script
    act = None
    if act_file:
        a = np.load(act_file)
        act = {"inactive": a["inactive"], "active_s": a["active_s"]}
    return d["X"], list(d["names"]), act


def prepare_all(jobs_list, rules, use_acc, use_ppg, cache, n_jobs):
    """[(path, cm)] -> {path: (X, noms, mouvement)} ; en parallèle si n_jobs > 1."""
    out = {}
    if n_jobs > 1 and len(jobs_list) > 1:
        with ProcessPoolExecutor(max_workers=n_jobs) as ex:
            futs = {p: ex.submit(prepare, p, cm, rules, use_acc, use_ppg, cache) for p, cm in jobs_list}
            for p, f in futs.items():
                out[p] = load_prepared(f.result())
    else:
        for p, cm in jobs_list:
            out[p] = load_prepared(prepare(p, cm, rules, use_acc, use_ppg, cache))
    return out


class Cache:
    """Dossier de cache : celui de --cache (gardé), sinon temporaire (effacé à la fin)."""

    def __init__(self, folder):
        self.keep = bool(folder)
        self.path = os.path.abspath(folder) if folder else tempfile.mkdtemp(prefix="autoscore_")
        os.makedirs(self.path, exist_ok=True)

    def close(self):
        if not self.keep:
            shutil.rmtree(self.path, ignore_errors=True)


# ---------------------------------------------------------------------------- apprentissage
def cmd_train(a):
    t0 = time.perf_counter()
    if os.path.exists(a.model) and not a.overwrite:
        raise SystemExit(f"{a.model} existe déjà (--overwrite pour le remplacer)")
    rules = dict(J.DEFAULT_RULES)
    rules.update({"norm": a.norm, "qw": a.qw, "strength": a.strength, "notch": a.notch,
                  "activity_source": a.activity, "activity_track": a.activity_track,
                  "activity_smooth_s": a.activity_smooth, "resample": a.resample or None,
                  "pulse": [float(x) for x in names(a.pulse)] if a.pulse else J.DEFAULT_RULES["pulse"]})
    paths = find_exps(a.inputs)
    entries = []
    for p in paths:
        rec = load_exp(p)
        eps = J.epoch_tracks(rec)
        if a.track:
            tk = next((t for t in eps if t.name == a.track), None)
        else:                                            # comme la fenêtre : première piste scorée
            tk = next((t for t in eps if np.any(np.asarray(t.values) != t.default)), None)
        if tk is None or not np.any(np.asarray(tk.values) != tk.default):
            say(f"ignoré (pas de piste scorée{' « ' + a.track + ' »' if a.track else ''}) : {p}")
            continue
        cm = channel_map(rec, a)
        entries.append((p, rec, tk, cm))
        say(f"{os.path.basename(p)} : piste « {tk.name} », {describe(cm)}")
    if not entries:
        raise SystemExit("aucun enregistrement scoré")
    labels = list(dict.fromkeys(s.label.strip() for _p, _r, tk, _c in entries for s in J.track_states(tk)))
    classes = names(a.states) or labels
    sleep_labs = names(a.sleep) or [c for c in classes if c.upper() in J.SLEEP_LABELS]
    for _pass in range(2):                               # 2e passage : sans les états absents de la période
        sleep = [classes.index(c) for c in sleep_labs if c in classes]
        items = []
        for p, rec, tk, cm in entries:
            y = J.track_labels(tk, int(rec.duration // 1), classes)
            items.append((p, cm, y, J.train_mask(y, a.period, a.hours, sleep)))
        present = {int(k) for _p, _c, y, m in items for k in np.unique(y[m & (y >= 0)])}
        absent = [c for k, c in enumerate(classes) if k not in present]
        if not absent:
            break
        say("états absents de la période apprise (non appris) :", ", ".join(absent))
        classes = [c for c in classes if c not in absent]
    if len(classes) < 2:
        raise SystemExit("il faut au moins deux états appris")
    for p, _cm, y, _m in items:                          # piste presque vide : à signaler (scorage en cours ?)
        h = np.count_nonzero(y >= 0) / 3600
        if h < 1:
            say(f"attention : {os.path.basename(p)} : seulement {h * 60:.0f} min scorées dans les états appris")
    use_acc = all(cm.has_acc for *_x, cm in entries)
    use_ppg = all(cm.has_ppg for *_x, cm in entries)
    if len({len(cm.eeg) for *_x, cm in entries}) > 1:
        raise SystemExit("les enregistrements appris doivent avoir le même nombre de voies EEG (--eeg)")
    say(f"apprentissage : {len(items)} enregistrement(s) ; états {', '.join(classes)} (sommeil : "
        f"{', '.join(c for c in sleep_labs if c in classes)}) ; période {a.period}"
        f"{'' if a.period == 'all' else f' ({a.hours:g} h)'} ; accéléromètre {'oui' if use_acc else 'non'} ; "
        f"PPG {'oui' if use_ppg else 'non'}")
    cache = Cache(a.cache)
    try:
        data = prepare_all([(p, cm) for p, cm, _y, _m in items], rules, use_acc, use_ppg, cache.path, a.jobs)
    finally:
        cache.close()
    Xs, ys, tests, nm = [], [], [], None
    for p, _cm, y, m in items:
        X, nm, act = data[p]
        n = min(len(X), len(y))
        Xs.append(X[:n])
        ys.append(np.where(m[:n], y[:n], -1))
        tests.append((p, X[:n], np.where(~m[:n], y[:n], -1), act))
    cnt = {c: int(sum(np.count_nonzero(yy == k) for yy in ys)) for k, c in enumerate(classes)}
    tot = sum(cnt.values())
    say(f"secondes apprises : {tot / 3600:.1f} h (" + ", ".join(f"{c} {v / 3600:.2f} h" for c, v in cnt.items()) + ")")
    first = entries[0][2]
    states = [(s.code, s.label, s.key, s.color) for s in first.states]
    model = J.Model(classes, states, first.default, rules, nm, use_acc, use_ppg).fit(Xs, ys)
    model.info = {"hours": tot / 3600, "n_files": len(items), "files": [p for p, *_ in items],
                  "trained": time.strftime("%Y-%m-%d %H:%M"), "tool": "autoscore_batch"}
    say(f"forêt aléatoire : précision hors échantillon {model.scorer.rf.oob_score_:.3f}")
    grids = {p: J.track_grid(tk) for p, _r, tk, _c in entries}
    yt, pt = [], []
    for p, X, y, act in tests:                          # concordance sur les heures scorées non apprises
        n_test = np.count_nonzero(y >= 0)
        if 0 < n_test < MIN_TEST_S:                     # quelques secondes : kappa sans valeur
            say(f"  {os.path.basename(p)} : pas de kappa ({n_test / 60:.0f} min scorées non apprises seulement)")
        elif n_test:
            pred = J.to_epochs(model.predict(X, ref=act)[0], classes, *grids[p])
            rep = J.kappa_report(y, pred, classes)
            say(f"  {os.path.basename(p)} : kappa {rep['kappa']:.3f} ({n_test / 3600:.1f} h non apprises)")
            yt.append(y)
            pt.append(pred)
    if yt:
        rep = J.kappa_report(np.concatenate(yt), np.concatenate(pt), classes)
        model.info["kappa"] = rep["kappa"]
        say(f"concordance (heures non apprises, époques du scorage manuel) : kappa {rep['kappa']:.3f}, "
            f"exactitude {rep['accuracy']:.1%} ; F1 " + ", ".join(f"{c} {v:.2f}" for c, v in zip(classes, rep["f1"])))
    else:
        say("tout le scoré a été appris : pas de mesure de concordance")
    os.makedirs(os.path.dirname(os.path.abspath(a.model)), exist_ok=True)
    model.save(a.model)
    say(f"modèle écrit : {os.path.abspath(a.model)} ({time.perf_counter() - t0:.0f} s)")


# ---------------------------------------------------------------------------- scorage
def write_csv(path, rec, model, pred, conf, post, act):
    start = getattr(rec, "start", None)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["second", "clock", "state", "probability"] + [f"p_{c}" for c in model.classes] +
                   (["movement_s"] if act is not None else []))
        for i in range(len(pred)):
            clock = (start + timedelta(seconds=i)).strftime("%Y-%m-%d %H:%M:%S") if start else ""
            w.writerow([i, clock, model.classes[pred[i]], f"{conf[i]:.3f}"] + [f"{p:.3f}" for p in post[i]] +
                       ([f"{act['active_s'][i]:.2f}"] if act is not None and i < len(act["active_s"]) else []))


def cmd_score(a):
    t0 = time.perf_counter()
    model = J.Model.load(a.model)
    for k, v in (("strength", a.strength), ("activity_source", a.activity), ("activity_track", a.activity_track)):
        if v is not None:                               # règles non fixées à l'apprentissage
            model.rules[k] = v
    say(f"modèle : états {', '.join(model.classes)} ; {sum(1 for n in model.names if n.endswith(' 0.5Hz'))} EEG, EMG"
        f"{', accéléromètre' if model.has_acc else ''}{', PPG' if model.has_ppg else ''} ; "
        f"règles {json.dumps({k: model.rules.get(k) for k in ('norm', 'qw', 'activity_source', 'strength')})}")
    paths = find_exps(a.inputs)
    todo = []
    for p in paths:
        rec = load_exp(p)
        cm = channel_map(rec, a)
        if model.has_acc and not cm.has_acc:
            say(f"ignoré (pas d'accéléromètre, le modèle en demande un) : {p}")
            continue
        if model.has_ppg and not cm.has_ppg:
            say(f"ignoré (pas de voie PPG, le modèle en demande une) : {p}")
            continue
        todo.append((p, cm))
        say(f"{os.path.basename(p)} : {describe(cm)}")
    cache = Cache(a.cache)
    failed = []
    try:
        data = {}
        if a.jobs > 1:
            data = prepare_all(todo, model.rules, model.has_acc, model.has_ppg, cache.path, a.jobs)
        for p, cm in todo:
            try:
                X, nm, act = data[p] if p in data else load_prepared(
                    prepare(p, cm, model.rules, model.has_acc, model.has_ppg, cache.path))
                if list(nm) != list(model.names):
                    raise ValueError("voies incompatibles avec le modèle (même nombre de voies EEG, dans le même ordre)")
                pred, conf, post = model.predict(X, full=True, ref=act)
                if a.out_dir:
                    rel = os.path.splitext(os.path.basename(p))[0]
                    dest = os.path.join(a.out_dir, rel, f"{rel}_autoscored.exp")
                    out = J.write_result(p, model, pred, None if a.no_density else post, mode="file",
                                         name=a.name, copy_track=a.copy_track, dest=dest)
                else:
                    mode = a.out
                    if mode == "tracks" and load_exp(p).meta.get("version", 1) < 3:
                        mode = "file"                    # ancien format : jamais réécrit
                    out = J.write_result(p, model, pred, None if a.no_density else post, mode=mode,
                                         name=a.name, copy_track=a.copy_track)
                share = ", ".join(f"{c} {np.mean(pred == k):.0%}" for k, c in enumerate(model.classes))
                say(f"  {os.path.basename(p)} : {share} -> {out}")
                if a.csv:
                    from snoopy.io.exp import unique_path
                    tag = "".join(ch if ch.isalnum() else "_" for ch in a.name)
                    csv_p = unique_path(os.path.splitext(out)[0] + f"_{tag}.csv")      # jamais d'écrasement
                    write_csv(csv_p, load_exp(p), model, pred, conf, post, act)
                    say(f"    csv : {csv_p}")
            except Exception as e:      # noqa: BLE001  (un fichier en erreur n'arrête pas le lot)
                failed.append((p, f"{type(e).__name__}: {e}"))
                say(f"  ERREUR {os.path.basename(p)} : {e}")
    finally:
        cache.close()
    say(f"terminé : {len(todo) - len(failed)} scoré(s), {len(failed)} en erreur ({time.perf_counter() - t0:.0f} s)")
    if failed:
        sys.exit(1)


def cmd_info(a):
    m = J.Model.load(a.model)
    say(f"états : {', '.join(m.classes)}")
    say(f"voies : {sum(1 for n in m.names if n.endswith(' 0.5Hz'))} EEG, EMG"
        f"{', accéléromètre' if m.has_acc else ''}{', PPG' if m.has_ppg else ''} ; {len(m.names)} descripteurs")
    say("règles :", json.dumps(m.rules, ensure_ascii=False))
    say("apprentissage :", json.dumps(m.info, ensure_ascii=False, default=str))


# ---------------------------------------------------------------------------- options
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("model", help="fichier du modèle (.psmodel)")
        p.add_argument("inputs", nargs="+", help=".exp, dossiers ou @liste.txt")
        g = p.add_argument_group("voies (défaut : devinées d'après les noms : eeg…, emg…, accX/Y/Z…, ppg…)")
        g.add_argument("--eeg", help="voies EEG, dans l'ordre, ex. \"EEG1,EEG2\"")
        g.add_argument("--emg", help="voie EMG")
        g.add_argument("--acc", help="voies X,Y,Z de l'accéléromètre, ou none")
        g.add_argument("--ppg", help="voie PPG (pouls), ou none")
        p.add_argument("--cache", help="dossier de cache des descripteurs (gardé : relancer sans recalculer)")
        p.add_argument("--jobs", type=int, default=1, help="enregistrements calculés en parallèle (processus)")
        p.add_argument("--activity", choices=("compute", "track"), default=None if p.prog.endswith("score") else "compute",
                       help="mouvement : calculé (VeDBA > 0,05 g, ≥ 1 s) ou lu dans une piste d'événements")
        p.add_argument("--activity-track", default=None if p.prog.endswith("score") else "Activity",
                       help="nom de la piste d'événements de mouvement (--activity track)")
        p.add_argument("--strength", type=float, default=None if p.prog.endswith("score") else 0.1,
                       help="lissage HMM (0 = aucun, 0.1 = défaut, 1 = fort)")

    t = sub.add_parser("train", help="apprendre un modèle sur des enregistrements scorés à la main")
    common(t)
    t.add_argument("--track", help="piste de référence (défaut : la première piste d'époques scorée)")
    t.add_argument("--states", help="états appris, ex. \"AW,QW,SWS,PS\" (défaut : tous ceux de la piste)")
    t.add_argument("--sleep", help="états de sommeil (pour trouver le jour), défaut d'après les noms")
    t.add_argument("--period", choices=("phases", "first", "all"), default="phases",
                   help="période apprise : N h milieu du jour + N h milieu de la nuit / N premières heures / tout")
    t.add_argument("--hours", type=float, default=2.0, help="N (h), défaut 2")
    t.add_argument("--norm", choices=("inactive", "inactive_daily", "activity", "all"), default="inactive")
    t.add_argument("--qw", choices=J.QW_MODES, default="split")
    t.add_argument("--activity-smooth", type=float, default=10.0, help="s, pour --norm activity")
    t.add_argument("--notch", type=int, choices=(0, 50, 60), default=0)
    t.add_argument("--pulse", help="plage du pouls (bpm), ex. \"200,700\" (rat) ou \"40,180\" (humain)")
    t.add_argument("--resample", type=float, default=0, help="Hz : fréquence commune (défaut : aucune)")
    t.add_argument("--overwrite", action="store_true", help="remplacer le modèle s'il existe")
    t.set_defaults(fn=cmd_train)

    s = sub.add_parser("score", help="scorer des enregistrements avec un modèle")
    common(s)
    s.add_argument("--out", choices=("tracks", "file"), default="tracks",
                   help="nouvelles pistes dans l'enregistrement (défaut) ou nouveau <nom>_autoscored.exp à côté")
    s.add_argument("--out-dir", help="nouveau .exp dans <dossier>/<nom>/<nom>_autoscored.exp (données intactes)")
    s.add_argument("--name", default=J.TRACK_NAME, help=f"nom de la piste (défaut « {J.TRACK_NAME} »)")
    s.add_argument("--no-density", action="store_true", help="sans piste d'hypnodensité")
    s.add_argument("--copy-track", help="nouveau .exp : y copier cette piste (ex. le scorage manuel)")
    s.add_argument("--csv", action="store_true", help="aussi un .csv seconde par seconde (état, probabilités)")
    s.set_defaults(fn=cmd_score)

    i = sub.add_parser("info", help="décrire un modèle")
    i.add_argument("model")
    i.set_defaults(fn=cmd_info)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
