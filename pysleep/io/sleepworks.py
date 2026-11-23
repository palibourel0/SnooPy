"""Scorage ▸ Importer ▸ SleepWorks / NeuroWorks (Natus) : exports texte d'un scorage.

* Hypnogramme ``<nom>_hypno.csv`` (« ; », ASCII) ::

      position (epoch);absolute position (hh:mm:ss.ms);Default Staging Set ("stage")
      1;12:39:00.000;V

  Heure murale SANS date ; « ? » = époque non scorée.
* Événements ``<nom>_events.txt`` (UTF-16, tabulations) : en-tête « Date de création :
  12:39:00 07 oct., 2024 », puis ``Temps  Époque  Stade  Durée  Titre`` ; durée « m:ss.s »
  (vide pour les notes : début / fin d'enregistrement, analyseur...).

La date vient de l'en-tête des événements (fichier voisin de même préfixe pour un
hypnogramme seul), sinon de l'enregistrement ouvert ; les heures passent minuit dans
l'ordre du fichier. Les fichiers d'origine ne sont pas modifiés."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

UNSCORED = {"?", "NE", ""}
# ordre et couleurs des stades connus (les autres suivent, dans l'ordre d'apparition)
STAGE_ORDER = ["V", "W", "N1", "N2", "N3", "N4", "SP", "R", "REM"]
STAGE_COLORS = {"V": "#e0af68", "W": "#e0af68", "N1": "#7dcfff", "N2": "#2ac3de", "N3": "#3d59a1",
                "N4": "#283a75", "SP": "#f7768e", "R": "#f7768e", "REM": "#f7768e"}
EVENT_COLORS = ["#ff9e64", "#bb9af7", "#9ece6a", "#f7768e", "#7dcfff", "#e0af68"]
MONTHS = {"jan": 1, "janv": 1, "fév": 2, "fev": 2, "févr": 2, "fevr": 2, "feb": 2, "mar": 3, "mars": 3,
          "avr": 4, "apr": 4, "mai": 5, "may": 5, "juin": 6, "jun": 6, "juil": 7, "jul": 7, "aoû": 8,
          "aou": 8, "août": 8, "aout": 8, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11,
          "déc": 12, "dec": 12}


@dataclass
class SleepWorksHypno:
    path: str
    epoch: float                                   # s
    tod: list = field(default_factory=list)        # secondes depuis minuit (heure murale)
    stages: list = field(default_factory=list)     # libellés (« ? » = non scoré)


@dataclass
class SleepWorksEvents:
    path: str
    created: datetime | None                       # « Date de création » (heure murale)
    rows: list = field(default_factory=list)       # (secondes depuis minuit, durée s, stade, titre)


def _read_text(path):
    raw = open(path, "rb").read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    if len(raw) > 3 and raw[1:2] == b"\x00" and raw[3:4] == b"\x00":
        return raw.decode("utf-16-le")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _tod(s):
    """« hh:mm:ss[.ms] » -> secondes depuis minuit (None si illisible)."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2}):(\d{2}(?:[.,]\d+)?)\s*", s or "")
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3).replace(",", "."))


def _duration(s):
    """« m:ss.s » / « h:mm:ss.s » / « ss.s » -> secondes (0 si vide)."""
    s = (s or "").strip().replace(",", ".")
    if not s:
        return 0.0
    try:
        v = 0.0
        for p in s.split(":"):
            v = v * 60 + float(p)
        return v
    except ValueError:
        return 0.0


def parse_created(s):
    """« 12:39:00 07 oct., 2024 » (ou « 07 Oct 2024 12:39:00 ») -> datetime, sinon None."""
    s = (s or "").strip().lower()
    t = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    d = re.search(r"(\d{1,2})\s+([a-zéèûô]+)\.?,?\s+(\d{4})", s)
    if not d:
        return None
    mon = MONTHS.get(d.group(2).rstrip(".")) or MONTHS.get(d.group(2)[:3])
    if not mon:
        return None
    hh, mm, ss = (int(t.group(1)), int(t.group(2)), int(t.group(3) or 0)) if t else (0, 0, 0)
    try:
        return datetime(int(d.group(3)), mon, int(d.group(1)), hh, mm, ss)
    except ValueError:
        return None


def is_hypno_file(path):
    try:
        first = _read_text(path).lstrip().splitlines()[0].lower()
    except (OSError, IndexError):
        return False
    return first.startswith("position (epoch)") or ("epoch" in first and "stage" in first and ";" in first)


