"""Serve a Locus sandbox analysis agent over HTTP using OCI Responses.

Run: python example02.py
Invoke: POST http://127.0.0.1:8000/invoke with {"prompt": "Run the demo."}
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from locus import Agent
from locus.core.events import LocusEvent, TerminateEvent
from locus.harness import OCISandboxBackend
from locus.models.providers.oci import OCIResponsesModel
from locus.server import AgentServer
from locus.tools import tool


REGION = "eu-frankfurt-1"  # FRA for both the model and the sandbox.
SYSTEM_PROMPT = """You analyze files using an OCI sandbox and the provided tools.
Reproduce the file analysis from example01.py for every request:
1. Create a sandbox.
2. Upload /workspace/numbers.txt with exactly these lines: 10, 20, 30
   (one integer per line, with a final newline).
3. Read the file back and inspect it with `ls -l /workspace/numbers.txt`.
4. Upload /workspace/calculate.py, a Python script that reads numbers.txt
   using pathlib, converts each line to an integer, and prints their sum
   as 'Sum calculated inside the sandbox: <sum>'.
5. Execute `python3 /workspace/calculate.py` in the sandbox.
6. Close the sandbox after collecting the evidence.
Report the input numbers and the sum observed in the command output.
Never invent a result or calculate it instead of running the sandbox script.
If an operation fails, explain the failure and do not claim success.
Use the tools in dependency order. All file paths must be under /workspace.
"""


def load_configuration() -> dict[str, str]:
    """Load and validate settings without displaying their values."""
    load_dotenv(Path(__file__).with_name(".env"))
    settings = {name: os.getenv(name, "").strip() for name in ("PROJECT_ID", "MODEL_ID")}
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise SystemExit(f"✗ Missing configuration in .env: {', '.join(missing)}")
    for name in settings:
        print(f"\033[32m✓\033[0m {name} is available.", flush=True)
    return settings


class SandboxAnalysisAgent:
    """Create an independent Locus Agent and sandbox lifecycle per HTTP run."""

    def __init__(self, project_id: str, model_id: str) -> None:
        self.project_id = project_id
        self.model_id = model_id

    async def run(
        self,
        prompt: str,
        *,
        thread_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AsyncIterator[LocusEvent]:
        backend: OCISandboxBackend | None = None
        closed = False

        def sandbox() -> OCISandboxBackend:
            if backend is None or closed:
                raise RuntimeError("Create a sandbox before using it; a closed sandbox cannot be reused.")
            return backend

        def workspace_path(path: str) -> str:
            candidate = Path(path)
            if not candidate.is_absolute() or ".." in candidate.parts or not candidate.is_relative_to("/workspace"):
                raise ValueError("Use an absolute file path under /workspace without '..'.")
            return str(candidate)

        @tool
        def create_sandbox() -> str:
            """Create the isolated Python 3.11 sandbox. Call this first, once per run."""
            nonlocal backend
            if closed:
                raise RuntimeError("This run's sandbox has already been closed.")
            if backend is None:
                print(f"▶ Creating sandbox in {REGION}…", flush=True)
                backend = OCISandboxBackend.create(
                    self.project_id,
                    region=REGION,
                    profile="DEFAULT",
                    runtime="python-3.11",
                    shape="SMALL",
                    expiration="PT1H",
                )
            return f"Sandbox ready: {backend.sandbox_id}"

        @tool
        def upload_file(path: str, content: str) -> str:
            """Upload UTF-8 text to an absolute file path under /workspace in the sandbox."""
            path = workspace_path(path)
            current = sandbox()
            print(f"▶ Uploading {path}…", flush=True)
            current.write_bytes(path, content.encode("utf-8"))
            return f"Uploaded {path}"

        @tool
        def read_file(path: str) -> str:
            """Read a UTF-8 file from an absolute path under /workspace in the sandbox."""
            path = workspace_path(path)
            current = sandbox()
            print(f"▶ Reading {path}…", flush=True)
            return current.read_bytes(path).decode("utf-8", errors="replace")

        @tool
        def run_command(command: str) -> str:
            """Run a shell command inside the sandbox with a 30-second timeout."""
            current = sandbox()
            print(f"▶ Running sandbox command: {command}", flush=True)
            result = current.exec(command, timeout=30)
            output = result.output.decode("utf-8", errors="replace")
            if result.timed_out:
                raise TimeoutError(f"Sandbox command timed out. Output: {output}")
            if result.exit_code != 0:
                raise RuntimeError(f"Sandbox command exited with code {result.exit_code}. Output: {output}")
            return output

        @tool
        def close_sandbox() -> str:
            """Stop and delete this run's sandbox after collecting all analysis results."""
            nonlocal closed
            if backend is None or closed:
                return "No active sandbox to close."
            print("▶ Stopping and deleting the sandbox…", flush=True)
            backend.close()
            closed = True
            print("✓ Sandbox deleted.", flush=True)
            return "Sandbox deleted."

        model = OCIResponsesModel(
            model=self.model_id,
            region=REGION,
            profile="DEFAULT",
            project_ocid=self.project_id,
            store=False,
        )
        final_event = None
        try:
            agent = Agent(
                model=model,
                tools=[create_sandbox, upload_file, read_file, run_command, close_sandbox],
                system_prompt=SYSTEM_PROMPT,
                max_iterations=16,
                tool_execution="sequential",
            )
            async for event in agent.run(prompt, thread_id=thread_id, metadata=metadata):
                if isinstance(event, TerminateEvent):
                    # Publish the final response only after resource cleanup.
                    final_event = event
                else:
                    yield event
        finally:
            try:
                # Cleanup also runs when the model fails or omits the close tool.
                close_sandbox()
            finally:
                await model.aclose()
        if final_event is not None:
            yield final_event


def main() -> None:
    print(
        "\n╭──────────────────────────────────────────────────────╮\n"
        "│           LOCUS · SANDBOX ANALYSIS AGENT             │\n"
        "│            OCI Responses · HTTP Server               │\n"
        "╰──────────────────────────────────────────────────────╯\n",
        flush=True,
    )
    settings = load_configuration()
    server = AgentServer(
        agent=SandboxAnalysisAgent(settings["PROJECT_ID"], settings["MODEL_ID"]),
        title="Locus Sandbox Analysis Agent",
        description="Analyze the example01 files using OCI Responses and sandbox tools.",
        allow_unauthenticated=True,  # Local demo; optionally set LOCUS_SERVER_API_KEY.
    )
    print(f"▶ Starting HTTP server at http://127.0.0.1:8000 (region: {REGION})", flush=True)
    server.run(host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
