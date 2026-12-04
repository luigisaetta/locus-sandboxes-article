"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Share test settings and scripted model clients across the test modules.
"""

from locus.testing import ScriptedModel

TEST_REGION = "test-region-1"
TEST_COMPARTMENT = "ocid1.compartment.oc1..test"


def make_settings(**overrides: str) -> dict[str, str]:
    """Build validated settings like demo_config returns, for direct use in tests.

    Args:
        **overrides: Settings that replace the defaults.

    Returns:
        A complete settings dictionary.
    """
    settings = {
        "REGION": TEST_REGION,
        "PROJECT_ID": "test-project",
        "MODEL_PROVIDER": "oci",
        "MODEL_ID": "test-model",
        "OCI_AUTH_TYPE": "api_key",
        "OCI_PROFILE": "DEFAULT",
        "COMPARTMENT_ID": "",
        "HOST": "127.0.0.1",
        "PORT": "8000",
    }
    settings.update(overrides)
    return settings


class ClosableModel(ScriptedModel):
    """Mimic OCIResponsesModel, which closes with aclose(), without network calls."""

    closed = False

    async def aclose(self) -> None:
        """Record that the model client was closed."""
        self.closed = True


class OpenAIClosableModel(ScriptedModel):
    """Mimic OpenAIModel, which closes with close() instead of aclose()."""

    closed = False

    async def close(self) -> None:
        """Record that the model client was closed."""
        self.closed = True
