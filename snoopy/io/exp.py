"""Lecture / écriture des fichiers .exp (XML SlipAnalysis).

Le .exp décrit seulement les données ENREGISTRÉES ; le scorage (hypnogrammes,
événements, marqueurs) est dans Events/, chaque piste se décrivant elle-même, et
l'affichage / l'analyse dans <nom>.pysleep.

v3 (écrit) : <FormatVersion>3</FormatVersion>
    <AcquisitionGroups>  : un <Group> par groupe (format, fréquence, type, fichiers, voies)
    <VideoGroups>        : un <Group> par caméra (Top, Bottom...), filmant
                           éventuellement en même temps ; chaque <File> a
                           son TStart et un <TimestampFile> optionnel.
    <GpsTracks>          : traces GPS (CSV lus sur place).
v2 (lu) : comme v3 avec en plus <ScoringTracks> (pistes et leurs états) ; migré en v3
    à l'enregistrement suivant (pistes réécrites dans Events/, copie .v2.bak).
v1 (lu) : un bloc <Acquisition> (une seule fréquence) et un bloc <Hypnogram>.
Dates : ISO 8601 avec millisecondes et décalage GMT (2026-10-25T11:09:00.880+01:00).

Conversion d'une voie (identique à ADC2Real.m, généralisée) :
    phys = ((ADC - AdcZero) * AcquisitionRangeMax / 2**bits - Offset) / Gain
AcquisitionRangeMax est la plage totale (crête à crête) ; AdcZero vaut 0 par
défaut (cas historique).
"""
from __future__ import annotations

import math
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .base import Channel, Recording
from .binfile import BYTES, BinGroup, adc_bits, normalize_dtype
from ..scoring.tracks import (TRACK_EXT, EpochTrack, EventTrack, MarkerTrack, State, discover_tracks,
                               file_kind, signature)

FORMAT_VERSION = 3
GROUP_FORMATS = ("bin",)        # lecteurs des groupes d'acquisition (son, EDF... à venir)


# Sous-dossiers par défaut (relatifs au .exp) ; chaque bloc <Files> peut en
# indiquer un autre via <FileDir> (relatif, absolu ou UNC).
DIR_BIN = "Bin"
DIR_VIDEO = "Video"
DIR_SCORING = "Scoring"        # ancien dossier (pistes créées avant Events/ : toujours lues)
DIR_EVENTS = "Events"          # pistes de scorage créées / importées : hypnogrammes (.H), événements et
                               # marqueurs (TSV SnooPy), dans un dossier Events sous le .exp


# ---------------------------------------------------------------------------
# Vidéos : groupes (une caméra = un groupe), comme les groupes d'acquisition.
# Plusieurs groupes peuvent filmer en même temps (ex. Top / Bottom).
# ---------------------------------------------------------------------------
@dataclass
class VideoFile:
    path: str
    start: float                    # s, relatif au début de l'enregistrement
    duration: float                 # s
    start_dt: datetime | None = None  # heure d'ORIGINE (TStart, ou 1re date du fichier d'horodatage)
    timestamps: str = ""            # fichier d'horodatage par image (_Timers.txt...), optionnel
    shift: float = 0.0              # recalage propre au fichier (s)
    scale: float = 1.0              # étirement (correction de dérive) : t signal = début + t vidéo × scale

    @property
    def span(self) -> float:
        """Durée occupée sur la ligne de temps de l'enregistrement (étirement compris)."""
        return max(self.duration, 0.0) * self.scale


@dataclass
class VideoGroup:
    name: str
    fps: float                      # fréquence nominale (si pas d'horodatage)
    files: list[VideoFile] = field(default_factory=list)
    shift: float = 0.0              # recalage de la caméra (s) ; 0 = position d'origine
    locked: bool = True
    link: str = ""                  # sources de même lien : recalées ensemble (voir core/timesync.py)

    def overlaps(self) -> list[tuple[float, float]]:
        out, end = [], None
        for f in sorted(self.files, key=lambda f: f.start):
            a, b = f.start, f.start + f.span
            if end is not None and a < end:
                out.append((a, min(b, end)))
            end = b if end is None else max(end, b)
        return out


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
        v = float(t.replace(",", "."))
    except ValueError:
        return default
    return v if math.isfinite(v) else default     # NaN / Inf (SlipAnalysis : vidéo illisible) = absent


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


def parse_utc_offset(s: str):
    """« +01:00 », « -3 », « UTC+5:30 », « 2 » -> heures (float) ; None si vide / illisible."""
    s = (s or "").strip().upper().replace("UTC", "").replace("GMT", "").strip()
    if not s:
        return None
    sign = -1.0 if s.startswith("-") else 1.0
    s = s.lstrip("+-").strip()
    try:
        if ":" in s:
            h, m = s.split(":", 1)
            return sign * (int(h) + int(m) / 60)
        return sign * float(s)
    except ValueError:
        return None


