"""Conversion d'un ancien .exp (v1, format MATLAB) en v2 avec son hypnogramme."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.io.exp import convert_to_v2, load_exp  # noqa: E402

V1 = """<?xml version="1.0" encoding="utf-8"?>
<Animal>
   <Enabled>true</Enabled><Name>Rat12</Name><FileOrigin>X:\\old\\</FileOrigin>
   <Acquisition>
      <SamplingRate>100</SamplingRate><Enable>true</Enable>
      <Files><File><FileName>rec.bin</FileName><TStart>2024-03-01T20:00:00.500</TStart></File></Files>
      <Channels>
         <Channel><Id>1</Id><Enable>true</Enable><Name>EEG</Name><Offset>0</Offset><Gain>1</Gain>
            <AcquisitionRangeMax>0.0128</AcquisitionRangeMax></Channel>
         <Channel><Id>2</Id><Enable>false</Enable><Name>OFF</Name><Offset>0</Offset><Gain>1</Gain>
            <AcquisitionRangeMax>1</AcquisitionRangeMax></Channel>
         <Channel><Id>3</Id><Enable>true</Enable><Name>EMG</Name><Offset>0</Offset><Gain>1</Gain>
            <AcquisitionRangeMax>0.0128</AcquisitionRangeMax></Channel>
      </Channels>
      <NbChan>3</NbChan><HeaderOffset>0</HeaderOffset><AcquisitionType>int16</AcquisitionType>
   </Acquisition>
   <Videos/>
   <Hypnogram><SamplingRate>0.2</SamplingRate><Enable>true</Enable>
      <Files><File><FileName>rec.H</FileName><TStart>2024-03-01T20:00:05</TStart></File></Files>
      <Statuses>
         <Status><Level>0</Level><Label>ND</Label><Key>0</Key><Color>4286611584</Color></Status>
         <Status><Level>1</Level><Label>WK</Label><Key>1</Key><Color>4278190335</Color></Status>
         <Status><Level>2</Level><Label>SWS</Label><Key>2</Key><Color>4294901760</Color></Status>
      </Statuses>
   </Hypnogram>
</Animal>"""


def test_convert_v1(tmp_path):
    np.arange(100 * 600 * 2, dtype="<i2").tofile(tmp_path / "rec.bin")        # 2 voies actives, 10 min
    hyp = np.zeros(595, "<u2")
    hyp[100:200], hyp[300:400] = 1, 2
    hyp.tofile(tmp_path / "rec.H")
    (tmp_path / "rat12.exp").write_text(V1, encoding="utf-8")
    old = (tmp_path / "rat12.exp").read_bytes()

    out = convert_to_v2(str(tmp_path / "rat12.exp"))
    assert out.endswith("rat12_v2.exp") and (tmp_path / "rat12.exp").read_bytes() == old    # original intact
    assert (tmp_path / "rec.H").read_bytes() == hyp.tobytes()                              # .H non réécrit
    rec = load_exp(out)
    assert rec.meta["version"] == 3 and rec.meta["name"] == "Rat12"
    assert [c.name for c in rec.channels] == ["EEG", "EMG"]
    assert rec.channel("EMG").group.read_raw(1, 0, 3).tolist() == [1, 3, 5]                 # voie désactivée sautée
    (t,) = rec.tracks
    assert t.path.endswith(".epochs.tsv") and t.files[0].path == str(tmp_path / "rec.H")   # .H référencé en place
    assert t.name == "Hypnogram" and t.epoch == 5 and [s.label for s in t.states] == ["ND", "WK", "SWS"]
    assert t.states[1].color == "#0000ff"
    assert t.value_at(t.origin + 150) == 1 and t.value_at(t.origin + 350) == 2
    xml = open(out, encoding="utf-8").read()
    assert "<AcquisitionGroups>" in xml and "<Acquisition>" not in xml and "<ScoringTracks>" not in xml


def test_converted_path_same_folder(tmp_path):
    """Le .exp converti est proposé dans le MÊME dossier que l'ancien ; un ancien .exp sans
    nom (« .exp ») prend le nom de son dossier."""
    from snoopy.io.exp import converted_path
    d = tmp_path / "4"
    d.mkdir()
    assert converted_path(str(d / ".exp")) == str(d / "4_v2.exp")
    assert converted_path(str(d / "rat12.exp")) == str(d / "rat12_v2.exp")


def test_convert_v1_video_nan_duration(tmp_path):
    """SlipAnalysis writes NaN for a video it could not read (damaged header): treated as
    missing (duration 0), the conversion must not fail."""
    vid = """<Videos><Video><Name>Loc1</Name><SamplingRate>10</SamplingRate><Enable>true</Enable><Files>
      <File><FileName>a_2024-03-01_20-00-00-000_Loc1.avi</FileName><TStart>2024-03-01T20:00:00</TStart>
         <Duration>600000</Duration><SamplingRate>10</SamplingRate></File>
      <File><FileName>b_2024-03-01_20-10-00-000_Loc1.avi</FileName><TStart>2024-03-01T20:10:00</TStart>
         <Duration>NaN</Duration><SamplingRate>NaN</SamplingRate></File>
    </Files></Video></Videos>"""
    np.arange(100 * 600 * 2, dtype="<i2").tofile(tmp_path / "rec.bin")
    np.zeros(595, "<u2").tofile(tmp_path / "rec.H")
    (tmp_path / "rat12.exp").write_text(V1.replace("<Videos/>", vid), encoding="utf-8")
    out = convert_to_v2(str(tmp_path / "rat12.exp"))
    (g,) = load_exp(out).videos
    assert [round(f.duration) for f in g.files] == [600, 0]
    assert "NaN" not in open(out, encoding="utf-8").read()
