# SnooPy — User manual

*Version 0.10.0. The screenshots are taken on a simulated recording (rat "Rat1": EEG, EMG, ECG,
accelerometer, magnetometer, two cameras, GPS). What changed since 0.9.8: § 15. The French manual
(`MANUAL.md`) is the reference text.*

SnooPy is used to **view**, **score** and **analyse** long recordings (several days) of
electrophysiology and sensors (EEG, EMG, accelerometer, temperature, GPS…) together with
their **videos**. It replaces SlipAnalysis (MATLAB) and reads its files. Data are never
loaded entirely into memory: you go from one second to one week without waiting.

The interface is in English or French (**File ▸ Options… ▸ General ▸ Language (next
start)**, applied at the next start). **Help ▸ User manual (PDF)…** opens this manual in
the language of the interface.

---

## 1. Installing and starting

**With Python (development computer).** Once the `pysleep` conda environment is created
(see the README): double-click **`SnooPy.bat`**, or drop a `.exp` / `.edf` file on it to
open it directly.

**Standalone version (no Python).** Unzip `SnooPy-<version>-win64.zip` and start
`SnooPy.exe`. To build this version: `Build_SnooPy.bat` (PyInstaller). **Close
SnooPy.exe before rebuilding**, otherwise its files are locked and the build stops.

**Former name.** SnooPy used to be called PySleep. At the first start, its settings (recent
files, layouts, workspaces, tool options) are taken over; existing files (`.pysleep`,
`Events/`) still open. Automatic scoring models trained with older measures must be trained
again (§ 10.4).

## 2. Files

| File | Content | Written by |
|---|---|---|
| `*.bin` (+ `.cfg`) | the signals | the logger, or SnooPy when it converts a CSV; afterwards **never modified** |
| videos (`.avi`, `.mp4`…) + `_Timers.txt` | frames and time stamps | the camera — **never modified** |
| `<name>.exp` | description of the recording: acquisition groups, channels, videos, GPS tracks, time zone, resyncs, links between sources | imports, Recording info, Synchronisation, Links |
| `<name>.exp.before_append_<date>.bak`, `….before_remove_<date>.bak` | copy of the `.exp` made before adding or removing signals | adding / removing signals |
| `Events/*.epochs.tsv` | a state track: **one row per bout** (start, end, state) | Ctrl+S, automatic save, tools |
| `Events/*.density.tsv` | the hypnodensity of a track (probability of each state) | automatic scoring |
| `Events/*.events.tsv`, `*.markers.tsv` | an event track, a marker track | Ctrl+S, automatic save, tools |
| `GPS/*.gps.tsv` | a GPS track (UTC times, longitude, latitude, other columns) | GPS ▸ Import GPS track |
| `<name>.pysleep` | the analysis: order and settings of the channels, preprocessing, display groups, navigator rows, synchronisation markers and history, plugin settings | automatic |
| `<name>_autoscored.exp` | a recording scored automatically in a new file (same data) | Tools ▸ Automatic scoring |
| `*.pscalib` | an IMU calibration and, if set, the reference position of the logger; reusable | Tools ▸ IMU calibration |

The original data are **never moved or modified**: the `.exp` stores their path. The `.tsv`
files are text (columns separated by tabs): they open in Excel, R or Python, and each one holds
its states and its time origin. Every **export** suggests **the folder of the open `.exp`** by
default. The window layout and the position in the recording are specific to each computer
(`%LOCALAPPDATA%\PySleep\views`). File formats in detail: [FORMAT.md](FORMAT.md).

### Recommended folders

One folder per recording:

```
Rat1/
├── Rat1.exp          description of the recording
├── Rat1.pysleep      display and analysis
├── Signals/          signals (.bin)
├── Video/            videos and _Timers.txt files
├── GPS/              GPS traces (.gps.tsv)
├── Events/           scoring
└── Originals/        optional: source files (.cfg, imported CSV, .boris…)
```

This is a recommendation, not a requirement: the `.exp` stores the path of every signal and video
file, so they can be in any folder or on another drive. SnooPy never moves a file. It creates
`Events/`, `GPS/` and, for the signals it converts (CSV…), `Signals/`; if a `Bin/` folder (former
name) already exists next to the `.exp`, it keeps using it. If everything is in the folder of the
`.exp`, the paths are relative: the whole folder can be moved or copied to another computer. After
moving or renaming a signal or video folder yourself, correct its path (`FileDir`) in the `.exp`.

### Old .H and _density.bin files

Up to 0.9.8, states were stored in binary `.H` files (and `_density.bin` for the hypnodensity).
An old recording opens normally; the first time the scoring is saved, the track is written in
the new format. The `.H` files are not modified, and the old `.epochs.tsv` is kept as `.v1.bak`.

**An older version of SnooPy cannot read the new files**: update all computers at the same
time. For the old MATLAB software, the `.H` export still exists (§ 7.9).

## 3. The main window

![Main window: channels on the left, signals in the centre, video and scoring on the right, navigator at the bottom](manual/img_en/main.png)

- **Toolbar** (top): start / previous epoch / window length / next epoch / end, play ▶
  and speed, sound, **Auto** (automatic range), − / + (amplitude), **Clip**, time mode,
  **Go to** field (`hh:mm[:ss]` or a date).
- **Channels** (left): scoring tracks and list of channels.
- **Signals** (centre): the stacked channels; above them, the **band** (one row per
  state, event or marker track shown as a band, in the order of the track
  list, **with its name on the left**, elided in the middle when too long); the current
  epoch framed in orange; the scale of each channel on the right (its limits at the exact
  edges of the lane).
- **Video** and **Scoring** (right).
- **Navigator** (bottom): the whole recording.
- **Status bar** (bottom): file, number of groups and channels, duration, cursor time,
  displayed range.

Each panel can be moved, floated or closed; **View ▸ Panels** shows them again (Navigator,
Scoring, Channels, GPS, Power spectrum, Video, Event list, 3D orientation). Right-click on
the title of a panel ▸ *Move to* places it (left, right, top, bottom, floating). The layout
is stored with the view.

![View menu](manual/img_en/menu_vue.png)

## 4. Opening or importing a recording

### 4.1 Open
**File ▸ Open…** (Ctrl+O): a `.exp` or a `.edf`. **File ▸ Recent** reopens the last
files. When a file is reopened, SnooPy restores the view, the channel settings, the
display groups and the scoring tracks.

**File ▸ Close recording** (Ctrl+W): offers to save modified scoring, stores the view,
then leaves an empty window (as at start).

The **File ▸ Import signals** menu has two parts:

| Create a recording | Add data to a recording |
|---|---|
| *Import (Phynitty: .bin + .cfg)…* (§ 4.2) | *Add .bin files to an .exp…* (§ 4.2) |
| *CSV file → new recording (.exp)…* (§ 4.3) | *Time-stamped CSV file (new group)…* (§ 4.3) |
|  | *Add TDR data…* (`tdr` plugin, § 12) |

### 4.2 Import Phynitty data (.bin + .cfg)
**File ▸ Import signals ▸ Import (Phynitty: .bin + .cfg)…** (Ctrl+I) creates a `.exp`:

![Phynitty import](manual/img_en/import_phynitty.png)

1. **Folder of the .bin files** and **configuration file** (`.cfg`): the table shows the
   acquisition groups found (sampling rate, channels, number of files, duration).
2. **Videos (optional)**: *Add…* the files. The **Video group** column (one camera) is
   suggested from the name (`cam1` → `Cam1`) and can be edited in the list; the
   *default group* is used when the name says nothing.
3. **v2 .exp file created**: suggested at the common root of the files. Options: create an
   empty state track (epoch length), open after import.

The import **always creates a `.exp`**: it adds nothing to the open recording. The
suggested name depends on the data (`<prefix>_<start date>.exp`): other `.bin` files give
another `.exp`. Importing the same data again offers to **replace** the existing `.exp`;
it then keeps its identifier, so the scoring already done (`Events/`) and the analysis
(`.pysleep`) stay attached. Settings made since in *Recording info* and the video
resynchronisations of the replaced `.exp` start from scratch.
To **complete** an existing `.exp`, see below.

#### Adding .bin files to an existing .exp
**File ▸ Import signals ▸ Add .bin files to an .exp…** (or the **Add to an existing .exp…** button of the
import window): the open `.exp` is suggested; *Add…* picks the `.bin` files. As in the
import, each file's start time comes from its name
(`…_Imu_YYYY-MM-DD_hh-mm-ss-mmm.bin`) and its duration from its size. The
**configuration of the new files** (`.cfg` / CSV) is looked for in their folder (or its
parent), otherwise the recording's is used; another one can be chosen.

**Where to put the files**:
- **After the existing group of the same type** (longer recording: following sessions):
  each file is placed by time in its group (Ephy, Aux, Imu, Oxym). Refused, with a
  message: missing group, size not matching its channels and type, different
  configuration (rate, channels, type), file already present, **overlap** with a file of
  the group. Another prefix (another animal?) is only reported.
- **In a new group** (another logger, recording **at the same time**): an acquisition
  group is created with the rate, channels (and their names) and type of the
  configuration; its name is suggested ("Imu 2") and can be changed. Overlapping the
  other groups is then normal; only the added files must not overlap each other. Its
  channels are added to the view, after the others.

The new group is **chosen automatically**, with the reason shown, when the configuration
differs from the existing group, when the files overlap it in time, or when there is no
group of that type; the choice can always be changed. A clock offset between the two
loggers can then be corrected by **shifting** the group (navigator: unlock it, then drag
its row, § 9).

The `.bin` files are never copied, moved or modified. The `.exp` is rewritten after a
copy `<name>.exp.before_append_<date>.bak`. **State tracks** are extended over the new
files (unscored epochs); the scoring already done stays at the same time. The open
recording is saved first (scoring, view), then reopened. If the new files start before
the recording, its start is moved earlier (reported); events and states keep their clock time.

#### Removing a file or a group
In the **navigator**, unlock the group (right-click on its row ▸ *Unlock to resync*), then
right-click ▸ **Remove the file** (the one under the mouse) or **Remove the group**. The `.exp`
no longer lists them; the `.bin` files stay on disk. The scoring is saved first and keeps its
times; a copy `<name>.exp.before_remove_<date>.bak` is kept. At least one file must remain.

### 4.3 Import a CSV file (sensor, collar, eye tracking…)
Any text file with one measurement per line can become signals:

- **CSV file → new recording (.exp)…** creates a `.exp` from the CSV alone, next to it by
  default (an existing `.exp` is never replaced);
- **Time-stamped CSV file (new group)…** adds its columns to the open recording, as a new
  acquisition group.

![Importing a CSV file](manual/img_en/csv_import.png)

The settings are **guessed** from the start of the file; check them:

| Setting | Role |
|---|---|
| *Header lines*, *Delimiter*, *Decimal mark* | how the file is read; the last header line gives the column names |
| *Time* | **Date and time**; **Time of day, no date**; **Seconds from a start**; **None (fixed rate)** |
| *Time format* | automatic, chosen or typed: `dd.MM.yyyy HH:mm:ss.zzz`, AP for AM / PM |
| *Date (first line)* | for a time without date: taken from the file name if it is there, otherwise to check; midnight crossings are recognised |
| *Time zone of the file's times* | that of the recording, UTC or an offset |
| *Group sampling rate* | *Estimate* computes it from the timestamps |
| *New file after a gap of* | a longer interruption starts a new `.bin` |
| *Value of the empty cells* | empty = no data (NaN); a number = this value in place of "-", "NA"… |
| *Channels to import* | columns to keep, their name and unit |

