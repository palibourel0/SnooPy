# Writing a SnooPy plugin

SnooPy is a **viewing platform**: a core (open a recording, show signals, videos, GPS and
scoring tracks, navigate, score by hand) and **plugins** that add formats, processing,
analyses and tools.

This guide is for anyone who wants to write their own plugin. Python and numpy are enough;
Qt (PySide6) is only needed for windows.

- Public API: `snoopy/plugin.py` (**the only SnooPy module a plugin imports**)
- Template plugin, to copy: `docs/plugin_template/`
- Real examples: `snoopy/plugins/` — `yousleep` (simple import), `sleepworks` (hypnograms + events),
  `phynitty` (creating an `.exp`), `gps` (own menu + map panel), `artefacts` (tool that creates
  an event track), `quantif` and `statespectrum` (analyses), `microarousal` (tool that depends on
  another plugin: `requires`), `imu3d` (panel + multi-input channels + background computation)
- Current API version: **1**

---

## 1. Quick start

1. Copy the `docs/plugin_template` folder into the user's plugin folder:
   `%APPDATA%\SnooPy\plugins\` (on Windows; **Tools ▸ Manage plugins… ▸ Open the plugin folder**
   opens it and creates it if needed).
2. Rename it, e.g. `my_plugin`, then in `__init__.py` change `id`, `name`, `author`,
   `description`.
3. Restart SnooPy. The plugin appears in **Tools ▸ Manage plugins…**, with its state (enabled /
   disabled / error) and, on error, the full message. Its *Type* column (import, export, channel
   processing, analysis, tool, menu, panel, reader) is deduced from what `activate` registers
   (`snoopy.plugin.KINDS`): nothing to declare.

During development, rather than copying the folder after each change, point SnooPy to the
working folder with the `SNOOPY_PLUGIN_PATH` environment variable (several folders separated
by `;`), then restart SnooPy:

```powershell
$env:SNOOPY_PLUGIN_PATH = "D:\dev\my_plugins"; python -m snoopy
```

The standalone version (`SnooPy.exe`) also loads the plugins of the user folder. They can use
the bundled libraries: **numpy, scipy, scikit-learn, umap-learn, numba, PySide6, pyqtgraph,
PyOpenGL, h5py**. Another library requires running SnooPy from Python (environment `pysleep`)
where it is installed.

---

## 2. Structure of a plugin

A plugin is **a `.py` file** (small plugin) or **a folder with `__init__.py`** (recommended).
Suggested layout:

```
my_plugin/
    __init__.py      the Plugin class: metadata + activate() (declarations only)
    compute.py       the computations, WITHOUT GUI (numpy/scipy): testable on their own
    dialog.py        the windows (PySide6), imported only when needed
    tests/           pytest tests of the computations (optional, recommended)
    README.md        what the plugin does, its settings, its references
```

Separate computation and GUI: the computation is tested without opening SnooPy and can be used
in a script (processing a whole folder). In a folder, relative imports work
(`from .compute import detect`).

### The Plugin class

```python
from snoopy.plugin import Menu, Plugin

class SpindlePlugin(Plugin):
    id = "spindles"                  # unique, lowercase, no space; never change it afterwards
    name = "Spindle detection"       # displayed name
    version = "1.0"
    author = "Name, lab"
    description = "Detects sleep spindles on an EEG channel."
    api = 1                          # API version it is written for
    requires = ()                    # ids of required plugins, e.g. ("autoscore",)
    translations = {"fr": {"Spindle detection…": "Détection des fuseaux…"}}

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Spindle detection…", self.run, needs="recording")

    def run(self, app):
        from .dialog import SpindleDialog       # late import: fast start-up
        SpindleDialog(app).exec()
