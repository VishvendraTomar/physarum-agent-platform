# Update 1: Understand the platforms

Static reading of [ABCA at 681770d](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/tree/681770d5095e21c805d9678d94a9b2ccdc8b8e03) and [agentic-platform at d94cc2f](https://github.com/aws-samples/sample-agentic-platform/tree/d94cc2fe58f530e47a1c51e032fa30f269690198). No deployment. The most important findings: ABCA can open a PR even when verification fails; the pinned chat route does not fetch yesterday's history.

## U1. README typo → pull request

1. `cli/src/commands/submit.ts` selects the default coding workflow. `cli/src/api-client.ts#createTask` POSTs to the tasks endpoint with an optional idempotency key. `cdk/src/handlers/create-task.ts` reads Cognito identity/groups. `cdk/src/handlers/shared/create-task-core.ts` validates the request (repo/workflow and budget/turn inputs), looks up duplicate requests, checks user/team monthly budgets and screens input before creating a DynamoDB record and launching orchestration.
2. [`cdk/src/handlers/orchestrate-task.ts`](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/orchestrate-task.ts#L78-L189) loads the task and blueprint. `shared/orchestrator.ts#admissionControl` conditionally acquires a per-user slot in DynamoDB; at capacity the task queues. The code runs `shared/preflight.ts` for GitHub/repo access **before** hydration, then launches the selected isolation strategy via `shared/compute-strategy.ts`.
3. In [`agent/src/pipeline.py#run_task`](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/pipeline.py), `repo.py#setup_repo` prepares the checkout; `runner.py#run_agent` starts the agent with safety hooks and SDK turn/spend limits; `post_hooks.py` handles commit, verification and PR publication. The pipeline can open a PR even if build verification failed, for human review. Do not infer acceptance from PR creation.
4. DynamoDB stores the task record and event history. `agent/src/task_state.py` writes conditional state and heartbeat updates. The [orchestrator finalizer](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/orchestrator.ts#L1031-L1188) handles terminal state or a stale heartbeat and releases the slot; `cdk/src/handlers/reconcile-stranded-tasks.ts` handles stranded work. A pushed branch/PR may survive a crash; unpushed edits can be lost. Durable status is not durable execution of arbitrary filesystem edits.

## U2. “Summarise what we discussed yesterday”

1. [`agent/agentic_chat/server.py`](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/agent/agentic_chat/server.py#L22-L63) is the FastAPI adapter (paths below relative to `src/agentic_platform/`). Streaming uses **POST /stream** and SSE; `/invoke` and `/invocations` use a separate non-streaming path. `core/middleware/configure_middleware.py`, `core/middleware/auth/auth_middleware.py` and `core/middleware/request_context_middleware.py` handle middleware/authentication and request context. In the Cognito configuration, the bearer token becomes authenticated identity in request state; local and AgentCore modes use different auth handling.
2. `agent/agentic_chat/controller/agentic_chat_controller.py` owns request orchestration and holds the module-level agent instance. [`agent/agentic_chat/agent/agentic_chat_agent.py`](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/agent/agentic_chat/agent/agentic_chat_agent.py#L21-L79) passes request message text to the Strands streaming agent; converted events carry the session ID and stream back as SSE. The calculator is the attached tool in this agent. `core/client/llm_gateway/llm_gateway_client.py` delegates configuration to `litellm_gateway_client.py`; the model call uses the proxy endpoint/key, not a model provider credential or the user's incoming JWT.
3. **No durable conversation history is read or written on this route.** The session ID tags requests/events, not a lookup. Memory and retrieval gateways exist, but this chat implementation does not call them or fetch “yesterday.” Process-local state, if maintained by the SDK, is not durable or a demonstrated per-user guarantee; test two users and multiple replicas before relying on it.
4. A shared gateway gives one place for model policy, credential rotation, usage attribution and routing. It adds a network hop and a dependency whose timeouts, quotas and failures must be managed. Memory/retrieval gateways can scope and audit access; this route only demonstrates the model gateway.

## U3. Shared control plane, different runtimes

```text
Coding intake → durable orchestration → isolated repo worker → PR/review
Chat intake   → authenticated session → interactive agent   → SSE
                           ↓ both use scoped identities
             model gateway + usage, tool registry/policy,
                trace contract, tenant-scoped memory API
```

Keep queues, workspace/repo credentials, quotas by workload and memory namespaces separate. Coding gains central model allowlists and cost attribution. The hard part is adapting the long-running coding SDK and sandbox identity to proxy streaming, renewal, cancellation, and backpressure without losing semantics.

1. **Privilege or tenant crossover:** short-lived task/audience-scoped identities, no shared write credentials, tenant/workload-specific policy and namespaces.
2. **Shared-service blast radius/noisy neighbors:** separate budget and concurrency pools, reserved capacity for interactive chat, backpressure and circuit breakers.

**What was verified:** both key findings were checked against the pinned source. ABCA's pipeline opens a PR even after failed verification: `agent/src/pipeline.py` at 681770d says "verify → ensure_pr always runs" (line 604). The pinned chat route never calls the memory gateway: the files under `agent/agentic_chat/` import only memory data types (`core/models/memory_models`), never a memory client. The unedited AI prompt and reply for these checks are in [`update-1-ai-source-check.txt`](update-1-ai-source-check.txt). Neither service was run end to end.
