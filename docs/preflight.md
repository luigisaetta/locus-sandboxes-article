# `preflight.py`: know it will work before you spend a cent

Nothing kills a demo faster than a stack trace three minutes in, when an
expired API key or a typo in an OCID finally surfaces. `preflight.py` checks
every prerequisite of both demos **one at a time** and shows a green ✓ or a
red ✗ for each, with a fix for every ✗.

It never creates a sandbox, and it never prints your project ID, model ID or API key.
It reads the settings the same way the demos do: exported environment
variables first, then `.env`. It adapts to the model provider (`oci` or
`openai`) and to the OCI authentication (`api_key` or a principal) you chose.

## Usage

From the repository root, with your Python environment activated:

```bash
python preflight.py
```

| Option | Effect |
| --- | --- |
| *(none)* | All 21 checks, including read-only OCI calls and one short model call to the chosen provider. |
| `--skip-model` | Everything except the model call, so there is no inference cost. |
| `--offline` | Local checks only (1–17). No network access, suitable for a plane or for CI. |

The exit code is `0` when every executed check passed and `1` otherwise, so
you can chain it: `python preflight.py && python sandbox_basics.py`.

## What it checks

| # | Check | Passes when |
| --- | --- | --- |
| 1 | Python version | Python is 3.11 or newer. |
| 2 | Locus SDK installed | `locus-sdk` 6.x is installed. |
| 3 | OCI SDK with Sandboxes support | `oci` is 2.189.0 or newer, the first version with `generative_ai_sandbox`. |
| 4 | Demo dependencies importable | The Locus harness, the OCI and OpenAI model providers, `AgentServer` and `python-dotenv` all import. |
| 5 | Configuration source | Always passes. It says whether `.env` was loaded or only exported variables are used, as in a container. |
| 6 | `REGION` | A nonblank target OCI region is set. |
| 7 | `PROJECT_ID` | It is set, is not the placeholder, and looks like `ocid1.generativeaiproject...`. |
| 8 | `MODEL_PROVIDER` | It is `oci` or `openai`. If it is missing, `oci` is used. |
| 9 | `MODEL_ID` | It is set to a model ID such as `openai.gpt-oss-120b` for OCI or `gpt-6.1-sol` for OpenAI. The check rejects placeholders and Locus prefixes (`oci:` or `openai:`). |
| 10 | `OPENAI_API_KEY` | With `openai`: it is set and is not the placeholder. With `oci`: *not needed*. |
| 11 | `OCI_AUTH_TYPE` | It is `api_key` (default), `instance_principal`, `resource_principal` or `oke_workload_identity`. |
| 12 | `COMPARTMENT_ID` | With a principal and `oci`: it is a compartment or tenancy OCID. Otherwise *not needed*. |
| 13 | OCI profile | With `api_key`: `~/.oci/config` has a valid `OCI_PROFILE` profile (default `DEFAULT`) and its `key_file` exists. With a principal: *not needed*. |
| 14 | Expense report | `data/expenses.csv` has the columns `date,category,description,amount` and a numeric amount on every row. |
| 15 | `HOST` and `PORT` | `PORT` is a number and `HOST:PORT` (default `127.0.0.1:8000`) is free for the agent server. |
| 16 | `LOCUS_SERVER_API_KEY` | Required when `HOST` is not localhost, such as `0.0.0.0` in a container. Optional on localhost. |
| 17 | curl | `curl` is on the `PATH`. |
| 18 | OCI authentication | With `api_key`: a signed, read-only Identity call (`get_user`) succeeds. With a principal: its signer can be built, which works only inside OCI. |
| 19 | Generative AI project | The project in `PROJECT_ID` can be read in `REGION` and is `ACTIVE`. |
| 20 | OCI Sandboxes permissions | Listing the project's sandboxes succeeds. |
| 21 | Model answers | `MODEL_ID` answers a one-line prompt from the chosen provider, through the same `create_model` function the agent uses. |

Checks depend on each other. If one fails, the checks that need it are
**skipped** with a yellow `–` and the name of the missing prerequisite. You
only see the error that matters, not a cascade of side effects.

The model check also depends on the provider. With `oci`, it needs OCI
authentication and the project (18–19), plus `COMPARTMENT_ID` (12) with a
principal. With `openai`, it needs `OPENAI_API_KEY` (10). The sandbox checks
(13, 18–20) run in both cases, because the sandbox is always on OCI. A check
marked *not needed* never blocks the checks after it.

Demo 1 has no model. It needs checks 1–7, 11, 13, 14 and 18–20. Demo 2 needs every
check that applies to its configuration.

## Output

All green, on a laptop with the defaults (`MODEL_PROVIDER=oci`, `OCI_AUTH_TYPE=api_key`):

