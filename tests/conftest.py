"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Isolate offline tests from the real environment and provide shared fixtures.
"""

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from locus.harness import OCISandboxBackend

import demo_config
import preflight
import sandbox_agent_server
import sandbox_basics

# Every variable the demos read. Offline tests start with none of them set.
DEMO_VARIABLES = (
    "REGION",
    "PROJECT_ID",
    "MODEL_PROVIDER",
    "MODEL_ID",
    "OPENAI_API_KEY",
    "OCI_AUTH_TYPE",
    "OCI_PROFILE",
    "COMPARTMENT_ID",
    "HOST",
    "PORT",
    "LOCUS_SERVER_API_KEY",
)


@pytest.fixture(autouse=True)
def isolated_configuration(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Hide the developer's shell variables and .env from every offline test.

    The environment is restored after each test, including variables that
    load_dotenv added. Downloaded files go to tmp_path/output instead of the
    repository's output folder. Tests marked live keep the real configuration.

    Args:
        request: The running test, used to detect the live marker.
        tmp_path: A per-test directory that holds the test's .env file.
        monkeypatch: Pytest helper that undoes attribute changes.

    Yields:
        Nothing; the isolation lasts for the whole test.
    """
    if request.node.get_closest_marker("live"):
        yield
        return
    with patch.dict(os.environ):
        for name in DEMO_VARIABLES:
            os.environ.pop(name, None)
        # demo_config reads tmp_path/.env, which exists only if a test writes it.
        monkeypatch.setattr(demo_config, "ENV_FILE", tmp_path / ".env")
        monkeypatch.setattr(preflight, "ctx", preflight.Context())
        for module in (sandbox_basics, sandbox_agent_server):
            monkeypatch.setattr(module, "OUTPUT_DIR", tmp_path / "output")
        yield


@pytest.fixture
def env_file(tmp_path: Path) -> Callable[[str], Path]:
    """Return a function that writes the .env file demo_config reads in this test.

    Args:
        tmp_path: The per-test directory used by isolated_configuration.

    Returns:
        A function that takes the file's content and returns its path.
    """

    def write(content: str) -> Path:
        """Write the test's .env file.

        Args:
            content: The file's lines.

        Returns:
            The path of the written file.
        """
        path = tmp_path / ".env"
        path.write_text(content, encoding="utf-8")
        return path

    return write


@pytest.fixture
def sandbox(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replace OCI sandbox creation with a mock backend for both demos.

    Args:
        monkeypatch: Pytest helper that restores OCISandboxBackend.create.

    Returns:
        backend: the mock sandbox; create: the mock that returned it.
    """
    backend = Mock(sandbox_id="test-sandbox")
    create = Mock(return_value=backend)
    monkeypatch.setattr(OCISandboxBackend, "create", create)
    return SimpleNamespace(backend=backend, create=create)
