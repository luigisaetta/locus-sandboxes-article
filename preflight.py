"""Check every prerequisite of the demos, one by one, before using OCI resources.

Run: python preflight.py            (local checks + read-only OCI checks)
     python preflight.py --offline  (local checks only, no network)
     python preflight.py --skip-model  (everything except the model call)

Each check prints a green tick or a red cross. A check whose prerequisite
failed is skipped (yellow dash) instead of producing a misleading error.
The script never creates a sandbox and never prints configuration values.
Exit code: 0 if every executed check passed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import sys
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
INPUT_FILE = ROOT / "data" / "numbers.txt"
REGION = "eu-frankfurt-1"
PROFILE = "DEFAULT"
HOST, PORT = "127.0.0.1", 8000
MIN_PYTHON = (3, 11)
MIN_OCI = (2, 189, 0)
LOCUS_MAJOR = 6
PLACEHOLDER_MARKERS = ("replace_with", "your_", "...")

GREEN, RED, YELLOW, DIM, BOLD, RESET = (
    ("\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m")
    if sys.stdout.isatty() and not os.getenv("NO_COLOR")
    else ("",) * 6
)


class CheckFailed(Exception):
    """A prerequisite is not met; the message explains how to fix it."""


@dataclass
class Check:
    """One numbered prerequisite."""

    title: str
    run: Callable[[], str]
    needs: tuple[str, ...] = ()
    remote: bool = False
    model: bool = False


class Context:
    """Values discovered by earlier checks and reused by later ones."""

    settings: dict[str, str]
    oci_config: dict
    oci: object


ctx = Context()


def version_tuple(text: str) -> tuple[int, ...]:
    """Turn '2.193.0' (or '6.8.3rc1') into (2, 193, 0)."""
    parts = []
    for piece in text.split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts)


def looks_like_placeholder(value: str) -> bool:
    """Detect values copied unchanged from .env.example."""
    return any(marker in value for marker in PLACEHOLDER_MARKERS)


# --------------------------------------------------------------------------
# Local checks
# --------------------------------------------------------------------------


def check_python() -> str:
    """Require Python 3.11 or newer."""
    found = sys.version_info[:3]
    if found < MIN_PYTHON:
        raise CheckFailed(
            f"Python {'.'.join(map(str, found))} found; 3.11 or newer is required."
        )
    return f"Python {'.'.join(map(str, found))}"


def check_locus() -> str:
    """Require locus-sdk 6.x, the version the demos are written for."""
    try:
        version = metadata.version("locus-sdk")
    except metadata.PackageNotFoundError as exc:
        raise CheckFailed(
            "locus-sdk is not installed: python -m pip install -r requirements.txt"
        ) from exc
    if version_tuple(version)[0] != LOCUS_MAJOR:
        raise CheckFailed(f"locus-sdk {version} found; 6.x is required.")
    return f"locus-sdk {version}"


def check_oci_sdk() -> str:
    """Require an OCI SDK recent enough to include GenAI Sandboxes."""
    try:
        version = metadata.version("oci")
    except metadata.PackageNotFoundError as exc:
        raise CheckFailed(
            "The OCI SDK is missing; install the Locus extras from requirements.txt."
        ) from exc
    if version_tuple(version) < MIN_OCI:
        raise CheckFailed(
            f"oci {version} found; 2.189.0 or newer is needed for OCI Sandboxes."
        )
    import oci  # noqa: PLC0415

    ctx.oci = oci
    return f"oci {version} (with generative_ai_sandbox)"


def check_imports() -> str:
    """Import every module the demos use, without touching OCI."""
    modules = (
        "dotenv",
        "locus.harness",
        "locus.models.providers.oci",
        "locus.server",
        "oci.generative_ai_sandbox",
    )
    for name in modules:
        try:
            __import__(name)
        except ImportError as exc:
            raise CheckFailed(
                f"Cannot import {name} ({exc}). "
                "Reinstall: python -m pip install -r requirements.txt"
            ) from exc
    return "Locus harness, OCI model provider, AgentServer, python-dotenv"


def check_env_file() -> str:
    """Load .env; real environment variables take precedence."""
    if not ENV_FILE.is_file():
        raise CheckFailed("No .env file. Create it with: cp .env.example .env")
    from dotenv import load_dotenv  # noqa: PLC0415

    load_dotenv(ENV_FILE)
    ctx.settings = {
        name: os.getenv(name, "").strip()
        for name in ("PROJECT_ID", "MODEL_ID", "LOCUS_SERVER_API_KEY")
    }
    return ".env found and loaded"


def check_project_id() -> str:
    """Validate the shape of PROJECT_ID without printing it."""
    value = ctx.settings["PROJECT_ID"]
    if not value:
        raise CheckFailed("PROJECT_ID is empty. Set it in .env.")
    if looks_like_placeholder(value):
        raise CheckFailed("PROJECT_ID still holds the .env.example placeholder.")
    if not value.startswith("ocid1.generativeaiproject."):
        raise CheckFailed(
            "PROJECT_ID must be a Generative AI project OCID "
            "(ocid1.generativeaiproject...)."
        )
    return "PROJECT_ID is a Generative AI project OCID"


def check_model_id() -> str:
    """Validate MODEL_ID without printing it."""
    value = ctx.settings["MODEL_ID"]
    if not value:
        raise CheckFailed("MODEL_ID is empty. Set it in .env (needed by the agent).")
    if looks_like_placeholder(value):
        raise CheckFailed("MODEL_ID still holds the .env.example placeholder.")
    if value.startswith("oci:"):
        raise CheckFailed(
            "Use the raw model ID in MODEL_ID, without the 'oci:' prefix."
        )
    return "MODEL_ID is set"


def check_oci_profile() -> str:
    """Validate the DEFAULT profile and its private key file."""
    oci = ctx.oci
    try:
        config = oci.config.from_file(profile_name=PROFILE)
    except oci.exceptions.ConfigFileNotFound as exc:
        raise CheckFailed(
            "~/.oci/config not found. See docs/setup-conda.md, step 3."
        ) from exc
    except oci.exceptions.ProfileNotFound as exc:
        raise CheckFailed(
            f"Profile [{PROFILE}] is missing from ~/.oci/config."
        ) from exc
    try:
        oci.config.validate_config(config)
    except oci.exceptions.InvalidConfig as exc:
        raise CheckFailed(f"Profile [{PROFILE}] is invalid: {exc}") from exc
    key_file = Path(os.path.expanduser(config.get("key_file", "")))
    if "key_file" in config and not key_file.is_file():
        raise CheckFailed(f"key_file of [{PROFILE}] does not exist: {key_file}")
    config["region"] = REGION  # the demos always target Frankfurt
    ctx.oci_config = config
    return f"~/.oci/config [{PROFILE}] is valid; private key found"


def check_input_file() -> str:
    """Ensure the agent's input holds one integer per line."""
    if not INPUT_FILE.is_file():
        raise CheckFailed(f"{INPUT_FILE.relative_to(ROOT)} is missing.")
    lines = INPUT_FILE.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        try:
            int(line)
        except ValueError as exc:
            raise CheckFailed(
                f"data/numbers.txt line {number} is not an integer: {line!r}"
            ) from exc
    if not lines:
        raise CheckFailed("data/numbers.txt is empty.")
    return f"data/numbers.txt holds {len(lines)} integers"


