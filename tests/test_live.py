"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Run demo 1 against real OCI resources; opt-in with python -m pytest -m live.
"""

import csv

import pytest

import sandbox_basics


def expected_total() -> str:
    """Compute the expense total locally, to compare with the sandbox's result.

    Returns:
        The total of the amount column, with two decimals.
    """
    with sandbox_basics.INPUT_FILE.open(newline="", encoding="utf-8") as file:
        return f"{sum(float(row['amount']) for row in csv.DictReader(file)):.2f}"


@pytest.mark.live
def test_sandbox_basics_end_to_end(capsys: pytest.CaptureFixture[str]) -> None:
    """Create a real sandbox, summarize the expenses, download the summary.

    It uses the real configuration (exported variables and .env) and takes
    under a minute. Run python preflight.py first if it fails.
    """
    sandbox_basics.main()

    output = capsys.readouterr().out
    assert f"TOTAL {expected_total():>10}" in output
    assert "Largest expense:" in output
    summary = (sandbox_basics.OUTPUT_DIR / "summary.csv").read_text(encoding="utf-8")
    assert summary.startswith("category,total")
