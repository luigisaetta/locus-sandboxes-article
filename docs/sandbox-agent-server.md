# `sandbox_agent_server.py`: an agent that shows its work

Demo 1 ran a script that a human wrote. Here, an LLM writes the script. The
model receives six sandbox tools and a request about the expense report, but
not the data. It has to look at the file inside the sandbox, decide what code
to write, upload it, run it (and fix it if it fails), download the file it
produced, and report what the sandbox printed. The whole agent is published
as an HTTP service, with JSON and live-streamed responses.

The model can run on **OCI Generative AI** or directly on **OpenAI**. You
choose with one setting. The sandbox is always on OCI.

The Locus pieces are small:

```python
model  = create_model(MODEL_PROVIDER, MODEL_ID, project_id=..., region=...)
agent  = Agent(model=model, tools=session.tools(), system_prompt=SYSTEM_PROMPT)
server = AgentServer(agent=SandboxAnalysisAgent(...))   # /invoke · /stream · /health
```

`create_model` returns an `OCIResponsesModel` or an `OpenAIModel` (see
[Choosing the model provider](#choosing-the-model-provider)). The `Agent`
line does not change. `session.tools()` is a list of `tool(method)` wrappers around the six
methods of [`SandboxSession`](../sandbox_tools.py). Their type hints and
docstrings become the tool schemas the model reads.

## Prerequisites

- An environment set up with [uv](setup-uv.md) or [Conda](setup-conda.md).
- `REGION` and `PROJECT_ID`, exported or in `.env`, for the sandbox.
- A model configuration for one of the two providers, as described in
  [Choosing the model provider](#choosing-the-model-provider).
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
│         OCI Sandboxes · OCI or OpenAI model          │
╰──────────────────────────────────────────────────────╯

✓ Configuration check passed.
▶ Model provider: oci · sandbox region: eu-frankfurt-1 · OCI authentication: api_key
▶ Starting HTTP server at http://127.0.0.1:8000
```

The server never prints an API key, the project ID or the model ID.

Leave it running and use a second terminal. Check that it is up:

```bash
curl -sS http://127.0.0.1:8000/health
```

Stop it with `Ctrl+C`.

### `/invoke`: one JSON answer

```bash
curl -sS http://127.0.0.1:8000/invoke -H 'Content-Type: application/json' -d '{"prompt":"Summarize the expenses in /workspace/expenses.csv: total per category, the overall total, and the largest single expense. Save the totals per category as /workspace/summary.csv and download it."}'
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

With the supplied `data/expenses.csv`, the answer is a short report like
this one, from a real run with `openai.gpt-oss-120b`:

```text
| Category | Total |
|---|---:|
| Hotel | 5,829.52 |
| Meals | 5,413.20 |
| Office | 1,833.96 |
| Software | 3,230.73 |
| Training | 4,141.59 |
| Travel | 9,878.63 |
| **Overall total** | **30,327.63** |

**Largest single expense:** 1,290.00 — Cloud architecture conference pass
(Training), dated February 17, 2026.
```

`output/summary.csv` now holds the totals per category on your machine. The
wording, the order and the script the model writes vary from run to run.
The numbers do not, because they come from running the script; they match
the ones demo 1 prints.

### `/stream`: watch the agent think

```bash
curl -sS -N http://127.0.0.1:8000/stream -H 'Content-Type: application/json' -H 'Accept: text/event-stream' -d '{"prompt":"Summarize the expenses in /workspace/expenses.csv: total per category, the overall total, and the largest single expense. Save the totals per category as /workspace/summary.csv and download it."}'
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
▶ Uploading /workspace/expenses.csv…
▶ Running sandbox command: head -n 5 /workspace/expenses.csv && wc -l /workspace/expenses.csv
▶ Uploading /workspace/summarize.py…
▶ Running sandbox command: python3 /workspace/summarize.py
▶ Downloading /workspace/summary.csv…
✓ Saved output/summary.csv
▶ Stopping and deleting the sandbox…
✓ Sandbox deleted.
```

The first upload is made by the application, which places the input file in
the sandbox. The second upload is the script the model wrote. The model only
ever sees the first few rows: the totals reach it as the script's output.

## How a request flows

1. `SandboxAnalysisAgent.run` creates a **fresh** `SandboxSession`, model
   client and `Agent` for this request. Requests share no files or memory.
2. The model calls `create_sandbox`. The application creates the sandbox and
   uploads `data/expenses.csv`. The tool returns only the sandbox ID and the
   file path, not the contents.
3. The model calls `run_command` with `head` and `wc -l` to learn the
   columns and the size of the file, without pulling all of it into the
   conversation.
4. It writes a script, uploads it with `upload_file`, and runs it with
   `run_command`. If the script fails, the error comes back as the tool
   result, and the model fixes the script and runs it again.
5. It calls `download_file` for `summary.csv`, then `close_sandbox`, and
   answers from the observed output.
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
| `download_file` | Copy a file from `/workspace` to the local `output/` folder. |
| `close_sandbox` | Stop and delete the sandbox. |

Tools run sequentially (`tool_execution="sequential"`), and the loop is
capped at 16 iterations. Paths outside `/workspace` or containing `..` are
rejected before they reach OCI. `download_file` keeps only the file name, so
the model cannot choose where a file lands on your machine. Each run
overwrites a file of the same name in `output/`.

## Choosing the model provider

`MODEL_PROVIDER` selects who serves the model. Everything else (the agent,
the six tools, the sandbox, the HTTP API) stays the same.

### Option A: `oci` (default)

The model runs on OCI Generative AI, in the same region and project as the
sandbox. There is one set of credentials and everything stays in your
tenancy.

```dotenv
REGION=eu-frankfurt-1
PROJECT_ID=ocid1.generativeaiproject.oc1.eu-frankfurt-1....
MODEL_PROVIDER=oci
MODEL_ID=openai.gpt-oss-120b
```

- Copy the full OCI model ID, including `openai.`, and omit the Locus
  `oci:` prefix. Oracle documents `openai.gpt-oss-120b` for OCI Responses
  in Frankfurt. [OCI model and region availability](https://docs.oracle.com/en-us/iaas/Content/generative-ai/routing-profile-tutorial.htm)
- Authentication uses the `DEFAULT` profile in `~/.oci/config`, the same
  profile the sandbox uses. You don't need an OpenAI key.
- If you leave out `MODEL_PROVIDER`, it defaults to `oci`.

### Option B: `openai`

The model runs directly on OpenAI. The sandbox still runs on OCI, so
`REGION`, `PROJECT_ID` and the OCI profile are still required.

```dotenv
REGION=eu-frankfurt-1
PROJECT_ID=ocid1.generativeaiproject.oc1.eu-frankfurt-1....
MODEL_PROVIDER=openai
MODEL_ID=gpt-6.1-sol
OPENAI_API_KEY=your_openai_api_key
```

- Use `gpt-6.1-sol` exactly as shown. This OpenAI API model ID supports
  tool calling through Responses. [OpenAI model documentation](https://developers.openai.com/api/docs/models/gpt-6.1-sol)
- `OPENAI_API_KEY` is read by the OpenAI client from the environment or
  from `.env`. The demo never prints it. `.env` is ignored by Git.
- **Data flow.** The system prompt, the request and every tool result,
  including the rows the model inspects and the script output, are sent
  to OpenAI and leave your OCI tenancy. Use this option only with data
  you are allowed to share with OpenAI.

### What changes in the code

Only `create_model` in `sandbox_agent_server.py`:

| | `oci` | `openai` |
| --- | --- | --- |
| Locus class | `OCIResponsesModel` | `OpenAIModel` |
| API | OCI Responses | OpenAI Responses (`api="responses"`) |
| State on the provider | none (`store=False`) | none (`store=False`) |
| Credentials | `OCI_AUTH_TYPE`: a profile or a principal | `OPENAI_API_KEY` |
| Cleanup | `await model.aclose()` | `await model.close()` |

Both providers use a Responses API with no stored state, so the agent loop
sees the same behavior. The `close_model` helper hides the one difference
in cleanup.

## Configuration

Every setting is an **environment variable**. When you run locally, `.env`
provides them; a variable you export in the shell takes precedence. In a
container or on Kubernetes, the same variables come from the platform
(ConfigMap and Secret) and no `.env` file is needed. The code is the same in
both places.

| Variable | Default | Purpose |
| --- | --- | --- |
| `REGION` | required | OCI region of the sandbox, and of the model with `oci` |
| `PROJECT_ID` | required | Generative AI project that owns the sandboxes |
| `MODEL_PROVIDER` | `oci` | `oci` or `openai` |
| `MODEL_ID` | required | e.g. `openai.gpt-oss-120b` for OCI or `gpt-6.1-sol` for OpenAI |
| `OPENAI_API_KEY` | none | Secret. Required only with `MODEL_PROVIDER=openai` |
| `OCI_AUTH_TYPE` | `api_key` | `api_key`, `instance_principal`, `resource_principal` or `oke_workload_identity` |
| `OCI_PROFILE` | `DEFAULT` | `~/.oci/config` profile, used only with `api_key` |
| `COMPARTMENT_ID` | none | Required with a principal and `MODEL_PROVIDER=oci` |
| `HOST` | `127.0.0.1` | Bind address. Use `0.0.0.0` in a container |
| `PORT` | `8000` | Listening port |
| `LOCUS_SERVER_API_KEY` | none | Secret. The bearer token clients send. Optional on localhost, **required** for any other `HOST` |

If you set `LOCUS_SERVER_API_KEY`, add
`-H 'Authorization: Bearer YOUR_SERVER_API_KEY'` to `/invoke` and `/stream`.

### OCI authentication

`OCI_AUTH_TYPE` decides how both the sandbox and the OCI model authenticate.
Locus builds the right signer from it, so the code only passes the value on.

| `OCI_AUTH_TYPE` | Where | Credentials |
| --- | --- | --- |
| `api_key` *(default)* | Your laptop | The `OCI_PROFILE` profile and its private key in `~/.oci/config` |
| `instance_principal` | An OCI compute instance, such as an OKE node | The instance, through a dynamic group |
| `resource_principal` | OCI Container Instances or Functions | The resource, through a dynamic group |
| `oke_workload_identity` | An OKE pod | The pod's Kubernetes service account, with no key in the cluster |

A principal has no `~/.oci/config` and no tenancy to derive a compartment
from. That is why `COMPARTMENT_ID` is required when the model runs on OCI.
IAM policies must grant that principal access to the sandboxes and, with
`oci`, to the model. A principal works only inside OCI, so on a laptop keep
`api_key`.

### Running in a container

The same variables, set by the platform instead of `.env`:

```bash
REGION=eu-frankfurt-1
PROJECT_ID=ocid1.generativeaiproject.oc1.eu-frankfurt-1....
COMPARTMENT_ID=ocid1.compartment.oc1....
MODEL_PROVIDER=oci
MODEL_ID=openai.gpt-oss-120b
OCI_AUTH_TYPE=oke_workload_identity
HOST=0.0.0.0
PORT=8000
LOCUS_SERVER_API_KEY=...   # from a Kubernetes Secret or OCI Vault
```

With `HOST=0.0.0.0`, the server refuses to start without
`LOCUS_SERVER_API_KEY`, so an exposed agent always requires a token.

## Change the data, or the task

- **New data, no restart.** Edit [`data/expenses.csv`](../data/expenses.csv),
  keeping the columns `date,category,description,amount`, and send the
  request again. Every run uploads the current file, and the model learns
  the values only through its tools.
- **New question, no restart.** The task is in the request, not in the
  code. Ask something else about the same file, for example: "Total per
  month, and the three largest Meals expenses. Save the monthly totals as
  /workspace/monthly.csv and download it."
- **New way of working.** `SYSTEM_PROMPT` in `sandbox_agent_server.py` sets
  the workflow the agent follows: explore, write a script, run it, download,
  close. Edit it and restart the server.

## Errors

| Symptom | Meaning |
| --- | --- |
| `✗ Missing configuration: …` at startup | A required setting is not set, neither exported nor in `.env`. For example, `OPENAI_API_KEY` with `openai`, or `COMPARTMENT_ID` with a principal. |
| `✗ MODEL_PROVIDER must be 'oci' or 'openai'.` | Typo in `MODEL_PROVIDER`. Upper case is accepted. |
| `✗ OCI_AUTH_TYPE must be one of: …` | Typo in `OCI_AUTH_TYPE`. Upper case is accepted. |
| `✗ HOST=… exposes the agent to the network` | Set `LOCUS_SERVER_API_KEY`, or use `HOST=127.0.0.1`. |
| `Address already in use` | `PORT` is taken (preflight check 15). |
| HTTP 401 or 404 from OpenAI in `message` | `OPENAI_API_KEY` is invalid, or `MODEL_ID` is not available to your OpenAI account. |
| HTTP 401 | `LOCUS_SERVER_API_KEY` is set but the request has no bearer token. |
| `success: false` or a failure explained in `message` | A tool failed (OCI permission, quota, or a script error). The server console shows which step failed. |
