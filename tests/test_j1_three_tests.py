"""J1: the three tests I would ask for before trusting the "scan every minute" design.

Each requirement runs twice:
- against judge/ai_scan_proposal.py (the AI's design). These are marked
  expectedFailure: the suite stays green, and unittest prints "expected failure"
  to show the test catches the flaw. If someone fixes the proposal, the run
  reports "unexpected success" and the marker should come off.
- against scheduler.py (my E1 design), where the same requirement must pass.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, expectedFailure

from judge.ai_scan_proposal import ScanEveryMinute
from scheduler import Scheduler

REVIEWED_SHA = "c" * 40


class _Tmp(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


class AIProposal(_Tmp):
    def setUp(self):
        super().setUp()
        self.launches = []
        self.overlap = None  # set by a test to run a second scan mid-launch
        self.s = ScanEveryMinute(self.dir / "scan.db", self._launch)
        self.s.submit("A")
        self.s.submit("B", depends_on=["A"])

    def _launch(self, task_id, base_revision):
        self.launches.append((task_id, base_revision))
        if self.overlap:
            run, self.overlap = self.overlap, None
            run()

    @expectedFailure
    def test_1_child_starts_exactly_once_when_scans_overlap(self):
        # The 10:01 scan is still starting B's container when the 10:02 scan fires.
        self.s.set_status("A", "COMPLETED")
        self.overlap = self.s.scan
        self.s.scan()
        self.assertEqual(["B"], [t for t, _ in self.launches])

    @expectedFailure
    def test_2_child_waits_for_accepted_parent_and_starts_from_its_commit(self):
        # A's agent finished and opened a PR, but CI is red and nobody approved it.
        # In this design the runtime still reports COMPLETED.
        self.s.set_status("A", "COMPLETED")
        self.s.scan()
        self.assertEqual([], self.launches, "B started on top of an unaccepted parent")

    @expectedFailure
    def test_3_failed_parent_blocks_child_visibly(self):
        self.s.set_status("A", "FAILED")
        for _ in range(3):  # three minutes of scans
            self.s.scan()
        self.assertEqual("BLOCKED", self.s.status("B"), "B sits in PENDING forever")


class MyScheduler(_Tmp):
    def setUp(self):
        super().setUp()
        self.s = Scheduler(self.dir / "tasks.db")
        self.s.submit("A", "repo")
        self.s.submit("B", "repo", depends_on=["A"], code_parent="A")
        self.a = self.s.claim(now=1)

    def _accept(self, event="review/A", **override):
        evidence = dict(task_completed=True, build_passed=True, branch="agent/A",
                        published_revision=REVIEWED_SHA, build_revision=REVIEWED_SHA,
                        reviewed_revision=REVIEWED_SHA, now=2)
        evidence.update(override)
        return self.s.accept_reviewed_handoff(self.a, event, **evidence)

    def test_1_child_starts_exactly_once_when_scans_overlap(self):
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(1, sum(pool.map(lambda _: self._accept(), range(8))))
            claims = [c for c in pool.map(lambda _: self.s.claim(now=3), range(8)) if c]
        self.assertEqual(["B"], [c.task_id for c in claims])

    def test_2_child_waits_for_accepted_parent_and_starts_from_its_commit(self):
        self.assertFalse(self._accept(build_passed=False))      # PR open, CI red
        self.assertFalse(self._accept(reviewed_revision=None))  # CI green, no approval
        self.assertEqual("WAITING", self.s.status("B"))
        self.assertIsNone(self.s.claim(now=3))
        self.assertTrue(self._accept())
        b = self.s.claim(now=3)
        self.assertEqual(("B", REVIEWED_SHA), (b.task_id, b.base_revision))

    def test_3_failed_parent_blocks_child_visibly(self):
        self.assertTrue(self.s.finish(self.a, "failed/A", accepted=False, now=2))
        self.assertEqual("BLOCKED", self.s.status("B"))
        self.assertIsNone(self.s.claim(now=3))
        # Edges can only point at tasks that already exist, so a cycle cannot be submitted.
        with self.assertRaises(ValueError):
            self.s.submit("A", "repo", depends_on=["B"])
