from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from telemetry import Event, Ledger

START = "2026-12-07T00:00:00+00:00"
END = "2026-12-14T00:00:00+00:00"

class Telemetry(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.l = Ledger(Path(tmp.name)/"events.db")

    def event(self, eid, kind, hour, **kw):
        return Event(kw.pop("tenant","one"),eid,kw.pop("trace","task-a"),kind,
                     f"2026-12-07T{hour}:00:00+00:00",**kw)

    def test_out_of_order_merge_and_replayed_delivery_keep_one_pr(self):
        merge = self.event("merge", "pr_merged", "05", pr_id="org/repo#8", expected_unchanged=True)
        self.assertTrue(self.l.record(merge))
        self.assertFalse(self.l.record(merge))
        self.l.record(self.event("opened","pr_opened","02",pr_id="org/repo#8"))
        self.l.record(self.event("submit","submitted","01"))
        stats = self.l.report("one",START,END)
        self.assertEqual(1,stats["merged_prs"])
        self.assertEqual(1,stats["unchanged_share_of_classified"])
        self.assertEqual([3600],stats["submit_to_first_pr_seconds"])
        self.assertEqual(0,stats["merged_traces_with_usage"])

    def test_usage_retries_count_real_cost_not_duplicate_delivery(self):
        for i in range(2):
            e = self.event(f"provider-call-{i}","model_usage","03",user_id="usr-1",agent_id="claude",
                           tokens=100,cost_microusd=200,attempt_id=str(i))
            self.l.record(e); self.l.record(e)
        for i in range(2):
            self.l.record(self.event(f"merge-{i}","pr_merged","04",pr_id=f"org/repo#{i}"))
        stats = self.l.report("one",START,END)
        self.assertEqual({"usr-1":200},stats["tokens_per_user"])
        self.assertEqual({"claude":200},stats["tokens_per_agent"])
        self.assertEqual(200,stats["cost_microusd_per_merged_pr_estimate"])
        self.assertIsNone(stats["unchanged_share_of_classified"])

    def test_tenant_scope_and_replay_manifest_are_metadata_only(self):
        for tenant in ("one", "two"):
            self.l.record(self.event("span","trace_step","05",tenant=tenant,span_id=tenant,
                                     stage="tool",status="timeout",version="tools-v2"))
        self.assertEqual(["one"],[e.span_id for e in self.l.timeline("one","task-a")])
        [manifest] = self.l.replay_manifest("one","task-a")
        self.assertEqual("recorded_fixture_only",manifest["strategy"])
        self.assertNotIn("payload",manifest)

    def test_conflicting_event_rejected(self):
        self.l.record(self.event("dup","submitted","01"))
        with self.assertRaises(ValueError):
            self.l.record(self.event("dup","submitted","02"))

    def test_missing_usage_is_not_a_true_zero(self):
        self.l.record(self.event("merge","pr_merged","05",pr_id="org/repo#8"))
        missing = self.l.report("one",START,END)
        self.assertIsNone(missing["cost_microusd_per_merged_pr_estimate"])
        self.assertEqual(0,missing["merged_traces_with_usage"])
        self.l.record(self.event("free","model_usage","04",user_id="usr-1",agent_id="agent",
                                 tokens=5,cost_microusd=0))
        observed = self.l.report("one",START,END)
        self.assertEqual(0,observed["cost_microusd_per_merged_pr_estimate"])
        self.assertEqual(1,observed["merged_traces_with_usage"])
        self.l.record(self.event("merge2","pr_merged","06",trace="task-b",pr_id="org/repo#9"))
        partial = self.l.report("one",START,END)
        self.assertIsNone(partial["cost_microusd_per_merged_pr_estimate"])
        self.assertEqual(1,partial["merged_traces_with_usage"])
        self.assertEqual(2,partial["merged_prs"])

    def test_z_suffix_timestamp_is_utc_on_every_supported_python(self):
        # Python 3.10's datetime.fromisoformat rejects "Z"; CI caught this on 3.10.
        self.assertEqual(Ledger._utc("2026-12-07T05:00:00+00:00"), Ledger._utc("2026-12-07T05:00:00Z"))
        with self.assertRaises(ValueError):
            Ledger._utc("2026-12-07T05:00:00")  # no timezone is still rejected