def format_utc_offset(dt_or_hours) -> str:
    """Décalage UTC « +01:00 »."""
    if isinstance(dt_or_hours, datetime):
        off = localize(dt_or_hours).utcoffset()
        hours = off.total_seconds() / 3600 if off is not None else 0.0
    else:
        hours = float(dt_or_hours)
    m = int(round(abs(hours) * 60))
    return f"{'-' if hours < 0 else '+'}{m // 60:02d}:{m % 60:02d}"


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


def converted_path(path: str) -> str:
    """Nom proposé pour la version convertie d'un ancien .exp : MÊME DOSSIER que l'original,
    <nom>_v2.exp ; un fichier sans nom (« .exp ») prend le nom de son dossier."""
    folder = os.path.dirname(os.path.abspath(path))
    stem = os.path.basename(path)
    if stem.lower().endswith(".exp"):
        stem = stem[:-4]
    if not stem.strip(" ."):
        stem = os.path.basename(folder) or "recording"
    return os.path.join(folder, f"{stem}_v2.exp")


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


def _group_timing(node) -> dict:
    """Recalage d'un groupe lu dans le .exp : décalage, dérive (TimeScale, TimeAnchor,
    ScaleGaps), lien de synchronisation (voir snoopy.core.timesync)."""
    a = _txt(node, "TimeAnchor") if node is not None else ""
    return {"shift": _float(node, "TimeShift", 0.0) if node is not None else 0.0,
            "scale": (_float(node, "TimeScale", 1.0) or 1.0) if node is not None else 1.0,
            "anchor": parse_tstart(a) if a else None,
            "scale_gaps": _bool(node, "ScaleGaps", True) if node is not None else True}


def _file_start(tm: dict, dt, file_shift: float):
    """Heure corrigée du début d'un fichier (heure d'origine dt + son propre décalage)."""
    from ..core.timesync import corrected
    o = dt + timedelta(seconds=file_shift)
    return corrected(o, tm["shift"], tm["scale"], tm["anchor"], tm["scale_gaps"], o)


def _add_group_files(group, node, exp_dir, t0):
    fdir = _filedir(node, exp_dir)
    tm = _group_timing(node)
    for f in _files(node):
        path = resolve_path(exp_dir, _txt(f, "FileName"), fdir)
        dt = parse_tstart(_txt(f, "TStart"))
        fs_ = _float(f, "TimeShift", 0.0)
        start = round((_file_start(tm, dt, fs_) - t0).total_seconds() * group.fs)
        tf = _txt(f, "TimeFile")
        tpath = resolve_path(exp_dir, tf, fdir) if tf else ""
        if tf and not os.path.isfile(tpath):
            print(f"[exp] fichier de temps introuvable : {tpath}")
            continue
        if os.path.isfile(path):
            seg = group.add_file(path, start, tpath)
            seg.tstart, seg.shift = dt, fs_
        else:
            print(f"[exp] fichier introuvable : {path}")


