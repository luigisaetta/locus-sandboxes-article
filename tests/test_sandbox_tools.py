"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Test the sandbox session rules: workspace paths, downloads, command errors, cleanup.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from sandbox_tools import SandboxSession
from tests.helpers import TEST_REGION


def make_session(output_dir: Path | None = None) -> SandboxSession:
    """Create a session for the test project, without creating a sandbox.

    Args:
        output_dir: Optional local folder for downloaded files.

    Returns:
        A session with no active sandbox.
    """
    return SandboxSession("test-project", region=TEST_REGION, output_dir=output_dir)


def test_requires_an_active_sandbox() -> None:
    """Reject file operations before a sandbox exists."""
    with pytest.raises(RuntimeError):
        make_session().read_file("/workspace/expenses.csv")


@pytest.mark.parametrize(
    "path", ["expenses.csv", "/etc/passwd", "/workspace/../expenses.csv"]
)
def test_rejects_paths_outside_workspace(path: str) -> None:
    """Reject relative paths and paths that leave /workspace."""
    with pytest.raises(ValueError):
        make_session().upload_file(path, "10\n")


def test_download_keeps_only_the_file_name(sandbox, tmp_path: Path) -> None:
    """Save a sandbox file under the output folder, whatever its remote folder."""
    sandbox.backend.read_bytes.return_value = b"category,total\n"
    session = make_session(output_dir=tmp_path / "output")
    session.create_sandbox()

    message = session.download_file("/workspace/reports/summary.csv")

    sandbox.backend.read_bytes.assert_called_once_with("/workspace/reports/summary.csv")
    assert (tmp_path / "output" / "summary.csv").read_bytes() == b"category,total\n"
    assert "summary.csv" in message
    with pytest.raises(ValueError):
        session.download_file("/etc/passwd")


def test_download_needs_an_output_folder(sandbox) -> None:
    """Refuse downloads when the application configured no local folder."""
    session = make_session()
    session.create_sandbox()
    with pytest.raises(RuntimeError, match="output folder"):
        session.download_file("/workspace/summary.csv")
    sandbox.backend.read_bytes.assert_not_called()


@pytest.mark.parametrize(
    ("timed_out", "exit_code", "error"),
    [(True, 0, TimeoutError), (False, 1, RuntimeError)],
)
def test_command_failures(sandbox, timed_out, exit_code, error) -> None:
    """Report a timeout and a nonzero exit code as errors the model can read."""
    session = make_session()
    session.create_sandbox()
    sandbox.backend.exec.return_value = SimpleNamespace(
        output=b"command failed", timed_out=timed_out, exit_code=exit_code
    )
    with pytest.raises(error):
        session.run_command("python3 /workspace/calculate.py")


def test_idempotent_create_and_cleanup(sandbox) -> None:
    """Create one sandbox, delete it only once, and refuse to reuse the session."""
    session = make_session()
    session.create_sandbox()
    session.create_sandbox()
    session.close_sandbox()
    session.close_sandbox()

    sandbox.create.assert_called_once()
    sandbox.backend.close.assert_called_once()
    with pytest.raises(RuntimeError):
        session.create_sandbox()
