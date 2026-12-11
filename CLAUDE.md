# SnooPy — instructions for Claude

Viewing / scoring of long recordings (PySide6 + pyqtgraph), rewrite of SlipAnalysis (MATLAB).
Chat replies to the user: in French. **Everything written in the project is in English**
(decided 2026-12-08: SnooPy's default language is English): all `.md` documents (this file
included), messages and `--help` of the command-line tools (`tools/*.py`) and the reports they
write. Only exception: the manual, which has two versions (`docs/MANUAL.md` French +
`docs/MANUAL_en.md` English, two PDFs). Code comments / docstrings and the GUI source strings
are left as they are (GUI: French source strings, English translations in `snoopy/gui/i18n.py`).
Names written into the user's files (tracks, states, events, suffixes): English, no abbreviation
("Automatic hypnogram", "Micro-arousal", `_autoscored`); allowed abbreviations: EEG, EMG, Acc,
p=, AASM, and the user's states (AW, QW, SWS, PS).

## Working on two PCs (two Claude sessions that do not see each other)

The user works on two PCs, each with its own Claude session. The sessions share only the git
repository (and this file): anything the other PC must know goes in the code, in `git log`, or here.

1. **At session start**: `git status`, `git log --oneline -10` and `git fetch`; if `origin/main`
   is ahead, say so and offer `git pull` **before** any change. Uncommitted local changes from
   another session: report them, do not overwrite them.
2. **When work is done**: offer a commit (precise message: what changed and why) and a push, so
   the other PC starts from the same base. Never commit or push without explicit agreement.
3. **Never rewrite history** (no `rebase`, `reset --hard`, `push --force`): the other PC may
   already have those commits.
4. **Conflict on `pull`**: resolve it keeping both intentions, then run the tests; if in doubt, ask.
5. **Design decisions** made with the user: record them (briefly) in "Decisions" below, so the
   other session does not reopen them.
6. **Paths**: nothing PC-specific in the code (data paths, Python); scripts take paths as arguments.

## Commands

- Python of the `pysleep` environment, depending on the PC:
  `%USERPROFILE%\.conda\envs\pysleep\python.exe` or
  `%LOCALAPPDATA%\miniforge3\envs\pysleep\python.exe` (check which exists).
- Environment changed (`environment.yml`, e.g. scikit-learn): on the other PC,
  `conda env update -n pysleep -f environment.yml` (OpenBLAS, never MKL).
- Tests: `python -m pytest -q tests`; off-screen GUI checks: `tools/gui_*.py`
- Standalone build: `Build_SnooPy.bat` (close SnooPy.exe first)
- Automatic scoring + micro-arousals of a folder of animals, with report:
  `python tools/autoscore_rat.py <animals folder> <output folder> [animals]`
- BATCH automatic scoring without the GUI (train / score, same code and same .psmodel as the
  window): `python tools/autoscore_batch.py train|score|info …`; guide `docs/AUTOSCORE.md`
  (keep it up to date with the tool and the autoscore plugin).

## Manual: only on request

**Do not modify the manual** (`docs/MANUAL.md`, `docs/MANUAL.pdf`, screenshots
`docs/manual/img/`) **unless the user asks**: they decide when to update it. When asked:

1. `docs/MANUAL.md` (source, French) **and** `docs/MANUAL_en.md` (English, same content, English
   GUI labels taken from `i18n.py`): the sections concerned, the shortcut table (§ 14, also
   `SHORTCUTS` in `snoopy/gui/mainwindow.py` and its translation), "Common problems" if needed.
2. If the GUI changed, the screenshots: `python tools/manual_shots.py <recording.exp>` (French,
   `docs/manual/img`) and `... --lang en` (English, `docs/manual/img_en`); off-screen, writes
   nothing into the data (save then restore the `recent` / `last_dir` settings); add new shots to
   that script. Without video in the recording, keep the existing video screenshots.
3. `python tools/build_manual.py` regenerates `docs/MANUAL.pdf` and `docs/MANUAL_en.pdf`
   (Help ▸ Manual opens the one of the GUI language; included in the standalone build;
   `Build_SnooPy.bat` also regenerates them).
4. A file-format change also updates `docs/FORMAT.md` (that one on every format change, without
   waiting to be asked).

## Rules

