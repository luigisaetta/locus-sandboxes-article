# `preflight.py`: know it will work before you spend a cent

Nothing kills a demo faster than a stack trace three minutes in, when an
expired API key or a typo in an OCID finally surfaces. `preflight.py` checks
every prerequisite of both demos **one at a time** and shows a green ✓ or a
red ✗ for each, with a fix for every ✗.

It never creates a sandbox and never prints your configuration values.

## Usage

From the repository root, with your Python environment activated:

```bash
python preflight.py
```

| Option | Effect |
| --- | --- |
| *(none)* | All 15 checks, including read-only OCI calls and one short model call. |
| `--skip-model` | Everything except the model call, so there is no inference cost. |
| `--offline` | Local checks only (1–11). No network access, suitable for a plane or for CI. |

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
| 8 | OCI profile `[DEFAULT]` | `~/.oci/config` has a valid `DEFAULT` profile and its `key_file` exists. |
| 9 | Agent input file | `data/numbers.txt` holds one integer per line. |
| 10 | HTTP port | `127.0.0.1:8000` is free for the agent server. |
| 11 | curl | `curl` is on the `PATH`. |
| 12 | OCI authentication | A signed, read-only Identity call (`get_user`) succeeds in Frankfurt. |
| 13 | Generative AI project | The project in `PROJECT_ID` can be read in `eu-frankfurt-1` and is `ACTIVE`. |
| 14 | OCI Sandboxes permissions | Listing the project's sandboxes succeeds. |
| 15 | Model via OCI Responses | `MODEL_ID` answers a one-line prompt through `OCIResponsesModel`. |

Checks depend on each other. If one fails, the checks that need it are
**skipped** with a yellow `–` and the name of the missing prerequisite. You
only see the error that matters, not a cascade of side effects.

Demo 1 needs checks 1–6, 8 and 12–14. Demo 2 needs all of them.

## Output

All green:

```text
╭──────────────────────────────────────────────────────╮
│             LOCUS · OCI SANDBOXES PREFLIGHT          │
╰──────────────────────────────────────────────────────╯

  ✓ [ 1/15] Python version  Python 3.11.0
  ✓ [ 2/15] Locus SDK installed  locus-sdk 6.8.3
  ✓ [ 3/15] OCI SDK with Sandboxes support  oci 2.193.0 (with generative_ai_sandbox)
  ✓ [ 4/15] Demo dependencies importable  Locus harness, OCI model provider, AgentServer, python-dotenv
  ✓ [ 5/15] .env configuration file  .env found and loaded
  ✓ [ 6/15] PROJECT_ID  PROJECT_ID is a Generative AI project OCID
  ✓ [ 7/15] MODEL_ID  MODEL_ID is set
  ✓ [ 8/15] OCI profile [DEFAULT]  ~/.oci/config [DEFAULT] is valid; private key found
  ✓ [ 9/15] Agent input file  data/numbers.txt holds 3 integers
  ✓ [10/15] HTTP port  127.0.0.1:8000 is free for the agent server
  ✓ [11/15] curl  curl available (/usr/bin/curl)
  ✓ [12/15] OCI authentication  API-key authentication accepted (eu-frankfurt-1)
  ✓ [13/15] Generative AI project  Generative AI project is reachable and ACTIVE
  ✓ [14/15] OCI Sandboxes permissions  OCI Sandboxes API reachable (0 sandbox(es) currently RUNNING)
  ✓ [15/15] Model via OCI Responses  MODEL_ID answers through OCI Responses

  15 passed · 0 failed · 0 skipped

  ✓ Ready for take-off: run the demos.
```

With problems (here, `.env` still holds the template values):

```text
  ✗ [ 6/15] PROJECT_ID
      → PROJECT_ID still holds the .env.example placeholder.
  ✗ [ 7/15] MODEL_ID
      → Use the raw model ID in MODEL_ID, without the 'oci:' prefix.
  …
  – [13/15] Generative AI project  skipped: needs 'PROJECT_ID'
  – [14/15] OCI Sandboxes permissions  skipped: needs 'Generative AI project'
  – [15/15] Model via OCI Responses  skipped: needs 'Generative AI project'

  10 passed · 2 failed · 3 skipped

  ✗ Fix the items marked ✗ and run preflight again.
```

Colors are used only on an interactive terminal. Set `NO_COLOR=1` to turn
them off.

## Common failures

| Symptom | Likely cause and fix |
| --- | --- |
| ✗ 2–4 | The wrong environment is active. Activate it and run `python -m pip install -r requirements.txt`. |
| ✗ 6 or 7 | `.env` is incomplete. Remember that variables exported in your shell override `.env`. |
| ✗ 8 | `key_file` points to a missing file, or the profile lacks `user`, `fingerprint`, `tenancy` or `region`. |
| ✗ 12, HTTP 401 | The API key is not registered for the user, or the fingerprint does not match. |
| ✗ 13, HTTP 404 | The project OCID is wrong, belongs to another region, or IAM does not let you read it. |
| ✗ 14, HTTP 404 or 403 | You are missing a policy such as `manage generative-ai-sandbox` in the project's compartment. |
| ✗ 15 | The model is not available through OCI Responses in Frankfurt, or you lack permission to use it. |

Check 14 lists sandboxes but does not create one. A tenancy with no quota
left for a new sandbox can still pass. The first run of demo 1 is the final
proof.
