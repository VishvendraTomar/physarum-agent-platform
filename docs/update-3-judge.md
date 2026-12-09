# Update 3: Judge AI work

## J1. A minute-by-minute scan of all tasks

Keep explicit dependencies and the notion of eligibility. Replace the full-table scan with dependency-indexed processing on a verified terminal event. Keep a bounded reconciler over indexed stale work to catch missed events. A scan races another scan unless claiming and changing state are atomic. It also grows with total history, not the amount of work becoming ready. More importantly, `COMPLETED` says too little: an opened PR may have failing checks, and a merge need not mean the expected change was accepted. Here the accepted output is a verified, pinned source commit with explicit policy provenance.

Executable tests in `tests/test_scheduler.py`:

1. A child remains waiting until both parents are accepted, then claims the declared code parent's exact SHA.
2. Duplicate completion delivery and simultaneous claimers produce a single current lease for the child.
3. An expired runtime is reclaimed after restart. Its stale completion cannot unblock the child.

Also test failed ancestors, self/unknown/cross-repo references, and lease renewal. A production test must drive an actual double delivery and a crash between the state transition and queue publication. Passing SQLite tests does not prove distributed dispatch.

## J3. “All 40 tests pass”

1. Inspect the actual diff and emitted event fields first. Reject logging raw prompts, credentials or billing/customer payloads.
2. Verify that merge, model usage and task events are wired to their authoritative producer. Check identities, real timestamp semantics, stable IDs and whether failures are silently swallowed.
3. Run a disposable integration scenario: duplicate usage, retried work, merge event arriving before open, late usage delivery and a trace from a second tenant. Compare raw events against the report. Then inspect DB indexes and test load with representative cardinality.
4. Verify that CI ran the intended commit and test suite. Reject double counting, privacy violations, misleading missing-data treatment or an implementation only shown to work against mocks.

The implementing agent can self-check syntax and obvious failures. A second reviewer should try to break the assumptions and test independently. A person signs off metric definitions, privacy rules and merge risk.

## Reflection prompt (candidate to personalize)

Contrast “the PR exists” with “the result is ready for downstream use.” Write the concrete source finding that changed your first assumption and how it changed the dependency boundary. Keep it to five lines.

**What I verified myself:** Candidate to fill after checking the source and rerunning the tests. Keep actual AI prompts/replies or approved share links separately.