- Never modify, copy or move the user's data files (`.bin`, videos, original `.exp`) in tests:
  copies in a temporary folder, `save_view` disabled.
- Tools (automatic scoring, micro-arousals) only write NEW tracks or new files; never overwrite.
  Deleting user files: only on request, and to the recycle bin (recoverable).
- Off-screen checks: save then restore the QSettings touched (`recent`, `last_dir`,
  `score/autosave`, `autoscore/*`, `microarousal/*`…).
- Scoring must stay fast: no whole-recording computation on each key press or view move.
- Do not commit or push without being asked.
- No searching or reading outside the project (other drives, data folders) without the user's
  explicit agreement.

## Decisions (to respect from one PC to the other)

- **Common supervised / unsupervised chain** (2026-12-04; `snoopy/core/vigilance.py`): SAME
  features, normalisation, context and HMM in both tools; only the decision differs.
  FIXED (no setting): 2 s window, 1 s step; EEG high-pass 0.3 Hz ALWAYS; EMG high-pass 10 Hz
  everywhere (tone); EEG PER CHANNEL (no channel averaging): 1 Hz bands, 1/f slope, SPECTRAL PEAK
  WITHOUT the 1/f (frequency + prominence), SEF90, spectral entropy, Hjorth…, power and SEF90 over
  the second; NO named band or ratio (theta peak / frequency, theta/delta removed); EMG: tone,
  octaves 10 Hz -> fs/2 (≤ 1 kHz; model: fixed octaves 10…1000 Hz, empty above fs/2), bursts; no
  more 20–45 Hz power; accelerometer: VeDBA (mean, variability, p90, fraction of time > 0.02 g —
  threshold wanted by the user —, second) + posture; MAGNETOMETER REMOVED; PPG if available;
  relative EMG ±2.5 min, deviation from local level ±30 s, context ±5 s / ±30 s.
  NO EEG COHERENCE (removed 2026-12-04: 1 % of importance, same kappa without it on 5 rats).
  NORMALISATION: ALL features (EEG, EMG, movement, posture, pulse) on the chosen reference
  (label "Normalisation"). Tried 2026-12-04 "EEG only on the reference, the rest on the whole
  recording": PS lost (sensitivity 0.81 vs 0.89–0.90: active wake dominates the reference and
  crushes the low-tone / atonia gap) -> abandoned, do not go back. Tried without PS gain (5 rats,
  transfer): relative spectrum, spectrum without 1/f, theta/delta ratio, EEG channel average
  (worse), context ±7.5 s or ±5 s only (worse): the 1 Hz per-channel spectrum is enough.
  ADJUSTABLE: normalisation (automatic inactivity / inactivity per 24 h / activity track / all,
  in both; "inactive_daily" requested 2026-12-05 for multi-day experiments: each hour normalised
  on the inactivity of the 24 h centred on it, `normalize(window_s=)`; ≤ 24 h: same as
  "inactive"; model v3 unchanged), HMM smoothing (0.1 default in both), EEG notch 50 / 60 Hz
  (option), pulse range, resampling (option). Autoscore models v1 (old features) and v2
  (coherence, EMG on the whole recording) REFUSED (user's choice: retrain; old code in git).
  Manual § 10.4 (common chain) and § 10.7.
- **Automatic scoring** (plugin `snoopy/plugins/autoscore/`: `scorer.py`, `job.py`, Tools ▸
  Automatic scoring): common chain (above) + random forest (400 trees, fixed; no gradient
  boosting) + HMM, 1 s resolution, smoothing 0.1, no forbidden transition, **no threshold on a
  signal**. Per-recording normalisation (median / IQR) computed on the **inactivity periods**
  (immobility, 2-Gaussian mixture on movement): transfer kappa 0.78 -> 0.85; "whole recording"
  as an option (old models). 4 learnt states (tried light/deep SWS: not better). **QW default:
  "split"** (2026-12-04): the 4 states learnt, then each second predicted AW or QW is split by
  movement; PS stays learnt apart from QW. **2026-12-05 (user): rule PER SECOND** (wake second =
  AW if movement during that second, else QW; no epoch: "≥ 1 s of movement in the 5 s epoch" is
  the convention of THEIR manual scoring, used ONLY for comparison: `job.to_epochs` on the grid
  of the reference track, in the training report, tools/autoscore_rat.py and
  tools/autoscore_batch.py). Measured (5 rats, transfer, compared on 5 s epochs): per second
  kappa 0.853 (QW 0.59) / old per-epoch rule 0.861 (0.65) / no rule 0.838 (0.53); SWS / PS
  identical (0.90). **2026-12-05 (user): AW = movement (VeDBA > 0.05 g) during the WHOLE second**
  (`split_wake_activity` min_active_s=1.0): kappa 0.857, AW 0.95 / 0.98, QW 0.67 / 0.95 (½ s:
  0.858 / 0.62; any movement: 0.853 / 0.59). Fields "AW / QW epoch" and "Minimum movement"
  removed. Movement: setting `activity_source` "compute" (default: VeDBA > 0.05 g, ≥ 1 s,
  computed in the worker thread, nothing to prepare) or "track" (named track of the recording);
  labels "Learnt, then AW / QW by movement" / "Learnt (without movement)" / "Wake learnt as one,
  then AW / QW by movement". Window: fields without effect greyed out. 5 ISIKOU rats, transfer,
  inactivity normalisation, no coherence: split kappa 0.856 (PS sens 0.90 / spec 0.99, QW 0.64 /
  0.96) > 3 states + activity 0.852 (PS 0.84: PS taken for quiet wake) > 4 learnt states 0.835
  (QW 0.58); old algorithm 0.833 (PS 0.92). Manual QW is uncertain (user's visual choice).
  Options (`norm`, `qw` of the model, fixed at training): normalisation on the inactive seconds of
  the **Activity** track (smoothing, 10 s); QW "3 states + activity track". Defaults = those of
  the comparisons (2 s window, 400 trees, smoothing 0.1, Activity VeDBA 0.05 g / ≥ 1 s,
  smoothing 10 s). 2026-12-08, batch tool on 6 ISIKOU rats (24 h, leave-one-out): kappa 0.862 with
  the manual epoch convention, 0.809 with plain majority (tools/scoring_report.py). Rat 7 has
  only 1 min of manual scoring: do not use it as a reference. History 2026-12-03 (OLD features):
  4 learnt states 0.812 > 3 states + Activity 0.786; manual QW holds 26–53 % of seconds with
  movement. Output: "Automatic hypnogram" + its **hypnodensity** (probabilities per state,
  attached to the track), new files `<name>_autoscored.exp`. Training period (2026-12-10, user):
  CHOSEN TIME SLOTS of the recording clock, as many as wanted, taken every day ("times", default
  12:00-14:00 + 00:00-02:00; window *Time slots* table, batch `--times "HH:MM-HH:MM, …"`), or the
  first N hours, or all. TRAINING DAYS (2026-12-11, user): "Training days" / `--days "2"`,
  `"1, 3-4"` (empty = all): Nth CALENDAR day of the recording (day 1 = date it starts, recording
  clock), not an absolute date; a slot counts for the day it starts (`job.train_mask(days=)`).
  NO day guessed from sleep ("12 h richest in sleep": true for rodents
  only) and no light / dark phase setting: removed, do not bring back (`--period phases`,
  `--lights`, `--sleep` gone).
  Quiet wake (2026-12-10, user): mode "wake" = ONE wake state (QW of the reference counted as AW,
  QW removed from the learnt states, no separation), NOT the default (default stays "split").
  Without an AW + QW pair among the learnt states (single wake, other names), "split" /
  "activity" fall back to "learnt" with a message instead of failing (`job.fallback_qw`).
  Every trained model is also kept as `last-trained-model.psmodel` in the plugin cache (button
  "Last trained model"), so closing the window without saving loses nothing (2026-12-10).
- **Micro-arousals** (plugin `snoopy/plugins/microarousal/detect.py`, Tools ▸ Micro-arousal
  detection): tool SEPARATE from scoring, continuous (0.25 s step), learnt on each recording from
  its hypnogram; "Micro-arousal" events only (cortical arousal, with or without movement, minimum
  1 s); movements come from activity detection; one "arousal vs this state" classifier per sleep
  state; definition settings only (durations 1–15 s, stable sleep before: 0 s default; EMG
  requirement in PS: option, inspired by human AASM).
- **Activity detection** (plugin `snoopy/plugins/activity/`, Tools ▸ Activity detection):
  continuous EVENT track "Activity" (not a hypnogram), every movement however small, 0.1 s step;
  accelerometer: **VeDBA** (same definition as the VeDBA channel: axis − centred moving mean, 2 s
  default, adjustable, norm), averaged over the step, in g; and / or EMG (10 Hz high-pass, RMS);
  X, Y, Z and EMG channels chosen in the window; track name free ("Activity" default);
  distribution shown in the measure's unit (log axis), % of time; threshold = background noise +
  sensitivity, or manual threshold; one track per threshold; DEFAULT (2026-12-04): FIXED threshold
  VeDBA 0.05 g, minimum 1 s (5 ISIKOU rats: AW / QW agreement with manual kappa 0.87 vs 0.67 with
  learnt threshold); old saved settings replaced once (`defaults` = 2); ONE event type
  "Movement", wake or sleep.
- **Unsupervised scoring** (plugin `snoopy/plugins/unsupervised/`, Tools ▸ Unsupervised scoring;
  2026-12-04, inspired by Nyx/BoccaraLab but rewritten): NO threshold, no manual scoring; rodent /
  human (presets: pulse range, state names). Channels by ROLE chosen in the window (guessed from
  the name): SEVERAL EEG (per-channel features, no coherence, NO ratio or named delta / theta /
  sigma band: species-specific, refused by the user), EMG, accelerometer (VeDBA, posture), PPG,
  others (mean, variability). Each MODALITY has a WEIGHT (window, default 1, except **posture 0**:
  with it, sleep splits by sleeping position and no cluster is PS; diagnostic in
  D:\Data\Scorage rat\UMAP ACP ISIKOU 2026-12-05); common-chain normalisation; PCA per block
  (90 %); components weighted by their 5 s autocorrelation; context ±5 s / ±30 s; UMAP
  (umap-learn; PCA fallback); Gaussian mixture, k by BIC or fixed; hypnodensity = normalised
  exp(−d²/2), d = MAHALANOBIS distance; optional HMM smoothing. Option: SUSTAINED activity from an
  activity track = separate state (AW default), removed from clustering. Names proposed by RANKING
  profiles (tone, movement, EEG power, SEF90); the user confirms / merges. Output: NEW tracks
  "Unsupervised hypnogram" + hypnodensity. Result saveable (`*_unsupervised.npz`, see FORMAT.md).
  Scatter coloured by cluster / hypnogram / variable; distribution plots (violin + box + sina,
  ≤ 1500 points per group). Computed IN STEPS (1 · Features, 2 · Reduction, 3 · Clustering,
  "Compute all"), each redone only if its settings change. Fixed: context, continuity (5 s), pulse
  window (8 s), UMAP neighbours / min dist (30 / 0). Default reduction: PCA. Channels processed at
  THEIR rate; common resampling = unchecked option. Manual § 10.7. Posture: same angles, signs and
  names as right-click ▸ Angles / activity (X, Y, Z) (snoopy/core/derived.py).
- **Hypnogram editing** (CORE, not a plugin: `snoopy/scoring/hypnoedit.py` +
  `snoopy/gui/hypnoedit.py`, Scoring ▸ Hypnogram editing): reassign / merge states, fill gaps,
  merge close episodes, remove too-short episodes; all or view; result in a NEW track
  "<name> (edited)" by default, or the track itself (Ctrl+Z, refused if locked).
- **Compare scorings** (plugin `snoopy/plugins/scorecompare/`, Analysis ▸ Compare scorings; same
  computation as `tools/scoring_report.py`): reference + compared scorings; per second or per
  reference epoch (majority, tie: first state); confusion matrices, sensitivity, specificity, PPV,
  F1, kappa; report only on request, format chosen in the save dialog (PDF default / .md / .csv /
  all three; 2026-12-10, user) (`snoopy.plugin.markdown_pdf`).
- **Scoring track display**: right-click on the track in the Channels panel (shading / band /
  both, own height in px); heights saved with the view (`track_heights`). **Layouts** (.pslayout):
  channels + navigator + displayed tracks.
- **Units**: PHYSICAL unit per channel (in the .exp; right-click ▸ Unit, or File ▸ Information;
  computed channels: `derived_unit`); display PREFIX = view choice (`Lane.amp_unit`), else unit
  default (Options ▸ Display ▸ Prefix per unit). Prefix-less units (°C, %, °, dB, /min…) and
  channels WITHOUT unit: value as is. Units written with a prefix or different case recognised
  (`display.parse_unit`); the written unit is never rewritten.
- **Display**: auto-scale on the displayed window, min − 5 % / max + 5 %. Y sub-grid with round
  values. No OpenGL acceleration of the traces (removed). 3D views (imu3d, IMU calibration):
  `AA_ShareOpenGLContexts` set in `gui/app.py` before the QApplication (pyqtgraph compiles some
  shaders once per class: without sharing, a second 3D view fails to draw).
- **Streamlined menus** (2026-12-04, dictated by the user): File = Open, Close, Import signals ▸,
  Import videos, Recent, Information, Layout ▸, Options, Quit. View = Panels ▸, Clip, Y sub-grids,
  Time display, Auto-scale, Show all channels, nothing else. Signals = Processing list, Band
  definitions, Group manager (+ plugin actions). Scoring = Active tracks, Track manager, Event
  definitions, Hypnogram editing (ONE entry), Import ▸, Export ▸, Event list, Undo, Save. Power
  spectrum: right-click ▸ Spectral (+ View ▸ Panels).
- **X, Y, Z colours** (2026-12-11, user): ONE reference everywhere, RGB = XYZ (X red, Y green, Z
  blue): `display.AXIS_COLORS` (API `snoopy.plugin.axis_colors()`); overlays colour each trace by
  the axis read from its name (`axis_of`: AccX, Acc Y, mag_z…), other traces get the palette
  WITHOUT the axis colours; 3D views (imu3d, IMU calibration) and calibration plots use the same.
- **Angles / activity** (right-click on 3 channels X, Y, Z): elevation, roll (bank), VeDBA = norm
  of (axis − 2 s moving mean), derived channels.
- **Appending .bin to an existing .exp** (plugin `snoopy/plugins/phynitty/appendbin.py`): start
  time from the name, duration from the size; continuation of a group or NEW group (another
  simultaneous logger); .bin never touched; copy `<name>.exp.before_append_<date>.bak` before
  rewriting; hypnograms extended (empty .H) over uncovered ranges. **Removing** (2026-12-11,
  user): navigator, UNLOCKED group ▸ right-click ▸ Remove the file / Remove the group
  (`io.expedit.remove_signal_files`): the .exp no longer lists it, the .bin stays on disk
  untouched; copy `<name>.exp.before_remove_<date>.bak`; scoring saved first, tracks unchanged
  (absolute times); at least one file must remain.
- **TDR import** (EXTERNAL plugin since 2026-12-08: repository snoopy.plugin, folder `tdr/`; API
  only, `add_signal_group`): CSV CONVERTED once to float32 `.bin` in `Bin/` of the .exp; NEW group
  "Time-depth recorder" placed by the CSV time (time zone selectable, **UTC 0 default**, from the
  user's Matlab script `DisplayWeatherAndTDRMap.m`); channels in English ("Depth filtered"); depth
  in **m**, temperature °C; re-import of the same CSV refused; same .bak and hypnogram extension as
  appending .bin (`snoopy/io/expedit.py`).
- **Generic synchronisation** (2026-12-08; `snoopy/core/timesync.py` + `snoopy/gui/sync.py`,
  Tools ▸ Synchronisation…): any source; MULTI-SOURCE marks; chosen reference; per source: whole
  group or file by file, offset or offset + linear drift; LINKED groups (`SyncLink`) moved
  together; FIRST group (scoring reference): offset only; undo history (30) in the .pysleep
  (`sync_undo`). Original times never modified (TimeShift / TimeScale / TimeAnchor / ScaleGaps).
- **3D orientation (IMU)** (plugin `snoopy/plugins/imu3d/`, BUILT IN since 2026-12-08 at the
  user's request; first written in the snoopy.plugin repository, removed from it; imports only
  `snoopy.plugin`): 3D panel of the logger at the cursor + angle channels ("Roll", "Pitch",
  "Heading", "Tilt from vertical"); same conventions as right-click ▸ Angles / activity (X, Y, Z); heading 0–360°
  from magnetic north; reference at the cursor: "level" (default) or "all to zero". STL / OBJ
  models read without dependency, simplified above 150 000 faces, ALIGNED on import on their
  principal axes (longest -> X forward, shortest -> Z up), "Orient…" in degrees (live preview),
  quarter turns, light adjustable colour, front lighting on both sides of the faces (pyqtgraph's
  "shaded" lights from behind: dark model; one shader PER 3D view); path + rotation in the
  .pysleep; the model file is never modified. Gyroscope fusion: Mahony filter (numba, no numba
  disk cache), computed ONCE in a background thread, int16 quaternions in `app.cache_dir()`;
  gyro bias = median of still seconds. **Angle catalogue** (2026-12-08, user: generic module, not
  species-specific; labels must say what can really be computed): families side by side — Euler
  Z-Y-X (roll, pitch, heading), tilt (from vertical + tilt direction), elevation of each axis,
  quaternion (+ rotation from an "all to zero" reference). Signs selectable per recording:
  "biologging" (pitch + = nose up, default for new settings) or "snoopy" (pitch + = X down;
  kept for recordings that already had angle channels, and for specs without `conv`). Heading
  label by sensors: magnetometer -> "Magnetic heading" (magnetic north only, NO declination /
  true north: user's choice); gyroscope without magnetometer -> "Relative yaw (gyroscope,
  drifts)"; accelerometer only -> heading and quaternion unavailable (greyed, reason in tooltip).
- **IMU calibration** (plugin `snoopy/plugins/imucalib/calib.py`): data never modified; the
  calibration (.pscalib) creates derived "… cal" channels; **Static** and **Dynamic** (Merayo
  ellipsoid) methods, per-axis gains; gyroscope: still periods only. **Reference position**
  (2026-12-08, user's request): button "Set reference position" (time / cursor, mode "level" or
  "all to zero" as in imu3d) -> orientation correction saved IN the .pscalib (`"orientation"`,
  FORMAT.md) and applied to the "… cal" channels of every recording using the file (same logger:
  set once, not per recording); folded into the `imucal` rows, core op unchanged; cleared when the
  calibration is recomputed.
- **SleepWorks / NeuroWorks import** (plugin `snoopy/plugins/sleepworks/reader.py`): `_hypno.csv`
  + `_events.txt` (UTF-16) paired by prefix; several days in ONE hypnogram track and ONE event
  track.
- **Phynitty import**: .bin prefix optional (`EPHY_<date>.bin`); device `CFG_<date>.csv` accepted.
- **Plugin architecture** (2026-12-02; `snoopy/plugin.py` = versioned public API,
  `snoopy/gui/pluginmanager.py` = loading, Tools ▸ Plugins; guide `docs/PLUGINS.md`, template
  `docs/plugin_template/`): every NEW tool, import / export, channel processing, analysis is a
  plugin (`snoopy/plugins/<name>/`, list `BUILTIN`). A plugin imports only `snoopy.plugin`; errors
  isolated; user plugins in `%APPDATA%\SnooPy\plugins` (+ `SNOOPY_PLUGIN_PATH`, entry points
  `snoopy.plugins`). Tools ▸ Plugins: Install a plugin (.zip) (old version kept in
  `plugins_backup`), **Uninstall** (installed plugins only, moved to
  `plugins_backup\<name>_<date>_uninstalled`, 2026-12-08).
- **Plugins outside SnooPy** (2026-12-08): separate repository
  https://github.com/palibourel0/snoopy.plugin (local `D:\Python\snoopy.plugin`); a plugin imports
  ONLY `snoopy.plugin`; `tests/test_plugin_api.py` checks it for built-in plugins except the "core"
  ones (`CORE_INTERNAL`: autoscore, microarousal, unsupervised, phynitty, gps, statespectrum,
  videogen). An internal function useful to a plugin: add it to `snoopy.plugin` (do not break it
  without changing `API_VERSION`).
- **Name: SnooPy** (formerly PySleep, renamed 2026-12-02): package `snoopy`, `python -m snoopy`,
  `SnooPy.exe`, QSettings `SnooPy/SnooPy`. Unchanged for compatibility: format identifiers
  (`.pysleep`, `# PySleep events…` headers, `pysleep-imu-calibration`, key `"pysleep"`), folders
  `%LOCALAPPDATA%\PySleep\…`, conda environment `pysleep`. Models saved under `pysleep.*` reload
  (`_ModelUnpickler`).
- **Names of created .H files**: `<track name>_<time of the first epoch>.H` (.bin format,
  `YYYY-MM-DD_HH-MM-SS-mmm`; epoch aligned on the grid anchored at midnight); `io.exp.h_file_name`.
