# `preflight.py`: know it will work before you spend a cent

Nothing kills a demo faster than a stack trace three minutes in, when an
expired API key or a typo in an OCID finally surfaces. `preflight.py` checks
every prerequisite of both demos **one at a time** and shows a green ✓ or a
red ✗ for each, with a fix for every ✗.

It never creates a sandbox, and it never prints your project ID, model ID or API key.
It adapts to the model provider you chose in `.env` (`oci` or `openai`).

## Usage

From the repository root, with your Python environment activated:

```bash
python preflight.py
```

| Option | Effect |
| --- | --- |
| *(none)* | All 18 checks, including read-only OCI calls and one short model call to the chosen provider. |
| `--skip-model` | Everything except the model call, so there is no inference cost. |
| `--offline` | Local checks only (1–14). No network access, suitable for a plane or for CI. |

The exit code is `0` when every executed check passed and `1` otherwise, so
you can chain it: `python preflight.py && python sandbox_basics.py`.

## What it checks

| # | Check | Passes when |
| --- | --- | --- |
| 1 | Python version | Python is 3.11 or newer. |
| 2 | Locus SDK installed | `locus-sdk` 6.x is installed. |
| 3 | OCI SDK with Sandboxes support | `oci` is 2.189.0 or newer, the first version with `generative_ai_sandbox`. |
| 4 | Demo dependencies importable | The Locus harness, the OCI and OpenAI model providers, `AgentServer` and `python-dotenv` all import. |
| 5 | `.env` configuration file | `.env` exists and loads. |
| 6 | `REGION` | `.env` provides a nonblank target OCI region. |
| 7 | `PROJECT_ID` | It is set, is not the placeholder, and looks like `ocid1.generativeaiproject...`. |
| 8 | `MODEL_PROVIDER` | It is `oci` or `openai`. If it is missing, `oci` is used. |
| 9 | `MODEL_ID` | It is set to a model ID such as `openai.gpt-oss-120b` for OCI or `gpt-6.1-sol` for OpenAI. The check rejects placeholders and Locus prefixes (`oci:` or `openai:`). |
| 10 | `OPENAI_API_KEY` | With `openai`: it is set and is not the placeholder. With `oci`: shown as *not needed*. |
| 11 | OCI profile `[DEFAULT]` | `~/.oci/config` has a valid `DEFAULT` profile and its `key_file` exists. |
| 12 | Agent input file | `data/numbers.txt` holds one integer per line. |
| 13 | HTTP port | `127.0.0.1:8000` is free for the agent server. |
| 14 | curl | `curl` is on the `PATH`. |
| 15 | OCI authentication | A signed, read-only Identity call (`get_user`) succeeds in `REGION`. |
| 16 | Generative AI project | The project in `PROJECT_ID` can be read in `REGION` and is `ACTIVE`. |
| 17 | OCI Sandboxes permissions | Listing the project's sandboxes succeeds. |
| 18 | Model answers | `MODEL_ID` answers a one-line prompt from the chosen provider, through the same `create_model` function the agent uses. |

Checks depend on each other. If one fails, the checks that need it are
**skipped** with a yellow `–` and the name of the missing prerequisite. You
only see the error that matters, not a cascade of side effects.

The model check also depends on the provider. With `oci`, it needs OCI
authentication and the project (15–16). With `openai`, it needs
`OPENAI_API_KEY` (10). The sandbox checks (11, 15–17) run in both cases,
because the sandbox is always on OCI.

Demo 1 has no model. It needs checks 1–7, 11 and 15–17. Demo 2 needs every
check that applies to its provider.

## Output

All green, with `MODEL_PROVIDER=oci`:

