"""Agreement report of one or more scorings (automatic...) against a reference scoring (manual),
on .exp recordings: confusion matrices (counts and %), sensitivity, specificity, PPV, F1, kappa;
recordings pooled and one by one; per second and per reference epoch (majority vote of the
seconds). Same computation as Analysis > Compare scorings (plugin scorecompare).

Only READS the .exp files; writes a NEW Markdown file (and a .csv next to it), never overwrites.

Usage: python tools/scoring_report.py <report.md> <a.exp> [<b.exp> ...]
       [--ref "manual"] (text contained in the name of the reference track)
       [--title "..."] [--note "free text added under the title"]
Compared tracks: all other epoch tracks, except hypnodensities; the same track name in several
recordings = the same scoring (pooled in the summary).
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
TITLE = opt("--title", "Automatic scoring: agreement with the manual scoring")
NOTE = opt("--note", "")
OUT, FILES = sys.argv[1], sys.argv[2:]

cmp, ref_name = None, ""
for path in FILES:
    rec = load_exp(path)
    tracks = K.epoch_tracks(rec)
    ref = next((t for t in tracks if REF in t.name.lower()), None)
    if ref is None:
        sys.exit(f"{path}: no reference track containing \"{REF}\"")
    if cmp is None:
        cmp, ref_name = K.Comparison(K.ref_classes(ref)), ref.name
    name = os.path.basename(path).split("_")[0]
    for t in tracks:
        if t is not ref:
            cmp.add(name, rec, ref, t)
    print(f"{path}: reference \"{ref.name}\"")

path = unique_path(OUT)
with open(path, "w", encoding="utf-8") as fh:
    fh.write(K.markdown(cmp, title=TITLE, note=NOTE, ref_name=ref_name))
with open(unique_path(os.path.splitext(path)[0] + ".csv"), "w", encoding="utf-8", newline="") as fh:
    fh.write(K.csv_text(cmp))
print(f"report: {path}")