```

- `activate(app)` is called **once**, at start-up. It only **declares** what the plugin brings
  (menus, processing, panels, formats): no computation, no window.
- Actions receive `app` (see § 4): `def run(self, app)`.
- A file may contain several `Plugin` classes; all are loaded.
- `requires`: if a required plugin is missing, disabled or in error, this one is not activated
  (message in Tools ▸ Manage plugins). It may then import the other's modules
  (`from snoopy.plugins.autoscore import job`, or `snoopy_user_plugins.<name>` for a user plugin).

---

## 3. Hook levels

A plugin hooks in at one or more levels. One plugin can combine several (e.g. GPS: reader + map
panel + menu; IMU calibration: tool + channel processing).

| Level | Declaration | Where it appears | Examples |
|---|---|---|---|
| **Recording reader** | `app.add_reader(".ext", open, "Label")` | File ▸ Open | EDF, other acquisition formats |
| **Creation / conversion** | `app.add_action(Menu.FILE_IMPORT, …)` | File ▸ Import signals, part "Create a recording (.exp)" | Phynitty import, CSV to new .exp |
| **Adding data** | `app.add_action(Menu.FILE_ADD, …)` | File ▸ Import signals, part "Add data to a recording" | .bin files, CSV as a new group |
| **Track import** | `app.add_action(Menu.TRACK_IMPORT, …)` | Scoring ▸ Import | YouSleep, SleepWorks, BORIS (external) |
| **Track export** | `app.add_action(Menu.TRACK_EXPORT, …)` | Scoring ▸ Export | CSV, other software formats |
| **Channel processing** | `app.add_process(op, f)` + action `Menu.SIGNALS` | Signals menu | filters, envelopes, angles |
| **Multi-input channel** | `app.add_combine(op, f)` + `app.new_lane(spec)` | displayed channels | angles of an inertial unit (imu3d) |
| **Analysis** | `app.add_action(Menu.ANALYSIS, …)` | Analysis menu | quantification, state spectra, SWA |
| **Tool** | `app.add_action(Menu.TOOLS, …)` | Tools menu, part "Plugins" (built-in plugins: part of their `category`) | detections, automatic scoring, calibration |
| **Panel** | `app.add_panel(Class)` | dockable window (View menu) | GPS map, video, spectrum, 3D orientation |
| **Own menu** | `app.add_menu("Title", fill)` | main menu, before Tools | GPS (one entry per track) |

### Parts of the Tools menu

The tools (`Menu.TOOLS`) of the plugins you add are in the part **Plugins**, at the bottom of the
Tools menu, above *Manage plugins…*. Those of the built-in plugins are sorted by type, with the class
attribute `category`: `"scoring"`, `"detection"`, `"sensors"`, `"video"`, `"other"` (default).

### add_action — a menu entry

```python
app.add_action(Menu.TOOLS, "My tool…", callback, needs="recording", shortcut="Ctrl+Alt+M",
               tooltip="What the tool does")
```

`needs` greys the entry out until the condition holds: `None` (always enabled), `"recording"`
(a recording is open), `"tracks"` (at least one scoring track), `"selection"` (channels
selected), `"videos"` (videos). Labels: end with "…" when the action opens a window.

### add_process — a channel processing (derived channel)

A derived channel is **never written to disk**: it is recomputed on the fly on the displayed
portion. SnooPy only stores its description (in the display and layouts), for example
`{"op": "spindles.sigma_env", "p": {"win": 0.5}, "args": [channel]}`.

```python
def sigma_envelope(x, fs, win=0.5):          # pure function: x (float), fs (Hz), parameters
    ...                                       # returns an array of the SAME length as x
    return y

app.add_process("spindles.sigma_env", sigma_envelope,
                label=lambda p: f"σ env {p.get('win', 0.5):g}s",       # text shown on the channel
                pad=lambda p, fs: int(2 * fs))   # margin (samples) read on each side
app.add_action(Menu.SIGNALS, "Sigma envelope", lambda app: app.apply_process(
               app.selected, "spindles.sigma_env", win=0.5), needs="selection")
