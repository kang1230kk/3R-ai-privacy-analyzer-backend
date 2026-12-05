"""Unit tests for the 3R agreement rules."""

import json

from ai_privacy_analyzer.agreement import find_mismatches, main, within_tolerance

REFERENCE = {
    "metadata": {"n_rows_after": 42, "columns": ["a", "b"]},
    "summary": {"mean": 14494.57153846154, "min": 5733.72, "missing_count": 0},
    "median_or_none": {"median": None},
}


def _copy():
    return {
        "metadata": {"n_rows_after": 42, "columns": ["a", "b"]},
        "summary": {"mean": 14494.57153846154, "min": 5733.72, "missing_count": 0},
        "median_or_none": {"median": None},
    }


def test_identical_outputs_agree():
    """Two identical outputs have no mismatches."""
    assert not find_mismatches(REFERENCE, _copy())


def test_derived_value_within_tolerance_agrees():
    """A derived mean may differ by floating-point noise."""
    candidate = _copy()
    candidate["summary"]["mean"] = 14494.57153846154 * (1 + 1e-12)
    assert not find_mismatches(REFERENCE, candidate)


def test_derived_value_beyond_tolerance_disagrees():
    """A derived mean beyond the tolerance is a mismatch."""
    candidate = _copy()
    candidate["summary"]["mean"] = 14494.5716
    assert find_mismatches(REFERENCE, candidate) == [
        "$.summary.mean: 14494.5716 differs from 14494.57153846154 beyond tolerance"
    ]


def test_raw_value_gets_no_tolerance():
    """A raw value such as min must match exactly."""
    candidate = _copy()
    candidate["summary"]["min"] = 5733.72 + 1e-9
    assert find_mismatches(REFERENCE, candidate)


def test_missing_is_not_zero():
    """null and 0 disagree, even for a derived key."""
    candidate = _copy()
    candidate["median_or_none"]["median"] = 0.0
    assert find_mismatches(REFERENCE, candidate)


def test_counts_keys_and_order_must_match():
    """Counts, key sets, and list order are compared exactly."""
    count_changed = _copy()
    count_changed["metadata"]["n_rows_after"] = 41
    assert find_mismatches(REFERENCE, count_changed)

    key_dropped = _copy()
    del key_dropped["summary"]["missing_count"]
    assert find_mismatches(REFERENCE, key_dropped) == [
        "$.summary.missing_count: missing from candidate"
    ]

    reordered = _copy()
    reordered["metadata"]["columns"] = ["b", "a"]
    assert len(find_mismatches(REFERENCE, reordered)) == 2


def test_int_and_float_are_different_types():
    """A count that turns into a float is a mismatch."""
    candidate = _copy()
    candidate["metadata"]["n_rows_after"] = 42.0
    assert find_mismatches(REFERENCE, candidate)


def test_tolerance_formula():
    """The tolerance is max(1e-9, 1e-9 * abs(expected))."""
    assert within_tolerance(1e-10, 0.0)
    assert not within_tolerance(2e-9, 0.0)
    assert within_tolerance(1_000_000.0005, 1_000_000.0)
    assert not within_tolerance(1_000_000.002, 1_000_000.0)


def test_command_line_prints_agree(tmp_path, capsys):
    """The command prints AGREE and exits 0 when the outputs agree."""
    reference, candidate = tmp_path / "ref.json", tmp_path / "cand.json"
    reference.write_text(json.dumps(REFERENCE), encoding="utf-8")
    candidate.write_text(json.dumps(_copy()), encoding="utf-8")

    assert main([str(reference), str(candidate)]) == 0
    assert capsys.readouterr().out == "AGREE\n"


def test_command_line_lists_mismatches(tmp_path, capsys):
    """The command lists every mismatch and exits 1."""
    changed = _copy()
    changed["metadata"]["n_rows_after"] = 41
    changed["median_or_none"]["median"] = 0
    reference, candidate = tmp_path / "ref.json", tmp_path / "cand.json"
    reference.write_text(json.dumps(REFERENCE), encoding="utf-8")
    candidate.write_text(json.dumps(changed), encoding="utf-8")

    assert main([str(reference), str(candidate)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "$.median_or_none.median: 0 differs from None",
        "$.metadata.n_rows_after: 41 differs from 42",
        "DISAGREE: 2 mismatch(es)",
    ]


def test_command_line_reports_unreadable_files(tmp_path, capsys):
    """A missing or invalid file is an error (exit 2), not a disagreement."""
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main([str(bad), str(tmp_path / "missing.json")]) == 2
    assert "Cannot read outputs" in capsys.readouterr().err
