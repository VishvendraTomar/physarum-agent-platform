from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scheduler import Scheduler

SHA = "a" * 40

class Dependencies(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "tasks.db"
        self.s = Scheduler(self.path)

    def finish(self, claim, suffix=None, **kwargs):
        return self.s.finish(claim, f"event-{suffix or claim.task_id}", accepted=True,
                             branch=f"agent/{claim.task_id}", revision=SHA, now=2, **kwargs)

    def test_waits_for_every_parent_then_bases_child_on_pinned_sha(self):
        self.s.submit("a", "repo")
        self.s.submit("b", "repo")
        self.s.submit("c", "repo", depends_on=["a","b"], code_parent="a")
        a, b = self.s.claim(now=1), self.s.claim(now=1)
        self.assertIsNone(self.s.claim(now=1))
        self.assertTrue(self.finish(a))
        self.assertEqual("WAITING", self.s.status("c"))
        self.assertTrue(self.finish(b))
        c = self.s.claim(now=3)
        self.assertEqual(("c","agent/a",SHA),(c.task_id,c.base_branch,c.base_revision))

    def test_duplicate_event_and_simultaneous_claims_admit_child_once(self):
        self.s.submit("a", "repo")
        self.s.submit("b", "repo", depends_on=["a"], code_parent="a")
        a = self.s.claim(now=1)
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(1, sum(pool.map(lambda _: self.finish(a), range(8))))
            results = list(pool.map(lambda _: self.s.claim(now=3), range(8)))
        self.assertEqual(["b"], [x.task_id for x in results if x])

    def test_retry_recovers_after_restart_and_fences_stale_delivery(self):
        self.s.submit("a", "repo")
        self.s.submit("b", "repo", depends_on=["a"])
        old = self.s.claim(now=1, ttl=2)
        replacement = Scheduler(self.path)
        new = replacement.claim(now=3, ttl=10)
        self.assertNotEqual(old.token,new.token)
        self.assertFalse(replacement.finish(old,"old",accepted=True,branch="agent/a",revision=SHA,now=4))
        self.assertEqual("WAITING", replacement.status("b"))
        self.assertTrue(replacement.finish(new,"accepted",accepted=True,branch="agent/a",revision=SHA,now=4))
        self.assertEqual("b", replacement.claim(now=5).task_id)

    def test_failed_parent_blocks_descendants_and_future_submissions(self):
        self.s.submit("a", "repo")
        self.s.submit("b", "repo", depends_on=["a"])
        self.s.submit("c", "repo", depends_on=["b"])
        a = self.s.claim(now=1)
        self.assertTrue(self.s.finish(a,"failed",accepted=False,now=2))
        self.s.submit("d", "repo", depends_on=["a"])
        self.assertEqual(["BLOCKED"]*3,[self.s.status(i) for i in "bcd"])
        self.assertIsNone(self.s.claim(now=3))

    def test_immutable_dependencies_rule_out_cycles_and_cross_repo_source(self):
        with self.assertRaises(ValueError):
            self.s.submit("a","repo",depends_on=["a"])
        with self.assertRaises(ValueError):
            self.s.submit("a","repo",depends_on=["missing"])
        self.s.submit("a","repo")
        with self.assertRaises(ValueError):
            self.s.submit("b","other",depends_on=["a"],code_parent="a")
        self.s.submit("b","repo",depends_on=["a"])
        with self.assertRaises(ValueError):
            self.s.submit("a","repo",depends_on=["b"])

    def test_renewal_postpones_reclaim(self):
        self.s.submit("a","repo")
        a = self.s.claim(now=1,ttl=2)
        self.assertTrue(self.s.renew(a,now=2,ttl=10))
        self.assertIsNone(self.s.claim(now=3))
        self.assertEqual("a", self.s.claim(now=12).task_id)

    def test_missing_build_evidence_cannot_unblock_child(self):
        self.s.submit("a", "repo")
        self.s.submit("b", "repo", depends_on=["a"], code_parent="a")
        a = self.s.claim(now=1)
        for observed, approved in ((None, SHA), (False, SHA), (True, "b" * 40), (True, None)):
            self.assertFalse(self.s.accept_reviewed_handoff(
                a, "review-1", task_completed=True, build_passed=observed, branch="agent/a",
                published_revision=SHA, build_revision=SHA, reviewed_revision=approved, now=2))
            self.assertEqual("WAITING", self.s.status("b"))
        self.assertTrue(self.s.accept_reviewed_handoff(
            a, "review-1", task_completed=True, build_passed=True, branch="agent/a",
            published_revision=SHA, build_revision=SHA, reviewed_revision=SHA, now=2))
        self.assertEqual("b", self.s.claim(now=3).task_id)

    def test_exact_expiry_fences_acceptance_and_renewal(self):
        self.s.submit("a", "repo")
        self.s.submit("b", "repo", depends_on=["a"], code_parent="a")
        a = self.s.claim(now=1, ttl=2)
        with patch("scheduler.time.time", return_value=3):
            self.assertFalse(self.s.renew(a))
            self.assertFalse(self.s.accept_reviewed_handoff(
                a, "review-1", task_completed=True, build_passed=True, branch="agent/a",
                published_revision=SHA, build_revision=SHA, reviewed_revision=SHA))
        self.assertEqual("WAITING", self.s.status("b"))
        current = self.s.claim(now=3)
        self.assertNotEqual(a.token, current.token)
        self.assertTrue(self.s.accept_reviewed_handoff(
            current, "review-2", task_completed=True, build_passed=True, branch="agent/a",
            published_revision=SHA, build_revision=SHA, reviewed_revision=SHA, now=4))
        self.assertEqual(SHA, self.s.claim(now=5).base_revision)

    def test_green_pr_changed_after_review_requires_approval_of_new_head(self):
        old_head, new_head = "a" * 40, "b" * 40
        self.s.submit("a", "repo")
        self.s.submit("b", "repo", depends_on=["a"], code_parent="a")
        a = self.s.claim(now=1)
        observed = dict(task_completed=True, build_passed=True, branch="agent/a",
                        published_revision=new_head, build_revision=new_head)
        self.assertFalse(self.s.accept_reviewed_handoff(
            a, "old-review", reviewed_revision=old_head, now=2, **observed))
        self.assertEqual("WAITING", self.s.status("b"))
        self.assertIsNone(self.s.claim(now=2))
        self.assertTrue(self.s.accept_reviewed_handoff(
            a, "new-review", reviewed_revision=new_head, now=3, **observed))
        b = self.s.claim(now=4)
        self.assertEqual(("b", "agent/a", new_head), (b.task_id, b.base_branch, b.base_revision))

    def test_green_build_from_old_head_cannot_release_new_approved_head(self):
        old_head, new_head = "a" * 40, "b" * 40
        self.s.submit("a", "repo")
        self.s.submit("b", "repo", depends_on=["a"], code_parent="a")
        a = self.s.claim(now=1)
        evidence = dict(task_completed=True, build_passed=True, branch="agent/a",
                        published_revision=new_head, reviewed_revision=new_head)
        for build_revision in (None, old_head):
            self.assertFalse(self.s.accept_reviewed_handoff(
                a, "review/2", build_revision=build_revision, now=2, **evidence))
            self.assertEqual("WAITING", self.s.status("b"))
            self.assertIsNone(self.s.claim(now=2))
        self.assertTrue(self.s.accept_reviewed_handoff(
            a, "review/2", build_revision=new_head, now=3, **evidence))
        self.assertEqual(new_head, self.s.claim(now=4).base_revision)