def _all_starts(root):
    out = []
    v2 = root.find("AcquisitionGroups")
    nodes = v2.findall("Group") if v2 is not None else [root.find("Acquisition")]
    for g in nodes:
        tm = _group_timing(g)
        for f in _files(g):
            try:
                out.append(_file_start(tm, parse_tstart(_txt(f, "TStart")), _float(f, "TimeShift", 0.0)))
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
    import uuid
    rec.meta = {"format": f"exp v{version}", "version": version, "name": _txt(root, "Name"),
                "id": _txt(root, "Id") or uuid.uuid4().hex}      # identifiant : propriétaire des pistes
    cfg = _txt(root, "ConfigFile") or _txt(root.find("Hypnogram"), "ConfigFile")
    if cfg:
        cfg = cfg.replace("\\", os.sep).replace("/", os.sep)
        rec.meta["config_file"] = os.path.normpath(cfg if os.path.isabs(cfg) else os.path.join(exp_dir, cfg))

    groups_node = root.find("AcquisitionGroups")
    if groups_node is not None:
        for gn in groups_node.findall("Group"):
            if not _bool(gn, "Enable"):
                continue
            fmt = (_txt(gn, "Format", "bin") or "bin").lower()
            if fmt not in GROUP_FORMATS:
                raise ValueError(f"Groupe {_txt(gn, 'Name')} : format « {fmt} » non pris en charge par cette version")
            chs = gn.find("Channels")
            ch_nodes = chs.findall("Channel") if chs is not None else []
            n_chan = int(_float(gn, "NbChan", len(ch_nodes)) or len(ch_nodes))
            tm = _group_timing(gn)
            fs_nom = _float(gn, "SamplingRate")
            g = BinGroup(_txt(gn, "Name", f"G{len(rec.groups) + 1}"), fs_nom / tm["scale"],
                         n_chan, normalize_dtype(_txt(gn, "AcquisitionType", "int16")),
                         int(_float(gn, "HeaderOffset", 0)))
            g.shift, g.locked = tm["shift"], _bool(gn, "Locked", True)
            g.fs_nominal, g.scale, g.anchor, g.scale_gaps = fs_nom, tm["scale"], tm["anchor"], tm["scale_gaps"]
            g.link = _txt(gn, "SyncLink", "")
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

    if version < 3:
        _load_tracks(root, exp_dir, t0, rec)          # anciens .exp : pistes listées dans le fichier
    _load_videos(root, exp_dir, t0, rec)
    # <UtcOffset> : fuseau de toutes les heures de l'enregistrement. Modifié à la main, il
    # change le fuseau sans changer les heures affichées (comme Fichier > Informations).
    utc = parse_utc_offset(_txt(root, "UtcOffset"))
    if utc is not None:
        rec.meta["utc_offset"] = utc
        cur = localize(rec.start).utcoffset()
        if cur is None or abs(cur.total_seconds() / 3600 - utc) > 1e-9:
            edit_recording(rec, offset_h=utc)
    if version >= 3:
        attach_tracks(rec, tz_hours=utc)             # v3 : pistes auto-descriptives de Events/
    for t in rec.tracks:
        t._sig = signature(t)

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
        tm = _group_timing(tn)
        g.shift, g.scale, g.anchor = tm["shift"], tm["scale"], tm["anchor"]
        g.locked = _bool(tn, "Locked", True)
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
        if getattr(g, "shift", 0.0):
            _sub(te, "TimeShift", _fmt(round(g.shift, 6)))
        if getattr(g, "scale", 1.0) != 1.0:
            _sub(te, "TimeScale", repr(float(g.scale)))
            if g.anchor is not None:
                _sub(te, "TimeAnchor", format_tstart(g.anchor))
        if not getattr(g, "locked", True):
            _sub(te, "Locked", "false")
        _write_files(te, [{"FileName": _rel(g.path, exp_dir), "TStart": ""}], exp_dir, duration=False)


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
        grp.shift, grp.locked = _float(v, "TimeShift", 0.0), _bool(v, "Locked", True)
        grp.link = _txt(v, "SyncLink", "")
        fdir = _filedir(v, exp_dir)
        for f in _files(v):
            p = resolve_path(exp_dir, _txt(f, "FileName"), fdir)
            dt = parse_tstart(_txt(f, "TStart"))
            dur = _float(f, "Duration") / 1000
            ts = _txt(f, "TimestampFile")
            ts = resolve_path(exp_dir, ts, fdir) if ts else _timers_for(p)
            if ts and os.path.isfile(ts):
                # horodatage image par image : la vidéo commence à la 1re date du fichier
                # (heure murale, fuseau de l'enregistrement), pas au TStart
                from .videotimers import timer_bounds
                b = timer_bounds(ts)
                if b is not None:
                    dt = b[0].replace(tzinfo=dt.tzinfo)
                    dur = (b[1] - b[0]).total_seconds() + 1 / max(grp.fps, 1e-3)
            else:
                ts = ""
            fsh = _float(f, "TimeShift", 0.0)
            grp.files.append(VideoFile(p, ((dt - t0).total_seconds() if t0 else 0.0) + grp.shift + fsh,
                                       dur, dt, ts, fsh, _float(f, "TimeScale", 1.0) or 1.0))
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


def _write_files(parent, files, exp_dir, default_dir="", duration=True):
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
        if f.get("TimeFile"):                    # instants des échantillons (s depuis TStart, float64)
            _sub(fe, "TimeFile", _rel(os.path.normpath(os.path.join(exp_dir, f["TimeFile"])), fdir))
        if f.get("TStart"):
            _sub(fe, "TStart", f["TStart"])
        if f.get("TimeShift"):
            _sub(fe, "TimeShift", _fmt(round(f["TimeShift"], 6)))       # recalage (s), TStart d'origine gardé
        if f.get("TimeScale", 1.0) not in (None, 1.0):
            _sub(fe, "TimeScale", _fmt(round(f["TimeScale"], 9)))      # étirement (dérive d'horloge)
        if duration:
            _sub(fe, "Duration", int(round(d)) if math.isfinite(d := float(f.get("Duration", 0) or 0)) else 0)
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
        if getattr(v, "shift", 0.0):
            _sub(ve, "TimeShift", _fmt(round(v.shift, 6)))
        if not getattr(v, "locked", True):
            _sub(ve, "Locked", "false")
        if getattr(v, "link", ""):
            _sub(ve, "SyncLink", v.link)
        fs, fdir = _write_files(ve, [{"FileName": _rel(f.path, exp_dir), "TStart": format_tstart(f.start_dt),
                                      "Duration": f.duration * 1000, "TimeShift": getattr(f, "shift", 0.0),
                                      "TimeScale": getattr(f, "scale", 1.0)}
                                     for f in v.files if f.start_dt],
                                exp_dir, DIR_VIDEO)
        for fe, f in zip(fs.findall("File"), [f for f in v.files if f.start_dt]):
            if f.timestamps:
                _sub(fe, "TimestampFile", _rel(f.timestamps, fdir))