The window shows whether the data **overlap the recording**, and whether the timestamps are
**stable**, of variable rate or irregular, with an advice. Then choose the time base:

- **Resample on a regular grid**: enough when the clock is regular;
- **Keep the original instants**: the values are unchanged and a time file is written next to
  them; for a variable or irregular rate.

Tick **Timestamped packets** for a logger that writes the right time only at the start of each
packet of samples (often to the second): the samples are spread evenly between the packet
starts, and the real rate is computed over the whole file.

The CSV is **converted once** to `.bin` in `Signals/`; it is neither modified nor linked to the
recording. A clock offset with the other sources is corrected afterwards: § 9.

### 4.4 Convert an old .exp (SlipAnalysis v1)
When an old `.exp` is opened (*File ▸ Open…*), SnooPy offers to convert it to the SnooPy
format. Conversion window: choose what to keep (videos, state track, state list) and
the name of the new `.exp`, suggested **in the same folder** as the old one
(`<name>_v2.exp`; a file named only `.exp` takes the name of its folder). The old `.H` files
are read and the track is written as `.epochs.tsv`. The old `.exp` and its `.H` files are not
modified.

### 4.5 Recording info
**File ▸ Recording info…** (Ctrl+Shift+I): what the `.exp` describes, and what can be
corrected: name, time zone, clock shift, names of the groups, names and units of the channels.
Only the `.exp` is rewritten. The *Time base* column tells whether a group has a fixed rate or a
time file (§ 4.3). The **sampling rate** is only shown: it is corrected in *Tools ▸
Synchronisation… ▸ Sampling rate…* (§ 9.4).

![Recording info](manual/img_en/recinfo.png)

### 4.6 Adding or removing videos
**File ▸ Import videos…**:

![Video manager](manual/img_en/videos.png)

- **Add files…**: for each video, the start comes from the `_Timers.txt` file if it
  exists (it is then authoritative: start and frame rate greyed out), otherwise from the
  date in the file name. The frame rate can be corrected row by row or *Apply to all*.
- **Video group**: each new video goes into the chosen group (camera); typing a new name
  creates the group. One camera = one row in the navigator and one image in the Video
  panel.
- **Remove**: removes the selected videos from the recording (the files stay on disk).
- Nothing is copied. To resynchronise afterwards: see § 9.

### 4.7 GPS
**GPS ▸ Import GPS track…**: choose a CSV, then its columns (date / time, longitude, latitude)
and the time reference (*Same as the recording* or *UTC + offset*). Times ending with `Z` or
`+01:00` are recognised as absolute.

![Importing a GPS track](manual/img_en/gps_import.png)

- The CSV is **converted** to a `.gps.tsv` in the `GPS/` folder: UTC times, positions and all the
  other columns (altitude, speed…). The CSV is neither modified nor read again. A `.gps.tsv` made
  for another recording is imported directly.
- Date and time must be in **a single column**, year first (`2024-10-07 15:13:31`). `dd/mm/yyyy`
  dates and GPX files are not read.
- An old `.exp` that still lists a GPS CSV: SnooPy reports it on opening; import the CSV again.

Each track has its submenu: *File time reference…* (correct the time zone), *Sync: mark at
cursor* (§ 9) and *Remove…* (the file stays on disk). The **GPS** panel shows the track and the
position at the cursor: *Show all*, *Window* (zoom on the displayed part), *Follow* (position in
the centre), *States* (track coloured by the state track), and the base map (satellite or plan;
the displayed area is then requested from the map server over the Internet). In the
**navigator**, one row "⌖ name" per track shows where there are positions (the bar is
interrupted after 2 min without a position).

## 5. Navigating

### 5.1 In the signals
| Action | Effect |
|---|---|
| Wheel | next / previous epoch, one notch = one epoch (the cursor and the orange epoch frame keep their place on screen) |
| Alt + wheel | next / previous window |
| Ctrl + wheel | time zoom |
| Shift + wheel | amplitude |
| Drag in the traces | move |
| Click | place the cursor |
| ← / → | previous / next epoch |
| Ctrl + ← / → | previous / next window (same: the epoch frame keeps its place) |
| Shift + ← / → | small step |
| + / − | window length |
| ↑ / ↓ | amplitude × 2 / ÷ 2 |
| PgUp / PgDn | previous / next file |
| Home / End | start / end of the recording |
| Alt + E | window = one epoch |
| Alt + A | automatic range |
| Alt + C | clip (clips the traces to their lane) |
| Alt + T | next time mode |
| Ctrl + G | go to a time (*Go to* field) |
| Space | play / pause |

**Time mode** (list in the toolbar, or **View ▸ Time display**): clock time, or time since
the start (h:min:s, hours, minutes, seconds). The **Go to** field (Ctrl+G) accepts a time
in that format (`hh:mm[:ss]`, a date, or a number of hours, minutes… depending on the
mode). **Display unit**: default prefix of each unit in *File ▸ Options… ▸ Display ▸
Prefix per unit* (µV, mV…); a channel can have its own (right-click ▸ *Display ▸ Unit*).

### 5.2 The navigator

![Navigator: state tracks, data files](manual/img_en/panel_navigator.png)

The navigator shows the whole recording: at the top each state track (colour band and
steps; a **hypnodensity** as stacked probabilities), then the event tracks, the data
files of each acquisition group (gaps are visible), one row per camera and one row per
GPS track.

- **Light area** = displayed window: drag it to move the view; drag an edge to stretch
  it (Ctrl + drag if the area is narrow).
- **Click**: centre the view; **wheel**: scroll in time; **Ctrl + wheel**: zoom of the
  strip around the mouse (as in the signals); **double-click**: see everything.
- **Height**: drag the edge of the panel; the rows stretch (minimum: the natural height
  of the content).
- **Height of each row**: right-click ▸ *Row heights…*: one height
  in px per row (band and steps of each state track, each event / marker track, data files,
  videos), applied live; *Default heights* goes back to 16 px per track. Useful for a
  track whose states overlap (one state per height slice). Stored with the view
  (`.pysleep`).
- **Order of the rows**: drag the **name** of a row (left column) up or down. Every row moves:
  tracks, overviews, files, cameras, GPS. Right-click ▸ *Default line order* to go back.
- **Right-click on the row of a group or a camera**: unlock to resync with the mouse,
  *Synchronisation…*, *Links between sources…*, *Link to*, remove a file (§ 4.2, § 9).
- **Right-click ▸ Add row…**: add an overview row (time-frequency of a whole channel, or a
  channel as a curve / as a colour code: temperature, light…); on an overview row:
  *Edit…*, *Move up*, *Move down*, *Remove row*.
- **Right-click ▸ Show in navigator**: which tracks appear (one box per track: for example
  the automatic hypnogram, its hypnodensity, or both) and which rows (state colours and
  steps, files, videos, GPS, Y sub-grid).
- Unscored parts of a state track are empty: this is normal until that part is scored.

## 6. Channels and their display

### 6.1 The Channels panel

![Channels panel: scoring tracks at the top, channels below](manual/img_en/panel_channels.png)

- **Check box**: show / hide the channel. *Filter…* field: by name; *All* / *None*.
- **Drag and drop**: order of the channels (also in the names on the left of the
  traces).
- **Right-click on a scoring track**: *Display on the signals* (shading, band, or both),
  *Height in the strip*, properties.
- **Click**: select; **Ctrl + click**: multiple selection (the combination menu opens when
  Ctrl is released); **Ctrl + A** / **Esc**: all / none.
- **Double-click** or **F2**: rename; **right-click**: channel menu.
- **Double-click on the right scale**: display range (min / max, unit).
- *View ▸ Show all channels* shows the hidden channels again.

### 6.2 Processing channels (right-click)
The processing applies to the **selected channels** (click, Ctrl + click): **right-click**
on a channel (in the traces or the Channels panel) opens their menu:

- *Rename…* (F2), *Duplicate*, *Hide*, *Delete* (computed channels), *Split traces*
  (overlaid channel);
- **Display**: *Range* (display range, original range, auto range), mode (line or
  intensity map; stacked areas for a channel with several traces), **Unit**, **Channel
  height** (×0.5 to ×6), *Overlay on one axis* (≥ 2 channels), **Colour**.
  Overlaid X, Y, Z axes always have the same colours: X red, Y green, Z blue;
- **Display group** (§ 6.3);
- **Preprocessing chain…**, **Combine** (≥ 2 channels), **Angles / activity (X, Y, Z)**
  (3 channels), **Spectral**, **Rate** (below).

**Preprocessing chain…** — filters applied to the channel for display (the data do not
change): high-pass, low-pass, band-pass, band-stop, notch, DC removal, moving mean or
RMS, rectification, Hilbert amplitude. The filters come from the **preprocessing bank**
(named, reusable filters; *Signals ▸ Processing list…* shows them all); ↑ ↓ set the order.

![Preprocessing chain](manual/img_en/preproc.png)

**Spectral ▸ Band power / amplitude…** — creates a computed channel: power or amplitude of a
band (delta, theta… or free limits), method (Hilbert, RMS) and sliding window. Settings
apply live; *Cancel* removes the channel. **Spectral ▸ All bands (stacked areas)**: the
power of every defined band, in % of the total.

![Band power / amplitude](manual/img_en/band.png)

**Spectral ▸ Spectrogram…** — time-frequency channel: multitaper (MTT), STFT, Welch,
wavelets (Morlet, Paul…), superlets; frequencies, window, step, colour map. The computation
runs in the background. **Spectral ▸ Instantaneous frequency…**: frequency (Hz) within a
band, live settings. **Spectral ▸ Power spectrum**: opens the panel (§ 6.4).

![Spectrogram](manual/img_en/spectrogram.png)

**Rate ▸ Threshold crossing rate…** (breathing, beats…) and **Rate ▸ Inter-peak
interval…** (between two successive peaks: their interval, or the instantaneous frequency
1 / interval): new channel, threshold suggested from the visible part, live settings.
Filtering the channel first (preprocessing chain) makes the detection safer.

**Combine** (≥ 2 channels) — difference A − B or B − A (A = the first channel clicked), norm
√(Σx²) (e.g. accelerometer X Y Z), mean, sum. The result is a new channel; the original
channel stays.

The **Signals** menu only holds *Processing list…*, *Frequency band definitions…* (the named
bands, delta 0.5–4 Hz…, used everywhere: band power, spectra, power spectrum) and *Group
manager…* (§ 6.3), plus processing added by plugins.

![Signals menu](manual/img_en/menu_signaux.png)

#### Accelerometer: elevation, bank, VeDBA
Select the **3 channels X, Y, Z** of an accelerometer (click them in that order), right-click
▸ **Angles / activity (X, Y, Z)**: *Elevation (pitch)*, *Bank (roll)*, *VeDBA*, or *All
three*. Each computation creates a new channel (the data do not change). Calibrated
"… cal" channels (§ 10.6) can be used as X, Y, Z.

