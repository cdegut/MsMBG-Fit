"""Session files: `.msmbg` round trip, and import of the `.pkl` sessions of earlier versions."""

import io
import json
import pickle
import zipfile
from pathlib import Path

import numpy as np
import pytest

from msmbg_core import session_file
from msmbg_core.data_structures import MSData
from msmbg_core.session import Session
from msmbg_core.session_file import (
    SessionFileError,
    load_pickle_session,
    load_session,
    read_session,
    save_session,
    session_bytes,
    to_json,
)

REPO = Path(__file__).resolve().parent.parent
LEGACY_SESSIONS = ["Data1.pkl", "Sharp.pkl", "data2.pkl", "highAsymmetry.pkl"]


def content(session: Session) -> dict:
    """Everything a session holds, in a form that can be compared."""
    spectrum = session.spectrum
    document = to_json(session_file.session_document(session))
    document["arrays"] = {
        name: getattr(spectrum, name).tolist()
        for name in ("original_data", "working_data", "baseline", "baseline_corrected")
    }
    return document


@pytest.mark.parametrize("name", LEGACY_SESSIONS)
def test_pickle_import_matches_the_previous_loader(name):
    old = MSData()
    old.load_from_file(str(REPO / name))
    session = load_pickle_session(REPO / name)
    new = session.spectrum
    for array in ("original_data", "working_data", "baseline", "baseline_corrected"):
        assert np.array_equal(getattr(new, array), getattr(old, array)), array
    assert to_json(new.peaks) == to_json(old.peaks)
    assert to_json(new.fit_summary) == to_json(old.fit_summary)
    assert new.matching_data == old.matching_data
    # Settings are filled from what the pickle holds
    assert session.finding.baseline_window == old.baseline_window
    assert session.matching.block_width == old.block_width
    for k, entry in enumerate(old.matching_data):
        if entry:
            series = session.matching.series[k]
            assert [series.molecular_weight, series.charges, series.nb_peaks] == entry[:3]
            assert len(session.mz_lines[k]) <= entry[2]


@pytest.mark.parametrize("name", LEGACY_SESSIONS)
def test_pickle_converts_to_msmbg_without_loss(name, tmp_path):
    session = load_pickle_session(REPO / name)
    path = tmp_path / "session.msmbg"
    save_session(session, path)
    loaded = load_session(path)
    # The baseline is recomputed on load. The one stored in a pickle can come from
    # another version of the baseline library: it is reproduced closely, not exactly
    expected, actual = content(session), content(loaded)
    for array in ("baseline", "baseline_corrected"):
        stored = np.array(expected["arrays"].pop(array))
        rebuilt = np.array(actual["arrays"].pop(array))
        assert np.allclose(rebuilt, stored, rtol=1e-5, atol=1e-3 * np.abs(stored).max()), array
    assert actual == expected
    session = loaded
    # The file is a zip of strict JSON and one array (no pickle inside)
    with zipfile.ZipFile(path) as archive:
        assert sorted(archive.namelist()) == ["original_data.npy", "session.json"]
        json.loads(archive.read("session.json"), parse_constant=pytest.fail)
    # Reading either format by content, and saving again, changes nothing
    assert content(read_session(path)) == content(session)
    assert content(read_session(REPO / name))["peaks"] == content(session)["peaks"]
    assert session_bytes(load_session(path)) == session_bytes(session)


def test_load_into_an_existing_session_keeps_its_objects():
    saved = session_bytes(load_pickle_session(REPO / "highAsymmetry.pkl"))
    session = Session()
    spectrum = session.spectrum
    assert load_session(io.BytesIO(saved), into=session) is session
    assert session.spectrum is spectrum
    assert spectrum.peaks and spectrum.fit_summary is not None


