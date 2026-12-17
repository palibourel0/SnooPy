# Files of a SnooPy recording

```
26ses04/
├── 26SES04.exp                     ← the RECORDED data (XML, format v3)
├── 26SES04.pysleep                 ← the analysis: channels, processing, groups, navigator (JSON)
├── Events/                         ← the scoring: one track = one self-describing file
│   ├── 26SES04_Hypnogram.epochs.tsv    (+ .density.tsv if it has a hypnodensity)
│   ├── 26SES04_Breathing.events.tsv
│   ├── 26SES04_Stims.markers.tsv
│   └── Deleted/                        removed tracks (recoverable)
├── GPS/26SES04_Collar.gps.tsv      ← GPS traces, converted at import
├── Signals/ …                      ← signals (.bin), never modified
└── Video/ …                        ← videos, never modified
```

**Recommended folders, not required.** The `.exp` stores the path of every recorded file
(`<FileDir>`: relative, absolute or network), and files are read there: any other layout, folder
name or drive works. SnooPy never moves or renames a file. It only chooses a folder for the files it
creates itself, next to the `.exp`: `Signals/` for `.bin` files (CSV, TDR, movement in the video),
`GPS/`, `Events/`. If a `Bin/` folder (former name) already exists there without `Signals/`, new
`.bin` files keep going to `Bin/`. No sub-folder per acquisition group: the group is in the file
name and in the `.exp`.

Each file has a single role:

| File | Content | Written when |
|---|---|---|
| `.exp` | channels, calibration, files, videos, GPS, time zone | import, *File > Information*, GPS; only if it changes |
| `Events/*.tsv` | one scoring track with its states | when the scoring is saved |
| `GPS/*.gps.tsv` | one GPS trace (positions, UTC times) | GPS import; time zone corrected |
| `.pysleep` | shared analysis (montage, processing, groups, track order) | display change, closing |
| `%LOCALAPPDATA%\PySleep\views\*.local.json` | state of this computer: window, panels, position, cursor | closing |
| `%LOCALAPPDATA%\PySleep\cache\` | multi-scale pyramids (recomputable) | first opening |
| `*.pslayout` (anywhere) | reusable layout (JSON): `lanes` (order, visible, filters / processing, Y scale, height, mode), `groups`, `clip`, `video`, `nav_rows`, `nav_heights`, `nav_order` (vertical order of the navigator lines: `hyp:<track>`, `steps:<track>`, `track:<track>`, `files:<group>`, `videos:<camera>`, `gps:<trace>`, `nav` = next overview row; lines not listed keep their default place), `nav_hidden_tracks`, `trace_hidden_tracks`, `track_display` (`shade` / `band` / `both` per track name), `track_heights` (px in the band, per track name); missing tracks are ignored; old layouts without these keys: navigator and tracks unchanged | *Save layout as…* (Ctrl+Shift+L) |
| `*.pscalib` (anywhere) | IMU calibration (JSON, see below) | *Tools > IMU calibration > Save* |

> **Historical name.** The software was called PySleep before SnooPy (2026-12-02). Format
> identifiers keep the old name so that existing files stay readable (by both versions):
> extension `.pysleep`, headers `# PySleep events/markers/epochs`, local folders
> `%LOCALAPPDATA%\PySleep\…`, `.pscalib` (`pysleep-imu-calibration`).

Deleting the `.pysleep` only loses the display, never the scoring. A recording opens without a
`.pysleep` (EXP or EDF): its tracks are found in `Events/`.

## The .exp (v3)

UTF-8 XML. Paths (`FileName`) are relative to the `<FileDir>` of their block, itself relative to
the `.exp` (or absolute / UNC). Dates (`TStart`) are ISO 8601 with milliseconds and offset:
`2026-10-25T11:09:00.880+01:00`.