def exp_xml(path: str, groups: list[dict], name: str = "", videos=None, gps=None, config_file: str = "",
            utc_offset: str = "", rec_id: str = "") -> bytes:
    """Contenu d'un .exp v3 : l'enregistrement seulement (aucune piste de scorage).

    groups : liste de dict {Name, SamplingRate, AcquisitionType, NbChan,
             HeaderOffset, Files:[{FileName,TStart}],
             Channels:[{Name, Unit, Offset, Gain, AcquisitionRangeMax, AdcZero}]}
    """
    exp_dir = os.path.dirname(os.path.abspath(path))
    root = ET.Element("Animal")
    _sub(root, "FormatVersion", FORMAT_VERSION)
    if rec_id:
        _sub(root, "Id", rec_id)                     # identifiant unique (pistes de Events/)
    _sub(root, "Name", name)
    if utc_offset:
        _sub(root, "UtcOffset", utc_offset)          # fuseau des heures (modifiable)

    ag = _sub(root, "AcquisitionGroups")
    for g in groups:
        ge = _sub(ag, "Group")
        _sub(ge, "Name", g["Name"])
        _sub(ge, "Format", g.get("Format", "bin"))
        if g.get("TimeShift"):
            _sub(ge, "TimeShift", _fmt(round(g["TimeShift"], 6)))      # recalage du groupe (s)
        if g.get("Locked") is False:
            _sub(ge, "Locked", "false")
        if g.get("TimeScale", 1.0) != 1.0:                              # correction de dérive
            _sub(ge, "TimeScale", repr(float(g["TimeScale"])))
            if g.get("TimeAnchor"):
                _sub(ge, "TimeAnchor", format_tstart(g["TimeAnchor"]))
            if g.get("ScaleGaps") is False:
                _sub(ge, "ScaleGaps", "false")
        if g.get("SyncLink"):
            _sub(ge, "SyncLink", g["SyncLink"])                         # groupes recalés ensemble
        _sub(ge, "SamplingRate", _fmt(g["SamplingRate"]))
        _sub(ge, "AcquisitionType", g["AcquisitionType"])
        _sub(ge, "NbChan", g.get("NbChan", len(g["Channels"])))
        _sub(ge, "HeaderOffset", g.get("HeaderOffset", 0))
        _write_files(ge, g["Files"], exp_dir, DIR_BIN, duration=False)
        _write_channels(ge, g["Channels"])

    _write_videos(root, videos, exp_dir)
    _write_gps(root, gps, exp_dir)
    if config_file:                         # configuration d'acquisition d'origine (.cfg), laissée en place
        _sub(root, "ConfigFile", _rel(os.path.abspath(config_file), exp_dir))

    ET.indent(root, space="   ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_exp(path: str, groups: list[dict], name: str = "", videos=None, gps=None, config_file: str = "",
              utc_offset: str = "", rec_id: str = "", **_ignored) -> bool:
    """Écrit le .exp v3 s'il a changé (un .exp est rarement réécrit). Renvoie True si écrit.
    utc_offset vide : déduit du premier TStart."""
    if not utc_offset:
        first = next((f.get("TStart") for g in groups for f in g.get("Files", []) if f.get("TStart")), "")
        utc_offset = format_utc_offset(parse_tstart(first)) if first else ""
    if not rec_id:                               # nouvel enregistrement : nouvel identifiant
        import uuid
        rec_id = uuid.uuid4().hex
    data = exp_xml(path, groups, name, videos, gps, config_file, utc_offset, rec_id)
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return False
    except OSError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return True


write_exp_v2 = write_exp                      # ancien nom


def groups_from_recording(rec: Recording, exp_dir: str) -> list[dict]:
    """Sérialise les BinGroup d'un enregistrement (pour save_exp)."""
    out = []
    for g in rec.groups:
        if not isinstance(g, BinGroup):
            raise TypeError(f"Groupe {g.name} : seuls les .bin peuvent être décrits dans un .exp")
        files = []
        fs_nom = getattr(g, "fs_nominal", g.fs)
        for s in g.segments:
            sh = getattr(s, "shift", 0.0) or 0.0
            dt = getattr(s, "tstart", None) or rec.start + timedelta(seconds=s.start_sample / g.fs - g.shift - sh)
            files.append({"FileName": _rel(s.path, exp_dir), "TStart": format_tstart(dt),
                          "Duration": s.n_samples / fs_nom * 1000, "TimeShift": sh}
                         | ({"TimeFile": _rel(s.time_path, exp_dir)} if getattr(s, "time_path", "") else {}))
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
        out.append({"Name": g.name, "SamplingRate": fs_nom, "AcquisitionType": g.dtype,
                    "NbChan": g.n_chan, "HeaderOffset": g.header_offset, "Files": files, "Channels": chans,
                    "TimeShift": getattr(g, "shift", 0.0), "Locked": getattr(g, "locked", True),
                    "TimeScale": getattr(g, "scale", 1.0), "TimeAnchor": getattr(g, "anchor", None),
                    "ScaleGaps": getattr(g, "scale_gaps", True), "SyncLink": getattr(g, "link", "")})
    return out


def events_dir(rec_or_path) -> str:
    p = rec_or_path if isinstance(rec_or_path, str) else rec_or_path.path
    return os.path.join(os.path.dirname(os.path.abspath(p)), DIR_EVENTS)