The angles are computed on the **raw** signals (no filter): they are only correct when the
accelerometer measures gravity alone (animal still or moving slowly). During a movement,
dynamic acceleration adds up and the angle is meaningless.

| Channel | Computation, at each sample | Range |
|---|---|---|
| Elevation (pitch) | atan2(−X, √(Y² + Z²)), in degrees: angle of the X axis with the horizontal | −90° to +90° |
| Bank (roll) | atan2(Y, Z), in degrees: rotation about the X axis | −180° to +180° |
| VeDBA | √(dX² + dY² + dZ²), with d = axis − its centred moving mean over 2 s | ≥ 0, in g |

The sign of the angles depends on how the logger sits on the animal and on the sensor
convention: check it on a known posture (animal flat: elevation and bank close to 0°).

**VeDBA** (*vectorial dynamic body acceleration*): norm of the **dynamic** acceleration.
The static component (gravity, posture) is removed axis by axis:

    d(t) = A(t) − mean of A over [t − T/2, t + T/2]        T = 2 s
    VeDBA(t) = √(dX² + dY² + dZ²)

- **Rectangular, centred moving mean**: T × fs samples of equal weight (200 for 2 s at
  100 Hz), as many before as after. No delay, but a sudden movement is spread by about
  ±T/2. At the edges of the recording, the first and last values are repeated.
- **Filter effect**: subtracting this mean is a soft high-pass. The −3 dB cut-off is near
  0.76 / T (about 0.4 Hz for 2 s, 0.8 Hz for 1 s, 0.15 Hz for 5 s), with a slight overshoot
  (up to about +22 %) near 1.43 / T (0.7 Hz for 2 s). Gravity and posture changes disappear; a shorter T
  keeps only faster movements.
- **Activity detection** (Tools ▸ Activity detection): same computation, with an
  adjustable T (*VeDBA: moving mean*, 2 s by default, 0.1 to 20 s), then the VeDBA is
  **averaged over each 0.1 s step** before being compared with the threshold. Movements
  closer than 0.3 s (adjustable) are merged. The event track therefore looks less "jumpy"
  than the VeDBA channel, which shows every sample. The window shows the computation with
  the chosen values. **Default: threshold fixed at 0.05 g, movements of at least 1 s**
  (chosen on 5 rats: active / quiet wake defined this way agrees with the manual scoring at
  kappa 0.87, against 0.67 with the threshold learnt on the noise floor, too low).
  *Learnt threshold (noise floor + sensitivity)* is still offered.

### 6.3 Display groups
A **display group** (EEG, EMG, Accelero…) gathers channels that share colour, display
range and preprocessing chain: setting the group sets all its channels, and a channel
added to the group immediately receives its settings.

- Right-click on the channels ▸ **Display group**: *New group from selection…*, *Add to
  group*, *Remove from group*.
- **Signals ▸ Group manager…**: create, rename, colour, set.

![Display group manager](manual/img_en/groups.png)

Groups are saved in the `.pysleep` and restored when the file is reopened.

### 6.4 Power spectrum
The **Power spectrum** panel (**View ▸ Panels**, or right-click ▸ *Spectral ▸ Power
spectrum*) shows the spectral density of the selected
channel over the displayed window, with the power per band (absolute / relative).

### 6.5 Layouts (montages)
**File ▸ Layout** — *Save…* (Ctrl+Shift+L) / *Load…* (Ctrl+L) / *Recent*: reuse the order, visibility, ranges and processing of the channels on another recording
of the same type.

## 7. Scoring

### 7.1 Tracks and states
Scoring is organised in **tracks**, each in its own file in the `Events/` folder:

| Type | Content | Example |
|---|---|---|
| **States** (by epochs) | one state per epoch (30 s…) | hypnogram (AW, QW, SWS, REM), behaviour coded by epochs |
| **Events** | start–end intervals, optionally on a channel, with comment | movement, artefact, dive |
| **Markers** | instants | stimulus, landmark |

A **state track** is what the menus used to call a "hypnogram": the word changed because SnooPy
is also used to score behaviour. The tools specific to sleep (automatic scoring, micro-arousals)
keep the word hypnogram.

Scoring keeps its **clock time**: adding data that start earlier does not move it. For a track to
follow a source that is resynced, it must be **linked** to it (§ 9.1).

Each track has its **state list** (code, name, **key**, colour, description, category).
The **Scoring** panel shows the states of the active track and their percentage:

![Scoring panel: states of the track, keys and percentages](manual/img_en/panel_scoring.png)

*+ state* / *− state* edit the list; the ▾ menu of the track gives access to its settings.
The **padlock** of a track (Channels panel) protects it: neither keys nor mouse modify it
while it is closed (useful for a finished or automatic scoring). The **eye box** shows or
hides the track in the signals.

### 7.2 Active tracks
- **Only one active state track** at a time: the one scored by the keys, whose current epoch
  is framed in orange.
- In addition, **armed event / marker tracks**: their keys create events at the same
  time.
- Choose: **Scoring ▸ Active tracks (keyboard)**, or the boxes at the top of the Channels
  panel.

### 7.3 Scoring a state track
- **Key of a state**: scores the epoch under the cursor, then moves to the next one (the
  cursor is placed in the middle of the epoch). Holding the key scores the following
  epochs continuously.
- **Backspace**: erases the previous epoch and goes back to it (the inverse of a state
  key); holding the key keeps going back.
- **Ctrl + Shift + state key**: the whole displayed window takes this state (one undo step;
  the view does not move).
- Scoring keys take priority over shortcuts without modifier (e.g. "+").
- **Alt + E**: one-epoch window.
- You can score **during playback** (Space): the key scores the current epoch.
- **Ctrl + Z**: undo; **Ctrl + S**: save (see also the automatic save, § 7.10).
- **Several state tracks** shown as bands are stacked (one row each, with its name on the
  left): compare, for example, manual and automatic scoring.

**Scoring ▸ State track editing…**: batch edits of a track, over the *Whole recording* or
the *Displayed view*: **Reassign / merge** states (several states into one), **Fill gaps**
(the stretches of a state, usually unscored, up to a maximum duration take a chosen state),
**Close episodes** (two episodes of a state separated by at most a gap are joined), **Short
bouts** (the episodes of a state of at most a duration take the state of their neighbours).
Result in a **new track** ("… (edited)", default) or in *This track* (Ctrl+Z undoes; refused
if the track is locked).

### 7.4 Events and markers
**With the keyboard** (armed event or marker tracks, § 7.2), as in BORIS:
- **key of an event state**: opens the event at the cursor; the **same key** closes it (the
  event is created). Several states can stay open together if the track allows overlaps;
  otherwise opening a state closes the previous one. **Esc** abandons an open event;
- **key of a marker state**: a marker at the cursor.

**With the mouse**:
- **Shift + drag** on the traces: new event of the current state (a state key changes the
  current state). On a channel, the event is attached to that channel.
- **Shift + click**: marker.
- **Shift + right-click** (or right-click ▸ Delete): delete.
- Overlapping events are each shown in their height slice (one state = one slice).

### 7.5 Event list
**Scoring ▸ Event list…** (Ctrl+E), dockable panel:

![Event list](manual/img_en/panel_eventlist.png)

All events and markers, sortable, filtered by track and by state. **Click**: go to the
event; **double-click** on a cell: edit (state, start, end, duration, channel, comment);
**Del**: delete; Ctrl+Z undoes. Fast even with tens of thousands of events.

### 7.6 Track manager
**Scoring ▸ Event track manager…** (Ctrl+T):

![Track manager](manual/img_en/tracks.png)

*New…*, *Set active*, *Rename…*, *Epoch length…*, *Properties…*, **Shift times…** (correct
a time offset of an imported track), *Duplicate*, *Delete…*.

### 7.7 Event definitions and presets
**Scoring ▸ Event definitions…**: the states of all tracks in a single window, editable
directly (code, name, key, colour, description, category). A modified code is also
changed in the data already scored. Nothing is applied before *OK* / *Apply*.

![Event definitions](manual/img_en/eventdefs.png)

**Track definition ≠ preset.** The states of a track are saved **in its file** (local to
the recording). A **preset** is a state list put in the SnooPy library to create other
tracks on other recordings: it is saved **on purpose** (*Save…* in this window, or the box
"Also save these states as a definition" when importing). Importing a track no
longer fills the library. Presets can be exported (`.psstates`) to take them to another
computer.

### 7.8 Importing scoring
**Scoring ▸ Import**: a scoring from another software is **converted** to a SnooPy track (`.tsv`
in `Events/`); the original file is neither modified nor read again.

- **State track (.exp)…**: `.H` hypnograms of an old `.exp` (SlipAnalysis). Option: also save its
  states as a reusable definition (unticked by default). For a SnooPy `.exp`, use *SnooPy
  tracks* and choose its files in `Events/`.
- **Events (.mat)…**: SlipAnalysis events.
- **YouSleep hypnogram (.json)…**: U-Sleep / YouSleep hypnogram, new track.
- **SleepWorks / NeuroWorks (hypnogram .csv, events .txt)…**: files paired by their prefix;
  several days gathered in one state track and one event track.
- **SnooPy tracks (states, events, markers)…**: exported tracks (§ 7.9) or tracks of another
  recording (`.epochs.tsv`, `.events.tsv`, `.markers.tsv`), placed at the same date and time. A
  state track becomes a new track of this recording (on its grid, hypnodensity included).

**With the `boris` plugin** (to install, § 12; shipped with SnooPy up to 0.9.8):

- **BORIS project (.boris)…**: ethogram → states; "State" behaviours → events, "Point" →
  markers; "time offset" read in the chosen time zone, offset per observation. Observations
  outside the recording are reported.
- **BORIS events (.csv)…**: BORIS "aggregated events" export with absolute times; into a new or
  existing track. **Several files at once** (Ctrl / Shift + click in the file selector) go into
  **the same tracks**: the states are the union of the behaviours of all files, and the *Files*
  column tells in how many files each one appears. A row identical in two files is imported only
  once; an unreadable file is reported and skipped.

### 7.9 Exporting scoring
**Scoring ▸ Export ▸ Export tracks…**: tick the tracks, then choose the **format**:

| Format | Content |
|---|---|
| **SnooPy tracks** (default) | one file per track: states (`.epochs.tsv` and `.density.tsv`), events, markers, with their definitions and absolute times; read back with *Import ▸ SnooPy tracks*, here or in another recording |
| **BORIS CSV** | all tracks in one table, with the columns of the BORIS exports |
| **CSV, one row per epoch** | state tracks: start, duration, time, code and state of each epoch, unscored ones included; the length of the rows can be chosen (majority state) |
| **SlipAnalysis (.H)** | state tracks, for the old MATLAB software: one `.H` per `.bin` of the first group, one value per second |

The suggested folder is `Export`, next to the `.exp`. Nothing is overwritten (for the BORIS CSV,
SnooPy asks before replacing a file).

The **BORIS CSV** has one row per **bout** of the state tracks (consecutive epochs of the same
state grouped; *Epochs* = number of epochs; unscored ones left out, unless the box is ticked), one
`STATE` row per event and one `POINT` row per marker. *Subject* = track name, *Observation id* =
recording name, absolute times in *Start abs* / *Stop abs*. It opens in Excel or R and is read
back with the `boris` plugin.

