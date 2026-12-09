"""Son des vidéos pendant la lecture (▶).

Décodage PyAV (FFmpeg) → PCM 16 bits, sortie par l'API audio de Windows
(winmm / waveOut, toujours présente : aucune dépendance à installer). Sur un
autre système, `sounddevice` est utilisé s'il est installé ; sinon pas de son.

L'horloge du son (échantillons réellement joués) sert d'horloge de lecture :
le curseur avance avec le son, image et son restent synchrones.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time

import numpy as np


def has_audio(path: str) -> bool:
    try:
        import av
        with av.open(path) as c:
            return bool(c.streams.audio)
    except Exception:                     # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# Sortie Windows (waveOut)
# ---------------------------------------------------------------------------
class _WaveFormat(ctypes.Structure):
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort),
                ("nSamplesPerSec", ctypes.c_uint), ("nAvgBytesPerSec", ctypes.c_uint),
                ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort), ("cbSize", ctypes.c_ushort)]


class _WaveHdr(ctypes.Structure):
    pass


_WaveHdr._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_uint),
                     ("dwBytesRecorded", ctypes.c_uint), ("dwUser", ctypes.c_size_t),
                     ("dwFlags", ctypes.c_uint), ("dwLoops", ctypes.c_uint),
                     ("lpNext", ctypes.POINTER(_WaveHdr)), ("reserved", ctypes.c_size_t)]


class _MMTime(ctypes.Structure):
    _fields_ = [("wType", ctypes.c_uint), ("u", ctypes.c_uint), ("pad", ctypes.c_uint)]


_WHDR_DONE, _TIME_SAMPLES, _WAVE_MAPPER = 0x1, 0x2, 0xFFFFFFFF


class _WinOut:
    def __init__(self, rate, channels):
        self.w = ctypes.windll.winmm
        self.h = ctypes.c_void_p()
        fmt = _WaveFormat(1, channels, rate, rate * channels * 2, channels * 2, 16, 0)
        r = self.w.waveOutOpen(ctypes.byref(self.h), _WAVE_MAPPER, ctypes.byref(fmt), 0, 0, 0)
        if r != 0:
            raise OSError(f"waveOutOpen : erreur {r}")
        self.rate, self.channels = rate, channels
        self.pending = []                  # (en-tête, tampon) en cours de lecture
        self.volume(1.0)

    def write(self, pcm: bytes):
        buf = ctypes.create_string_buffer(pcm, len(pcm))
        hdr = _WaveHdr(ctypes.cast(buf, ctypes.c_void_p), len(pcm), 0, 0, 0, 0, None, 0)
        self.w.waveOutPrepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        self.w.waveOutWrite(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        self.pending.append((hdr, buf))
        self._reap()

    def _reap(self):
        keep = []
        for hdr, buf in self.pending:
            if hdr.dwFlags & _WHDR_DONE:
                self.w.waveOutUnprepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            else:
                keep.append((hdr, buf))
        self.pending = keep

    def queued(self) -> int:
        self._reap()
        return len(self.pending)

    def played(self) -> int:
        """Échantillons (par voie) réellement joués depuis l'ouverture."""
        t = _MMTime(_TIME_SAMPLES, 0, 0)
        self.w.waveOutGetPosition(self.h, ctypes.byref(t), ctypes.sizeof(t))
        return t.u

    def volume(self, v):
        x = max(0, min(0xFFFF, int(v * 0xFFFF)))
        self.w.waveOutSetVolume(self.h, x | (x << 16))

    def close(self):
        self.w.waveOutReset(self.h)
        self._reap()
        for hdr, _b in self.pending:
            self.w.waveOutUnprepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        self.pending = []
        self.w.waveOutClose(self.h)


class _SdOut:
    """Repli hors Windows : sounddevice (PortAudio), s'il est installé."""

    def __init__(self, rate, channels):
        import sounddevice as sd
        self.s = sd.RawOutputStream(samplerate=rate, channels=channels, dtype="int16")
        self.s.start()
        self.n = 0
        self.rate = rate
        self.channels = channels
        self.vol = 1.0

    def write(self, pcm):
        if self.vol != 1.0:
            pcm = (np.frombuffer(pcm, "<i2") * self.vol).astype("<i2").tobytes()
        self.s.write(pcm)                   # bloquant : régule seul le débit
        self.n += len(pcm) // (2 * self.channels)

    def queued(self):
        return 0

    def played(self):
        return max(0, self.n - int(self.s.write_available))

    def volume(self, v):
        self.vol = v

    def close(self):
        self.s.stop()
        self.s.close()


def _open_out(rate, channels):
    if sys.platform == "win32":
        return _WinOut(rate, channels)
    return _SdOut(rate, channels)


# ---------------------------------------------------------------------------
class AudioPlayer:
    """Joue le son d'un fichier vidéo à partir de `start` (s dans le fichier)."""

    BLOCK = 0.1                            # s par tampon
    AHEAD = 4                              # tampons d'avance (~0,4 s)

    def __init__(self, path, start, volume=1.0):
        self.path, self.start = path, max(0.0, float(start))
        self.rate = 48000
        self._out = None
        self._stop = threading.Event()
        self.finished = False
        self.error = ""
        self._vol = volume
        self._ready = threading.Event()
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()
        self._ready.wait(1.0)

    def position(self) -> float | None:
        """Temps (s, dans le fichier) de ce qu'on entend ; None si pas encore démarré."""
        if self._out is None:
            return None
        return self.start + self._out.played() / self.rate

    def set_volume(self, v):
        self._vol = v
        if self._out is not None:
            self._out.volume(v)

    def stop(self):
        self._stop.set()

    def _run(self):
        try:
            import av
            c = av.open(self.path)
            s = c.streams.audio[0]
            self.rate = int(s.rate or 48000)
            try:
                nch = s.codec_context.layout.nb_channels
            except AttributeError:
                nch = getattr(s.codec_context, "channels", 2)
            ch = 2 if (nch or 2) >= 2 else 1
            res = av.AudioResampler(format="s16", layout="stereo" if ch == 2 else "mono", rate=self.rate)
            from ..io.videoseek import seek_decode
            frames = seek_decode(c, s, self.start)
            self._out = _open_out(self.rate, ch)
            self._out.volume(self._vol)
            self._ready.set()
            block = int(self.BLOCK * self.rate) * 2 * ch
            acc = bytearray()
            for fr in frames:
                if self._stop.is_set():
                    break
                t0 = fr.time or 0.0
                for o in res.resample(fr):
                    pcm = o.to_ndarray().tobytes()
                    if t0 < self.start:           # partie avant le point de départ : on la saute
                        skip = int((self.start - t0) * self.rate) * 2 * ch
                        pcm = pcm[skip:]
                    acc += pcm
                    t0 += o.samples / self.rate
                while len(acc) >= block and not self._stop.is_set():
                    while self._out.queued() >= self.AHEAD and not self._stop.is_set():
                        time.sleep(0.01)
                    self._out.write(bytes(acc[:block]))
                    del acc[:block]
            if acc and not self._stop.is_set():
                self._out.write(bytes(acc))
            while not self._stop.is_set() and self._out.queued():
                time.sleep(0.02)
            self.finished = True
            c.close()
        except Exception as e:                    # noqa: BLE001
            self.error = str(e)
            self.finished = True
        finally:
            self._ready.set()
            out, self._out = self._out, None
            if out is not None:
                try:
                    out.close()
                except Exception:                 # noqa: BLE001
                    pass
