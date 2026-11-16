"""Lecture / écriture des fichiers .exp (XML SlipAnalysis).

v1 (historique, lecture seule) : un bloc <Acquisition> (une seule fréquence)
    et un bloc <Hypnogram> (un hypno à 1 Hz).
v2 : <FormatVersion>2</FormatVersion>
    <AcquisitionGroups>  : un <Group> par groupe (fréquence, type, fichiers, voies)
    <ScoringTracks>      : autant de <Track> que voulu, chacune avec ses états :
        Type=Epoch : discrète, fichier(s) binaire(s) à SamplingRate valeurs/s,
                     époques de EpochDuration s, début aligné sur l'époque.
        Type=Event : continue, intervalles [début, fin) dans un fichier TSV.
        Type=Marker: événements discrets (instants), fichier TSV.
    <VideoGroups>        : un <Group> par caméra (Top, Bottom...), filmant
                           éventuellement en même temps ; chaque <File> a
                           son TStart et un <TimestampFile> optionnel.
Dates : ISO 8601 avec millisecondes et décalage GMT (2026-10-25T11:09:00.880+01:00).

Conversion d'une voie (identique à ADC2Real.m, généralisée) :
    phys = ((ADC - AdcZero) * AcquisitionRangeMax / 2**bits - Offset) / Gain
AcquisitionRangeMax est la plage totale (crête à crête) ; AdcZero vaut 0 par
défaut (cas historique).
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .base import Channel, Recording
from .binfile import BYTES, BinGroup, adc_bits, normalize_dtype
from ..scoring.tracks import EpochTrack, EventTrack, MarkerTrack, State


# Sous-dossiers par défaut (relatifs au .exp) ; chaque bloc <Files> peut en
# indiquer un autre via <FileDir> (relatif, absolu ou UNC).
DIR_BIN = "Bin"
DIR_VIDEO = "Video"
DIR_SCORING = "Scoring"        # ancien dossier (pistes créées avant Events/ : toujours lues)
DIR_EVENTS = "Events"          # pistes de scorage créées / importées : hypnogrammes (.H), événements et
                               # marqueurs (TSV PySleep), dans un dossier Events sous le .exp


# ---------------------------------------------------------------------------
# Vidéos : groupes (une caméra = un groupe), comme les groupes d'acquisition.
# Plusieurs groupes peuvent filmer en même temps (ex. Top / Bottom).
# ---------------------------------------------------------------------------
@dataclass
class VideoFile:
    path: str
    start: float                    # s, relatif au début de l'enregistrement
    duration: float                 # s
    start_dt: datetime | None = None
    timestamps: str = ""            # fichier d'horodatage par image (_Timers.txt...), optionnel


@dataclass
class VideoGroup:
    name: str
    fps: float                      # fréquence nominale (si pas d'horodatage)
    files: list[VideoFile] = field(default_factory=list)


VideoInfo = VideoGroup              # ancien nom


# ---------------------------------------------------------------------------
# Utilitaires XML
# ---------------------------------------------------------------------------
def _txt(node, tag, default=""):
    if node is None:
        return default
    e = node.find(tag)
    if e is None or e.text is None:
        return default
    return e.text.strip()


def _float(node, tag, default=0.0):
    t = _txt(node, tag, "")
    try:
        return float(t.replace(",", "."))
    except ValueError:
        return default


def _bool(node, tag, default=True):
    t = _txt(node, tag, "")
    return default if not t else t.lower() in ("true", "1", "yes")


def localize(dt: datetime) -> datetime:
    """Date sans fuseau -> heure locale du poste (gère l'heure d'été)."""
    return dt.astimezone() if dt.tzinfo is None else dt


def parse_tstart(s: str) -> datetime:
    """ISO 8601 (avec ou sans décalage, 'Z' accepté) ou datenum MATLAB.
    Renvoie toujours une date avec fuseau."""
    s = s.strip()
    try:
        return localize(datetime.fromisoformat(s.replace("Z", "+00:00")))
    except ValueError:
        pass
    v = float(s)   # datenum MATLAB (jours depuis l'an 0)
    return localize(datetime.fromordinal(int(v)) + timedelta(days=v % 1) - timedelta(days=366))


def format_tstart(dt: datetime) -> str:
    """ISO 8601, millisecondes + décalage GMT : 2026-10-25T11:09:00.880+01:00"""
    return localize(dt).isoformat(timespec="milliseconds")


def argb_to_hex(v: str) -> str:
    """Couleur : '#rrggbb' (v2) ou entier ARGB décimal (v1 / MATLAB)."""
    if v.startswith("#"):
        return v.lower()
    try:
        n = int(float(v))
    except ValueError:
        return "#808080"
    return "#{:02x}{:02x}{:02x}".format((n >> 16) & 255, (n >> 8) & 255, n & 255)


def hex_to_argb(h: str) -> int:
    return 0xFF000000 | int(h.lstrip("#")[:6], 16)


def resolve_path(exp_dir: str, name: str, file_dir: str | None = None) -> str:
    """Cherche dans <FileDir>, puis (comme loadEXP.m) relatif au .exp, nom seul,
    puis recherche récursive. Introuvable : chemin attendu dans <FileDir>."""
    name = name.replace("\\", os.sep).replace("/", os.sep)
    if file_dir:
        cand = os.path.join(file_dir, name)
        if os.path.isfile(cand):
            return cand
    cand = os.path.join(exp_dir, name)
    if os.path.isfile(cand):
        return cand
    base = os.path.basename(name)
    cand = os.path.join(exp_dir, base)
    if os.path.isfile(cand):
        return cand
    for root, _dirs, files in os.walk(exp_dir):
        if base in files:
            return os.path.join(root, base)
    return os.path.join(file_dir or exp_dir, name)   # introuvable (ou à créer) : chemin attendu


def data_root(paths) -> str | None:
    """Dossier commun le plus profond des fichiers (.bin, vidéos, .H, .cfg) : c'est
    là qu'on propose de placer le .exp, pour que tous les chemins partent de lui.
    None si les fichiers sont sur des lecteurs différents ou n'ont en commun
    que la racine d'un lecteur."""
    dirs = [os.path.dirname(os.path.abspath(p)) for p in paths if p]
    if not dirs:
        return None
    try:
        root = os.path.commonpath(dirs)
    except ValueError:                       # lecteurs différents
        return None
    _drive, rest = os.path.splitdrive(root)
    if rest.strip("\\/") == "":             # seulement la racine du lecteur en commun : pas une vraie racine de données
        return None
    return root


