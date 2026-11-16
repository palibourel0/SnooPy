from .base import Channel, Group, Recording
from .exp import load_exp, write_exp_v2
from .edf import load_edf


def open_recording(path: str) -> Recording:
    """Ouvre un enregistrement selon son extension (.exp, .edf)."""
    ext = path.lower().rsplit(".", 1)[-1]
    if ext == "exp":
        return load_exp(path)
    if ext in ("edf", "rec"):
        return load_edf(path)
    raise ValueError(f"Format non supporté : .{ext}")


__all__ = ["Channel", "Group", "Recording", "load_exp", "load_edf", "write_exp_v2", "open_recording"]
