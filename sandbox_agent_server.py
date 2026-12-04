"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Serve a Locus agent that analyzes an expense report with OCI sandbox tools.
"""

# Start with python sandbox_agent_server.py.
# Send {"prompt": "Summarize the expenses..."} to POST http://127.0.0.1:8000/invoke.
# Settings come from environment variables; locally, .env provides them.

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from locus.agent.agent import Agent
from locus.core.events import LocusEvent, TerminateEvent
from locus.models.native.openai import OpenAIModel
from locus.models.providers.oci import OCIResponsesModel
from locus.server import AgentServer
from starlette.middleware.base import RequestResponseEndpoint

import demo_config
from sandbox_tools import SandboxSession

ROOT = Path(__file__).parent
INPUT_FILE = ROOT / "data" / "expenses.csv"
# Files the agent downloads from the sandbox land here, on your machine.
OUTPUT_DIR = ROOT / "output"

SYSTEM_PROMPT = """You analyze data files with an OCI sandbox and the provided tools.
For every request:
1. Create a sandbox. The application uploads /workspace/expenses.csv for you.
2. Learn the file's structure with shell commands such as
   `head -n 5 /workspace/expenses.csv` and `wc -l /workspace/expenses.csv`.
   Do not read the whole file into the conversation and do not modify it.
3. Upload a Python script to /workspace that answers the request using only
   the standard library (for example the csv module), prints its results,
   and writes any requested output file under /workspace.
4. Run the script with python3. If it fails, read the error, fix the
   script, and run it again.
