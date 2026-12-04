"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Test the sandbox lifecycle and HTTP output with simulated OCI I/O.
"""

# Run with python -m unittest -v test_demos.

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi import Request
from fastapi.responses import StreamingResponse
from locus.testing import ScriptedModel, text, tool_call

import sandbox_basics
import sandbox_agent_server
from sandbox_tools import SandboxSession


class ClosableModel(ScriptedModel):
    """Record model-client cleanup without making provider requests."""

    closed = False

    async def aclose(self) -> None:
        """Record that the model client was closed."""
        self.closed = True


class SandboxTests(unittest.TestCase):
    """Verify error handling and lifecycle rules around the OCI backend."""

    def test_requires_an_active_sandbox_and_workspace_paths(self) -> None:
        """Reject operations without a sandbox and paths outside the workspace."""
        session = SandboxSession("test-project")
        with self.assertRaises(RuntimeError):
            session.read_file("/workspace/numbers.txt")
        for path in ("numbers.txt", "/etc/passwd", "/workspace/../numbers.txt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                session.upload_file(path, "10\n")

    def test_command_failures_and_idempotent_cleanup(self) -> None:
        """Report timeout and exit errors and delete an active sandbox only once."""
        backend = Mock(sandbox_id="test-sandbox")
        session = SandboxSession("test-project")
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
            patch.object(sandbox_agent_server, "load_dotenv"),
            patch.dict(os.environ, {"PROJECT_ID": " ", "MODEL_ID": ""}, clear=True),
            self.assertRaisesRegex(SystemExit, "PROJECT_ID, MODEL_ID"),
        ):
            sandbox_agent_server.load_configuration()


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
                    ),
                    patch.dict(os.environ, {"LOCUS_SERVER_API_KEY": ""}),
                ):
                    server = sandbox_agent_server.create_server(
                        {"PROJECT_ID": "test-project", "MODEL_ID": "test-model"}
                    )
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
                        region="eu-frankfurt-1",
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
                async for event in sandbox_agent_server.SandboxAnalysisAgent(
                    "project", "model"
                ).run("Run demo."):
                    pass
        backend.close.assert_called_once()
        self.assertTrue(model.closed)

    async def test_round_duration_and_preserve_streams(self) -> None:
        """Round a known fractional duration and leave event streams untouched."""

        async def handler(request: Request) -> StreamingResponse:
            """Return a JSON response with a known duration for the middleware test.

            Args:
                request: Incoming test request.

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

        async def stream_handler(request: Request) -> StreamingResponse:
            """Return a prebuilt stream to verify the middleware does not consume it.

            Args:
                request: Incoming test request.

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
