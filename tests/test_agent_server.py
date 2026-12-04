"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Test the real Locus tool loop and HTTP server with a scripted model and mocked OCI.
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi import Request
from fastapi.responses import StreamingResponse
from locus.testing import text, tool_call

import sandbox_agent_server
import sandbox_basics
from tests.helpers import (
    TEST_COMPARTMENT,
    TEST_REGION,
    ClosableModel,
    OpenAIClosableModel,
    make_settings,
)


def command_result(output: bytes) -> SimpleNamespace:
    """Build a successful command result like OCISandboxBackend.exec returns.

    Args:
        output: The command's combined stdout and stderr.

    Returns:
        A result with exit code 0 and no timeout.
    """
    return SimpleNamespace(output=output, timed_out=False, exit_code=0)


async def run_agent(settings: dict[str, str]) -> None:
    """Run one analysis to completion and discard its events.

    Args:
        settings: Validated settings for the agent.
    """
    async for _ in sandbox_agent_server.SandboxAnalysisAgent(settings).run("Run."):
        pass


@pytest.mark.parametrize("explicit_close", [True, False])
async def test_analysis_and_cleanup_over_http(sandbox, explicit_close) -> None:
    """Return the observed sum and clean up with or without an explicit close."""
    sandbox.backend.read_bytes.return_value = b"10\n20\n30\n"
    sandbox.backend.exec.side_effect = [
        command_result(b"numbers.txt\n"),
        command_result(b"Sum calculated inside the sandbox: 60\n"),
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

    with patch.object(
        sandbox_agent_server, "OCIResponsesModel", return_value=model
    ) as factory:
        server = sandbox_agent_server.create_server(make_settings())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app), base_url="http://test"
        ) as client:
            health = await client.get("/health")
            response = await client.post("/invoke", json={"prompt": "Run demo."})

    assert health.status_code == 200
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"]
    assert "60" in payload["message"]
    assert isinstance(payload["duration_ms"], int)
    assert payload["tool_calls"] == (6 if explicit_close else 5)
    # The demo uploads the input itself; the model writes only the script.
    sandbox.backend.write_bytes.assert_any_call(
        "/workspace/numbers.txt", b"10\n20\n30\n"
    )
    sandbox.backend.write_bytes.assert_any_call(
        "/workspace/calculate.py", sandbox_basics.CALCULATION_SCRIPT.encode("utf-8")
    )
    sandbox.backend.close.assert_called_once()
    assert sandbox.create.call_args.kwargs["region"] == TEST_REGION
    assert model.closed
    # The model learns the numbers only by reading the file in the sandbox.
    initial_prompt = "\n".join(
        message.content or "" for message in model.received_messages[0]
    )
    for value in ("10", "20", "30", "60"):
        assert value not in initial_prompt
    assert "Sum calculated inside the sandbox: 60" in str(model.received_messages)
    factory.assert_called_once_with(
        model="test-model",
        region=TEST_REGION,
        profile="DEFAULT",
        project_ocid="test-project",
        store=False,
    )


async def test_cleanup_after_model_failure(sandbox) -> None:
    """Release the sandbox and model client when the model fails mid-run."""
    model = ClosableModel([tool_call("create_sandbox")])
    with patch.object(sandbox_agent_server, "OCIResponsesModel", return_value=model):
        # Exhausting ScriptedModel raises after the first tool call.
        with pytest.raises(AssertionError):
            await run_agent(make_settings())

    sandbox.backend.close.assert_called_once()
    assert model.closed


async def test_openai_provider_uses_openai_model(sandbox) -> None:
    """Build OpenAIModel for MODEL_PROVIDER=openai and close it with close()."""
    model = OpenAIClosableModel([tool_call("create_sandbox"), text("Sandbox ready.")])
    settings = make_settings(
        PROJECT_ID="project", MODEL_PROVIDER="openai", MODEL_ID="gpt-test"
    )
    with (
        patch.object(
            sandbox_agent_server, "OpenAIModel", return_value=model
        ) as openai_factory,
        patch.object(sandbox_agent_server, "OCIResponsesModel") as oci_factory,
    ):
        await run_agent(settings)

    openai_factory.assert_called_once_with(
        model="gpt-test", api="responses", store=False
    )
    oci_factory.assert_not_called()
    # The sandbox stays on OCI whichever provider serves the model.
    assert sandbox.create.call_args.args[0] == "project"
    assert sandbox.create.call_args.kwargs["region"] == TEST_REGION
    sandbox.backend.close.assert_called_once()
    assert model.closed


async def test_principal_auth_reaches_model_and_sandbox(sandbox) -> None:
    """Pass a principal to both OCI clients, with no profile for the model."""
    model = ClosableModel([tool_call("create_sandbox"), text("Sandbox ready.")])
    settings = make_settings(
        OCI_AUTH_TYPE="oke_workload_identity", COMPARTMENT_ID=TEST_COMPARTMENT
    )
    with patch.object(
        sandbox_agent_server, "OCIResponsesModel", return_value=model
    ) as factory:
        await run_agent(settings)

    factory.assert_called_once_with(
        model="test-model",
        region=TEST_REGION,
        project_ocid="test-project",
        store=False,
        auth_type="oke_workload_identity",
        compartment_id=TEST_COMPARTMENT,
    )
    assert sandbox.create.call_args.kwargs["auth_type"] == "oke_workload_identity"
    sandbox.backend.close.assert_called_once()
    assert model.closed


def make_request(path: str) -> Request:
    """Build a bare POST request for calling the middleware directly.

    Args:
        path: The endpoint path, such as /invoke.

    Returns:
        A FastAPI request with no body or headers.
    """
    return Request({"type": "http", "path": path, "method": "POST", "headers": []})


async def test_rounds_invocation_duration() -> None:
    """Round a fractional duration_ms in /invoke and keep the other headers."""

    async def handler(_request: Request) -> StreamingResponse:
        """Return a JSON response with a known fractional duration.

        Args:
            _request: Incoming test request.

        Returns:
            A JSON body sent as a streaming response, as AgentServer does.
        """
        return StreamingResponse(
            iter([b'{"duration_ms": 123.6, "message": "60"}']),
            media_type="application/json",
            headers={"X-Test": "preserved"},
        )

    response = await sandbox_agent_server.round_invocation_duration(
        make_request("/invoke"), handler
    )

    assert json.loads(response.body)["duration_ms"] == 124
    assert response.headers["X-Test"] == "preserved"
    assert int(response.headers["content-length"]) == len(response.body)


async def test_leaves_event_streams_untouched() -> None:
    """Return /stream responses as they are, without consuming the stream."""
    stream = StreamingResponse(iter([b'data: {"duration_ms": 123.6}\n\n']))

    async def handler(_request: Request) -> StreamingResponse:
        """Return a prebuilt stream.

        Args:
            _request: Incoming test request.

        Returns:
            The original streaming response.
        """
        return stream

    response = await sandbox_agent_server.round_invocation_duration(
        make_request("/stream"), handler
    )

    assert response is stream
