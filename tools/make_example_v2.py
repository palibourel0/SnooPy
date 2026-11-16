"""Crée un .exp v2 multi-groupes pointant directement sur les .bin bruts Phynitty
(Ephy / Aux / Imu / Oxym), sans fusion ni ré-échantillonnage.

Les calibrations sont reprises du .exp fusionné (v1) ; pour l'Oxym (24 bits
non signé), AdcZero/Range sont choisis pour reproduire exactement la
conversion de MergeBinFiles.m : int16 = ADC/8 - 32768, Range/8.

Pistes de scorage : l'hypnogramme existant (.H du fusionné, 1 Hz, 30 s) +
une piste d'événements continue vide, pour l'exemple.

Usage :
    python tools/make_example_v2.py "<dossier brut>" "<.exp fusionné>"
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io.exp import (format_tstart, load_exp, new_event_track, new_marker_track,  # noqa: E402
                            save_exp, write_exp_v2)
from pysleep.scoring import State  # noqa: E402

raw_dir, merged_exp = sys.argv[1], sys.argv[2]
merged = load_exp(merged_exp)
cal = {c.name: c.meta for c in merged.channels}
t0 = merged.start
stamp = os.path.basename(merged.groups[0].segments[0].path).split("_", 2)[-1]   # 2026-..-880.bin

UNITS = {"Acc": "g", "Gyr": "deg/s", "Mag": "uT"}


def unit_for(name):
    if name[:1] in ("D", "M") and name[1:].isdigit():
        return "V"
    return next((u for k, u in UNITS.items() if name.startswith(k)), "")


def group(name, fs, dtype, chans, **over):
    fname = f"PA_{name}_{stamp}"
    path = os.path.join(raw_dir, fname)
    nb = {"int16": 2, "uint24": 3}[dtype]
    dur_ms = os.path.getsize(path) / nb / len(chans) / fs * 1000
    chs = []
    for c in chans:
        m = cal[c]
        d = {"Name": c, "Unit": unit_for(c), "Offset": m["offset"], "Gain": m["gain"],
             "AcquisitionRangeMax": m["range"], "AdcZero": 0}
        d.update(over)
        chs.append(d)
    return {"Name": name, "SamplingRate": fs, "AcquisitionType": dtype, "NbChan": len(chans),
            "Files": [{"FileName": fname, "TStart": format_tstart(t0), "Duration": dur_ms}],
            "Channels": chs}


names = [c.name for c in merged.channels]
groups = [
    group("Ephy", 256, "int16", names[0:16]),
    group("Aux", 32, "int16", names[16:19]),
    group("Imu", 64, "int16", names[19:28]),
    # Oxym : phys = (ADC - 2^18) * 4800 / 2^24  ==  (ADC/8 - 32768) * 150 / 2^16
    group("Oxym", 128, "uint24", names[28:34], AdcZero=2 ** 18, AcquisitionRangeMax=150 * 32),
]

hypno = merged.tracks[0]          # piste Epoch issue du <Hypnogram> v1 (fichier .H existant, non modifié)
out = os.path.join(raw_dir, "PA wake v2.exp")
write_exp_v2(out, groups, name=merged.meta.get("name", ""), tracks=[hypno])

# on rouvre le v2 et on ajoute une piste continue (exemple), puis réécriture complète
rec = load_exp(out)
new_event_track(rec, "Evenements", [State(1, "Artefact", "a", "#ff0000"),
                                    State(2, "Micro-eveil", "m", "#ffa500")])
new_marker_track(rec, "Marqueurs", [State(1, "Stim", "s", "#00c000"), State(2, "Note", "n", "#ffff00")])
save_exp(rec)
print("écrit :", out)
print(rec.summary())
