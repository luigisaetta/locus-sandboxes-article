# `sandbox_basics.py`: a cloud computer in six lines

Before handing a sandbox to an LLM, look at what it can do on its own. This
demo uses no model. It is a plain Python program that rents an isolated
Linux machine in OCI, sends it an expense report, runs a script on it,
brings the result back to your laptop, and deletes the machine. Every step
is a single Locus call:

```python
backend = OCISandboxBackend.create(project_id, region=region, profile="DEFAULT",
                                   runtime="python-3.11", shape="SMALL", expiration="PT1H")
backend.write_bytes("/workspace/expenses.csv", data)         # upload
backend.exec("head -n 4 /workspace/expenses.csv", timeout=30) # run a command
backend.exec("python3 /workspace/summarize.py", timeout=30)   # run a script
backend.read_bytes("/workspace/summary.csv")                  # download
backend.close()                                               # stop + delete
```

Behind those lines, Locus waits for the sandbox to reach `RUNNING`,
reassembles the streamed command output, enforces the timeout inside the
sandbox, checksums uploads, and stops and deletes the sandbox. See
[What Locus does for you](../README.md#what-locus-does-for-you).

## Prerequisites

- An environment set up with [uv](setup-uv.md) or [Conda](setup-conda.md).
- `PROJECT_ID` and `REGION`, exported or in `.env`.
- `python preflight.py --skip-model` passing checks 1–7, 11, 13, 14 and 18–20.
  `MODEL_PROVIDER`, `MODEL_ID` and `OPENAI_API_KEY` don't matter here.

## Usage

```bash
python sandbox_basics.py
```

No arguments. The script runs for about a minute, mostly while it waits for
the sandbox to start and stop, and then exits.

## The input

[`data/expenses.csv`](../data/expenses.csv) is a small, made-up expense
report: 200 rows, one per expense.

```text
date,category,description,amount
2026-01-05,Meals,Team dinner,114.12
2026-01-06,Meals,Client lunch,111.62
```

The task is the one anyone would ask of it: **the total per category, the
overall total and the largest single expense**, saved as a new CSV file.

## What it does

1. Checks that `PROJECT_ID` and `REGION` are set before creating anything.
2. Creates a `python-3.11` sandbox, shape `SMALL`, in the configured region, with
   a one-hour expiration as a safety net.
3. Uploads `data/expenses.csv` to `/workspace/expenses.csv`.
4. Runs `head` and `wc -l` inside the sandbox to show the file is there.
5. Uploads the hand-written `SUMMARY_SCRIPT` as `/workspace/summarize.py`
   and runs it with `python3`. The script uses only the standard library
   (`csv`), prints the summary and writes `/workspace/summary.csv`.
6. Downloads `/workspace/summary.csv` to `output/summary.csv` on your machine.
7. Stops and deletes the sandbox in a `finally` block, so this happens even
   when a step fails.

Only `/workspace` is writable inside an OCI sandbox. That is why every
sandbox path in the demo is under it. The `output/` folder is ignored by Git.

## Output

```text
╭──────────────────────────────────────────────────────╮
│              LOCUS · OCI SANDBOX DEMO                │
│     Upload, run Python, download: no LLM needed      │
╰──────────────────────────────────────────────────────╯

▶ Checking required configuration…
✓ PROJECT_ID and REGION are available. OCI authentication: api_key.

▶ Creating sandbox in eu-frankfurt-1 and waiting for RUNNING status…
Sandbox created: sbx-xxxxxxxxxxxxxxxx

▶ Uploading expenses.csv to /workspace…

▶ Running command: head -n 4 /workspace/expenses.csv
date,category,description,amount
2026-01-05,Meals,Team dinner,114.12
2026-01-06,Meals,Client lunch,111.62
2026-01-06,Meals,Client lunch,148.81

▶ Running command: wc -l /workspace/expenses.csv
201 /workspace/expenses.csv

▶ Uploading script /workspace/summarize.py…

▶ Running command: python3 /workspace/summarize.py
Travel        9878.63
Hotel         5829.52
Meals         5413.20
Training      4141.59
Software      3230.73
Office        1833.96
TOTAL        30327.63
Largest expense: 1290.00 on 2026-02-17 (Training: Cloud architecture conference pass)

▶ Downloading /workspace/summary.csv…
✓ Saved output/summary.csv

▶ Stopping and deleting the sandbox…
✓ Sandbox deleted.
```

The sandbox ID will differ. `wc -l` counts 201 lines: the header and 200
expenses. The last two lines confirm that nothing is left running in your
tenancy, and `output/summary.csv` holds the totals per category:

```text
category,total
Travel,9878.63
Hotel,5829.52
…
```

## Errors

| Message | Meaning |
| --- | --- |
| `✗ Missing configuration: …` | `PROJECT_ID` or `REGION` is not set, neither exported nor in `.env`. No OCI call was made. |
| `RuntimeError: Command failed with exit code N` | A sandbox command returned a nonzero exit code. Its output, such as a Python traceback, is printed just above. |
| `TimeoutError: Command timed out` | A command ran for more than 30 seconds. |
| OCI `ServiceError` during creation | Authentication, permissions or quota. Run `python preflight.py`. |

## Try it yourself

- Edit `data/expenses.csv`, or change `SUMMARY_SCRIPT` to add the average
  expense or the total per month.
- Add `run_command(backend, "python3 --version; uname -a")` to inspect the
  runtime.
- Try writing outside `/workspace` and see the service refuse it.

Next: [demo 2](sandbox-agent-server.md) gives these same operations to an
LLM, which writes the script itself.
