"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Read demo settings from environment variables, filled from .env when run locally.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).with_name(".env")
MODEL_PROVIDERS = ("oci", "openai")
# "api_key" signs requests with a profile in ~/.oci/config (local runs).
# The others use the identity OCI gives the workload: a compute instance,
# a resource such as a container instance or function, or an OKE pod.
OCI_AUTH_TYPES = (
    "api_key",
    "instance_principal",
    "resource_principal",
    "oke_workload_identity",
)
PRINCIPAL_AUTH_TYPES = OCI_AUTH_TYPES[1:]
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def read_configuration() -> dict[str, str]:
    """Read every demo setting from the environment.

    Variables already exported (by a shell, a container, or Kubernetes) win.
    Locally, .env fills in the ones that are missing; in a container there is
    usually no .env and nothing is loaded from a file.

    Returns:
        The trimmed settings, with defaults applied and empty values kept
        for validation. Secrets stay in the environment and are not returned.
    """
    load_dotenv(ENV_FILE)  # Never overrides variables that are already set.

    def setting(name: str, default: str = "") -> str:
        """Read one variable, trimmed, falling back to a default when blank.

        Args:
            name: Environment variable name.
            default: Value used when the variable is missing or blank.

        Returns:
            The trimmed value, or the default.
        """
        return os.getenv(name, "").strip() or default

    return {
        "REGION": setting("REGION"),
        "PROJECT_ID": setting("PROJECT_ID"),
        "MODEL_PROVIDER": setting("MODEL_PROVIDER", "oci").lower(),
        "MODEL_ID": setting("MODEL_ID"),
        "OCI_AUTH_TYPE": setting("OCI_AUTH_TYPE", "api_key").lower(),
        "OCI_PROFILE": setting("OCI_PROFILE", "DEFAULT"),
        "COMPARTMENT_ID": setting("COMPARTMENT_ID"),
        "HOST": setting("HOST", "127.0.0.1"),
        "PORT": setting("PORT", "8000"),
    }


def is_set(name: str) -> bool:
    """Tell whether a secret is set, without returning its value.

    Args:
        name: Environment variable name, such as OPENAI_API_KEY.

    Returns:
        True if the variable holds a nonblank value.
    """
    return bool(os.getenv(name, "").strip())


def load_configuration(*, require_model: bool = False) -> dict[str, str]:
    """Validate the settings needed to run a demo.

    Args:
        require_model: Whether to also validate the agent's model settings.

    Returns:
        The validated settings. API keys stay in the environment.

    Raises:
        SystemExit: If a required setting is missing or has an invalid value.
    """
    settings = read_configuration()
    if settings["OCI_AUTH_TYPE"] not in OCI_AUTH_TYPES:
        raise SystemExit(
            f"✗ OCI_AUTH_TYPE must be one of: {', '.join(OCI_AUTH_TYPES)}."
        )
    required = ["REGION", "PROJECT_ID"]
    provider = settings["MODEL_PROVIDER"]
    if require_model:
        if provider not in MODEL_PROVIDERS:
            raise SystemExit("✗ MODEL_PROVIDER must be 'oci' or 'openai'.")
        required.append("MODEL_ID")
        if provider == "oci" and settings["OCI_AUTH_TYPE"] in PRINCIPAL_AUTH_TYPES:
            # With a principal there is no profile to derive the compartment from.
            required.append("COMPARTMENT_ID")

    missing = [name for name in required if not settings[name]]
    if require_model and provider == "openai" and not is_set("OPENAI_API_KEY"):
        # The OpenAI client reads the key from the environment.
        missing.append("OPENAI_API_KEY")
    if missing:
        raise SystemExit(
            f"✗ Missing configuration: {', '.join(missing)}. "
            "Export it, or set it in .env when running locally."
        )
    return settings
