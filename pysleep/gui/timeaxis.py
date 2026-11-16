"""Axe des temps en heure d'horloge, graduations « rondes » (1 s, 5 s, 1 min, 1 h...)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pyqtgraph as pg

SPACINGS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800,
            3600, 7200, 3 * 3600, 6 * 3600, 12 * 3600, 86400]


class TimeAxis(pg.AxisItem):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.start: datetime | None = None
        self.relative = False          # True : temps écoulé ; False : heure d'horloge
        self.enableAutoSIPrefix(False)

    def set_start(self, start: datetime | None):
        self.start = start
        self.picture = None
        self.update()

    def _offset(self) -> float:
        """Secondes depuis minuit du début : graduations alignées sur l'horloge."""
        if self.start is None or self.relative:
            return 0.0
        m = self.start.replace(hour=0, minute=0, second=0, microsecond=0)
        return (self.start - m).total_seconds()

    def tickValues(self, minVal, maxVal, size):
        span = maxVal - minVal
        if span <= 0:
            return []
        target = max(2, size / 110)                 # ~1 graduation / 110 px
        major = next((s for s in SPACINGS if span / s <= target), SPACINGS[-1])
        i = SPACINGS.index(major)
        minor = SPACINGS[i - 1] if i > 0 else major / 2
        off = self._offset()

        def vals(sp):
            import math
            k0 = math.ceil((minVal + off) / sp)
            k1 = math.floor((maxVal + off) / sp)
            if k1 - k0 > 2000:
                return []
            return [k * sp - off for k in range(k0, k1 + 1)]
        self._major = major
        return [(major, vals(major)), (minor, vals(minor))]

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            if self.start is None or self.relative:
                s = v
                sign = "-" if s < 0 else ""
                s = abs(s)
                h, r = divmod(s, 3600)
                m, sec = divmod(r, 60)
                txt = f"{sign or '+'}{int(h)}:{int(m):02d}:{sec:0{6 if spacing < 1 else 2}.{3 if spacing < 1 else 0}f}"
            else:
                t = self.start + timedelta(seconds=float(v))
                txt = t.strftime("%H:%M:%S") + (f".{t.microsecond // 1000:03d}" if spacing < 1 else "")
                if spacing >= 3600 and t.hour == 0 and t.minute == 0:
                    txt = t.strftime("%d/%m %H:%M")
            out.append(txt)
        return out


RELATIVE = False      # mode « temps écoulé depuis le début » (bouton ⏱ Relatif) pour TOUS les affichages


def set_relative(on):
    global RELATIVE
    RELATIVE = bool(on)


def fmt_rel(t: float, ms=True) -> str:
    """Temps écoulé depuis le début : « +26:05:23 » (heures au-delà de 24)."""
    sign = "-" if t < 0 else "+"
    t = abs(t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{sign}{int(h)}:{int(m):02d}:" + (f"{s:06.3f}" if ms else f"{int(s):02d}")


DAYS = {"fr": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"],
        "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]}


def fmt_day(d: datetime, year=True) -> str:
    """« samedi 25/10/2026 » (ou en anglais selon la langue de l'interface)."""
    from .i18n import LANG
    return f"{DAYS.get(LANG, DAYS['en'])[d.weekday()]} {d:%d/%m}" + (f"/{d:%Y}" if year else "")


def fmt_day_range(start: datetime | None, t0: float, t1: float) -> str:
    if start is None:
        return ""
    if RELATIVE:                                       # « Jour 1 », « Jour 1 → Jour 2 »
        from .i18n import tr
        a, b = int(t0 // 86400) + 1, int(max(t0, t1 - 1e-6) // 86400) + 1
        return f"{tr('Jour')} {a}" if a == b else f"{tr('Jour')} {a} → {tr('Jour')} {b}"
    a, b = start + timedelta(seconds=t0), start + timedelta(seconds=max(t0, t1 - 1e-6))
    if a.date() == b.date():
        return fmt_day(a)
    return f"{fmt_day(a, year=a.year != b.year)} → {fmt_day(b)}"


def fmt_clock(start: datetime | None, t: float, ms=True) -> str:
    if RELATIVE:
        return fmt_rel(t, ms)
    if start is None:
        return f"{t:.3f} s"
    d = start + timedelta(seconds=t)
    return d.strftime("%H:%M:%S") + (f".{d.microsecond // 1000:03d}" if ms else "")


def fmt_duration(s: float) -> str:
    if s < 1:
        return f"{s * 1000:.0f} ms"
    if s < 60:
        return f"{s:g} s"
    if s < 3600:
        return f"{s / 60:g} min"
    return f"{s / 3600:g} h"
