"""Import d'enregistrements Phynitty / Oneiros (fichiers .bin bruts par groupe)
vers un .exp v2, sans fusion ni ré-échantillonnage.

* Les .bin sont reconnus par leur nom : <préfixe>_<Groupe>_<AAAA-MM-JJ_hh-mm-ss-mmm>.bin
  avec Groupe = Ephy | Aux | Imu | Oxym (plusieurs séquences / jours possibles).
* La configuration (fréquences, voies, plages) vient du .cfg XML de
  l'application mobile (comme exportCfgFromXML.m / readCfgFiles.m de
  SlipAnalysis), ou à défaut du CSV <préfixe>_CFG_<date>.csv écrit par le boîtier.
* Calibrations identiques à SlipAnalysis : Ephy 0.0128 V (int16), Aux
  « embedded » 83.77667 / −24.302104, IMU selon les plages configurées, Oxym
  24 bits non signés (équivalent exact de la conversion de MergeBinFiles.m).
"""
from __future__ import annotations

import glob
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime

from .binfile import BYTES
from .exp import _rel, format_tstart

# préfixe facultatif : certains boîtiers écrivent EPHY_<date>.bin sans nom d'animal
FILE_RE = re.compile(r"^(?:(?P<prefix>.*?)_)?(?P<group>ephy|aux|imu|oxym)_(?P<ts>\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{3})"
                     r"\.bin$", re.IGNORECASE)
GENERIC_DIRS = {"raw", "data", "bin", "logger", "recordings", "records"}
TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})-(\d{3})")
GROUP_NAMES = {"ephy": "Ephy", "aux": "Aux", "imu": "Imu", "oxym": "Oxym"}
ACC_RANGE = {3: 4, 5: 8, 8: 16, 12: 32}                       # code -> plage totale (g)
GYRO_RANGE = {0: 4000, 1: 2000, 2: 1000, 3: 500, 4: 250}      # code -> plage totale (°/s)


@dataclass
class GroupCfg:
    name: str
    fs: float
    dtype: str
    channels: list = field(default_factory=list)   # dicts {Name, Unit, AcquisitionRangeMax, Offset, Gain, AdcZero}


def parse_timestamp(s: str) -> datetime | None:
    m = TS_RE.search(s)
    if not m:
        return None
    d, hh, mm, ss, ms = m.groups()
    return datetime.strptime(f"{d} {hh}:{mm}:{ss}", "%Y-%m-%d %H:%M:%S").replace(
        microsecond=int(ms) * 1000).astimezone()


def _ch(name, unit, rng, offset=0.0, gain=1.0, zero=0.0):
    return {"Name": name, "Unit": unit, "AcquisitionRangeMax": rng, "Offset": offset, "Gain": gain, "AdcZero": zero}


def _aux_channels(names_enabled):
    out = []
    for i, (name, on) in enumerate(names_enabled):
        if on:
            out.append(_ch(name, "", 83.77667, -24.302104) if i == 0 else _ch(name, "", 1.0))
    return out


def _imu_channels(onboard, external, acc, acc_code, gyro, gyro_code, magn):
    out = []
    for where, on in (("Onboard", onboard), ("External", external)):
        if not on:
            continue
        if acc:
            r = ACC_RANGE.get(int(acc_code), 4)
            out += [_ch(f"Acc{a} {where}", "g", r) for a in "XYZ"]
        if gyro:
            r = GYRO_RANGE.get(int(gyro_code), 2000)
            out += [_ch(f"Gyro{a} {where}", "deg/s", r) for a in "XYZ"]
        if magn:
            out += [_ch(f"Magn{a} {where}", "uT", 2048) for a in "XYZ"]
    return out


def _oxym_channels(ppg, ecg):
    # 24 bits non signés : phys = (ADC − 2^18) · (4·R) / 2^24  ==  MergeBinFiles.m (ADC/8 − 2^15, R/8)
    out = []
    if ppg:
        out += [_ch(n, "", 1200 * 4, zero=2 ** 18) for n in ("IR_L", "IR_R", "RED_L", "RED_R", "GREEN_L", "GREEN_R")]
    if ecg:
        out.append(_ch("ECG", "", 1 * 4, zero=2 ** 18))
    return out


def _num(x, default=0.0):
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return default


