# Physarum take-home: agent platforms

Review draft. Standalone Python prototypes plus notes explaining where the changes belong upstream. Nothing needs an AWS account, third-party API, or credentials.

| Update | Contents |
|---|---|
| 1. Understand | [U1–U3: source traces and shared architecture](docs/update-1-understand.md) |
| 2. Extend | [E1: dependency handoff; E4: metrics; P2: tracing](docs/update-2-extend.md) |
| 3. Judge | [J1: test the scheduler proposal; J3: review the metrics PR](docs/update-3-judge.md) |

## Run it

Python 3.10+ and SQLite (via Python's standard library).

```sh
python3 demo.py
python3 -m unittest discover -s tests -v
```

- `scheduler.py`: an inert, durable dependency state machine. The demo shows why a green PR with an approval for an older SHA cannot release a child.
- `telemetry.py`: a metadata ledger, merge/usage metrics, and a fixture-only replay manifest.
- `tests/`: local SQLite tests. They do not start an agent, deploy infrastructure, verify the AWS samples at runtime or call GitHub.

## Review before sending

See the [AI prompt log](docs/ai-prompt-log.md) and the [four Update 2 review iterations](docs/update-2-ai-iterations.txt) for the prompts, responses and evidence checked.

Confirm the source paths, run the demo and tests, and replace the clearly marked candidate verification notes with what you actually verified. Add the original AI chat links or unedited prompts/replies for each update as requested. Review the audience and keep unrelated personal information, secrets and private email content out of anything shared. The repo link and ZIP should correspond to the same reviewed revision.
