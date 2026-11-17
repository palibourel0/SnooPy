"""Appliquer une chaîne de prétraitement (à un groupe) ne doit pas changer la plage Y
choisie ; seuls les traitements qui changent la nature du signal repassent en auto."""
from pysleep.core.derived import apply_chain, base_spec
from pysleep.gui.process import _removes_dc, keeps_scale

RAW = {"op": "ch", "key": "G/C0"}
DESPIKE = [{"op": "despike", "p": {"amp": 1e-4, "width_ms": 10, "sign": 0}}]
HP = [{"op": "filter", "p": {"type": "hp", "f1": 0.5, "order": 4}}]
RMS = [{"op": "rms", "p": {"win": 1}}]


def test_scale_kept_for_shape_preserving_chains():
    assert keeps_scale(RAW, apply_chain(RAW, DESPIKE))
    assert keeps_scale(apply_chain(RAW, DESPIKE), apply_chain(RAW, DESPIKE + HP))
    assert not _removes_dc(apply_chain(RAW, DESPIKE))
    assert _removes_dc(apply_chain(RAW, HP))


def test_scale_reset_when_nature_changes():
    assert not keeps_scale(RAW, apply_chain(RAW, RMS))
    assert keeps_scale(base_spec(apply_chain(RAW, RMS)), RAW)       # retour au brut : même nature
    assert not keeps_scale(apply_chain(RAW, RMS), RAW)              # l'ancienne voie était une RMS
