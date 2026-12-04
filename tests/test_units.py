"""Unités des voies : majuscules / minuscules, préfixe déjà présent, unité au carré."""
import pytest

from snoopy.gui.display import UNIT_DEFAULTS, parse_unit, prefixable, unit_prefix


@pytest.fixture(autouse=True)
def _defaults():
    old = dict(UNIT_DEFAULTS)
    UNIT_DEFAULTS.clear()
    yield
    UNIT_DEFAULTS.clear()
    UNIT_DEFAULTS.update(old)


@pytest.mark.parametrize("u, canon, fac", [
    ("V", "V", 1.0), ("v", "V", 1.0), ("mV", "V", 1e-3), ("µV", "V", 1e-6), ("μV", "V", 1e-6),
    ("uV", "V", 1e-6), ("nV", "V", 1e-9), ("g", "g", 1.0), ("G", "g", 1.0), ("mg", "g", 1e-3),
    ("m", "m", 1.0), ("ms", "s", 1e-3), (" V ", "V", 1.0)])
def test_parse_unit(u, canon, fac):
    c, _, sq, f = parse_unit(u)
    assert c == canon and not sq and f == pytest.approx(fac)


@pytest.mark.parametrize("u", ["°C", "%", "bpm", "", "dB"])
def test_not_prefixable(u):
    assert not prefixable(u)
    assert unit_prefix(3.0, u) == (1.0, u)


def shown(v, u, p):
    f, s = unit_prefix(v, u, p)
    return pytest.approx(v / f), s                      # valeur affichée = valeur / facteur


def test_prefix_on_prefixed_data():
    assert shown(1.0, "mV", "µ") == (1e3, "µV")           # 1 mV = 1000 µV
    assert shown(1.0, "µV", "m") == (1e-3, "mV")
    assert shown(1.0, "mV", "") == (1e-3, "V")
    assert shown(0.05, "mV", "auto") == (50.0, "µV")
    assert shown(2.0, "v", "m") == (2e3, "mv")            # unité écrite telle quelle
    assert shown(0.01, "G", "m") == (10.0, "mG")
    assert shown(3e-4, "V", "auto") == (300.0, "µV")


def test_squared():
    assert shown(1.0, "mV²", "µ") == (1e6, "µV²")