```xml
<Animal>
  <FormatVersion>3</FormatVersion>
  <Id>3f2a…</Id>                          <!-- unique id: owner of the tracks in Events/ -->
  <Name>PA</Name>
  <UtcOffset>+01:00</UtcOffset>           <!-- time zone of all the times (editable) -->

  <AcquisitionGroups>                     <!-- 1 group = 1 sampling rate -->
    <Group>
      <Name>Ephy</Name>
      <Format>bin</Format>                <!-- reader: bin (interleaved files) -->
      <TimeShift>12.5</TimeShift>         <!-- group shift (s), optional; 0 = original position -->
      <Locked>false</Locked>              <!-- optional: unlocked = can be dragged in the navigator -->
      <TimeScale>1.0002</TimeScale>       <!-- optional: drift (clock) correction, 1 = none -->
      <TimeAnchor>…</TimeAnchor>          <!-- with TimeScale: original time that does not move (start of 1st file) -->
      <ScaleGaps>false</ScaleGaps>        <!-- optional (default true): false = each file stretches from its own start -->
      <SyncLink>L1</SyncLink>             <!-- optional: groups with the same label are shifted together -->
      <SamplingRate>256</SamplingRate>    <!-- NOMINAL rate (the logger's), never modified -->
      <AcquisitionType>int16</AcquisitionType>  <!-- int16 uint16 int24 uint24 int32 uint32 float32 -->
      <NbChan>16</NbChan>                 <!-- number of columns in the .bin -->
      <HeaderOffset>0</HeaderOffset>      <!-- bytes to skip at the start of each file -->
      <Files>
        <FileDir>Signals</FileDir>
        <File><FileName>PA_Ephy_….bin</FileName><TStart>…</TStart>
              <TimeShift>-2</TimeShift></File>      <!-- shift of a single file, optional -->
        <File><FileName>Collar_….bin</FileName><TStart>…</TStart>
              <TimeFile>Collar_….time</TimeFile></File>  <!-- time file, optional (see below) -->
      </Files>
      <Channels>                          <!-- in column order -->
        <Channel>
          <Name>D1</Name><Unit>V</Unit>
          <Offset>0</Offset><Gain>1</Gain>
          <AcquisitionRangeMax>0.0128</AcquisitionRangeMax>  <!-- full range -->
          <AdcZero>0</AdcZero>
        </Channel>
      </Channels>
    </Group>
  </AcquisitionGroups>

  <VideoGroups>                           <!-- 1 group = 1 camera; several at once -->
    <Group>
      <Name>Top</Name>
      <FrameRate>30</FrameRate>
      <Files>
        <File><FileName>top_001.avi</FileName><TStart>…</TStart><Duration>…</Duration>
              <TimestampFile>top_001_Timers.txt</TimestampFile></File>   <!-- optional -->
      </Files>
    </Group>
  </VideoGroups>

  <GpsTracks>                             <!-- files: GPS/*.gps.tsv -->
    <Track><Name>…</Name><Color>#7dcfff</Color>
           <TimeShift>…</TimeShift><TimeScale>…</TimeScale><TimeAnchor>…</TimeAnchor>  <!-- shift, optional -->
           <Locked>false</Locked>      <!-- optional -->
           <SyncLink>rel:L1</SyncLink> <!-- optional: sources linked to the trace, see below -->
           <Files>…</Files></Track>
  </GpsTracks>
  <ConfigFile>…</ConfigFile>              <!-- original acquisition configuration (.cfg), optional -->
</Animal>
```

**Time file** (`<TimeFile>`, optional, per file; path relative to `FileDir` like `FileName`):
the instant of each STORED sample, little-endian **float64**, in **seconds elapsed since the
file's `TStart`**, one value per sample, increasing (same count as the samples of the `.bin`).
For irregular sampling (e.g. CSV import with "Keep the original instants"): the `.bin` values are
never modified; SnooPy exposes the group on a regular grid at `SamplingRate` (sample i at
i / SamplingRate s from `TStart`), computed when reading (linear interpolation of the part read;
nearest stored sample for reduced views). Without `TimeFile`: fixed rate, sample i at
`TStart` + i / SamplingRate. Shifts and drift (`TimeShift`, `TimeScale`…) apply on top as usual.
File ▸ Recording information shows the time base of each group.


**Time zone**: `<UtcOffset>` is authoritative. Changing it (by hand or in *File > Information*)
changes the time zone without changing the displayed times; data, videos and tracks stay aligned.

**Shift (resynchronisation).** `TStart` (and a video's timestamp file, a GPS point's time) remain
the original times; only shift parameters are written (`snoopy/core/timesync.py`):

    offset only : t = t_orig + TimeShift
    drift       : t = TimeAnchor + TimeShift + TimeScale × (t_orig − TimeAnchor)          (ScaleGaps true)
                  t = file start + TimeShift + TimeScale × (t_orig − file start)          (ScaleGaps false)

