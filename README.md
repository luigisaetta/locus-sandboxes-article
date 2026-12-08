# Give your agent a computer: OCI Locus + OCI Sandboxes

![An expense CSV passes through a Linux sandbox and emerges as a summary report](images/oci-sandbox-hero.png)

> Give an agent a CSV of expenses and ask it to calculate the totals.
> In a temporary Linux sandbox, the agent opens the file and writes and runs
> a Python script to compute the totals. It downloads the summary as a CSV
> and deletes the sandbox.

This repository is the companion code for an article about two things:

- **[OCI Locus](https://locusagents.ai/)**, Oracle's Python framework
  for building agents: models, tools, the agent loop and an HTTP server in one
  SDK.
- **[OCI Generative AI Sandboxes](https://docs.oracle.com/en-us/iaas/Content/generative-ai/sandboxes.htm)**: short-lived, isolated Linux runtimes
  where an agent can run code it wrote, without touching your laptop or
  your servers.

The point of the article is how little code it takes to bring the two
together. With Locus, creating a sandbox, uploading a file, running a command
and deleting the sandbox each take **one line**. Turning those lines into
tools an LLM can call takes **one more line per tool**. Publishing the agent
as an HTTP service with streaming takes **one class**.

## The two demos

There is nothing to write. The code is ready: you run it, watch what happens
in the terminal, and then read the source, which is short enough to read
in one sitting. The second demo goes one step further than the first:

| | Demo | What it shows | LLM? |
| --- | --- | --- | --- |
| 1 | [`sandbox_basics.py`](sandbox_basics.py) | The raw sandbox API through Locus: create, upload, run, download, delete. | No |
| 2 | [`sandbox_agent_server.py`](sandbox_agent_server.py) | An agent that uses the sandbox as tools, served over HTTP with JSON and streaming responses. | Yes |

Both solve the same everyday task: **summarize an expense report**. The
input is [`data/expenses.csv`](data/expenses.csv), 200 made-up expenses.
The output is the total per category, the overall total and the largest
single expense, plus a `summary.csv` file brought back to your machine. The
task takes one sentence to explain, so the article can focus on Locus and
the sandbox.

In demo 2 the data never appears in the prompt. The agent looks at the
file's first rows inside the sandbox, writes a Python script, runs it there,
and downloads the result. Every number it reports comes from that run.

```text
 your laptop                          the model: MODEL_PROVIDER
┌──────────────────────┐            ┌───────────────────────────────┐
│ sandbox_agent_server │  HTTPS     │  oci    → OCI Responses       │
│  ├─ Locus Agent  ────┼──────────► │  openai → OpenAI Responses    │
│  │                   │            └───────────────────────────────┘
│  │                   │              the sandbox: OCI · REGION
│  ├─ 6 sandbox tools ─┼──────────► ┌───────────────────────────────┐
│  └─ AgentServer      │            │  OCI Sandbox  /workspace      │
└──────────▲───────────┘            │  expenses.csv → summary.csv   │
           │ curl /invoke · /stream └───────────────────────────────┘
```

The code runs locally and the sandbox always runs in your OCI tenancy.
The model, which only matters for demo 2, runs on the provider you choose:

| `MODEL_PROVIDER` | `MODEL_ID` example | Where the model runs | Model credentials |
| --- | --- | --- | --- |
| `oci` *(default)* | `openai.gpt-oss-120b` | OCI Generative AI, in `REGION` | OCI profile `DEFAULT` |
| `openai` | `gpt-6.1-sol` | OpenAI, directly | `OPENAI_API_KEY` |

Set one `MODEL_PROVIDER` and `MODEL_ID` pair in `.env`. Copy the model ID
exactly as shown. The `openai.` part belongs to the OCI model ID. Omit Locus
prefixes such as `oci:` and `openai:`. See the full
[configuration examples](docs/sandbox-agent-server.md#choosing-the-model-provider).

## What Locus does for you

OCI Sandboxes are accessed through the OCI SDK's `GenerativeAiSandboxClient`.
Using it directly is entirely possible, but there is a lot of plumbing to
handle. This is what `locus.harness.OCISandboxBackend` takes care of, so
that the demos don't have to:

| Without Locus you would… | With Locus |
| --- | --- |
| Build `CreateSandboxDetails`, convert the ISO 8601 lifetime to minutes, then poll `get_sandbox` until it is `RUNNING`, and clean up yourself if that fails. | `OCISandboxBackend.create(project_id, region=..., expiration="PT1H")` returns a running sandbox, or deletes it before raising. |
| Run commands through a streaming API and reassemble stdout and stderr from NDJSON events in sequence order. | `backend.exec(cmd, timeout=30)` returns output, exit code and a `timed_out` flag. |
| Discover that the service timeout does not end a runaway command, and that output above about 1 MB disappears. | Every command runs under `timeout` inside the sandbox, and its output is capped, keeping both the head and the tail. |
| Base64-encode a SHA-256 of each upload and split large files into chunks. | `backend.write_bytes(path, data)` and `backend.read_bytes(path)`. |
| Stop the sandbox, wait for `STOPPED`, delete it, and accept a 404 if it is already gone. | `backend.close()`. |
| Wire up API-key, session-token or principal authentication. | `profile="DEFAULT"` (or `auth_type=...`). |

At the agent level, Locus also handles:

- **Tools from plain methods.** `tool(session.run_command)` turns a typed
  Python method into a tool. The model reads its signature and docstring
  as the tool description, so the docstring is the documentation.
- **One agent, any model.** `OCIResponsesModel` calls OCI Responses with
  your OCI profile. `OpenAIModel` calls OpenAI with an API key. The `Agent`
  takes either one, so the provider is a configuration choice and not a
  rewrite.
- **A production-shaped server.** `AgentServer` exposes `/invoke` (JSON),
  `/stream` (Server-Sent Events) and `/health`, with optional bearer-token
  authentication.
- **Offline testing.** `locus.testing.ScriptedModel` replays tool calls so
  the whole agent loop runs in unit tests without any cloud call.

## Quick start

**1. Set up the environment.** Follow one guide. Each covers the Python
environment, the OCI API key and `.env`:

- [Setup with uv](docs/setup-uv.md)
- [Setup with Conda](docs/setup-conda.md)

Set `REGION` in `.env` to the OCI region that hosts your Generative AI project.
For demo 2, also choose the model provider: `oci` (default) or `openai`.
Every setting is an environment variable: `.env` fills in the ones you have
not exported, and a container sets them directly, with no `.env` file. See
[Configuration](docs/sandbox-agent-server.md#configuration).

**2. Check every prerequisite, one at a time.**

```bash
python preflight.py
```

You get a numbered list with a green ✓ or a red ✗ for each item, and a hint
for every failure. → [Preflight guide](docs/preflight.md)

**3. Run demo 1: the sandbox, by hand.**

```bash
python sandbox_basics.py
```

The demo prints the totals per category, ending with `TOTAL 30327.63`, and
saves `output/summary.csv`.
→ [Demo 1 guide](docs/sandbox-basics.md)

**4. Run demo 2: the agent, as a service.**

```bash
python sandbox_agent_server.py
```

Then, in a second terminal:

```bash
# -N disables curl's output buffering so each Server-Sent Event appears as it arrives.
# The JSON data: lines show the agent's tool calls and results as it opens the
# sandbox, analyzes the expenses and downloads the report to output/summary.csv.
# The stream also carries the agent's answer and ends with data: [DONE].
curl -sS -N http://127.0.0.1:8000/stream \
  -H 'Content-Type: application/json' \
  -H 'Accept: text/event-stream' \
  -d '{"prompt":"Summarize the expenses in /workspace/expenses.csv: total per category, the overall total, and the largest single expense. Save the totals per category as /workspace/summary.csv and download it."}'
```

→ [Demo 2 guide](docs/sandbox-agent-server.md): JSON and streaming
output, the six tools, and how to change the data or the question.

## Repository map

| Path | Contents |
| --- | --- |
| [`demo_config.py`](demo_config.py) | Reads the settings from environment variables (filled from `.env` locally) and validates them for each demo. |
| [`preflight.py`](preflight.py) | Checks prerequisites one at a time: Python, packages, settings, OCI authentication, project, sandbox permissions, model. |
| [`sandbox_basics.py`](sandbox_basics.py) | Demo 1: direct sandbox operations with a hand-written calculation script. |
| [`sandbox_agent_server.py`](sandbox_agent_server.py) | Demo 2: model provider switch (`oci` or `openai`), agent lifecycle per request, `AgentServer`. |
| [`sandbox_tools.py`](sandbox_tools.py) | `SandboxSession`: one sandbox per run, its operations exposed as Locus tools, `/workspace` path guard. |
| [`data/expenses.csv`](data/expenses.csv) | The expense report uploaded to the sandbox by both demos. Edit it freely. |
| `output/` | Created by the demos: files downloaded from the sandbox, such as `summary.csv`. Ignored by Git. |
| [`tests/`](tests/) | pytest suite: offline tests (scripted model, mocked OCI backend, real Locus tool loop and HTTP server) and one opt-in live test. |
| [`pyproject.toml`](pyproject.toml) | pytest configuration: test paths, asyncio mode, the `live` marker. |
| [`docs/`](docs/) | Setup guides and one guide per script. |

## Tests

The tests run the real Locus agent loop and HTTP server, with a scripted
model and a mocked sandbox, so they need no OCI access and cost nothing:

```bash
python -m pytest
```

They check that the sandbox is always deleted, including when the model
fails or forgets to close it. They also check that the input values never
leak into the prompt, that paths outside `/workspace` are rejected, and
how settings are read and validated. Each test starts from an empty
configuration, so your shell variables and `.env` never change the result.

One live test runs demo 1 for real: it creates a sandbox in your tenancy,
compares its total with one computed locally and deletes the sandbox. It is
excluded by default:

```bash
python -m pytest -m live
```

## Formatting and linting

The setup guides install Black, Pylint and pytest from [`requirements-dev.txt`](requirements-dev.txt).
With your project environment active, format and lint the demo modules and the tests from the repository root:

```bash
python -m black *.py tests/*.py
python -m pylint *.py tests/*.py
```

## References

- [Oracle Locus documentation](https://locusagents.ai/) ·
  [source on GitHub](https://github.com/oracle/locus)
- [OCI Generative AI Sandboxes documentation](https://docs.oracle.com/en-us/iaas/Content/generative-ai/sandboxes.htm) ·
  [regions](https://docs.oracle.com/en-us/iaas/Content/generative-ai/sandbox-regions.htm)
- [OCI sandbox backend in Locus](https://locusagents.ai/harness/oci-sandbox/)
- [OCI models in Locus](https://locusagents.ai/how-to/oci-models/)
- [Locus AgentServer](https://locusagents.ai/concepts/server/)

## License

[MIT](LICENSE). Dependencies keep their own licenses.