def recording_files(rec) -> list[str]:
    """Tous les fichiers référencés par un enregistrement (données, scorage, vidéos, cfg)."""
    out = [s.path for g in rec.groups for s in getattr(g, "segments", [])]
    for t in rec.tracks:
        out += [f.path for f in t.files] if isinstance(t, EpochTrack) else ([t.path] if t.path else [])
    out += [f.path for v in rec.videos for f in v.files]
    if rec.meta.get("config_file"):
        out.append(rec.meta["config_file"])
    return out


def _filedir(node, exp_dir: str) -> str:
    """Dossier des fichiers d'un bloc : <Files><FileDir>…</FileDir>, relatif au
    .exp (ou absolu, ou UNC). Absent : dossier du .exp."""
    fs = node.find("Files") if node is not None else None
    d = _txt(fs, "FileDir", "") if fs is not None else ""
    if not d:
        return exp_dir
    d = d.replace("\\", os.sep).replace("/", os.sep)
    return os.path.normpath(os.path.join(exp_dir, d))


def _files(node):
    if node is None:
        return []
    fs = node.find("Files")
    return [] if fs is None else fs.findall("File")


def _states(node) -> list[State]:
    st = node.find("Statuses") if node is not None else None
    if st is None:
        return []
    out = [State(int(_float(s, "Level")), _txt(s, "Label"), _txt(s, "Key"),
                 argb_to_hex(_txt(s, "Color", "0")), _txt(s, "Description"), _txt(s, "Category"))
           for s in st.findall("Status")]
    return sorted(out, key=lambda s: s.code)


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------
def _make_channels(group: BinGroup, ch_nodes, only_enabled_in_file: bool):
    """only_enabled_in_file=True (v1) : comme loadEXP.m, seules les voies Enable
    sont présentes dans le .bin, dans l'ordre."""
    bits = adc_bits(group.dtype)
    col = 0
    for i, cn in enumerate(ch_nodes):
        enabled = _bool(cn, "Enable")
        if only_enabled_in_file and not enabled:
            continue
        rng = _float(cn, "AcquisitionRangeMax", 1.0)
        off = _float(cn, "Offset", 0.0)
        gain = _float(cn, "Gain", 1.0) or 1.0
        zero = _float(cn, "AdcZero", 0.0)
        k = rng / (2 ** bits) if bits else 1.0
        ch = Channel(name=_txt(cn, "Name", f"Ch{i + 1}") or f"Ch{i + 1}",
                     group=group, index=col if only_enabled_in_file else i,
                     unit=_txt(cn, "Unit", ""),
                     scale=k / gain, offset=-(zero * k + off) / gain, enabled=enabled)
        ch.meta = {"range": rng, "offset": off, "gain": gain, "adc_zero": zero,
                   "record_type": _txt(cn, "RecordType", "SingleEnded")}
        group.channels.append(ch)
        col += 1


def _add_group_files(group, node, exp_dir, t0):
    fdir = _filedir(node, exp_dir)
    for f in _files(node):
        path = resolve_path(exp_dir, _txt(f, "FileName"), fdir)
        dt = parse_tstart(_txt(f, "TStart"))
        start = round((dt - t0).total_seconds() * group.fs)
        if os.path.isfile(path):
            seg = group.add_file(path, start)
            seg.tstart = dt
        else:
            print(f"[exp] fichier introuvable : {path}")


def _all_starts(root):
    out = []
    v2 = root.find("AcquisitionGroups")
    nodes = v2.findall("Group") if v2 is not None else [root.find("Acquisition")]
    for g in nodes:
        for f in _files(g):
            try:
                out.append(parse_tstart(_txt(f, "TStart")))
            except Exception:
                pass
    return out


