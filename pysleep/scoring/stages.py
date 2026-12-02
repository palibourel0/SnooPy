"""Outils communs aux imports d'hypnogrammes (SleepWorks, YouSleep… et plugins) :
états d'une piste à partir de libellés de stades, heure murale -> temps de l'enregistrement.
Exposés aux plugins par pysleep.plugin (stage_states, wall_seconds)."""
from __future__ import annotations

UNSCORED = {"?", "NE", ""}
# ordre et couleurs des stades connus (les autres suivent, dans l'ordre d'apparition)
STAGE_ORDER = ["V", "W", "N1", "N2", "N3", "N4", "SP", "R", "REM"]
STAGE_COLORS = {"V": "#e0af68", "W": "#e0af68", "N1": "#7dcfff", "N2": "#2ac3de", "N3": "#3d59a1",
                "N4": "#283a75", "SP": "#f7768e", "R": "#f7768e", "REM": "#f7768e"}
OTHER_COLORS = ["#ff9e64", "#bb9af7", "#9ece6a", "#f7768e", "#7dcfff", "#e0af68"]


def stage_states(labels, unscored=UNSCORED):
    """Libellés de stades -> (états PySleep, {libellé: code}) : 0 = non scoré, puis les
    stades connus dans l'ordre (W, N1, N2, N3, R…), puis les autres dans l'ordre d'apparition."""
    from .tracks import State
    seen = [s for s in dict.fromkeys(labels) if s not in unscored]
    order = [s for s in STAGE_ORDER if s in seen] + [s for s in seen if s not in STAGE_ORDER]
    states = [State(0, "Not scored", "0", "#808080")]
    for k, s in enumerate(order, 1):
        states.append(State(k, s, str(k) if k < 10 else "",
                            STAGE_COLORS.get(s, OTHER_COLORS[k % len(OTHER_COLORS)])))
    return states, {s: k for k, s in enumerate(order, 1)}


def wall_seconds(rec, dt):
    """datetime naïf (heure murale de l'enregistrement) -> secondes depuis le début de
    l'enregistrement (le fuseau éventuel de dt est ignoré : heure murale)."""
    st = rec.start
    if st.tzinfo is not None:
        dt = dt.replace(tzinfo=st.tzinfo)
    return (dt - st).total_seconds()
