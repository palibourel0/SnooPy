"""Fusion de pistes de scorage de même type ET de même définition (mêmes états : codes et
noms). Le résultat va dans une piste destination (nouvelle) ; les pistes sources ne
changent pas.

* Hypnogrammes : même durée d'époque et même fréquence de stockage. Une valeur scorée
  (≠ valeur par défaut) d'une source remplit la destination là où elle n'est pas scorée ;
  si deux sources ont scoré différemment le même instant, la PREMIÈRE garde sa valeur
  (conflit compté).
* Événements / marqueurs : réunion des listes ; un doublon exact n'est gardé qu'une fois."""
from __future__ import annotations

from .tracks import EpochTrack, Event, EventTrack, Marker, MarkerTrack


def definition(track):
    return {(int(s.code), s.label) for s in track.states}


def can_merge(a, b) -> str:
    """'' si les deux pistes peuvent être fusionnées, sinon la raison."""
    if a.kind != b.kind:
        return "types différents"
    if definition(a) != definition(b):
        only_a = sorted(definition(a) - definition(b))
        only_b = sorted(definition(b) - definition(a))
        parts = []
        if only_a:
            parts.append(f"{a.name} : " + ", ".join(f"{c} {l}" for c, l in only_a))
        if only_b:
            parts.append(f"{b.name} : " + ", ".join(f"{c} {l}" for c, l in only_b))
        return "définitions différentes (" + " ; ".join(parts) + ")"
    if isinstance(a, EpochTrack) and (abs(a.epoch - b.epoch) > 1e-9 or abs(a.rate - b.rate) > 1e-9):
        return f"époques différentes ({a.epoch:g} s · {a.rate:g} Hz / {b.epoch:g} s · {b.rate:g} Hz)"
    return ""


def merge_into(dest, sources) -> dict:
    """Copie le scorage des `sources` (dans l'ordre : la 1re prime) dans `dest`.
    Renvoie {"items": valeurs / événements / marqueurs ajoutés, "conflicts": …, "duplicates": …}."""
    st = {"items": 0, "conflicts": 0, "duplicates": 0}
    if isinstance(dest, EpochTrack):
        for s in sources:
            off = int(round((s.origin - dest.origin) * dest.rate))     # index de s.values[0] dans dest
            a0, b0 = max(0, off), min(len(dest.values), off + len(s.values))
            if b0 <= a0:
                continue
            src = s.values[a0 - off:b0 - off]
            cur = dest.values[a0:b0]
            scored = src != s.default
            free = cur == dest.default
            put = scored & free
            cur[put] = src[put]
            st["items"] += int(put.sum())
            st["conflicts"] += int((scored & ~free & (cur != src)).sum())
        st["items"] = int(round(st["items"] / max(1e-9, dest.rate * dest.epoch)))      # en époques
        st["conflicts"] = int(round(st["conflicts"] / max(1e-9, dest.rate * dest.epoch)))
    elif isinstance(dest, EventTrack):
        seen = {(round(e.start, 6), round(e.end, 6), e.code, e.channel) for e in dest.events}
        for s in sources:
            for e in s.events:
                k = (round(e.start, 6), round(e.end, 6), e.code, e.channel)
                if k in seen:
                    st["duplicates"] += 1
                    continue
                seen.add(k)
                dest.events.append(Event(e.start, e.end, e.code, e.comment, e.channel))
                st["items"] += 1
        dest._reindex()                    # tri + durée maximale (recherche des événements visibles)
    elif isinstance(dest, MarkerTrack):
        seen = {(round(m.time, 6), m.code) for m in dest.markers}
        for s in sources:
            for m in s.markers:
                k = (round(m.time, 6), m.code)
                if k in seen:
                    st["duplicates"] += 1
                    continue
                seen.add(k)
                dest.markers.append(Marker(m.time, m.code, m.comment))
                st["items"] += 1
        dest.markers.sort(key=lambda m: m.time)
    dest.dirty = True
    return st