def _load_tracks(root, exp_dir, t0, rec):
    st_node = root.find("ScoringTracks")
    if st_node is not None:
        for tn in st_node.findall("Track"):
            kind = _txt(tn, "Type", "Epoch").lower()
            name = _txt(tn, "Name", f"Piste {len(rec.tracks) + 1}")
            fdir = _filedir(tn, exp_dir)
            files = [(resolve_path(exp_dir, _txt(f, "FileName"), fdir), parse_tstart(_txt(f, "TStart")))
                     for f in _files(tn)]
            if kind in ("event", "marker"):
                tr = EventTrack(name, _states(tn), allow_overlap=_bool(tn, "AllowOverlap"),
                                display=_txt(tn, "Display", "all")) \
                    if kind == "event" else MarkerTrack(name, _states(tn))
                if files:
                    p, dt = files[0]
                    if kind == "event":
                        sp = _txt(tn, "SaveFile")
                        if sp:                       # relatif au .exp (comme écrit par _write_tracks)
                            sp = sp.replace("\\", os.sep).replace("/", os.sep)
                            tr.save_path = os.path.normpath(sp if os.path.isabs(sp) else os.path.join(exp_dir, sp))
                        tr.load_file(p, (dt - t0).total_seconds(), dt,
                                     channels=[c.name for g in rec.groups for c in g.channels])
                    else:
                        tr.load_file(p, (dt - t0).total_seconds(), dt)
            else:
                tr = EpochTrack(name, _states(tn), epoch=_float(tn, "EpochDuration", 30),
                                rate=_float(tn, "SamplingRate", 1), dtype=_txt(tn, "DataType", "int16"),
                                default=int(_float(tn, "DefaultCode", 0)))
                tr.load_files([(p, (dt - t0).total_seconds(), dt) for p, dt in files])
            rec.tracks.append(tr)
        return
    # --- v1 : <Hypnogram> -> une piste Epoch à 1 Hz --------------------------
    hyp = root.find("Hypnogram")
    if hyp is None:
        return
    sr = _float(hyp, "SamplingRate", 0.2)
    tr = EpochTrack("Hypnogram", _states(hyp), epoch=round(1 / sr) if sr > 0 else 5, rate=1.0)
    files = []
    fdir = _filedir(hyp, exp_dir)
    for f in _files(hyp):
        p = _find_hypno_file(exp_dir, _txt(f, "FileName"), fdir, _txt(root, "Name"))
        dt = parse_tstart(_txt(f, "TStart"))
        files.append((p, (dt - t0).total_seconds(), dt))
    tr.load_files(files)
    rec.tracks.append(tr)


def load_exp(path: str) -> Recording:
    path = os.path.abspath(path)
    exp_dir = os.path.dirname(path)
    root = ET.parse(path).getroot()
    version = int(_float(root, "FormatVersion", 1))

    starts = _all_starts(root)
    t0 = min(starts) if starts else datetime(2000, 1, 1).astimezone()
    rec = Recording(path, t0)
    rec.meta = {"format": f"exp v{version}", "version": version, "name": _txt(root, "Name"),
                "stimulation_channel": _txt(root, "StimulationChannelId", "0")}
    cfg = _txt(root, "ConfigFile") or _txt(root.find("Hypnogram"), "ConfigFile")
    if cfg:
        cfg = cfg.replace("\\", os.sep).replace("/", os.sep)
        rec.meta["config_file"] = os.path.normpath(cfg if os.path.isabs(cfg) else os.path.join(exp_dir, cfg))

    groups_node = root.find("AcquisitionGroups")
    if groups_node is not None:
        for gn in groups_node.findall("Group"):
            if not _bool(gn, "Enable"):
                continue
            chs = gn.find("Channels")
            ch_nodes = chs.findall("Channel") if chs is not None else []
            n_chan = int(_float(gn, "NbChan", len(ch_nodes)) or len(ch_nodes))
            g = BinGroup(_txt(gn, "Name", f"G{len(rec.groups) + 1}"), _float(gn, "SamplingRate"),
                         n_chan, normalize_dtype(_txt(gn, "AcquisitionType", "int16")),
                         int(_float(gn, "HeaderOffset", 0)))
            _make_channels(g, ch_nodes, only_enabled_in_file=False)
            _add_group_files(g, gn, exp_dir, t0)
            rec.groups.append(g)
    else:
        acq = root.find("Acquisition")
        chs = acq.find("Channels")
        ch_nodes = chs.findall("Channel") if chs is not None else []
        n_enabled = sum(_bool(c, "Enable") for c in ch_nodes)
        g = BinGroup("Acquisition", _float(acq, "SamplingRate"), n_enabled,
                     normalize_dtype(_txt(acq, "AcquisitionType", "uint16")),
                     int(_float(acq, "HeaderOffset", 0)))
        _make_channels(g, ch_nodes, only_enabled_in_file=True)
        _add_group_files(g, acq, exp_dir, t0)
        rec.groups.append(g)

    _load_tracks(root, exp_dir, t0, rec)

    _load_videos(root, exp_dir, t0, rec)
    _load_gps(root, exp_dir, rec)
    return rec


