"""BATCH automatic scoring, without the GUI: train a model, score recordings.

Same code and same defaults as Tools > Automatic scoring (plugin snoopy.plugins.autoscore); the
model (.psmodel) is the same: trained here, usable in SnooPy, and the other way round.
Documentation: docs/AUTOSCORE.md.

  python tools/autoscore_batch.py train <model.psmodel> <inputs…> [options]
  python tools/autoscore_batch.py score <model.psmodel> <inputs…> [options]
  python tools/autoscore_batch.py info  <model.psmodel>

Inputs: .exp files, folders (all .exp below, except *_autoscored*.exp) or @list.txt (one path per
line, # = comment). The data (.bin, .H, original .exp) are never modified: scoring writes NEW
tracks (in the recording's Events/) or a NEW .exp. `python tools/autoscore_batch.py train -h`:
all options.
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
            raise SystemExit(f"input not found: {it}")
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
    return (f"EEG {', '.join(cm.eeg) or '?'} | EMG {cm.emg or '?'} | acc {', '.join(cm.acc) or 'no'} | "
            f"PPG {cm.ppg or 'no'}")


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
            raise ValueError(f"{path}: accelerometer channels missing or not chosen (--acc)")
        ppg = cm.ppg_channel(rec) if use_ppg else None
        if use_ppg and ppg is None:
            raise ValueError(f"{path}: PPG channel missing or not chosen (--ppg)")
        X, nm = A.features(rec, (eeg, emg, acc if use_acc else None, ppg),
                           pulse=rules.get("pulse", J.DEFAULT_RULES["pulse"]), resample=rules.get("resample"),
                           notch=rules.get("notch", 0), norm=norm, ref=inact)
        tmp = feat_file[:-4] + f".{os.getpid()}.part.npz"
        np.savez(tmp, X=X, names=np.array(nm, dtype=object))
        os.replace(tmp, feat_file)
        say(f"  features: {os.path.basename(path)} ({rec.duration / 3600:.1f} h) in "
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
        raise SystemExit(f"{a.model} already exists (--overwrite to replace it)")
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
            which = f' "{a.track}"' if a.track else ""
            say(f"skipped (no scored track{which}): {p}")
            continue
        cm = channel_map(rec, a)
        entries.append((p, rec, tk, cm))
        say(f"{os.path.basename(p)}: track \"{tk.name}\", {describe(cm)}")
    if not entries:
        raise SystemExit("no scored recording")
    labels = list(dict.fromkeys(s.label.strip() for _p, _r, tk, _c in entries for s in J.track_states(tk)))
    classes = names(a.states) or labels
    aliases = {}
    if rules["qw"] == "wake":                            # un seul éveil : le QW du scorage compté comme AW
        classes, aliases = J.merge_wake(classes)
    q, fell = J.fallback_qw(rules, classes)
    if fell:
        rules["qw"] = q
        say("no active wake + quiet wake pair among the learnt states: wake is not split by movement")
    times = None
    if a.period == "times":                              # plages horaires (heure de l'enregistrement)
        try:
            times = J.parse_times(a.times)
        except ValueError as e:
            raise SystemExit(f"--times: {e} (expected e.g. \"12:00-14:00,00:00-02:00\")")
    try:
        days = J.parse_days(a.days)
    except ValueError as e:
        raise SystemExit(f"--days: {e} (expected e.g. \"2\" or \"1,3-4\")")
    if days:
        say("training days:", J.format_days(days), "(day 1 = calendar day the recording starts)")
    for _pass in range(2):                               # 2e passage : sans les états absents de la période
        items = []
        for p, rec, tk, cm in entries:
            y = J.track_labels(tk, int(rec.duration // 1), classes, aliases)
            try:
                tw = J.times_for(rec, times) if times else None
            except ValueError as e:
                raise SystemExit(f"{os.path.basename(p)}: {e}")
            try:
                m = J.train_mask(y, a.period, a.hours, times=tw, days=days, start=J.clock_seconds(rec.start))
            except ValueError as e:
                raise SystemExit(f"{os.path.basename(p)}: {e}")
            items.append((p, cm, y, m))
        present = {int(k) for _p, _c, y, m in items for k in np.unique(y[m & (y >= 0)])}
        absent = [c for k, c in enumerate(classes) if k not in present]
        if not absent:
            break
        say("states absent from the training period (not learnt):", ", ".join(absent))
        classes = [c for c in classes if c not in absent]
    if len(classes) < 2:
        raise SystemExit("at least two learnt states are needed")
    for p, _cm, y, _m in items:                          # piste presque vide : à signaler (scorage en cours ?)
        h = np.count_nonzero(y >= 0) / 3600
        if h < 1:
            say(f"warning: {os.path.basename(p)}: only {h * 60:.0f} min scored in the learnt states")
    use_acc = all(cm.has_acc for *_x, cm in entries)
    use_ppg = all(cm.has_ppg for *_x, cm in entries)
    if len({len(cm.eeg) for *_x, cm in entries}) > 1:
        raise SystemExit("the training recordings must have the same number of EEG channels (--eeg)")
    say(f"training: {len(items)} recording(s); states {', '.join(classes)}; period {a.period}"
        f"{f' ({a.hours:g} h)' if a.period == 'first' else ''}"
        f"{'; time slots ' + ', '.join(f'{x}-{y}' for x, y in times) if times else ''}; accelerometer {'yes' if use_acc else 'no'}; "
        f"PPG {'yes' if use_ppg else 'no'}")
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
    say(f"seconds learnt: {tot / 3600:.1f} h (" + ", ".join(f"{c} {v / 3600:.2f} h" for c, v in cnt.items()) + ")")
    first = entries[0][2]
    states = [(s.code, s.label, s.key, s.color) for s in first.states]
    model = J.Model(classes, states, first.default, rules, nm, use_acc, use_ppg).fit(Xs, ys)
    model.info = {"hours": tot / 3600, "n_files": len(items), "files": [p for p, *_ in items],
                  "trained": time.strftime("%Y-%m-%d %H:%M"), "tool": "autoscore_batch"}
    if days:
        model.info["days"] = list(days)
    say(f"random forest: out-of-bag accuracy {model.scorer.rf.oob_score_:.3f}")
    grids = {p: J.track_grid(tk) for p, _r, tk, _c in entries}
    yt, pt = [], []
    for p, X, y, act in tests:                          # concordance sur les heures scorées non apprises
        n_test = np.count_nonzero(y >= 0)
        if 0 < n_test < MIN_TEST_S:                     # quelques secondes : kappa sans valeur
            say(f"  {os.path.basename(p)}: no kappa (only {n_test / 60:.0f} min scored and not learnt)")
        elif n_test:
            pred = J.to_epochs(model.predict(X, ref=act)[0], classes, *grids[p])
            rep = J.kappa_report(y, pred, classes)
            say(f"  {os.path.basename(p)}: kappa {rep['kappa']:.3f} ({n_test / 3600:.1f} h not learnt)")
            yt.append(y)
            pt.append(pred)
    if yt:
        rep = J.kappa_report(np.concatenate(yt), np.concatenate(pt), classes)
        model.info["kappa"] = rep["kappa"]
        say(f"agreement (hours not learnt, manual scoring epochs): kappa {rep['kappa']:.3f}, "
            f"accuracy {rep['accuracy']:.1%}; F1 " + ", ".join(f"{c} {v:.2f}" for c, v in zip(classes, rep["f1"])))
    else:
        say("everything scored was learnt: no agreement measure")
    os.makedirs(os.path.dirname(os.path.abspath(a.model)), exist_ok=True)
    model.save(a.model)
    say(f"model written: {os.path.abspath(a.model)} ({time.perf_counter() - t0:.0f} s)")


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
    say(f"model: states {', '.join(model.classes)}; {sum(1 for n in model.names if n.endswith(' 0.5Hz'))} EEG, EMG"
        f"{', accelerometer' if model.has_acc else ''}{', PPG' if model.has_ppg else ''}; "
        f"rules {json.dumps({k: model.rules.get(k) for k in ('norm', 'qw', 'activity_source', 'strength')})}")
    paths = find_exps(a.inputs)
    todo = []
    for p in paths:
        rec = load_exp(p)
        cm = channel_map(rec, a)
        if model.has_acc and not cm.has_acc:
            say(f"skipped (no accelerometer, the model needs one): {p}")
            continue
        if model.has_ppg and not cm.has_ppg:
            say(f"skipped (no PPG channel, the model needs one): {p}")
            continue
        todo.append((p, cm))
        say(f"{os.path.basename(p)}: {describe(cm)}")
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
                    raise ValueError("channels incompatible with the model (same number of EEG channels, in the same order)")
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
                say(f"  {os.path.basename(p)}: {share} -> {out}")
                if a.csv:
                    from snoopy.io.exp import unique_path
                    tag = "".join(ch if ch.isalnum() else "_" for ch in a.name)
                    csv_p = unique_path(os.path.splitext(out)[0] + f"_{tag}.csv")      # jamais d'écrasement
                    write_csv(csv_p, load_exp(p), model, pred, conf, post, act)
                    say(f"    csv: {csv_p}")
            except Exception as e:      # noqa: BLE001  (un fichier en erreur n'arrête pas le lot)
                failed.append((p, f"{type(e).__name__}: {e}"))
                say(f"  ERROR {os.path.basename(p)}: {e}")
    finally:
        cache.close()
    say(f"done: {len(todo) - len(failed)} scored, {len(failed)} failed ({time.perf_counter() - t0:.0f} s)")
    if failed:
        sys.exit(1)


def cmd_info(a):
    m = J.Model.load(a.model)
    say(f"states: {', '.join(m.classes)}")
    say(f"channels: {sum(1 for n in m.names if n.endswith(' 0.5Hz'))} EEG, EMG"
        f"{', accelerometer' if m.has_acc else ''}{', PPG' if m.has_ppg else ''}; {len(m.names)} features")
    say("rules:", json.dumps(m.rules, ensure_ascii=False))
    say("training:", json.dumps(m.info, ensure_ascii=False, default=str))


# ---------------------------------------------------------------------------- options
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("model", help="model file (.psmodel)")
        p.add_argument("inputs", nargs="+", help=".exp files, folders or @list.txt")
        g = p.add_argument_group("channels (default: guessed from the names: eeg…, emg…, accX/Y/Z…, ppg…)")
        g.add_argument("--eeg", help="EEG channels, in order, e.g. \"EEG1,EEG2\"")
        g.add_argument("--emg", help="EMG channel")
        g.add_argument("--acc", help="accelerometer X,Y,Z channels, or none")
        g.add_argument("--ppg", help="PPG (pulse) channel, or none")
        p.add_argument("--cache", help="feature cache folder (kept: run again without recomputing)")
        p.add_argument("--jobs", type=int, default=1, help="recordings computed in parallel (processes)")
        p.add_argument("--activity", choices=("compute", "track"), default=None if p.prog.endswith("score") else "compute",
                       help="movement: computed (VeDBA > 0.05 g, >= 1 s) or read from an event track")
        p.add_argument("--activity-track", default=None if p.prog.endswith("score") else "Activity",
                       help="name of the movement event track (--activity track)")
        p.add_argument("--strength", type=float, default=None if p.prog.endswith("score") else 0.1,
                       help="HMM smoothing (0 = none, 0.1 = default, 1 = strong)")

    t = sub.add_parser("train", help="train a model on hand-scored recordings")
    common(t)
    t.add_argument("--track", help="reference track (default: the first scored epoch track)")
    t.add_argument("--states", help="learnt states, e.g. \"AW,QW,SWS,PS\" (default: all those of the track)")
    t.add_argument("--period", choices=("times", "first", "all"), default="times",
                   help="training period: chosen time slots every day / first N hours / all (default: times)")
    t.add_argument("--times", default=J.DEFAULT_TIMES,
                   help=f"time slots learnt, recording clock, every day (default: \"{J.DEFAULT_TIMES}\")")
    t.add_argument("--hours", type=float, default=2.0, help="N (h) for --period first, default 2")
    t.add_argument("--days", default="",
                   help="training days, Nth calendar day of each recording (day 1 = the day it starts), "
                        "e.g. \"2\" or \"1,3-4\"; a time slot counts for the day it starts (default: all days)")
    t.add_argument("--norm", choices=("inactive", "inactive_daily", "activity", "all"), default="inactive",
                   help="normalisation reference (default: inactive)")
    t.add_argument("--qw", choices=J.QW_MODES, default="split", help="quiet wake: split (default) / learnt / activity / wake = one wake state, AW and QW merged, "
                        "no separation")
    t.add_argument("--activity-smooth", type=float, default=10.0, help="s, for --norm activity (default 10)")
    t.add_argument("--notch", type=int, choices=(0, 50, 60), default=0, help="EEG mains notch, Hz (default: 0 = none)")
    t.add_argument("--pulse", help="pulse range (bpm), default \"200,700\" (rat); human: \"40,180\"")
    t.add_argument("--resample", type=float, default=0, help="Hz: common rate (default: none)")
    t.add_argument("--overwrite", action="store_true", help="replace the model if it exists")
    t.set_defaults(fn=cmd_train)

    s = sub.add_parser("score", help="score recordings with a model")
    common(s)
    s.add_argument("--out", choices=("tracks", "file"), default="tracks",
                   help="new tracks in the recording (default) or a new <name>_autoscored.exp next to it")
    s.add_argument("--out-dir", help="new .exp in <folder>/<name>/<name>_autoscored.exp (data untouched)")
    s.add_argument("--name", default=J.TRACK_NAME, help=f"track name (default \"{J.TRACK_NAME}\")")
    s.add_argument("--no-density", action="store_true", help="without hypnodensity track")
    s.add_argument("--copy-track", help="new .exp: copy this track into it (e.g. the manual scoring)")
    s.add_argument("--csv", action="store_true", help="also a per-second .csv (state, probabilities)")
    s.set_defaults(fn=cmd_score)

    i = sub.add_parser("info", help="describe a model")
    i.add_argument("model")
    i.set_defaults(fn=cmd_info)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
