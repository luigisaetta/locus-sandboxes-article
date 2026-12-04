"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Summarize an expense report inside an OCI sandbox with direct Locus calls, no LLM.
"""

from pathlib import Path

from locus.harness import OCISandboxBackend

from demo_config import load_configuration

ROOT = Path(__file__).parent
INPUT_FILE = ROOT / "data" / "expenses.csv"
# Files downloaded from the sandbox land here, on your machine.
OUTPUT_DIR = ROOT / "output"

# The script executed inside the sandbox.
# No LLM in this demo: the script is written by hand, not generated.
SUMMARY_SCRIPT = """\
import csv
from collections import defaultdict

totals = defaultdict(float)
largest = None
with open("/workspace/expenses.csv", newline="", encoding="utf-8") as file:
    for row in csv.DictReader(file):
        amount = float(row["amount"])
        totals[row["category"]] += amount
        if largest is None or amount > float(largest["amount"]):
            largest = row

# Write the summary to a file, highest total first, and print it too.
with open("/workspace/summary.csv", "w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file)
    writer.writerow(["category", "total"])
    for category, total in sorted(totals.items(), key=lambda item: -item[1]):
        writer.writerow([category, f"{total:.2f}"])
        print(f"{category:<10} {total:>10.2f}")

print(f"{'TOTAL':<10} {sum(totals.values()):>10.2f}")
print(
    f"Largest expense: {largest['amount']} on {largest['date']} "
    f"({largest['category']}: {largest['description']})"
)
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
        SystemExit: If REGION or PROJECT_ID is missing, or OCI_AUTH_TYPE is invalid.
        TimeoutError: If a demonstration command times out.
        RuntimeError: If a demonstration command exits with a nonzero status.
    """
    print(
        "\n"
        "╭──────────────────────────────────────────────────────╮\n"
        "│              LOCUS · OCI SANDBOX DEMO                │\n"
        "│     Upload, run Python, download: no LLM needed      │\n"
        "╰──────────────────────────────────────────────────────╯\n",
        flush=True,
    )

    # Check required configuration before creating any cloud resources.
    print("▶ Checking required configuration…", flush=True)
    settings = load_configuration()
    project_id = settings["PROJECT_ID"]
    region = settings["REGION"]
    print(
        "\033[32m✓\033[0m PROJECT_ID and REGION are available. "
        f"OCI authentication: {settings['OCI_AUTH_TYPE']}.\n",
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
        # "api_key" signs with a ~/.oci/config profile; principals need no file.
        auth_type=settings["OCI_AUTH_TYPE"],
        profile=settings["OCI_PROFILE"],
        runtime="python-3.11",
        shape="SMALL",
        expiration="PT1H",
    )

    try:
        print("Sandbox created:", backend.sandbox_id)

        # 2. Upload the expense report from your machine.
        print(f"\n▶ Uploading {INPUT_FILE.name} to /workspace…", flush=True)
        backend.write_bytes("/workspace/expenses.csv", INPUT_FILE.read_bytes())

        # 3. Run operating system commands to look at it inside the sandbox.
        run_command(backend, "head -n 4 /workspace/expenses.csv")
        run_command(backend, "wc -l /workspace/expenses.csv")

        # 4. Upload a Python script and run it inside the same sandbox.
        print("\n▶ Uploading script /workspace/summarize.py…", flush=True)
        backend.write_bytes(
            "/workspace/summarize.py",
            SUMMARY_SCRIPT.encode("utf-8"),
        )
        run_command(backend, "python3 /workspace/summarize.py")

        # 5. Download the file the script created.
        print("\n▶ Downloading /workspace/summary.csv…", flush=True)
        OUTPUT_DIR.mkdir(exist_ok=True)
        local_file = OUTPUT_DIR / "summary.csv"
        local_file.write_bytes(backend.read_bytes("/workspace/summary.csv"))
        print(f"✓ Saved {OUTPUT_DIR.name}/{local_file.name}", flush=True)

    finally:
        # Stop and delete the sandbox created by this backend.
        print("\n▶ Stopping and deleting the sandbox…", flush=True)
        backend.close()
        print("✓ Sandbox deleted.", flush=True)


if __name__ == "__main__":
    main()