### 7.10 Saving
**Ctrl + S** (*Scoring ▸ Save scoring*) writes the modified tracks to `Events/`. SnooPy
asks on closing whether unsaved scoring remains.

**Automatic save** (on by default, *File ▸ Options ▸ Scoring*): the scoring is saved a few
seconds after the last change (10 s by default) and, during continuous scoring, at least
every minute. An old `.exp` (v1) is not saved automatically: convert it (§ 4.4).

## 8. Playback and video

![Video panel](manual/img_en/panel_video.png)

- The **Video** panel shows the image of each camera at the cursor time (during scoring:
  in the middle of the epoch). The ⏮ ⏭ buttons go to the previous / next video; "No video
  at this time" shows the next one.
- **▶ / Space**: continuous playback; speed ×1, ×2… in the toolbar. *File ▸ Options ▸
  General ▸ Playback*: the cursor moves (the page turns at the edge) or the page scrolls.
- Decoding never slows scoring down: the video jumps to the last requested time.

**Settings of each camera** — the bar above each image:

| Control | Effect |
|---|---|
| ☑ camera name | show / hide this camera (a hidden camera is not decoded) |
| ☀ | brightness |
| ◐ | contrast |
| − ×1 + | zoom (up to ×8) |
| ↺ | original image (zoom, brightness, contrast) |

On the image: **wheel** = zoom around the mouse, **drag** = move the zoomed image,
**double-click** = whole image; right-click ▸ *Reset image* / *Hide this camera*. These
settings are stored per camera in the `.pysleep` (restored when reopened) and in the
layouts (*File ▸ Layout*).

## 9. Synchronising and linking the sources

A **source** is an acquisition group, a camera or a GPS track. Two windows of the **Tools** menu
work together:

- **Synchronisation…** corrects the time of a shifted source (late video, drifting clock);
- **Links between sources…** tells what must **move with** it: other sources and scoring.

Set the links **before** resyncing. Resyncs and links are written in the `.exp` (the link of a
track, in its file); the original times always stay there and the data files do not change.

### 9.1 Linking sources and scoring
**Tools ▸ Links between sources…** (also by right-click in the navigator, and from a button of
the Synchronisation window). The window can stay open while working.

![Links between sources](manual/img_en/links.png)

Three columns of blocks: **signals**, **videos and GPS**, **scoring**. A line joins two linked
blocks; each linked set has its colour. Scoring linked to nothing is in dashed orange.

- **Link or unlink**: click a block, then another. *Esc* cancels.
- **Several scoring tracks**: click each one, then the source to follow. Or *Choose tracks*: all,
  not linked, states, events, markers, or those already following a source.
- **Link all the scoring**: all the tracks (or only the chosen ones) follow the given source, or
  none. If some already follow another source, SnooPy asks whether to keep their links.

The navigator menu *Link to (resynced together)* does the same for one source.

### 9.2 What a link does

| Link | Effect when a source is resynced |
|---|---|
| **group ↔ group** | same logger, hence **same clock**: both get exactly the same resync. For the IMU, EPHY and AUX groups of one device |
| **camera or GPS ↔ another source** | the **present relative position is kept**: both get the same correction at the same instant, even if they were already shifted from each other |
| **scoring track → source** | the track **follows** its source, drift included |
| no link | the source or the track **does not move** |

- A source can be linked to several others: they form a set. A scoring track follows **only one
  source** at a time.
- **Nothing is linked automatically**, except the channels computed from a video (`videosignals`
  plugin), linked to their camera.
- Link a track to the source **on which it was scored**: behaviours seen on the video follow the
  camera; a hypnogram follows the EEG group.
- An event track follows exactly. A state track is read again on its epoch grid: a change of
  state may thus shift by a fraction of an epoch; a copy is kept in `Events/Before_resync`.

**Example.** The video is 5 s late. The "Behaviour" track was scored on the video, the hypnogram
on the EEG. Link "Behaviour" to the camera and the hypnogram to the EEG group, then resync the
camera: "Behaviour" moves with it, the hypnogram does not move.

### 9.3 Resyncing from markers
A **sync marker** is the same event seen in several sources (a shock visible on the
accelerometer and in the video, for example).

1. **Mark the event in each source**:
   - channel: right-click ▸ *Sync: mark here* (marks its acquisition group);
   - video: right-click in the image ▸ *Sync: mark this frame*;
   - GPS: *GPS* menu ▸ track ▸ *Sync: mark at cursor*;
   - any source: *Mark at cursor* in the window.

   A source already marked in the current marker starts the next one (or the *New marker*
   button). Several distant markers allow a drift to be corrected.
2. **Tools ▸ Synchronisation…**: in the table of markers, double-click a mark to go there.
   Choose the **Reference (does not move)**, then, for each other source:
   - *Resync*: ticked or not; **Mode**: *Whole group* or *File by file*;
   - **Drift**: offset + drift (2 distant markers or more); **Gaps between files**: correct
     them too (clock running on between the files);
   - **Also resync linked sources**.
3. **Check the preview** before applying: the plot shows the correction over the whole source and
   the gap remaining at each marker. Clicking a point, or unticking its marker, excludes it from
   the computation. The text also lists the scoring that follows, and warns if a track is not
   linked.
4. **Resync** applies. **Undo the last resync** (history of 30, kept from one session to the
   next) and **Back to original ▾** (one source or all) repair a mistake.

![Synchronisation](manual/img_en/sync.png)

Linked groups of one logger are fitted **together**, with the markers of each. The markers are
kept in the `.pysleep` and hidden when the window is closed.

**With the mouse**: in the navigator, right-click the row ▸ *Unlock to resync*, then drag the
row; everything that follows it moves on screen too. *Shift the group…* lets you type a value in
seconds.

### 9.4 Correcting the sampling rate
**Tools ▸ Synchronisation… ▸ Sampling rate…**: only if the rate written in the `.exp` is
**wrong** and the true one is known. For a drifting clock, use the markers. The window shows the
effect and the risks (overlapping files) before changing. Two options, unticked by default:

- *Also correct the intervals between files*: if the start times of the files are wrong too;
- *Apply the same correction to the linked groups*: same logger, same ratio.

The scoring linked to the group follows. The data files are not modified, and the correction is
undone in the Synchronisation window.

## 10. Analysing

### 10.1 States quantification
**Analysis ▸ States quantification…** (F6):

![States quantification](manual/img_en/quantif.png)

- **Subjects**: the open recording and other files, with their group and the track to
  quantify.
- **States → categories**: group (e.g. AW + QW → "Wake"); empty = excluded.
- **Time**: lights on (ZT0) / off, bins, limited period.
- **Episodes and latencies**: minimum episode duration, short episodes, latency from…
- Tabs: *Parameters* (one point per subject), *Episode duration*, *Dynamics*, *Circadian*
  (24 h profile + cosinor), *Transitions*, *States*, *Table*.
- **Export**: "tidy" CSV tables (and wide table, JSON settings) for R / Python / SPSS.

![States tab](manual/img_en/quantif_hypnos.png)

### 10.2 State spectra
**Analysis ▸ State spectra…**: mean (or median) power spectrum per state of a state track,
for each chosen channel (raw, preprocessed, differential…).

![State spectra](manual/img_en/statespectra.png)

- **Period**: the whole recording or a range, optionally some hours of the day.
- **Windows**: analysis duration, removal of transitions, **artefact** track and excluded
  types.
- **Spectral parameters**: method (Welch…), f min / f max, sub-window.
- Views: states per channel, channels per state, **band power** (bars); mean / median
  statistic, shaded band **± SEM** or **± standard deviation** around the curve, linear,
  log, dB scale or % of total power. With thousands of windows, the SEM is very small
  (often thinner than the curve): the standard deviation shows the dispersion.
- *Save analysis…* / *Open analysis…*; **Export (Excel)…**; long CSV for R.

### 10.3 Artefact detection
**Tools ▸ Artefact detection…**: 5-s windows rejected on movement (VeDBA of the
accelerometer), EEG amplitude and correlation between EEG channels, with the same
thresholds for the whole recording. No scoring needed. The result is an event track (one
state per rejection reason, on the channel concerned), usable to exclude these windows
from the spectra; option: CSV with the time of each window.

**Initial filter**: *Filter the EEG (zero phase)* applies to the EEG, before the measurements, a
**high-pass**, **low-pass** or **band-pass** filter (cut-off frequencies and order of your
choice; default: high-pass 0.5 Hz, order 10). Unchecked: raw signal, centred in each window.
A cut-off must stay below half the sampling rate of the EEG. Saturation is always looked for
on the raw signal.

**Rejection criteria**: only the **checked** criteria are computed and used (all of them by
default); the settings of an unchecked criterion are greyed out.

| Criterion | What is rejected |
|---|---|
| *Mean VeDBA* | the whole window, if movement exceeds the threshold (automatic or fixed); unchecked, the accelerometer is not read |
| *EEG amplitude \|max\|* | the channel, if its peak exceeds the threshold in µV |
| *EEG RMS: K* | the channel, if its RMS exceeds median + K·MAD of its own windows |
| *Flat channel if RMS <* | the channel, if its RMS is below the threshold in µV |
| *Saturated channel* | the channel, if more than 0.1 % of the samples are at the acquisition limits |
| *High cross-correlation* | the whole window, if the EEG channels are too similar (common artefact) |
| *Poorly correlated channel* | the channel, if it is too different from the others (bad electrode) |
| *Reject window if bad channels ≥* | the whole window, if enough channels are rejected by the channel criteria above |

The two correlation criteria need at least 2 EEG channels; without them, one is enough.
**Missing data** (gaps between files) are always reported. The filter and the criteria used
are written in the header of the track file (`# source` line).

![Artefact detection](manual/img_en/artefacts.png)

### 10.4 Automatic scoring
**Tools ▸ Automatic scoring…**: learns from recordings scored by hand, then scores other
animals **second by second**.

![Automatic scoring](manual/img_en/autoscore.png)

**The window**

- **Training**: the scored recordings (*Add files…*, *Add folder…*, *Add the open
  recording*), the **reference track** of each, the **trained period** and the **trained
  states** (a state absent from the trained period is left out). Periods:
  - *chosen time slots (every day)* (default): *Time slots* table, one row per slot
    *from* / *to*, at the recording's clock, taken on **every day** of the recording;
    **+** adds a slot, **−** removes the selected slot; a slot may cross midnight
    (22:00 to 02:00). Default: 12:00–14:00 and 00:00–02:00. Choose slots that contain every
    state (for example the middle of the light phase and the middle of the dark phase of
    the species). The recording's start time must be known;
  - *the first N scored hours*;
  - *everything scored*.

  **Training days** (e.g. `2` or `1, 3-4`; empty = all): day 1 = the date the recording starts,
  day 2 = the next day… A slot crossing midnight counts for the day it starts.

  The scored hours not used for training measure the agreement. *Save model…*
  (`.psmodel`) / *Use a saved model*: score new animals without retraining. Every trained
  model is also kept automatically: *Last trained model* reloads it, even after closing the
  window or SnooPy.
- **Animals to score**: the files, and the **result**: new tracks in the recording, or a
  new file `<name>_autoscored.exp` (optionally with a copy of the reference track, to
  compare). An old `.exp` (v1) always gives a new file. *Hypnodensity* box.