def read_exp_id(path: str) -> str:
    """<Id> d'un .exp existant ("" si absent ou illisible) : à garder quand on le remplace,
    sinon les pistes de Events/ (qui portent cet identifiant) ne s'y rattachent plus."""
    try:
        return _txt(ET.parse(path).getroot(), "Id") or ""
    except (OSError, ET.ParseError):
        return ""


def owner_id(rec: Recording) -> str:
    """Identifiant inscrit dans les pistes : <Id> du .exp ; EDF : son nom de fichier."""
    if not rec.meta.get("id"):
        rec.meta["id"] = "edf:" + os.path.basename(rec.path)
    return rec.meta["id"]


def attach_tracks(rec: Recording, tz_hours=None) -> list:
    """Ajoute à rec.tracks les pistes de Events/ (à côté du fichier) pas encore chargées.
    tz_hours : fuseau de l'enregistrement, appliqué aux heures des pistes (heures murales)."""
    known = [getattr(t, "path", "") for t in rec.tracks]
    chans = [c.name for g in rec.groups for c in g.channels]
    new = discover_tracks(events_dir(rec), rec.start, chans, skip=known, tz_hours=tz_hours, owner=owner_id(rec))
    for t in new:
        t._sig = signature(t)
    rec.tracks.extend(new)
    return new


def _in_dir(path: str, folder: str) -> bool:
    return bool(path) and os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(
        os.path.abspath(folder))


def make_self_describing(rec: Recording, t, folder: str | None = None) -> bool:
    """Donne à une piste son fichier SnooPy dans Events/ (migration des anciennes pistes).
    Hypnogrammes : manifeste .epochs.tsv qui référence les .H là où ils sont (rien n'est
    copié). Événements / marqueurs hors Events/, ou .mat : réécrits en TSV SnooPy dans
    Events/ (l'original, noté comme source, n'est pas modifié). Renvoie True si à écrire."""
    folder = folder or events_dir(rec)
    base = track_basename(rec, t.name)
    if isinstance(t, EpochTrack):
        if t.path and _in_dir(t.path, folder):
            return False
        t.path = unique_path(os.path.join(folder, base + TRACK_EXT["Epoch"]))
        return True
    ok = t.path and _in_dir(t.path, folder) and t.path.lower().endswith(".tsv") \
        and (file_kind(t.path) or not os.path.exists(t.path))
    if ok:
        return False
    if t.path and not t.source:
        t.source = t.path
    if isinstance(t, EventTrack):
        t.save_path = ""
    t.path = unique_path(os.path.join(folder, base + TRACK_EXT[t.kind]))
    t.dirty = True
    return True


def save_tracks(rec: Recording, folder: str | None = None) -> int:
    """Écrit les pistes modifiées (données, ou seulement leur en-tête si réglages / états
    ont changé) ; les pistes retirées sont rangées dans Events/Deleted. Renvoie le nombre."""
    folder = folder or events_dir(rec)
    n = 0
    for t in getattr(rec, "_retired", []):
        if t not in rec.tracks:
            _retire_files(t, folder)
    rec._retired = []
    owner = owner_id(rec)
    for t in rec.tracks:
        t.recording = owner
        moved = make_self_describing(rec, t, folder)
        missing = (isinstance(t, EpochTrack) and any(not os.path.isfile(f.path) for f in t.files)) \
            or (not isinstance(t, EpochTrack) and not os.path.isfile(t.path))
        sig = signature(t)
        if t.dirty or missing:
            t.save()
        elif moved or sig != getattr(t, "_sig", None):
            if isinstance(t, EpochTrack):
                t.write_manifest()
            else:
                t.save()
        else:
            continue
        t._sig = sig
        n += 1
    return n


def save_header(rec: Recording, t) -> None:
    """Réécrit une piste NON modifiée (son en-tête a changé)."""
    t.recording = owner_id(rec)
    if isinstance(t, EpochTrack) and all(os.path.isfile(f.path) for f in t.files):
        t.write_manifest()
    else:
        t.save()
    t._sig = signature(t)


def _retire_files(t, folder):
    """Piste retirée : ses fichiers de Events/ vont dans Events/Deleted (récupérables) ;
    les fichiers situés ailleurs ne sont pas touchés."""
    files = [getattr(t, "path", "")]
    if isinstance(t, EpochTrack):
        files += [f.path for f in t.files] + [getattr(t, "density_path", "")]
    dest = os.path.join(folder, "Deleted")
    for p in files:
        if p and os.path.isfile(p) and _in_dir(p, folder):
            os.makedirs(dest, exist_ok=True)
            os.replace(p, unique_path(os.path.join(dest, os.path.basename(p))))


