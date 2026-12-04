"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Check shared demo settings, OCI access, and the chosen model provider.
"""

# Checks report success or failure and skip checks with unmet prerequisites.
# The script never creates a sandbox or prints the configured project or model ID,
# or any API key.

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import socket
import sys
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INPUT_FILE = ROOT / "data" / "numbers.txt"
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


class CheckNotNeeded(Exception):
    """A check does not apply to the current configuration."""


@dataclass
class Check:
    """One numbered prerequisite."""

    title: str
    run: Callable[[], str]
    needs: tuple[str, ...] = ()
    needs_by_provider: dict[str, tuple[str, ...]] | None = None
    remote: bool = False
    model: bool = False


class Context:  # pylint: disable=too-few-public-methods
    """Values discovered by earlier checks and reused by later ones."""

    settings: dict[str, str]
    oci_config: dict
    oci: object


ctx = Context()


def version_tuple(text: str) -> tuple[int, ...]:
    """Extract numeric version components for comparison.

    Args:
        text: A package version such as "2.193.0".

    Returns:
        Integers formed from the digits in the first three dot-separated
        components, using zero for components without digits.
    """
    parts = []
    for piece in text.split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts)


def looks_like_placeholder(value: str) -> bool:
    """Detect values copied unchanged from .env.example.

    Args:
        value: Configuration value to check.

    Returns:
        True if the value contains a known placeholder marker.
    """
    return any(marker in value for marker in PLACEHOLDER_MARKERS)


# --------------------------------------------------------------------------
# Local checks
# --------------------------------------------------------------------------


def check_python() -> str:
    """Require Python 3.11 or newer.

    Returns:
        The running Python version.

    Raises:
        CheckFailed: If the running Python version is too old.
    """
    found = sys.version_info[:3]
    if found < MIN_PYTHON:
        raise CheckFailed(
            f"Python {'.'.join(map(str, found))} found; 3.11 or newer is required."
        )
    return f"Python {'.'.join(map(str, found))}"


def check_locus() -> str:
    """Require locus-sdk 6.x, the version the demos are written for.

    Returns:
        The installed Locus SDK version.

    Raises:
        CheckFailed: If the package is missing or has a different major version.
    """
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
    """Require an OCI SDK recent enough to include GenAI Sandboxes.

    Returns:
        The installed OCI SDK version with a note about Sandboxes support.

    Raises:
        CheckFailed: If the OCI SDK is missing or older than the minimum version.
    """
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
    import oci  # pylint: disable=import-outside-toplevel

    ctx.oci = oci
    return f"oci {version} (with generative_ai_sandbox)"


def check_imports() -> str:
    """Import the demo dependencies locally.

    Returns:
        A summary of the dependencies that imported successfully.

    Raises:
        CheckFailed: If a required module cannot be imported.
    """
    modules = (
        "dotenv",
        "locus.harness",
        "locus.models.providers.oci",
        "locus.models.native.openai",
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
    return "Locus harness, OCI and OpenAI model providers, AgentServer, python-dotenv"


def check_env_file() -> str:
    """Load .env with existing environment variables taking precedence.

    Returns:
        A confirmation that the environment file was loaded.

    Raises:
        CheckFailed: If .env is missing.
    """
    # Import after checking dependencies so missing packages get a preflight result.
    import demo_config  # pylint: disable=import-outside-toplevel

    if not demo_config.ENV_FILE.is_file():
        raise CheckFailed("No .env file. Create it with: cp .env.example .env")
    ctx.settings = demo_config.read_configuration()
    return ".env found and loaded"


def check_region() -> str:
    """Require an OCI region in .env.

    Returns:
        A confirmation that REGION is set.

    Raises:
        CheckFailed: If REGION is missing or blank in .env.
    """
    if not ctx.settings["REGION"]:
        raise CheckFailed("REGION is missing or blank. Set it in .env.")
    return "REGION is set in .env"


def check_project_id() -> str:
    """Validate the shape of PROJECT_ID without printing it.

    Returns:
        A confirmation that PROJECT_ID has the expected OCID prefix.

    Raises:
        CheckFailed: If PROJECT_ID is empty, a placeholder, or has the wrong prefix.
    """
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


def check_provider() -> str:
    """Validate MODEL_PROVIDER, which defaults to "oci".

    Returns:
        The selected provider and where the model runs.

    Raises:
        CheckFailed: If MODEL_PROVIDER is neither "oci" nor "openai".
    """
    provider = ctx.settings["MODEL_PROVIDER"]
    if provider == "oci":
        return "oci: the model runs on OCI Generative AI"
    if provider == "openai":
        return "openai: the model runs on OpenAI; the sandbox stays on OCI"
    raise CheckFailed("MODEL_PROVIDER must be 'oci' or 'openai' (default: oci).")


def check_model_id() -> str:
    """Validate MODEL_ID for the selected provider without printing it.

    Returns:
        A confirmation that MODEL_ID is set to a raw model ID.

    Raises:
        CheckFailed: If MODEL_ID is empty, a placeholder, or has a Locus
            provider prefix such as "oci:" or "openai:".
    """
    value = ctx.settings["MODEL_ID"]
    if not value:
        raise CheckFailed("MODEL_ID is empty. Set it in .env (needed by the agent).")
    if looks_like_placeholder(value):
        raise CheckFailed("MODEL_ID still holds the .env.example placeholder.")
    if value.startswith(("oci:", "openai:")):
        raise CheckFailed(
            "Use the raw model ID in MODEL_ID, without an 'oci:' or 'openai:' prefix."
        )
    return f"MODEL_ID is set for {ctx.settings['MODEL_PROVIDER']}"


def check_openai_key() -> str:
    """Require OPENAI_API_KEY when the model provider is OpenAI.

    Returns:
        A confirmation that the key is set (its value is never printed).

    Raises:
        CheckNotNeeded: If MODEL_PROVIDER is "oci".
        CheckFailed: If the key is missing or still a placeholder.
    """
    if ctx.settings["MODEL_PROVIDER"] != "openai":
        raise CheckNotNeeded("not needed with MODEL_PROVIDER=oci")
    value = ctx.settings["OPENAI_API_KEY"]
    if not value:
        raise CheckFailed("OPENAI_API_KEY is empty. Set it in .env.")
    if looks_like_placeholder(value):
        raise CheckFailed("OPENAI_API_KEY still holds the .env.example placeholder.")
    return "OPENAI_API_KEY is set"


def check_oci_profile() -> str:
    """Validate the DEFAULT profile and its private key file.

    Returns:
        A confirmation that the profile and private key were found and validated.

    Raises:
        CheckFailed: If the config, profile, or key file is missing or the
            profile is invalid.
    """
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
    config["region"] = ctx.settings["REGION"]
    try:
        oci.config.validate_config(config)
    except oci.exceptions.InvalidConfig as exc:
        raise CheckFailed(f"Profile [{PROFILE}] is invalid: {exc}") from exc
    key_file = Path(os.path.expanduser(config.get("key_file", "")))
    if "key_file" in config and not key_file.is_file():
        raise CheckFailed(f"key_file of [{PROFILE}] does not exist: {key_file}")
    ctx.oci_config = config
    return f"~/.oci/config [{PROFILE}] is valid; private key found"


def check_input_file() -> str:
    """Ensure the agent's input holds one integer per line.

    Returns:
        The number of integers in the input file.

    Raises:
        CheckFailed: If the file is missing, empty, or contains a non-integer line.
    """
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
    """Ensure the agent server can bind to 127.0.0.1:8000.

    Returns:
        A confirmation that the server address is available.

    Raises:
        CheckFailed: If the socket cannot bind to the server address.
    """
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
    """Ensure curl is available for the HTTP requests in the docs.

    Returns:
        The location of the curl executable.

    Raises:
        CheckFailed: If curl cannot be found on PATH.
    """
    path = shutil.which("curl")
    if path is None:
        raise CheckFailed("curl not found; it is used to call the agent server.")
    return f"curl available ({path})"


# --------------------------------------------------------------------------
# Remote, read-only OCI checks
# --------------------------------------------------------------------------


def explain(exc: Exception) -> str:
    """Summarize an error in one line.

    Args:
        exc: The exception to summarize, which may carry an OCI status and code.

    Returns:
        The first line of the error summary, limited to 220 characters.
    """
    status = getattr(exc, "status", None)
    code = getattr(exc, "code", None)
    message = getattr(exc, "message", None) or str(exc)
    prefix = f"HTTP {status} {code}: " if status else ""
    return f"{prefix}{message}".splitlines()[0][:220]


def check_oci_auth() -> str:
    """Make one signed, read-only Identity call with the API key.

    Returns:
        A confirmation that authentication succeeded in the configured region.

    Raises:
        CheckFailed: If the Identity client cannot authenticate the request.
    """
    oci = ctx.oci
    try:
        client = oci.identity.IdentityClient(ctx.oci_config, timeout=(10, 30))
        client.get_user(ctx.oci_config["user"])
    except Exception as exc:
        raise CheckFailed(f"OCI rejected the API key: {explain(exc)}") from exc
    return f"API-key authentication accepted ({ctx.oci_config['region']})"


def check_project() -> str:
    """Read the Generative AI project in the configured region.

    Returns:
        A confirmation that the project is reachable, including its state if known.

    Raises:
        CheckFailed: If the project cannot be read or its reported state is
            other than ACTIVE.
    """
    oci = ctx.oci
    try:
        client = oci.generative_ai.GenerativeAiClient(ctx.oci_config, timeout=(10, 30))
        project = client.get_generative_ai_project(ctx.settings["PROJECT_ID"]).data
    except Exception as exc:
        raise CheckFailed(
            f"Cannot read the project in {ctx.oci_config['region']}: {explain(exc)}. "
            "Check the OCID, its region, and IAM policies."
        ) from exc
    state = str(getattr(project, "lifecycle_state", "")).upper()
    if state and state != "ACTIVE":
        raise CheckFailed(f"The Generative AI project is {state}, not ACTIVE.")
    return f"Generative AI project is reachable and {state or 'available'}"


def check_sandbox_api() -> str:
    """Check sandbox permissions with a read-only list request.

    Returns:
        A confirmation that the API is reachable and the count of running
        sandboxes in the returned page.

    Raises:
        CheckFailed: If the client cannot list the project's sandboxes.
    """
    from oci.generative_ai_sandbox import (  # pylint: disable=import-outside-toplevel
        GenerativeAiSandboxClient,
    )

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
    """Send one short prompt to the configured provider and model.

    The client is built by sandbox_agent_server.create_model, so this check
    exercises exactly the code path the agent uses.

    Returns:
        A confirmation that the configured model answered.

    Raises:
        CheckFailed: If the model request fails or takes longer than a minute.
    """
    # Load optional SDKs only after the dependency checks have passed.
    from locus.core.messages import Message  # pylint: disable=import-outside-toplevel

    from sandbox_agent_server import (  # pylint: disable=import-outside-toplevel
        close_model,
        create_model,
    )

    provider = ctx.settings["MODEL_PROVIDER"]

    async def ping() -> None:
        """Send a readiness prompt and close the model client."""
        model = create_model(
            provider,
            ctx.settings["MODEL_ID"],
            project_id=ctx.settings["PROJECT_ID"],
            region=ctx.settings["REGION"],
        )
        try:
            prompt = [Message.user("Reply with the single word: ready")]
            await asyncio.wait_for(model.complete(prompt), timeout=60)
        finally:
            await close_model(model)

    try:
        asyncio.run(ping())
    except Exception as exc:
        hint = (
            f"Check that MODEL_ID supports OCI Responses in {ctx.settings['REGION']}."
            if provider == "oci"
            else "Check OPENAI_API_KEY and that MODEL_ID is available to your account."
        )
        raise CheckFailed(
            f"The model did not answer ({provider}): {explain(exc)}. {hint}"
        ) from exc
    return f"MODEL_ID answers through {provider} (Responses API)"


CHECKS: dict[str, Check] = {
    "python": Check("Python version", check_python),
    "locus": Check("Locus SDK installed", check_locus),
    "oci_sdk": Check("OCI SDK with Sandboxes support", check_oci_sdk),
    "imports": Check(
        "Demo dependencies importable", check_imports, ("locus", "oci_sdk")
    ),
    "env": Check(".env configuration file", check_env_file, ("imports",)),
    "region": Check("REGION", check_region, ("env",)),
    "project_id": Check("PROJECT_ID", check_project_id, ("env",)),
    "provider": Check("MODEL_PROVIDER", check_provider, ("env",)),
    "model_id": Check("MODEL_ID", check_model_id, ("provider",)),
    "openai_key": Check("OPENAI_API_KEY", check_openai_key, ("provider",)),
    "profile": Check(
        f"OCI profile [{PROFILE}]", check_oci_profile, ("oci_sdk", "region")
    ),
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
        "Model answers",
        check_model,
        ("model_id",),
        needs_by_provider={"oci": ("auth", "project"), "openai": ("openai_key",)},
        remote=True,
        model=True,
    ),
}


def needs_of(check: Check) -> tuple[str, ...]:
    """List the checks that must pass first, including provider-specific ones.

    Args:
        check: The check about to run.

    Returns:
        Keys of the prerequisite checks.
    """
    provider = getattr(ctx, "settings", {}).get("MODEL_PROVIDER", "oci")
    return check.needs + (check.needs_by_provider or {}).get(provider, ())


def skip_reason(
    check: Check, status: dict[str, str], args: argparse.Namespace
) -> str | None:
    """Find the first reason a check should be skipped.

    Args:
        check: The check about to run.
        status: Results of earlier checks, keyed by their identifiers.
        args: The parsed preflight options.

    Returns:
        A skip message, or None if the check can run.
    """
    if check.remote and args.offline:
        return "skipped: --offline"
    if check.model and args.skip_model:
        return "skipped: --skip-model"
    for need in needs_of(check):
        if status.get(need) != "ok":
            return f"skipped: needs '{CHECKS[need].title}'"
    return None


def main() -> int:
    """Run the checks in order and print a summary.

    Returns:
        Zero if all executed checks passed, or one if any check failed.
    """
    parser = argparse.ArgumentParser(
        description="Check every prerequisite of the demos, one by one."
    )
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
        reason = skip_reason(check, status, args)
        if reason:
            status[key] = "skip"
            print(f"  {YELLOW}–{RESET} {label}  {DIM}{reason}{RESET}")
            continue
        if check.remote and sys.stdout.isatty():
            print(f"  {DIM}…{RESET} {label}", end="\r", flush=True)
            print("\033[K", end="")  # clear the progress line
        try:
            detail = check.run()
        except CheckNotNeeded as exc:
            status[key] = "n/a"  # does not apply: neither a failure nor a skip
            print(f"  {YELLOW}–{RESET} {label}  {DIM}{exc}{RESET}")
        except CheckFailed as exc:
            status[key] = "fail"
            print(f"  {RED}✗{RESET} {label}\n      {RED}→ {exc}{RESET}")
        # Report unexpected check failures while continuing independent checks.
        except Exception as exc:  # pylint: disable=broad-exception-caught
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
    not_needed = sum(value == "n/a" for value in status.values())
    print(
        f"\n  {GREEN}{passed} passed{RESET} · {RED}{failed} failed{RESET} · "
        f"{YELLOW}{skipped} skipped{RESET} · {DIM}{not_needed} not needed{RESET}\n"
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
