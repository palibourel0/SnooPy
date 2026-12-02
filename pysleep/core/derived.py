"""Voies dérivées et traitements : calculés à la volée (rien en RAM).

Une voie est décrite par une « spec » JSON récursive :
    {"op": "ch", "key": "Ephy/D1"}                           voie brute
    {"op": "diff", "args": [a, b]}                           a − b
    {"op": "sum" | "mean" | "norm", "args": [...]}           somme, moyenne, √Σx²
    {"op": "roll" | "pitch", "args": [x, y, z]}              angles accéléro (°)
    {"op": "imucal", "args": [x, y, z], "p": {"row": [3], "offset": [3], "unit": "g", "name": ".."}}
        un axe calibré d'un accéléromètre / magnétomètre / gyroscope : row · ([x, y, z] − offset)
        (Outils ▸ Calibration IMU, plugin pysleep.plugins.imucalib)
  traitements (1 argument + paramètres "p") :
    {"op": "filter", "args": [s], "p": {"type": "hp|lp|bp|bs|notch", "f1":.., "f2":.., "order": 4}}
    {"op": "movavg", "args": [s], "p": {"win": 0.5}}         moyenne glissante (s)
    {"op": "dcremove", "args": [s], "p": {"win": 10}}        retire la moyenne glissante (s)
    {"op": "rms", "args": [s], "p": {"win": 1}}              RMS glissante (s)
    {"op": "hilbert", "args": [s], "p": {"win": 0.5}}        enveloppe de Hilbert, moyennée sur win s (0 = brute)
    {"op": "abs", "args": [s]}
    {"op": "sq", "args": [s]}                                carré (puissance instantanée)
    {"op": "instfreq", "args": [s], "p": {"win": 0.5}}       fréquence instantanée (Hz) : dérivée de la
        phase de Hilbert de s (à appliquer sur un signal filtré passe-bande), moyennée sur win s
    {"op": "despike", "args": [s], "p": {"amp": 1e-4, "width": 10, "sign": 0}}
        retrait des pics brefs (comme « Remove peaks » de SlipAnalysis) : pics de
        proéminence >= amp (unités du signal) et de largeur à mi-hauteur <= width (ms),
        sign = +1 (positifs), -1 (négatifs) ou 0 (les deux) ; les échantillons à
        ± width/2 autour de chaque pic sont remplacés par le plus proche échantillon sain.

Chaque voie dérivée se présente comme un Group à une voie (float32) : la
pyramide min/max et l'affichage fonctionnent comme pour une voie brute (index
calculé une fois en tâche de fond). Les filtres sont à phase nulle (aller-
retour) et calculés avec une marge de part et d'autre de la fenêtre lue, pour
éviter les effets de bord. Les trous (NaN) sont neutralisés puis restaurés.
"""
from __future__ import annotations

import json

import numpy as np
from scipy import signal as ss
from scipy.ndimage import uniform_filter1d

from ..io.base import Channel, Group, Segment

COMBINE = {"diff", "sum", "mean", "norm", "roll", "pitch", "imucal"}
PROCESS = {"filter", "movavg", "dcremove", "rms", "hilbert", "abs", "sq", "despike", "instfreq"}
PLUGIN_PROCESS: dict = {}       # op -> ProcessDef (traitements ajoutés par des plugins)


def register_process(pdef):
    """Ajoute un traitement de voie (plugins, voir pysleep.plugin.ProcessDef) ; renvoie de quoi
    l'annuler."""
    if pdef.op in PROCESS or pdef.op in COMBINE or pdef.op in ("ch",):
        raise ValueError(f"traitement déjà défini : {pdef.op}")
    PLUGIN_PROCESS[pdef.op] = pdef
    PROCESS.add(pdef.op)

    def undo():
        PLUGIN_PROCESS.pop(pdef.op, None)
        PROCESS.discard(pdef.op)
    return undo


def channel_key(ch) -> str:
    return f"{ch.group.name}/{ch.name}"


def spec_str(spec) -> str:
    return json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def wrap(spec, op, **p):
    """Applique un traitement par-dessus une spec."""
    out = {"op": op, "args": [spec]}
    if p:
        out["p"] = p
    return out


def base_spec(spec):
    """Retire tous les traitements (garde la voie brute / la combinaison)."""
    while spec["op"] in PROCESS:
        spec = spec["args"][0]
    return spec


def unwrap_last(spec):
    return spec["args"][0] if spec["op"] in PROCESS else spec


def process_chain(spec) -> list[dict]:
    """Traitements appliqués (du plus interne au plus externe)."""
    chain = []
    while spec["op"] in PROCESS:
        chain.append({"op": spec["op"], **({"p": spec["p"]} if "p" in spec else {})})
        spec = spec["args"][0]
    return chain[::-1]