def test_non_finite_numbers_and_numpy_values_are_stored():
    session = load_pickle_session(REPO / "highAsymmetry.pkl")
    peak = next(iter(session.spectrum.peaks.values()))
    peak.se_integral = np.float64("nan")
    peak.se_x0 = float("inf")
    peak.marked_bad = np.bool_(True)
    session.spectrum.fit_summary.r2_flat_gain = float("nan")
    loaded = load_session(io.BytesIO(session_bytes(session)))
    again = next(iter(loaded.spectrum.peaks.values()))
    assert np.isnan(again.se_integral) and again.se_x0 == float("inf")
    assert again.marked_bad is True and again.is_bad
    assert np.isnan(loaded.spectrum.fit_summary.r2_flat_gain)


def test_user_peaks_keep_integer_ids():
    session = load_pickle_session(REPO / "Data1.pkl")
    loaded = load_session(io.BytesIO(session_bytes(session)))
    assert list(loaded.spectrum.peaks) == [int(p) for p in session.spectrum.peaks]
    assert all(type(p) is int for p in loaded.spectrum.peaks)


def test_working_data_that_clipping_cannot_rebuild_is_stored():
    session = load_pickle_session(REPO / "highAsymmetry.pkl")
    spectrum = session.spectrum
    spectrum.working_data = spectrum.original_data[::2]  # not a clipped range
    spectrum.correct_baseline(spectrum.baseline_window)
    data = session_bytes(session)
    assert "working_data.npy" in zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert np.array_equal(load_session(io.BytesIO(data)).spectrum.working_data, spectrum.working_data)


def test_empty_session_round_trip():
    loaded = load_session(io.BytesIO(session_bytes(Session())))
    assert loaded.spectrum.original_data.shape == (0, 2)
    assert loaded.spectrum.peaks == {}


def rewrite(data: bytes, change) -> io.BytesIO:
    """A copy of a session file with session.json modified by `change`."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            raw = source.read(name)
            if name == "session.json":
                document = json.loads(raw)
                change(document)
                raw = json.dumps(document)
            target.writestr(name, raw)
    out.seek(0)
    return out


def test_missing_and_unknown_fields_are_tolerated():
    data = session_bytes(load_pickle_session(REPO / "highAsymmetry.pkl"))

    def change(document):
        for peak in document["peaks"].values():
            del peak["laplace_message"]
            peak["field_of_a_later_version"] = 1
        del document["settings"]["fit"]["use_reduced"]
        del document["fit_summary"]["r2_flat_gain"]

    loaded = load_session(rewrite(data, change))
    assert all(p.laplace_message == "" for p in loaded.spectrum.peaks.values())
    assert loaded.fit.use_reduced is True
    assert loaded.spectrum.fit_summary is not None


def test_newer_format_is_refused_and_older_is_upgraded(monkeypatch):
    data = session_bytes(load_pickle_session(REPO / "highAsymmetry.pkl"))
    with pytest.raises(SessionFileError, match="newer version"):
        load_session(rewrite(data, lambda d: d.update(version=session_file.VERSION + 1)))

    def upgrade(document):
        document["spectrum"]["block_width"] = 77
        return document

    monkeypatch.setattr(session_file, "VERSION", 2)
    monkeypatch.setattr(session_file, "UPGRADES", {1: upgrade})
    assert load_session(io.BytesIO(data)).spectrum.block_width == 77


def test_other_files_are_refused(tmp_path):
    with pytest.raises(SessionFileError):
        read_session(io.BytesIO(b"m/z,intensity\n1,2\n"))
    with pytest.raises(SessionFileError):
        load_session(io.BytesIO(b"not a zip"))

    # A pickle must not be able to run code: only session classes are built
    class Evil:
        def __reduce__(self):
            return (Path.touch, (tmp_path / "ran",))

    with pytest.raises(SessionFileError):
        read_session(io.BytesIO(pickle.dumps(Evil())))
    assert not (tmp_path / "ran").exists()
    with pytest.raises(SessionFileError):
        read_session(io.BytesIO(pickle.dumps({"a": 1})))