def _load_gps(root, exp_dir, rec):
    """<GpsTracks><Track> : CSV lu sur place (colonnes et fuseau mémorisés)."""
    gn = root.find("GpsTracks")
    if gn is None:
        return
    from .gps import GpsTrack
    for tn in gn.findall("Track"):
        f = next(iter(_files(tn)), None)
        if f is None:
            continue
        g = GpsTrack(_txt(tn, "Name", "GPS"), resolve_path(exp_dir, _txt(f, "FileName"), _filedir(tn, exp_dir)),
                     _txt(tn, "TimeColumn"), _txt(tn, "LonColumn"), _txt(tn, "LatColumn"),
                     _txt(tn, "TimeZone", "local"), color=_txt(tn, "Color", "#7dcfff"))
        if os.path.isfile(g.path):
            try:
                g.load(rec.start)
            except Exception as e:            # noqa: BLE001
                print(f"[exp] GPS illisible : {g.path} ({e})")
        else:
            print(f"[exp] GPS introuvable : {g.path}")
        rec.gps.append(g)


def _write_gps(root, gps, exp_dir):
    if not gps:
        return
    gn = _sub(root, "GpsTracks")
    for g in gps:
        te = _sub(gn, "Track")
        _sub(te, "Name", g.name)
        _sub(te, "TimeColumn", g.time_col)
        _sub(te, "LonColumn", g.lon_col)
        _sub(te, "LatColumn", g.lat_col)
        _sub(te, "TimeZone", g.tz)              # local (comme l'enregistrement) | UTC | décalage en heures
        _sub(te, "Color", g.color)
        _write_files(te, [{"FileName": _rel(g.path, exp_dir), "TStart": "", "Duration": 0}], exp_dir)


def _timers_for(video_path: str) -> str:
    """Fichier d'horodatage historique : <nom>_Timers.txt à côté de la vidéo."""
    p = os.path.splitext(video_path)[0] + "_Timers.txt"
    return p if os.path.isfile(p) else ""


def _load_videos(root, exp_dir, t0, rec):
    vg = root.find("VideoGroups")
    if vg is not None:                       # v2
        nodes, rate_tag = vg.findall("Group"), "FrameRate"
    else:                                    # v1 : <Videos><Video>
        v = root.find("Videos")
        nodes, rate_tag = ([] if v is None else v.findall("Video")), "SamplingRate"
    for n, v in enumerate(nodes):
        grp = VideoGroup(_txt(v, "Name") or f"Video{n + 1}", _float(v, rate_tag, 25))
        fdir = _filedir(v, exp_dir)
        for f in _files(v):
            p = resolve_path(exp_dir, _txt(f, "FileName"), fdir)
            dt = parse_tstart(_txt(f, "TStart"))
            ts = _txt(f, "TimestampFile")
            ts = resolve_path(exp_dir, ts, fdir) if ts else _timers_for(p)
            grp.files.append(VideoFile(p, (dt - t0).total_seconds() if t0 else 0.0,
                                       _float(f, "Duration") / 1000, dt, ts))
        grp.files.sort(key=lambda x: x.start)
        rec.videos.append(grp)


# ---------------------------------------------------------------------------
# Écriture v2
# ---------------------------------------------------------------------------
def _sub(parent, tag, text=None):
    e = ET.SubElement(parent, tag)
    if text is not None:
        e.text = str(text)
    return e


def _fmt(x):
    return f"{x:.10g}"


def _common_dir(paths: list[str], exp_dir: str) -> str:
    dirs = [os.path.dirname(p) for p in paths]
    if not dirs:
        return exp_dir
    try:
        return os.path.commonpath(dirs)
    except ValueError:          # lecteurs différents
        return exp_dir


def _write_files(parent, files, exp_dir, default_dir=""):
    """<Files><FileDir>…</FileDir><File>…</File></Files>

    files : dicts {FileName (relatif au .exp ou absolu), TStart, Duration}.
    FileDir = dossier commun des fichiers, relatif au .exp quand c'est possible
    (sinon absolu / UNC) ; FileName est alors relatif à FileDir.
    Renvoie (élément Files, dossier absolu)."""
    fs = _sub(parent, "Files")
    abs_paths = [os.path.normpath(os.path.join(exp_dir, f["FileName"])) for f in files]
    fdir = _common_dir(abs_paths, exp_dir) if files else os.path.join(exp_dir, default_dir)
    _sub(fs, "FileDir", _rel(fdir, exp_dir) if files or default_dir else ".")
    for f, ap in zip(files, abs_paths):
        fe = _sub(fs, "File")
        _sub(fe, "FileName", _rel(ap, fdir))
        _sub(fe, "TStart", f["TStart"])
        _sub(fe, "Duration", int(round(f.get("Duration", 0))))
    return fs, fdir


def _write_channels(parent, channels):
    cs = _sub(parent, "Channels")
    for c in channels:
        ce = _sub(cs, "Channel")
        _sub(ce, "Name", c["Name"])
        _sub(ce, "Unit", c.get("Unit", ""))
        _sub(ce, "Offset", _fmt(c.get("Offset", 0)))
        _sub(ce, "Gain", _fmt(c.get("Gain", 1)))
        _sub(ce, "AcquisitionRangeMax", _fmt(c.get("AcquisitionRangeMax", 1)))
        _sub(ce, "AdcZero", _fmt(c.get("AdcZero", 0)))
    return cs


