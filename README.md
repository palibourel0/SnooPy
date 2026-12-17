# SnooPy

Desktop tool to visualize, process and score long physiological, brain and behavioral
recordings: EEG/EMG, accelerometers, video. Manual and automatic sleep scoring, event
detection, spectral analysis, plugins.

- **Long recordings**: files are read from disk without loading them into RAM; smooth
  scrolling from one second to several days.
- **Signals**: filters and processing chains per channel, time-frequency (MTT, Welch,
  wavelets, superlets), band power, rates, accelerometer angles and VeDBA, physical units.
- **Scoring**: multi-track hypnograms, events and markers; hypnogram editing; automatic
  sleep scoring (random forest + HMM), micro-arousal and activity detection; comparison of
  scorings (agreement matrices, kappa, F1).
- **Navigator** with overview rows (time-frequency, curves, hypnograms) over the whole recording.
- **Analysis**: state quantification with tidy export for R, state spectra.
- **Video** synchronized with the signals.
- **Plugins**: readers, importers / exporters, channel processing, analyses and tools.

Input formats: `.exp` + raw `.bin` files, EDF / EDF+, Phynitty / Oneiros loggers (see
[Data format](#data-format) below).

**User manual: [docs/MANUAL_en.pdf](docs/MANUAL_en.pdf)** (French:
[docs/MANUAL.pdf](docs/MANUAL.pdf); also in SnooPy: Help ▸ User manual). The interface is
available in English and French.

## Data format

SnooPy never loads, copies, moves or modifies the raw data: `.bin` files and videos are read
in place (memory-mapped). Full specification: [docs/FORMAT.md](docs/FORMAT.md).

### Raw signals: `.bin` files

A `.bin` file is a plain stream of samples, **interleaved by channel** and **little-endian**:

```
s0c0 s0c1 … s0cN-1  s1c0 s1c1 … s1cN-1  …      (s = sample, c = channel)
```

- Sample types: `int16`, `uint16`, `int24`, `uint24`, `int32`, `uint32`, `float32`.
- Optional header of `HeaderOffset` bytes, skipped.
- One recording may span many `.bin` files (sequences, days); each file has its own start
  time, and its duration follows from its size.
- Several **acquisition groups** can run side by side, one per sampling rate or logger
  (e.g. electrophysiology at 256 Hz and accelerometer at 100 Hz), each with its own `.bin` files.

Conversion to physical units, per channel:

```
phys = ((ADC − AdcZero) × AcquisitionRangeMax / 2^bits − Offset) / Gain
```

with `bits` = 16, 24 or 32 depending on the type; for `float32`: `phys = (value − Offset) / Gain`.

### The `.exp` file

An `.exp` file is a small **XML** (UTF-8) description of one recording. It points to the
`.bin` files and says how to read them:

```xml
<Animal>
  <FormatVersion>3</FormatVersion>
  <Id>3f2a…</Id>                          <!-- unique id, owner of the scoring tracks -->
  <Name>Rat1</Name>
  <UtcOffset>+01:00</UtcOffset>           <!-- time zone of all the times -->
  <AcquisitionGroups>
    <Group>                               <!-- one group = one sampling rate -->
      <Name>Ephy</Name>
      <Format>bin</Format>
      <SamplingRate>256</SamplingRate>
      <AcquisitionType>int16</AcquisitionType>
      <NbChan>4</NbChan>                  <!-- number of interleaved channels in the .bin -->
      <HeaderOffset>0</HeaderOffset>
      <Files>
        <FileDir>Signals</FileDir>        <!-- relative to the .exp (or absolute / UNC) -->
        <File><FileName>Rat1_Ephy_2026-01-24_11-50-00-566.bin</FileName>
              <TStart>2026-01-24T11:50:00.566+01:00</TStart></File>
      </Files>
      <Channels>                          <!-- in column order -->
        <Channel>
          <Name>EEG</Name><Unit>V</Unit>
          <Offset>0</Offset><Gain>1</Gain>
          <AcquisitionRangeMax>0.0128</AcquisitionRangeMax>   <!-- full range -->
          <AdcZero>0</AdcZero>
        </Channel>
      </Channels>
    </Group>
  </AcquisitionGroups>
  <VideoGroups>…</VideoGroups>            <!-- optional: one group per camera -->
  <GpsTracks>…</GpsTracks>                <!-- optional: GPS traces (.gps.tsv) -->
</Animal>
```

Times are ISO 8601 with milliseconds and UTC offset. Groups and files can be shifted in time
(`TimeShift`) to resynchronize loggers or videos, while the original times are kept.

**Creating an `.exp`**: File ▸ Import signals reads Phynitty / Oneiros loggers. Their `.bin`
files are named `<prefix>_<Group>_<YYYY-MM-DD_hh-mm-ss-mmm>.bin`, where the group is `Ephy`,
`Aux`, `Imu` or `Oxym` and the prefix is optional. The configuration comes from the app's
`.cfg` file or the logger's `CFG_<date>.csv`. For any other logger, write the `.exp` by hand
from the example above, or add a reader plugin. EDF files open directly, without an `.exp`.
Older `.exp` versions are still read: a v1 file is never modified (SnooPy offers to write a
v3 file next to it), a v2 file is migrated to v3 on the first save, with a `.v2.bak` copy.

### Recommended folders

```
Rat1/
├── Rat1.exp                     recording description (above)
├── Rat1.pysleep                 analysis: displayed channels, processing, groups, navigator (JSON)
├── Events/                      scoring: one self-describing file per track
│   ├── Rat1_Hypnogram.epochs.tsv
│   ├── Rat1_Breathing.events.tsv
│   └── Rat1_Stims.markers.tsv
├── GPS/ …                       GPS traces, converted at import (.gps.tsv)
├── Signals/ …                   signals (.bin), never modified
├── Video/ …                     videos and their timestamp files, never modified
└── Originals/ …                 optional: source files (.cfg, imported CSV, .boris…)
```

This layout is a recommendation: the `.exp` stores the path of every signal and video file, so they
can be in any folder or on another drive. SnooPy never moves them. It creates `Events/`, `GPS/` and,
for the signals it converts (CSV…), `Signals/` (or uses `Bin/` if that folder already exists).
Keeping everything in the folder of the `.exp` makes the paths relative: the whole folder can then be
moved or copied to another computer.

Scoring tracks are UTF-8 TSV files: `#` header lines describe the track and its states
(code, label, key, color), followed by one row per event (start and end in seconds) or marker.
State tracks (hypnograms, behaviour scored by epochs) have one row per bout, on an epoch grid
anchored at midnight; the old binary `.H` files are still read. Details: [FORMAT.md](docs/FORMAT.md).
Deleting the `.pysleep` only loses the display settings, never the scoring.

## Installation

1. **Miniforge** (Python + conda): <https://conda-forge.org/download/>, installed "for the
   current user" (default folder `%LOCALAPPDATA%\miniforge3` or `%USERPROFILE%\miniforge3`).
2. **Get the code**:
   ```bash
   git clone https://github.com/palibourel0/SnooPy SnooPy
   cd SnooPy
   ```
3. **Create the environment** (Miniforge Prompt, in the project folder):
   ```bash
   conda env create -f environment.yml
   ```
4. **Run**: double-click `SnooPy.bat` (or drop an `.exp` / `.edf` file on it).
   The script finds the `pysleep` environment of Miniforge / Miniconda / Anaconda by itself;
   otherwise, set its Python: `set SNOOPY_PYTHON=C:\...\envs\pysleep\python.exe`.
   From a terminal: `python -m snoopy [recording.exp]`.

## Standalone version (no Python needed)

`Build_SnooPy.bat` builds `dist\SnooPy-<version>\SnooPy.exe` and the archive
`dist\SnooPy-<version>-win64.zip` (unzip it on another PC). PyInstaller is needed in the
environment:

```bash
conda install -n pysleep -c conda-forge pyinstaller
```

The version is in `snoopy/__init__.py` (`__version__`). To check a build (no window, writes
an OK / ERROR report):

```bash
dist\SnooPy-0.10.0\SnooPy.exe --selftest path\to\recording.exp report.txt
```

## Plugins

New tools, importers / exporters, channel processing and analyses are plugins. Guide:
[docs/PLUGINS.md](docs/PLUGINS.md), template: [docs/plugin_template/](docs/plugin_template/).
User plugins go in `%APPDATA%\SnooPy\plugins` (or a folder in `SNOOPY_PLUGIN_PATH`);
Tools ▸ Manage plugins lists them.

## Tests

```bash
conda activate pysleep
python -m pytest -q tests
```

The `tools/gui_*.py` scripts test the interface off-screen on real data:
`python tools/gui_live.py <file.exp> <output folder>`. They do not modify the data files
(any `*.pysleep` file touched is restored).

## Code layout

| Folder | Content |
|---|---|
| `snoopy/io` | `.exp` (v1 to v3) and EDF reading, memory-mapped `.bin`, migration of older versions |
| `snoopy/core` | multi-scale index (min/max pyramid), derived channels and filters, spectral engine |
| `snoopy/scoring` | Epoch / Event / Marker tracks, hypnogram editing |
| `snoopy/gui` | interface (Qt / pyqtgraph): channel view, navigator, panels, dialogs |
| `snoopy/plugin.py` | public plugin API |
| `snoopy/plugins` | built-in plugins: automatic scoring, micro-arousals, activity, scoring comparison, quantification, state spectra, IMU calibration, Phynitty and SleepWorks import, GPS, video generation… |
| `docs` | user manual, EXP v2 file format, plugin guide |
| `tests`, `tools` | unit tests, off-screen interface tests, scripts |

## Development tool

Written with Claude Opus 5.5 (Anthropic), used as a programming tool: it is not an author or a contributor.

## License

GNU General Public License v3.0, see [LICENSE](LICENSE).