def check_port() -> str:
    """Ensure the agent server can bind to 127.0.0.1:8000."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((HOST, PORT))
        except OSError as exc:
            raise CheckFailed(
                f"{HOST}:{PORT} is in use. Stop the process using it "
                f"(lsof -i :{PORT}) before starting the agent server."
            ) from exc
    return f"{HOST}:{PORT} is free for the agent server"


def check_curl() -> str:
    """Ensure curl is available for the HTTP requests in the docs."""
    path = shutil.which("curl")
    if path is None:
        raise CheckFailed("curl not found; it is used to call the agent server.")
    return f"curl available ({path})"


# --------------------------------------------------------------------------
# Remote, read-only OCI checks
# --------------------------------------------------------------------------


def explain(exc: Exception) -> str:
    """Summarize an OCI ServiceError (or any error) in one line."""
    status = getattr(exc, "status", None)
    code = getattr(exc, "code", None)
    message = getattr(exc, "message", None) or str(exc)
    prefix = f"HTTP {status} {code}: " if status else ""
    return f"{prefix}{message}".splitlines()[0][:220]


def check_oci_auth() -> str:
    """Make one signed, read-only Identity call with the API key."""
    oci = ctx.oci
    try:
        client = oci.identity.IdentityClient(ctx.oci_config, timeout=(10, 30))
        client.get_user(ctx.oci_config["user"])
    except Exception as exc:
        raise CheckFailed(f"OCI rejected the API key: {explain(exc)}") from exc
    return f"API-key authentication accepted ({REGION})"


def check_project() -> str:
    """Read the Generative AI project in Frankfurt."""
    oci = ctx.oci
    try:
        client = oci.generative_ai.GenerativeAiClient(ctx.oci_config, timeout=(10, 30))
        project = client.get_generative_ai_project(ctx.settings["PROJECT_ID"]).data
    except Exception as exc:
        raise CheckFailed(
            f"Cannot read the project in {REGION}: {explain(exc)}. "
            "Check the OCID, its region, and IAM policies."
        ) from exc
    state = str(getattr(project, "lifecycle_state", "")).upper()
    if state and state != "ACTIVE":
        raise CheckFailed(f"The Generative AI project is {state}, not ACTIVE.")
    return f"Generative AI project is reachable and {state or 'available'}"


def check_sandbox_api() -> str:
    """List the project's sandboxes: read-only, nothing is created."""
    from oci.generative_ai_sandbox import GenerativeAiSandboxClient  # noqa: PLC0415

    try:
        client = GenerativeAiSandboxClient(ctx.oci_config, timeout=(10, 30))
        items = client.list_sandboxes(
            project_id=ctx.settings["PROJECT_ID"], limit=50
        ).data
    except Exception as exc:
        raise CheckFailed(
            f"Cannot list sandboxes: {explain(exc)}. "
            "Ask for 'manage generative-ai-sandbox' on the project's compartment."
        ) from exc
    rows = getattr(items, "items", items) or []
    running = sum(
        1
        for row in rows
        if str(getattr(row, "lifecycle_state", "")).upper() == "RUNNING"
    )
    return f"OCI Sandboxes API reachable ({running} sandbox(es) currently RUNNING)"


