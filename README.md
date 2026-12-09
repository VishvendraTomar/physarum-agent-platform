# Physarum take-home: agent platforms and background coding agents

[![Tests](https://github.com/VishvendraTomar/physarum-agent-platform/actions/workflows/tests.yml/badge.svg)](https://github.com/VishvendraTomar/physarum-agent-platform/actions/workflows/tests.yml)

Standalone Python prototypes, plus notes on where each change belongs in the two AWS samples
([ABCA @ 681770d](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/tree/681770d5095e21c805d9678d94a9b2ccdc8b8e03),
[agentic platform @ d94cc2f](https://github.com/aws-samples/sample-agentic-platform/tree/d94cc2fe58f530e47a1c51e032fa30f269690198)).
No AWS account, third-party API or credentials needed.

| Update | Answers | Code |
|---|---|---|
| 1. Understand | [U1–U3: source traces and shared architecture](docs/update-1-understand.md) | none (not asked) |
| 2. Extend | [E1 dependencies, E4 metrics, P2 tracing](docs/update-2-extend.md) | `scheduler.py`, `telemetry.py` |
| 3. Judge | [J1 scan proposal, J2 invoice tool, J3 "40 tests pass"](docs/update-3-judge.md) | `judge/`, `invoice_tool.py` |

## Run it

Python 3.10+, standard library only.

```sh
python3 demo.py
python3 -m unittest discover -s tests -v
```

Expected: 34 tests, `OK (expected failures=3)`. The three expected failures are the J1 tests
running against the AI's proposal, which they are meant to catch.

GitHub Actions runs the demo and the full suite on Python 3.10 to 3.13 for every push and pull request
([`.github/workflows/tests.yml`](.github/workflows/tests.yml)).

## Files

- `scheduler.py` (E1): durable dependency state machine. A child starts only after its parent's
  change is accepted (checks green and approval on the same SHA), and starts from that SHA.
- `telemetry.py` (E4, P2): event ledger, retry-safe metrics, fixture-only replay manifest.
- `invoice_tool.py` (J2): read-only `get_invoice` tool with caller identity from the server,
  a scoped per-call token, field allowlist and safe logging.
- `judge/`: the two AI-written designs from Part 3, implemented as stated so they can be tested.
  Not used by anything else.
- `tests/`: SQLite and fake-transport tests.

## Scope and limits

These are local prototypes. They do not start an agent, deploy infrastructure, call GitHub or a real
billing API, or prove behaviour of the AWS samples at runtime. Each update says which production
boundaries the prototype does not cover.

AI usage, prompts and checks: [AI prompt log](docs/ai-prompt-log.md), plus the unedited exchanges in
[`update-1-ai-source-check.txt`](docs/update-1-ai-source-check.txt) and
[`update-2-ai-iterations.txt`](docs/update-2-ai-iterations.txt).