```text

╭──────────────────────────────────────────────────────╮
│             LOCUS · OCI SANDBOXES PREFLIGHT          │
╰──────────────────────────────────────────────────────╯

  ✓ [ 1/21] Python version  Python 3.11.0
  ✓ [ 2/21] Locus SDK installed  locus-sdk 6.8.3
  ✓ [ 3/21] OCI SDK with Sandboxes support  oci 2.193.0 (with generative_ai_sandbox)
  ✓ [ 4/21] Demo dependencies importable  Locus harness, OCI and OpenAI model providers, AgentServer, python-dotenv
  ✓ [ 5/21] Configuration source  .env loaded; exported variables take precedence
  ✓ [ 6/21] REGION  REGION is set
  ✓ [ 7/21] PROJECT_ID  PROJECT_ID is a Generative AI project OCID
  ✓ [ 8/21] MODEL_PROVIDER  oci: the model runs on OCI Generative AI
  ✓ [ 9/21] MODEL_ID  MODEL_ID is set for oci
  – [10/21] OPENAI_API_KEY  not needed with MODEL_PROVIDER=oci
  ✓ [11/21] OCI_AUTH_TYPE  api_key: signs with a ~/.oci/config profile
  – [12/21] COMPARTMENT_ID  not needed with OCI_AUTH_TYPE=api_key
  ✓ [13/21] OCI profile  ~/.oci/config [DEFAULT] is valid; private key found
  ✓ [14/21] Expense report  data/expenses.csv holds 200 expenses in 6 categories
  ✓ [15/21] HOST and PORT  127.0.0.1:8000 is free for the agent server
  – [16/21] LOCUS_SERVER_API_KEY  optional while HOST=127.0.0.1
  ✓ [17/21] curl  curl available (/usr/bin/curl)
  ✓ [18/21] OCI authentication  API-key authentication accepted (eu-frankfurt-1)
  ✓ [19/21] Generative AI project  Generative AI project is reachable and ACTIVE
  ✓ [20/21] OCI Sandboxes permissions  OCI Sandboxes API reachable (0 sandbox(es) currently RUNNING)
  ✓ [21/21] Model answers  MODEL_ID answers through oci (Responses API)

  18 passed · 0 failed · 0 skipped · 3 not needed

  ✓ Ready for take-off: run the demos.
```

With `MODEL_PROVIDER=openai`, lines 8–10 and 21 change:

```text
  ✓ [ 8/21] MODEL_PROVIDER  openai: the model runs on OpenAI; the sandbox stays on OCI
  ✓ [ 9/21] MODEL_ID  MODEL_ID is set for openai
  ✓ [10/21] OPENAI_API_KEY  OPENAI_API_KEY is set
  …
  ✓ [21/21] Model answers  MODEL_ID answers through openai (Responses API)
```

With problems (here, the template `PROJECT_ID` and a prefixed `MODEL_ID`):

```text
  ✗ [ 7/21] PROJECT_ID
      → PROJECT_ID still holds the .env.example placeholder.
  ✓ [ 8/21] MODEL_PROVIDER  oci: the model runs on OCI Generative AI
  ✗ [ 9/21] MODEL_ID
      → Use the raw model ID in MODEL_ID, without an 'oci:' or 'openai:' prefix.
  …
  – [19/21] Generative AI project  skipped: needs 'PROJECT_ID'
  – [20/21] OCI Sandboxes permissions  skipped: needs 'Generative AI project'
  – [21/21] Model answers  skipped: needs 'MODEL_ID'

  13 passed · 2 failed · 3 skipped · 3 not needed

  ✗ Fix the items marked ✗ and run preflight again.
```

A yellow `–` means one of two things. *skipped* means a prerequisite failed
or you passed a flag. *not needed* means the check does not apply to your
configuration. Neither one counts as a failure.

Colors are used only on an interactive terminal. Set `NO_COLOR=1` to turn
them off.

## Common failures

| Symptom | Likely cause and fix |
| --- | --- |
| ✗ 2–4 | The wrong environment is active. Activate it and run `python -m pip install -r requirements.txt`. |
| ✗ 6, 7 or 9 | The setting is missing. Export it, or set it in `.env`. An exported variable wins over `.env`, so check `env | grep NAME` too. |
| ✗ 8 | `MODEL_PROVIDER` must be `oci` or `openai`. |
| ✗ 10 | With `openai`, set `OPENAI_API_KEY`. |
| ✗ 11 | `OCI_AUTH_TYPE` has a typo. |
| ✗ 12 | With a principal and `oci`, set `COMPARTMENT_ID` to the project's compartment OCID. |
| ✗ 13 | `key_file` points to a missing file, or the profile lacks `user`, `fingerprint`, or `tenancy`. |
| ✗ 15 | The port is taken (`lsof -i :8000`), or `PORT` is not a number. |
| ✗ 16 | `HOST` exposes the server: set `LOCUS_SERVER_API_KEY`. |
| ✗ 18, HTTP 401 | The OCI API key is not registered for the user, or the fingerprint does not match. |
| ✗ 18 with a principal | You are not running inside OCI, or the workload has no identity. Locally, use `api_key`. |
| ✗ 19, HTTP 404 | The project OCID is wrong, belongs to another region, or IAM does not let you read it. |
| ✗ 20, HTTP 404 or 403 | You are missing a policy such as `manage generative-ai-sandbox` in the project's compartment. With a principal, the policy must name that principal (dynamic group or workload). |
| ✗ 21 with `oci` | The model is not available through OCI Responses in `REGION`, or you lack permission to use it. |
| ✗ 21 with `openai` | `OPENAI_API_KEY` is invalid, or `MODEL_ID` is not available to your OpenAI account. |

Check 20 lists sandboxes but does not create one. A tenancy with no quota
left for a new sandbox can still pass. The first run of demo 1 is the final
proof.