def save_exp(rec: Recording, path: str | None = None, save_tracks: bool = True):
    """Enregistre : pistes dans Events/ (auto-descriptives), puis le .exp v3 s'il a changé.
    Un .exp v1/v2 réécrit en place est d'abord copié en <nom>.exp.v<N>.bak."""
    path = os.path.abspath(path or rec.path)
    exp_dir = os.path.dirname(path)
    if save_tracks or rec.meta.get("version", 1) < FORMAT_VERSION or path != os.path.abspath(rec.path):
        # le .exp v3 ne liste plus les pistes : un ancien .exp (ou une copie) les réécrit dans Events/
        globals()["save_tracks"](rec, os.path.join(exp_dir, DIR_EVENTS))
    old = rec.meta.get("version", FORMAT_VERSION)
    if old < FORMAT_VERSION and os.path.isfile(path):
        bak = f"{path}.v{old}.bak"
        if not os.path.exists(bak):
            import shutil
            shutil.copy2(path, bak)
    write_exp(path, groups_from_recording(rec, exp_dir), name=rec.meta.get("name", ""),
              videos=rec.videos, gps=getattr(rec, "gps", []), config_file=rec.meta.get("config_file", ""),
              utc_offset=format_utc_offset(rec.start), rec_id=rec.meta.get("id", ""))
    rec.meta["version"] = FORMAT_VERSION
    rec.meta["format"] = f"exp v{FORMAT_VERSION}"
    rec.meta["utc_offset"] = parse_utc_offset(format_utc_offset(rec.start))
    rec.path = path


# ---------------------------------------------------------------------------
# Création de pistes
# ---------------------------------------------------------------------------
def unique_path(path: str) -> str:
    """Ne jamais écraser un fichier existant : ajoute _2, _3... si besoin."""
    if not os.path.exists(path):
        return path
    ext = next((e for e in TRACK_EXT.values() if path.endswith(e)), os.path.splitext(path)[1])
    base = path[:-len(ext)] if ext else path
    k = 2
    while os.path.exists(f"{base}_{k}{ext}"):
        k += 1
    return f"{base}_{k}{ext}"


def track_basename(rec: Recording, track_name: str) -> str:
    stem = os.path.splitext(os.path.basename(rec.path))[0]
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in track_name)
    return f"{stem}_{safe}"


def h_stamp(dt) -> str:
    """Heure dans le nom d'un .H, au format des .bin : 2026-01-01_00-00-00-000."""
    return dt.strftime("%Y-%m-%d_%H-%M-%S-") + f"{dt.microsecond // 1000:03d}"


def h_file_name(track_name: str, span_start, epoch: float, folder: str, used=(), aligned: bool = True) -> str:
    """Chemin d'un nouveau .H : <nom de la piste>_<heure de sa PREMIÈRE ÉPOQUE>.H — premier
    multiple de l'époque à partir du début du .bin (grille ancrée à minuit), donc le vrai
    début du .H. Jamais un fichier existant ni déjà utilisé (sinon <nom>_v2_…, _v3_…)."""
    from ..scoring.tracks import aligned_start
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in track_name)
    stamp = h_stamp(aligned_start(span_start, epoch) if aligned else span_start)   # aligned=False : span_start = 1re époque
    used = {os.path.normcase(u) for u in used}
    prefix, k = safe, 2
    while True:
        p = os.path.join(folder, f"{prefix}_{stamp}.H")
        if not os.path.exists(p) and os.path.normcase(p) not in used:
            return p
        prefix, k = f"{safe}_v{k}", k + 1


def new_epoch_track(rec: Recording, name: str, states, epoch=30.0, rate=1.0, default=0,
                    per_file: bool = True) -> EpochTrack:
    """Nouvelle piste discrète. per_file=True : un fichier par .bin du premier
    groupe (comme SlipAnalysis), sinon un seul fichier pour tout l'enregistrement.
    Chaque fichier débute au premier multiple de l'époque (grille ancrée à minuit).
    Fichiers .H : <nom de la piste>_<heure de la première époque>.H (ex.
    Hypnogram_2026-01-01_00-00-00-000.H), voir h_file_name ; jamais d'écrasement."""
    tr = EpochTrack(name, states, epoch=epoch, rate=rate, default=default)
    exp_dir = os.path.join(os.path.dirname(rec.path), DIR_EVENTS)      # hypnogrammes aussi dans Events/
    base = track_basename(rec, name)
    g = rec.groups[0]
    spans = []
    if per_file and len(g.segments) > 1:
        for s in g.segments:
            a = rec.start + timedelta(seconds=s.start_sample / g.fs)
            spans.append((a, a + timedelta(seconds=s.n_samples / g.fs)))
    else:
        spans.append((rec.start, rec.start + timedelta(seconds=rec.duration)))
    for a, b in spans:
        tr.add_file_for_span(h_file_name(name, a, epoch, exp_dir, [f.path for f in tr.files]), rec.start, a, b)
    tr.path = unique_path(os.path.join(exp_dir, base + TRACK_EXT["Epoch"]))
    rec.tracks.append(tr)
    return tr