def check_model() -> str:
    """Send one short prompt through OCI Responses (a few tokens)."""
    import asyncio  # noqa: PLC0415

    from locus.core.messages import Message  # noqa: PLC0415
    from locus.models.providers.oci import OCIResponsesModel  # noqa: PLC0415

    async def ping() -> None:
        model = OCIResponsesModel(
            model=ctx.settings["MODEL_ID"],
            region=REGION,
            profile=PROFILE,
            project_ocid=ctx.settings["PROJECT_ID"],
            store=False,
            max_output_tokens=256,
            request_timeout=60,
        )
        try:
            await model.complete([Message.user("Reply with the single word: ready")])
        finally:
            await model.aclose()

    try:
        asyncio.run(ping())
    except Exception as exc:
        raise CheckFailed(
            f"The model did not answer via OCI Responses: {explain(exc)}. "
            f"Check that MODEL_ID supports OCI Responses in {REGION}."
        ) from exc
    return "MODEL_ID answers through OCI Responses"


CHECKS: dict[str, Check] = {
    "python": Check("Python version", check_python),
    "locus": Check("Locus SDK installed", check_locus),
    "oci_sdk": Check("OCI SDK with Sandboxes support", check_oci_sdk),
    "imports": Check(
        "Demo dependencies importable", check_imports, ("locus", "oci_sdk")
    ),
    "env": Check(".env configuration file", check_env_file, ("imports",)),
    "project_id": Check("PROJECT_ID", check_project_id, ("env",)),
    "model_id": Check("MODEL_ID", check_model_id, ("env",)),
    "profile": Check(f"OCI profile [{PROFILE}]", check_oci_profile, ("oci_sdk",)),
    "input": Check("Agent input file", check_input_file),
    "port": Check("HTTP port", check_port),
    "curl": Check("curl", check_curl),
    "auth": Check("OCI authentication", check_oci_auth, ("profile",), remote=True),
    "project": Check(
        "Generative AI project", check_project, ("auth", "project_id"), remote=True
    ),
    "sandbox": Check(
        "OCI Sandboxes permissions", check_sandbox_api, ("project",), remote=True
    ),
    "model": Check(
        "Model via OCI Responses",
        check_model,
        ("auth", "project", "model_id"),
        remote=True,
        model=True,
    ),
}


