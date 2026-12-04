# `sandbox_basics.py`: a cloud computer in six lines

Before handing a sandbox to an LLM, look at what it can do on its own. This
demo uses no model. It is a plain Python program that rents an isolated
Linux machine in OCI, moves a file in, runs commands, runs a script, and
deletes the machine. Every step is a single Locus call:

```python
backend = OCISandboxBackend.create(project_id, region=region, profile="DEFAULT",
                                   runtime="python-3.11", shape="SMALL", expiration="PT1H")
backend.write_bytes("/workspace/numbers.txt", data)        # upload
backend.read_bytes("/workspace/numbers.txt")               # download
backend.exec("ls -l /workspace/numbers.txt", timeout=30)   # run a command
backend.exec("python3 /workspace/calculate.py", timeout=30)
backend.close()                                            # stop + delete
```

Behind those lines, Locus waits for the sandbox to reach `RUNNING`,
reassembles the streamed command output, enforces the timeout inside the
sandbox, checksums uploads, and stops and deletes the sandbox. See
[What Locus does for you](../README.md#what-locus-does-for-you).

## Prerequisites

- An environment set up with [uv](setup-uv.md) or [Conda](setup-conda.md).
- `PROJECT_ID` and `REGION`, exported or in `.env`.
- `python preflight.py --skip-model` passing checks 1–7, 11, 13 and 18–20.
  `MODEL_PROVIDER`, `MODEL_ID` and `OPENAI_API_KEY` don't matter here.

## Usage

```bash
python sandbox_basics.py
```

No arguments. The script runs for about a minute, mostly while it waits for
the sandbox to start and stop, and then exits.

## What it does

1. Checks that `PROJECT_ID` and `REGION` are set before creating anything.
2. Creates a `python-3.11` sandbox, shape `SMALL`, in the configured region, with
   a one-hour expiration as a safety net.
3. Writes `10`, `20` and `30` to a local temporary `numbers.txt`, uploads it
   to `/workspace/numbers.txt`, and reads it back.
4. Runs `ls -l /workspace/numbers.txt` inside the sandbox.
5. Uploads the hand-written `CALCULATION_SCRIPT` as `/workspace/calculate.py`
   and runs it with `python3`.
6. Stops and deletes the sandbox in a `finally` block, so this happens even
   when a step fails.

Only `/workspace` is writable inside an OCI sandbox. That is why every path
in the demo is under it.

## Output

```text
╭──────────────────────────────────────────────────────╮
│              LOCUS · OCI SANDBOX DEMO                │
│       Files, commands, and Python in the cloud       │
╰──────────────────────────────────────────────────────╯

▶ Checking required configuration…
✓ PROJECT_ID and REGION are available. OCI authentication: api_key.

▶ Creating sandbox in eu-frankfurt-1 and waiting for RUNNING status…
Sandbox created: sbx-xxxxxxxxxxxxxxxx

▶ Uploading /workspace/numbers.txt…

▶ Reading /workspace/numbers.txt from the sandbox…
File read from the sandbox:
10
20
30

▶ Running command: ls -l /workspace/numbers.txt
-rw-r--r-- 1 … 9 … /workspace/numbers.txt

▶ Uploading script /workspace/calculate.py…

▶ Running command: python3 /workspace/calculate.py
Sum calculated inside the sandbox: 60

▶ Stopping and deleting the sandbox…
✓ Sandbox deleted.
```

The sandbox ID, file owner and timestamp will differ. The last two lines
confirm that nothing is left running in your tenancy.

## Errors

| Message | Meaning |
| --- | --- |
| `✗ Missing configuration: …` | `PROJECT_ID` or `REGION` is not set, neither exported nor in `.env`. No OCI call was made. |
| `RuntimeError: Command failed with exit code N` | A sandbox command returned a nonzero exit code. Its output is printed just above. |
| `TimeoutError: Command timed out` | A command ran for more than 30 seconds. |
| OCI `ServiceError` during creation | Authentication, permissions or quota. Run `python preflight.py`. |

## Try it yourself

- Change the numbers written in step 3, or edit `CALCULATION_SCRIPT`.
- Add `run_command(backend, "python3 --version; uname -a")` to inspect the
  runtime.
- Try writing outside `/workspace` and see the service refuse it.

Next: [demo 2](sandbox-agent-server.md) gives these same operations to an LLM.
