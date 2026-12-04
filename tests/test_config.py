"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Test how settings are read from the environment and .env, and how they are validated.
"""

from unittest.mock import Mock, patch

import pytest

import preflight
import sandbox_agent_server
import sandbox_basics
from tests.helpers import TEST_REGION

# The smallest configuration demo 2 accepts.
BASE = {"REGION": TEST_REGION, "PROJECT_ID": "p", "MODEL_ID": "m"}


def set_environment(monkeypatch: pytest.MonkeyPatch, variables: dict[str, str]) -> None:
    """Export variables for one test, as a shell or a container would.

    Args:
        monkeypatch: Pytest helper that removes the variables after the test.
        variables: Names and values to export.
    """
    for name, value in variables.items():
        monkeypatch.setenv(name, value)


def test_missing_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject missing and whitespace-only configuration before any OCI call."""
    set_environment(monkeypatch, {"PROJECT_ID": " ", "MODEL_ID": ""})
    with pytest.raises(SystemExit, match="REGION, PROJECT_ID, MODEL_ID"):
        sandbox_agent_server.load_configuration()


def test_exported_variables_override_dotenv(monkeypatch, env_file) -> None:
    """Prefer exported variables, so a container can configure every demo."""
    env_file("REGION=dotenv-region\nPROJECT_ID=dotenv-project\nMODEL_ID=m\n")
    set_environment(monkeypatch, {"REGION": TEST_REGION, "PROJECT_ID": "exported"})

    settings = sandbox_agent_server.load_configuration()

    assert settings["REGION"] == TEST_REGION
    assert settings["PROJECT_ID"] == "exported"
    # .env still fills in what the environment does not set.
    assert settings["MODEL_ID"] == "m"
    preflight.check_env_file()
    assert preflight.ctx.settings["REGION"] == TEST_REGION