def unique_track_name(rec: Recording, name: str) -> str:
    """`name`, ou « name 2 », « name 3 »… s'il est déjà pris par une piste."""
    names = {t.name for t in rec.tracks}
    if name not in names:
        return name
    k = 2
    while f"{name} {k}" in names:
        k += 1
    return f"{name} {k}"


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
    """Événements d'un .mat SlipAnalysis convertis en piste SnooPy : un état par
    type (libellé = voie(s) du type par défaut), enregistrée aussitôt en TSV SnooPy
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


def import_track_file(rec: Recording, path: str):
    """Piste SnooPy (.events.tsv / .markers.tsv / .epochs.tsv) écrite ailleurs (export,
    autre enregistrement, autre PC, MATLAB...) ajoutée à l'enregistrement : copiée dans
    Events/ à son nom (le fichier d'origine, noté comme source, n'est pas modifié). Sans « # tstart », les temps sont relatifs
    au début de l'enregistrement ; une heure sans fuseau prend celui de l'enregistrement."""
    from ..scoring.tracks import _parse_dt, load_track_file, read_header
    kind = file_kind(path)
    if kind not in ("events", "markers", "epochs"):
        raise ValueError(f"{os.path.basename(path)} : pas une piste SnooPy "
                         "(première ligne attendue : « # PySleep events / markers / epochs 1 »)")
    chans = [c.name for g in rec.groups for c in g.channels]
    start, tz = rec.start, None
    head = read_header(path)
    dt = _parse_dt(head.get("tstart"))
    if dt is None and kind == "epochs":                          # hypnogramme : heure du premier fichier
        from ..scoring.tracks import read_tsv
        dt = next((_parse_dt(r.get("tstart")) for r in read_tsv(path)[2] if r.get("tstart")), None)
    if dt is not None and start is not None:
        if dt.tzinfo is None and start.tzinfo is not None:      # heure murale : fuseau de l'enregistrement
            tz = start.utcoffset().total_seconds() / 3600
        elif dt.tzinfo is not None and start.tzinfo is None:
            start = start.replace(tzinfo=dt.tzinfo)
    if kind == "epochs":
        return _import_epoch_file(rec, os.path.abspath(path), start, tz)
    t = load_track_file(os.path.abspath(path), start, chans, tz_hours=tz)
    if t is None:
        raise ValueError(f"{os.path.basename(path)} : piste illisible")
    if t.origin_dt is None:
        t.origin_dt = rec.start
    t.source = t.source or os.path.abspath(path)
    t.link = ""                                             # lien d'un autre enregistrement
    if isinstance(t, EventTrack):
        t.save_path = ""
    t.path = unique_path(os.path.join(events_dir(rec), track_basename(rec, t.name) + TRACK_EXT[t.kind]))
    t.recording = owner_id(rec)
    t.dirty = True
    t.save()
    rec.tracks.append(t)
    rec._tracks_meta_changed = True
    return t


def _free_name(rec: Recording, name: str) -> str:
    names = {t.name for t in rec.tracks}
    if name not in names:
        return name
    k = 2
    while f"{name} {k}" in names:
        k += 1
    return f"{name} {k}"


def _import_epoch_file(rec: Recording, path: str, start, tz):
    """Hypnogramme SnooPy (.epochs.tsv et ses fichiers) d'un autre enregistrement ou d'un
    export : nouvelle piste de cet enregistrement (fichiers neufs dans Events/, grille de
    l'enregistrement), valeurs recopiées à la même heure ; hypnodensité comprise. Les
    fichiers d'origine ne sont pas modifiés."""
    import numpy as np
    from ..scoring.tracks import load_epoch_manifest
    src = load_epoch_manifest(path, start, tz)
    if not len(src.values):
        raise ValueError(f"{os.path.basename(path)} : hypnogramme vide (fichiers .H introuvables ?)")
    t = new_epoch_track(rec, _free_name(rec, src.name), src.states, epoch=src.epoch, rate=src.rate,
                        default=src.default)
    off = int(round((src.origin - t.origin) * t.rate))            # index cible de src.values[0]
    a, b = max(0, off), min(len(t.values), off + len(src.values))
    if b > a:
        t.values[a:b] = src.values[a - off:b - off].astype(t.dtype)
    if src.density is not None:
        t.set_density(src.density, src.density_codes, rec_offset=src.origin)
    t.source, t.meta = src.source or path, dict(src.meta)
    t.recording = owner_id(rec)
    t.imported = int(np.count_nonzero(t.values != t.default)) / t.rate     # s scorées recopiées
    t.dirty = True
    t.save()
    rec._tracks_meta_changed = True
    return t


def export_track_files(rec: Recording, tracks, folder: str) -> list[str]:
    """Copies autonomes des pistes dans `folder`, au format SnooPy (relisibles par
    Scorage ▸ Importer ▸ Pistes SnooPy, sur cet enregistrement ou un autre) :
    événements .events.tsv, marqueurs .markers.tsv, hypnogrammes .epochs.tsv + un .H
    (+ hypnodensité). Temps absolus (« tstart ») ; jamais d'écrasement. Les pistes de
    l'enregistrement ne sont pas modifiées. Renvoie les fichiers écrits (manifestes)."""
    import copy
    from ..scoring.tracks import TrackFile
    os.makedirs(folder, exist_ok=True)
    out = []
    for t in tracks:
        c = copy.copy(t)
        dt0 = t.origin_dt
        if dt0 is None and rec.start is not None:
            dt0 = rec.start + timedelta(seconds=float(t.origin or 0.0))
        c.origin_dt = dt0
        c.path = unique_path(os.path.join(folder, track_basename(rec, t.name) + TRACK_EXT[t.kind]))
        if t.kind == "Epoch":
            stem = c.path[:-len(TRACK_EXT["Epoch"])]
            # <nom de la piste>_<heure de la première époque>.H, comme les .H créés (h_file_name)
            h = h_file_name(t.name, dt0, t.epoch, folder, aligned=False) if dt0 is not None else unique_path(stem + ".H")
            c.files = [TrackFile(h, 0, len(t.values), dt0)]
            c.density_path = stem + "_density.bin" if t.density is not None else ""
        elif t.kind == "Event":
            c.save_path = ""
        c.source = getattr(t, "source", "") or rec.path or ""
        c.save()
        out.append(c.path)
    return out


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
            if getattr(g, "anchor", None) is not None:       # point fixe de la dérive : même horloge
                g.anchor = f(g.anchor)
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
    if group_fs:
        from ..core.timesync import set_rates               # fréquence nominale ; dérive gardée, le scorage suit
        set_rates(rec, {g.name: fs for g, fs in zip(rec.groups, group_fs)})
    keymap = {}
    old_names = [g.name for g in rec.groups]
    for gi, g in enumerate(rec.groups):
        old_keys = {id(c): f"{g.name}/{c.name}" for c in g.channels}
        if group_names and gi < len(group_names) and group_names[gi]:
            for t in rec.tracks:                            # pistes liées à ce groupe
                if getattr(t, "link", "") == f"group:{old_names[gi]}":
                    t.link = f"group:{group_names[gi]}"
            g.name = group_names[gi]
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
    """Remplace les clés de voies ("Groupe/Voie") dans une vue mémorisée (.pysleep)."""
    def walk(o):
        if isinstance(o, dict):
            return {k: (keymap.get(v, v) if k == "key" and isinstance(v, str) else walk(v)) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x) for x in o]
        return o
    return walk(session) if keymap else session