def _write_states(parent, states):
    st = _sub(parent, "Statuses")
    for s in states:
        se = _sub(st, "Status")
        _sub(se, "Level", s.code)
        _sub(se, "Label", s.label)
        _sub(se, "Key", s.key)
        _sub(se, "Color", s.color)
        if s.description:
            _sub(se, "Description", s.description)
        if s.category:
            _sub(se, "Category", s.category)


def _rel(path, exp_dir):
    try:
        return os.path.relpath(path, exp_dir)
    except ValueError:          # autre lecteur
        return path


def _write_tracks(root, tracks, exp_dir):
    tn = _sub(root, "ScoringTracks")
    for t in tracks:
        te = _sub(tn, "Track")
        _sub(te, "Name", t.name)
        _sub(te, "Type", t.kind)
        if isinstance(t, EpochTrack):
            _sub(te, "SamplingRate", _fmt(t.rate))
            _sub(te, "EpochDuration", _fmt(t.epoch))
            _sub(te, "DataType", t.dtype)
            _sub(te, "DefaultCode", t.default)
            _write_files(te, [{"FileName": _rel(f.path, exp_dir), "TStart": format_tstart(f.tstart),
                               "Duration": f.n / t.rate * 1000} for f in t.files], exp_dir, DIR_EVENTS)
        else:
            if isinstance(t, EventTrack):
                _sub(te, "AllowOverlap", "true" if t.allow_overlap else "false")
                _sub(te, "Display", t.display)          # all | channel (sur la voie) | band (bandeau en haut)
                if t.save_path and t.path.lower().endswith(".mat"):
                    _sub(te, "SaveFile", _rel(t.save_path, exp_dir))   # TSV écrit si la piste .mat est modifiée
            files = []
            if t.path:
                files.append({"FileName": _rel(t.path, exp_dir),
                              "TStart": format_tstart(t.origin_dt) if t.origin_dt else "", "Duration": 0})
            _write_files(te, files, exp_dir, DIR_EVENTS)
        _write_states(te, t.states)


def _write_videos(root, videos, exp_dir):
    vn = _sub(root, "VideoGroups")
    for v in videos or []:
        ve = _sub(vn, "Group")
        _sub(ve, "Name", v.name)
        _sub(ve, "FrameRate", _fmt(v.fps))
        fs, fdir = _write_files(ve, [{"FileName": _rel(f.path, exp_dir), "TStart": format_tstart(f.start_dt),
                                      "Duration": f.duration * 1000} for f in v.files if f.start_dt],
                                exp_dir, DIR_VIDEO)
        for fe, f in zip(fs.findall("File"), [f for f in v.files if f.start_dt]):
            if f.timestamps:
                _sub(fe, "TimestampFile", _rel(f.timestamps, fdir))


def write_exp_v2(path: str, groups: list[dict], name: str = "", tracks=None, videos=None, gps=None,
                 stimulation_channel="0", config_file: str = ""):
    """Écrit un .exp v2.

    groups : liste de dict {Name, SamplingRate, AcquisitionType, NbChan,
             HeaderOffset, Files:[{FileName,TStart,Duration(ms)}],
             Channels:[{Name, Unit, Offset, Gain, AcquisitionRangeMax, AdcZero, Enable}]}
    tracks : liste d'EpochTrack / EventTrack (chemins absolus, réécrits en relatif)
    """
    exp_dir = os.path.dirname(os.path.abspath(path))
    root = ET.Element("Animal")
    _sub(root, "FormatVersion", 2)
    _sub(root, "Name", name)

    ag = _sub(root, "AcquisitionGroups")
    for g in groups:
        ge = _sub(ag, "Group")
        _sub(ge, "Name", g["Name"])
        _sub(ge, "SamplingRate", _fmt(g["SamplingRate"]))
        _sub(ge, "AcquisitionType", g["AcquisitionType"])
        _sub(ge, "NbChan", g.get("NbChan", len(g["Channels"])))
        _sub(ge, "HeaderOffset", g.get("HeaderOffset", 0))
        _write_files(ge, g["Files"], exp_dir, DIR_BIN)
        _write_channels(ge, g["Channels"])

    _write_tracks(root, tracks or [], exp_dir)
    _write_videos(root, videos, exp_dir)
    _write_gps(root, gps, exp_dir)
    _sub(root, "StimulationChannelId", stimulation_channel)
    if config_file:                         # configuration d'acquisition d'origine (.cfg), laissée en place
        _sub(root, "ConfigFile", _rel(os.path.abspath(config_file), exp_dir))

    ET.indent(root, space="   ")
    tmp = path + ".tmp"
    ET.ElementTree(root).write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, path)


