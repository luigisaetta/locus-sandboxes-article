"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Serve a Locus agent using OCI Responses and Sandboxes in the .env region.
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
from locus.models.providers.oci import OCIResponsesModel
from locus.server import AgentServer
from starlette.middleware.base import RequestResponseEndpoint

from sandbox_tools import SandboxSession

ENV_FILE = Path(__file__).with_name(".env")
INPUT_FILE = Path(__file__).with_name("data") / "numbers.txt"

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

    Returns:
        The nonempty PROJECT_ID, MODEL_ID, and REGION settings.

    Raises:
        SystemExit: If a required setting is missing or blank.
    """
    load_dotenv(ENV_FILE)
    settings = {
        name: os.getenv(name, "").strip() for name in ("PROJECT_ID", "MODEL_ID")
    }
    settings["REGION"] = (dotenv_values(ENV_FILE).get("REGION") or "").strip()
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise SystemExit(f"✗ Missing configuration in .env: {', '.join(missing)}")
    for name in settings:
        print(f"\033[32m✓\033[0m {name} is available.", flush=True)
    return settings


class SandboxAnalysisAgent:
    """Create an independent Locus Agent and sandbox lifecycle per HTTP run."""

    def __init__(self, project_id: str, model_id: str, *, region: str) -> None:
        """Store the configuration shared by independent HTTP requests.

        Args:
            project_id: OCI project OCID used for the sandbox and model.
            model_id: Identifier of the OCI Responses model to invoke.
            region: OCI region for both the sandbox and the model.
        """
        self.project_id = project_id
        self.model_id = model_id
        self.region = region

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
        model = OCIResponsesModel(
            model=self.model_id,
            region=self.region,
            profile="DEFAULT",
            project_ocid=self.project_id,
            store=False,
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
                await model.aclose()
        if final_event is not None:
            yield final_event


def create_server(settings: dict[str, str]) -> AgentServer:
    """Build the HTTP server and format invocation durations as whole milliseconds.

    Args:
        settings: Validated PROJECT_ID, MODEL_ID, and REGION values.

    Returns:
        A Locus server with isolated sandbox sessions per invocation.
    """
    server = AgentServer(
        agent=SandboxAnalysisAgent(
            settings["PROJECT_ID"], settings["MODEL_ID"], region=settings["REGION"]
        ),
        title="Locus Sandbox Analysis Agent",
        description="Analyze a local input file with OCI Responses and sandbox tools.",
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
        SystemExit: If PROJECT_ID, MODEL_ID, or REGION is missing or blank.
    """
    print(
        "\n╭──────────────────────────────────────────────────────╮\n"
        "│           LOCUS · SANDBOX ANALYSIS AGENT             │\n"
        "│            OCI Responses · HTTP Server               │\n"
        "╰──────────────────────────────────────────────────────╯\n",
        flush=True,
    )
    settings = load_configuration()
    server = create_server(settings)
    print(
        f"▶ Starting HTTP server at http://127.0.0.1:8000 (region: {settings['REGION']})",
        flush=True,
    )
    server.run(host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
