"""Simulated recording for the screenshots of the manual (no real data): signals of a rat (EEG, EMG,
ECG, accelerometer, magnetometer), two cameras, a GPS track, scoring tracks linked or not, and two CSV
files to import. Everything is written in the given folder.

Usage: python tools/manual_demo.py <empty folder>      (or: python tools/manual_shots.py --demo)"""
import os
import sys
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

HOURS, FS, FI = 4, 250, 50                  # duration, EPHY and IMU rates
AW, QW, SWS, PS = 1, 2, 3, 4


def _states(rng):
    """One state per 5 s epoch: wake, then cycles of slow-wave and paradoxical sleep."""
    out = []
    while len(out) < HOURS * 720:
        out += [AW] * rng.integers(30, 160) + [QW] * rng.integers(10, 40)
        for _ in range(rng.integers(1, 5)):
            out += [SWS] * rng.integers(40, 130) + [PS] * rng.integers(8, 28)
            out += [QW] * rng.integers(1, 5)
    return np.array(out[:HOURS * 720])


def _band(rng, n, fs, f1, f2):
    """Noise between f1 and f2 (Hz), standard deviation 1."""
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / fs)
    spec /= np.sqrt(1 + (f1 / np.maximum(f, 1e-6)) ** 8) * np.sqrt(1 + (f / f2) ** 8)      # soft edges
    x = np.fft.irfft(spec, n)
    return (x / x.std()).astype("f4")


def _pink(rng, n, fs):
    """1/f noise above 0.5 Hz, standard deviation 1."""
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / fs)
    spec = np.where(f > 0.5, spec / np.maximum(f, 0.5), 0)
    x = np.fft.irfft(spec, n)
    return (x / x.std()).astype("f4")


def _video(path, seconds, seed, fps=10):
    import av
    with av.open(path, "w", format="avi") as c:
        s = c.add_stream("mpeg4", rate=fps)
        s.width, s.height, s.pix_fmt, s.bit_rate = 320, 240, "yuv420p", 400_000
        yy, xx = np.mgrid[:240, :320]
        for i in range(seconds * fps):
            a = 0.02 * i + seed
            img = np.full((240, 320), 190, "f4")
            img[(xx < 12) | (xx > 307) | (yy < 12) | (yy > 227)] = 60          # cage
            cx, cy = 160 + 80 * np.cos(a * 0.7), 120 + 50 * np.sin(a)
            img[((xx - cx) / 46) ** 2 + ((yy - cy) / 24) ** 2 < 1] = 45          # body
            img[((xx - cx - 46) / 17) ** 2 + ((yy - cy) / 13) ** 2 < 1] = 70     # head
            fr = av.VideoFrame.from_ndarray(np.repeat(img.astype("u1")[..., None], 3, 2), format="rgb24")
            for p in s.encode(fr):
                c.mux(p)
        for p in s.encode():
            c.mux(p)


