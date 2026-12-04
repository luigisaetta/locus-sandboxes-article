# `preflight.py`: know it will work before you spend a cent

Nothing kills a demo faster than a stack trace three minutes in, when an
expired API key or a typo in an OCID finally surfaces. `preflight.py` checks
every prerequisite of both demos **one at a time** and shows a green ✓ or a
red ✗ for each, with a fix for every ✗.

It never creates a sandbox or prints your project or model ID.

## Usage

From the repository root, with your Python environment activated:

```bash
python preflight.py
```

| Option | Effect |
| --- | --- |
| *(none)* | All 16 checks, including read-only OCI calls and one short model call. |
| `--skip-model` | Everything except the model call, so there is no inference cost. |
| `--offline` | Local checks only (1–12). No network access, suitable for a plane or for CI. |

The exit code is `0` when every executed check passed and `1` otherwise, so
you can chain it: `python preflight.py && python sandbox_basics.py`.

## What it checks

| # | Check | Passes when |
| --- | --- | --- |
| 1 | Python version | Python is 3.11 or newer. |
| 2 | Locus SDK installed | `locus-sdk` 6.x is installed. |
| 3 | OCI SDK with Sandboxes support | `oci` is 2.189.0 or newer, the first version with `generative_ai_sandbox`. |
| 4 | Demo dependencies importable | The Locus harness, OCI model provider, `AgentServer` and `python-dotenv` all import. |
| 5 | `.env` configuration file | `.env` exists and loads. |
| 6 | `PROJECT_ID` | It is set, is not the placeholder, and looks like `ocid1.generativeaiproject...`. |
| 7 | `MODEL_ID` | It is set, is not the placeholder, and has no `oci:` prefix. |
| 8 | `REGION` | `.env` provides a nonblank target OCI region. |
| 9 | OCI profile `[DEFAULT]` | `~/.oci/config` has a valid `DEFAULT` profile and its `key_file` exists. |
| 10 | Agent input file | `data/numbers.txt` holds one integer per line. |
| 11 | HTTP port | `127.0.0.1:8000` is free for the agent server. |
| 12 | curl | `curl` is on the `PATH`. |
| 13 | OCI authentication | A signed, read-only Identity call (`get_user`) succeeds in the configured region. |
| 14 | Generative AI project | The project in `PROJECT_ID` can be read in `REGION` and is `ACTIVE`. |
| 15 | OCI Sandboxes permissions | Listing the project's sandboxes succeeds. |
| 16 | Model via OCI Responses | `MODEL_ID` answers a one-line prompt through `OCIResponsesModel`. |

Checks depend on each other. If one fails, the checks that need it are
**skipped** with a yellow `–` and the name of the missing prerequisite. You
only see the error that matters, not a cascade of side effects.

Demo 1 needs checks 1–6, 8–9 and 13–15. Demo 2 needs all of them.

## Output

All green:

```text
╭──────────────────────────────────────────────────────╮
│             LOCUS · OCI SANDBOXES PREFLIGHT          │
╰──────────────────────────────────────────────────────╯

  ✓ [ 1/16] Python version  Python 3.11.0
  ✓ [ 2/16] Locus SDK installed  locus-sdk 6.8.3
  ✓ [ 3/16] OCI SDK with Sandboxes support  oci 2.193.0 (with generative_ai_sandbox)
  ✓ [ 4/16] Demo dependencies importable  Locus harness, OCI model provider, AgentServer, python-dotenv
  ✓ [ 5/16] .env configuration file  .env found and loaded
  ✓ [ 6/16] PROJECT_ID  PROJECT_ID is a Generative AI project OCID
  ✓ [ 7/16] MODEL_ID  MODEL_ID is set
  ✓ [ 8/16] REGION  REGION is set in .env
  ✓ [ 9/16] OCI profile [DEFAULT]  ~/.oci/config [DEFAULT] is valid; private key found
  ✓ [10/16] Agent input file  data/numbers.txt holds 3 integers
  ✓ [11/16] HTTP port  127.0.0.1:8000 is free for the agent server
  ✓ [12/16] curl  curl available (/usr/bin/curl)
  ✓ [13/16] OCI authentication  API-key authentication accepted (eu-frankfurt-1)
  ✓ [14/16] Generative AI project  Generative AI project is reachable and ACTIVE
  ✓ [15/16] OCI Sandboxes permissions  OCI Sandboxes API reachable (0 sandbox(es) currently RUNNING)
  ✓ [16/16] Model via OCI Responses  MODEL_ID answers through OCI Responses

  16 passed · 0 failed · 0 skipped

  ✓ Ready for take-off: run the demos.
```

With problems (here, `.env` still holds the template values):

```text
  ✗ [ 6/16] PROJECT_ID
      → PROJECT_ID still holds the .env.example placeholder.
  ✗ [ 7/16] MODEL_ID
      → Use the raw model ID in MODEL_ID, without the 'oci:' prefix.
  …
  – [14/16] Generative AI project  skipped: needs 'PROJECT_ID'
  – [15/16] OCI Sandboxes permissions  skipped: needs 'Generative AI project'
  – [16/16] Model via OCI Responses  skipped: needs 'Generative AI project'

  11 passed · 2 failed · 3 skipped

  ✗ Fix the items marked ✗ and run preflight again.
```

Colors are used only on an interactive terminal. Set `NO_COLOR=1` to turn
them off.

## Common failures

| Symptom | Likely cause and fix |
| --- | --- |
| ✗ 2–4 | The wrong environment is active. Activate it and run `python -m pip install -r requirements.txt`. |
| ✗ 6 or 7 | Check `PROJECT_ID` and `MODEL_ID` in `.env` and in your shell. Exported values take precedence for these settings. |
| ✗ 8 | Add a nonblank `REGION` to `.env` for the region that hosts your project. |
| ✗ 9 | `key_file` points to a missing file, or the profile lacks `user`, `fingerprint`, or `tenancy`. |
| ✗ 13, HTTP 401 | The API key is not registered for the user, or the fingerprint does not match. |
| ✗ 14, HTTP 404 | The project OCID is wrong, belongs to another region, or IAM does not let you read it. |
| ✗ 15, HTTP 404 or 403 | You are missing a policy such as `manage generative-ai-sandbox` in the project's compartment. |
| ✗ 16 | The model is not available through OCI Responses in `REGION`, or you lack permission to use it. |

Check 15 lists sandboxes but does not create one. A tenancy with no quota
left for a new sandbox can still pass. The first run of demo 1 is the final
proof.
