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
DIR_SCORING = "Scoring"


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
                 argb_to_hex(_txt(s, "Color", "0"))) for s in st.findall("Status")]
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
                tr = EventTrack(name, _states(tn), allow_overlap=_bool(tn, "AllowOverlap")) \
                    if kind == "event" else MarkerTrack(name, _states(tn))
                if files:
                    p, dt = files[0]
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
        p = resolve_path(exp_dir, _txt(f, "FileName"), fdir)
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
    return rec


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
                               "Duration": f.n / t.rate * 1000} for f in t.files], exp_dir, DIR_SCORING)
        else:
            if isinstance(t, EventTrack):
                _sub(te, "AllowOverlap", "true" if t.allow_overlap else "false")
            files = []
            if t.path:
                files.append({"FileName": _rel(t.path, exp_dir),
                              "TStart": format_tstart(t.origin_dt) if t.origin_dt else "", "Duration": 0})
            _write_files(te, files, exp_dir, DIR_SCORING)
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


def write_exp_v2(path: str, groups: list[dict], name: str = "", tracks=None, videos=None,
                 stimulation_channel="0"):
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
    _sub(root, "StimulationChannelId", stimulation_channel)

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
                 tracks=rec.tracks, videos=rec.videos,
                 stimulation_channel=rec.meta.get("stimulation_channel", "0"))
    rec.path = path


# ---------------------------------------------------------------------------
# Création de pistes
# ---------------------------------------------------------------------------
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
    exp_dir = os.path.join(os.path.dirname(rec.path), DIR_SCORING)
    base = track_basename(rec, name)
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
    tr.path = os.path.join(os.path.dirname(rec.path), DIR_SCORING, track_basename(rec, name) + ".events.tsv")
    tr.origin, tr.origin_dt = 0.0, rec.start
    tr.dirty = True
    rec.tracks.append(tr)
    return tr


def new_marker_track(rec: Recording, name: str, states, path: str | None = None) -> MarkerTrack:
    """Piste d'événements discrets. `path` : pointer vers un TSV existant
    (ex. stimulations exportées par le système d'acquisition)."""
    tr = MarkerTrack(name, states)
    if path and os.path.isfile(path):
        tr.load_file(path, 0.0, rec.start)
    else:
        tr.path = path or os.path.join(os.path.dirname(rec.path), DIR_SCORING,
                                       track_basename(rec, name) + ".markers.tsv")
        tr.origin, tr.origin_dt = 0.0, rec.start
        tr.dirty = True
    rec.tracks.append(tr)
    return tr


def convert_to_v2(path: str, out: str | None = None) -> str:
    """Convertit un ancien .exp (v1) en v2, avec son scorage (les .H existants sont
    réutilisés tels quels, aucun fichier de données n'est modifié). L'original est
    conservé ; le résultat est <nom>_v2.exp par défaut."""
    rec = load_exp(path)
    out = out or os.path.splitext(path)[0] + "_v2.exp"
    save_exp(rec, out, save_tracks=False)
    return out
