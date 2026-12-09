"""Simulate a benign A -> B handoff without starting an agent."""
from pathlib import Path
from tempfile import TemporaryDirectory

from scheduler import Scheduler, handoff_is_eligible
from telemetry import Event, Ledger

with TemporaryDirectory() as tmp:
    path = Path(tmp)
    scheduler = Scheduler(path / "tasks.db")
    scheduler.submit("A", "example/orders")
    scheduler.submit("B", "example/orders", depends_on=["A"], code_parent="A")
    print("Before A is accepted:", scheduler.status("B"))
    a = scheduler.claim(now=1)
    revision = "a" * 40
    assert not handoff_is_eligible(task_completed=True, build_passed=None,
                                   reviewed_revision=revision, published_revision=revision)
    assert handoff_is_eligible(task_completed=True, build_passed=True,
                               reviewed_revision=revision, published_revision=revision)
    scheduler.finish(a, "review/1", accepted=True, branch="agent/add-column", revision=revision, now=2)
    b = scheduler.claim(now=3)
    print(f"After acceptance: {b.task_id} starts from {b.base_branch} at {b.base_revision}")
    ledger = Ledger(path / "events.db")
    ledger.record(Event("example", "event/1", "trace/1", "trace_step", "2026-12-09T10:00:00Z",
                        span_id="span/1", stage="model", version="mock-v1", status="timeout"))
    print("Fixture-only replay manifest:", ledger.replay_manifest("example", "trace/1"))