def apply_chain(spec, chain):
    for c in chain:
        spec = wrap(spec, c["op"], **c.get("p", {}))
    return spec


def _hz(v):
    return f"{v:g}"


def _si(v):
    """100e-6 -> « 100µ » (préfixe SI pour l'étiquette)."""
    a = abs(v)
    for f, pre in ((1, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n")):
        if a >= f * 0.9999 or f == 1e-9:
            return f"{v / f:g}{pre}"
    return f"{v:g}"


def process_label(op, p) -> str:
    if op in PLUGIN_PROCESS:
        d = PLUGIN_PROCESS[op]
        return d.label(p) if d.label else op
    if op == "despike":
        sg = {1: "+", -1: "−"}.get(int(p.get("sign", 0)), "±")
        return f"Peaks {sg}{_si(float(p.get('amp', 1e-4)))} ≤{float(p.get('width', 10)):g}ms"
    if op == "filter":
        t = p.get("type")
        if t == "hp":
            return f"HP {_hz(p['f1'])}"
        if t == "lp":
            return f"LP {_hz(p['f1'])}"
        if t == "bp":
            return f"BP {_hz(p['f1'])}-{_hz(p['f2'])}"
        if t == "bs":
            return f"BS {_hz(p['f1'])}-{_hz(p['f2'])}"
        if t == "notch":
            return f"Notch {_hz(p['f1'])}"
    return {"movavg": f"MA {p.get('win', 0):g}s", "dcremove": "DC", "rms": f"RMS {p.get('win', 0):g}s",
            "hilbert": f"Hilbert {p.get('win', 0):g}s" if p.get("win") else "Hilbert",
            "instfreq": f"f inst {p.get('win', 0):g}s" if p.get("win") else "f inst",
            "abs": "|x|", "sq": "x²"}.get(op, op)


def spec_label(spec, short=True) -> str:
    op = spec["op"]
    if op == "ch":
        return spec["key"].split("/", 1)[-1] if short else spec["key"]
    if op in PROCESS:
        inner = spec_label(spec["args"][0], short)
        return f"{inner} [{process_label(op, spec.get('p', {}))}]"
    if op == "imucal":
        return spec.get("p", {}).get("name") or f"{spec_label(spec['args'][0], short)} cal"
    labels = [spec_label(a, short) for a in spec["args"]]
    if op == "diff":
        b = labels[1] if spec["args"][1]["op"] == "ch" else f"({labels[1]})"
        return f"{labels[0]}−{b}"
    if op == "sum":
        return "+".join(labels)
    if op == "mean":
        return f"moy({','.join(labels)})"
    if op == "norm":
        return f"‖{','.join(labels)}‖"
    if op == "roll":
        return f"roll({','.join(labels)})"
    if op == "pitch":
        return f"pitch({','.join(labels)})"
    return op


# ---------------------------------------------------------------------------
def _pad_samples(op, p, fs) -> int:
    if op in PLUGIN_PROCESS:
        d = PLUGIN_PROCESS[op]
        return int(d.pad(p, fs)) if d.pad else 0
    if op == "filter":
        fc = min(v for v in (p.get("f1"), p.get("f2")) if v) if p.get("type") != "lp" else p.get("f1", 1)
        order = p.get("order", 4)
        return int(min(fs * 120, max(fs, 3 * order * fs / max(fc, 0.02))))
    if op in ("movavg", "dcremove", "rms"):
        return int(p.get("win", 1) * fs / 2) + 1
    if op == "despike":
        return _despike_wlen(p, fs)
    if op in ("hilbert", "instfreq"):
        return int(4 * fs) + int(float(p.get("win", 0) or 0) * fs / 2) + 1
    return 0


def instantaneous_frequency(x, fs, win=0.0):
    """Fréquence instantanée (Hz) = dérivée de la phase du signal analytique / 2π, bornée
    à [0, fs/2], puis moyenne glissante sur `win` s. À appliquer sur un signal filtré
    passe-bande (sinon la phase n'a pas de sens physique)."""
    ph = np.unwrap(np.angle(ss.hilbert(x)))
    f = np.empty_like(ph)
    f[1:] = np.diff(ph) * fs / (2 * np.pi)
    f[0] = f[1] if len(f) > 1 else 0.0
    f = np.clip(f, 0.0, fs / 2)
    return uniform_filter1d(f, max(1, int(round(win * fs))), mode="nearest") if win and win > 0 else f


def _sos(p, fs):
    t, order = p.get("type"), int(p.get("order", 4))
    nyq = fs / 2
    f1 = min(float(p.get("f1", 1)), nyq * 0.99)
    if t == "notch":
        b, a = ss.iirnotch(f1, float(p.get("q", 30)), fs)
        return ss.tf2sos(b, a)
    if t in ("bp", "bs"):
        f2 = min(float(p.get("f2", f1 * 2)), nyq * 0.99)
        return ss.butter(order, [f1, f2], btype="bandpass" if t == "bp" else "bandstop", fs=fs, output="sos")
    return ss.butter(order, f1, btype="highpass" if t == "hp" else "lowpass", fs=fs, output="sos")


def _despike_wlen(p, fs) -> int:
    """Fenêtre (échantillons) d'évaluation de la proéminence : limite le calcul et rend
    le résultat indépendant du découpage de la lecture."""
    w = float(p.get("width", 10)) / 1000 * fs
    return int(max(fs * 0.5, 40 * w)) | 1


def despike(x, fs, amp, width_ms, sign=0):
    """« Remove peaks » de SlipAnalysis : findpeaks(MinPeakProminence, MaxPeakWidth) puis
    RemoveTransition (± width/2) et interp1(..., 'nearest')."""
    amp = abs(float(amp))
    wpts = max(1, int(np.ceil(width_ms / 1000 * fs)))
    signs = (1, -1) if int(sign) == 0 else (1 if sign > 0 else -1,)
    wlen = _despike_wlen({"width": width_ms}, fs)
    peaks = []
    for s in signs:
        pk, _ = ss.find_peaks(s * x, prominence=amp, width=(None, wpts), wlen=wlen)
        peaks.append(pk)
    pk = np.concatenate(peaks)
    if pk.size == 0:
        return x
    half = int(round(width_ms / 2 / 1000 * fs * 2 + 1)) // 2
    d = np.zeros(len(x) + 1, np.int32)                  # dilatation de ± half autour des pics
    np.add.at(d, np.clip(pk - half, 0, len(x)), 1)
    np.add.at(d, np.clip(pk + half + 1, 0, len(x)), -1)
    bad = np.cumsum(d[:-1]) > 0
    good = np.flatnonzero(~bad)
    if good.size == 0:
        return x
    idx = np.flatnonzero(bad)
    j = np.clip(np.searchsorted(good, idx), 1, good.size - 1) if good.size > 1 else np.zeros(idx.size, int)
    if good.size > 1:
        left, right = good[j - 1], good[j]
        near = np.where(idx - left <= right - idx, left, right)
    else:
        near = good[j]
    y = x.copy()
    y[idx] = x[near]
    return y


def _apply_process(op, p, x, fs):
    if op in PLUGIN_PROCESS:
        return np.asarray(PLUGIN_PROCESS[op].func(x, fs, **p), dtype=np.float64)
    if op == "despike":
        return despike(x, fs, p.get("amp", 1e-4), float(p.get("width", 10)), p.get("sign", 0))
    if op == "abs":
        return np.abs(x)
    if op == "sq":
        return x * x
    if op == "filter":
        return ss.sosfiltfilt(_sos(p, fs), x)
    if op == "instfreq":
        return instantaneous_frequency(x, fs, float(p.get("win", 0) or 0))
    w = max(1, int(round(p.get("win", 1) * fs)))
    if op == "movavg":
        return uniform_filter1d(x, w, mode="nearest")
    if op == "dcremove":
        return x - uniform_filter1d(x, w, mode="nearest")
    if op == "rms":
        return np.sqrt(uniform_filter1d(x * x, w, mode="nearest"))
    if op == "hilbert":
        env = np.abs(ss.hilbert(x))
        hw = float(p.get("win", 0) or 0)
        return uniform_filter1d(env, max(1, int(round(hw * fs))), mode="nearest") if hw > 0 else env
    raise ValueError(op)


class DerivedGroup(Group):
    def __init__(self, spec, operands: list[Channel]):
        fs = max(c.fs for c in operands)
        super().__init__(spec_label(spec, short=False), fs, 1, "float32")
        self.spec = spec
        self.op = spec["op"]
        self.p = spec.get("p", {})
        self.operands = operands
        n = int(min(np.floor(c.n_samples / c.fs * fs) for c in operands))
        self.segments = [Segment("", 0, n, None)]
        src = []
        for c in operands:
            for path in (getattr(c.group, "sources", None) or [s.path for s in c.group.segments if s.path]):
                if path not in src:
                    src.append(path)
        self.sources = src

    def _operand(self, c: Channel, s0: int, s1: int, step: int) -> np.ndarray:
        if c.fs == self.fs:
            return c.read(s0, s1, step).astype(np.float32)
        idx = np.floor(np.arange(s0, s1, step) * (c.fs / self.fs)).astype(np.int64)
        if idx.size == 0:
            return np.empty(0, np.float32)
        i0, i1 = int(idx[0]), int(idx[-1]) + 1
        y = c.read(i0, i1)
        return y[idx - i0].astype(np.float32)

    def _process(self, a, b, step):
        """Traitement unaire sur [a, b) avec marge ; step>1 = aperçu approché."""
        c = self.operands[0]
        fs = self.fs / step
        pad = _pad_samples(self.op, self.p, self.fs)
        lo, hi = max(0, a - pad), min(self.n_samples, b + pad)
        x = np.asarray(c.read(lo, hi, step), np.float64)
        bad = ~np.isfinite(x)
        if bad.all():
            return np.full(len(range(a, b, step)), np.nan, np.float32)
        if bad.any():
            x[bad] = np.interp(np.flatnonzero(bad), np.flatnonzero(~bad), x[~bad])
        y = _apply_process(self.op, self.p, x, fs)
        y[bad] = np.nan
        i0 = (a - lo) // step
        n = len(range(a, b, step))
        return y[i0:i0 + n].astype(np.float32)

    def read_raw(self, ch, s0: int, s1: int, step: int = 1) -> np.ndarray:
        n_total = self.n_samples
        a, b = max(0, s0), min(n_total, s1)
        n = max(0, -(-(s1 - s0) // step))
        out = np.full(n, np.nan, np.float32)
        if a < b:
            a = s0 + -(-(a - s0) // step) * step
            if self.op in PROCESS:
                r = self._process(a, b, step)
            else:
                ys = [self._operand(c, a, b, step) for c in self.operands]
                m = min(len(y) for y in ys)
                ys = [y[:m] for y in ys]
                if self.op == "diff":
                    r = ys[0] - ys[1]
                elif self.op == "sum":
                    r = np.sum(ys, axis=0)
                elif self.op == "mean":
                    r = np.mean(ys, axis=0)
                elif self.op == "norm":
                    r = np.sqrt(np.sum(np.square(ys), axis=0))
                elif self.op == "roll":          # bank : rotation autour de x
                    r = np.degrees(np.arctan2(ys[1], ys[2]))
                elif self.op == "pitch":         # élévation : angle de x avec l'horizontale
                    r = np.degrees(np.arctan2(-ys[0], np.sqrt(ys[1] ** 2 + ys[2] ** 2)))
                elif self.op == "imucal":        # axe calibré : row · (v − offset)
                    row = np.asarray(self.p.get("row", [1, 0, 0]), np.float64)
                    off = np.asarray(self.p.get("offset", [0, 0, 0]), np.float64)
                    r = sum(row[i] * (ys[i].astype(np.float64) - off[i]) for i in range(len(ys))).astype(np.float32)
                else:
                    raise ValueError(self.op)
            pos = (a - s0) // step
            out[pos:pos + len(r)] = r
        return out[:, None] if not np.isscalar(ch) else out


class DerivedFactory:
    """Construit (et met en cache) les voies d'un enregistrement à partir de specs.
    Si une clé « Groupe/Nom » est introuvable (autre jeu de données, EDF...),
    on cherche la voie par son nom seul : un layout se recharge ainsi sur des
    enregistrements de même montage."""

    def __init__(self, rec):
        self.rec = rec
        self.raw = {channel_key(c): c for c in rec.channels}
        self.by_name = {}
        for c in rec.channels:
            self.by_name.setdefault(c.name.lower(), c)
        self.cache: dict[str, Channel] = {}

    def raw_channel(self, key):
        c = self.raw.get(key)
        if c is None:
            c = self.by_name.get(key.split("/", 1)[-1].lower())
        return c

    def channel(self, spec) -> Channel | None:
        if spec["op"] == "ch":
            return self.raw_channel(spec["key"])
        k = spec_str(spec)
        if k in self.cache:
            return self.cache[k]
        ops = [self.channel(a) for a in spec["args"]]
        if any(o is None for o in ops):
            return None
        g = DerivedGroup(spec, ops)
        units = {o.unit for o in ops}
        unit = units.pop() if len(units) == 1 else ""
        if spec["op"] in ("roll", "pitch"):
            unit = "deg"
        elif spec["op"] == "sq" and unit:
            unit = unit + "²"
        elif spec["op"] == "instfreq":
            unit = "Hz"
        elif spec["op"] == "imucal":
            unit = spec.get("p", {}).get("unit", unit) or unit
        ch = Channel(spec_label(spec), g, 0, unit, 1.0, 0.0)
        ch.spec = spec
        g.channels.append(ch)
        self.cache[k] = ch
        return ch