where `t_orig` = original time + the file's `TimeShift` (file-by-file shift). With `ScaleGaps`
(default), the intervals between files are corrected too (a clock that drifts continuously). The
effective sampling rate of a group is `SamplingRate / TimeScale`; `SamplingRate` stays the
nominal one. Video file: the file's `<TimeScale>` (t = start + video t × TimeScale; with a
timestamp file, the timer's times are stretched: drift of the clock that wrote the timer).
`<SyncLink>` (optional, acquisition groups, `VideoGroups` groups = cameras, and GPS traces): the
sources with the same label are shifted together. Two kinds:

- any label (`L1`…), acquisition groups only: same logger, same clock, hence the SAME shift
  parameters;
- label starting with `rel:` (as soon as a camera or a GPS trace is linked): the sources keep their present RELATIVE
  position; each one gets the same correction (new − current position) at the same instant. Used
  for the channels computed from a video: their `TStart` already includes the shift the camera had
  when they were computed. A file of a linked source follows the file it overlaps most.

In the navigator: right-click on the row of a group, camera or GPS track > *Unlock*, then drag the
row (Shift: a single file), or type the shift; *Back to the original position* resets offsets and
drifts to 0 (sources linked with `rel:` move by the same amount); *Link to* links two sources
(groups, cameras, GPS traces) or a scoring track, as does Tools ▸ *Links between sources…*.

**Synchronisation by multi-source marks.** A mark = the same event marked in several sources
(acquisition groups, cameras, GPS tracks): right-click on a channel > *Sync: mark here*, in the
video image > *Sync: mark this frame*, GPS menu > track > *Sync: mark at cursor*.
*Tools > Synchronisation…* chooses the reference (which does not move) and, per source, whole
group or file by file, offset only or offset + drift (2 or more distant marks), and whether the
intervals between files are corrected. **Scoring** follows a source only if it is linked to it (line
`# linked` of the track, see Scoring tracks); otherwise it does not move. With a drift or a file moved
alone, linked events and markers get their corrected time; a linked hypnogram keeps its grid and is read
again at the old times (a transition is right to within half a value). Before that, the tracks concerned
are copied in `Events/Before_resync/<date>/` (complete tracks, ignored on opening); undoing puts them back.
*Sampling rate…* in the same window corrects `SamplingRate` of a group; if the intervals between files are
corrected too, the file starts move in the same ratio, kept as the `TimeShift` of each file (`TStart`
unchanged). The shift history (`"sync_undo"` of the `.pysleep`) keeps the rates (`"rates"`) and the copy
of the tracks (`"tracks"`). *Undo the last shift* / *Back to original*. Marks are saved in the `.pysleep` (key
`"sync_pairs"`), each attached to the file of its source, so they follow the shift:

```json
{"marks": {"group:Ephy":  {"file": "PA_Ephy_….bin", "i": 123456},     // sample index
           "camera:Top":  {"file": "top_001.avi",   "v": 81.24},      // video local time (s)
           "gps:Collar":  {"t": "2026-03-01T08:12:00.000+01:00"}}}    // original time of the point
```

Optional `"off": true` on a mark: excluded from the fit (unchecked in the window, hollow point in
the correction preview), kept and still shown. Linked groups (`SyncLink` in the `.exp`, same
logger) are fitted together: the marks of every group of the link feed one fit.

Plugin settings for this recording (`app.recording_state()`): key `"plugin_state"` of the
`.pysleep`, `{plugin id: {…}}`; e.g. `imu3d` (3D orientation): channels and signs of the axes,
3D model (path, or `builtin:<name>` for a model supplied with SnooPy; rotation, colour), sign convention `"conv"` (`"biologging"`
or `"snoopy"`). Channels computed by a plugin (`{"op": "<id>.<name>", "args": [...], "p": {...}}`,
e.g. `imu3d.angle`) are kept like other derived channels; without the plugin, they are not
displayed. `imu3d` angle channels: `p.out` (`roll`, `pitch`, `heading`, `tilt`, `tilt_dir`,
`elev_x|y|z`, `q_w|x|y|z`), `p.conv` (absent in channels made before 2026-12-08: read
as `"snoopy"`, pitch + = X down), `p.rel_heading`, `p.C`, `p.name`. **No reference position in
imu3d since 2026-12-14**: the logger's reference position is set once in the IMU calibration
(`"orientation"` of the `.pscalib`) and is already in the `… cal` channels. An old `"ref"` key of
the imu3d state is dropped on opening; old angle channels keep their `p.C` (and `rot_ref`) and
are still computed; new ones have `p.C` null.

