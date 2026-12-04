"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Serve a Locus agent that uses OCI Sandboxes and an OCI or OpenAI model.
"""

# Start with python sandbox_agent_server.py.
# Send {"prompt": "Run the demo."} to POST http://127.0.0.1:8000/invoke.

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, load_dotenv
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from locus import Agent
from locus.core.events import LocusEvent, TerminateEvent
from locus.models.native.openai import OpenAIModel
from locus.models.providers.oci import OCIResponsesModel
from locus.server import AgentServer
from starlette.middleware.base import RequestResponseEndpoint

from sandbox_tools import SandboxSession

ENV_FILE = Path(__file__).with_name(".env")
INPUT_FILE = Path(__file__).with_name("data") / "numbers.txt"
# "oci": the model runs on OCI Generative AI (OCI Responses API).
# "openai": the model runs on OpenAI (OpenAI Responses API).
# The sandbox always runs on OCI, whichever provider serves the model.
PROVIDERS = ("oci", "openai")

SYSTEM_PROMPT = """You analyze files using an OCI sandbox and the provided tools.
For every request:
1. Create a sandbox. The application prepares /workspace/numbers.txt for you.
2. Read that file and inspect it with `ls -l /workspace/numbers.txt`.
   Its contents are unknown until you read it. Do not overwrite the input file.
3. Upload /workspace/calculate.py, a Python script that reads numbers.txt
   using pathlib, converts each line to an integer, and prints their sum
   as 'Sum calculated inside the sandbox: <sum>'.
4. Execute `python3 /workspace/calculate.py` in the sandbox.
5. Close the sandbox after collecting the evidence.
Report the input numbers and the sum observed in the command output.
Never invent a result or calculate it instead of running the sandbox script.
If an operation fails, explain the failure and do not claim success.
Use the tools in dependency order. All file paths must be under /workspace.
"""


def load_configuration() -> dict[str, str]:
    """Load required settings without displaying their values.

    MODEL_PROVIDER defaults to "oci". With "openai", OPENAI_API_KEY is also
    required; the OpenAI client reads it from the environment.

    Returns:
        The nonempty PROJECT_ID, MODEL_ID, REGION, and MODEL_PROVIDER settings.

    Raises:
        SystemExit: If a required setting is missing or blank, or
            MODEL_PROVIDER is neither "oci" nor "openai".
    """
    load_dotenv(ENV_FILE)
    settings = {
        name: os.getenv(name, "").strip() for name in ("PROJECT_ID", "MODEL_ID")
    }
    settings["REGION"] = (dotenv_values(ENV_FILE).get("REGION") or "").strip()
    settings["MODEL_PROVIDER"] = os.getenv("MODEL_PROVIDER", "oci").strip().lower()
    if settings["MODEL_PROVIDER"] not in PROVIDERS:
        raise SystemExit("✗ MODEL_PROVIDER in .env must be 'oci' or 'openai'.")
    required = list(settings)
    missing = [name for name, value in settings.items() if not value]
    if settings["MODEL_PROVIDER"] == "openai":
        # Checked here but not stored: the OpenAI client reads it itself.
        required.append("OPENAI_API_KEY")
        if not os.getenv("OPENAI_API_KEY", "").strip():
            missing.append("OPENAI_API_KEY")
    if missing:
        raise SystemExit(f"✗ Missing configuration in .env: {', '.join(missing)}")
    for name in required:
        print(f"\033[32m✓\033[0m {name} is available.", flush=True)
    return settings


def create_model(
    provider: str, model_id: str, *, project_id: str, region: str
) -> OCIResponsesModel | OpenAIModel:
    """Create the model client for the configured provider.

    Both providers use a Responses API and keep no server-side state, so the
    agent, its tools, and the sandbox behave the same with either one.

    Args:
        provider: "oci" to call OCI Generative AI, "openai" to call OpenAI.
        model_id: Model name as the chosen provider expects it.
        project_id: OCI Generative AI project OCID, used by the OCI provider.
        region: OCI region, used by the OCI provider.

    Returns:
        A Locus model client.

    Raises:
        ValueError: If the provider is not "oci" or "openai".
    """
    if provider == "oci":
        # Authenticates with the DEFAULT profile in ~/.oci/config.
        return OCIResponsesModel(
            model=model_id,
            region=region,
            profile="DEFAULT",
            project_ocid=project_id,
            store=False,
        )
    if provider == "openai":
        # Authenticates with OPENAI_API_KEY from the environment or .env.
        return OpenAIModel(model=model_id, api="responses", store=False)
    raise ValueError(f"Unknown model provider: {provider!r}")


async def close_model(model: OCIResponsesModel | OpenAIModel) -> None:
    """Release the model's HTTP client.

    Args:
        model: A client returned by create_model.
    """
    # The OCI model closes with aclose(), the OpenAI model with close().
    close = getattr(model, "aclose", None) or model.close
    await close()


class SandboxAnalysisAgent:
    """Create an independent Locus Agent and sandbox lifecycle per HTTP run."""

    def __init__(
        self, project_id: str, model_id: str, *, region: str, provider: str = "oci"
    ) -> None:
        """Store the configuration shared by independent HTTP requests.

        Args:
            project_id: OCI project OCID that owns the sandbox (and the OCI model).
            model_id: Model name for the chosen provider.
            region: OCI region of the sandbox (and the OCI model).
            provider: "oci" or "openai"; selects who serves the model.
        """
        self.project_id = project_id
        self.model_id = model_id
        self.region = region
        self.provider = provider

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
            self.project_id, region=self.region, input_file=INPUT_FILE
        )
        model = create_model(
            self.provider,
            self.model_id,
            project_id=self.project_id,
            region=self.region,
        )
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
        settings: Validated PROJECT_ID, MODEL_ID, REGION, and MODEL_PROVIDER values.

    Returns:
        A Locus server with isolated sandbox sessions per invocation.
    """
    server = AgentServer(
        agent=SandboxAnalysisAgent(
            settings["PROJECT_ID"],
            settings["MODEL_ID"],
            region=settings["REGION"],
            provider=settings.get("MODEL_PROVIDER", "oci"),
        ),
        title="Locus Sandbox Analysis Agent",
        description="Analyze a local input file with an LLM and OCI sandbox tools.",
        allow_unauthenticated=True,  # Local demo; optionally set LOCUS_SERVER_API_KEY.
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
    print(
        f"▶ Model provider: {settings['MODEL_PROVIDER']} · "
        f"sandbox region: {settings['REGION']}\n"
        "▶ Starting HTTP server at http://127.0.0.1:8000",
        flush=True,
    )
    server.run(host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