- **Channels**: EEG (one or more), EMG, accelerometer X / Y / Z and PPG (pulse, optional)
  for each recording; suggested from the names (`eeg…`, `emg…`, `accX…`, `ppg…`). *Apply
  the channels of the selected row to the other files (by name)*. Each EEG channel keeps its
  own measures: a model needs **the same number of EEG channels, in the same order** (EEG1,
  EEG2…), whatever their names. If a training recording has no accelerometer (or no PPG),
  the model does not use it.
- **Rules** (adjustable; everything else is **fixed**, see the table below):
  - *Normalisation*: reference of the normalisation (see *Normalisation*);
  - *Activity smoothing*: only for the "Activity track" normalisation;
  - *Quiet wake (QW)*: how quiet wake is separated from active wake (see *Quiet wake*);
  - *Movement*: where the movement comes from: **Computed: VeDBA > 0.05 g, ≥ 1 s**
    (default, nothing to prepare) or **Recording's track:** followed by the name of the
    event track (made with *Tools ▸ Activity detection*, with your settings);
  - *Temporal smoothing*: strength of the HMM (0 = no smoothing, 0.1 = light, default,
    1 = strong);
  - *EEG notch* (none / 50 / 60 Hz); *Expected pulse* (only if a PPG channel is chosen);
    *Resample all channels*.

  A field with **no effect** for the current choices is **greyed out**, and the reason is
  written under the rules (e.g. *Activity smoothing* without the "Activity track"
  normalisation, *Expected pulse* without a PPG channel, *Movement* with the quiet wake
  "Learnt (without movement)"). A loaded model keeps the rules of its training
  (normalisation, quiet wake, activity smoothing, notch, pulse, resampling); the temporal
  smoothing and the movement source remain adjustable.
- **Report**: out-of-bag accuracy of the forest, then, on the scored hours **not used for
  training**: kappa per file and overall, F1 per state, confusion matrix (hours). The
  comparison is made **on the epochs of the manual scoring** (see *Comparison with the
  manual scoring*).

**What is done, step by step (both scorings)**

Both tools share the **common pipeline** (measures, filters, normalisation, context, HMM);
only the decision differs.

| Step | Automatic (supervised) scoring | Unsupervised scoring (§ 10.7) | Adjustable? |
|---|---|---|---|
| Channels | EEG (1 or more), EMG, accelerometer, PPG | same + others (temperature, position…) | role of each channel |
| Sampling rate | each channel at its original rate | same | *Resample* (unticked) |
| Resolution | **2-s** window centred on each second; **one decision per second** | same | no |
| EEG filter | **0.3 Hz** high-pass (Butterworth order 2, zero-phase) | same | 50 / 60 Hz notch |
| EMG filter | **10 Hz** high-pass (Butterworth order 4, zero-phase) | same | no |
| EEG spectrum | multitaper (3 tapers), **absolute log power**, **1-Hz bands from 0.5 to 45 Hz**, each channel separately | same | no |
| Other measures | see *Measures of each second* | same | no |
| Normalisation | median / interquartile range per recording, **on the reference** | same | *Normalisation* |
| Additions | relative EMG (±2.5 min), local deviation of the "1 s" measures (±30 s) | same | no |
| Context | moving means over **±5 s and ±30 s** of the summary measures | ±5 s and ±30 s of all components | no (unsupervised: box) |
| Modality weights | none: the forest picks its measures | variance of each modality = its weight (posture 0) | unsupervised: yes |
| Reduction | none | PCA per channel, then PCA or UMAP (8 dimensions) | *Reduction* |
| Decision | **random forest** (400 trees) trained on the manual scoring | **Gaussian mixture**; names given by you | number of clusters |
| Temporal smoothing | **HMM**, transitions counted on the reference scoring, strength 0.1 | HMM, transitions counted on the recording, strength 0.1 | strength |
| Quiet wake | 4 states learnt, then AW / QW **per second** by movement | no rule | *Quiet wake (QW)* |
| Result | hypnogram + hypnodensity, per second | same | — |

**Measures of each second** (2-s window centred on the second):

- **EEG, each channel separately**:
  - **spectrum**: log10 of the **absolute** power (multitaper, 3 tapers) averaged per
    **1-Hz band from 0.5 to 45 Hz** (45 values). No relative spectrum (band / total), no 1/f
    removed from the spectrum itself: both were tried on 5 rats, with no gain for
    paradoxical sleep. The normalisation (below) removes amplitude differences between
    animals and electrodes but keeps the **shape** of the spectrum;
  - **1/f slope**: log-log line over 20–40 Hz;
  - **spectral peak without the 1/f**: the log-log line of the spectrum (1–45 Hz) is
    removed; the band furthest above this line gives the **peak frequency** and its
    **prominence**. This finds the theta of paradoxical sleep in rodents, alpha or spindles
    in humans, without naming any band;
  - **SEF90**: frequency below which 90 % of the power lies;
  - **spectral entropy**: flat spectrum (close to 1) or concentrated (close to 0);
  - **Hjorth**: activity (variance), mobility (Hz), complexity; **line length** and
    **zero crossings** per second; **skewness** and **kurtosis**; **permutation entropy**
    (order 3, delay ≈ 1/128 s);
  - over **the second itself**: power and SEF90 (brief episodes).

  No named band (delta, theta…), no band ratio, no coherence between channels (no effect on
  the rats tested).
- **EMG**: **tone** = RMS over the window after the 10 Hz high-pass; log power per
  **octave** from 10 Hz to half the sampling rate (at most 1 kHz); **bursts** (twitches:
  95th percentile / median of the RMS over 250-ms slices); tone over the second itself.
- **Accelerometer**: gravity = 2-s moving mean; **movement** (VeDBA) = norm of the rest:
  mean, variability, 90th percentile, **fraction of time above 0.02 g** (channel unit
  converted: g, mg, m/s²), movement over the second; **posture**: elevation and lateral tilt
  (same formulas and sign as right-click ▸ *Angles / activity (X, Y, Z)*, § 6.2).
- **PPG** (if a channel is chosen): filtered in the expected range, over 8 centred seconds:
  **heart rate** (spectral peak, bpm), **regularity** (share of power around the peak),
  **amplitude**.
- **Other channels** (unsupervised: temperature, position…): mean and variability.

**Normalisation** (*Normalisation* setting, same choices in both tools)

Each measure is centred on its **median** and divided by its **interquartile range**
(÷ 1.349: robust standard-deviation units), then bounded to ±8. **All the measures** (EEG,
EMG, movement, posture, pulse) are normalised on the **same reference seconds**:

- *Inactivity periods (automatic)* — **default**: the movement (VeDBA; without an
  accelerometer, the EMG tone) is smoothed over 10 s (median), then split in two groups by
  a two-Gaussian mixture learnt on the recording (no threshold); the low group, in periods
  of at least 10 s, is the reference;
- *Inactivity periods, per 24 h*: the same seconds, but **each hour** is normalised on the
  inactivity of the **24 h centred on it** (window shifted to stay within the recording).
  For **multi-day** experiments: a drift from one day to the next (electrode, state of the
  animal) is corrected. A recording of 24 h or less gives exactly the same result as the
  default;
- *Activity track*: seconds without movement according to the movement (see *Movement*),
  each movement widened by the *Activity smoothing* (10 s) on each side;
- *Whole recording*.

Less than 10 min of reference (in the recording, or in the 24-h window): whole recording.
The "inactivity" reference makes the normalisation independent of how much active wake each
animal has and keeps the fine difference between low tone and **atonia**: normalising the
EMG on the whole recording, dominated by active wake, lost paradoxical sleep (sensitivity
0.81 instead of 0.90 on 5 rats). Active wake then often exceeds the bound (+8): harmless, it
stays "far above rest".

Then:

1. **Relative EMG**: tone minus its median over ±2.5 min (tone depends on posture; what
   matters is the change, especially the atonia of paradoxical sleep).
2. **Deviation from the local level** of the "second itself" measures: minus their median
   over ±30 s; a brief change stands out even if the baseline drifts.
3. **Context**: each summary measure (all except the 45 1-Hz bands) is joined by its
   **moving means over ±5 s and ±30 s**. For each second the forest thus sees the second
   itself and what surrounds it. This context is **fixed**.

**How the decision is made (automatic scoring)**

1. **Labels**: each second takes the state of the reference track **at the middle of the
   second** (a 5-s epoch gives 5 seconds of the same state). Only the seconds of the trained
   period are used.
2. **Random forest**: 400 trees, at least 2 seconds per leaf, √(number of measures)
   measures drawn at each node; classes are **balanced** in each tree (rare paradoxical
   sleep is not drowned). It gives, for each second, the **probability of each state**.
3. **Temporal smoothing: hidden Markov model (HMM).** The probabilities of going from one
   state to another from one second to the next are **counted on the reference scoring**,
   with a pseudo-count: **no transition is forbidden**. The *Temporal smoothing* setting is
   the weight of these transitions:
   - **0**: no smoothing, each second takes the most probable state (many 1–2 s episodes
     when two states are close);
   - **0.1** (default): light; a change of state needs the new state to be about **2 times**
     more probable (instead of a few hundred times at 1); well-marked brief episodes stay;
   - **1**: strong; brief episodes disappear.

   **Automatic hypnogram** = the **most likely sequence** (Viterbi). **Automatic
   hypnodensity** = the **probability of each state** at each second, given the whole
   sequence (forward-backward), with the same smoothing.
4. **Quiet wake (QW)** (fixed when the model is trained):
   - **Learnt, then AW / QW by movement** (**default**): the four states (AW, QW, SWS, PS)
     are learnt from the reference scoring. Learning quiet wake as a state of its own teaches
     the model what separates it from **paradoxical sleep** (both motionless). Then **each
     second predicted as wake** (AW or QW) becomes **AW if the animal moves during the whole
     second** (VeDBA > 0.05 g during the entire second, see *Movement*), **QW otherwise**: a
     second in which a movement only starts or ends stays QW. **Per second, no epoch.** SWS and PS are never changed; the
     hypnodensity follows (the wake probability goes entirely to AW or to QW);
   - **Learnt (without movement)**: the four states learnt, nothing else;
   - **Wake learnt as one state, then AW / QW by movement**: AW and QW learnt as a single
     "wake" state, then the same rule. The model no longer learns motionless wake on its
     own: some motionless paradoxical sleep is taken for quiet wake (PS 0.84 instead of
     0.90);
   - **One wake state (AW and QW merged, no separation)**: for scorings without quiet wake.
     The QW of the reference scoring counts as AW (QW is no longer a learnt state) and the
     result has a single wake state, never split.

   **Without a quiet wake state** among the learnt states (a single wake state scored, e.g.
   `Wake / NREM / REM`, or names not recognised), wake is not split: both "… by movement"
   settings become "Learnt (without movement)", with a message in the report. Recognised
   names (case ignored): active wake `AW`, `Wake`, `W`, `EA`, `Awake`, `Active wake`; quiet
   wake `QW`, `EC`, `Quiet wake`.
