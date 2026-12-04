"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Run demo 1 against real OCI resources; opt-in with python -m pytest -m live.
"""

import pytest

import sandbox_basics


@pytest.mark.live
def test_sandbox_basics_end_to_end(capsys: pytest.CaptureFixture[str]) -> None:
    """Create a real sandbox, run the calculation, and delete the sandbox.

    It uses the real configuration (exported variables and .env) and takes
    about a minute. Run python preflight.py first if it fails.
    """
    sandbox_basics.main()

    assert "Sum calculated inside the sandbox: 60" in capsys.readouterr().out