Old pairs `{"video": {"cam", "file", "v"}, "signal": {"group", "file", "i"}}`: converted on
reading. Shift history (last 30, for *Undo the last shift* even after a restart): key
`"sync_undo"` of the `.pysleep`, `[{"label", "when", "snap"}]`, `snap` = state BEFORE the shift
(`groups`: name -> [TimeShift, TimeScale, TimeAnchor, ScaleGaps, {file: TimeShift}]; `cameras`:
name -> [TimeShift, {file: [TimeShift, TimeScale]}]; `gps`: name -> [TimeShift, TimeScale,
TimeAnchor]). Deleting the `.pysleep` loses the history, not the shift: *Back to original* stays
possible (original times in the `.exp`). Scoring tracks follow the reference group (the first
acquisition group); shifting another group, a camera or a GPS track does not move them. In red in
the navigator: two files of the same group (or camera) that overlap.

**Conversion to physical units**

    phys = ((ADC − AdcZero) × AcquisitionRangeMax / 2^bits − Offset) / Gain

`bits` = 16, 24 or 32 depending on `AcquisitionType` (for `float32`: `phys = (value − Offset) / Gain`).

**TDR data (depth, temperature) added from a CSV** (external plugin `tdr`, repository
snoopy.plugin): `.exp` format unchanged. The CSV is not read at opening: its values are written
once into new **float32** `.bin` files (one column per channel, Gain 1, Offset 0: value = physical
value), in the `Signals/` folder next to the `.exp` (an existing `Bin/` is kept), named `<CSV name>_<YYYY-MM-DD_hh-mm-ss-mmm>.bin` (one per
regular piece: a gap in the timestamps starts a new file). They form a separate acquisition group
("Time-depth recorder" by default), `TStart` = CSV time in the time zone chosen at import; units:
depth `m`, temperature `°C`.