5. **Movement** (for the AW / QW rule and the "Activity track" normalisation):
   - **Computed: VeDBA > 0.05 g, ≥ 1 s** (default): computed on the accelerometer of each
     recording, during the computation, with the default settings of *Tools ▸ Activity
     detection* (§ 6): VeDBA (2-s moving mean removed from each axis) above 0.05 g,
     movements of at least 1 s, two movements less than 0.3 s apart merged. Nothing to
     prepare;
   - **Recording's track**: the named event track (e.g. "Activity") of each recording, made
     with *Tools ▸ Activity detection* and **your** settings. The computation stops if a
     recording does not have it.
6. **No threshold** is set on a signal to decide the sleep states: everything that
   separates them is learnt from the reference scoring; only the AW / QW split follows the
   movement.

**Comparison with the manual scoring**

The automatic scoring is per second; a manual scoring is often in epochs (5 s). To
**compare** (report, `tools/autoscore_rat.py`), the automatic hypnogram is brought to the
**epochs of the manual scoring**: each epoch takes the majority state, wake (AW + QW)
counted as one state; a wake epoch is **AW if it contains at least 1 s of AW**, QW otherwise
(the convention of epoch-based manual scoring). This conversion is **only for the
comparison**: the tracks created stay per second.

Models trained with a previous version (old measures, or shared pipeline with coherence and
the EMG normalised on the whole recording) are no longer accepted: train a new model.

**Performance** (5 rats scored by hand in 5-s epochs; each rat scored by a model trained on
2 h of day + 2 h of night of the 4 **other** rats; default settings; compared on the 5-s
epochs): kappa **0.857** (0.83 to 0.88 depending on the rat).

| State | Sensitivity | Specificity |
|---|---|---|
| AW | 0.95 | 0.98 |
| QW | 0.67 | 0.95 |
| SWS | 0.93 | 0.94 |
| PS | 0.90 | 0.99 |

**Quiet wake** remains the least well recognised (part of the manual QW is scored SWS): it
is also the most uncertain between scorers. Without the movement rule ("Learnt (without
movement)"): kappa 0.838, QW 0.53; with AW on any movement within the second: kappa 0.853,
QW 0.59; SWS and PS identical. Adding scored hours of the animal
to the training improves the result further. For a batch of animals with a detailed report
(confusion matrices in %, kappa, sensitivity, specificity, episodes per state), see the
script `tools/autoscore_rat.py` (it only reads the data folder and writes everything to an
output folder).

**Without opening SnooPy**: `tools/autoscore_batch.py` trains a model (`train`) and scores
dozens of recordings (`score`) from the command line, with the same code and the same
`.psmodel` files as the window (a model goes from one to the other). Feature cache,
parallel computation, result as new tracks or new `.exp` files, per-second `.csv`. Examples:

```powershell
# train on every scored animal of a folder, slots 12:00-14:00 and 00:00-02:00 every day
python tools\autoscore_batch.py train D:\Models\cohort1.psmodel D:\Data\Cohort1 --cache D:\Cache\autoscore
# other time slots (as many as needed, separated by commas)
python tools\autoscore_batch.py train D:\Models\cohort1.psmodel D:\Data\Cohort1 `
    --times "10:00-11:30, 16:00-17:30, 02:00-03:30" --cache D:\Cache\autoscore