def make(folder: str) -> dict:
    """Writes the recording; {"exp", "csv", "gps"} = files to open / import."""
    from snoopy.io.exp import (VideoFile, VideoGroup, format_tstart, load_exp, new_epoch_track, new_event_track,
                               new_marker_track, save_exp, write_exp)
    from snoopy.io.gps import import_csv
    from snoopy.scoring.tracks import State
    from snoopy.core import timesync as TS
    rng = np.random.default_rng(4)
    for d in ("Signals", "Video", "Originals"):
        os.makedirs(os.path.join(folder, d), exist_ok=True)
    p = lambda *a: os.path.join(folder, *a)                                      # noqa: E731
    start = datetime.fromisoformat("2026-03-02T09:00:00+01:00")
    st = _states(rng)
    n = len(st) * 5 * FS
    s = np.repeat(st, 5 * FS)
    # EPHY (µV)
    delta, theta, fast = _band(rng, n, FS, 0.8, 4), _band(rng, n, FS, 6.3, 7.8), _band(rng, n, FS, 12, 60)
    slow = 1 + 0.4 * _band(rng, n, FS, 0.01, 0.05)
    eeg = np.choose(s - 1, [25, 30, 95, 18]) * delta * slow + np.choose(s - 1, [28, 15, 12, 55]) * theta \
        + np.choose(s - 1, [20, 17, 12, 14]) * fast + 25 * _pink(rng, n, FS)
    emg = np.choose(s - 1, [70, 22, 12, 4]) * _band(rng, n, FS, 20, 110) * (1 + 0.6 * _band(rng, n, FS, 0.05, 0.5)).clip(0.1)
    beat = np.cumsum((6.2 + 0.4 * _band(rng, n, FS, 0.02, 0.2)) / FS) % 1
    ecg = 320 * np.exp(-((beat - 0.5) / 0.035) ** 2) - 90 * np.exp(-((beat - 0.6) / 0.05) ** 2) + 8 * fast
    ephy = np.stack([eeg, 0.8 * eeg + 14 * _band(rng, n, FS, 1, 40), emg, ecg], 1)
    half = n // 2
    for name, part in (("EPHY_0.bin", ephy[:half]), ("EPHY_1.bin", ephy[half:])):
        (part / 1000 * 32768 / 5).clip(-32767, 32767).astype("<i2").tofile(p("Signals", name))
    # IMU: orientation changing with the episodes, movement in wake
    m = len(st) * 5 * FI
    si = np.repeat(st, 5 * FI)
    move = np.choose(si - 1, [1.0, 0.04, 0.005, 0.02])
    roll = 0.9 * _band(rng, m, FI, 0.0005, 0.02) * np.repeat(st < 3, 5 * FI) + 0.25
    pitch = 0.5 * _band(rng, m, FI, 0.0005, 0.03) * np.repeat(st < 3, 5 * FI)
    yaw = np.cumsum(move * _band(rng, m, FI, 0.01, 0.5)) / FI * 2
    cr, sr, cp, sp, cy, sy = np.cos(roll), np.sin(roll), np.cos(pitch), np.sin(pitch), np.cos(yaw), np.sin(yaw)
    down = np.stack([-sp, sr * cp, cr * cp], 1)
    north = np.stack([cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr], 1)
    acc = down + 0.12 * move[:, None] * np.stack([_band(rng, m, FI, 1, 12) for _ in range(3)], 1) + [0.05, -0.03, 0.02]
    mag = 22 * north - 42 * down + [6, -9, 4] + 0.3 * rng.standard_normal((m, 3))
    np.concatenate([acc, mag], 1).astype("<f4").tofile(p("Signals", "IMU_0.bin"))
    ch = lambda names, unit, rng_: [{"Name": c, "Unit": unit, "AcquisitionRangeMax": rng_} for c in names]   # noqa: E731
    exp = p("Rat1.exp")
    mid = start + timedelta(seconds=half / FS)
    cams = []
    for k, cam in enumerate(("Top", "Side")):
        files = []
        for i, minute in enumerate((62, 150)):
            f = p("Video", f"{cam}_{i}.avi")
            _video(f, 150, 3 * k + i)
            files.append(VideoFile(f, minute * 60, 150, start + timedelta(minutes=minute, seconds=-5 if cam == "Top" else 0)))
        cams.append(VideoGroup(cam, 10, files))
    write_exp(exp, [
        {"Name": "EPHY", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 4,
         "Files": [{"FileName": "Signals/EPHY_0.bin", "TStart": format_tstart(start)},
                   {"FileName": "Signals/EPHY_1.bin", "TStart": format_tstart(mid)}],
         "Channels": ch(("EEG1", "EEG2", "EMG", "ECG"), "mV", 10)},
        {"Name": "IMU", "SamplingRate": FI, "AcquisitionType": "float32", "NbChan": 6,
         "Files": [{"FileName": "Signals/IMU_0.bin", "TStart": format_tstart(start)}],
         "Channels": ch(("AccX", "AccY", "AccZ"), "g", 1) + ch(("MagX", "MagY", "MagZ"), "µT", 1)}],
        name="Rat1", videos=cams)
    # files to import: collar (GPS) and pupil tracker (time of day without date)
    gps, csv = p("Originals", "collar.csv"), p("Originals", "pupil_2026-03-02.csv")
    with open(gps, "w", encoding="utf-8") as f:
        f.write("date_time,longitude,latitude,altitude,speed\n")
        lon, lat = 4.8700 + np.cumsum(rng.normal(0, 4e-5, 420)), 45.7800 + np.cumsum(rng.normal(0, 3e-5, 420))
        for i in range(420):
            f.write(f"{start + timedelta(minutes=20, seconds=30 * i):%Y-%m-%d %H:%M:%S},{lon[i]:.6f},{lat[i]:.6f},"
                    f"{182 + 3 * np.sin(i / 30):.1f},{abs(rng.normal(0.2, 0.1)):.2f}\n")
    with open(csv, "w", encoding="utf-8") as f:
        f.write("Timestamp,Pupil_diameter,Eye_open,Quality\n")
        t = start + timedelta(minutes=30)
        for i in range(30000):
            f.write(f"{t:%H:%M:%S}.{t.microsecond // 1000:03d},{3 + np.sin(i / 400):.3f},{int(i % 900 > 60)},{0.9 + 0.1 * np.sin(i / 70):.2f}\n")
            t += timedelta(milliseconds=40)
    # scoring
    rec = load_exp(exp)
    import_csv(rec, gps, name="Collar")
    sleep = [State(0, "ND", "0", "#4a4a4a"), State(AW, "AW", "1", "#7aa2f7"), State(QW, "QW", "2", "#ff9e64"),
             State(SWS, "SWS", "3", "#9ece6a"), State(PS, "PS", "4", "#f7768e")]
    hyp = new_epoch_track(rec, "Hypnogram", sleep, epoch=5)
    for i, code in enumerate(st):
        if i < len(st) - 200:
            hyp.set_range(5 * i, 5 * (i + 1), int(code))
    beh = new_event_track(rec, "Behaviour", [State(1, "Grooming", "g", "#bb9af7"), State(2, "Eating", "e", "#e0af68"),
                                             State(3, "Rearing", "r", "#2ac3de")])
    for t in np.flatnonzero(np.diff(st, prepend=0) & (st == AW)) * 5.0:
        for _ in range(4):
            t += rng.uniform(5, 60)
            beh.add(t, t + rng.uniform(4, 25), int(rng.integers(1, 4)))
    for t in np.arange(62 * 60 + 8, 64 * 60, 31.0):
        beh.add(t, t + 9, int(rng.integers(1, 4)))
    notes = new_marker_track(rec, "Notes", [State(1, "Door", "d", "#f7768e"), State(2, "Injection", "i", "#9ece6a")])
    for t, c in ((600, 1), (3750, 2), (3800, 1), (9000, 1)):
        notes.add(t, c)
    save_exp(rec)
    from snoopy.io.exp import save_tracks
    save_tracks(rec)
    ephy, imu = rec.groups
    TS.set_link(rec, ephy, imu, True)
    TS.set_link(rec, rec.videos[0], rec.videos[1], True)
    hyp.link, beh.link = TS.source_key(rec, ephy), TS.source_key(rec, rec.videos[0])
    for x in (hyp, beh):
        x.dirty = True
    save_exp(rec)
    return {"exp": exp, "csv": csv, "gps": gps}


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    print(make(os.path.abspath(sys.argv[1]))["exp"])