def groups_from_recording(rec: Recording, exp_dir: str) -> list[dict]:
    """Sérialise les BinGroup d'un enregistrement (pour save_exp)."""
    out = []
    for g in rec.groups:
        if not isinstance(g, BinGroup):
            raise TypeError(f"Groupe {g.name} : seuls les .bin peuvent être décrits dans un .exp")
        files = []
        for s in g.segments:
            dt = getattr(s, "tstart", None) or rec.start + timedelta(seconds=s.start_sample / g.fs)
            files.append({"FileName": _rel(s.path, exp_dir), "TStart": format_tstart(dt),
                          "Duration": s.n_samples / g.fs * 1000})
        chans = []
        by_index = {c.index: c for c in g.channels}
        for i in range(g.n_chan):          # toutes les colonnes du .bin, dans l'ordre
            c = by_index.get(i)
            if c is None:
                chans.append({"Name": f"Ch{i + 1}"})
                continue
            m = getattr(c, "meta", {})
            chans.append({"Name": c.name, "Unit": c.unit,
                          "Offset": m.get("offset", 0), "Gain": m.get("gain", 1),
                          "AcquisitionRangeMax": m.get("range", 1), "AdcZero": m.get("adc_zero", 0)})
        out.append({"Name": g.name, "SamplingRate": g.fs, "AcquisitionType": g.dtype,
                    "NbChan": g.n_chan, "HeaderOffset": g.header_offset, "Files": files, "Channels": chans})
    return out


def save_exp(rec: Recording, path: str | None = None, save_tracks: bool = True):
    """(Ré)écrit l'enregistrement en .exp v2 (un v1 ouvert est converti en v2)."""
    path = os.path.abspath(path or rec.path)
    exp_dir = os.path.dirname(path)
    if save_tracks:
        for t in rec.tracks:
            if t.dirty or (isinstance(t, EpochTrack) and t.files and not all(os.path.isfile(f.path) for f in t.files)) \
                    or (not isinstance(t, EpochTrack) and t.path and not os.path.isfile(t.path)):
                t.save()
    write_exp_v2(path, groups_from_recording(rec, exp_dir), name=rec.meta.get("name", ""),
                 tracks=rec.tracks, videos=rec.videos, gps=getattr(rec, "gps", []),
                 stimulation_channel=rec.meta.get("stimulation_channel", "0"),
                 config_file=rec.meta.get("config_file", ""))
    rec.path = path


# ---------------------------------------------------------------------------
# Création de pistes
# ---------------------------------------------------------------------------
def unique_path(path: str) -> str:
    """Ne jamais écraser un fichier existant : ajoute _2, _3... si besoin."""
    if not os.path.exists(path):
        return path
    ext = next((e for e in (".events.tsv", ".markers.tsv") if path.endswith(e)), os.path.splitext(path)[1])
    base = path[:-len(ext)] if ext else path
    k = 2
    while os.path.exists(f"{base}_{k}{ext}"):
        k += 1
    return f"{base}_{k}{ext}"


def track_basename(rec: Recording, track_name: str) -> str:
    stem = os.path.splitext(os.path.basename(rec.path))[0]
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in track_name)
    return f"{stem}_{safe}"


def new_epoch_track(rec: Recording, name: str, states, epoch=30.0, rate=1.0, default=0,
                    per_file: bool = True) -> EpochTrack:
    """Nouvelle piste discrète. per_file=True : un fichier par .bin du premier
    groupe (comme SlipAnalysis), sinon un seul fichier pour tout l'enregistrement.
    Chaque fichier débute au premier multiple de l'époque (grille ancrée à minuit)."""
    tr = EpochTrack(name, states, epoch=epoch, rate=rate, default=default)
    exp_dir = os.path.join(os.path.dirname(rec.path), DIR_EVENTS)      # hypnogrammes aussi dans Events/
    base = track_basename(rec, name)
    stem, k = base, 2
    while any(os.path.exists(os.path.join(exp_dir, base + x)) for x in (".H", "_001.H")):
        base, k = f"{stem}_v{k}", k + 1                               # ne jamais écraser un .H existant
    g = rec.groups[0]
    spans = []
    if per_file and len(g.segments) > 1:
        for s in g.segments:
            a = rec.start + timedelta(seconds=s.start_sample / g.fs)
            spans.append((a, a + timedelta(seconds=s.n_samples / g.fs)))
    else:
        spans.append((rec.start, rec.start + timedelta(seconds=rec.duration)))
    for k, (a, b) in enumerate(spans):
        suffix = f"_{k + 1:03d}" if len(spans) > 1 else ""
        tr.add_file_for_span(os.path.join(exp_dir, f"{base}{suffix}.H"), rec.start, a, b)
    rec.tracks.append(tr)
    return tr


def new_event_track(rec: Recording, name: str, states, allow_overlap=True) -> EventTrack:
    tr = EventTrack(name, states, allow_overlap=allow_overlap)
    tr.path = unique_path(os.path.join(os.path.dirname(rec.path), DIR_EVENTS,
                                       track_basename(rec, name) + ".events.tsv"))
    tr.origin, tr.origin_dt = 0.0, rec.start
    tr.dirty = True
    rec.tracks.append(tr)
    return tr


EVENT_COLORS = ["#ff9e64", "#2ac3de", "#bb9af7", "#9ece6a", "#f7768e", "#e0af68", "#7dcfff", "#c0caf5"]


