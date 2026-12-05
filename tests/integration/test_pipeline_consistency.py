"""The package cleans exactly like the studio, and its generated files are current."""

import json
from pathlib import Path

import pandas as pd

from ai_privacy_analyzer import run_clean_pipeline
from ai_privacy_analyzer.executor import _run_flexible_pipeline
from ai_privacy_analyzer.render import main, render_files

ROOT = Path(__file__).resolve().parents[2]
SPEC = json.loads((ROOT / "clean_data.pipeline.json").read_text(encoding="utf-8"))
SAMPLE_CSV = ROOT / "tests" / "data" / "hospital_sample.csv"


def test_generated_files_are_up_to_date():
    """pipeline_steps.py and dataset.py are what the generator makes from the JSON.

    If this fails, run `make render` instead of editing the files by hand.
    """
    for relative, text in render_files(SPEC).items():
        committed = (ROOT / relative).read_text(encoding="utf-8")
        assert committed.replace("\r\n", "\n") == text, relative


def test_render_check_command_reports_current_files():
    """`python -m ai_privacy_analyzer.render --check` exits 0 on this repo."""
    assert main([str(ROOT / "clean_data.pipeline.json"), "--check"]) == 0


def test_package_cleans_exactly_like_the_studio():
    """The studio (POST /execute) and the package give identical cleaned data."""
    studio, _, step_error = _run_flexible_pipeline(SAMPLE_CSV, SPEC["pipeline"])
    assert step_error is None

    package, summary = run_clean_pipeline(SAMPLE_CSV)

    pd.testing.assert_frame_equal(studio, package)
    assert summary["metadata"]["n_rows_after"] == studio.shape[0]