# score new animals with that model
python tools\autoscore_batch.py score D:\Models\cohort1.psmodel D:\Data\Cohort1\rat8 D:\Data\Cohort1\rat9
```

Full guide: `docs/AUTOSCORE.md`. To measure the agreement with the manual scoring: *Analysis ▸
Compare scorings…* (§ 10.8) or `tools/scoring_report.py`. Example, 6 ISIKOU rats of 24 h,
each scored by a model trained on the other 5 (2026-12-08): kappa **0.862** on the 5 s
epochs with the convention above (0.809 with the plain majority vote).

**Result**: two per-second tracks, **Automatic hypnogram** and **Automatic hypnodensity**
(stacked areas in the state colours: ambiguous passages and gradual transitions). Show one,
the other or both (eye box of the Channels panel; navigator boxes). *Options ▸ Scoring ▸
Show hypnodensity*: untick to see the hypnodensity track in plain colours.

### 10.5 Detecting activity and micro-arousals

#### Activity (movements)
**Tools ▸ Activity detection…**: each movement becomes a *Movement* event of a new track
("Activity" by default), in wake as in sleep, without scoring.

![Activity detection](manual/img_en/activity.png)

- **Movement measure**: VeDBA of the accelerometer (§ 6.2), EMG (10 Hz high-pass, RMS), or both;
  0.1 s step. Choose the X, Y, Z and EMG channels.
- **Threshold**: *Fixed threshold* (default: VeDBA 0.05 g) or *Learnt threshold (noise floor +
  sensitivity)*. Several values create one track each.
- **Durations**: movements less than 0.3 s apart are merged; minimum duration 1 s. Lower it to
  keep very brief movements (micro-movements, twitches).
- *Measure and show the distribution* shows the measure, the threshold and the share of time
  moving, before *Create the tracks*.

#### Micro-arousals
**Tools ▸ Micro-arousal detection…**: looks in sleep for **micro-arousals** (brief cortical
arousals, with or without movement), as **events**, continuously. The hypnogram keeps the main
states. Micro-movements are no longer searched here: use the activity detection.

![Micro-arousal detection](manual/img_en/microarousal.png)

**The window**

- **Recordings**: the files and the hypnogram of each (manual or automatic); name of the
  event track created (*Micro-arousals*).
- **Channels**: as for automatic scoring (EMG and accelerometer are optional).
- **Settings**:
  - *Search micro-arousals during* (e.g. SWS, PS); *Wake (cortical signature)* (e.g. AW,
    QW) and *Active wake (motor signature)* (e.g. AW): the states used as examples of
    wake;
  - *Also require an EMG or movement increase during*: see below (paradoxical sleep);
  - **durations** (choices of definition, not thresholds on a signal): minimum (1 s), maximum
    (15 s: beyond, it is a wake episode), merging of two events closer than 0.5 s, **minimum
    stable sleep before** (0 s; 10 s = human AASM criterion).
- **Report**: per sleep state, hours, number of micro-arousals per hour, fraction with
  movement, median duration.

**How it works**

1. **Continuous measures, every 0.25 s** (signals resampled to 128 Hz), on a centred 1-s Hann
   window:
   - **EEG** (mean of the chosen channels, log power): delta 1–4 Hz, theta 6–9 Hz, sigma
     10–15 Hz (spindles), beta 16–30 Hz, gamma 30–45 Hz, total power, detailed spectrum in
     2-Hz bands from 1 to 45 Hz, 1/f slope (20–45 Hz);
   - **EMG**: amplitude (RMS above 10 Hz) over the 0.25 s;
   - **movement**: norm of the accelerometer filtered above 1 Hz (without gravity, thus
     without posture) over the 0.25 s.

   Each measure is used in three ways: **normalised** over the recording (median /
   interquartile range), **smoothed over 1 s**, and **relative to the surrounding sleep**
   (minus the median of the sleep seconds within ±30 s).
2. **Learning on the recording itself**, from its hypnogram: only **safe** instants are used as
   examples, in the core of episodes of at least 20 s and more than 3 s from a transition. Each
   animal thus has its own reference: no common threshold.
3. **Cortical signature**: **one random forest per sleep state** learns *wake versus this state*
   with the **EEG measures only** (150 trees, at most 60,000 instants per class, balanced
   classes). Every 0.25 s it gives the probability that the EEG is that of wake.
4. **Motor signature**: another forest learns *active wake versus sleep* with the **EMG and
   movement only**. It is used for the *with movement* comment and for the movement requirement
   below.
5. **Where to search**: in sleep (ticked states), and in **short wake episodes** (at most the
   maximum duration) surrounded by sleep. Each candidate is attached to the sleep state before
   it.
6. **Micro-arousal**: a stretch where the cortical wake probability (smoothed over 0.5 s)
   exceeds 0.5. Close stretches are merged; the duration is kept between the minimum and the
   maximum; **rejected** if it touches (within 1 s) a wake episode or the edge of the recording;
   with a *minimum stable sleep before*, rejected if sleep was not continuous during that time.
   Comment `p=`: the highest probability of the event.

**The case of paradoxical sleep.** The EEG of PS (regular theta, little delta) resembles that of
wake: the classifier makes more mistakes than in SWS and finds more micro-arousals. To accept in
PS only arousals accompanied by an increase of muscle tone, tick PS in **Also require an EMG or
movement increase during** (criterion inspired by the human AASM rule for REM; there is no
equivalent rodent standard).

**Limits.** Manual scoring in 5-s epochs contains no arousal shorter than 5 s: the
detection finds 86 to 95 % of the brief arousals scored by hand in sleep, but the number of
false detections cannot be measured without micro-arousals annotated to the second. Check
on screen; for a validation, mark a few dozen micro-arousals by hand and compare the two
event tracks.

**Result**: an event track *Micro-arousals*, with a single type: **Micro-arousal**.

### 10.6 IMU calibration
**Tools ▸ IMU calibration…**: calibration of the accelerometer, magnetometer and
gyroscope (taken from the AccMagnCalibration tool of SlipAnalysis). The window stays open next to
the main window, which can still be used.

![IMU calibration](manual/img_en/imucalib.png)

1. **Data**: the **open recording** (collected data, no calibration phase; period chosen
   *from* … *to*, in minutes) or a **calibration file** (`.exp` where the device was turned
   in every direction).
2. **Channels**: the three X, Y, Z channels of each sensor, guessed from their names
   (*AccX Onboard*, *MagnY*…), and the **method** of each sensor:
   - **Static**: an offset and a gain per axis (as with the min and max of each axis);
     accelerometer: still moments only;
   - **Dynamic**: refined ellipsoid (Merayo); also corrects the axis alignment; whole
     signal; the device must have been turned in almost every direction;
   - gyroscope: *Automatic* (offset + gains + axes from the rotations between still
     positions of a calibration file, ≥ 12 positions; otherwise offset only) or *Offset
     only*.

   For the magnetometer, the local field strength (otherwise norm 1).
3. **Compute**: the table gives, per sensor, the method, offset, gains, **coverage** (share
   of directions seen), deviation from the sphere and number of points; the plots (2D: norm
   and projections; 3D: rotate with the mouse) show raw (grey) and calibrated (colour)
   measurements, and the target sphere (green). A sensor whose measurements do not form a
   sphere (too few orientations, or disturbed sensor: magnetic ground or object for the
   magnetometer) is reported by name; the **other sensors are calibrated anyway**.
   Magnetometer disturbed part of the time: calibrate it on a clean period (*from* … *to*).
4. **Reference position** (logger orientation, optional): the **time** (*Cursor* button,
   or *Follow the cursor* box) when the logger is in the wanted position, and the **mode**:
   *Level (heading kept)* — gravity at the reference becomes the Z axis — or *All to zero
   (heading included)* — in addition, the heading of X becomes 0 (calibrated magnetometer
   needed). **Set reference position** computes the correction (shown as roll / pitch /
   yaw); it is removed if the calibration is recomputed. This is the **only** place where it is
   set: the 3D orientation (§ 10.9) uses it.

**Plot these data with the calibration** passes the data chosen in 1 and 2 through the current
calibration **without recomputing it**: raw in grey, calibrated in colour, with the deviation from
the sphere. Useful to check a calibration loaded on another recording. In 3D, the thin axes and
the white arrow show the reference frame and the vertical (or magnetic north); *In the reference
frame* turns the points into it.

**Save calibration…** / **Load calibration…**: `.pscalib` file, reusable on other
recordings; the reference position is saved in it too: every recording made with the same
logger gets the same correction without setting it again. **Apply to open recording**
creates calibrated channels "… cal" (derived channels: the data files are not modified),
expressed in the reference frame if there is one. When the window is reopened, the
calibration already applied (and its reference) is reloaded and the data are plotted with it.

### 10.7 Unsupervised scoring (plugin to install)
**External plugin.** This tool is a prototype: since 0.10.0 it is no longer shipped with SnooPy.
Install the `unsupervised` plugin (§ 12) to get its entry in *Tools*.

**Tools ▸ Unsupervised scoring…**: discovers the states **without manual scoring or
thresholds**, from all useful channels (several EEG, EMG, accelerometer, pulse,
temperature, position…). Works for rodents as well as humans or other species: no named
frequency band (delta, theta…), no ratio and no species-specific duration is imposed; same
measures and same fixed values for all species (pipeline shared with automatic scoring:
table *What is done, step by step*, § 10.4). Approach inspired by Nyx (BoccaraLab),
rewritten and extended to multimodal measures.

**The window**

- **Channels**: the **role** of each channel: EEG, EMG, Acc X / Y / Z, PPG
  (pulse), Other (temperature, position, speed…), or "—" (ignored). The role is guessed from
  the name and remembered. To give the same role to several channels (16 EEG): select them
  (Shift / Ctrl + click), then pick the role on one of them.
- **Settings** (adjustable; everything else is fixed, shared pipeline § 10.4):
  - *Preset* (Rodent, Human): suggested state names and starting pulse range (each preset
    keeps its own);
  - *Normalisation*: same choices as automatic scoring (§ 10.4): inactivity periods
    (default), inactivity periods per 24 h, activity track, whole recording;
  - *Reduction*: **PCA** or **UMAP** (if `umap-learn` is installed);
  - *Clusters*: **fixed** number, or **automatic** (BIC criterion, from 2 to the chosen
    maximum, 8 by default);
  - *HMM smoothing* (0.1 by default, as in automatic scoring; 0 = none);
  - *Temporal context* (moving means over ±5 s and ±30 s): ticked by default;
  - **Modality weights**: EEG, EMG, Movement, Posture, Pulse, Other; **1** by default,
    except **Posture 0** (see *Balance of modalities*); 0 = modality ignored;
  - *EEG notch* (none / 50 / 60 Hz), *Expected pulse* (PPG channel), *Resample all
    channels* (unticked);
  - *Activity track* and *Activity smoothing*: for the "Activity track" normalisation and
    for *Remove sustained activity from the clustering* (see below).
- **Step-by-step computation**: **1 · Measures** (the longest), **2 · Reduction**,
  **3 · Clustering**, or **Compute all**. Each step keeps its settings and is only redone
  if they change: switching from PCA to UMAP or changing a weight does not recompute the
  measures; changing the number of clusters only redoes step 3 (less than a second). A line
  shows the state of each step (✓, *to redo*, —).
- **Cloud** (right): each point is a time step, placed on the first two dimensions of the
  reduction; a click goes to that time in the signals. **Colours** menu: *Clusters*,
  *Hypnogram: \<track\>* (state colour of an existing hypnogram, grey = not scored) or
  *Variable: \<measure\>* (gradient from the 5th to the 95th percentile). After step 2, the
  cloud is shown **before clustering**: colouring by a hypnogram shows at once whether the
  reduction separates the states.
- **Plot next to the cloud**: the mean **EEG spectrum**, or the **distribution of a
  measure** (tone, pulse, movement, posture, EEG power and SEF90…) as a **violin**
  (density), **all points** (small, transparent, at most 1500 per group) and **box**
  (quartiles, whiskers 5th–95th percentile, thick line = median). Groups: *Clusters*,
  *States (grouped)* or the states of an existing hypnogram. Tone, movement and rotation
  are on a log scale.
- **Cluster table**: colour, number, % of time, mean episode, majority state of the
  hypnogram chosen in *Colours* (e.g. "SWS 59 %, PS 41 %": a mixed cluster), and the
  **state** to give. A name is suggested; giving the **same name** to several clusters
  groups them into one state.
- **Create track**: two **new** tracks, *Unsupervised hypnogram* and its hypnodensity;
  state colours and keys are taken from an existing track with the same states. Nothing is
  overwritten.
- **Save… / Load…**: the result (cloud, clusters, names, settings including the weights,
  reduction) in a file `<recording>_unsupervised.npz` (format: `docs/FORMAT.md`). A file
  saved before the weights existed reloads with all weights at 1 (its setting at the time).
  After loading, the clustering can be redone without recomputing; the measures are not
  saved (too large). Closing and reopening the window on the same recording also keeps its
  result.

**How it works, step by step**

1. **Measures and normalisation**: shared pipeline (§ 10.4): 2-s window per second,
   filters, absolute log EEG spectrum in 1-Hz bands, other measures, normalisation on the
   chosen reference, relative EMG, local deviation. Each channel keeps its measures (channel
   names are used as measure names). Seconds of sustained activity (option) are excluded
   from the reference.
2. **Balance of modalities**: the normalised measures of each channel (block) are
   summarised by a PCA (90 % of the variance, at most 12 components). Each **modality**
   (EEG, EMG, movement, posture, pulse, other) gets a **total variance equal to its
   weight**, whatever its number of channels: 16 EEG do not drown the EMG; within a
   modality, each channel weighs the same. **Posture 0 by default**: on 5 rats, with posture
   at the same weight as the EEG, sleep was cut into **islands, one per sleeping position**,
   and **no cluster was paradoxical sleep** (sensitivity 0); without posture, SWS forms a
   single block and paradoxical sleep a separate island (see *Results on 5 rats*).
3. **Continuity** (fixed): each component is weighted by its autocorrelation at 5 s: a
   measure that varies only randomly from one second to the next (noise) weighs little, a
   measure that follows the states weighs fully. No threshold.
4. **Temporal context** (box): the components of each step are joined by their moving
   means over ±5 s and ±30 s. Cleaner cloud, slow states better separated; in return, brief
   events (micro-arousals) are diluted. Not to be confused with the HMM smoothing (step 7),
   which acts after clustering.
5. **Reduction** to 8 dimensions (for clustering; the cloud shows 2 dimensions):
   - **PCA**: linear projection; the cloud shows the first 2 components. Fast,
     reproducible, interpretable;
   - **UMAP**: non-linear projection (8 dimensions for clustering, 2 learnt separately for
     the cloud), learnt on at most 30,000 steps then applied to all (30 neighbours, minimum
     distance 0, fixed). Separates the states better (see *Results*), but slower and its
     axes cannot be read directly: colouring the cloud by a variable shows what each region
     carries.
6. **Clustering**: **Gaussian mixture** (full covariances, 3 initialisations) learnt on
   at most 30,000 steps. Number of clusters fixed, or chosen by **BIC** (the smallest BIC
   between 2 and the maximum). BIC often proposes **the maximum**: wake and SWS are split
   into several clusters. This is intended: they are grouped back by their name.
7. **Hypnodensity**: for each step, probability of each cluster ∝ exp(−d²/2), *d* =
   **Mahalanobis distance** to the cluster centre, normalised. **HMM smoothing**: same
   algorithm as automatic scoring, but the transitions are **counted on the recording
   itself** (most probable state of each step; none is forbidden); 0 = no smoothing.
8. **Suggested names**: clusters are numbered from the most "awake" to the least awake
   (tone and movement). Names are suggested by **ranking** the clusters (never by a
   threshold) on tone, movement, EEG power and SEF90: the most active = wake; lowest tone
   and fast, low-amplitude EEG = PS / R; the largest and slowest EEG = SWS / N3; etc. An
   extra cluster gets the name of the closest named cluster. **This is a suggestion**:
   check with the cloud, the distributions and, if possible, a manual hypnogram.
9. **Sustained activity** (option): from the activity track, each movement is widened
   (*Activity smoothing*), then periods of at least *Active period of at least* become a
   state of their own (AW by default), **removed from the clustering**: the clusters only
   describe the quiet periods. Durations only, no threshold on a signal.
10. **No AW / QW rule**: unlike automatic scoring, nothing separates quiet wake from
    active wake according to movement; the clusters do it, or not.

**Results on 5 rats** (scored by hand; each cluster named after its majority manual state,
the best possible naming; no HMM smoothing):

| Setting | kappa | Paradoxical sleep (sensitivity) |
|---|---|---|
| PCA, posture weight 1 | 0.54 – 0.74 | 0 (no PS cluster) |
| UMAP, posture weight 1 | 0.59 – 0.74 | 0 (no PS cluster) |
| PCA, posture 0 | 0.61 – 0.84 | 0.48 – 0.78 |
| **UMAP, posture 0** | **0.72 – 0.85** | **0.73 – 0.92** |

**Quiet wake** is poorly separated whatever the setting (often mixed with wake or SWS). For
these rats, **UMAP with posture at 0** is the best choice.

**Tips**

- Colour the cloud by a manual hypnogram if there is one: you see at once whether the
  reduction separates the states, even before clustering.
- Try **UMAP** (step 2 only); keep **posture at 0** unless body position is itself the
  subject of the study.
- A cluster whose majority state is shared ("SWS 50 %, PS 50 %"): increase the number of
  clusters; two clusters of the same state: give them the same name.
- Very short episodes wanted: untick *Context* and keep a weak HMM smoothing.
- Changing the normalisation, the reduction, the weights or the context only redoes step 2;
  the notch, the pulse or resampling redo step 1.
- With high-frequency channels (EMG, ephys at 1–20 kHz), step 1 is long but done only
  once; *Resample* speeds it up at the cost of the high frequencies.


### 10.8 Compare scorings
**Analysis ▸ Compare scorings…**: agreement of one or more scorings (automatic, another
scorer…) with a **reference** (usually the manual scoring).

- **Reference**, **Count**: *Per second* (every second scored on both sides) or *Per
  reference epoch (majority vote)*; **Scorings to compare** (boxes).
- **Other recordings pooled**: *Add .exp files…*; their tracks with the same names are
  counted with those of the open recording (pooled results, then per recording). These
  files are only read.
- **Compute**: confusion matrices, sensitivity, specificity, PPV, F1 per state, kappa.
  **Save the report…**: report per second and per epoch; choose the **type** in the save
  dialog: *PDF* (default), *Markdown* (`.md`), *CSV table* (`.csv`), or *PDF + Markdown + CSV*
  (all three, same name). SnooPy remembers the last type chosen. No track is modified.

Same computation from the command line: `tools/scoring_report.py`.

### 10.9 3D orientation (IMU)
**Tools ▸ 3D orientation (IMU)…**: position of the logger in space at the cursor time
(**3D orientation** panel), and angle channels computed with the other channels.

![3D orientation: settings](manual/img_en/imu3d.png)

1. **Sensors and axes**: the X, Y, Z channels of the accelerometer (required), the
   **magnetometer** (heading) and the **gyroscope** (fusion), with a sign per axis (reversed
   or rewired axis). Calibrated channels "… cal" (§ 10.6) are proposed first. Logger frame:
   X forward, Z up (+ 1 g when flat).
   With the gyroscope, the orientation is **fused** (Mahony filter; *Filter*: fast /
   balanced / smooth): correct even during fast movements. It is computed **once** over the
   whole recording, in the background (progress in the panel), and cached on the PC.
2. **Angle channels**, per family (tick freely):

   | Family | Channels |
   |---|---|
   | Euler angles (Z-Y-X) | Roll, Pitch, heading |
   | Tilt | *Tilt from vertical* (deviation from the vertical, 0–180°, without the problem of Euler angles near ±90°), *Tilt direction* (where the logger leans: 0° = +X down, 90° = +Y down) |
   | Axis elevation | angle of X, Y and Z with the horizontal (+ = up) |
   | Quaternion / rotation | quaternion w, x, y, z (body → world East, North, Up; unitless, for export), *Rotation from reference* (if the IMU calibration has an *All to zero* reference) |

   **Signs**: *Biologging* (pitch + = nose up, roll + = right side down; default) or
   *SnooPy* (pitch + = X down, as right-click ▸ *Angles / activity (X, Y, Z)*); only pitch changes, and its
   name says so: "Pitch (nose up +)" or "Pitch (nose down +)".
   The **heading** name says what can be computed: with the magnetometer, *Magnetic
   heading* (from magnetic north); with the gyroscope only, *Relative yaw (gyroscope,
   drifts)* (no north, drifts slowly); with the accelerometer only, no heading or quaternion
   (greyed boxes, the reason is shown on hover).

**Reference position** (mounting of the logger on the animal): it is set **only once**, in the IMU
calibration (§ 10.6, box 4), and the "… cal" channels take it into account. There is none in this
window any more.

The **panel** shows the logger, its X (red), Y (green), Z (blue) axes, north (N) and east (E) on
the ground, and the angles at the cursor. Right-click ▸ **3D model**:

- *Displayed model*: the box, a **built-in** model (*Rat skull*, *Human head*, already oriented),
  or *Import a model (STL, OBJ)…*, aligned on its axes on import (the longest forward, the
  shortest up);
- *Model orientation*: *Orient…*, quarter turns, *Align on its axes*; only the drawing turns, not
  the measured angles;
- *Appearance*: *Colour…*.

The model file is never modified; the settings are kept in the `.pysleep`.

## 11. Generating a video
**Tools ▸ Generate video…** (equivalent of SlipAnalysis VideoGeneration):

- **Source**: the bouts of the states of a track or of the types of an event track
  (minimum duration), or a whole range start → end.
- **Image content**: cameras, channels (with the display ranges and filters) and the
  duration of their window, clock, state band, markers (vertical lines), overlaid
  events.
- **Output**: landscape / portrait / custom, one file per bout or a single file
  (*AllBouts*), sound of the first camera, folder, prefix, format, frames per second.

Generation runs in the background, with progress and cancellation.

![Generate video](manual/img_en/videogen.png)

## 12. Options and plugins
**File ▸ Options…**: *General* (language, theme, playback mode, sampling rate and range in
the channel list), *Display* (including the maximum width of the names on the left of the
traces), *Scoring* (display of the tracks, band height, **show the hypnodensity**,
**automatic save** and its delay), *Navigator*.

![Options](manual/img_en/options.png)

Settings (filter and state presets, colours, units) are specific to each computer; to take
them along, export / import the presets (`.psfilters`, `.psstates`) or a layout
(`.pslayout`).

### The Tools menu
The tools are sorted by type:

| Part | Tools |
|---|---|
| Sleep scoring | Automatic scoring (§ 10.4) |
| Event detection | artefacts (§ 10.3), activity and micro-arousals (§ 10.5) |
| Motion sensors (IMU) | IMU calibration (§ 10.6), 3D orientation (§ 10.9) |
| Video and synchronisation | Synchronisation and Links between sources (§ 9), Generate video (§ 11) |
| Plugins | the tools of the plugins you added, and *Manage plugins…* |

![Tools menu](manual/img_en/menu_outils.png)

### Plugins
Almost all imports, tools and analyses are **plugins**: modules that add their entries to the
menus, or a panel. Most of them are shipped with SnooPy.

**Tools ▸ Manage plugins…** lists them with their type, version, source (*built-in*, *user*,
*package*) and status; the list can be filtered by type or by a word. Unticking a plugin disables
it at the **next start**. A plugin in error is reported there without preventing SnooPy from
starting.

![Plugins](manual/img_en/plugins.png)

**Plugins to install.** These are published separately
(https://github.com/palibourel0/snoopy.plugin):

| Plugin | What it adds |
|---|---|
| `boris` | Scoring ▸ Import ▸ BORIS project and events (§ 7.8). **Shipped with SnooPy up to 0.9.8** |
| `unsupervised` | Tools ▸ Unsupervised scoring (§ 10.7, prototype). **Shipped with SnooPy up to 0.9.8** |
| `videosignals` | Tools ▸ Movement in the video: movement measured in zones drawn on the image of a camera, added as new channels linked to this camera |
| `tdr` | File ▸ Import signals ▸ Add TDR data (depth, temperature) |

The **3D orientation** went the other way: it has been shipped with SnooPy since 0.9.7; uninstall
an old copy installed by hand.

**Installing**: on the GitHub page, *Code ▸ Download ZIP*, then *Tools ▸ Manage plugins… ▸ Install
a plugin (.zip)…*; choose the plugin wanted, or all of them, and restart. The archive of a single
plugin works too. To update a plugin, install its new archive: the old version is kept in
`plugins_backup`. **Uninstall** (installed plugins only) also moves the plugin there. The user's
plugins are in `%APPDATA%\SnooPy\plugins`.

Writing a plugin: guide `docs/PLUGINS.md` and template `docs/plugin_template/`.

## 13. Common problems

| Problem | Solution |
|---|---|
| A state track is empty in places | part not scored yet (or empty track) |
| A video does not appear at the right time | § 9 Synchronisation; check the time zone (*Recording info*) |
| BORIS events fall outside the recording | time zone of the "time offset" or *Offset* when importing; afterwards: *Track manager ▸ Shift times…* |
| Imported states appear in every session | only check "Also save as definition" for a list to reuse; delete a preset in *Event definitions* |
| `Build_SnooPy.bat` fails (PermissionError) | close `SnooPy.exe` (and the explorer opened in `dist`) then run again |
| Slow opening the first time | creation of the index cache (`%LOCALAPPDATA%\PySleep\cache`), once per computer |
| ± SEM invisible in the state spectra | normal with thousands of windows (SEM thinner than the curve); choose ± standard deviation |
| Automatic scoring: too much quiet wake (QW) confused | check on screen (hypnodensity); add scored hours of the animal to the training |
| Many micro-arousals in paradoxical sleep | check PS in *Also require an EMG or movement increase during* |
| Automatic scoring / micro-arousals unavailable | the environment must contain scikit-learn (`conda env update -f environment.yml`) |
| IMU calibration: "Fit impossible: the values do not form a sphere" | too few orientations, or disturbed sensor (magnetometer near magnetic ground or object): choose a clean period (*from* … *to*), or a calibration file; the other sensors are calibrated anyway |
| An installed plugin and a built-in plugin have the same identifier (error "identifier already used by another plugin") | *Tools ▸ Manage plugins…* ▸ *Uninstall* the installed copy (e.g. the old *3D orientation (IMU)*, built in since 0.9.7) |
| The BORIS imports or the unsupervised scoring have disappeared | they are now plugins to install (§ 12) |
| After a resync, events no longer match the video or the signal | the track was not linked to that source: undo the resync, link it (§ 9.1), resync |
| A GPS track has disappeared from an old recording | import its CSV again (§ 4.7) |
| GPS track or CSV: "no overlap" | time zone of the file's times, or date (§ 4.3, § 4.7) |
| Another computer does not show a recent scoring | its SnooPy is older than 0.10.0: update it (§ 2) |
| A menu entry (import, tool, analysis) has disappeared | plugin disabled or in error: *Tools ▸ Manage plugins…*, tick it again (next start) or read its error |

## 14. Keyboard shortcuts (summary)

*Help ▸ Keyboard shortcuts* (F1) also shows this list.

| Keys | Action |
|---|---|
| Ctrl+O / Ctrl+I | open / import Phynitty |
| Ctrl+W · Ctrl+Q | close the recording · quit |
| Ctrl+Shift+I · Ctrl+, | recording info · options |
| Ctrl+L / Ctrl+Shift+L | load / save a layout |
| ← → · Ctrl+← → · Shift+← → | epoch · window · small step |
| + − · ↑ ↓ | window length · amplitude |
| PgUp PgDn · Home End | file · start / end |
| Alt+A · Alt+C · Alt+T · Alt+E | auto range · clip · next time mode · window = 1 epoch |
| Ctrl+G | go to a time |
| Space | play / pause |
| state key | score the epoch then advance · open / close an event · marker |
| Backspace | erase the previous epoch and go back to it |
| Ctrl+Shift+state key | score the whole displayed window |
| Esc | abandon an event opened with the keyboard |
| Shift+drag · Shift+click · Shift+right-click | event · marker · delete |
| wheel · Alt+wheel · Ctrl+wheel · Shift+wheel | epoch · window · time zoom · amplitude |
| navigator: wheel · Ctrl+wheel | scroll · zoom |
| Ctrl+Z · Ctrl+S | undo · save the scoring |
| Ctrl+E · Ctrl+T · F6 | event list · tracks · quantification |
| Ctrl+A · Esc · F2 | select all · deselect · rename |

## 15. What changed in 0.10.0

- **State tracks as text** (`.epochs.tsv`, `.density.tsv`) instead of the binary `.H`;
  "hypnogram" becomes "state track" in the menus (§ 2, § 7). Update all computers together.
- **Links between sources**: a window of its own in *Tools*. Scoring follows only the source it is
  linked to; cameras and GPS tracks can be linked (§ 9).
- **Synchronisation**: the sampling rate is corrected here, and the first group accepts a drift
  (§ 9).
- **CSV import**: new `.exp` from a CSV, time without date, time format, value of the empty cells
  (§ 4.3).
- **GPS**: CSV converted to `.gps.tsv` in `GPS/`; old tracks must be imported again (§ 4.7).
- **Recommended folders**: converted signals go into `Signals/` (§ 2).
- **Plugins**: `boris` and `unsupervised` must be installed; *Tools* menu sorted by type (§ 12).
- **3D orientation**: built-in rat skull and human head (§ 10.9). **Artefacts**: criteria to tick,
  choice of the initial filter (§ 10.3).

---

## Updating this manual

`docs/MANUAL.md` (French, reference) and `docs/MANUAL_en.md` (English) are the sources;
`docs/MANUAL.pdf` and `docs/MANUAL_en.pdf` are generated from them.

1. Update both files together with the code (same commit).
2. If the interface changed, take the screenshots again:
   `python tools/manual_shots.py --demo` (French, `docs/manual/img`) and
   `python tools/manual_shots.py --demo --lang en` (English, `docs/manual/img_en`). The
   recording is simulated (`tools/manual_demo.py`); a real `.exp` in place of `--demo` works
   too, and nothing is written to its data.
3. Regenerate the PDFs: `python tools/build_manual.py` (both languages).
