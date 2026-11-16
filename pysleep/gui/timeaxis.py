"""Temps : axe (graduations « rondes »), formats d'affichage et lecture d'une valeur
saisie. Un MODE commun à tous les affichages (axes, navigateur, barre d'état,
curseur, champ « Aller à ») :
  clock : heure d'horloge (« 18:07:15 », date à part)
  hms   : temps depuis le début (« +26:05:23 », « Jour 2 »)
  h / min / s : temps depuis le début en heures / minutes / secondes (« 26.09 h »)
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

import pyqtgraph as pg

SPACINGS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800,
            3600, 7200, 3 * 3600, 6 * 3600, 12 * 3600, 86400]

MODES = [("clock", "Heure d'horloge"), ("hms", "Depuis le début (h:min:s)"), ("h", "Depuis le début (heures)"),
         ("min", "Depuis le début (minutes)"), ("s", "Depuis le début (secondes)")]
UNIT = {"h": 3600.0, "min": 60.0, "s": 1.0}
MODE = "clock"


def set_mode(m):
    global MODE, RELATIVE
    MODE = m if m in dict(MODES) else "clock"
    RELATIVE = MODE != "clock"


RELATIVE = False      # compatibilité : True dès que le mode n'est pas l'heure d'horloge


def set_relative(on):
    set_mode("hms" if on else "clock")


def _dec(step):
    """Décimales utiles pour un pas donné (dans l'unité affichée)."""
    return max(0, min(6, -int(math.floor(math.log10(step))) if step > 0 else 0))


class TimeAxis(pg.AxisItem):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.start: datetime | None = None
        self.relative = False          # conservé (ancien bouton) ; le mode global fait foi
        self.enableAutoSIPrefix(False)

    def set_start(self, start: datetime | None):
        self.start = start
        self.picture = None
        self.update()

    def _offset(self) -> float:
        """Secondes depuis minuit du début : graduations alignées sur l'horloge."""
        if self.start is None or MODE != "clock":
            return 0.0
        m = self.start.replace(hour=0, minute=0, second=0, microsecond=0)
        return (self.start - m).total_seconds()

    def tickValues(self, minVal, maxVal, size):
        span = maxVal - minVal
        if span <= 0:
            return []
        target = max(2, size / 110)                 # ~1 graduation / 110 px
        if MODE in UNIT:                            # graduations « rondes » dans l'unité affichée
            u = UNIT[MODE]
            raw = span / u / target
            p10 = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
            major = next(m * p10 for m in (1, 2, 5, 10) if m * p10 >= raw) * u
            minor = major / 5
        else:
            major = next((s for s in SPACINGS if span / s <= target), SPACINGS[-1])
            i = SPACINGS.index(major)
            minor = SPACINGS[i - 1] if i > 0 else major / 2
        off = self._offset()

        def vals(sp):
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
            if MODE in UNIT:
                u = UNIT[MODE]
                out.append(f"{v / u:.{_dec(spacing / u)}f}")
            elif self.start is None or MODE == "hms":
                sign = "-" if v < 0 else "+"
                s = abs(v)
                h, r = divmod(s, 3600)
                m, sec = divmod(r, 60)
                out.append(f"{sign}{int(h)}:{int(m):02d}:{sec:0{6 if spacing < 1 else 2}.{3 if spacing < 1 else 0}f}")
            else:
                t = self.start + timedelta(seconds=float(v))
                txt = t.strftime("%H:%M:%S") + (f".{t.microsecond // 1000:03d}" if spacing < 1 else "")
                if spacing >= 3600 and t.hour == 0 and t.minute == 0:
                    txt = t.strftime("%d/%m %H:%M")
                out.append(txt)
        return out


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
    if start is None or MODE in UNIT:
        return ""
    if MODE == "hms":                                  # « Jour 1 », « Jour 1 → Jour 2 »
        from .i18n import tr
        a, b = int(t0 // 86400) + 1, int(max(t0, t1 - 1e-6) // 86400) + 1
        return f"{tr('Jour')} {a}" if a == b else f"{tr('Jour')} {a} → {tr('Jour')} {b}"
    a, b = start + timedelta(seconds=t0), start + timedelta(seconds=max(t0, t1 - 1e-6))
    if a.date() == b.date():
        return fmt_day(a)
    return f"{fmt_day(a, year=a.year != b.year)} → {fmt_day(b)}"


def fmt_clock(start: datetime | None, t: float, ms=True) -> str:
    """Un instant (s depuis le début) dans le format du mode courant."""
    if MODE in UNIT:
        u = UNIT[MODE]
        dec = {"h": 4 if ms else 3, "min": 3 if ms else 2, "s": 3 if ms else 1}[MODE]
        return f"{t / u:.{dec}f} {MODE}"
    if MODE == "hms" or start is None:
        return fmt_rel(t, ms)
    d = start + timedelta(seconds=t)
    return d.strftime("%H:%M:%S") + (f".{d.microsecond // 1000:03d}" if ms else "")


def axis_label() -> str:
    """Légende de l'axe des temps dans les modes « nombre » (h / min / s)."""
    from .i18n import tr
    return f"{tr('depuis le début')} ({MODE})" if MODE in UNIT else ""


def goto_hint() -> str:
    """Format attendu dans le champ « Aller à » pour le mode courant."""
    return {"clock": "hh:mm[:ss]  ou  jj/mm hh:mm", "hms": "+h:mm[:ss]", "h": "heures (ex. 26.5)",
            "min": "minutes (ex. 125)", "s": "secondes (ex. 3600)"}[MODE]


def parse_time(text: str, start: datetime | None, near: float = 0.0) -> float | None:
    """Valeur saisie (au format du mode courant) -> secondes depuis le début, ou None.

    clock : « 08:30 », « 08:30:15.5 », « 12/07 08:30 », « 12/07/2026 08:30 » ; une heure
    seule désigne l'occurrence la plus proche de `near` (la position actuelle)."""
    s = text.strip().replace(",", ".")
    if not s:
        return None
    try:
        if MODE in UNIT:
            return float(s.lstrip("+")) * UNIT[MODE]
        if MODE == "hms" or start is None:
            neg = s.startswith("-")
            parts = [float(p) for p in s.lstrip("+-").split(":")]
            if not 1 <= len(parts) <= 3:
                return None
            while len(parts) < 3:
                parts.append(0.0)
            v = parts[0] * 3600 + parts[1] * 60 + parts[2]
            return -v if neg else v
        m = re.fullmatch(r"(?:(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s+)?(\d{1,2}):(\d{2})(?::(\d{2}(?:\.\d+)?))?", s)
        if not m:
            return None
        dd, mo, yy, hh, mi, ss = m.groups()
        secs = int(hh) * 3600 + int(mi) * 60 + float(ss or 0)
        if dd:
            y = int(yy) + (2000 if yy and len(yy) == 2 else 0) if yy else start.year
            day = datetime(y, int(mo), int(dd), tzinfo=start.tzinfo)
            return (day - start).total_seconds() + secs
        base = start.replace(hour=0, minute=0, second=0, microsecond=0)
        cands = [(base + timedelta(days=k) - start).total_seconds() + secs for k in range(-1, 400)]
        return min(cands, key=lambda c: abs(c - near))
    except (ValueError, OverflowError):
        return None


def fmt_duration(s: float) -> str:
    if s < 1:
        return f"{s * 1000:.0f} ms"
    if s < 60:
        return f"{s:g} s"
    if s < 3600:
        return f"{s / 60:g} min"
    return f"{s / 3600:g} h"
