"""Événements détectés par SlipAnalysis, enregistrés en .mat.

Structure (v5 ou v7.3) :
    Data.Event.Deb   : débuts (s depuis le début de l'enregistrement)
    Data.Event.End   : fins (s)
    Data.Event.Type  : type de chaque événement (0, 1, …)
    Data.Settings(k).Chan : numéro(s) de voie (à partir de 1) du type k-1
    (BandLimNum / BandLimDen : bande de détection, informatif)

Les .mat v5 sont lus avec SciPy ; les .mat v7.3 (HDF5) demandent h5py.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np


@dataclass
class MatEvents:
    path: str
    events: list = field(default_factory=list)        # [(début, fin, type, "voie1,voie2")]
    types: dict = field(default_factory=dict)          # type -> noms de voies ("PL" ou "PL,AR")
    band: str = ""                                     # bande de détection (informatif)


def _chan_names(chan, channels):
    nums = [int(x) for x in np.atleast_1d(np.asarray(chan, dtype=float)).ravel() if np.isfinite(x)]
    out = []
    for k in nums:
        nm = channels[k - 1] if channels and 1 <= k <= len(channels) else f"Ch{k}"
        if nm not in out:
            out.append(nm)
    return ",".join(out)


def _load_v5(path):
    import scipy.io as sio
    m = sio.loadmat(path, squeeze_me=True, struct_as_record=False)
    d = m["Data"]
    e = d.Event
    settings = [getattr(s, "Chan", []) for s in np.atleast_1d(getattr(d, "Settings", []))]
    band = ""
    if "BandLimNum" in m:
        band = "-".join(str(int(x)) for x in np.atleast_1d(m["BandLimNum"]).ravel())
    return (np.atleast_1d(e.Deb).astype(float), np.atleast_1d(e.End).astype(float),
            np.atleast_1d(e.Type).astype(np.int64), settings, band)


def _load_v73(path):
    try:
        import h5py
    except ImportError as exc:
        raise ImportError(
            "Ce .mat est au format MATLAB v7.3 (HDF5) : il faut la bibliothèque h5py.\n"
            "Installez-la dans l'environnement pysleep :  python -m pip install h5py\n"
            "(ou réenregistrez le fichier dans MATLAB avec  save(..., '-v7'))") from exc
    with h5py.File(path, "r") as f:
        d = f["Data"]
        ev = d["Event"]
        deb = np.asarray(ev["Deb"]).ravel().astype(float)
        end = np.asarray(ev["End"]).ravel().astype(float)
        typ = np.asarray(ev["Type"]).ravel().astype(np.int64)
        settings = []
        if "Settings" in d:
            st = d["Settings"]
            if isinstance(st, h5py.Group) and "Chan" in st:
                ch = st["Chan"]
                if h5py.check_dtype(ref=ch.dtype) is not None or ch.dtype.kind == "O":   # une référence par élément
                    settings = [np.asarray(f[r]).ravel() for r in np.asarray(ch).ravel()]
                else:
                    settings = [np.asarray(ch).ravel()]
        band = ""
        if "BandLimNum" in f:
            band = "-".join(str(int(x)) for x in np.asarray(f["BandLimNum"]).ravel())
    return deb, end, typ, settings, band


def read_mat_events(path: str, channels=None) -> MatEvents:
    """channels : noms des voies de l'enregistrement dans l'ordre (voie n = channels[n-1])."""
    with open(path, "rb") as fh:
        head = fh.read(128)
    v73 = b"MATLAB 7.3" in head or head[:8] == b"\x89HDF\r\n\x1a\n"
    deb, end, typ, settings, band = (_load_v73 if v73 else _load_v5)(path)
    n = min(len(deb), len(end), len(typ))
    deb, end, typ = deb[:n], end[:n], typ[:n]
    types = {}
    for t in np.unique(typ).tolist():
        chan = settings[t] if 0 <= t < len(settings) else []
        types[int(t)] = _chan_names(chan, channels)
    ok = np.isfinite(deb) & np.isfinite(end)
    a, b = np.minimum(deb, end)[ok], np.maximum(deb, end)[ok]
    tt = typ[ok]
    order = np.argsort(a, kind="stable")
    names = types
    ev = [(float(a[i]), float(b[i]), int(tt[i]), names.get(int(tt[i]), "")) for i in order]
    return MatEvents(os.path.abspath(path), ev, types, band)
