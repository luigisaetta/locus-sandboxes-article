# Setup with Conda

This guide prepares a local environment for both demos using Conda.
For uv, use the [alternative setup guide](setup-uv.md).

## 1. Prerequisites

Clone or download this repository from GitHub, then open a terminal in its
root directory. The commands in this guide use a Bash-compatible shell on
macOS or Linux.

You need:

- An OCI tenancy with access to OCI Generative AI Sandboxes in Frankfurt
  (`eu-frankfurt-1`) and capacity to create a sandbox.
- An OCI Generative AI project OCID for `PROJECT_ID`.
- For demo 2, access to a model supported by **OCI Responses** in Frankfurt
  and its model ID. A model available through another transport or region
  is not sufficient.
- An OCI user with API-key credentials and permissions to create, use, and
  delete sandboxes in that project, and to invoke the chosen model.
- Network access to OCI endpoints and the Python package index; `curl` for
  the HTTP requests.

The repository uses Python 3.11 or newer; this guide selects Python 3.11.
Your OCI administrator may need to enable service access or configure the
required IAM policies. See the [Locus OCI sandbox guide](https://locusagents.ai/harness/oci-sandbox/)
and [OCI model guide](https://locusagents.ai/how-to/oci-models/) for provider details.

## 2. Create and activate the Python environment

Install [Miniconda](https://docs.conda.io/projects/miniconda/en/latest/)
or use an existing Conda installation. From the repository root:

```bash
conda --version
conda create --name locus-sandboxes python=3.11 pip
conda activate locus-sandboxes
python -m pip install -r requirements.txt
```

If `conda activate` is unavailable, initialize Conda for your shell following
its installation instructions, reopen the terminal, and activate the environment.
You do not need an additional `.venv` for this setup.

Use `python -m pip` after activation so dependencies are installed into the
selected Conda environment. `requirements.txt` includes `python-dotenv` and
Locus with its `oci`, `oci-sandbox`, and `server` extras, including the OCI and
HTTP server dependencies.

The environment commands follow Conda's documentation for
[creating environments](https://docs.conda.io/projects/conda/en/stable/commands/create.html)
and [managing Python](https://docs.conda.io/projects/conda/en/stable/user-guide/tasks/manage-python.html).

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

This file lives outside the repository. The demos use Frankfurt
explicitly for the sandbox and, in demo 2, the model.

## 4. Configure the demos

For a first-time setup, copy the template from the repository root:

```bash
cp .env.example .env
```

If `.env` already exists, edit it instead of overwriting it. Set:

```dotenv
PROJECT_ID=ocid1.generativeaiproject.oc1...
MODEL_ID=your_oci_responses_model_id
```

| Setting | Required for | Meaning |
| --- | --- | --- |
| `PROJECT_ID` | Both demos | Actual Generative AI project OCID used to create the sandbox. |
| `MODEL_ID` | Demo 2 | Raw OCI Responses model ID available to your tenancy in Frankfurt. |
| `LOCUS_SERVER_API_KEY` | Optional | Bearer token required by the HTTP server when set. |

Replace the sample values. Pass the raw model ID to `MODEL_ID`, without
adding the Locus `oci:` provider prefix. Authentication uses your OCI profile;
an OpenAI API key is not needed for this transport.

The code does not read a `REGION` setting from `.env`: it explicitly uses
`eu-frankfurt-1` (FRA). Existing process environment variables take precedence
over `.env` values. If an edit seems ineffective, check whether you previously
exported the same variable in your shell.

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
`.env`, the `DEFAULT` profile and its key, port 8000, OCI authentication,
the Generative AI project, sandbox permissions, and finally one short call
to `MODEL_ID` through OCI Responses. Each item gets a green ✓ or a red ✗
with a hint. It never creates a sandbox. Use `--skip-model` to avoid the
model call, or `--offline` to run only the local checks. See the
[preflight guide](preflight.md) for the full list and common fixes.

You can also run the offline test suite. It uses a scripted model and a
mocked sandbox, so it needs no OCI access:

```bash
python -m unittest -v test_demos
```

## 6. Run the demos

- [Demo 1: `sandbox_basics.py`](sandbox-basics.md): direct sandbox operations, no LLM.
- [Demo 2: `sandbox_agent_server.py`](sandbox-agent-server.md): the agent as an HTTP service.

Run the Python commands in the activated environment. In a new terminal,
reactivate it with:

```bash
conda activate locus-sandboxes
```

When finished, run `conda deactivate`.