5. Download every output file the request asks for, then close the sandbox.
Report only results printed by the script; never compute them yourself.
If an operation fails, explain the failure and do not claim success.
All sandbox paths must be under /workspace.
"""


def load_configuration() -> dict[str, str]:
    """Load and validate the server settings without displaying their values.

    On top of the shared checks, the server needs a numeric PORT and, when it
    listens beyond localhost (HOST=0.0.0.0 in a container), a bearer token in
    LOCUS_SERVER_API_KEY so that nobody else can use the agent.

    Returns:
        The validated settings; API keys stay in the environment.

    Raises:
        SystemExit: If a setting is missing or invalid, or the server would be
            reachable from the network without LOCUS_SERVER_API_KEY.
    """
    settings = demo_config.load_configuration(require_model=True)
    if not settings["PORT"].isdigit() or not 0 < int(settings["PORT"]) < 65536:
        raise SystemExit("✗ PORT must be a TCP port number, such as 8000.")
    if settings["HOST"] not in demo_config.LOOPBACK_HOSTS and not demo_config.is_set(
        "LOCUS_SERVER_API_KEY"
    ):
        raise SystemExit(
            f"✗ HOST={settings['HOST']} exposes the agent to the network: "
            "set LOCUS_SERVER_API_KEY so that clients must send a bearer token."
        )
    print("\033[32m✓\033[0m Configuration check passed.", flush=True)
    return settings


def create_model(settings: dict[str, str]) -> OCIResponsesModel | OpenAIModel:
    """Create the model client for the configured provider.

    Both providers use a Responses API and keep no server-side state, so the
    agent, its tools, and the sandbox behave the same with either one.

    Args:
        settings: Validated settings: MODEL_PROVIDER and MODEL_ID, plus REGION,
            PROJECT_ID and the OCI authentication settings for the OCI provider.

    Returns:
        A Locus model client.

    Raises:
        ValueError: If the provider is not "oci" or "openai".
    """
    provider = settings["MODEL_PROVIDER"]
    if provider == "oci":
        if settings["OCI_AUTH_TYPE"] == "api_key":
            # Sign requests with a profile in ~/.oci/config.
            auth: dict[str, str] = {"profile": settings["OCI_PROFILE"]}
        else:
            # Use the workload's principal; it has no tenancy to derive a
            # compartment from, so the compartment is explicit.
            auth = {
                "auth_type": settings["OCI_AUTH_TYPE"],
                "compartment_id": settings["COMPARTMENT_ID"],
            }
        return OCIResponsesModel(
            model=settings["MODEL_ID"],
            region=settings["REGION"],
            project_ocid=settings["PROJECT_ID"],
            store=False,
            **auth,
        )
    if provider == "openai":
        # Authenticates with OPENAI_API_KEY from the environment.
        return OpenAIModel(model=settings["MODEL_ID"], api="responses", store=False)
    raise ValueError(f"Unknown model provider: {provider!r}")


async def close_model(model: OCIResponsesModel | OpenAIModel) -> None:
    """Release the model's HTTP client.

    Args:
        model: A client returned by create_model.
    """
    # The OCI model closes with aclose(), the OpenAI model with close().
    close = getattr(model, "aclose", None) or model.close
    await close()


class SandboxAnalysisAgent:  # pylint: disable=too-few-public-methods
    """Create an independent Locus Agent and sandbox lifecycle per HTTP run."""

    def __init__(self, settings: dict[str, str]) -> None:
        """Store the configuration shared by independent HTTP requests.

        Args:
            settings: Validated settings from load_configuration.
        """
        self.settings = settings

    async def run(
        self,
        prompt: str,
        *,
        thread_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AsyncIterator[LocusEvent]:
        """Run a fresh agent and release its resources before reporting completion.

        Args:
            prompt: The user's analysis request.
            thread_id: Optional request identifier forwarded to Locus.
            metadata: Optional request metadata forwarded to Locus.

        Yields:
            Locus progress events and the final event after resource cleanup.
        """
        session = SandboxSession(
            self.settings["PROJECT_ID"],
            region=self.settings["REGION"],
            auth_type=self.settings["OCI_AUTH_TYPE"],
            profile=self.settings["OCI_PROFILE"],
            input_file=INPUT_FILE,
            output_dir=OUTPUT_DIR,
        )
        model = create_model(self.settings)
        final_event: TerminateEvent | None = None
        try:
            agent = Agent(
                model=model,
                tools=session.tools(),
                system_prompt=SYSTEM_PROMPT,
                max_iterations=16,
                tool_execution="sequential",
            )
            async for event in agent.run(
                prompt, thread_id=thread_id, metadata=metadata
            ):
                if isinstance(event, TerminateEvent):
                    # Publish the final response only after resource cleanup.
                    final_event = event
                else:
                    yield event
        finally:
            try:
                # Cleanup also runs when the model fails or omits the close tool.
                await asyncio.to_thread(session.close_sandbox)
            finally:
                await close_model(model)
        if final_event is not None:
            yield final_event


def create_server(settings: dict[str, str]) -> AgentServer:
    """Build the HTTP server and format invocation durations as whole milliseconds.

    Args:
        settings: Validated settings from load_configuration.

    Returns:
        A Locus server with isolated sandbox sessions per invocation.
    """
    server = AgentServer(
        agent=SandboxAnalysisAgent(settings),
        title="Locus Sandbox Analysis Agent",
        description="Analyze an expense report with an LLM and OCI sandbox tools.",
        # AgentServer reads LOCUS_SERVER_API_KEY itself. Without it, requests
        # are accepted only while the server listens on localhost.
        allow_unauthenticated=settings["HOST"] in demo_config.LOOPBACK_HOSTS,
    )
    server.app.middleware("http")(round_invocation_duration)
    return server


async def round_invocation_duration(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    """Round Locus's /invoke duration without changing streamed responses.

    Args:
        request: Incoming HTTP request.
        call_next: Handler for the remaining middleware and route.

    Returns:
        The original response, with duration_ms rounded for successful /invoke JSON.
    """
    response = await call_next(request)
    if request.url.path != "/invoke" or response.status_code != 200:
        return response

    body = b"".join([chunk async for chunk in response.body_iterator])
    payload = json.loads(body)
    payload["duration_ms"] = round(payload["duration_ms"])
    headers = dict(response.headers)
    headers.pop("content-length", None)  # JSON serialization changes the body size.
    return JSONResponse(
        content=payload,
        status_code=response.status_code,
        headers=headers,
        background=response.background,
    )


def main() -> None:
    """Validate configuration and start the local HTTP demo server.

    Raises:
        SystemExit: If a required setting is missing or invalid.
    """
    print(
        "\n╭──────────────────────────────────────────────────────╮\n"
        "│           LOCUS · SANDBOX ANALYSIS AGENT             │\n"
        "│         OCI Sandboxes · OCI or OpenAI model          │\n"
        "╰──────────────────────────────────────────────────────╯\n",
        flush=True,
    )
    settings = load_configuration()
    server = create_server(settings)
    host, port = settings["HOST"], int(settings["PORT"])
    print(
        f"▶ Model provider: {settings['MODEL_PROVIDER']} · "
        f"sandbox region: {settings['REGION']} · "
        f"OCI authentication: {settings['OCI_AUTH_TYPE']}\n"
        f"▶ Starting HTTP server at http://{host}:{port}",
        flush=True,
    )
    server.run(host=host, port=port)


if __name__ == "__main__":
    main()
