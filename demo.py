"""Simulate a benign A -> B handoff without starting an agent."""
from pathlib import Path
from tempfile import TemporaryDirectory

from scheduler import Scheduler
from telemetry import Event, Ledger

with TemporaryDirectory() as tmp:
    path = Path(tmp)
    scheduler = Scheduler(path / "tasks.db")
    scheduler.submit("A", "example/orders")
    scheduler.submit("B", "example/orders", depends_on=["A"], code_parent="A")
    print("Before A is accepted:", scheduler.status("B"))
    a = scheduler.claim(now=1)
    reviewed_old = "a" * 40
    published_new = "b" * 40
    candidate = dict(task_completed=True, branch="agent/add-column",
                     published_revision=published_new, now=2)
    assert not scheduler.accept_reviewed_handoff(
        a, "review/old", build_passed=True, build_revision=published_new, reviewed_revision=reviewed_old, **candidate)
    assert scheduler.status("B") == "WAITING"
    assert scheduler.claim(now=2) is None
    print("A's head changed after review: old approval rejected; B is still WAITING")
    assert not scheduler.accept_reviewed_handoff(
        a, "review/stale-ci", build_passed=True, build_revision=reviewed_old,
        reviewed_revision=published_new, **candidate)
    assert scheduler.status("B") == "WAITING"
    print("A2 is approved but only A1 passed CI: B is still WAITING")
    assert scheduler.accept_reviewed_handoff(
        a, "review/new", build_passed=True, build_revision=published_new, reviewed_revision=published_new, **candidate)
    b = scheduler.claim(now=3)
    assert b.base_revision == published_new
    print(f"New head approved: {b.task_id} starts from {b.base_branch} at {b.base_revision}")
    ledger = Ledger(path / "events.db")
    ledger.record(Event("example", "event/1", "trace/1", "trace_step", "2026-12-09T10:00:00Z",
                        span_id="span/1", stage="model", version="mock-v1", status="timeout"))
    print("Fixture-only replay manifest:", ledger.replay_manifest("example", "trace/1"))