```

- **Operation name prefixed by the plugin `id`** (`spindles.…`): no collision.
- `pad`: margin needed for the result to be correct at the window edge (filters: a few periods
  of the cut-off frequency; moving mean: half the window).
- The function must be **fast**: it is called at each view move. A long computation (over the
  whole recording) belongs to a tool, not to a channel processing.
- Parameters must be plain JSON values (numbers, strings, lists).

### add_combine — a channel computed from several channels

Like `add_process`, but with several inputs (same rate: slower ones are resampled) and no
margin: each sample depends only on the inputs at the same instant.

```python
def angle(ys, fs, out="roll", **p):          # ys: list of input channels (same length)
    return np.degrees(np.arctan2(ys[1], ys[2]))

app.add_combine("imu3d.angle", angle, label=lambda p, names: p.get("name", "angle"), unit="°")
app.new_lane({"op": "imu3d.angle", "args": [spec_x, spec_y, spec_z], "p": {"out": "roll"}}, name="Roll")
```

`unit`: text, or `unit(p, common unit of the inputs)`. To read a channel (raw or derived, e.g.
"AccX cal"): `ch = app.channel(spec)`, then `ch.read(s0, s1)`, `ch.fs`.

`index=True`: the function also receives `s0` (first sample read) and `step` (decimation step of
the display), to read a **precomputed** result at the right place — e.g. the orientation computed
once over the whole recording by a background thread (imu3d).

### Plugin cache

`app.cache_dir()`: a folder of the plugin on this computer
(`%LOCALAPPDATA%\PySleep\cache\plugins\<id>`), created if needed. For results that take long to
recompute; never in the user's data folders.

### Per-recording settings

`app.recording_state()`: a dict of the plugin **for the open recording**, kept in the `.pysleep`
with the display (empty for a new recording, reloaded before `recordingOpened`). Plain JSON
values. `app.save_view()` saves it right away. For general preferences (all data):
`app.settings` (QSettings).

### add_reader — a recording format

```python
app.add_reader([".abc"], open_abc, "ABC format")
```

`open_abc(path)` returns a `Recording` object (see `snoopy/io/base.py` and the example
`snoopy/io/edf.py`). Extensions already supported (`.exp`, `.edf`) are refused. For a format to
**convert** once and for all into an `.exp` (keeping its tracks, videos…), prefer a
`Menu.FILE_IMPORT` action that writes an `.exp`.

### add_menu — a main menu of the plugin

For a modality or a domain with several commands, some depending on the open recording (e.g. the
GPS menu: import, then one sub-menu per track).

```python
app.add_menu("GPS", self.fill_menu)

def fill_menu(self, app, m):           # called at each opening; m: emptied QMenu
    a = m.addAction(tr("Import a GPS track (CSV)…"), lambda: self.import_gps(app))
    a.setEnabled(app.rec is not None)
    for g in (app.rec.gps if app.rec else []):
        m.addMenu(g.name).addAction(tr("Remove…"), lambda g=g: self.remove(app, g))
```

Keep it for real needs: a single command goes to an existing place (`add_action`).

### add_panel — a dockable window

```python
from snoopy.plugin import Panel

class MyPanel(Panel):
    title = "My panel"
    area = "right"                 # left | right | bottom | float
    visible_by_default = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        ctx.viewChanged.connect(self.on_view)       # subscribe to the bus (§ 5)

    def on_view(self, t0, t1):
        ...