**Videos and timestamp file.** If there is a timestamp file (`<TimestampFile>`, or
`<video>_Timers.txt` next to the video), it is authoritative: the video starts at the **first date
of the file** and each frame is shown at its own time. Otherwise: `TStart` and the frame rate.
Formats read: SlipAnalysis (`TimerCnt  ImageBuff  Image TimeStamp …`, "No Date" interpolated) and
StreamPix / ViewPoint / PiCamera (2 header lines, then `n°  date`), dates
`yyyy-mm-dd_HH-MM-SS.FFF` in wall-clock time (the recording's time zone).

## GPS traces (`GPS/*.gps.tsv`)

Tab-separated UTF-8 text written once at import (*GPS > Import GPS track*); the original file is not
modified and no longer needed. The trace is listed in the `.exp` (`<GpsTracks>`), like any recorded
data; its shift and drift stay in the `.exp`, the file keeps the original times.

```
# SnooPy gps 1
# name	Collar
# source	D:\…\collar_6934.csv          original file (informative)
# time_zone	local                      how its times were read: local (as the recording) | UTC | hours (+1, -3…)
# utc_offset	+01:00                     UTC offset actually applied
time	lon	lat	altitude	speed
2026-03-01T07:12:00.000Z	4.8357123	45.7640432	182.4	0.31
```

* `time` (ISO 8601, UTC), `lon`, `lat` (decimal degrees, WGS84) are required, in any order. Rows in
  order of time, at any interval; nothing is interpolated: a gap stays a gap.
* The other columns of the original file are kept, with their own names and units (decimal commas
  become points; entirely empty columns are dropped). SnooPy does not use them yet.
* Rows without a valid position are dropped and counted at import. A time without `Z` is UTC.
* `time_zone` `local`: if the recording's time zone is corrected (*File > Information*), the times of
  the file are corrected too when the `.exp` is saved. *File time reference…* also rewrites them.
* No compatibility with the `.exp` written before 2026-12-17, which listed the CSV itself: the trace is
  reported on opening; import the CSV again.

## Scoring tracks (`Events/`)

Three types, one UTF-8 TSV file each. The leading `#` lines describe the track; then come the
column header and the data.

```
# PySleep events 1                       (events 1 | markers 1 | epochs 2 | density 1)
# name	Breathing
# recording	3f2a…                            <Id> of the owning .exp (several .exp per folder)
# source	\\server\…\test.boris            original file of an import (informative)
# linked	group:EPHY                       source it follows (group:<name>, camera:<name>, gps:<name>); absent = none
# tstart	2026-01-24T11:50:00.566+01:00    time origin of the track
# display	band                             (events) all | channel | band
# allow_overlap	true                     (events)
# state	1	breathing	b	#ff0000	description	category
start_s	end_s	code	label	comment	start_time	channel
529342.5420	529344.2750	1	breathing		2026-01-30T14:52:23.108+01:00
```

The `# state` fields (code, label, key, colour, description, category) are escaped (`\n`, `\\`).
Other `#` lines of an import (BORIS offset…) are kept.

* **Events** (`.events.tsv`): intervals `[start_s, end_s)` in s from `tstart`; `channel` =
  channel(s) concerned, separated by `,`, empty = all.
* **Markers** (`.markers.tsv`): instants; columns `time_s code label comment time`.
* **States** (`.epochs.tsv`: hypnogram, or any behaviour scored epoch by epoch; "state track" in
  the menus): ONE ROW PER BOUT (consecutive epochs with the same state). The header adds `# epoch`
  (scoring epoch, s), `# rate` (time resolution, values/s: every bound is a multiple of `1/rate`) and
  `# default` (code of the unscored state, 0).

  ```
  # PySleep epochs 2
  # name	Hypnogram
  # recording	3f2a…
  # tstart	2026-01-24T11:50:00.000+01:00
  # epoch	5
  # rate	1
  # default	0
  # state	1	AW	1	#0000ff		
  # state	3	SWS	3	#ff0000		
  start_s	end_s	code	label	start_time
  0	35	1	AW	2026-01-24T11:50:00.000+01:00
  35	410	3	SWS	2026-01-24T11:50:35.000+01:00
  ```

  Unscored periods are written too (`default` code): a period WITHOUT a row is a period without
  recording. Tracks created by SnooPy start at the first multiple of the epoch on a grid anchored at
  midnight, so the grids of all days coincide. Written by hand or by a script: rows in any order,
  unscored bouts may be left out, `code` may be empty if `label` names a state, a decimal comma is
  accepted; if two rows overlap, the last one wins. A file that cannot be read is reported on
  opening and never modified.
* **Hypnodensity** (option, automatic scoring): `<track>.density.tsv`, named in the header of the
  `.epochs.tsv` by `# density`. Probability of each state, one row per value of the track, 3 decimals;
  columns `start_s` (s from its own `# tstart`), then one per state, whose codes are in `# codes`.
  Instants without probabilities have no row. Rewritten only when it changes, not when the states are
  corrected by hand.

  ```
  # PySleep density 1
  # name	Automatic hypnodensity
  # tstart	2026-01-24T11:50:00.000+01:00
  # rate	1
  # codes	1	2	3	4
  start_s	AW	QW	SWS	PS
  0	0.912	0.071	0.015	0.002
  ```

Reading them, one value per second:

```python
import numpy as np, pandas as pd
b = pd.read_csv("Rat1_Hypnogram.epochs.tsv", sep="\t", comment="#")
t = np.arange(0, b.end_s.max())                        # s since "# tstart"
k = np.searchsorted(b.start_s, t, side="right") - 1    # (rows in order of time, as SnooPy writes them)
state = np.where(t < b.end_s.to_numpy()[k], b.code.to_numpy()[k], -1)   # -1: no recording
p = pd.read_csv("Rat1_Hypnogram.density.tsv", sep="\t", comment="#")
```

*Scoring > Export* also writes one row per epoch (`.csv`, chosen step) and SlipAnalysis `.H` files.

**Old format (`# PySleep epochs 1`, before 2026-12-17).** Rows `file  tstart  n` listing binary `.H`
files (one value every `1/rate` s, type in `# dtype`), hypnodensity in a little-endian float32 file
(`# density`, `# density_codes`). Still read; converted the first time the track is saved: the old
`.epochs.tsv` is kept as `<name>.epochs.tsv.v1.bak`, the `.H` and `_density.bin` files are never
modified nor deleted. If a `.H` is missing, SnooPy says so on opening and does not convert the track
until it is edited. Versions before this one cannot read `epochs 2`.

`label`, `start_time` and `time` are informative (recomputed at each save). A file is never
overwritten by a new track (suffix `_2`, `_v2`…). A removed track goes to `Events/Deleted/` on save.

## Unsupervised scoring result (`*_unsupervised.npz`)

External plugin `unsupervised` (snoopy.plugin repository). Written only on request ("Save…" button of the window), in a new file (proposed name:
`<recording>_unsupervised.npz`, suffix `_2`… if it exists). Compressed NumPy archive, without
Python objects (`allow_pickle=False`):

* `header`: JSON text, `{version, step, origin, profile_keys, interp_keys, order_note, meta}`;
  `meta` = settings (role of each channel by name, preset, window and step (fixed: 2 s, 1 s),
  normalisation (`norm`), `notch`, `pulse`, resampling, method, number of clusters, smoothing,
  context, `weights` (weight of each modality: `eeg`, `emg`, `movement`, `posture`, `pulse`,
  `other`; default 1, posture 0), sustained activity, track name) and `names` (state chosen for
  each cluster). A file without `weights` reloads with all weights at 1; the old key `advanced`
  is ignored.
* `labels` (n) cluster of each step (`-1` sustained activity, `-2` unclassified); `proba` (n × k)
  cluster hypnodensity; `Z2` (n × 2) UMAP scatter; `active` (n); `bic_k`, `bic_v`; `profiles`
  (features × k); `interp` (features × n, readable features per step); `spectra` (k × bands,
  optional); `Z` (n × 8, float32) reduction used for clustering and `mask` (n) classified steps
  (optional: redo the clustering without recomputing after loading). The features themselves are
  not saved (too large). Step `i` covers `[origin + i·step, origin + (i+1)·step)` (s from the
  start of the recording).

## Automatic scoring model (`*.psmodel`)

Written only on request ("Save the model…", or `tools/autoscore_batch.py train`). Python pickle
`{"version": 3, "model": job.Model}`: random forest, HMM transitions, states, rules (`norm`:
`inactive` (default) / `inactive_daily` / `activity` / `all`; `qw`: `split` (default) / `learnt`
/ `activity` (AW / QW decision per second); `activity_source`: `compute` (VeDBA > 0.05 g, ≥ 1 s,
default) / `track` (track `activity_track`); `pulse`, `notch`, `resample`, smoothing…) and the
feature names of the common chain (`snoopy/core/vigilance.py`, named by role: `EEG1 …`,
`EMG1 …`, `Movement`, `PPG1 …`; all features normalised on the `norm` reference, no EEG
coherence). Versions refused at loading ("train a new model"): 2 (common chain with coherence,
EMG / movement normalised on the whole recording) and 1 (old features: averaged EEG,
theta / delta ratio, EMG 20–45 Hz). Open only if it comes from SnooPy (pickle).

## IMU calibration (`*.pscalib`)

JSON, `{"format": "pysleep-imu-calibration", "version": …, "sensors": {…}, …}`, written by
*Tools > IMU calibration*. Per sensor (accelerometer, magnetometer, gyroscope): the channels, the
method and the correction (offset, gain per axis, axis alignment matrix). Applying it never
modifies the data: it creates derived channels "… cal" (spec `imucal`).

Optional `"orientation"` (reference position, button *Set reference position*): the mounting
correction of the logger, so that every recording made with the same logger gets its "… cal"
channels in the frame chosen once:

```json
"orientation": {"matrix": [[…], […], […]], "mode": "level" | "full", "time": 12.0,
                "source": "<recording of the reference>", "acc": [x, y, z], "mag": [x, y, z] | null}
```

* `matrix` (3×3, rotation): `w_frame = matrix · w_calibrated`, applied to all the sensors of the
  file (accelerometer, magnetometer, gyroscope; same axes).
* `mode`: `"level"` = smallest rotation bringing gravity at the reference onto +Z (true heading
  kept); `"full"` = in addition, heading of X at the reference = 0 (needs the magnetometer;
  without it, same as `"level"`). Same conventions as the 3D orientation plugin (imu3d).
* `time` (s from the start), `source`, `acc`, `mag`: the reference (calibrated medians over
  ± 0.5 s), for information.

Applied channels: each `imucal` spec has `p.row` = row *i* of `matrix · M` (the core operation is
unchanged: `row · (v − offset)`) and keeps the correction in `p.orientation` (same dictionary), so
that the calibration itself (`M = matrixᵀ · rows`) is found again when the window is reopened.
Files without `"orientation"` (older ones) are read as before.

## Imports and old files

* `.exp` v1 (SlipAnalysis): read, never modified; saving offers an `.exp` v3 next to it.
* `.exp` v2: read, then migrated to v3 at the first save (copy `<name>.exp.v2.bak`); its tracks
  are rewritten into `Events/` (existing `.H` files are read, never modified).
* BORIS imports (external plugin `boris`, snoopy.plugin repository), SlipAnalysis `.mat`, hypnograms from another `.exp`: converted into SnooPy tracks
  in `Events/`; the original files are not modified.
* No data file (`.bin`, videos, original `.H`) is moved or copied.