def import_mat_events(rec: Recording, path: str, name: str, display="channel", labels=None) -> EventTrack:
    """Événements d'un .mat SlipAnalysis convertis en piste PySleep : un état par
    type (libellé = voie(s) du type par défaut), enregistrée aussitôt en TSV PySleep
    dans Events/ (le .mat n'est pas modifié ; il est noté comme source)."""
    from .matevents import read_mat_events
    chans = [c.name for g in rec.groups for c in g.channels]
    info = read_mat_events(path, chans)
    states = []
    for k, (t, ch) in enumerate(sorted(info.types.items())):
        lab = (labels or {}).get(t) or (f"{name} {ch}" if ch else f"{name} {t}")
        states.append(State(t, lab, "", EVENT_COLORS[k % len(EVENT_COLORS)]))
    tr = EventTrack(name, states, allow_overlap=True, display=display)
    tr.load_file(os.path.abspath(path), 0.0, rec.start, chans)
    tr.source = os.path.abspath(path)
    tr.path = unique_path(os.path.join(os.path.dirname(rec.path), DIR_EVENTS, track_basename(rec, name) + ".events.tsv"))
    tr.save_path = ""
    tr.dirty = True
    tr.save()
    rec.tracks.append(tr)
    rec._tracks_meta_changed = True
    return tr


def new_marker_track(rec: Recording, name: str, states, path: str | None = None) -> MarkerTrack:
    """Piste d'événements discrets. `path` : pointer vers un TSV existant
    (ex. stimulations exportées par le système d'acquisition)."""
    tr = MarkerTrack(name, states)
    if path and os.path.isfile(path):
        tr.load_file(path, 0.0, rec.start)
    else:
        tr.path = path or unique_path(os.path.join(os.path.dirname(rec.path), DIR_EVENTS,
                                                   track_basename(rec, name) + ".markers.tsv"))
        tr.origin, tr.origin_dt = 0.0, rec.start
        tr.dirty = True
    rec.tracks.append(tr)
    return tr


# ---------------------------------------------------------------------------
# Import d'un hypnogramme d'un autre .exp (ancien .H)
# ---------------------------------------------------------------------------
_DATE_SUFFIX = re.compile(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:-\d+)?\.[^.]+)$", re.I)


def _find_hypno_file(exp_dir: str, name: str, fdir: str, animal: str) -> str:
    """Comme resolve_path, puis repli : SlipAnalysis renommait souvent les .H
    (<animal>_<date>.H dans Hypno_<animal>/) sans mettre le .exp à jour ; on
    cherche alors un fichier qui finit par la même date."""
    p = resolve_path(exp_dir, name, fdir)
    if os.path.isfile(p):
        return p
    m = _DATE_SUFFIX.search(os.path.basename(name.replace("\\", "/")))
    if not m:
        return p
    suffix = m.group(1).lower()
    preferred = os.path.join(exp_dir, f"Hypno_{animal}") if animal else ""
    if preferred and os.path.isdir(preferred):
        for f in sorted(os.listdir(preferred)):
            if f.lower().endswith(suffix):
                return os.path.join(preferred, f)
    for r, _dirs, files in os.walk(exp_dir):
        for f in sorted(files):
            if f.lower().endswith(suffix):
                return os.path.join(r, f)
    return p


@dataclass
class HypnoSource:
    """Hypnogramme lu dans un .exp (v1 <Hypnogram> ou piste Epoch v2)."""
    name: str
    states: list
    epoch: float
    rate: float
    dtype: str
    files: list                         # [(chemin, TStart absolu, existe)]


def read_hypnograms(path: str) -> list[HypnoSource]:
    """Hypnogrammes (pistes discrètes) décrits par un .exp, sans ouvrir les .bin."""
    path = os.path.abspath(path)
    exp_dir = os.path.dirname(path)
    root = ET.parse(path).getroot()
    animal = _txt(root, "Name")
    out = []
    st_node = root.find("ScoringTracks")
    if st_node is not None:
        for tn in st_node.findall("Track"):
            if _txt(tn, "Type", "Epoch").lower() != "epoch":
                continue
            fdir = _filedir(tn, exp_dir)
            files = []
            for f in _files(tn):
                p = _find_hypno_file(exp_dir, _txt(f, "FileName"), fdir, animal)
                files.append((p, parse_tstart(_txt(f, "TStart")), os.path.isfile(p)))
            out.append(HypnoSource(_txt(tn, "Name", "Hypnogram"), _states(tn), _float(tn, "EpochDuration", 30),
                                   _float(tn, "SamplingRate", 1), _txt(tn, "DataType", "int16"), files))
    hyp = root.find("Hypnogram")
    if hyp is not None:
        sr = _float(hyp, "SamplingRate", 0.2)
        fdir = _filedir(hyp, exp_dir)
        files = []
        for f in _files(hyp):
            p = _find_hypno_file(exp_dir, _txt(f, "FileName"), fdir, animal)
            files.append((p, parse_tstart(_txt(f, "TStart")), os.path.isfile(p)))
        # .H historiques : 1 valeur/s, uint16 (MATLAB) ; SamplingRate = 1/époque
        out.append(HypnoSource(animal or "Hypnogram", _states(hyp), round(1 / sr) if sr > 0 else 5,
                               1.0, "uint16", files))
    return out


