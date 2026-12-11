# Automatic scoring — technical guide and batch work

This document explains how to **train** a scoring model and **score** recordings **without
opening SnooPy**, from the command line or from your own Python scripts, to process dozens of
animals at once.

It complements:

- the manual (§ 10.4) for the *Tools ▸ Automatic scoring* window;
- [FORMAT.md](FORMAT.md) for the details of the files.

The code is the same everywhere: the `snoopy/plugins/autoscore/` plugin. A `.psmodel` model
trained on the command line opens in the window (*Use a saved model*), and the other way round.

---

## Contents

1. [Overview](#1-overview)
2. [Setting up the environment](#2-setting-up-the-environment)
3. [Input data](#3-input-data)
4. [Batch work: `tools/autoscore_batch.py`](#4-batch-work-toolsautoscore_batchpy)
5. [Recipes](#5-recipes)
6. [Output files](#6-output-files)
7. [The algorithm](#7-the-algorithm)
8. [Calling the code from Python](#8-calling-the-code-from-python)
9. [Limits and pitfalls](#9-limits-and-pitfalls)
10. [Other tools](#10-other-tools)

---

## 1. Overview

```
          TRAINING (once)                                  SCORING (each new animal)

 hand-scored .exp ──► features (1 / s) ──────────┐      .exp to score ──► features (1 / s)
 ("Hypnogram" track)  + movement                 │                        + movement
                                                 ▼                              │
                          random forest + HMM ──► model.psmodel ────────────────┤
                                                                                ▼
                                                    per-second hypnogram + hypnodensity
                                                    -> new tracks / new .exp / .csv
```

Three things to keep in mind:

- **One decision per second.** The epochs of the manual scoring (5 s, for example) are only
  used for comparison.
- **The data are never modified.** The `.bin`, the `.H` and the original `.exp` stay intact.
  The result is written into **new** tracks or a **new** file, never overwriting an existing
  file.
- **A model is reusable.** It applies to animals whose channels have other names, as long as
  they have the **same roles**: same number of EEG channels, in the same order, one EMG, and
  the accelerometer and PPG if the model uses them.

## 2. Setting up the environment

Everything runs with the Python of the `pysleep` conda environment. It contains numpy, scipy,
scikit-learn and the other dependencies.

```powershell
conda activate pysleep
cd D:\Python\SnooPy
python tools\autoscore_batch.py -h
```

The script finds SnooPy by itself, from its own folder. You can therefore run it from anywhere
with its full path, e.g. `python D:\Python\SnooPy\tools\autoscore_batch.py …`.

Without activating the environment, call its Python directly:
`%USERPROFILE%\.conda\envs\pysleep\python.exe` or
`%LOCALAPPDATA%\miniforge3\envs\pysleep\python.exe`, depending on the PC.

> **PowerShell and the `@` character.** A file list is written `@list.txt` (see § 4.1). In
> PowerShell, `@` at the start of a word means something else: put the argument **in quotes**,
> `"@D:\lists\train.txt"`.

## 3. Input data

### Recordings

- SnooPy `.exp` files and their `.bin`.
- Older `.exp` (v1 from SlipAnalysis, or v2) can be scored too: the result is then always a new
  `<name>_autoscored.exp` file (even with `--out tracks`), and the old file is not converted.
- Each channel may have its own sampling rate.

### Channels, by role

| Role | Required | Guessed from the name | Option to force it |
|---|---|---|---|
| EEG (one or more) | yes | starts with `eeg` | `--eeg "EEG1,EEG2"` (in order) |
| EMG | yes | starts with `emg` | `--emg "EMG"` |
| Accelerometer X, Y, Z | no, but needed for movement (see § 7) | `accX…`, `accY…`, `accZ…` | `--acc "AccX,AccY,AccZ"`, or `--acc none` |
| PPG (pulse) | no | contains `ppg` or `pleth`, or starts with `pulse` | `--ppg "PPG"`, or `--ppg none` |

The tool prints the channels it uses for each file. Check them the first time.

### Reference track (training only)

An **epoch** track (hypnogram) scored by hand, e.g. "Hypnogram".

- By default, the tool takes the first epoch track that contains scored values.
  `--track "Hypnogram"` names it explicitly.
- The learnt states are those of the track, except the default state and `ND`.
  `--states "AW,QW,SWS,PS"` chooses them.
- Unscored epochs are ignored, as are states not learnt.
- The recording's **start time** must be known: the training time slots are read at the
  recording's clock (§ 4.2).

### Suggested layout

```
D:\Data\Cohort1\
    rat1\rat1.exp, *.bin, Events\…        (scored by hand)
    rat2\rat2.exp …
    rat7\rat7.exp …                        (to score)
D:\Models\                                 (.psmodel models)
D:\Results\                                (results, outside the data folder)
D:\Cache\autoscore\                        (feature cache)
```

## 4. Batch work: `tools/autoscore_batch.py`

```
python tools\autoscore_batch.py train <model.psmodel> <inputs…> [options]
python tools\autoscore_batch.py score <model.psmodel> <inputs…> [options]
python tools\autoscore_batch.py info  <model.psmodel>
```

### 4.1 Inputs

Inputs can be mixed freely:

- an `.exp` file;
- a **folder**: all the `.exp` files it contains, sub-folders included, except the results
  `*_autoscored*.exp` and files whose name starts with a dot (old SlipAnalysis `.exp` files,
  named `.exp`);
- a **list** `@list.txt`: one path (file or folder) per line; lines starting with `#` are
  comments. A relative path is relative to the list's folder.

A file is processed only once.

### 4.2 Training a model (`train`)

```powershell
# all scored animals of a folder, default settings (those of the window)
python tools\autoscore_batch.py train D:\Models\cohort1.psmodel D:\Data\Cohort1 --cache D:\Cache\autoscore

# chosen animals, chosen states, 3 computations in parallel
python tools\autoscore_batch.py train D:\Models\cohort1.psmodel "@D:\lists\train.txt" `
    --states "AW,QW,SWS,PS" --track "Hypnogram" --jobs 3 --cache D:\Cache\autoscore

# chosen training time slots (recording clock, every day): here 3 slots of 1 h 30
python tools\autoscore_batch.py train D:\Models\cohort1.psmodel D:\Data\Cohort1 `
    --times "10:00-11:30, 16:00-17:30, 02:00-03:30" --cache D:\Cache\autoscore
```

While computing, the tool prints:

- the channels of each file;
- the hours learnt per state;
- the random forest's "out-of-bag" accuracy;
- the **kappa** on the scored hours **not learnt**, per file then overall, compared on the
  epochs of the manual scoring.

The model is never overwritten: if it already exists, the tool stops. `--overwrite` replaces it.

**Training period** (`--period`, `--times`, `--hours N`, `--days`):

| Value | Seconds learnt | Use |
|---|---|---|
| `times` (default) | the time slots given by `--times`, at the recording's clock, **every day** of the recording (default `"12:00-14:00, 00:00-02:00"`) | any species; recordings of a day or more |
| `first` | the first N scored hours (`--hours N`, default 2) | partial manual scoring, at the start |
| `all` | everything scored | little data; no agreement measure |

`--times` takes as many slots as wanted, separated by commas: `"HH:MM-HH:MM, HH:MM-HH:MM, …"`.
A slot may cross midnight (`"22:00-02:00"`). Choose slots that contain every state, for
example one in the middle of the light phase and one in the middle of the dark phase. Same
setting in the window: *Training period* ▸ *chosen time slots (every day)*, then the *Time
slots* table (**+** / **−**). The day is no longer guessed from sleep (2026-12-10: true for
rodents only); `--period phases`, `--lights` and `--sleep` no longer exist.

**Training days** (`--days`, window: *Training days*; 2026-12-11): learn only on some days of
each recording, e.g. `--days 2` or `--days "1, 3-4"` (empty = every day, the default). Day N is
the Nth **calendar** day of the recording, at its clock: day 1 = the date the recording starts
(possibly only a few hours), day 2 = the next date, and so on — not an absolute date. A time slot
counts for the day it **starts** (`22:00-02:00` of day 2 runs until 02:00 of day 3). With
`--period all` / `first`, each second counts for its own calendar day (`first`: the first N
scored hours of those days). The scored hours of the other days measure the agreement.

The scored hours not learnt are used to measure the agreement. A state absent from the training
period is removed, with a message.

### 4.3 Scoring (`score`)

```powershell
# new tracks "Automatic hypnogram" + "Automatic hypnodensity" in each recording
python tools\autoscore_batch.py score D:\Models\cohort1.psmodel D:\Data\Cohort2

# new .exp files in a results folder (the data folder is not touched),
# with a copy of the manual scoring for comparison, and a per-second .csv
python tools\autoscore_batch.py score D:\Models\cohort1.psmodel D:\Data\Cohort1 `
    --out-dir D:\Results\cohort1 --copy-track "Hypnogram" --csv --jobs 4 --cache D:\Cache\autoscore
```

There are three ways to write the result:

| Option | Result | Where |
|---|---|---|
| `--out tracks` (default) | new tracks in the recording | the recording's `Events\`; the `.exp` is not rewritten |
| `--out file` | new `<name>_autoscored.exp` | next to the original |
| `--out-dir FOLDER` | new `FOLDER\<name>\<name>_autoscored.exp` | wherever you want; it reads the original `.bin` in place, without copying them |

A name already taken gets a suffix: `_2` for a file (`rat1_autoscored_2.exp`), ` 2` for a track
(`Automatic hypnogram 2`, whose hypnodensity is `Automatic hypnogram 2 (hypnodensity)`). Nothing
is overwritten.

A file in error (missing channel, incompatible channels…) does not stop the batch. The error is
printed, and at the end the command exits with **code 1**, useful in a script. A file missing the
accelerometer or PPG required by the model is skipped, with a message.

### 4.4 Describing a model (`info`)

```powershell
python tools\autoscore_batch.py info D:\Models\cohort1.psmodel
```

Prints the states, the expected channels, the rules, the files learnt, the date and the kappa.

### 4.5 Cache and parallel computation

- **Computation time.** Computing the features is the long step. Training on them or predicting
  takes little time.
- **Cache** (`--cache FOLDER`). The features and the movement of each recording are kept there
  (`feat_*.npz`, `act_*.npz`). Training again, e.g. with other states, another period or another
  smoothing, or scoring the same files, does not recompute them.
  - The cache is invalidated automatically if the `.exp` changes (its date), or if the channels
    or the signal settings change (normalisation, notch, pulse, resampling).
  - Without `--cache`, a temporary folder is used, then deleted.
  - The cache can be emptied at any time: it will be recomputed.
- **Parallel** (`--jobs N`). N recordings are computed at the same time, in separate processes.
  Count the memory of one recording per process; 3 or 4 are enough on a desktop PC. The random
  forest already uses all cores.

### 4.6 All options

Common to `train` and `score`:

| Option | Default | Role |
|---|---|---|
| `--eeg`, `--emg`, `--acc`, `--ppg` | guessed | channels (§ 3) |
| `--cache FOLDER` | temporary | feature cache |
| `--jobs N` | 1 | recordings computed in parallel |
| `--activity compute\|track` | `compute` | movement computed (VeDBA > 0.05 g, ≥ 1 s) or read from an event track |
| `--activity-track NAME` | `Activity` | movement track (created by *Tools ▸ Activity detection*) |
| `--strength X` | 0.1 | HMM smoothing: 0 = none, 1 = strong |

When scoring, these last three options are not required: they override those of the model. All
other rules are **fixed by the model**.

`train` only:

| Option | Default | Role |
|---|---|---|
| `--track NAME` | first scored track | reference track |
| `--states` | all | learnt states |
| `--period times\|first\|all` | `times` | training period |
| `--times "HH:MM-HH:MM, …"` | `12:00-14:00, 00:00-02:00` | time slots learnt every day (`times` only) |
| `--hours N` | 2 | hours learnt (`first` only) |
| `--days "N, N-M"` | all days | training days, Nth calendar day of each recording (day 1 = the day it starts) |
| `--norm inactive\|inactive_daily\|activity\|all` | `inactive` | normalisation reference (§ 7) |
| `--qw split\|learnt\|activity\|wake` | `split` | quiet wake separation; `wake` = one wake state (§ 7) |
| `--activity-smooth S` | 10 | s, for `--norm activity` |
| `--notch 0\|50\|60` | 0 | EEG mains notch |
| `--pulse "MIN,MAX"` | `200,700` | pulse range in bpm (rat; human: `40,180`) |
| `--resample HZ` | none | common rate (otherwise each channel at its own rate) |
| `--overwrite` | no | replace an existing model |

`score` only:

| Option | Default | Role |
|---|---|---|
| `--out tracks\|file`, `--out-dir FOLDER` | `tracks` | where to write (§ 4.3) |
| `--name NAME` | `Automatic hypnogram` | track name; the hypnodensity is then called `NAME (hypnodensity)` |
| `--no-density` | no | without hypnodensity track |
| `--copy-track NAME` | none | new `.exp`: copy this track into it ("NAME (manual copy)") |
| `--csv` | no | also a per-second `.csv` (§ 6) |

## 5. Recipes

### 5.1 One model per cohort, then each new animal

```powershell
python tools\autoscore_batch.py train D:\Models\cohort1.psmodel D:\Data\Cohort1 --cache D:\Cache\autoscore
python tools\autoscore_batch.py score D:\Models\cohort1.psmodel D:\Data\Cohort1\rat8 D:\Data\Cohort1\rat9
```

Then open the animal in SnooPy: the "Automatic hypnogram" and "Automatic hypnodensity" tracks
are there. Close the recording in SnooPy first if it was open during the scoring (see § 9).

### 5.2 Honest evaluation: transfer, one animal left out

Each animal is scored by a model trained on **the others**. This is the real situation of a new
animal. The cache avoids recomputing the features at each round.

```powershell
$data  = "D:\Data\Cohort1"
$rats  = "rat1", "rat2", "rat3", "rat4", "rat5"
foreach ($r in $rats) {
    $train = $rats | Where-Object { $_ -ne $r } | ForEach-Object { "$data\$_" }
    python tools\autoscore_batch.py train "D:\Models\transfer\without_$r.psmodel" $train `
        --cache D:\Cache\autoscore --overwrite
    python tools\autoscore_batch.py score "D:\Models\transfer\without_$r.psmodel" "$data\$r" `
        --out-dir D:\Results\transfer --copy-track "Hypnogram" --cache D:\Cache\autoscore
}
# agreement report: all animals together, then one by one
$res = (Get-ChildItem D:\Results\transfer -Recurse -Filter *_autoscored*.exp).FullName
python tools\scoring_report.py D:\Results\transfer\report.md $res --ref "manual copy"
```

`scoring_report.py` compares each track with the reference, here the copy of the manual scoring.
The report `report.md`, with a `.csv` next to it, contains:

- the confusion matrices;
- sensitivity, specificity, PPV and F1 per state;
- the kappa, per second and per manual epoch.

**Two ways of counting epochs.** `scoring_report.py` gives each epoch the majority state of its
seconds. The kappa printed at the end of `train` follows the convention of a rodent manual
scoring: a wake epoch is AW as soon as it contains at least 1 s of AW (`J.to_epochs`). The second
is higher, because many AW epochs of the manual scoring have only a few seconds of movement.
Example, 6 ISIKOU rats of 24 h in transfer (2026-12-08): kappa 0.809 with the majority,
**0.862** with the convention (F1 AW 0.96, QW 0.70, SWS 0.92, PS 0.91). To get the second figure
on your results, see § 8.3.

### 5.3 Comparing settings

```powershell
foreach ($n in "inactive", "all") {
    python tools\autoscore_batch.py train "D:\Models\test_$n.psmodel" D:\Data\Cohort1 `
        --norm $n --cache D:\Cache\autoscore --overwrite
}
```

The kappa on the hours not learnt is printed at the end of each training. For a transfer
comparison, repeat § 5.2 with each setting.

### 5.4 Channels named differently from one animal to another

Run one `score` call per group of files, with the channel options of that group:

```powershell
python tools\autoscore_batch.py score D:\Models\m.psmodel "@D:\lists\device_A.txt" --eeg "EEG L,EEG R" --emg "EMG1"
python tools\autoscore_batch.py score D:\Models\m.psmodel "@D:\lists\device_B.txt" --eeg "ECoG1,ECoG2" --emg "Neck"
```

### 5.5 Running a long batch and keeping the log

```powershell
python tools\autoscore_batch.py score D:\Models\m.psmodel D:\Data\Cohort2 --out-dir D:\Results\c2 `
    --csv --jobs 4 --cache D:\Cache\autoscore 2>&1 | Tee-Object D:\Results\c2\log.txt
if ($LASTEXITCODE -ne 0) { Write-Host "at least one file failed: see the log" }
```

## 6. Output files

| File | Content |
|---|---|
| `model.psmodel` | trained model: random forest, HMM, states, rules, feature names, training information (files, hours, kappa). Python pickle: only open models coming from SnooPy. See [FORMAT.md](FORMAT.md#automatic-scoring-model-psmodel). |
| `Events\<name>_Automatic_hypnogram.epochs.tsv` + `Events\Automatic_hypnogram_<time of the first epoch>.H` | per-second hypnogram (1 s epoch), same states, codes and colours as the learnt reference track |
| `Events\<name>_Automatic_hypnodensity.epochs.tsv` + `_density.bin` | the same decision, plus the probability of each state at each second (float32, see [FORMAT.md](FORMAT.md#scoring-tracks-events)) |
| `<name>_autoscored.exp` | new recording reading the original `.bin`; it only contains the result tracks (+ the manual copy with `--copy-track`) |
| `<…>_<track>.csv` (`--csv`) | one row per second (columns below) |

Columns of the `.csv`:

- `second`: seconds from the start of the recording;
- `clock`: time of the second;
- `state`: chosen state;
- `probability`: its probability;
- `p_AW`, `p_QW`…: probability of each state, in the order of the model's states;
- `movement_s`: movement time within the second, if the model uses movement.

Quick reading in Python:

```python
import pandas as pd
d = pd.read_csv(r"D:\Results\c2\rat8\rat8_autoscored_Automatic_hypnogram.csv")
print(d["state"].value_counts(normalize=True))          # fraction of time per state
uncertain = d["probability"] < 0.6                       # seconds to check
```

## 7. The algorithm

It is described in detail in the manual, § 10.4. In short:

1. **Features, one row per second** (2 s analysis window, 1 s step). This is the **chain shared**
   with unsupervised scoring (`snoopy/core/vigilance.py`). Each channel is processed at its own
   rate and named by its **role** (`EEG1`, `EEG2`, `EMG1`, `Movement`…).
   - **EEG**, per channel (0.3 Hz high-pass, optional notch): 1 Hz band spectrum, 1/f slope,
     spectral peak without the 1/f, SEF90, spectral entropy, Hjorth parameters…; no named band
     or ratio.
   - **EMG** (10 Hz high-pass): tone, octaves, bursts.
   - **Accelerometer**: VeDBA (mean, variability, 90th percentile, fraction of time > 0.02 g,
     movement over the second itself) and posture (elevation, lateral tilt).
   - **PPG**: pulse.
2. **Per-recording normalisation**: median and interquartile range, computed on a **reference**
   (`--norm`):

   | `--norm` | Reference |
   |---|---|
   | `inactive` (default) | inactivity periods detected automatically (immobility on the accelerometer, otherwise on the EMG) |
   | `inactive_daily` | inactivity of the 24 h centred on each hour (multi-day experiments) |
   | `activity` | seconds without movement according to the activity track |
   | `all` | the whole recording |

   Then come the **relative EMG** (against its median over ± 2.5 min), the deviation of the
   "1 s" measures from their local level (median over ± 30 s), and the **context**: moving means
   over ± 5 s and ± 30 s.
3. **Random forest**: 400 trees, balanced classes so that rare states such as PS count as much
   as the others.
4. **HMM smoothing**: learnt transitions, none forbidden, strength `--strength` (0.1).
5. **Quiet wake** (`--qw`):

   | `--qw` | Method |
   |---|---|
   | `split` (default) | the 4 states learnt; then each second predicted AW or QW becomes AW if the animal moves during the whole second (VeDBA > 0.05 g, movements of at least 1 s), QW otherwise |
   | `learnt` | QW learnt like the other states, without movement |
   | `activity` | 3 states learnt (wake, SWS, PS), then the same separation |
   | `wake` | **one wake state**: the QW of the reference scoring counts as AW (QW is removed from the learnt states), no separation; for scorings without quiet wake |

   **Without a quiet wake state** among the learnt states (only one wake state scored, e.g.
   `Wake / NREM / REM`, or wake states whose names are not recognised), `split` and
   `activity` fall back to `learnt` with a message: wake is not split, nothing fails.
   Recognised names (case ignored): active wake `AW`, `Wake`, `W`, `EA`, `Awake`,
   `Active wake`; quiet wake `QW`, `EC`, `Quiet wake`.

   `split` and `activity` need the movement:
   - `--activity compute`: computed from the accelerometer;
   - `--activity track`: read from an event track.

**Fixed** (no option): 2 s window, 1 s step, filters, features, context, 400 trees.

**Fixed at training** (kept by the model): normalisation, quiet wake, notch, pulse, resampling.

**Adjustable when scoring**: smoothing and movement source.

## 8. Calling the code from Python

SnooPy is not an installed package. Add its folder to the Python path with `sys.path` (as below)
or with the `PYTHONPATH` variable, then import the plugin. This code does not use Qt: it runs in
a script, a notebook or on a compute server.

### 8.1 Train, save, score

```python
import sys
sys.path.insert(0, r"D:\Python\SnooPy")

import numpy as np
from snoopy.io.exp import load_exp
from snoopy.plugins.autoscore import job as J, scorer as A

CLASSES = ["AW", "QW", "SWS", "PS"]
rules = dict(J.DEFAULT_RULES)                  # same defaults as the window

def prepare(path, rules, use_acc=True, use_ppg=False):
    """Features (n seconds × features) and movement of a recording."""
    rec = load_exp(path)
    cm = J.ChannelMap.guess(rec)               # or J.ChannelMap(["EEG1"], "EMG", ["AccX", "AccY", "AccZ"], "")
    n = int(rec.duration // 1)
    act = J.resolve_reference(J.reference(rec, rules, n), path, rules)   # None if not needed
    eeg, emg, acc = cm.resolve(rec)
    inact = act["inactive"] if (J.norm_of(rules) == "activity" and act) else None
    X, names = A.features(rec, (eeg, emg, acc if use_acc else None, cm.ppg_channel(rec) if use_ppg else None),
                          pulse=rules["pulse"], resample=rules["resample"], notch=rules["notch"],
                          norm=J.norm_of(rules), ref=inact)
    return rec, X, names, act

# --- training
train = [r"D:\Data\Cohort1\rat1\rat1.exp", r"D:\Data\Cohort1\rat2\rat2.exp"]
Xs, ys = [], []
for p in train:
    rec, X, names, act = prepare(p, rules)
    ref = next(t for t in J.epoch_tracks(rec) if t.name == "Hypnogram")
    y = J.track_labels(ref, len(X), CLASSES)                 # state index per second, -1 = unscored
    tw = J.times_for(rec, J.parse_times("12:00-14:00, 00:00-02:00"))   # recording clock
    m = J.train_mask(y, "times", times=tw)                    # these slots, every day
    Xs.append(X)
    ys.append(np.where(m, y, -1))
states = [(s.code, s.label, s.key, s.color) for s in ref.states]
model = J.Model(CLASSES, states, ref.default, rules, names, has_acc=True).fit(Xs, ys)
model.save(r"D:\Models\cohort1.psmodel")

# --- scoring
model = J.Model.load(r"D:\Models\cohort1.psmodel")
p = r"D:\Data\Cohort1\rat7\rat7.exp"
rec, X, names, act = prepare(p, model.rules, model.has_acc, model.has_ppg)
assert names == model.names                                   # same channel roles as the model
pred, conf, post = model.predict(X, full=True, ref=act)       # state indices, probability, hypnodensity
print({c: f"{np.mean(pred == k):.0%}" for k, c in enumerate(model.classes)})
J.write_result(p, model, pred, post, mode="file", copy_track="Hypnogram",
               dest=r"D:\Results\rat7\rat7_autoscored.exp")
```

### 8.2 Useful functions

| Function | Role |
|---|---|
| `J.ChannelMap.guess(rec)` / `.resolve(rec)` | guessed channels / channel objects |
| `A.features(rec, (eeg, emg, acc, ppg), …)` | features `(X, names)`, one row per second |
| `J.reference(rec, rules, n)` + `J.resolve_reference(…)` | movement: `{"inactive", "active_s"}` or `None` |
| `J.track_labels(track, n, classes)` | per-second labels of an epoch track |
| `J.parse_times("12:00-14:00, 00:00-02:00")` | read the time slots (checked) |
| `J.times_for(rec, slots)` | slots in s since midnight + the recording's start, for `train_mask` |
| `J.train_mask(y, mode, hours, times=None, days=None, start=None)` | seconds learnt (`times`, `first`, `all`); `days` = [N…] calendar days (day 1 = start date), `start` = recording start in s since midnight (taken from `times` otherwise) |
| `J.parse_days("1, 3-4")` | read the training days ([1, 3, 4]; empty / "all" = None) |
| `J.Model(…).fit(Xs, ys)`, `.predict(X, full=True, ref=act)` | training / prediction |
| `J.Model.save(path)` / `J.Model.load(path)` | `.psmodel` model |
| `J.write_result(path, model, pred, post, mode, name, copy_track, dest)` | writing the result (§ 6) |
| `J.to_epochs(pred, classes, *J.track_grid(manual_track))` | bring the prediction to the manual epochs, for comparison |
| `J.scoring_metrics(y_ref, y_test, classes)` | kappa, confusion, sensitivity, specificity, F1… |

### 8.3 Comparing with the manual scoring

```python
man = next(t for t in J.epoch_tracks(rec) if t.name == "Hypnogram")
y_man = J.track_labels(man, len(pred), model.classes)
y_auto = J.to_epochs(pred, model.classes, *J.track_grid(man))       # on the manual epochs
m = J.scoring_metrics(y_man, y_auto, model.classes)
print(f"kappa {m['kappa']:.3f}", {c: round(v["f1"], 2) for c, v in m["per_class"].items()})
```

## 9. Limits and pitfalls

- **Same channel roles.** The model expects the same number of EEG channels, in the same order
  (EEG1, EEG2…), one EMG, and the accelerometer and PPG if it was trained with them. Otherwise
  the file is refused with an "incompatible channels" error.
- **No accelerometer.** The default quiet wake (`--qw split`) needs movement. In that case, train
  with `--qw learnt`, or provide a movement track (`--activity track`).
- **Very different state proportions.** Normalisation is done per recording. It assumes each
  animal has roughly comparable state proportions:
  - by default (`inactive`), over its inactivity periods;
  - with `all`, over the whole recording.

  An animal whose sleep contains much more PS than the trained animals, e.g. after a treatment,
  has shifted features, and PS may be taken for SWS. Check the fraction of each state; if needed,
  compare with a `--norm all` model (§ 5.3).
- **Recording open in SnooPy.** With `--out tracks`, close the recording in SnooPy first, or
  reopen it after scoring to see the new tracks. To write nothing at all into the data folder,
  use `--out-dir`.
- **Incomplete manual scoring.** An animal whose track is nearly empty (scoring not done yet)
  brings nothing to training: the tool warns about it ("only N min scored"). Remove it from the
  training list and score it with the model. A file's kappa is only printed with at least 30 min
  scored outside the training period.
- **`times` period**: needs the recording's start time. Slots outside the scored part of a
  recording bring nothing: for a short or partly scored recording, use `first` or `all`.
- **Old models.** Models of versions 1 and 2 (old features) are refused: retrain.
- **Security.** A `.psmodel` is a Python pickle: only open models coming from SnooPy.

## 10. Other tools

| Tool | Role |
|---|---|
| `tools/autoscore_batch.py` | this document: train and score in batch |
| `tools/scoring_report.py` | agreement report (Markdown + CSV) of one or more scorings against a reference; same computation as *Analysis ▸ Compare scorings* |
| `tools/autoscore_rat.py` | full evaluation of a folder of animals (one sub-folder per animal): transfer for each scored animal, common model for the others, report; default settings only |
| *Tools ▸ Activity detection* (SnooPy) | creates the "Activity" track used by `--activity track` |
