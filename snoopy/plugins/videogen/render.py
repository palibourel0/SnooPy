"""Génération de vidéos annotées (équivalent de VideoGeneration.m de SlipAnalysis).

Chaque image de sortie assemble, de haut en bas :
  * la ou les vidéos (une case par caméra, recadrage optionnel) ;
  * un bandeau d'hypnogramme avec l'état courant et l'heure ;
  * les voies choisies, fenêtre glissante centrée sur l'instant courant (trait
    rouge), mêmes échelles que l'affichage ; temps-fréquence pour les bandes TF ;
    événements détectés superposés sur leur voie.
La lecture est en temps réel : une image toutes les 1/fps s d'enregistrement.

Les morceaux (« bouts ») viennent des états d'une piste d'époques, des types
d'une piste d'événements, ou d'une plage unique ; marge avant / après.
Sortie : un fichier par bout, ou un seul fichier « -AllBouts », et un tableau
« _Bouts Information.csv ». Le son de la 1re caméra peut être ajouté.
"""
from __future__ import annotations

import bisect
import csv
import os
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np

FORMATS = {                         # clé -> (extension, codec vidéo, codec audio, options)
    "mp4": (".mp4", "libx264", "aac", {"crf": "20", "preset": "veryfast"}),
    "avi_mpeg4": (".avi", "mpeg4", "libmp3lame", {"qscale": "3"}),
    "avi_mjpeg": (".avi", "mjpeg", "pcm_s16le", {"qscale": "3"}),
}
AUDIO_RATE = 48000

# Résolutions standard (en paysage ; le portrait inverse largeur et hauteur), jusqu'à la 4K.
RESOLUTIONS = {
    "16:9": [("nHD", 640, 360), ("FWVGA 480p", 854, 480), ("HD 720p", 1280, 720), ("HD+", 1600, 900),
             ("Full HD 1080p", 1920, 1080), ("QHD 1440p", 2560, 1440), ("QHD+", 3200, 1800),
             ("4K UHD", 3840, 2160)],
    "4:3": [("VGA", 640, 480), ("SVGA", 800, 600), ("XGA", 1024, 768), ("SXGA-", 1280, 960),
            ("UXGA", 1600, 1200), ("QXGA", 2048, 1536), ("4K 4:3", 2880, 2160)],
    "16:10": [("WXGA", 1280, 800), ("WXGA+", 1440, 900), ("WSXGA+", 1680, 1050), ("WUXGA", 1920, 1200),
              ("WQXGA", 2560, 1600), ("WQUXGA", 3840, 2400)],
    "3:2": [("720p 3:2", 1080, 720), ("960p 3:2", 1440, 960), ("1440p 3:2", 2160, 1440), ("2160p 3:2", 3240, 2160)],
    "5:4": [("SXGA", 1280, 1024), ("QSXGA", 2560, 2048)],
    "21:9": [("UW-FHD", 2560, 1080), ("UW-QHD", 3440, 1440), ("UW-4K", 3840, 1600)],
    "1:1": [("720 × 720", 720, 720), ("1080 × 1080", 1080, 1080), ("1440 × 1440", 1440, 1440),
            ("2160 × 2160", 2160, 2160)],
}


def find_resolution(w, h):
    """(ratio, index, portrait) d'une taille standard, ou None."""
    for ratio, lst in RESOLUTIONS.items():
        for i, (_n, rw, rh) in enumerate(lst):
            if (w, h) == (rw, rh):
                return ratio, i, False
            if (w, h) == (rh, rw) and rw != rh:
                return ratio, i, True
    return None


