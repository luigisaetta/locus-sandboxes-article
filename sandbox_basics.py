"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Demonstrate OCI sandbox operations in the region configured in .env.
"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import dotenv_values, load_dotenv
from locus.harness import OCISandboxBackend

ENV_FILE = Path(__file__).with_name(".env")

# The script executed inside the sandbox.
# No LLM in this demo: the script is written by hand, not generated.
CALCULATION_SCRIPT = """\
from pathlib import Path

text = Path("/workspace/numbers.txt").read_text(encoding="utf-8")
numbers = [int(line) for line in text.splitlines()]
print(f"Sum calculated inside the sandbox: {sum(numbers)}")
"""


def run_command(backend: OCISandboxBackend, command: str) -> None:
    """Run a sandbox command and print its output.

    Args:
        backend: Active OCI sandbox backend.
        command: Shell command to execute inside the sandbox.

    Raises:
        TimeoutError: If the command exceeds the 30-second timeout.
        RuntimeError: If the command exits with a nonzero status.
    """
    print(f"\n▶ Running command: {command}", flush=True)
    result = backend.exec(command, timeout=30)

    # Output contains combined stdout and stderr as bytes.
    text = result.output.decode("utf-8", errors="replace")
    print(text, end="")

    if result.timed_out:
        raise TimeoutError(f"Command timed out: {command}")
    if result.exit_code != 0:
        raise RuntimeError(
            f"Command failed with exit code {result.exit_code}: {command}"
        )


def main() -> None:
    """Validate configuration and run the sandbox demonstration.

    Raises:
        SystemExit: If PROJECT_ID or REGION is missing or blank.
        TimeoutError: If a demonstration command times out.
        RuntimeError: If a demonstration command exits with a nonzero status.
    """
    print(
        "\n"
        "╭──────────────────────────────────────────────────────╮\n"
        "│              LOCUS · OCI SANDBOX DEMO                │\n"
        "│       Files, commands, and Python in the cloud       │\n"
        "╰──────────────────────────────────────────────────────╯\n",
        flush=True,
    )

    # Check required configuration before creating any cloud resources.
    print("▶ Checking required configuration…", flush=True)
    load_dotenv(ENV_FILE)
    project_id = os.getenv("PROJECT_ID", "").strip()
    region = (dotenv_values(ENV_FILE).get("REGION") or "").strip()
    if not project_id:
        raise SystemExit(
            "✗ Missing PROJECT_ID. Set PROJECT_ID in the .env file next to this script."
        )
    if not region:
        raise SystemExit(
            "✗ Missing REGION. Set REGION in the .env file next to this script."
        )
    print(
        "\033[32m✓\033[0m PROJECT_ID and REGION are available. Configuration check passed.\n",
        flush=True,
    )

    # 1. Create a sandbox on OCI and wait until it is RUNNING.
    print(
        f"▶ Creating sandbox in {region} and waiting for RUNNING status…",
        flush=True,
    )
    backend = OCISandboxBackend.create(
        project_id,
        region=region,
        profile="DEFAULT",
        runtime="python-3.11",
        shape="SMALL",
        expiration="PT1H",
    )

    try:
        print("Sandbox created:", backend.sandbox_id)

        # 2. Create a local file, upload it, and read it from the sandbox.
        with TemporaryDirectory() as directory:
            local_file = Path(directory) / "numbers.txt"
            local_file.write_text("10\n20\n30\n", encoding="utf-8")

            print("\n▶ Uploading /workspace/numbers.txt…", flush=True)
            backend.write_bytes(
                "/workspace/numbers.txt",
                local_file.read_bytes(),
            )

        print("\n▶ Reading /workspace/numbers.txt from the sandbox…", flush=True)
        content = backend.read_bytes("/workspace/numbers.txt")
        print("File read from the sandbox:")
        print(content.decode("utf-8"))

        # 3. Run an operating system command inside the sandbox.
        run_command(backend, "ls -l /workspace/numbers.txt")

        # 4. Upload a Python script and run it inside the same sandbox.
        print("\n▶ Uploading script /workspace/calculate.py…", flush=True)
        backend.write_bytes(
            "/workspace/calculate.py",
            CALCULATION_SCRIPT.encode("utf-8"),
        )
        run_command(backend, "python3 /workspace/calculate.py")

    finally:
        # Stop and delete the sandbox created by this backend.
        print("\n▶ Stopping and deleting the sandbox…", flush=True)
        backend.close()
        print("✓ Sandbox deleted.", flush=True)


if __name__ == "__main__":
    main()