def convert_to_v2(path: str, out: str | None = None) -> str:
    """Convertit un ancien .exp (v1) au format actuel, avec son scorage (les .H existants
    sont réutilisés tels quels, aucun fichier de données n'est modifié). L'original est
    conservé ; le résultat est <nom>_v2.exp par défaut."""
    rec = load_exp(path)
    out = out or converted_path(path)
    save_exp(rec, out, save_tracks=False)
    return out


# ---------------------------------------------------------------------------
# Recalage (resynchronisation) des groupes d'acquisition et des caméras
# ---------------------------------------------------------------------------
def set_time_shift(rec: Recording, target, value: float, file=None) -> float:
    """Fixe le recalage (s) d'un groupe d'acquisition ou d'une caméra (`target`), ou d'un
    seul de ses fichiers (`file` : Segment / VideoFile). Les heures d'origine (TStart,
    fichier d'horodatage) ne changent pas : le .exp garde le recalage à part, 0 = origine.
    Les pistes de scorage liées à cette source la suivent (scoring/follow.py).
    Renvoie le décalage appliqué (s). Groupe d'acquisition : rouvrir l'enregistrement
    après save_exp (les fichiers sont replacés au chargement)."""
    holder = file if file is not None else target
    delta = float(value) - float(getattr(holder, "shift", 0.0) or 0.0)
    if abs(delta) < 1e-9:
        return 0.0
    from ..scoring.follow import scoring_follows
    with scoring_follows(rec):
        holder.shift = float(value)
        if isinstance(target, VideoGroup):
            for f in (target.files if file is None else [file]):
                f.start += delta
            target.files.sort(key=lambda f: f.start)
    return delta


def calibrate_video_file(rec: Recording, cam, f, shift: float, scale: float):
    """Recalage + étirement d'un fichier vidéo (calage sur deux points : corrige la dérive
    de l'horloge de la caméra). Les heures d'origine ne changent pas."""
    if scale <= 0:
        raise ValueError("étirement négatif")
    from ..scoring.follow import scoring_follows
    with scoring_follows(rec):
        f.start += float(shift) - f.shift
        f.shift, f.scale = float(shift), float(scale)
        cam.files.sort(key=lambda x: x.start)


def reset_time_shifts(rec: Recording, target) -> float:
    """Revient à la position d'origine : recalages (groupe, fichiers) à 0, étirements à 1."""
    files = target.files if isinstance(target, VideoGroup) else target.segments
    total = 0.0
    for f in files:
        if getattr(f, "scale", 1.0) != 1.0:
            f.scale = 1.0
            total += 1e-6
    for f in files:
        total += set_time_shift(rec, target, 0.0, f) if getattr(f, "shift", 0.0) else 0.0
    return total + set_time_shift(rec, target, 0.0)
