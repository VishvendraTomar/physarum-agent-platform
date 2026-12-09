# AI prompt log and verification notes

This file records the task-specific AI research prompts used, what came back, and what was checked. It does not claim the candidate personally ran anything. This log is not a replacement for the original chat transcript the brief requests. Before submission, add the shareable original conversations or permitted unedited prompt/reply pairs for all three updates after checking that unrelated private content is not disclosed.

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

## Update 3: assess the AI proposal

The dependency proposal under J1 came from the assignment itself, not a prompt run by this assistant. J3 was analyzed directly in this conversation.

**Approach:** Turn the proposal into falsifiable checks: all prerequisites vs any, concurrent/duplicate release, and an expired worker trying to report completion. Treat a green local suite as evidence about local logic, not proof of exactly-once external behavior or production integration.

**Still for me to verify (candidate):** Open the upstream lines, rerun one test with deliberately bad evidence, and describe one result in my own words per update. Capture the original shareable conversations or prompt/reply excerpts without inventing anything.
