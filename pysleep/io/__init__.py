from .base import Channel, Group, Recording
from .exp import attach_tracks, load_exp, write_exp, write_exp_v2
from .edf import load_edf


# lecteurs ajoutés par des plugins : extension (sans point) -> (fonction, libellé)
READERS: dict[str, tuple] = {}


def register_reader(extensions, open_func, label=""):
    """Ajoute un lecteur d'enregistrement (plugins) ; renvoie de quoi l'annuler."""
    if isinstance(extensions, str):
        extensions = [extensions]
    exts = [e.lower().lstrip(".") for e in extensions]
    for e in exts:
        if e in ("exp", "edf", "rec") or e in READERS:
            raise ValueError(f"extension déjà prise en charge : .{e}")
    for e in exts:
        READERS[e] = (open_func, label)
    return lambda: [READERS.pop(e, None) for e in exts]


def open_recording(path: str) -> Recording:
    """Ouvre un enregistrement selon son extension (.exp, .edf, ou lecteur d'un plugin)."""
    ext = path.lower().rsplit(".", 1)[-1]
    if ext in READERS:
        return READERS[ext][0](path)
    if ext == "exp":
        return load_exp(path)
    if ext in ("edf", "rec"):
        rec = load_edf(path)
        attach_tracks(rec)                  # pistes de scorage de Events/ (à côté de l'EDF)
        return rec
    raise ValueError(f"Format non supporté : .{ext}")


__all__ = ["register_reader", "READERS", "Channel", "Group", "Recording", "load_exp", "load_edf", "write_exp_v2", "open_recording"]