def test_runs_without_dotenv_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read everything from the environment when there is no .env, as in a pod."""
    set_environment(monkeypatch, BASE)

    assert sandbox_agent_server.load_configuration()["REGION"] == TEST_REGION
    assert "no .env" in preflight.check_env_file()
    preflight.check_region()


@pytest.mark.parametrize(
    ("extra", "auth_type", "error"),
    [
        ({}, "api_key", None),
        ({"OCI_AUTH_TYPE": "RESOURCE_PRINCIPAL"}, None, "COMPARTMENT_ID"),
        (
            {"OCI_AUTH_TYPE": "resource_principal", "COMPARTMENT_ID": "c"},
            "resource_principal",
            None,
        ),
        (
            {
                "OCI_AUTH_TYPE": "oke_workload_identity",
                "MODEL_PROVIDER": "openai",
                "OPENAI_API_KEY": "test",
            },
            "oke_workload_identity",
            None,
        ),
        (
            {"OCI_AUTH_TYPE": "instance_principal", "COMPARTMENT_ID": "c"},
            "instance_principal",
            None,
        ),
        ({"OCI_AUTH_TYPE": "password"}, None, "OCI_AUTH_TYPE"),
    ],
)
def test_oci_auth_type(monkeypatch, extra, auth_type, error) -> None:
    """Accept the four auth types; a principal needs COMPARTMENT_ID for OCI models."""
    set_environment(monkeypatch, BASE | extra)
    if error:
        with pytest.raises(SystemExit, match=error):
            sandbox_agent_server.load_configuration()
        return
    assert sandbox_agent_server.load_configuration()["OCI_AUTH_TYPE"] == auth_type


@pytest.mark.parametrize(
    ("extra", "error"),
    [
        ({"HOST": "0.0.0.0"}, "LOCUS_SERVER_API_KEY"),
        ({"PORT": "http"}, "PORT"),
    ],
)
def test_invalid_server_binding(monkeypatch, extra, error) -> None:
    """Refuse an exposed HOST without LOCUS_SERVER_API_KEY and a non-numeric PORT."""
    set_environment(monkeypatch, BASE | extra)
    with pytest.raises(SystemExit, match=error):
        sandbox_agent_server.load_configuration()


def test_exposed_server_requires_the_token(monkeypatch) -> None:
    """Accept an exposed HOST with a token, and never allow unauthenticated calls."""
    exposed = {"HOST": "0.0.0.0", "LOCUS_SERVER_API_KEY": "token", "PORT": "9000"}
    set_environment(monkeypatch, BASE | exposed)

    settings = sandbox_agent_server.load_configuration()
    with patch.object(sandbox_agent_server, "AgentServer") as server_class:
        sandbox_agent_server.create_server(settings)

    assert (settings["HOST"], settings["PORT"]) == ("0.0.0.0", "9000")
    assert server_class.call_args.kwargs["allow_unauthenticated"] is False


@pytest.mark.parametrize(
    ("provider_line", "extra", "provider"),
    [
        ("", {}, "oci"),
        ("MODEL_PROVIDER=openai\n", {"OPENAI_API_KEY": "test"}, "openai"),
    ],
)
def test_valid_model_provider(monkeypatch, env_file, provider_line, extra, provider):
    """Default to OCI, accept OpenAI with a key, and never return the key."""
    env_file(f"PROJECT_ID=p\nMODEL_ID=m\nREGION={TEST_REGION}\n{provider_line}")
    set_environment(monkeypatch, extra)
    preflight.check_env_file()

    settings = sandbox_agent_server.load_configuration()

    assert settings["MODEL_PROVIDER"] == provider
    assert "OPENAI_API_KEY" not in settings
    assert provider in preflight.check_provider()
    if provider == "oci":
        with pytest.raises(preflight.CheckNotNeeded):
            preflight.check_openai_key()
    else:
        preflight.check_openai_key()


@pytest.mark.parametrize(
    ("provider_line", "error", "check"),
    [
        ("MODEL_PROVIDER=OpenAI\n", "OPENAI_API_KEY", "check_openai_key"),
        ("MODEL_PROVIDER=anthropic\n", "MODEL_PROVIDER", "check_provider"),
    ],
)
def test_invalid_model_provider(env_file, provider_line, error, check) -> None:
    """Require OPENAI_API_KEY for OpenAI and reject other providers, in both tools."""
    env_file(f"PROJECT_ID=p\nMODEL_ID=m\nREGION={TEST_REGION}\n{provider_line}")
    preflight.check_env_file()

    with pytest.raises(SystemExit, match=error):
        sandbox_agent_server.load_configuration()
    with pytest.raises(preflight.CheckFailed, match=error):
        getattr(preflight, check)()


def test_region_is_read_from_dotenv(env_file, sandbox) -> None:
    """Fill in the region from .env for the direct demo, server, and preflight."""
    env_file(f'PROJECT_ID=test-project\nREGION=" {TEST_REGION} "\n')
    sandbox.backend.read_bytes.return_value = b"category,total\nTravel,10.00\n"
    sandbox.backend.exec.return_value = Mock(
        output=b"60\n", timed_out=False, exit_code=0
    )

    # The direct demo only needs the project and region.
    sandbox_basics.main()

    assert sandbox.create.call_args.kwargs["region"] == TEST_REGION
    assert sandbox.create.call_args.kwargs["auth_type"] == "api_key"
    # Demo 1 saves the summary that the script wrote inside the sandbox.
    summary = sandbox_basics.OUTPUT_DIR / "summary.csv"
    assert summary.read_bytes() == b"category,total\nTravel,10.00\n"
    preflight.check_env_file()
    preflight.check_region()
    preflight.ctx.oci = Mock()
    preflight.ctx.oci.config.from_file.return_value = {"region": "profile-region"}
    preflight.check_oci_profile()
    assert preflight.ctx.oci_config["region"] == TEST_REGION