def main() -> int:
    """Run the checks in order and print a summary."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--offline", action="store_true", help="run local checks only (no network)"
    )
    parser.add_argument(
        "--skip-model",
        action="store_true",
        help="skip the single short model call (no inference cost)",
    )
    args = parser.parse_args()

    print(
        f"\n{BOLD}╭──────────────────────────────────────────────────────╮\n"
        "│             LOCUS · OCI SANDBOXES PREFLIGHT          │\n"
        f"╰──────────────────────────────────────────────────────╯{RESET}\n"
    )

    status: dict[str, str] = {}
    width = len(str(len(CHECKS)))
    for index, (key, check) in enumerate(CHECKS.items(), start=1):
        label = f"[{index:>{width}}/{len(CHECKS)}] {check.title}"
        reason = None
        if check.remote and args.offline:
            reason = "skipped: --offline"
        elif check.model and args.skip_model:
            reason = "skipped: --skip-model"
        elif failed := [need for need in check.needs if status.get(need) != "ok"]:
            reason = f"skipped: needs '{CHECKS[failed[0]].title}'"
        if reason:
            status[key] = "skip"
            print(f"  {YELLOW}–{RESET} {label}  {DIM}{reason}{RESET}")
            continue
        if check.remote and sys.stdout.isatty():
            print(f"  {DIM}…{RESET} {label}", end="\r", flush=True)
            print("\033[K", end="")  # clear the progress line
        try:
            detail = check.run()
        except CheckFailed as exc:
            status[key] = "fail"
            print(f"  {RED}✗{RESET} {label}\n      {RED}→ {exc}{RESET}")
        except Exception as exc:  # unexpected: report, keep going
            status[key] = "fail"
            print(
                f"  {RED}✗{RESET} {label}\n      {RED}→ Unexpected error: {exc}{RESET}"
            )
        else:
            status[key] = "ok"
            print(f"  {GREEN}✓{RESET} {label}  {DIM}{detail}{RESET}")

    passed = sum(value == "ok" for value in status.values())
    failed = sum(value == "fail" for value in status.values())
    skipped = sum(value == "skip" for value in status.values())
    print(
        f"\n  {GREEN}{passed} passed{RESET} · {RED}{failed} failed{RESET} · "
        f"{YELLOW}{skipped} skipped{RESET}\n"
    )
    if failed:
        print(
            f"  {RED}{BOLD}✗ Fix the items marked ✗ and run preflight again.{RESET}\n"
        )
        return 1
    if skipped:
        print(
            f"  {GREEN}{BOLD}✓ All executed checks passed{RESET} (some were skipped).\n"
        )
    else:
        print(f"  {GREEN}{BOLD}✓ Ready for take-off: run the demos.{RESET}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
