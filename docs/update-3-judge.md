# Update 3: Judge AI work

J1 (required), J2 (with code), plus J3 as an extra. Run everything with:

```sh
python3 -m unittest discover -s tests -v
```

## J1. "Add depends_on, scan every minute, start tasks whose dependencies are COMPLETED"

To test the proposal rather than argue about it, I implemented it as literally as it is written in
[`judge/ai_scan_proposal.py`](../judge/ai_scan_proposal.py), then wrote the three tests I would ask
for in [`tests/test_j1_three_tests.py`](../tests/test_j1_three_tests.py). Each test runs against the
proposal and against my E1 scheduler.

| Test I would ask for | AI proposal | `scheduler.py` |
|---|---|---|
| 1. B starts exactly once when two scans overlap (the 10:01 scan is still starting B when the 10:02 scan fires) | **Fails**: B launched twice | Passes: 8 concurrent claimers, one gets B |
| 2. B does not start while A's PR is open with red CI or no approval, and B starts from A's reviewed commit | **Fails**: B launched, with no base commit | Passes: B waits, then starts from the exact SHA |
| 3. If A fails, B is visibly BLOCKED, not left waiting | **Fails**: B is still PENDING after three scans | Passes: B is BLOCKED; a cycle cannot be submitted |

The proposal's tests are marked `expectedFailure`, so the suite stays green and unittest reports
"expected failure" for each. I also checked that each one fails on its assertion, not on an error.

**What is right.** Dependencies are explicit data, not something inferred from a ticket, so CLI and
API tasks get them too. A periodic sweep is also a good idea as a safety net. ABCA already pairs its
orchestration reconciler (`cdk/src/handlers/orchestration-reconciler.ts`) with a scheduled sweep
(`cdk/src/handlers/reconcile-stranded-orchestrations.ts`) for exactly that reason.

**What is risky.**

- **Two scans can start the same task.** The scan reads, launches, then writes `RUNNING`. Nothing makes
  "is it still pending?" and "mark it started" one step. A slow launch, a retried Lambda or two regions
  are enough. Starting twice means two agents, two branches and two PRs for one task.
- **COMPLETED is the wrong signal.** In ABCA the pipeline opens a PR even when the build failed
  (`agent/src/pipeline.py`: "verify → ensure_pr always runs"; see Update 1). So "completed" can mean "a PR
  with red CI exists". PR open is not merged, and merged is not accepted. B must start only after A's
  change is accepted, and from that exact commit. Otherwise B builds on code nobody approved, or on a
  branch that moved after review.
- **Failure and cycles are silent.** A failed A leaves B pending forever, rescanned every minute. A
  depends_on list that can be edited can also form a cycle that never resolves and is never reported.
- **Scale.** Each run reads every task ever created, so cost grows with history, not with the work that
  is about to become ready. On DynamoDB that is a full table scan every minute. Release latency is up to
  60 seconds per level, so a five-step chain waits up to five minutes doing nothing.

**What I would change and keep.** Keep `depends_on` and keep a sweep, but only as a backup. Release B
from the event that marks A *accepted* (checks green and approval on the same published SHA), using a
reverse index from parent to children. Claim B with a conditional write so only one worker wins. Pin B
to A's accepted SHA. Propagate failure to BLOCKED. Allow edges only to tasks that already exist, so
cycles cannot be created. The sweep then reads only indexed WAITING tasks to catch missed events.
`scheduler.py` does all of this locally; Update 2 lists the ABCA files it maps to.

## J2. The AI's `get_invoice` tool

[`judge/ai_invoice_tool.py`](../judge/ai_invoice_tool.py) reconstructs the tool from the brief.
[`invoice_tool.py`](../invoice_tool.py) is my rewrite. In
[`tests/test_get_invoice.py`](../tests/test_get_invoice.py), `AIToolFlaws` shows each flaw actually
happening, and `SecureTool` checks the rewrite closes it.

### Problems, worst first

| # | Problem | How bad | Shown by |
|---|---|---|---|
| 1 | **URL built from the model's value.** `urljoin(base, invoice_id)` lets `//attacker.example/x` change the host, so the admin key is sent to an attacker. `../refunds/...?approve=true` reaches other billing endpoints. A prompt injection in any document the agent reads can do this. | Critical | `test_flaw_model_value_can_send_admin_key_to_another_host`, `..._reach_other_billing_paths` |
| 2 | **One shared admin key.** The billing API sees "admin", never the user, so it cannot stop a call for another customer's invoice. Code saying "read-only" doesn't help: the same key can call write endpoints. | Critical | `test_flaw_other_customers_invoice_and_all_fields_returned` |
| 3 | **Key in a `.env` in the repository.** Anyone, or any coding agent, with read access to the repo has the production admin key, and it stays in git history. It must be rotated, not just deleted. | Critical | (design) |
| 4 | **User's token stored in the task record.** A bearer token at rest in the task table, readable by anyone who can read tasks, and still usable after the session ends. | High | `test_flaw_user_token_is_persisted_in_task_record` |
| 5 | **Headers and body logged on failure.** Both secrets and customer data end up in logs, which usually have wider access and longer retention than the data itself. | High | `test_flaw_failure_logs_and_error_contain_secrets` |
| 6 | **No ownership check, every field returned.** Card digits and addresses reach the model, and from there conversation memory. | High | same as 2 |
| 7 | **Upstream error text returned to the model.** Error bodies can contain other customers' data. | Medium | same as 5 |
| 8 | **No size cap, 30 s timeout, redirects followed.** A huge response fills the context window and the bill; a slow API stalls the agent; a redirect can move the call elsewhere. | Medium | `DefaultTransport` test for the fix |