```

The panel can be moved, detached, hidden (View menu); its position is remembered.

---

## 4. The `app` object

Each action receives `app` (`snoopy.plugin.PluginAPI`):

| Member | Role |
|---|---|
| `app.rec` | open recording (`Recording`) or `None` |
| `app.scoring.tracks` | scoring tracks (hypnograms, events, markers) |
| `app.selected` | channels selected in the signal view |
| `app.view` | `(t0, t1)` displayed window, in s from the start |
| `app.window` | main window: parent of dialogs |
| `app.ctx` | application bus (§ 5) |
| `app.settings` | plugin settings kept between sessions: `value(key, default, type=float)`, `setValue(key, v)` |
| `app.apply_process(channels, op, **p)` | applies a channel processing |
| `app.new_event_track(name, states)` | creates a **new** event track (§ 6) |
| `app.tracks_changed(track)` | reports a track added / modified; it becomes active |
| `app.recording_changed()` | reports another change of the recording (GPS track, video…): redisplay, .exp to save again |
| `app.panel("ClassName", show=True)` | a plugin's panel (widget), brought to the front |
| `app.save_current()` | saves the scoring (after confirmation) and the display; `False` if cancelled — before rewriting an `.exp` |
| `app.open_recording(path, ask_save=True)` | opens a recording (e.g. the one an import just created) |
| `app.message(text)` | message in the status bar |
| `app.tr(text)` | translation (§ 8) |

`app.new_lane(spec, after=None, name=None)` adds to the display a derived channel described by
`spec` (see `add_process`).

### Functions and classes of the `snoopy.plugin` module

Everything a plugin needs is imported from `snoopy.plugin` (and nothing else from SnooPy):

| Domain | Names |
|---|---|
| Base | `Plugin`, `Menu`, `Panel`, `PluginAPI`, `API_VERSION`, `tr` |
| Tracks | `State`, `Event`, `EventTrack`, `EpochTrack`, `MarkerTrack`, `new_event_track(rec, name, states)`, `new_marker_track(rec, name, states)`, `new_epoch_track(rec, name, states, epoch=30)`, `unique_track_name(rec, name)`, `save_tracks(rec)`, `save_states_preset(type, name, states)` |
| Stages | `stage_states(labels)` (hypnogram states from "W", "N2", "R"…), `STAGE_ORDER`, `STAGE_COLORS`, `UNSCORED` |
| Time | `wall_seconds(rec, datetime)` (wall-clock time -> s from the start), `fmt_clock(rec.start, t)`, `fmt_duration(s)` |
| Files | `open_recording(path)` (reads another .exp / .edf), `recording_dir()` (folder of the open .exp, for exports), `signals_dir(exp)` (folder for the new .bin files of an .exp: `Signals/` next to it, or `Bin/` if it already exists; not created; after 0.9.8), `unique_path(path)` (never overwrite), `write_xlsx(path, sheets)`, `markdown_pdf(md, path, title)` (Markdown report -> A4 PDF, wide tables in landscape) |
| Adding signals | `add_signal_group(exp, name, fs, files, channels, dtype, camera=None)` (new acquisition group made of .bin files written by the plugin: .bak copy of the .exp, hypnograms extended; `camera`: name of the camera the data come from, the group is linked to it and follows its resyncs, after 0.9.8), `extend_signal_group(exp, name, files, drop=())` (more .bin files in an existing group with the same channels, type and rate; `drop`: files of the group no longer listed, kept on disk; after 0.9.8), `create_recording(exp, name, fs, files, channels, dtype)` (NEW .exp made of such files; an existing .exp is refused), `exp_problems(exp)` (can signals be added?), `free_group_name(name, taken)` |
| Channels | `channel_key(channel)`, `base_channel_names(channel)`, `acquisition_range(channel)`, `parse_unit(unit)`, `filter_sos(p, fs)`, `frequency_bands()`, `new_lane(ctx, spec, after, name)` |
| GUI | `css(style)`, `ink(colour)` (adapted to the light / dark theme), `axis_colors()` (X, Y, Z colours used everywhere in SnooPy: red, green, blue), `colormap(name)` |

A SnooPy test (`tests/test_plugin_api.py`) checks that the built-in plugins (except the "core"
ones) import nothing else: these names do not change without changing `API_VERSION`.

---

## 5. The application bus (`app.ctx`)

SnooPy's building blocks do not know each other: they communicate through the Qt signals of
`ctx`. A plugin subscribes (`ctx.viewChanged.connect(f)`):

| Signal | When |
|---|---|
| `recordingOpened(rec)` / `recordingClosed()` | a recording is opened / closed |
| `viewChanged(t0, t1)` | the displayed window changes |
| `cursorMoved(t)` | cursor, video playback |
| `selectionChanged()` | channel selection |
| `channelsChanged()` | channels added, hidden, processed |
| `tracksChanged()` | scoring tracks modified |
| `settingsChanged()` | options modified |

Subscribed functions must be **fast** (no computation over the whole recording at each view
move).

---

## 6. The data

### Recording, groups, channels

```
Recording           rec.path, rec.start (datetime), rec.duration (s)
 ├─ groups          a group = a logger / a sampling rate
 │   └─ channels    Channel: name, unit, fs
 ├─ videos          synchronised videos
 ├─ gps             GPS tracks
 └─ tracks          scoring tracks
