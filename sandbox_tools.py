"""
Author: L. Saetta
Date last modified: 2026-12-04
License: MIT
Description: Expose one OCI sandbox as Locus tools: create, upload, read, run, download, close.
"""

from pathlib import Path, PurePosixPath

from locus.harness import OCISandboxBackend
from locus.tools import tool
from locus.tools.decorator import Tool

COMMAND_TIMEOUT_SECONDS = 30


class SandboxSession:
    """Own one sandbox and expose its operations as Locus tools."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        project_id: str,
        *,
        region: str,
        auth_type: str = "api_key",
        profile: str = "DEFAULT",
        input_file: Path | None = None,
        output_dir: Path | None = None,
    ) -> None:
        """Initialize a session without creating cloud resources.

        Args:
            project_id: OCI Generative AI project OCID that owns the sandbox.
            region: OCI region where the sandbox is created.
            auth_type: How to authenticate with OCI: "api_key" or a principal.
            profile: ~/.oci/config profile, used only with "api_key".
            input_file: Optional local input to upload into /workspace on creation.
            output_dir: Optional local folder where download_file saves files.
        """
        self.project_id = project_id
        self.region = region
        # Locus builds the signer: the profile for "api_key", else the principal.
        self.oci_auth = {"auth_type": auth_type, "profile": profile}
        self.input_file = input_file
        self.output_dir = output_dir
        self._backend: OCISandboxBackend | None = None
        self._closed = False

    def _active_backend(self) -> OCISandboxBackend:
        """Get the backend for an active sandbox.

        Returns:
            The sandbox backend created by this session.

        Raises:
            RuntimeError: If the sandbox has not been created or is closed.
        """
        if self._backend is None or self._closed:
            raise RuntimeError(
                "Create a sandbox before using it; a closed sandbox cannot be reused."
            )
        return self._backend

    @staticmethod
    def _workspace_path(path: str) -> str:
        """Validate a remote path using Linux path semantics.

        Args:
            path: Absolute path to a file inside the sandbox workspace.

        Returns:
            The normalized POSIX path.

        Raises:
            ValueError: If the path is outside /workspace or contains '..'.
        """
        candidate = PurePosixPath(path)
        if (
            not candidate.is_absolute()
            or ".." in candidate.parts
            or not candidate.is_relative_to("/workspace")
        ):
            raise ValueError("Use an absolute file path under /workspace without '..'.")
        return str(candidate)

    def create_sandbox(self) -> str:
        """Create a Python 3.11 sandbox and prepare its input. Call this tool first.

        Returns:
            A confirmation containing the sandbox ID and any prepared input path.

        Raises:
            RuntimeError: If this session's sandbox has already been closed.
            OSError: If the local input file cannot be read.
        """
        if self._closed:
            raise RuntimeError("This run's sandbox has already been closed.")
        if self._backend is None:
            print(f"▶ Creating sandbox in {self.region}…", flush=True)
            self._backend = OCISandboxBackend.create(
                self.project_id,
                region=self.region,
                **self.oci_auth,
                runtime="python-3.11",
                shape="SMALL",
                expiration="PT1H",
            )
            if self.input_file is not None:
                # The application supplies the data; the model must use tools to see it.
                self.upload_file(
                    f"/workspace/{self.input_file.name}",
                    self.input_file.read_text("utf-8"),
                )
        message = f"Sandbox ready: {self._backend.sandbox_id}"
        if self.input_file is not None:
            message += f". Input file available: /workspace/{self.input_file.name}"
        return message

    def upload_file(self, path: str, content: str) -> str:
        """Upload UTF-8 text to the sandbox workspace.

        Args:
            path: Absolute destination file path under /workspace.
            content: Text to write to the file.

        Returns:
            A confirmation containing the uploaded path.

        Raises:
            ValueError: If the path is outside /workspace or contains '..'.
            RuntimeError: If there is no active sandbox.
        """
        path = self._workspace_path(path)
        backend = self._active_backend()
        print(f"▶ Uploading {path}…", flush=True)
        backend.write_bytes(path, content.encode("utf-8"))
        return f"Uploaded {path}"

    def read_file(self, path: str) -> str:
        """Read a UTF-8 text file from the sandbox workspace.

        Args:
            path: Absolute source file path under /workspace.

        Returns:
            The file contents, replacing invalid UTF-8 characters.

        Raises:
            ValueError: If the path is outside /workspace or contains '..'.
            RuntimeError: If there is no active sandbox.
        """
        path = self._workspace_path(path)
        backend = self._active_backend()
        print(f"▶ Reading {path}…", flush=True)
        return backend.read_bytes(path).decode("utf-8", errors="replace")

    def run_command(self, command: str) -> str:
        """Run a shell command inside the sandbox with a 30-second timeout.

        Args:
            command: Shell command to execute in the remote sandbox.

        Returns:
            Combined standard output and standard error as text.

        Raises:
            TimeoutError: If the command exceeds its timeout.
            RuntimeError: If there is no active sandbox or the command fails.
        """
        backend = self._active_backend()
        print(f"▶ Running sandbox command: {command}", flush=True)
        result = backend.exec(command, timeout=COMMAND_TIMEOUT_SECONDS)
        output = result.output.decode("utf-8", errors="replace")
        if result.timed_out:
            raise TimeoutError(f"Sandbox command timed out. Output: {output}")
        if result.exit_code != 0:
            raise RuntimeError(
                f"Sandbox command exited with code {result.exit_code}. Output: {output}"
            )
        return output

    def download_file(self, path: str) -> str:
        """Copy a file from the sandbox workspace to the user's machine.

        Args:
            path: Absolute source file path under /workspace.

        Returns:
            A confirmation with the local file name and its size.

        Raises:
            ValueError: If the path is outside /workspace or contains '..'.
            RuntimeError: If there is no active sandbox or no output folder.
        """
        path = self._workspace_path(path)
        backend = self._active_backend()
        if self.output_dir is None:
            raise RuntimeError("This session has no local output folder.")
        print(f"▶ Downloading {path}…", flush=True)
        data = backend.read_bytes(path)
        # Keep only the file name, so the model cannot choose a local folder.
        local_file = self.output_dir / PurePosixPath(path).name
        self.output_dir.mkdir(parents=True, exist_ok=True)
        local_file.write_bytes(data)
        print(f"✓ Saved {self.output_dir.name}/{local_file.name}", flush=True)
        return f"Downloaded {path} ({len(data)} bytes) as {local_file.name}"

    def close_sandbox(self) -> str:
        """Stop and delete the sandbox after collecting the analysis results.

        Returns:
            A confirmation, or a message indicating no sandbox is active.
        """
        if self._backend is None or self._closed:
            return "No active sandbox to close."
        print("▶ Stopping and deleting the sandbox…", flush=True)
        self._backend.close()
        self._closed = True
        print("✓ Sandbox deleted.", flush=True)
        return "Sandbox deleted."

    def tools(self) -> list[Tool]:
        """Wrap this session's methods as tools for a Locus agent.

        Returns:
            The create, upload, read, execute, download, and close tools.
        """
        return [
            tool(self.create_sandbox),
            tool(self.upload_file),
            tool(self.read_file),
            tool(self.run_command),
            tool(self.download_file),
            tool(self.close_sandbox),
        ]