The pinned platform makes this worse if the tool copies the existing pattern:
`agent/jira_agent/jira_agent.py` starts its MCP server over stdio and passes it `**os.environ`, so the
tool process inherits every credential the agent has, and no user identity reaches the tool.

### How access and data scope should work

- **The model supplies one value, `invoice_id`, matched against `^INV-[0-9]{6,12}$`.** The tool schema
  has no tenant, customer or URL field (`additionalProperties: false`), and extra arguments are
  rejected. The URL is a fixed https origin from deployment config, plus a fixed path.
- **Identity comes from the server, not the model.** The tool server verifies the user's JWT (reuse
  `core/middleware/auth/token_verifier.py`) and builds `CallerContext(tenant, customer, user, trace)`.
  The call goes to `/v1/customers/{caller.customer_id}/invoices/{id}`, so the model cannot even name
  another customer.
- **A short-lived token per call, scoped `invoices:read`, audience `billing-api`,** from token exchange.
  The billing API enforces ownership; the tool checks the returned customer, tenant and invoice id
  again and answers `not_found` on mismatch, as it does for 403 and 404, so ids cannot be probed.
- **Secrets live in a secret manager or workload identity, never in the repo.** The task record keeps
  `user_id` and `tenant_id`, never a token.
- **Logs carry ids, reason, status and latency only.** The model gets a fixed error code, never
  upstream text. The response is size-capped while reading and reduced to an allowlist of six fields.
- **Where it lives upstream:** a new `src/agentic_platform/mcp_server/billing_mcp_server/server.py`
  next to `bedrock_kb_mcp_server`, running over HTTP behind the platform's auth rather than stdio with
  the agent's environment.

What the tests do not prove: that a real token exchange is configured correctly, or that the billing
API itself enforces ownership. Both need an integration test with two real customers.

## J3. "All 40 tests pass" (extra; no code)

With the database, clock and model all mocked, "40 tests pass" says the code agrees with its own mocks.
It does not say the metrics are wired to the real producers, that retries are not double counted, or
that nothing sensitive is logged.

What I would check, in order:

1. **The diff and the emitted event fields.** Reject raw prompts, credentials or customer payloads in
   metrics.
2. **Wiring.** Is each number fed by the component that actually knows it (merge from the provider,
   tokens from the model gateway, submit time from intake)? Are failures swallowed silently?
3. **One unmocked run** against a disposable database: a retried task, a duplicate usage event, a merge
   event arriving before the open event, late usage, and a second tenant. Compare raw events with the
   report.
4. **CI ran this commit and this test suite.** Reject on double counting, privacy leaks, missing data
   treated as zero, or behaviour shown only against mocks.

Who checks: the implementing agent is enough for syntax and obvious failures. A second agent, prompted
to break the assumptions, is worth it for logic and edge cases. A person signs off metric definitions,
privacy and anything that changes what the business will act on.

## Reflection

The useful pattern across all three updates was turning a claim into something that can fail. My first
E1 prototype treated "CI passed" as a yes/no flag. Reading ABCA showed it opens a PR even when the build
fails, so "finished" had to become "checks and approval on the same commit". For J1, implementing the AI's
design literally settled the review in three test runs instead of a debate. Where AI helped most was
reading unfamiliar code fast. Where it needed checking was every claim about what the code does: each one
here was confirmed against the pinned source or a failing test before it went into an answer.

## What I verified myself

- Full suite: `python3 -m unittest discover -s tests -v` gives 35 tests, `OK (expected failures=3)` (34 at submission; the 35th is the Python 3.10 timestamp fix found by CI).
- Each of the three J1 expected failures fails on its assertion (B launched twice; B launched on an
  unaccepted parent; B still PENDING), not on an unrelated error.
- In `invoice_tool.py`, removing the customer ownership check, or loosening `fullmatch` to `match`, makes a
  test fail.
- Upstream lines read at the pinned commits: ABCA `agent/src/pipeline.py` ("verify → ensure_pr always
  runs"), `cdk/src/handlers/orchestration-reconciler.ts` and `reconcile-stranded-orchestrations.ts`;
  agentic platform `agent/jira_agent/jira_agent.py` (stdio MCP server started with `**os.environ`),
  `mcp_server/bedrock_kb_mcp_server/server.py`, `core/middleware/auth/token_verifier.py`.
- Not verified: a real token exchange, or ownership enforcement in a real billing API.