```

Reading a signal (physical units, float32, `NaN` where there is no data):

```python
ch = app.rec.channel("EEG1")                     # or: for ch in app.rec.channels
s0, x = ch.read_time(t0, t1)                     # between two times (s)
x = ch.read(s0, s1)                              # between two sample indices
```

Files can exceed memory: read **in blocks** (e.g. one hour at a time) for a computation over the
whole recording.

### Scoring tracks

- **Hypnogram** (`EpochTrack`): one state per epoch; `value_at(t)`, `segments(t0, t1)`.
- **Events** (`EventTrack`): intervals `Event(start, end, code, comment)`;
  `in_window(t0, t1)`, `add(start, end, code, comment)`.
- **Markers** (`MarkerTrack`): instants.
- A track's states: `track.states`, list of `State(code, label, key, color, description)`.

Creating a result track:

```python
from snoopy.plugin import State
t = app.new_event_track("Spindle", [State(1, "Spindle", color="#e0af68")])
for a, b, p in detections:
    t.add(a, b, 1, f"p={p:.2f}")
app.tracks_changed(t)          # displayed; saved with the scoring (Ctrl+S)
```

---

## 7. Rules

1. **Never modify the user's data** (`.bin`, videos, `.exp`, existing tracks). A plugin creates
   NEW tracks or NEW files, never overwrites (`app.new_event_track` makes the name unique).
2. **Do not block the GUI.** A computation of more than a second or two runs in a worker thread
   (`QThread` / `QThreadPool`) with a progress bar and a Cancel button; the result comes back to
   the GUI through a Qt signal.
3. **Stay fast where the user navigates**: channel processing, panels, bus signals.
4. **Names written into files in English, without abbreviation** (tracks, states, events:
   "Spindle", "Micro-arousal").
5. **GUI labels translated** (§ 8); documentation and messages in English.
6. **Import only `snoopy.plugin`** from SnooPy. The rest is internal and may change without
   notice; if a function is missing from the API, ask for it to be added.
7. Heavy dependencies are imported **inside the functions** that need them, not at the top of
   the file: SnooPy's start-up stays fast.

---

## 8. Translations

The GUI exists in English and French (File ▸ Options). Each label goes through `tr()` /
`app.tr()`. The plugin provides its translations in `translations`:

```python
translations = {
    "fr": {"Spindle detection…": "Détection des fuseaux…"},   # labels written in English
    "en": {},                                                  # or the other way round
}
```

The built-in plugins write their labels in French and provide the English in `"en"`; either
way works.

---

## 9. Errors and debugging

- A plugin that fails (error at import, in `activate`, API version too recent) is **isolated**:
  its declarations are removed, SnooPy starts normally, the full error is in
  **Tools ▸ Manage plugins…**.
- An error in an action shows a message with the details (traceback); SnooPy carries on.
- `print()` shows in the console when SnooPy is run from Python (`python -m snoopy`).
- Enabling / disabling a plugin (Tools ▸ Manage plugins) takes effect at the next start.

---

## 10. Developing and distributing outside SnooPy

### Where plugins live

- **In SnooPy** (`snoopy/plugins/`, list `BUILTIN`, included in `SnooPy.exe`): plugins useful to
  everyone. Some are "core" (automatic scoring, micro-arousals, Phynitty import,
  GPS, state spectra, video generation): they reuse the internal computation chain and stay in
  SnooPy.
- **In the plugin repository** (https://github.com/palibourel0/snoopy.plugin): plugins in
  development, or specific to a project or a lab. One folder per plugin, with its tests. Full
  example: `tdr` (channels of a TDR CSV added to an `.exp` with `add_signal_group`). A mature
  plugin useful to everyone can move into SnooPy: move its folder into `snoopy/plugins/` and add
  it to `BUILTIN` (done for `imu3d` on 2026-12-08).
- **In a private repository**: plugins that must not be published, same layout.

### Developing

The plugin repository sits next to SnooPy (`D:\Python\SnooPy` and `D:\Python\snoopy.plugin`),
with the `pysleep` environment:

```powershell
$env:SNOOPY_PLUGIN_PATH = "D:\Python\snoopy.plugin"; python -m snoopy     # from D:\Python\SnooPy
python -m pytest D:\Python\snoopy.plugin                                # plugin tests
```

SnooPy then loads the plugins directly from the repository: a change takes effect at the next
start, without copying anything. Note: a plugin installed in `%APPDATA%\SnooPy\plugins\` with the
same id is loaded first; uninstall it to test the repository version. The tests find SnooPy in
the neighbouring folder `../SnooPy` (or in the folder given by the `SNOOPY_SRC` variable).

### Distributing

- **Tools ▸ Manage plugins… ▸ Install a plugin (.zip)…**: a `.zip` of a plugin (its folder or its `.py`
  file) or the archive of a whole repository (GitHub ▸ Code ▸ Download ZIP: pick the plugin, or
  all). They are copied into `%APPDATA%\SnooPy\plugins\`; a version already installed is kept in
  `%APPDATA%\SnooPy\plugins_backup\`. Takes effect at the next start, including with `SnooPy.exe`.
- **Updating**: install the `.zip` of the new version (the old one is set aside, no need to
  uninstall it first).
- **Tools ▸ Manage plugins… ▸ Uninstall**: removes the selected plugin (installed in
  `%APPDATA%\SnooPy\plugins\` only); it is moved to `plugins_backup\<name>_<date>_uninstalled`
  (recoverable). Takes effect at the next start. To only disable it: untick "Enabled".
- By hand: unzip into `%APPDATA%\SnooPy\plugins\`.
- **Python package** (pip), for those who run SnooPy from Python: declare the class in the
  `snoopy.plugins` entry-point group:

  ```toml
  # pyproject.toml
  [project.entry-points."snoopy.plugins"]
  spindles = "snoopy_spindles:SpindlePlugin"
  ```

**Libraries**: `SnooPy.exe` contains numpy, scipy, scikit-learn, umap-learn, numba, PySide6,
pyqtgraph, PyOpenGL, h5py. A plugin that needs another library (torch, opencv…) only works with
SnooPy run from Python where it is installed, or after adding that library to the standalone
build.

State in the plugin's README the API version (`api = 1`) and the SnooPy version tested.

## 11. API versions

`snoopy.plugin.API_VERSION` increases when the API changes in an incompatible way. A plugin
declaring a newer version than SnooPy's is marked "incompatible" (SnooPy must be updated).
Compatible additions (new functions) do not change the version: a plugin written for API 1 stays
valid.

---

## 12. Roadmap: beyond signals

Channels (curves) are not always the primary data: a project can combine electrophysiology, GPS
and video, or **video only**, with image-processing plugins extracting curves from it (position,
movement, posture…). Planned for a next API version:

- **Channel producers**: a plugin computes new channels (e.g. from a video) and SnooPy writes
  them as a **new group** of the recording (new files, never overwriting), displayed, processed
  and scored like any signal.
- **Recording without signals**: create an `.exp` from videos only (or GPS only); video, GPS and
  signals become modalities of equal rank.
- **Access to video frames** for plugins (reading a frame at a given time, in blocks).
- **Background tasks** provided by the API (progress, cancellation) for long computations.

Plugins written for API 1 will stay valid.
