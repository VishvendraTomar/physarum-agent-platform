# AI prompt log and verification notes

Prompts used for each update, what came back, and what was checked against the source. Unedited exchanges are in the linked .txt files.

## Update 1: source investigation

[Unedited focused source check](update-1-ai-source-check.txt): complete prompt and reply for two central claims.

**Actual AI research prompt (verbatim task excerpt):**

> Verify real file paths and behavior for U1 (follow benign README typo task from CLI to PR, admission, state/crash, limits) in public AWS sample-autonomous-cloud-coding-agents and U2 (chat 'summarise yesterday', identity/history/stream/gateways) in AWS sample-agentic-platform pinned d94cc2fe58f530e47a1c51e032fa30f269690198. U3 briefly recommend shared vs separate and two risks. Use primary sources only; return evidence links, distinctions and ready-to-paste concise notes.

**Actual follow-up prompt (verbatim):**

> Please send ABCA exact verified SHA and any verified telemetry, progress/watch, PR merge monitor file paths (P2 and E4 integration anchors), and exact pinned LLM gateway / auth paths if available, then finish.

**Response summary, not a transcript:** The source trace found that ABCA runs preflight before hydration and may open a PR even when verification fails. On the pinned chat route, `/stream` emits SSE but does not call the memory gateway. The session ID is not a durable history lookup. The follow-up pinned ABCA to `681770d5095e21c805d9678d94a9b2ccdc8b8e03` and located the telemetry/sweep call sites.

**Evidence that changed the answer:** Followed executable code rather than inferring runtime behavior from system diagrams. A durable task record is not a guarantee that unsaved workspace edits survive a crash. No AWS sample was deployed.

## Update 2: implementation and integration

The research follow-up above also supplied E4/P2 integration anchors. The assistant developed the standalone prototype directly in this conversation, rather than sending another external-model prompt for the implementation.

**Approach:** Separate a demonstrable local state machine from the production adapter. Reuse ABCA's graph, reconciler and conditional claim; add non-ticket intake and a revision-bound acceptance policy. For metrics and tracing, use stable event IDs and record metadata rather than raw inputs.

**Verified by the assistant:** Read the pinned ABCA reconcile rule and release claim. The rule `build_passed !== false` admits missing evidence; the new opt-in path requires an explicit pass and matching reviewed SHA. Ran the demo and standard-library test suite on the local prototype. Did not run DynamoDB Local, deploy AWS infrastructure, or validate production provider webhooks.

## Update 3: judge AI work

Built in one Claude session. My prompt, verbatim:

> From the company called 50, I have received an assignment and I have started working on it. But I've very much started from the very basics and created a repo for it. You have my GitHub access, so you'll be able to see the repository and first fetch the email based on the assignment that's been given to me by Gaurav, analyze it, so that like you're able to understand what is it that I'm trying to do. Like, no, what's more important is what is it that they have asked and what is it that I'm trying to do. See if I'm going in correct direction. If not, I want you to iterate over it. And uh, since you have my repository access, I want you to go ahead and start from my behalf on the correct methods and like how should I proceed with it.https://github.com/VishvendraTomar/physarum-agent-platform

The full session is not shared because it also covers unrelated personal work. The prompt above is quoted verbatim, and the checks below say what was confirmed against the source.

**What the session did:** read the brief and both earlier updates, then changed approach for J1. The earlier draft tested my own scheduler; the brief asks for tests that would decide whether to trust the AI's design. So the proposal is now implemented literally (`judge/ai_scan_proposal.py`) and the three tests run against both designs. For J2 it reconstructed the flawed tool from the brief and wrote a secure rewrite with tests, picked over J3 because Gaurav said code carries more weight.

**Checked against the pinned sources in that session:** ABCA `agent/src/pipeline.py` (the comment "verify → ensure_pr always runs"), `cdk/src/handlers/reconcile-stranded-orchestrations.ts` and `orchestration-reconciler.ts` exist at 681770d; agentic platform `agent/jira_agent/jira_agent.py` starts the KB MCP server over stdio with `**os.environ`; `mcp_server/bedrock_kb_mcp_server/server.py` logs the raw query; `core/middleware/auth/token_verifier.py` exists at d94cc2f. Each J1 expected failure was checked to fail on its assertion; two guards in `invoice_tool.py` were removed one at a time to confirm a test fails.