def import_hypnogram(rec: Recording, src: HypnoSource, name: str, states=None, epoch: float | None = None):
    """Crée dans `rec` une nouvelle piste d'époques `name` (fichiers neufs dans
    Events/, les anciens .H ne sont jamais modifiés) et y recopie les valeurs de
    `src` placées selon leur heure absolue. Les codes présents dans les données
    mais absents de la liste d'états y sont ajoutés.

    Renvoie (piste, nb de valeurs recopiées, codes ajoutés)."""
    import numpy as np
    states = list(states if states is not None else src.states)
    tr = new_epoch_track(rec, name, states, epoch=epoch or src.epoch, rate=src.rate)
    tr.ensure_covers(rec.duration)
    dt = np.dtype(normalize_dtype(src.dtype) if src.dtype else "uint16").newbyteorder("<")
    copied, seen = 0, set()
    for p, tstart, ok in src.files:
        if not ok:
            continue
        v = np.fromfile(p, dtype=dt).astype(tr.dtype)
        i = int(round(((tstart - rec.start).total_seconds() - tr.origin) * tr.rate))
        a, b = max(0, i), min(len(tr.values), i + len(v))
        if b > a:
            chunk = v[a - i:b - i]
            tr.values[a:b] = chunk
            copied += b - a
            seen.update(np.unique(chunk).tolist())
    known = {s.code for s in tr.states}
    added = sorted(c for c in seen if c not in known)
    for c in added:
        tr.states.append(State(int(c), f"Code {c}", "", "#808080"))
    tr.states.sort(key=lambda s: s.code)
    tr.dirty = True
    return tr, copied, added


# ---------------------------------------------------------------------------
# Modification des informations d'un enregistrement (Fichier > Informations)
# ---------------------------------------------------------------------------
def edit_recording(rec: Recording, offset_h: float | None = None, shift_s: float = 0.0, name: str | None = None,
                   group_names=None, group_fs=None, channel_names=None, channel_units=None) -> dict:
    """Modifie en mémoire, avant save_exp (aucun fichier de données touché) :
      offset_h : nouveau décalage UTC des heures (l'heure affichée ne change pas, seul
                 le fuseau change : 12:00+01:00 -> 12:00-03:00) ;
      shift_s  : décalage d'horloge appliqué à toutes les heures (correction d'horloge) ;
      group_names / group_fs : listes alignées sur rec.groups ;
      channel_names / channel_units : par groupe, listes alignées sur ses voies.
    Renvoie {ancienne clé "Groupe/Voie": nouvelle clé} des voies renommées."""
    from datetime import timezone

    def f(dt):
        if dt is None:
            return None
        dt = localize(dt)
        if offset_h is not None:
            dt = dt.replace(tzinfo=timezone(timedelta(hours=float(offset_h))))
        return dt + timedelta(seconds=float(shift_s or 0.0))

    old_start = rec.start
    if offset_h is not None or shift_s:
        for g in rec.groups:
            for s in getattr(g, "segments", []):
                ts = getattr(s, "tstart", None) or (old_start + timedelta(seconds=s.start_sample / g.fs))
                s.tstart = f(ts)
        for t in rec.tracks:
            if isinstance(t, EpochTrack):
                for tf in t.files:
                    tf.tstart = f(tf.tstart)
            elif getattr(t, "origin_dt", None) is not None:
                t.origin_dt = f(t.origin_dt)
        for v in rec.videos:
            for vf in v.files:
                vf.start_dt = f(vf.start_dt)
        rec.start = f(rec.start)
    if name is not None:
        rec.meta["name"] = name
    keymap = {}
    for gi, g in enumerate(rec.groups):
        old_keys = {id(c): f"{g.name}/{c.name}" for c in g.channels}
        if group_names and gi < len(group_names) and group_names[gi]:
            g.name = group_names[gi]
        if group_fs and gi < len(group_fs) and group_fs[gi] and group_fs[gi] > 0:
            g.fs = float(group_fs[gi])
        for ci, c in enumerate(g.channels):
            if channel_names and gi < len(channel_names) and ci < len(channel_names[gi]) and channel_names[gi][ci]:
                c.name = channel_names[gi][ci]
            if channel_units and gi < len(channel_units) and ci < len(channel_units[gi]):
                c.unit = channel_units[gi][ci]
            new = f"{g.name}/{c.name}"
            if new != old_keys[id(c)]:
                keymap[old_keys[id(c)]] = new
    rec._tracks_meta_changed = True
    return keymap


def rename_keys_in_session(session: dict, keymap: dict) -> dict:
    """Remplace les clés de voies ("Groupe/Voie") dans une vue mémorisée (.pysleep.json)."""
    def walk(o):
        if isinstance(o, dict):
            return {k: (keymap.get(v, v) if k == "key" and isinstance(v, str) else walk(v)) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x) for x in o]
        return o
    return walk(session) if keymap else session


def convert_to_v2(path: str, out: str | None = None) -> str:
    """Convertit un ancien .exp (v1) en v2, avec son scorage (les .H existants sont
    réutilisés tels quels, aucun fichier de données n'est modifié). L'original est
    conservé ; le résultat est <nom>_v2.exp par défaut."""
    rec = load_exp(path)
    out = out or os.path.splitext(path)[0] + "_v2.exp"
    save_exp(rec, out, save_tracks=False)
    return out