def parse_cfg_xml(path) -> dict[str, GroupCfg]:
    root = ET.parse(path).getroot()

    def txt(node, tag, default=""):
        e = node.find(tag) if node is not None else None
        return (e.text or "").strip() if e is not None and e.text is not None else default

    rates = root.find("SamplingRates")
    rate = {g: _num(txt(rates.find(g), "value"), 0) if rates is not None and rates.find(g) is not None else 0
            for g in ("Ephy", "Aux", "Imu", "Oxym")}
    out = {}
    intan = root.find("Intan-configuration")
    chans = intan.find("channels") if intan is not None else None
    ephy = []
    if chans is not None:
        for c in chans:
            if _num(txt(c, "activated"), 0) == 1:
                nm = txt(c, "name")
                ephy.append(_ch(nm if nm and nm != "null" else c.tag, "V", 0.0128))
    if ephy and rate["Ephy"] > 0:
        out["Ephy"] = GroupCfg("Ephy", rate["Ephy"], "int16", ephy)
    aux = intan.find("auxiliary-enable") if intan is not None else None
    if aux is not None and rate["Aux"] > 0:
        lst = [((e.get("name") or e.tag), _num(e.text, 0) == 1) for e in aux]
        ch = _aux_channels(lst)
        if ch:
            out["Aux"] = GroupCfg("Aux", rate["Aux"], "int16", ch)
    imu = root.find("Imu-configuration")
    if imu is not None and rate["Imu"] > 0:
        ch = _imu_channels(_num(txt(imu, "imu-onboard")), _num(txt(imu, "imu-external")),
                           _num(txt(imu, "accel-enable")), _num(txt(imu.find("accel-range"), "converted-value"), 3),
                           _num(txt(imu, "gyro-enable")), _num(txt(imu.find("gyro-range"), "converted-value"), 1),
                           _num(txt(imu, "magn-enable")))
        if ch:
            out["Imu"] = GroupCfg("Imu", rate["Imu"], "int16", ch)
    spo2 = root.find("Spo2-configuration")
    if spo2 is not None and rate["Oxym"] > 0:
        ch = _oxym_channels(_num(txt(spo2, "ppg-enable")), _num(txt(spo2, "ecg-enable")))
        if ch:
            out["Oxym"] = GroupCfg("Oxym", rate["Oxym"], "uint24", ch)
    return out


def parse_cfg_csv(path) -> dict[str, GroupCfg]:
    """CSV écrit par le boîtier (<préfixe>_CFG_<date>.csv) : noms de voies par défaut."""
    kv = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2 and parts[0] not in kv:
                kv[parts[0].lower()] = parts[1:]
    g = lambda k, d=0: _num(kv.get(k, [d])[0], d)          # noqa: E731
    out = {}
    en = [_num(x) == 1 for x in kv.get("ephy channels", [])]
    if g("ephy rate") > 0 and any(en):
        out["Ephy"] = GroupCfg("Ephy", g("ephy rate"), "int16",
                               [_ch(f"Ch{i + 1}", "V", 0.0128) for i, on in enumerate(en) if on])
    aen = [_num(x) == 1 for x in kv.get("aux channels", [])]
    if g("aux rate") > 0 and any(aen):
        names = ["embedded", "t2", "t3"] + [f"aux{i}" for i in range(4, 10)]
        out["Aux"] = GroupCfg("Aux", g("aux rate"), "int16", _aux_channels(list(zip(names, aen))))
    if g("imu rate") > 0:
        ch = _imu_channels(g("onboard imu enabled"), g("external imu enabled"), g("accel enabled"),
                           g("accel range", 3), g("gyro enabled"), g("gyro range", 1), g("magn enabled"))
        if ch:
            out["Imu"] = GroupCfg("Imu", g("imu rate"), "int16", ch)
    if g("oxym rate") > 0:
        ch = _oxym_channels(g("ppg enabled"), g("ecg enabled"))
        if ch:
            out["Oxym"] = GroupCfg("Oxym", g("oxym rate"), "uint24", ch)
    return out


def parse_cfg(path) -> dict[str, GroupCfg]:
    with open(path, "rb") as f:
        head = f.read(64).lstrip()
    if head.startswith(b"<?xml") or head.startswith(b"<"):
        return parse_cfg_xml(path)
    if path.lower().endswith(".csv"):
        return parse_cfg_csv(path)
    raise ValueError("Format de configuration non reconnu (attendu : .cfg XML de l'application, ou CSV du boîtier)")


def find_cfg(folder) -> str | None:
    """Cherche un fichier de configuration dans le dossier puis son parent."""
    for d in (folder, os.path.dirname(folder)):
        c = sorted(glob.glob(os.path.join(d, "*.cfg")))
        if c:
            return c[0]
    c = sorted(glob.glob(os.path.join(folder, "*_CFG_*.csv")) + glob.glob(os.path.join(folder, "CFG_*.csv")))
    return c[0] if c else None


@dataclass
class BinFile:
    path: str
    group: str
    tstart: datetime
    prefix: str


def scan_folder(folder) -> dict[str, list[BinFile]]:
    folder = os.path.abspath(folder)
    out: dict[str, list[BinFile]] = {}
    for root, _dirs, files in os.walk(folder):
        for fn in files:
            m = FILE_RE.match(fn)
            if not m:
                continue
            g = GROUP_NAMES[m.group("group").lower()]
            out.setdefault(g, []).append(BinFile(os.path.join(root, fn), g, parse_timestamp(m.group("ts")),
                                                 m.group("prefix") or ""))
        break                                                    # pas de récursion (dossier choisi uniquement)
    for v in out.values():
        v.sort(key=lambda b: b.tstart)
    return out