```text
╭──────────────────────────────────────────────────────╮
│             LOCUS · OCI SANDBOXES PREFLIGHT          │
╰──────────────────────────────────────────────────────╯

  ✓ [ 1/18] Python version  Python 3.11.0
  ✓ [ 2/18] Locus SDK installed  locus-sdk 6.8.3
  ✓ [ 3/18] OCI SDK with Sandboxes support  oci 2.193.0 (with generative_ai_sandbox)
  ✓ [ 4/18] Demo dependencies importable  Locus harness, OCI and OpenAI model providers, AgentServer, python-dotenv
  ✓ [ 5/18] .env configuration file  .env found and loaded
  ✓ [ 6/18] REGION  REGION is set in .env
  ✓ [ 7/18] PROJECT_ID  PROJECT_ID is a Generative AI project OCID
  ✓ [ 8/18] MODEL_PROVIDER  oci: the model runs on OCI Generative AI
  ✓ [ 9/18] MODEL_ID  MODEL_ID is set for oci
  – [10/18] OPENAI_API_KEY  not needed with MODEL_PROVIDER=oci
  ✓ [11/18] OCI profile [DEFAULT]  ~/.oci/config [DEFAULT] is valid; private key found
  ✓ [12/18] Agent input file  data/numbers.txt holds 3 integers
  ✓ [13/18] HTTP port  127.0.0.1:8000 is free for the agent server
  ✓ [14/18] curl  curl available (/usr/bin/curl)
  ✓ [15/18] OCI authentication  API-key authentication accepted (eu-frankfurt-1)
  ✓ [16/18] Generative AI project  Generative AI project is reachable and ACTIVE
  ✓ [17/18] OCI Sandboxes permissions  OCI Sandboxes API reachable (0 sandbox(es) currently RUNNING)
  ✓ [18/18] Model answers  MODEL_ID answers through oci (Responses API)

  17 passed · 0 failed · 0 skipped · 1 not needed

  ✓ Ready for take-off: run the demos.
```

With `MODEL_PROVIDER=openai`, lines 8–10 and 18 change:

```text
  ✓ [ 8/18] MODEL_PROVIDER  openai: the model runs on OpenAI; the sandbox stays on OCI
  ✓ [ 9/18] MODEL_ID  MODEL_ID is set for openai
  ✓ [10/18] OPENAI_API_KEY  OPENAI_API_KEY is set
  …
  ✓ [18/18] Model answers  MODEL_ID answers through openai (Responses API)
```

With problems (here, the template `PROJECT_ID` and a prefixed `MODEL_ID`):

```text
  ✗ [ 7/18] PROJECT_ID
      → PROJECT_ID still holds the .env.example placeholder.
  ✓ [ 8/18] MODEL_PROVIDER  oci: the model runs on OCI Generative AI
  ✗ [ 9/18] MODEL_ID
      → Use the raw model ID in MODEL_ID, without an 'oci:' or 'openai:' prefix.
  …
  – [16/18] Generative AI project  skipped: needs 'PROJECT_ID'
  – [17/18] OCI Sandboxes permissions  skipped: needs 'Generative AI project'
  – [18/18] Model answers  skipped: needs 'MODEL_ID'

  12 passed · 2 failed · 3 skipped · 1 not needed

  ✗ Fix the items marked ✗ and run preflight again.
```

A yellow `–` means one of two things. *skipped* means a prerequisite failed
or you passed a flag. *not needed* means the check does not apply to your
provider. Neither one counts as a failure.

Colors are used only on an interactive terminal. Set `NO_COLOR=1` to turn
them off.

## Common failures

| Symptom | Likely cause and fix |
| --- | --- |
| ✗ 2–4 | The wrong environment is active. Activate it and run `python -m pip install -r requirements.txt`. |
| ✗ 6 | Add a nonblank `REGION` to `.env` for the region that hosts your project. |
| ✗ 7 or 9 | Check `PROJECT_ID` and `MODEL_ID` in `.env` and in your shell. Exported values take precedence for these settings. |
| ✗ 8 | `MODEL_PROVIDER` must be `oci` or `openai`. |
| ✗ 10 | With `openai`, set `OPENAI_API_KEY` in `.env` or export it in your shell. |
| ✗ 11 | `key_file` points to a missing file, or the profile lacks `user`, `fingerprint`, or `tenancy`. |
| ✗ 15, HTTP 401 | The OCI API key is not registered for the user, or the fingerprint does not match. |
| ✗ 16, HTTP 404 | The project OCID is wrong, belongs to another region, or IAM does not let you read it. |
| ✗ 17, HTTP 404 or 403 | You are missing a policy such as `manage generative-ai-sandbox` in the project's compartment. |
| ✗ 18 with `oci` | The model is not available through OCI Responses in `REGION`, or you lack permission to use it. |
| ✗ 18 with `openai` | `OPENAI_API_KEY` is invalid, or `MODEL_ID` is not available to your OpenAI account. |

Check 17 lists sandboxes but does not create one. A tenancy with no quota
left for a new sandbox can still pass. The first run of demo 1 is the final
proof.
