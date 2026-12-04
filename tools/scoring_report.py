"""Rapport de concordance d'un ou plusieurs scorages (automatiques...) avec un scorage de
référence (manuel), sur des enregistrements .exp : matrices de concordance (effectifs et %),
sensibilité, spécificité, VPP, F1, kappa ; enregistrements réunis et un par un ; à la seconde
et par époque de la référence (vote majoritaire des secondes). Même calcul que Analyse ▸
Comparer des scorages (plugin scorecompare).

Ne fait que LIRE les .exp ; écrit un NOUVEAU fichier Markdown (et .csv à côté), jamais d'écrasement.

Usage : python tools/scoring_report.py <rapport.md> <a.exp> [<b.exp> ...]
        [--ref "manual"] (texte contenu dans le nom de la piste de référence)
        [--title "..."] [--note "texte libre ajouté sous le titre"]
Pistes comparées : toutes les autres pistes d'époques, sauf les hypnodensités ; un même nom
de piste dans plusieurs enregistrements = un même scorage (réunis dans le résumé).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:       # noqa: BLE001
    pass

from snoopy.io.exp import load_exp, unique_path  # noqa: E402
from snoopy.plugins.scorecompare import compare as K  # noqa: E402


def opt(name, default):
    if name in sys.argv:
        i = sys.argv.index(name)
        v = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return v
    return default


REF = opt("--ref", "manual").lower()
TITLE = opt("--title", "Scorage automatique : concordance avec le scorage manuel")
NOTE = opt("--note", "")
OUT, FILES = sys.argv[1], sys.argv[2:]

cmp, ref_name = None, ""
for path in FILES:
    rec = load_exp(path)
    tracks = K.epoch_tracks(rec)
    ref = next((t for t in tracks if REF in t.name.lower()), None)
    if ref is None:
        sys.exit(f"{path} : pas de piste de référence contenant « {REF} »")
    if cmp is None:
        cmp, ref_name = K.Comparison(K.ref_classes(ref)), ref.name
    name = os.path.basename(path).split("_")[0]
    for t in tracks:
        if t is not ref:
            cmp.add(name, rec, ref, t)
    print(f"{path} : référence « {ref.name} »")

path = unique_path(OUT)
with open(path, "w", encoding="utf-8") as fh:
    fh.write(K.markdown(cmp, title=TITLE, note=NOTE, ref_name=ref_name))
with open(unique_path(os.path.splitext(path)[0] + ".csv"), "w", encoding="utf-8", newline="") as fh:
    fh.write(K.csv_text(cmp))
print(f"rapport : {path}")
