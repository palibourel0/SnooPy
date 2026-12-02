"""Spectres par état : fenêtres dans les épisodes, exclusions, retrouver les bonnes fréquences."""
from datetime import datetime, timedelta, timezone

import numpy as np

from pysleep.plugins.statespectrum.compute import artefact_mask, compute, windows
from pysleep.scoring.tracks import EpochTrack, Event, EventTrack, State

TZ = timezone(timedelta(hours=1))
FS = 100.0


class _Chan:
    fs = FS

    def __init__(self, x):
        self.x, self.n_samples = x, len(x)

    def read(self, a, b, step=1):
        return self.x[a:b:step].astype(np.float32)


def _hyp(codes, epoch=10.0):
    h = EpochTrack("H", [State(1, "Wake"), State(2, "SWS")], epoch=epoch, rate=1.0)
    h.values = np.repeat(np.array(codes, np.int16), int(epoch))
    h.origin = 0.0
    return h


def test_windows_inside_bouts_and_transitions():
    bts = [(0.0, 30.0, 1), (30.0, 60.0, 2)]
    w = windows(bts, 5.0, transition=5.0)
    assert len(w) == 12 and sum(ok for _a, _c, ok in w) == 8             # 2 fenêtres par épisode en transition
    assert all(a + 5.0 <= 30.0 or a >= 30.0 for a, _c, _ok in w)        # aucune fenêtre à cheval


def test_limits_range_and_daily_hours():
    from datetime import datetime
    from pysleep.plugins.statespectrum.compute import in_limits
    start = datetime(2026, 1, 1, 19, 0, 0, tzinfo=TZ)
    st = np.arange(0, 6 * 3600, 3600.0)                       # 19h, 20h, 21h, 22h, 23h, 00h
    assert list(in_limits(st, 600, t_range=(3600, 3 * 3600))) == [False, True, True, False, False, False]
    # 20:00 – 23:00
    assert list(in_limits(st, 600, daily=(20 * 3600, 23 * 3600), rec_start=start)) == \
        [False, True, True, True, False, False]
    # 23:00 – 01:00 (passe minuit)
    assert list(in_limits(st, 600, daily=(23 * 3600, 1 * 3600), rec_start=start)) == \
        [False, False, False, False, True, True]
    # une fenêtre à cheval sur la limite est exclue
    assert not in_limits([3 * 3600 + 3500.0], 600, daily=(20 * 3600, 23 * 3600), rec_start=start)[0]


def test_artefact_mask():
    starts = np.arange(0, 50, 5.0)
    m = artefact_mask(starts, 5.0, [(12.0, 13.0), (31.0, 41.0)])
    assert list(np.flatnonzero(m)) == [2, 6, 7, 8]


def test_state_spectra_peaks_and_exclusions():
    t = np.arange(0, 120, 1 / FS)
    x = np.where(t < 60, np.sin(2 * np.pi * 10 * t), 3 * np.sin(2 * np.pi * 2 * t))   # éveil 10 Hz, SWS 2 Hz
    hyp = _hyp([1] * 6 + [2] * 6)
    art = EventTrack("Art", [State(1, "Mvt")])
    art.events = [Event(100.0, 101.0, 1, "", "EEG1"), Event(5.0, 6.0, 1, "", "AUTRE")]
    res = compute([("EEG1", _Chan(x), ["EEG1"], "V")], hyp, 120.0, [(1, "Wake", "#f00"), (2, "SWS", "#00f")],
                  window=5.0, transition=5.0, artefacts=art,
                  params={"method": "welch", "fmin": 0.5, "fmax": 20, "welch_sub": 2.0},
                  bands=[("delta", 0.5, 4.0), ("alpha", 8.0, 12.0)])
    f = res.freqs
    wake, sws = res.psd[("EEG1", 1)].mean(), res.psd[("EEG1", 2)].mean()
    assert abs(f[np.argmax(wake)] - 10) < 1 and abs(f[np.argmax(sws)] - 2) < 1
    cw, cs = res.counts[("EEG1", 1)], res.counts[("EEG1", 2)]
    assert cw["total"] == 12 and cw["transition"] == 2 and cw["artefact"] == 0       # artefact d'une autre voie
    assert cs["transition"] == 2 and cs["artefact"] == 1 and cs["kept"] == 9
    bw, bs = res.band[("EEG1", 1)].mean(), res.band[("EEG1", 2)].mean()
    assert bw[1] > bw[0] and bs[0] > bs[1]                                           # alpha à l'éveil, delta en SWS
    md = res.psd[("EEG1", 1)].median()
    k = np.argmax(wake)
    assert abs(np.log10(md[k]) - np.log10(wake[k])) < 0.05                            # signal stable : médiane ≈ moyenne
    # types d'artefact : seulement le code 2 (absent) -> rien d'exclu
    art.events[0].code = 1
    res2 = compute([("EEG1", _Chan(x), ["EEG1"], "V")], hyp, 120.0, [(2, "SWS", "#00f")], window=5.0,
                   artefacts=art, artefact_codes={2}, params={"method": "welch", "fmin": 0.5, "fmax": 20})
    assert res2.counts[("EEG1", 2)]["artefact"] == 0


def test_save_load_and_xlsx(tmp_path):
    import zipfile
    from pysleep.plugins.statespectrum.compute import load, save, to_xlsx
    t = np.arange(0, 60, 1 / FS)
    res = compute([("EEG1", _Chan(np.sin(2 * np.pi * 5 * t)), ["EEG1"], "V")], _hyp([1] * 6), 60.0,
                  [(1, "Wake", "#f00")], window=5.0, params={"method": "welch", "fmin": 1, "fmax": 10},
                  bands=[("theta", 4.0, 8.0)])
    save(res, str(tmp_path / "a.psspec"), {"hypnogram": "H", "window": 5.0})
    r2, s2 = load(str(tmp_path / "a.psspec"))
    assert s2["hypnogram"] == "H" and r2.channels == ["EEG1"] and r2.n("EEG1", 1) == res.n("EEG1", 1)
    assert np.allclose(r2.psd[("EEG1", 1)].mean(), res.psd[("EEG1", 1)].mean())
    assert np.allclose(r2.band[("EEG1", 1)].median(), res.band[("EEG1", 1)].median())
    assert r2.counts == res.counts
    to_xlsx(r2, str(tmp_path / "a.xlsx"), s2)
    with zipfile.ZipFile(tmp_path / "a.xlsx") as z:
        names = z.namelist()
        assert "xl/workbook.xml" in names and "xl/worksheets/sheet6.xml" in names
        assert "psd_median" in z.read("xl/worksheets/sheet1.xml").decode()


def test_csv_export(tmp_path):
    from pysleep.plugins.statespectrum.compute import to_csv
    t = np.arange(0, 60, 1 / FS)
    res = compute([("EEG1", _Chan(np.sin(2 * np.pi * 5 * t)), ["EEG1"], "V")], _hyp([1] * 6), 60.0,
                  [(1, "Wake", "#f00")], window=5.0, params={"method": "welch", "fmin": 1, "fmax": 10},
                  bands=[("theta", 4.0, 8.0)])
    to_csv(res, str(tmp_path / "x"))
    head = (tmp_path / "x_spectra.csv").read_text(encoding="utf-8").splitlines()[0]
    assert head.startswith("channel,unit,state_code,state,freq_hz,psd_mean,psd_median")
    assert len((tmp_path / "x_bands.csv").read_text(encoding="utf-8").splitlines()) == 2
