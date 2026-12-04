# Setup with uv

This guide prepares a local environment for both demos using
[uv](https://docs.astral.sh/uv/). For Conda, use the
[alternative setup guide](setup-conda.md).

## 1. Prerequisites

Clone or download this repository from GitHub, then open a terminal in its
root directory. The commands in this guide use a Bash-compatible shell on
macOS or Linux.

You need:

- An OCI tenancy with access to OCI Generative AI Sandboxes and capacity to
  create a sandbox in the region you set in `REGION`.
- An OCI Generative AI project OCID for `PROJECT_ID`.
- For demo 2, a model from **one** of two providers:
  - `oci` (default): the ID of a model supported by **OCI Responses** in that
    same region;
  - `openai`: an OpenAI model ID and an **OpenAI API key**.
- An OCI user with API-key credentials and permissions to create, use, and
  delete sandboxes in that project, and, with `oci`, to invoke the chosen
  model.
- Network access to OCI endpoints and the Python package index; `curl` for
  the HTTP requests.

The repository uses Python 3.11 or newer; this guide selects Python 3.11.
Your OCI administrator may need to enable service access or configure the
required IAM policies. See the [Locus OCI sandbox guide](https://locusagents.ai/harness/oci-sandbox/)
and [OCI model guide](https://locusagents.ai/how-to/oci-models/) for provider details.

## 2. Create and activate the Python environment

Install uv using its [official installation instructions](https://docs.astral.sh/uv/getting-started/installation/)
if it is not already available. From the repository root:

```bash
uv --version
uv python install 3.11
uv venv --python 3.11 .venv
source .venv/bin/activate
uv pip install --python .venv/bin/python -r requirements.txt
uv pip install --python .venv/bin/python -r requirements-dev.txt
```

The explicit interpreter path ensures installation targets this repository's
`.venv`. `requirements.txt` includes `python-dotenv` and Locus with its `oci`,
`oci-sandbox`, and `server` extras. These install the OCI provider, sandbox
support, and HTTP server dependencies.

`requirements-dev.txt` installs Black, Pylint and pytest in the same virtual environment.
Run the checks from the repository root before finishing a Python change. Fix any
reported issues and rerun the checks.

```bash
python -m black *.py tests/*.py
python -m pylint *.py tests/*.py
python -m pytest
```

This repository uses a requirements file. It does not need `uv init`,
`uv add`, or `uv sync`. The commands follow uv's documentation for
[environments](https://docs.astral.sh/uv/pip/environments/) and
[requirements installation](https://docs.astral.sh/uv/pip/packages/).

## 3. Configure OCI authentication

Both demos explicitly use the `DEFAULT` profile in `~/.oci/config`.
Register an API public key for your OCI user and keep the matching private
key on your machine, following Oracle's
[API-key setup](https://docs.oracle.com/en-us/iaas/Content/Identity/Tasks/managingcredentials.htm)
and [SDK configuration documentation](https://docs.oracle.com/en-us/iaas/Content/API/Concepts/sdkconfig.htm).

A typical API-key profile has this structure; replace every placeholder
with your own value and set `key_file` to your private key's actual path:

```ini
[DEFAULT]
user=ocid1.user.oc1..YOUR_USER_OCID
fingerprint=YOUR_API_KEY_FINGERPRINT
key_file=/absolute/path/to/your/oci_api_key.pem
tenancy=ocid1.tenancy.oc1..YOUR_TENANCY_OCID
region=eu-frankfurt-1
```

This file lives outside the repository and provides authentication. The
demos select the target region using `REGION` (set in `.env`).

## 4. Configure the demos

For a first-time setup, copy the template from the repository root:

```bash
cp .env.example .env
```

If `.env` already exists, edit it instead of overwriting it. The file has
two parts: the OCI settings that the sandbox always needs, and the model
settings for demo 2, where you pick **one** provider.

**Always (sandbox, both demos):**

```dotenv
REGION=eu-frankfurt-1
PROJECT_ID=ocid1.generativeaiproject.oc1...
```

**Demo 2, option A: model on OCI (default).**

```dotenv
MODEL_PROVIDER=oci
MODEL_ID=openai.gpt-oss-120b
```

**Demo 2, option B: model on OpenAI.**

```dotenv
MODEL_PROVIDER=openai
MODEL_ID=gpt-6.1-sol
OPENAI_API_KEY=your_openai_api_key
```

| Setting | Required for | Meaning |
| --- | --- | --- |
| `REGION` | Both demos | OCI region that hosts the Generative AI project and the sandbox. |
| `PROJECT_ID` | Both demos | Generative AI project OCID used to create the sandbox. |
| `MODEL_PROVIDER` | Demo 2 | `oci` (default) or `openai`: who serves the model. |
| `MODEL_ID` | Demo 2 | Copy the ID for your provider. Keep the `openai.` part of the OCI ID and omit Locus prefixes (`oci:` or `openai:`). |
| `OPENAI_API_KEY` | Demo 2, `openai` only | OpenAI API key. Never printed by the demos. |
| `LOCUS_SERVER_API_KEY` | Optional | Bearer token required by the HTTP server when set. |

Set your project OCID and, for direct OpenAI, your API key. The OCI model
example is available through OCI Responses in the Frankfurt region shown
above. With `oci`, authentication uses your OCI profile
for both the sandbox and the model, and no OpenAI key is needed. With
`openai`, the sandbox still uses your OCI profile and the model uses
`OPENAI_API_KEY`. In that case, prompts and tool results, including the
input file, are sent to OpenAI. For details, see
[Choosing the model provider](sandbox-agent-server.md#choosing-the-model-provider).

Every setting is an environment variable, and `.env` only fills in the ones
you have not exported. A variable exported in your shell takes precedence over
`.env`; if an edit seems ignored, check `env | grep NAME`. The OCI
authentication, server address and token settings (`OCI_AUTH_TYPE`, `HOST`,
`PORT`, `LOCUS_SERVER_API_KEY`) have defaults that suit a laptop. They are
listed, commented out, in `.env.example`. See
[Configuration](sandbox-agent-server.md#configuration) for the full list and for
running in a container.

`.env` is ignored by Git; `.env.example` contains placeholders for publication.
The server binds to `127.0.0.1:8000`. To require a token, add this to `.env`
before starting it:

```dotenv
LOCUS_SERVER_API_KEY=your_chosen_server_token
```

Then add `-H 'Authorization: Bearer YOUR_SERVER_API_KEY'` to the
[`/invoke` and `/stream` requests](sandbox-agent-server.md#usage), replacing the placeholder with your token.

## 5. Run the preflight check

With the environment activated, run:

```bash
python preflight.py
```

It checks every prerequisite one at a time: the Python version, packages,
the settings and `REGION`, the OCI profile and its key, `HOST` and `PORT`, OCI authentication,
the Generative AI project, sandbox permissions, and finally one short call
to `MODEL_ID` through the provider you chose. Each item gets a green ✓ or a red ✗
with a hint. It never creates a sandbox. Use `--skip-model` to avoid the
model call, or `--offline` to run only the local checks. See the
[preflight guide](preflight.md) for the full list and common fixes.

You can also run the offline test suite. It uses a scripted model and a
mocked sandbox, so it needs no OCI access:

```bash
python -m pytest
```

To check demo 1 end to end on OCI, run the live test. It creates and
deletes one sandbox and takes under a minute:

```bash
python -m pytest -m live
```

## 6. Run the demos

- [Demo 1: `sandbox_basics.py`](sandbox-basics.md): direct sandbox operations, no LLM.
- [Demo 2: `sandbox_agent_server.py`](sandbox-agent-server.md): the agent as an HTTP service.

Run the Python commands in the activated environment. In a new terminal,
reactivate it with:

```bash
source .venv/bin/activate
```

When finished, run `deactivate`. The environment directory is ignored by Git.