def video_info(path):
    """(début, durée s, fps) ; début = horodatage du nom de fichier s'il y en a un."""
    ts = parse_timestamp(os.path.basename(path))
    dur, fps = 0.0, 25.0
    try:
        import av
        with av.open(path) as c:
            vs = c.streams.video[0]
            fps = float(vs.average_rate or vs.base_rate or 25)
            if c.duration:
                dur = c.duration / 1e6
            elif vs.duration and vs.time_base:
                dur = float(vs.duration * vs.time_base)
    except Exception:                                             # noqa: BLE001
        pass
    return ts, dur, fps


@dataclass
class ImportPlan:
    groups: list                   # [(GroupCfg, [BinFile])]
    warnings: list
    start: datetime | None
    prefix: str


def plan_import(folder, cfg_path) -> ImportPlan:
    cfg = parse_cfg(cfg_path)
    files = scan_folder(folder)
    warnings, groups = [], []
    for name in ("Ephy", "Aux", "Imu", "Oxym"):
        fl = files.get(name, [])
        gc = cfg.get(name)
        if not fl and gc is None:
            continue
        if gc is None:
            warnings.append(f"{name} : {len(fl)} fichier(s) mais pas de configuration -> ignoré")
            continue
        if not fl:
            warnings.append(f"{name} : configuré mais aucun fichier .bin trouvé")
            continue
        frame = BYTES[gc.dtype] * len(gc.channels)
        for b in fl:
            size = os.path.getsize(b.path)
            if size % frame:
                warnings.append(f"{os.path.basename(b.path)} : taille non multiple de {len(gc.channels)} voies × "
                                f"{BYTES[gc.dtype]} octets (vérifier la configuration)")
        groups.append((gc, fl))
    allf = [b for _g, fl in groups for b in fl]
    start = min((b.tstart for b in allf), default=None)
    prefix = allf[0].prefix if allf else "import"
    if allf and not prefix:                          # fichiers sans préfixe : nom du dossier (ou de son parent)
        d = os.path.abspath(folder)
        while os.path.basename(d).lower() in GENERIC_DIRS and os.path.dirname(d) != d:
            d = os.path.dirname(d)
        prefix = os.path.basename(d).replace(" ", "_") or "import"
    return ImportPlan(groups, warnings, start, prefix)


def write_import(plan: ImportPlan, exp_path, video_files=(), video_group="Camera",
                 name="", hypnogram_epoch=None, cfg_path="", keep_id=True):
    """Écrit le .exp v2. Les fichiers (.bin, vidéos, .cfg) ne sont jamais déplacés
    ni copiés : le .exp mémorise leur chemin (relatif au .exp quand c'est possible).
    Un .exp remplacé garde son identifiant (keep_id) : le scorage de Events/ reste rattaché."""
    from .exp import load_exp, new_epoch_track, read_exp_id, save_exp, write_exp_v2, VideoFile, VideoGroup
    rec_id = read_exp_id(exp_path) if keep_id and os.path.exists(exp_path) else ""
    exp_dir = os.path.dirname(os.path.abspath(exp_path))

    groups = []
    for gc, fl in plan.groups:
        nb = BYTES[gc.dtype] * len(gc.channels)
        files = []
        for b in fl:
            p = b.path
            files.append({"FileName": _rel(p, exp_dir), "TStart": format_tstart(b.tstart),
                          "Duration": os.path.getsize(p) / nb / gc.fs * 1000})
        groups.append({"Name": gc.name, "SamplingRate": gc.fs, "AcquisitionType": gc.dtype,
                       "NbChan": len(gc.channels), "Files": files, "Channels": gc.channels})
    write_exp_v2(exp_path, groups, name=name or plan.prefix, config_file=cfg_path, rec_id=rec_id)
    rec = load_exp(exp_path)
    if video_files:
        # chaque vidéo : un chemin, ou (chemin, groupe vidéo) ; un groupe par nom (caméra)
        groups = {}
        for v in video_files:
            path, gname = (v if isinstance(v, (tuple, list)) else (v, None))
            gname = gname or video_group or "Camera"
            ts, dur, fps = video_info(path)
            if ts is not None and ts.tzinfo is None and rec.start is not None:
                ts = ts.replace(tzinfo=rec.start.tzinfo)
            ts = ts or rec.start
            vg = groups.get(gname)
            if vg is None:
                vg = groups[gname] = VideoGroup(gname, fps)
                rec.videos.append(vg)
            vg.files.append(VideoFile(os.path.abspath(path), (ts - rec.start).total_seconds(), dur, ts))
        for vg in groups.values():
            vg.files.sort(key=lambda f: f.start)
    if hypnogram_epoch:
        from ..scoring.tracks import State
        states = [State(0, "ND", "0", "#808080"), State(1, "Wake", "1", "#f7768e"), State(2, "N1", "2", "#7dcfff"),
                  State(3, "N2", "3", "#7aa2f7"), State(4, "N3", "4", "#3d59a1"), State(5, "REM", "5", "#9ece6a")]
        new_epoch_track(rec, "Hypnogram", states, epoch=float(hypnogram_epoch), rate=1.0)
    save_exp(rec)
    return exp_path
