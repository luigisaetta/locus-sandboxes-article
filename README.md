# Locus sandbox examples

How do you move from running code in a cloud sandbox to letting an AI agent
use that sandbox through tools? This repository shows both approaches with
[Oracle Locus](https://github.com/oracle/locus) and OCI Generative AI Sandboxes,
using a small file analysis task that is easy to follow and modify.

The first example walks through the sandbox API directly. The second exposes
a tool-using agent over HTTP: an OCI Responses model inspects an input file,
writes a Python script, executes it remotely, and reports the observed result.
The input values and expected answer are absent from the agent's prompts;
reading the file and running code are part of the task.

Use these examples to learn how to:

- Create an OCI sandbox, transfer files, and execute commands with Locus.
- Wrap sandbox operations as tools for an agent using OCI Responses.
- Expose the agent through Locus `AgentServer`, with JSON and streamed events.
- Manage a separate sandbox lifecycle for each request and test the integration offline.

## Setup

Choose one guide before running the examples. Each covers Python dependencies,
OCI prerequisites and credentials, `.env` configuration, and local checks:

- [Setup with uv](docs/setup-uv.md)
- [Setup with Conda](docs/setup-conda.md)

Both examples use Frankfurt (`eu-frankfurt-1`, FRA) and the OCI `DEFAULT`
profile. The code runs locally; sandbox operations and model inference run
in your OCI tenancy. Running the examples uses OCI resources.

The commands below assume you are in the repository root with your chosen
Python environment activated.

## Example 1: direct sandbox operations

[`example01.py`](example01.py) demonstrates the sandbox API without an LLM.
The Python program performs each operation explicitly:

1. Validate `PROJECT_ID` and create a Python 3.11 sandbox.
2. Create a local `numbers.txt`, upload it, and read it back from `/workspace`.
3. Run `ls -l /workspace/numbers.txt` inside the sandbox.
4. Upload a predefined `calculate.py` script and execute it remotely.
5. Stop and delete the sandbox in a `finally` block.

Run it with:

```bash
python example01.py
```

The terminal shows a banner, configuration confirmation, a message before each
sandbox operation, and command output. The supplied numbers are `10`, `20`,
and `30`, so the calculation prints:

```text
Sum calculated inside the sandbox: 60
```

This example creates its input in code. The second example reads its input
from a separate file and asks the model to write the calculation script.

## Example 2: a sandbox analysis agent over HTTP

[`example02.py`](example02.py) combines a Locus `Agent`, an `OCIResponsesModel`,
and an `AgentServer`. The model uses `MODEL_ID` from `.env` through the OCI
Responses transport, with `store=False`. Both inference and the sandbox use FRA.
You can run this example independently of the first one.

### How the agent works

Each HTTP invocation creates a fresh agent and sandbox session. The agent's
system prompt describes the workflow, while the HTTP request supplies the
analysis goal:

1. The agent calls `create_sandbox`. The application creates the sandbox and
   uploads [`data/numbers.txt`](data/numbers.txt) to `/workspace/numbers.txt`.
   The tool returns the sandbox ID and file path, without revealing the data.
2. The agent uses `read_file` and `run_command` to inspect the remote input.
3. It writes a Python script and sends it to `/workspace/calculate.py` using
   `upload_file`.
4. It executes the script in the sandbox with `run_command` and uses the
   observed output in its answer.
5. It calls `close_sandbox`. Application cleanup also attempts to close any
   remaining sandbox before the final response is returned.

The tools are ordinary methods on
[`SandboxSession`](sandbox_tools.py), exposed to Locus with `tool()`:

| Tool | Purpose |
| --- | --- |
| `create_sandbox` | Create the sandbox and upload the application-provided input. |
| `read_file` | Read a text file from `/workspace`. |
| `upload_file` | Write a text file, including the agent-generated Python script. |
| `run_command` | Execute a command inside the sandbox with a 30-second timeout. |
| `close_sandbox` | Stop and delete the sandbox. |

Tools execute sequentially within a request. Separate requests do not reuse
files or conversation state. The sandbox is configured with a one-hour
expiration, and cleanup closes the model client as well.

### Start the server

```bash
python example02.py
```

The server listens at `http://127.0.0.1:8000`. Leave it running and use a second
terminal for the requests below. You can check that it is listening with:

```bash
curl -sS http://127.0.0.1:8000/health
```

### Get the result as JSON

```bash
curl -sS http://127.0.0.1:8000/invoke \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"Analyze /workspace/numbers.txt in the sandbox and calculate the sum of the numbers it contains. Report the values you read and include the Python execution output as evidence."}'
```

`/invoke` waits for the run and returns JSON containing `message`, `success`,
`stop_reason`, and execution statistics. `duration_ms` is rounded to an integer
number of milliseconds. With the supplied input file, the agent should report
`60`, supported by the script output:

```text
Sum calculated inside the sandbox: 60
```

The wording of the answer and the generated script can vary between runs.

### Follow the run as a stream

```bash
curl -sS -N http://127.0.0.1:8000/stream \
  -H 'Content-Type: application/json' \
  -H 'Accept: text/event-stream' \
  -d '{"prompt":"Analyze /workspace/numbers.txt in the sandbox and calculate the sum of the numbers it contains. Report the values you read and include the Python execution output as evidence."}'
```

`-N` disables curl buffering so events appear as they arrive. `/stream` returns
Server-Sent Events, including tool calls, tool results, and the final answer.
Each event is a `data:` line containing JSON; `data: [DONE]` ends the stream.
This starts a new analysis run, rather than following an earlier `/invoke` request.

The demo listens on localhost and allows requests without a token by default.
If you configured `LOCUS_SERVER_API_KEY` using your setup guide, add
`-H 'Authorization: Bearer YOUR_SERVER_API_KEY'` to `/invoke` and `/stream`.

### Try different input

Edit [`data/numbers.txt`](data/numbers.txt), keeping one integer per line, then
send the same request again. No prompt change or server restart is needed:
the next sandbox creation uploads the current file. The model learns the new
values only from its tool results.

To change the analysis task itself, update `SYSTEM_PROMPT` in `example02.py`
and restart the server; it currently defines the file-summing workflow.

## Code and tests

| File | Contents |
| --- | --- |
| [`example01.py`](example01.py) | Direct sandbox walkthrough and predefined calculation script. |
| [`example02.py`](example02.py) | Configuration, agent orchestration, HTTP server, and duration formatting. |
| [`sandbox_tools.py`](sandbox_tools.py) | Sandbox state, operations, and Locus tool registration. |
| [`data/numbers.txt`](data/numbers.txt) | Input uploaded by the application for example 2. |
| [`test_examples.py`](test_examples.py) | Offline tests using a scripted model and mocked OCI backend. |

Functions use Google-style docstrings. Importing the examples does not start
the server or create cloud resources. Run the tests without invoking OCI:

```bash
python -m unittest -v test_examples
```

## References

- [Oracle Locus](https://github.com/oracle/locus)
- [OCI models in Locus](https://locusagents.ai/how-to/oci-models/)
- [OCI sandbox backend](https://locusagents.ai/harness/oci-sandbox/)
- [Locus AgentServer](https://locusagents.ai/concepts/server/)

## License

This repository is licensed under the [MIT License](LICENSE).
Dependencies retain their respective licenses.
