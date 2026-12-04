"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Test settings, OCI auth, model providers, sandbox lifecycle, and HTTP offline.
"""

# Run with python -m unittest -v test_demos.

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi import Request
from fastapi.responses import StreamingResponse
from locus.testing import ScriptedModel, text, tool_call

import demo_config
import preflight
import sandbox_agent_server
import sandbox_basics
from sandbox_tools import SandboxSession

TEST_REGION = "test-region-1"
TEST_COMPARTMENT = "ocid1.compartment.oc1..test"


def make_settings(**overrides: str) -> dict[str, str]:
    """Build validated settings like demo_config returns, for direct use in tests.

    Args:
        **overrides: Settings that replace the defaults.

    Returns:
        A complete settings dictionary.
    """
    settings = {
        "REGION": TEST_REGION,
        "PROJECT_ID": "test-project",
        "MODEL_PROVIDER": "oci",
        "MODEL_ID": "test-model",
        "OCI_AUTH_TYPE": "api_key",
        "OCI_PROFILE": "DEFAULT",
        "COMPARTMENT_ID": "",
        "HOST": "127.0.0.1",
        "PORT": "8000",
    }
    settings.update(overrides)
    return settings


def write_env_file(directory: str, content: str) -> Path:
    """Write a .env file for a test.

    Args:
        directory: Temporary directory that holds the file.
        content: The file's lines.

    Returns:
        The path of the written file.
    """
    env_file = Path(directory) / ".env"
    env_file.write_text(content, encoding="utf-8")
    return env_file


class ClosableModel(ScriptedModel):
    """Record model-client cleanup without making provider requests."""

    closed = False

    async def aclose(self) -> None:
        """Record that the model client was closed."""
        self.closed = True


class OpenAIClosableModel(ScriptedModel):
    """Mimic OpenAIModel, which closes with close() instead of aclose()."""

    closed = False

    async def close(self) -> None:
        """Record that the model client was closed."""
        self.closed = True


class SandboxTests(unittest.TestCase):
    """Verify error handling and lifecycle rules around the OCI backend."""

    def test_requires_an_active_sandbox_and_workspace_paths(self) -> None:
        """Reject operations without a sandbox and paths outside the workspace."""
        session = SandboxSession("test-project", region=TEST_REGION)
        with self.assertRaises(RuntimeError):
            session.read_file("/workspace/numbers.txt")
        for path in ("numbers.txt", "/etc/passwd", "/workspace/../numbers.txt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                session.upload_file(path, "10\n")

    def test_command_failures_and_idempotent_cleanup(self) -> None:
        """Report timeout and exit errors and delete an active sandbox only once."""
        backend = Mock(sandbox_id="test-sandbox")
        session = SandboxSession("test-project", region=TEST_REGION)
        with patch("sandbox_tools.OCISandboxBackend.create", return_value=backend):
            session.create_sandbox()
            session.create_sandbox()
        for timed_out, exit_code, error in (
            (True, 0, TimeoutError),
            (False, 1, RuntimeError),
        ):
            backend.exec.return_value = SimpleNamespace(
                output=b"command failed", timed_out=timed_out, exit_code=exit_code
            )
            with self.subTest(error=error), self.assertRaises(error):
                session.run_command("python3 /workspace/calculate.py")
        session.close_sandbox()
        session.close_sandbox()
        backend.close.assert_called_once()
        with self.assertRaises(RuntimeError):
            session.create_sandbox()

    def test_missing_configuration(self) -> None:
        """Reject missing and whitespace-only configuration before any OCI call."""
        with (
            patch.object(demo_config, "load_dotenv"),
            patch.dict(os.environ, {"PROJECT_ID": " ", "MODEL_ID": ""}, clear=True),
            self.assertRaisesRegex(SystemExit, "REGION, PROJECT_ID, MODEL_ID"),
        ):
            sandbox_agent_server.load_configuration()

    def test_exported_variables_override_dotenv(self) -> None:
        """Prefer exported variables, so a container can configure every demo."""
        with TemporaryDirectory() as directory:
            env_file = write_env_file(
                directory,
                "REGION=dotenv-region\nPROJECT_ID=dotenv-project\nMODEL_ID=m\n",
            )
            exported = {"REGION": TEST_REGION, "PROJECT_ID": "exported-project"}
            with (
                patch.dict(os.environ, exported, clear=True),
                patch.object(demo_config, "ENV_FILE", env_file),
                patch.object(preflight, "ctx", preflight.Context()),
            ):
                settings = sandbox_agent_server.load_configuration()
                self.assertEqual(settings["REGION"], TEST_REGION)
                self.assertEqual(settings["PROJECT_ID"], "exported-project")
                # .env still fills in what the environment does not set.
                self.assertEqual(settings["MODEL_ID"], "m")
                preflight.check_env_file()
                self.assertEqual(preflight.ctx.settings["REGION"], TEST_REGION)

    def test_runs_without_dotenv_file(self) -> None:
        """Read everything from the environment when there is no .env, as in a pod."""
        exported = {"REGION": TEST_REGION, "PROJECT_ID": "p", "MODEL_ID": "m"}
        with (
            TemporaryDirectory() as directory,
            patch.dict(os.environ, exported, clear=True),
            patch.object(demo_config, "ENV_FILE", Path(directory) / ".env"),
            patch.object(preflight, "ctx", preflight.Context()),
        ):
            self.assertEqual(
                sandbox_agent_server.load_configuration()["REGION"], TEST_REGION
            )
            self.assertIn("no .env", preflight.check_env_file())
            preflight.check_region()

    def test_oci_auth_type_configuration(self) -> None:
        """Accept the four auth types; a principal needs COMPARTMENT_ID for OCI models."""
        cases = (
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
                None,
                None,
            ),
            ({"OCI_AUTH_TYPE": "password"}, None, "OCI_AUTH_TYPE"),
        )
        base = {"REGION": TEST_REGION, "PROJECT_ID": "p", "MODEL_ID": "m"}
        for extra, auth_type, error in cases:
            with (
                self.subTest(extra=extra),
                patch.object(demo_config, "load_dotenv"),
                patch.dict(os.environ, base | extra, clear=True),
            ):
                if error:
                    with self.assertRaisesRegex(SystemExit, error):
                        sandbox_agent_server.load_configuration()
                    continue
                settings = sandbox_agent_server.load_configuration()
                if auth_type:
                    self.assertEqual(settings["OCI_AUTH_TYPE"], auth_type)

    def test_server_binding_requires_a_token_beyond_localhost(self) -> None:
        """Refuse an exposed HOST without LOCUS_SERVER_API_KEY and a non-numeric PORT."""
        base = {"REGION": TEST_REGION, "PROJECT_ID": "p", "MODEL_ID": "m"}
        cases = (
            ({"HOST": "0.0.0.0"}, "LOCUS_SERVER_API_KEY"),
            ({"PORT": "http"}, "PORT"),
            (
                {"HOST": "0.0.0.0", "LOCUS_SERVER_API_KEY": "token", "PORT": "9000"},
                None,
            ),
        )
        for extra, error in cases:
            with (
                self.subTest(extra=extra),
                patch.object(demo_config, "load_dotenv"),
                patch.dict(os.environ, base | extra, clear=True),
            ):
                if error:
                    with self.assertRaisesRegex(SystemExit, error):
                        sandbox_agent_server.load_configuration()
                    continue
                settings = sandbox_agent_server.load_configuration()
                self.assertEqual(
                    (settings["HOST"], settings["PORT"]), ("0.0.0.0", "9000")
                )
                with patch.object(sandbox_agent_server, "AgentServer") as server_class:
                    sandbox_agent_server.create_server(settings)
                self.assertFalse(server_class.call_args.kwargs["allow_unauthenticated"])

    def test_model_provider_configuration(self) -> None:
        """Default to OCI, require OPENAI_API_KEY for OpenAI, reject other providers."""
        cases = (
            ("", {}, "oci", None),
            ("MODEL_PROVIDER=OpenAI\n", {}, None, "OPENAI_API_KEY"),
            ("MODEL_PROVIDER=openai\n", {"OPENAI_API_KEY": "test"}, "openai", None),
            ("MODEL_PROVIDER=anthropic\n", {}, None, "MODEL_PROVIDER"),
        )
        for provider_line, extra_env, provider, error in cases:
            with (
                self.subTest(provider_line=provider_line),
                TemporaryDirectory() as directory,
            ):
                env_file = write_env_file(
                    directory,
                    "PROJECT_ID=test-project\nMODEL_ID=test-model\n"
                    f"REGION={TEST_REGION}\n{provider_line}",
                )
                with (
                    patch.dict(os.environ, extra_env, clear=True),
                    patch.object(demo_config, "ENV_FILE", env_file),
                    patch.object(preflight, "ctx", preflight.Context()),
                ):
                    preflight.check_env_file()
                    if error:
                        with self.assertRaisesRegex(SystemExit, error):
                            sandbox_agent_server.load_configuration()
                        expected = preflight.CheckFailed
                        check = (
                            preflight.check_openai_key
                            if error == "OPENAI_API_KEY"
                            else preflight.check_provider
                        )
                        with self.assertRaisesRegex(expected, error):
                            check()
                        continue
                    settings = sandbox_agent_server.load_configuration()
                    self.assertEqual(settings["MODEL_PROVIDER"], provider)
                    self.assertNotIn("OPENAI_API_KEY", settings)
                    self.assertIn(provider, preflight.check_provider())
                    if provider == "oci":
                        with self.assertRaises(preflight.CheckNotNeeded):
                            preflight.check_openai_key()
                    else:
                        preflight.check_openai_key()

    def test_region_is_read_from_dotenv(self) -> None:
        """Fill in the region from .env for the direct demo, server, and preflight."""
        with TemporaryDirectory() as directory:
            env_file = write_env_file(
                directory,
                f'PROJECT_ID=test-project\nMODEL_ID=test-model\nREGION=" {TEST_REGION} "\n',
            )
            backend = Mock(sandbox_id="test-sandbox")
            backend.read_bytes.return_value = b"10\n20\n30\n"
            backend.exec.return_value = SimpleNamespace(
                output=b"60\n", timed_out=False, exit_code=0
            )
            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(demo_config, "ENV_FILE", env_file),
                patch.object(preflight, "ctx", preflight.Context()),
                patch.object(
                    sandbox_basics.OCISandboxBackend, "create", return_value=backend
                ) as create,
            ):
                # The direct demo only needs the project and region.
                with patch.dict(os.environ, {"MODEL_ID": ""}):
                    sandbox_basics.main()
                self.assertEqual(create.call_args.kwargs["region"], TEST_REGION)
                self.assertEqual(create.call_args.kwargs["auth_type"], "api_key")
                self.assertEqual(
                    sandbox_agent_server.load_configuration()["REGION"], TEST_REGION
                )
                preflight.check_env_file()
                preflight.check_region()
                preflight.ctx.oci = Mock()
                preflight.ctx.oci.config.from_file.return_value = {
                    "region": "profile-region"
                }
                preflight.check_oci_profile()
                self.assertEqual(preflight.ctx.oci_config["region"], TEST_REGION)


class HttpAgentTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the real Locus tool loop and HTTP server with simulated OCI I/O."""

    async def test_analysis_and_cleanup_over_http(self) -> None:
        """Return the observed sum and clean up with or without an explicit close."""
        for explicit_close in (True, False):
            with self.subTest(explicit_close=explicit_close):
                backend = Mock(sandbox_id="test-sandbox")
                backend.read_bytes.return_value = b"10\n20\n30\n"
                backend.exec.side_effect = [
                    SimpleNamespace(
                        output=b"numbers.txt\n", timed_out=False, exit_code=0
                    ),
                    SimpleNamespace(
                        output=b"Sum calculated inside the sandbox: 60\n",
                        timed_out=False,
                        exit_code=0,
                    ),
                ]
                turns = [
                    tool_call("create_sandbox"),
                    tool_call("read_file", path="/workspace/numbers.txt"),
                    tool_call("run_command", command="ls -l /workspace/numbers.txt"),
                    tool_call(
                        "upload_file",
                        arguments={
                            "path": "/workspace/calculate.py",
                            "content": sandbox_basics.CALCULATION_SCRIPT,
                        },
                    ),
                    tool_call("run_command", command="python3 /workspace/calculate.py"),
                ]
                if explicit_close:
                    turns.append(tool_call("close_sandbox"))
                turns.append(text("The observed sum is 60."))
                model = ClosableModel(turns)
                with (
                    patch.object(
                        sandbox_agent_server, "OCIResponsesModel", return_value=model
                    ) as factory,
                    patch(
                        "sandbox_tools.OCISandboxBackend.create", return_value=backend
                    ) as create,
                    patch.dict(os.environ, {"LOCUS_SERVER_API_KEY": ""}),
                ):
                    server = sandbox_agent_server.create_server(make_settings())
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=server.app),
                        base_url="http://test",
                    ) as client:
                        health = await client.get("/health")
                        response = await client.post(
                            "/invoke", json={"prompt": "Run demo."}
                        )
                    self.assertEqual(health.status_code, 200)
                    self.assertEqual(response.status_code, 200)
                    payload = response.json()
                    self.assertTrue(payload["success"])
                    self.assertIn("60", payload["message"])
                    self.assertIs(type(payload["duration_ms"]), int)
                    self.assertEqual(payload["tool_calls"], 6 if explicit_close else 5)
                    backend.write_bytes.assert_any_call(
                        "/workspace/numbers.txt", b"10\n20\n30\n"
                    )
                    backend.write_bytes.assert_any_call(
                        "/workspace/calculate.py",
                        sandbox_basics.CALCULATION_SCRIPT.encode("utf-8"),
                    )
                    backend.close.assert_called_once()
                    self.assertEqual(create.call_args.kwargs["region"], TEST_REGION)
                    self.assertTrue(model.closed)
                    initial_prompt = "\n".join(
                        message.content or "" for message in model.received_messages[0]
                    )
                    for value in ("10", "20", "30", "60"):
                        self.assertNotIn(value, initial_prompt)
                    self.assertIn(
                        "Sum calculated inside the sandbox: 60",
                        str(model.received_messages),
                    )
                    factory.assert_called_once_with(
                        model="test-model",
                        region=TEST_REGION,
                        profile="DEFAULT",
                        project_ocid="test-project",
                        store=False,
                    )

    async def test_cleanup_after_model_failure(self) -> None:
        """Release the sandbox and model client when the model fails mid-run."""
        model = ClosableModel([tool_call("create_sandbox")])
        backend = Mock(sandbox_id="test-sandbox")
        with (
            patch.object(sandbox_agent_server, "OCIResponsesModel", return_value=model),
            patch("sandbox_tools.OCISandboxBackend.create", return_value=backend),
        ):
            # Exhausting ScriptedModel raises after the first tool call.
            with self.assertRaises(AssertionError):
                async for _ in sandbox_agent_server.SandboxAnalysisAgent(
                    make_settings()
                ).run("Run demo."):
                    pass
        backend.close.assert_called_once()
        self.assertTrue(model.closed)

    async def test_openai_provider_uses_openai_model(self) -> None:
        """Build OpenAIModel for MODEL_PROVIDER=openai and close it with close()."""
        model = OpenAIClosableModel(
            [tool_call("create_sandbox"), text("Sandbox ready.")]
        )
        backend = Mock(sandbox_id="test-sandbox")
        with (
            patch.object(
                sandbox_agent_server, "OpenAIModel", return_value=model
            ) as openai_factory,
            patch.object(sandbox_agent_server, "OCIResponsesModel") as oci_factory,
            patch(
                "sandbox_tools.OCISandboxBackend.create", return_value=backend
            ) as create,
        ):
            async for _ in sandbox_agent_server.SandboxAnalysisAgent(
                make_settings(
                    PROJECT_ID="project", MODEL_PROVIDER="openai", MODEL_ID="gpt-test"
                )
            ).run("Run demo."):
                pass
        openai_factory.assert_called_once_with(
            model="gpt-test", api="responses", store=False
        )
        oci_factory.assert_not_called()
        # The sandbox stays on OCI whichever provider serves the model.
        self.assertEqual(create.call_args.args[0], "project")
        self.assertEqual(create.call_args.kwargs["region"], TEST_REGION)
        backend.close.assert_called_once()
        self.assertTrue(model.closed)

    async def test_principal_auth_reaches_model_and_sandbox(self) -> None:
        """Pass a principal to both OCI clients, with no profile for the model."""
        model = ClosableModel([tool_call("create_sandbox"), text("Sandbox ready.")])
        backend = Mock(sandbox_id="test-sandbox")
        with (
            patch.object(
                sandbox_agent_server, "OCIResponsesModel", return_value=model
            ) as factory,
            patch(
                "sandbox_tools.OCISandboxBackend.create", return_value=backend
            ) as create,
        ):
            async for _ in sandbox_agent_server.SandboxAnalysisAgent(
                make_settings(
                    OCI_AUTH_TYPE="oke_workload_identity",
                    COMPARTMENT_ID=TEST_COMPARTMENT,
                )
            ).run("Run demo."):
                pass
        factory.assert_called_once_with(
            model="test-model",
            region=TEST_REGION,
            project_ocid="test-project",
            store=False,
            auth_type="oke_workload_identity",
            compartment_id=TEST_COMPARTMENT,
        )
        self.assertEqual(create.call_args.kwargs["auth_type"], "oke_workload_identity")
        backend.close.assert_called_once()
        self.assertTrue(model.closed)

    async def test_round_duration_and_preserve_streams(self) -> None:
        """Round a known fractional duration and leave event streams untouched."""

        async def handler(_request: Request) -> StreamingResponse:
            """Return a JSON response with a known duration for the middleware test.

            Args:
                _request: Incoming test request.

            Returns:
                A JSON body split into response chunks.
            """
            return StreamingResponse(
                iter([b'{"duration_ms": 123.6, "message": "60"}']),
                media_type="application/json",
                headers={"X-Test": "preserved"},
            )

        request = Request(
            {"type": "http", "path": "/invoke", "method": "POST", "headers": []}
        )
        response = await sandbox_agent_server.round_invocation_duration(
            request, handler
        )
        self.assertEqual(json.loads(response.body)["duration_ms"], 124)
        self.assertEqual(response.headers["X-Test"], "preserved")
        self.assertEqual(int(response.headers["content-length"]), len(response.body))

        stream = StreamingResponse(iter([b'data: {"duration_ms": 123.6}\n\n']))

        async def stream_handler(_request: Request) -> StreamingResponse:
            """Return a prebuilt stream to verify the middleware does not consume it.

            Args:
                _request: Incoming test request.

            Returns:
                The original streaming response.
            """
            return stream

        request = Request(
            {"type": "http", "path": "/stream", "method": "POST", "headers": []}
        )
        response = await sandbox_agent_server.round_invocation_duration(
            request, stream_handler
        )
        self.assertIs(response, stream)


if __name__ == "__main__":
    unittest.main()
