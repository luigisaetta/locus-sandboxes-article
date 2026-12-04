# `sandbox_agent_server.py`: an agent that shows its work

Demo 1 ran a script that a human wrote. Here, an LLM writes the script. The
model receives five sandbox tools and a goal, but not the data. It has to
open the file in the sandbox, decide what code to write, upload it, run it,
and report what the sandbox printed. The whole agent is published as an HTTP
service, with JSON and live-streamed responses.

The Locus pieces are small:

```python
model  = OCIResponsesModel(model=MODEL_ID, region=region, profile="DEFAULT",
                           project_ocid=PROJECT_ID, store=False)
agent  = Agent(model=model, tools=session.tools(), system_prompt=SYSTEM_PROMPT)
server = AgentServer(agent=SandboxAnalysisAgent(...))   # /invoke · /stream · /health
```

`session.tools()` is a list of `tool(method)` wrappers around the five
methods of [`SandboxSession`](../sandbox_tools.py). Their type hints and
docstrings become the tool schemas the model reads.

## Prerequisites

- An environment set up with [uv](setup-uv.md) or [Conda](setup-conda.md).
- `PROJECT_ID`, `REGION`, and `MODEL_ID` in `.env`. Use a raw model ID served
  by OCI Responses in the configured region.
- `python preflight.py` all green, including the model check.

Demo 1 is useful context but not required.

## Usage

Start the server:

```bash
python sandbox_agent_server.py
```

```text
╭──────────────────────────────────────────────────────╮
│           LOCUS · SANDBOX ANALYSIS AGENT             │
│            OCI Responses · HTTP Server               │
╰──────────────────────────────────────────────────────╯

✓ PROJECT_ID is available.
✓ MODEL_ID is available.
✓ REGION is available.
▶ Starting HTTP server at http://127.0.0.1:8000 (region: eu-frankfurt-1)
```

Leave it running and use a second terminal. Check that it is up:

```bash
curl -sS http://127.0.0.1:8000/health
```

Stop it with `Ctrl+C`.

### `/invoke`: one JSON answer

```bash
curl -sS http://127.0.0.1:8000/invoke -H 'Content-Type: application/json' -d '{"prompt":"Analyze /workspace/numbers.txt in the sandbox and calculate the sum of the numbers it contains. Report the values you read and include the Python execution output as evidence."}'
```

The request blocks until the run is complete and the sandbox is deleted.
The response contains:

| Field | Meaning |
| --- | --- |
| `message` | The agent's final answer. |
| `success` | `true` if the run finished normally. |
| `stop_reason` | Why the loop stopped: `complete` is normal; `max_iterations` or `error` mean `success: false`. |
| `iterations`, `tool_calls` | How many model turns and tool calls the run took. |
| `duration_ms` | Wall-clock time, rounded to whole milliseconds by a small middleware in this demo. |

With the supplied `data/numbers.txt`, the answer reports the values 10, 20
and 30 and quotes the evidence:

```text
Sum calculated inside the sandbox: 60
```

The wording, and the script the model writes, vary from run to run. The
number does not, because it comes from running the script.

### `/stream`: watch the agent think

```bash
curl -sS -N http://127.0.0.1:8000/stream -H 'Content-Type: application/json' -H 'Accept: text/event-stream' -d '{"prompt":"Analyze /workspace/numbers.txt in the sandbox and calculate the sum of the numbers it contains. Report the values you read and include the Python execution output as evidence."}'
```

The response uses Server-Sent Events. Each `data:` line is one JSON event:
a tool call, its result, model output, and finally the answer. The stream
ends with `data: [DONE]`. `-N` disables curl's buffering so events appear
as they happen. Each `/stream` request is a new, independent run.

### Server console

While a request runs, the server terminal logs every sandbox operation the
model triggers. A typical sequence:

```text
▶ Creating sandbox in eu-frankfurt-1…
▶ Uploading /workspace/numbers.txt…
▶ Reading /workspace/numbers.txt…
▶ Running sandbox command: ls -l /workspace/numbers.txt
▶ Uploading /workspace/calculate.py…
▶ Running sandbox command: python3 /workspace/calculate.py
▶ Stopping and deleting the sandbox…
✓ Sandbox deleted.
```

The first upload is made by the application, which places the input file in
the sandbox. The second upload is the script the model wrote.

## How a request flows

1. `SandboxAnalysisAgent.run` creates a **fresh** `SandboxSession`, model
   client and `Agent` for this request. Requests share no files or memory.
2. The model calls `create_sandbox`. The application creates the sandbox and
   uploads `data/numbers.txt`. The tool returns only the sandbox ID and the
   file path, not the contents.
3. The model calls `read_file` and `run_command` to inspect the input.
4. It writes `calculate.py`, uploads it with `upload_file`, and runs it with
   `run_command`.
5. It calls `close_sandbox` and answers from the observed output.
6. A `finally` block closes the sandbox again, which does nothing if it is
   already closed, and closes the model client. Only then is the final event
   released to the HTTP client. A crashed or forgetful model cannot leave a
   sandbox behind.

| Tool | Purpose |
| --- | --- |
| `create_sandbox` | Create the sandbox and upload the application-provided input. |
| `read_file` | Read a text file under `/workspace`. |
| `upload_file` | Write a text file under `/workspace`, such as the generated script. |
| `run_command` | Run a shell command in the sandbox, with a 30-second timeout. |
| `close_sandbox` | Stop and delete the sandbox. |

Tools run sequentially (`tool_execution="sequential"`), and the loop is
capped at 16 iterations. Paths outside `/workspace` or containing `..` are
rejected before they reach OCI.

## Configuration

| Setting | Where | Default |
| --- | --- | --- |
| `PROJECT_ID` | `.env` | required |
| `MODEL_ID` | `.env` | required |
| `LOCUS_SERVER_API_KEY` | `.env` | unset: no token needed on localhost |
| `REGION` | `.env` | required |
| OCI profile | Code | `DEFAULT` |
| Host and port | `main()` | `127.0.0.1:8000` |

If you set `LOCUS_SERVER_API_KEY`, add
`-H 'Authorization: Bearer YOUR_SERVER_API_KEY'` to `/invoke` and `/stream`.

## Change the data, or the task

- **New data, no restart.** Edit [`data/numbers.txt`](../data/numbers.txt),
  one integer per line, and send the request again. Every run uploads the
  current file, and the model learns the values only through its tools.
- **New task.** Edit `SYSTEM_PROMPT` in `sandbox_agent_server.py`, for
  example to ask for the average or the maximum, and restart the server.

## Errors

| Symptom | Meaning |
| --- | --- |
| `✗ Missing configuration in .env: …` at startup | `PROJECT_ID` or `MODEL_ID` is empty. |
| `Address already in use` | Port 8000 is taken (preflight check 10). |
| HTTP 401 | `LOCUS_SERVER_API_KEY` is set but the request has no bearer token. |
| `success: false` or a failure explained in `message` | A tool failed (OCI permission, quota, or a script error). The server console shows which step failed. |
