"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Read shared dotenv settings and validate the configuration for each demo.
"""

import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

ENV_FILE = Path(__file__).with_name(".env")
MODEL_PROVIDERS = ("oci", "openai")


def read_configuration() -> dict[str, str]:
    """Read settings for the demos and the preflight checks.

    Returns:
        The trimmed settings, including any empty values for validation.
    """
    # Keep exported variables in place and make .env credentials available to the SDKs.
    load_dotenv(ENV_FILE)
    return {
        "PROJECT_ID": os.getenv("PROJECT_ID", "").strip(),
        # The target region must be set in this file, even if the shell exports it.
        "REGION": (dotenv_values(ENV_FILE).get("REGION") or "").strip(),
        "MODEL_ID": os.getenv("MODEL_ID", "").strip(),
        "MODEL_PROVIDER": os.getenv("MODEL_PROVIDER", "oci").strip().lower(),
        "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY", "").strip(),
    }


def load_configuration(*, require_model: bool = False) -> dict[str, str]:
    """Validate the settings needed to run a demo.

    Args:
        require_model: Whether to also validate the agent's model settings.

    Returns:
        The required demo settings, with the API key left in the environment.

    Raises:
        SystemExit: If a required setting is missing or the model provider is invalid.
    """
    settings = read_configuration()
    required = ("PROJECT_ID", "REGION")
    provider = settings["MODEL_PROVIDER"]
    if require_model:
        if provider not in MODEL_PROVIDERS:
            raise SystemExit("✗ MODEL_PROVIDER in .env must be 'oci' or 'openai'.")
        required = ("PROJECT_ID", "MODEL_ID", "REGION", "MODEL_PROVIDER")

    missing = [name for name in required if not settings[name]]
    if require_model and provider == "openai" and not settings["OPENAI_API_KEY"]:
        # The OpenAI client reads the key from the environment.
        missing.append("OPENAI_API_KEY")
    if missing:
        raise SystemExit(f"✗ Missing configuration in .env: {', '.join(missing)}")
    return {name: settings[name] for name in required}
