# Locus sandbox examples

Use Python 3.11 or newer and install the dependencies:

```bash
python -m pip install -r requirements.txt
```

Configure your OCI credentials in `~/.oci/config`, profile `DEFAULT`, with
permissions to invoke the model and create, use, and delete GenAI sandboxes.
Create `.env` next to the examples (this file is ignored by Git):

```dotenv
PROJECT_ID=ocid1.generativeaiproject.oc1...
MODEL_ID=your_oci_responses_model_id
```

`MODEL_ID` must identify a model supported by OCI Responses in Frankfurt.
Both examples use `eu-frankfurt-1` (FRA); `example02.py` sets this explicitly
for both the model and the sandbox, regardless of `REGION` in `.env`.

## Example 1: direct sandbox operations

```bash
python example01.py
```

Creates a sandbox, uploads and reads `numbers.txt`, lists the file, uploads
and runs `calculate.py`, and deletes the sandbox. The input is `10`, `20`,
`30`; the calculated sum is `60`.

## Example 2: agent with sandbox tools over HTTP

Ask the agent to analyze an input file in an OCI sandbox and provide the
execution output as evidence. When the agent creates the sandbox, the
application uploads the local `data/numbers.txt` to `/workspace/numbers.txt`.
The agent receives only the file path: neither the request nor the system
prompt contains the input values or the expected sum. It must inspect the
file, write `calculate.py`, and execute the script to obtain the result.
You do not need to run the first example beforehand.

Start the server:

```bash
python example02.py
```

The Locus `AgentServer` listens at `http://127.0.0.1:8000`. In another terminal:

```bash
curl -sS http://127.0.0.1:8000/invoke \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"Analyze /workspace/numbers.txt in the sandbox and calculate the sum of the numbers it contains. Report the values you read and include the Python execution output as evidence."}'
```

The request states the analysis goal. The agent's `SYSTEM_PROMPT` defines the
demo workflow: create the sandbox, inspect the input file, upload and execute
a Python script, and delete the sandbox. To analyze different data, edit
`data/numbers.txt` before the next request; no prompt or code change is needed.

The response contains the agent's `message`, `success`, `stop_reason`, and
execution statistics. `duration_ms` is rounded to a whole number of
milliseconds (for example, `123.6` becomes `124`). The wording of the agent's
answer can vary. With the supplied `data/numbers.txt`, it should report a sum
of `60` supported by this script output:

```text
Sum calculated inside the sandbox: 60
```

To receive agent events as a Server-Sent Events stream, call `/stream`:

```bash
curl -sS -N http://127.0.0.1:8000/stream \
  -H 'Content-Type: application/json' \
  -H 'Accept: text/event-stream' \
  -d '{"prompt":"Analyze /workspace/numbers.txt in the sandbox and calculate the sum of the numbers it contains. Report the values you read and include the Python execution output as evidence."}'
```

`-N` disables curl's output buffering so events appear as they arrive. Each
event is a `data:` line containing JSON; the stream ends with `data: [DONE]`.

The model uses Locus `OCIResponsesModel` explicitly with `store=False`.
It chooses calls to `create_sandbox`, `upload_file`, `read_file`,
`run_command`, and `close_sandbox`. Each HTTP invocation has a fresh agent,
model client, and sandbox; requests do not reuse files or conversation state.
Tools run sequentially within each invocation. A `finally` block attempts
sandbox cleanup even if the agent fails or omits `close_sandbox`, and closes
the model client. The sandbox also has a one-hour expiration.

The server allows unauthenticated requests for this localhost demo.
Optionally add `LOCUS_SERVER_API_KEY` to `.env`; Locus then requires
`Authorization: Bearer <your-key>` on requests.

API references: [OCI models](https://locusagents.ai/how-to/oci-models/),
[sandbox backend](https://locusagents.ai/harness/oci-sandbox/),
[AgentServer](https://locusagents.ai/concepts/server/).

## Code structure

- `example01.py`: the direct SDK walkthrough, with an explicit `main()` entry point.
- `sandbox_tools.py`: `SandboxSession` owns the sandbox state and implements the
  five operations. Its `tools()` method exposes these methods to Locus.
- `data/numbers.txt`: input data uploaded by the application, not included in prompts.
- `example02.py`: configuration, agent orchestration, and HTTP server setup.
  `SYSTEM_PROMPT` defines the agent's task; `round_invocation_duration()` formats
  the `/invoke` response without buffering event streams.
- `test_examples.py`: offline tests with scripted model responses and a mocked
  OCI backend. They exercise the real Locus tool loop and HTTP routes.

Functions use Google-style docstrings. Importing the examples does not start
the server or create cloud resources.

Run the tests without invoking OCI:

```bash
python -m unittest -v test_examples
```