def even_size(w, h):
    """Taille acceptée par les encodeurs (yuv420p) : largeur et hauteur paires."""
    return max(2, int(w) // 2 * 2), max(2, int(h) // 2 * 2)


# ---------------------------------------------------------------------------
# Morceaux
# ---------------------------------------------------------------------------
@dataclass
class Bout:
    start: float                    # s, sans la marge
    end: float
    label: str = ""

    def padded(self, before, after, duration):
        return max(0.0, self.start - before), min(duration, self.end + after)


def bouts_from_epochs(track, codes, t0, t1, min_dur=0.0) -> list[Bout]:
    """Plages continues où la piste d'époques vaut l'un des codes, dans [t0, t1]."""
    codes = set(codes)
    out = []
    for a, b, code in track.segments(t0, t1):
        if code not in codes:
            continue
        a, b = max(a, t0), min(b, t1)
        lab = track.label(code)
        if out and abs(out[-1].end - a) < 1e-6:             # états choisis contigus : un seul morceau
            out[-1].end = b
            if lab not in out[-1].label.split("-"):
                out[-1].label += "-" + lab
        else:
            out.append(Bout(a, b, lab))
    return [x for x in out if x.end - x.start >= min_dur and x.end > x.start]


def bouts_from_events(track, codes, t0, t1, min_dur=0.0) -> list[Bout]:
    codes = set(codes)
    return [Bout(e.start, e.end, track.label(e.code)) for e in track.in_window(t0, t1)
            if e.code in codes and e.start >= t0 and e.end <= t1 and e.end - e.start >= min_dur]


# ---------------------------------------------------------------------------
# Réglages
# ---------------------------------------------------------------------------
@dataclass
class VideoSettings:
    bouts: list                                   # [Bout]
    lanes: list                                   # bandes (display.Lane) à tracer, dans l'ordre
    out_dir: str
    exp_name: str
    prefix: str = ""
    pad_before: float = 0.0
    pad_after: float = 0.0
    time_win: float = 10.0                        # s affichées pour les voies
    fps: float = 30.0
    width: int = 1280
    height: int = 960
    fmt: str = "mp4"
    one_file_per_bout: bool = True
    audio: bool = True
    video_groups: list = field(default_factory=list)   # [VideoGroup] affichées, dans l'ordre
    crops: dict = field(default_factory=dict)          # nom de groupe -> (x, y, w, h) en pixels source
    epoch_track: object = None                   # bandeau d'hypnogramme
    event_tracks: list = field(default_factory=list)
    marker_tracks: list = field(default_factory=list)
    title: str = ""                               # libellé du type de morceau (fichiers, tableau)
    layout: dict = field(default_factory=dict)    # élément -> (x, y, l, h) en fraction de l'image (vide = défaut)
    colors: dict = field(default_factory=dict)         # uid de trace -> couleur affichée
    show_clock: bool = True                       # horloge (date et heure) : élément indépendant


def default_layout(group_names, has_lanes=True, show_hypno=True, show_clock=True) -> dict:
    """Disposition par défaut (fractions de l'image) : caméras en grille en haut,
    bandeau d'hypnogramme, puis les voies ; horloge en haut à droite (par-dessus).
    Clés : "video:<caméra>", "hypno", "signals", "clock"."""
    lay = {}
    n = len(group_names)
    top = (0.55 if has_lanes else 0.94 if show_hypno else 1.0) if n else 0.0
    if n:
        cols = int(np.ceil(np.sqrt(n)))
        rows = int(np.ceil(n / cols))
        for i, g in enumerate(group_names):
            lay[f"video:{g}"] = ((i % cols) / cols, (i // cols) * top / rows, 1 / cols, top / rows)
    y = top
    if show_hypno:
        lay["hypno"] = (0.055, y + 0.003, 0.94, 0.04)
        y += 0.046
    if has_lanes:
        lay["signals"] = (0.0, y, 1.0, max(0.05, 1.0 - y))
    if show_clock:
        lay["clock"] = (0.66, 0.008, 0.33, 0.045)
    return lay


# ---------------------------------------------------------------------------
# Lecture séquentielle des vidéos sources
# ---------------------------------------------------------------------------
class _VideoSource:
    def __init__(self, group):
        self.files = sorted(group.files, key=lambda f: f.start)
        self.starts = [f.start for f in self.files]
        self.cur = None                           # (fichier, container, stream, itérateur, dernière image)

    def file_at(self, t):
        i = bisect.bisect_right(self.starts, t) - 1
        if i >= 0 and t < self.files[i].start + max(self.files[i].duration, 1e-3) and os.path.isfile(self.files[i].path):
            return self.files[i]
        return None

    def frame(self, t):
        """Image (av.VideoFrame) à l'instant t (s, enregistrement) ou None."""
        import av
        f = self.file_at(t)
        if f is None:
            return None
        if self.cur is None or self.cur[0] is not f:
            self.close()
            c = av.open(f.path)
            s = c.streams.video[0]
            s.thread_type = "AUTO"
            self.cur = [f, c, s, None, None]
        _f, c, s, it, last = self.cur
        local = t - f.start
        half = 0.5 / float(s.average_rate or 25)
        if last is not None and abs((last.time or 0) - local) <= half:
            return last
        if it is None or last is None or not ((last.time or 0) < local <= (last.time or 0) + 2.0):
            from snoopy.io.videoseek import seek_decode
            it = seek_decode(c, s, local)          # (index sans image clé : AVI de certains enregistreurs)
        fr = None
        for fr in it:
            if fr.time is None or fr.time >= local - half:
                break
        self.cur[3], self.cur[4] = it, fr
        return fr

    def close(self):
        if self.cur is not None:
            try:
                self.cur[1].close()
            except Exception:                     # noqa: BLE001
                pass
        self.cur = None


def _audio_for(group, a, b):
    """Son (int16 entrelacé stéréo, 48 kHz) de [a, b] pour la 1re caméra, silence sinon."""
    n = int(round((b - a) * AUDIO_RATE))
    out = np.zeros((n, 2), np.int16)
    if group is None:
        return out
    import av
    for f in sorted(group.files, key=lambda f: f.start):
        fa, fb = max(a, f.start), min(b, f.start + f.duration)
        if fb <= fa or not os.path.isfile(f.path):
            continue
        try:
            with av.open(f.path) as c:
                if not c.streams.audio:
                    continue
                s = c.streams.audio[0]
                res = av.AudioResampler(format="s16", layout="stereo", rate=AUDIO_RATE)
                local0 = fa - f.start
                from snoopy.io.videoseek import seek_decode
                pos = None
                for fr in seek_decode(c, s, local0):
                    t = fr.time or 0.0
                    if t > fb - f.start:
                        break
                    for o in res.resample(fr):
                        arr = o.to_ndarray().reshape(-1, 2)
                        i0 = int(round((f.start + t - a) * AUDIO_RATE)) if pos is None else pos
                        j0 = max(0, -i0)
                        i0 = max(0, i0)
                        k = min(len(arr) - j0, n - i0)
                        if k > 0:
                            out[i0:i0 + k] = arr[j0:j0 + k]
                        pos = i0 + max(k, 0) if pos is None else pos + len(arr)
                        t += o.samples / AUDIO_RATE
        except Exception:                         # noqa: BLE001
            continue
    return out


def curve_points(start, fs, y, t0, t1, npx):
    """Points à tracer pour la fenêtre [t0, t1] sur npx pixels : (x en fraction de la
    fenêtre, valeurs). Si la fenêtre contient beaucoup plus d'échantillons que de
    pixels, on trace le min / max de paquets de k échantillons. Les paquets sont
    calés sur une GRILLE FIXE (indices multiples de k depuis le début des données),
    pas sur le bord de la fenêtre : d'une image à la suivante, les mêmes échantillons
    restent dans le même paquet et le tracé ne « scintille » pas en défilant."""
    span = t1 - t0
    if span <= 0 or len(y) < 2:
        return np.zeros(0), np.zeros(0, np.float32)
    i0 = max(0, int(np.floor((t0 - start) * fs)))
    i1 = min(len(y), int(np.ceil((t1 - start) * fs)) + 1)
    if i1 - i0 < 2:
        return np.zeros(0), np.zeros(0, np.float32)
    spp = span * fs / max(1, npx)                       # échantillons par pixel (constant pour une fenêtre donnée)
    if spp <= 3:
        idx = np.arange(i0, i1)
        return (start + idx / fs - t0) / span, np.asarray(y[i0:i1], np.float32)
    k = int(np.ceil(spp))
    a = (i0 // k) * k                                   # grille fixe : début de paquet multiple de k
    b = min(len(y), -(-i1 // k) * k)
    seg = np.asarray(y[a:b], np.float32)
    nb = -(-len(seg) // k)
    pad = nb * k - len(seg)
    if pad:
        seg = np.concatenate([seg, np.full(pad, np.nan, np.float32)])
    r = seg.reshape(nb, k)
    with np.errstate(all="ignore"):
        mn, mx = np.nanmin(r, axis=1), np.nanmax(r, axis=1)
    centers = start + (a + (np.arange(nb) + 0.5) * k) / fs     # position réelle du paquet
    xs = np.repeat((centers - t0) / span, 2)
    out = np.empty(2 * nb, np.float32)
    out[0::2], out[1::2] = mn, mx
    return xs, out


def _fill_crop(crop, Ws, Hs, aspect):
    """Zone source (pixels) d'une vidéo zoomée : la zone choisie (fractions x0, y0,
    x1, y1), élargie à la forme du cadre (largeur / hauteur = aspect) pour le
    remplir entièrement, sans déformer l'image ; limitée à l'image source."""
    x0, y0, x1, y1 = crop
    cx, cy = (x0 + x1) / 2 * Ws, (y0 + y1) / 2 * Hs
    w, h = max(2.0, (x1 - x0) * Ws), max(2.0, (y1 - y0) * Hs)
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    if w > Ws:                                    # trop large pour l'image : on garde la forme du cadre
        w, h = Ws, Ws / aspect
    if h > Hs:
        w, h = Hs * aspect, Hs
    xa = int(round(min(max(cx - w / 2, 0), Ws - w)))
    ya = int(round(min(max(cy - h / 2, 0), Hs - h)))
    return xa, ya, max(xa + 2, int(round(xa + w))), max(ya + 2, int(round(ya + h)))


# ---------------------------------------------------------------------------
# Dessin
# ---------------------------------------------------------------------------
class _Renderer:
    """Dessine les images d'un morceau dans une QImage (W x H, RGB888)."""

    LABEL_W = 70
    HYP_H = 26

    def __init__(self, st: VideoSettings, rec):
        from PySide6.QtGui import QFont, QImage
        self.st, self.rec = st, rec
        self.W, self.H = st.width, st.height
        self.img = QImage(self.W, self.H, QImage.Format_RGB888)
        self.font = QFont("Segoe UI", max(8, self.H // 70))
        self.font_small = QFont("Segoe UI", max(7, self.H // 90))
        self.sources = [_VideoSource(g) for g in st.video_groups]
        self.data = []                            # par bande : données préparées pour le morceau
        self.set_layout(st.layout)

    def set_layout(self, layout):
        """Positionne les éléments (fractions de l'image) ; complète avec la disposition par défaut."""
        st = self.st
        names = [g.name for g in st.video_groups]
        lay = default_layout(names, bool(st.lanes), st.epoch_track is not None, st.show_clock)
        for k, v in (layout or {}).items():
            if k in lay:
                lay[k] = tuple(v)
        self.layout = lay
        px = lambda r: (r[0] * self.W, r[1] * self.H, r[2] * self.W, r[3] * self.H)  # noqa: E731
        self.video_rects = [px(lay[f"video:{n}"]) for n in names]
        self.hyp_rect = px(lay["hypno"]) if "hypno" in lay else None
        self.sig_rect = px(lay["signals"]) if "signals" in lay else None
        self.clock_rect = px(lay["clock"]) if "clock" in lay else None
        self.lane_rects = []
        if self.sig_rect is not None:
            sx, sy, sw, sh = self.sig_rect
            # colonne des noms : le plus long nom entier + une petite marge de chaque côté
            from PySide6.QtGui import QFontMetrics
            fm = QFontMetrics(self.font_small)
            longest = max((fm.horizontalAdvance(l.name) for l in st.lanes), default=40)
            self.label_w = min(longest + 16, 0.35 * sw)
            n = max(1, len(st.lanes))
            lh = sh / n
            self.lane_rects = [(sx + self.label_w, sy + i * lh, sw - self.label_w - 6, lh) for i in range(n)]

    # --- préparation d'un morceau
    def prepare(self, a, b):
        """Lit une fois les données de [a - fenêtre/2, b + fenêtre/2] pour chaque bande."""
        from snoopy.gui.traceview import compute_tf, lut
        hw = self.st.time_win / 2
        lo, hi = max(0.0, a - hw), min(self.rec.duration, b + hw)
        self.data = []
        for (x0, y0, w, h), lane in zip(self.lane_rects, self.st.lanes):
            if lane.mode == "tf":
                tr = lane.traces[0]
                npx = int(w * (hi - lo) / max(self.st.time_win, 1e-6))
                r = compute_tf(tr.channel, lo, hi, dict(lane.tf or {}), max(200, min(npx, 20000)))
                if r is None:
                    self.data.append(None)
                    continue
                clim = (lane.tf or {}).get("clim") or r["levels"]
                P = np.clip((r["P"] - clim[0]) / max(clim[1] - clim[0], 1e-12), 0, 1)
                table = np.asarray(lut((lane.tf or {}).get("cmap", "inferno")))[:, :3].astype(np.uint8)
                rgb = table[(P * 255).astype(np.int64)]                 # (temps, fréquence, 3)
                rgb = np.ascontiguousarray(rgb.transpose(1, 0, 2)[::-1])  # fréquences hautes en haut
                self.data.append(("tf", r["t"], rgb))
                continue
            curves = []
            for tr in lane.traces:
                ch = tr.channel
                s0, s1 = int(np.floor(lo * ch.fs)), int(np.ceil(hi * ch.fs))
                s1 = min(s1, ch.n_samples)
                y = ch.read(max(0, s0), s1) if s1 > s0 else np.zeros(0, np.float32)
                curves.append((max(0, s0) / ch.fs, ch.fs, y, self.st.colors.get(tr.uid, tr.color)))
            self.data.append(("line", curves, lane.range))

    # --- une image
    def render(self, t):
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QColor, QImage, QPainter, QPen
        p = QPainter(self.img)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.fillRect(0, 0, self.W, self.H, QColor("#000000"))
        self._videos(p, t)
        hw = self.st.time_win / 2
        t0, t1 = t - hw, t + hw
        self._hypno(p, t, t0, t1)
        for k, ((x0, y0, w, h), lane) in enumerate(zip(self.lane_rects, self.st.lanes)):
            d = self.data[k] if k < len(self.data) else None
            p.setPen(QColor("#a9b1d6"))
            p.setFont(self.font_small)
            p.drawText(QRectF(x0 - self.label_w + 6, y0, self.label_w - 12, h), Qt.AlignRight | Qt.AlignVCenter,
                       lane.name)
            p.fillRect(QRectF(x0, y0 + 1, w, h - 2), QColor("#11131c"))
            if d is None:
                continue
            if d[0] == "tf":
                _k, tt, rgb = d
                if len(tt) > 1:
                    dt = (tt[-1] - tt[0]) / (len(tt) - 1)
                    i0 = int(np.clip(np.floor((t0 - tt[0]) / dt + 0.5), 0, len(tt) - 1))
                    i1 = int(np.clip(np.ceil((t1 - tt[0]) / dt + 0.5), i0 + 1, len(tt)))
                    sub = np.ascontiguousarray(rgb[:, i0:i1])
                    q = QImage(sub.data, sub.shape[1], sub.shape[0], 3 * sub.shape[1], QImage.Format_RGB888)
                    xa = x0 + (tt[0] + (i0 - 0.5) * dt - t0) / (t1 - t0) * w
                    xb = x0 + (tt[0] + (i1 - 0.5) * dt - t0) / (t1 - t0) * w
                    p.drawImage(QRectF(xa, y0 + 1, xb - xa, h - 2), q)
            else:
                _k, curves, (lo, hi) = d
                self._events(p, lane, t0, t1, x0, y0, w, h)
                p.save()
                p.setClipRect(QRectF(x0, y0, w, h))
                for start, fs, y, color in curves:
                    self._curve(p, start, fs, y, color, lo, hi, t0, t1, x0, y0, w, h)
                p.restore()
            p.setPen(QPen(QColor("#2a2e42"), 1))
            p.drawLine(QPointF(x0, y0 + h - 0.5), QPointF(x0 + w, y0 + h - 0.5))
        self._markers(p, t0, t1)
        self._clock(p, t)
        # instant courant : trait rouge au milieu de la fenêtre (voies et bandeau)
        p.setPen(QPen(QColor("#ff3b30"), 2))
        for r in ([self.hyp_rect] if self.hyp_rect else []) + ([self.lane_rects[0][:1] + (self.sig_rect[1],
                  self.lane_rects[0][2], self.sig_rect[3])] if self.lane_rects else []):
            xs = r[0] + r[2] / 2
            p.drawLine(QPointF(xs, r[1]), QPointF(xs, r[1] + r[3]))
        p.end()
        return self.img

    def _videos(self, p, t):
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QImage
        for (cx, cy, cw, ch), src, g in zip(self.video_rects, self.sources, self.st.video_groups):
            fr = src.frame(t)
            if fr is None:
                p.setPen(QColor("#565f89"))
                p.drawText(QRectF(cx, cy, cw, ch), Qt.AlignCenter, f"{g.name} — pas de vidéo")
                continue
            crop = self.st.crops.get(g.name)         # zoom : (x0, y0, x1, y1) en fraction de l'image source
            if crop and tuple(crop) != (0, 0, 1, 1):
                rgb = fr.to_ndarray(format="rgb24")
                Hs, Ws = rgb.shape[:2]
                xa, ya, xb, yb = _fill_crop(crop, Ws, Hs, cw / max(ch, 1e-6))
                rgb = np.ascontiguousarray(rgb[ya:yb, xa:xb])
                sw, sh = rgb.shape[1], rgb.shape[0]
            else:
                sw, sh = fr.width, fr.height
                k = min(cw / sw, ch / sh)
                rgb = np.ascontiguousarray(fr.reformat(width=max(2, int(sw * k)) // 2 * 2,
                                                       height=max(2, int(sh * k)) // 2 * 2,
                                                       format="rgb24").to_ndarray())
            if rgb.size == 0:
                continue
            q = QImage(rgb.data, rgb.shape[1], rgb.shape[0], 3 * rgb.shape[1], QImage.Format_RGB888)
            k = min(cw / sw, ch / sh)
            tw, th = sw * k, sh * k
            p.drawImage(QRectF(cx + (cw - tw) / 2, cy + (ch - th) / 2, tw, th), q)

    def _hypno(self, p, t, t0, t1):
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor
        if self.hyp_rect is None:
            return
        x0, y0, w, h = self.hyp_rect
        ep = self.st.epoch_track
        state = ""
        if ep is not None:
            for a, b, code in ep.segments(t0, t1):
                st = ep.state(code)
                if st is None or (code == ep.default and st.label.upper() in ("ND", "")):
                    continue
                xa = x0 + (max(a, t0) - t0) / (t1 - t0) * w
                xb = x0 + (min(b, t1) - t0) / (t1 - t0) * w
                p.fillRect(QRectF(xa, y0 + h * 0.55, max(1.0, xb - xa), h * 0.42), QColor(st.color))
            state = ep.label(ep.value_at(t))
        p.setPen(QColor("#e6e9f5"))
        p.setFont(self.font)
        p.drawText(QRectF(x0, y0 - 2, w, h * 0.6), Qt.AlignCenter, state)

    def _clock(self, p, t):
        """Horloge : date et heure (ms) de l'instant courant, élément indépendant."""
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QFont
        if self.clock_rect is None:
            return
        x0, y0, w, h = self.clock_rect
        txt = (self.rec.start + timedelta(seconds=t)).strftime("%d/%m/%Y  %H:%M:%S.%f")[:-3] \
            if self.rec.start else f"{t:.3f} s"
        p.fillRect(QRectF(x0, y0, w, h), QColor(0, 0, 0, 150))
        f = QFont(self.font)
        f.setPixelSize(max(6, int(h * 0.62)))
        f.setStyleHint(QFont.Monospace)
        f.setFamily("Consolas")                      # chiffres à largeur fixe : le texte ne « danse » pas
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(x0, y0, w, h), Qt.AlignCenter, txt)

    def _events(self, p, lane, t0, t1, x0, y0, w, h):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor
        if not self.st.event_tracks:
            return
        from snoopy.gui.scoring import base_channel_names
        names = {lane.name}
        for tr in lane.traces:
            names |= base_channel_names(tr.channel)
        for et in self.st.event_tracks:
            for e in et.in_window(t0, t1):
                if e.channel and not names & set(e.channel.split(",")):
                    continue
                st = et.state(e.code)
                c = QColor(st.color if st else "#808080")
                c.setAlpha(90)
                xa = x0 + (max(e.start, t0) - t0) / (t1 - t0) * w
                xb = x0 + (min(e.end, t1) - t0) / (t1 - t0) * w
                p.fillRect(QRectF(xa, y0 + 1, max(1.0, xb - xa), h - 2), c)

    def _markers(self, p, t0, t1):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QPen
        if not self.st.marker_tracks or not self.lane_rects:
            return
        x0, _y, w, _h = self.lane_rects[0]
        top, bot = self.sig_rect[1], self.sig_rect[1] + self.sig_rect[3]
        for mt in self.st.marker_tracks:
            for m in mt.in_window(t0, t1):
                st = mt.state(m.code)
                p.setPen(QPen(QColor(st.color if st else "#e0af68"), 1))
                x = x0 + (m.time - t0) / (t1 - t0) * w
                p.drawLine(QPointF(x, top), QPointF(x, bot))

    @staticmethod
    def _curve(p, start, fs, y, color, lo, hi, t0, t1, x0, y0, w, h):
        import pyqtgraph as pg
        from PySide6.QtGui import QColor, QPainter, QPen
        xs, seg = curve_points(start, fs, y, t0, t1, int(w))
        if len(xs) < 2:
            return
        xs = xs * w + x0
        ys = y0 + h - (seg - lo) / max(hi - lo, 1e-30) * h
        ok = np.isfinite(ys)
        path = pg.arrayToQPath(xs.astype(np.float64), np.nan_to_num(ys, nan=y0 + h / 2).astype(np.float64),
                               connect=ok)
        pen = QPen(QColor(color or "#c0caf5"))
        pen.setWidthF(1.0)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)     # déplacement sous-pixel lisse (pas de sautillement)
        p.setPen(pen)
        p.drawPath(path)
        p.restore()

    def close(self):
        for s in self.sources:
            s.close()


# ---------------------------------------------------------------------------
# Encodage
# ---------------------------------------------------------------------------
class _Writer:
    def __init__(self, path, st: VideoSettings, audio: bool):
        import av
        from fractions import Fraction
        ext, vcodec, acodec, opts = FORMATS[st.fmt]
        self.c = av.open(path, "w")
        self.v = self.c.add_stream(vcodec, rate=Fraction(st.fps).limit_denominator(1001))
        self.v.width, self.v.height = st.width, st.height
        self.v.pix_fmt = "yuvj420p" if vcodec == "mjpeg" else "yuv420p"
        self.v.options = dict(opts)
        self.a = None
        if audio:
            self.a = self.c.add_stream(acodec, rate=AUDIO_RATE)
            try:
                self.a.layout = "stereo"
            except Exception:                     # noqa: BLE001
                pass
            self.a_pts = 0

    def video(self, img):
        import av
        W, H = self.v.width, self.v.height
        buf = np.frombuffer(img.constBits(), np.uint8, count=img.bytesPerLine() * H)
        rgb = buf.reshape(H, img.bytesPerLine())[:, :3 * W].reshape(H, W, 3)
        fr = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb), format="rgb24")
        for pk in self.v.encode(fr):
            self.c.mux(pk)

    def audio(self, pcm):
        import av
        if self.a is None or len(pcm) == 0:
            return
        step = 1024
        for i in range(0, len(pcm), step):
            chunk = np.ascontiguousarray(pcm[i:i + step]).reshape(1, -1)
            fr = av.AudioFrame.from_ndarray(chunk, format="s16", layout="stereo")
            fr.sample_rate = AUDIO_RATE
            fr.pts = self.a_pts
            self.a_pts += chunk.shape[1] // 2
            for pk in self.a.encode(fr):
                self.c.mux(pk)

    def close(self):
        for pk in self.v.encode(None):
            self.c.mux(pk)
        if self.a is not None:
            for pk in self.a.encode(None):
                self.c.mux(pk)
        self.c.close()


def _has_audio(group):
    if group is None:
        return False
    try:
        import av
        for f in group.files:
            if os.path.isfile(f.path):
                with av.open(f.path) as c:
                    return bool(c.streams.audio)
    except Exception:                             # noqa: BLE001
        pass
    return False


def _safe(s):
    return "".join(ch if ch.isalnum() or ch in " -_.+" else "_" for ch in s).strip()


def generate(st: VideoSettings, rec, progress=None, cancelled=lambda: False) -> list[str]:
    """Écrit la ou les vidéos ; renvoie les chemins créés.
    progress(fraction 0..1, texte) est appelé régulièrement."""
    st.width, st.height = even_size(st.width, st.height)
    os.makedirs(st.out_dir, exist_ok=True)
    ext = FORMATS[st.fmt][0]
    agroup = st.video_groups[0] if st.video_groups else None
    use_audio = bool(st.audio and _has_audio(agroup))
    ren = _Renderer(st, rec)
    spans = [b.padded(st.pad_before, st.pad_after, rec.duration) for b in st.bouts]
    total = sum(max(1, int((b - a) * st.fps)) for a, b in spans) or 1
    done_frames = 0
    made, rows = [], []
    writer = None
    base = f"{st.prefix}{st.exp_name}"
    title = _safe(st.title) or "Video"
    try:
        if not st.one_file_per_bout:
            path = os.path.join(st.out_dir, f"{_safe(base)}-AllBouts{ext}")
            writer = _Writer(path, st, use_audio)
            made.append(path)
        for k, (bout, (a, b)) in enumerate(zip(st.bouts, spans)):
            if cancelled():
                break
            name = f"{_safe(base)}_{title} Bouts{k + 1}-{len(st.bouts)}_Bouts{k + 1:03d}"
            if st.one_file_per_bout:
                path = os.path.join(st.out_dir, name + ext)
                writer = _Writer(path, st, use_audio)
                made.append(path)
            ren.prepare(a, b)
            n = max(1, int((b - a) * st.fps))
            for i in range(n):
                if cancelled():
                    break
                writer.video(ren.render(a + i / st.fps))
                done_frames += 1
                if progress and (i % 10 == 0 or i == n - 1):
                    progress(done_frames / total, f"{k + 1}/{len(st.bouts)} · {i + 1}/{n}")
            if use_audio:
                writer.audio(_audio_for(agroup, a, a + n / st.fps))
            vid = ""
            if agroup is not None:
                f = ren.sources[0].file_at(bout.start)
                vid = os.path.basename(f.path) if f else ""
            rows.append([k + 1, vid, os.path.splitext(os.path.basename(path))[0], bout.label,
                         f"{bout.start / 60:.4f}", f"{(bout.end - bout.start):.3f}",
                         (rec.start + timedelta(seconds=bout.start)).strftime("%Y/%m/%d %H:%M:%S.%f")[:-3]
                         if rec.start else ""])
            if st.one_file_per_bout:
                writer.close()
                writer = None
    finally:
        if writer is not None:
            writer.close()
        ren.close()
    # tableau des morceaux (CSV lisible par Excel : séparateur « ; », UTF-8 avec BOM)
    tab = os.path.join(st.out_dir, f"{_safe(base)}_Bouts Information.csv")
    with open(tab, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Bouts Number", "Video Name", "FileName", "State", "RelTimeStart (min)", "Duration (s)",
                    "AbsTimeStart"])
        w.writerows(rows)
    made.append(tab)
    return made