def read_hypno_csv(path) -> SleepWorksHypno:
    lines = [ln for ln in _read_text(path).splitlines() if ln.strip()]
    if not lines or not is_hypno_file(path):
        raise ValueError(f"{os.path.basename(path)} : pas un hypnogramme SleepWorks "
                         "(1re ligne attendue : « position (epoch);absolute position... »)")
    h = SleepWorksHypno(os.path.abspath(path), 30.0)
    for ln in lines[1:]:
        p = ln.split(";")
        if len(p) < 3:
            continue
        t = _tod(p[1])
        if t is None:
            continue
        h.tod.append(t)
        h.stages.append(p[2].strip())
    if not h.tod:
        raise ValueError(f"{os.path.basename(path)} : aucune époque lue")
    d = [(b - a) % 86400 for a, b in zip(h.tod, h.tod[1:])]
    d = sorted(x for x in d if x > 0)
    if d:
        h.epoch = round(d[len(d) // 2], 3)
    return h


def read_events_txt(path) -> SleepWorksEvents:
    lines = _read_text(path).splitlines()
    ev = SleepWorksEvents(os.path.abspath(path), None)
    header = None
    for i, ln in enumerate(lines):
        p = [x.strip() for x in ln.split("\t")]
        if header is None:
            low = ln.lower()
            if "date de création" in low or "creation date" in low or "date created" in low:
                ev.created = parse_created(ln.split(":", 1)[1] if ":" in ln else ln)
            if len(p) >= 5 and p[0].lower() in ("temps", "time") and any("titre" in x.lower() or "title" in x.lower()
                                                                     for x in p):
                header = [x.lower() for x in p]
            continue
        if len(p) < 2:
            continue
        t = _tod(p[0])
        if t is None:
            continue

        def col(names, default=""):
            for k, h in enumerate(header):
                if any(h.startswith(n) for n in names) and k < len(p):
                    return p[k]
            return default
        ev.rows.append((t, _duration(col(("durée", "duree", "duration"))), col(("stade", "stage")),
                        col(("titre", "title", "event"))))
    if header is None:
        raise ValueError(f"{os.path.basename(path)} : pas une liste d'événements SleepWorks "
                         "(colonnes « Temps  Époque  Stade  Durée  Titre » attendues)")
    return ev


def session_key(path):
    """Préfixe commun aux deux fichiers d'un scorage (« B1M1_D01 »)."""
    fn = os.path.basename(path)
    low = fn.lower()
    for suf in ("_hypno.csv", "_events.txt"):
        if low.endswith(suf):
            return fn[:-len(suf)]
    return os.path.splitext(fn)[0]


def partner(path):
    """Fichier voisin : <préfixe>_events.txt pour <préfixe>_hypno.csv et inversement."""
    d, fn = os.path.split(path)
    low = fn.lower()
    for a, b in (("_hypno.csv", "_events.txt"), ("_events.txt", "_hypno.csv")):
        if low.endswith(a):
            p = os.path.join(d, fn[:-len(a)] + b)
            return p if os.path.isfile(p) else None
    return None


def absolute_times(tods, day: date):
    """Heures murales successives -> datetimes naïfs ; passage de minuit dans l'ordre."""
    out, base, prev = [], datetime.combine(day, time()), None
    for t in tods:
        if prev is not None and t < prev - 1:           # heure qui recule : jour suivant
            base += timedelta(days=1)
        prev = t
        out.append(base + timedelta(seconds=t))
    return out


def guess_day(first_tod, rec_start):
    """Sans date : jour qui place la 1re heure au plus près du début de l'enregistrement."""
    if rec_start is None:
        return None
    d0 = rec_start.replace(tzinfo=None)
    cands = [datetime.combine(d0.date() + timedelta(days=k), time()) + timedelta(seconds=first_tod)
             for k in (-1, 0, 1)]
    return min(cands, key=lambda c: abs((c - d0).total_seconds())).date()


def default_day(hypno, events, rec_start):
    """(jour de la 1re heure, origine : "header" | "recording" | None) : « Date de création »
    des événements (si la 1re heure est le lendemain, jour suivant), sinon le jour le plus
    proche du début de l'enregistrement."""
    rows = events.rows if events is not None else []
    first = hypno.tod[0] if hypno is not None else (rows[0][0] if rows else 0.0)
    created = events.created if events is not None else None
    if created is not None:
        midnight = created.replace(hour=0, minute=0, second=0, microsecond=0)
        if abs((created - midnight).total_seconds() - first) > 12 * 3600:
            return guess_day(first, created), "header"
        return created.date(), "header"
    d = guess_day(first, rec_start)
    return d, ("recording" if d is not None else None)


def stage_states(labels):
    """États PySleep : 0 = non scoré, puis les stades connus dans l'ordre, puis les autres."""
    from ..scoring.tracks import State
    seen = [s for s in dict.fromkeys(labels) if s not in UNSCORED]
    order = [s for s in STAGE_ORDER if s in seen] + [s for s in seen if s not in STAGE_ORDER]
    states = [State(0, "Not scored", "0", "#808080")]
    for k, s in enumerate(order, 1):
        states.append(State(k, s, str(k) if k < 10 else "", STAGE_COLORS.get(s, EVENT_COLORS[k % len(EVENT_COLORS)])))
    return states, {s: k for k, s in enumerate(order, 1)}


def _rel(rec, dt):
    """datetime naïf (heure murale de l'enregistrement) -> s depuis le début."""
    st = rec.start
    if st.tzinfo is not None:
        dt = dt.replace(tzinfo=st.tzinfo)
    return (dt - st).total_seconds()


def _items(x, day):
    return [(x, day)] if isinstance(x, (SleepWorksHypno, SleepWorksEvents)) else list(x)


def import_hypnogram(rec, h, day: date | None = None, name="Hypnogram"):
    """Nouvelle piste d'hypnogramme (fichiers neufs dans Events/) ; `h` : un hypnogramme
    (avec `day`) ou plusieurs [(hypnogramme, jour)] réunis dans la MÊME piste (un fichier
    par jour). Renvoie (piste, s scorées dans l'enregistrement)."""
    from .exp import _free_name, new_epoch_track
    items = _items(h, day)
    epochs = {x.epoch for x, _d in items}
    if len(epochs) > 1:
        raise ValueError("Durées d'époque différentes entre les fichiers : "
                         + ", ".join(f"{e:g} s" for e in sorted(epochs)))
    epoch = epochs.pop()
    states, code = stage_states([s for x, _d in items for s in x.stages])
    t = new_epoch_track(rec, _free_name(rec, name), states, epoch=epoch, rate=1.0, default=0)
    n = 0.0
    for x, d in items:
        for dt, s in zip(absolute_times(x.tod, d), x.stages):
            c = code.get(s)
            if not c:
                continue
            a = _rel(rec, dt)
            b = a + epoch
            if b <= t.origin or a >= t.end:
                continue
            t.set_range(a, b, c)
            n += min(b, t.end) - max(a, t.origin)
    t.source = items[0][0].path if len(items) == 1 else os.path.dirname(items[0][0].path)
    t.meta = {"import": "SleepWorks", "files": ", ".join(os.path.basename(x.path) for x, _d in items)}
    t.dirty = True
    t.save()
    rec._tracks_meta_changed = True
    return t, n


def import_events(rec, ev, day: date | None = None, name="Scored events", notes_name=None):
    """Événements avec durée -> piste d'événements (un état par titre, stade en
    commentaire) ; notes sans durée -> piste de marqueurs si `notes_name`. `ev` : un
    fichier (avec `day`) ou plusieurs [(événements, jour)] réunis dans les mêmes pistes.
    Renvoie (pistes, nombre d'événements, nombre de notes)."""
    from .exp import _free_name, new_event_track, new_marker_track
    items = _items(ev, day)
    with_d, notes = [], []
    for x, d in items:
        times = absolute_times([r[0] for r in x.rows], d)
        with_d += [(dt, r) for dt, r in zip(times, x.rows) if r[1] > 0]
        notes += [(dt, r) for dt, r in zip(times, x.rows) if r[1] <= 0]
    src = items[0][0].path if len(items) == 1 else os.path.dirname(items[0][0].path)
    from ..scoring.tracks import State
    made, ne, nn = [], 0, 0
    if with_d:
        titles = list(dict.fromkeys(r[3] or "Event" for _dt, r in with_d))
        states = [State(k, s, str(k) if k < 10 else "", EVENT_COLORS[(k - 1) % len(EVENT_COLORS)])
                  for k, s in enumerate(titles, 1)]
        t = new_event_track(rec, _free_name(rec, name), states)
        for dt, r in with_d:
            a = _rel(rec, dt)
            if a + r[1] <= 0 or a >= rec.duration:
                continue
            t.add(a, a + r[1], titles.index(r[3] or "Event") + 1, r[2] if r[2] not in UNSCORED else "")
            ne += 1
        t.source = src
        t.save()
        made.append(t)
    if notes_name and notes:
        titles = list(dict.fromkeys(r[3] or "Note" for _dt, r in notes))
        states = [State(k, s, "", EVENT_COLORS[(k - 1) % len(EVENT_COLORS)]) for k, s in enumerate(titles, 1)]
        m = new_marker_track(rec, _free_name(rec, notes_name), states)
        for dt, r in notes:
            a = _rel(rec, dt)
            if 0 <= a <= rec.duration:
                m.add(a, titles.index(r[3] or "Note") + 1)
                nn += 1
        m.save()
        made.append(m)
    rec._tracks_meta_changed = True
    return made, ne, nn
