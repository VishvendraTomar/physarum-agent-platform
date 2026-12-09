"""E4/P2: local event ledger for synthetic traces and metrics. No actions on replay."""
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

KINDS = {"submitted", "pr_opened", "pr_merged", "model_usage", "trace_step"}
STAGES = {"intake", "orchestration", "runtime", "model", "memory", "retrieval", "tool", "verification", "publish", "stream"}

@dataclass(frozen=True)
class Event:
    tenant: str
    event_id: str
    trace_id: str
    kind: str
    occurred_at: str
    attempt_id: str | None = None
    span_id: str | None = None
    parent_span_id: str | None = None
    stage: str | None = None
    version: str | None = None
    status: str | None = None
    user_id: str | None = None
    agent_id: str | None = None
    pr_id: str | None = None
    revision: str | None = None
    expected_unchanged: bool | None = None
    tokens: int | None = None
    cost_microusd: int | None = None

class Ledger:
    def __init__(self, path: str | Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS event(
                    tenant TEXT, event_id TEXT, trace_id TEXT, kind TEXT, at TEXT, body TEXT,
                    PRIMARY KEY(tenant,event_id)
                );
                CREATE INDEX IF NOT EXISTS event_trace ON event(tenant,trace_id,at,event_id);
                CREATE INDEX IF NOT EXISTS event_window ON event(tenant,kind,at);
            """)

    @staticmethod
    def _utc(value):
        # Python 3.10's fromisoformat rejects a trailing "Z"; 3.11+ accepts it.
        if isinstance(value, str) and value.endswith("Z"):
            value = value[:-1] + "+00:00"
        time = datetime.fromisoformat(value)
        if time.tzinfo is None:
            raise ValueError("event timestamp must include a timezone")
        return time.astimezone(timezone.utc)

    def record(self, e: Event) -> bool:
        # Production adapters must derive tenant and select non-sensitive values, not forward raw objects.
        if e.kind not in KINDS or not (e.tenant and e.event_id and e.trace_id):
            raise ValueError("invalid event")
        if e.kind.startswith("pr_") and not e.pr_id:
            raise ValueError("PR identifier required")
        if e.kind == "model_usage" and (
                not e.user_id or not e.agent_id or type(e.tokens) is not int or e.tokens < 0
                or type(e.cost_microusd) is not int or e.cost_microusd < 0):
            raise ValueError("usage needs attribution and non-negative integer units")
        if e.kind == "trace_step" and (not e.span_id or e.stage not in STAGES):
            raise ValueError("trace step requires a span and a known stage")
        at = self._utc(e.occurred_at).isoformat(timespec="microseconds")
        payload = asdict(e)
        payload["occurred_at"] = at
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with closing(sqlite3.connect(self.path)) as db, db:
            created = db.execute("INSERT OR IGNORE INTO event VALUES(?,?,?,?,?,?)",
                                 (e.tenant,e.event_id,e.trace_id,e.kind,at,body)).rowcount
            if not created and db.execute("SELECT body FROM event WHERE tenant=? AND event_id=?",
                                          (e.tenant,e.event_id)).fetchone()[0] != body:
                raise ValueError("event ID reused for different data")
            return bool(created)

    def _read(self, tenant, *, trace=None):
        sql = "SELECT body FROM event WHERE tenant=?"
        params = (tenant,)
        if trace is not None:
            sql += " AND trace_id=?"
            params += (trace,)
        with closing(sqlite3.connect(self.path)) as db:
            return [Event(**json.loads(row[0])) for row in
                    db.execute(sql + " ORDER BY at,event_id",params)]

    def timeline(self, tenant, trace_id):
        """A metadata-only timeline. No raw prompts, tool inputs, headers, or responses."""
        return self._read(tenant, trace=trace_id)

    def replay_manifest(self, tenant, trace_id):
        """Explain what would be stubbed; never contacts any provider or repeats an action."""
        return [
            {"stage": e.stage, "version": e.version, "span_id": e.span_id,
             "attempt_id": e.attempt_id, "parent_span_id": e.parent_span_id,
             "strategy": "recorded_fixture_only"}
            for e in self.timeline(tenant, trace_id) if e.kind == "trace_step"
        ]

    def report(self, tenant, start, end):
        """Half-open report windows. Late merges land on actual merge time, not receipt time."""
        start, end = self._utc(start), self._utc(end)
        if start >= end:
            raise ValueError("invalid report window")
        def in_window(e):
            return start <= self._utc(e.occurred_at) < end
        submitted, first_pr, merged, cost, users, agents = {}, {}, {}, {}, {}, {}
        for e in self._read(tenant):
            if e.kind == "submitted":
                submitted.setdefault(e.trace_id, e)
            if e.kind == "pr_opened":
                first_pr.setdefault(e.trace_id, e)
            if e.kind == "pr_merged":
                merged.setdefault(e.pr_id, e)
            if e.kind == "model_usage":
                cost[e.trace_id] = cost.get(e.trace_id,0) + e.cost_microusd
                if in_window(e):
                    users[e.user_id] = users.get(e.user_id,0) + e.tokens
                    agents[e.agent_id] = agents.get(e.agent_id,0) + e.tokens
        cohort = [e for e in merged.values() if in_window(e)]
        classified = [e for e in cohort if e.expected_unchanged is not None]
        traces = {e.trace_id for e in cohort}
        # Include retry spend once per logical trace, including when one task has two PRs.
        traces_with_usage = len(traces & cost.keys())
        # Row coverage is not proof of full billing reconciliation, but missing rows
        # cannot be represented as free attempts in the aggregate.
        estimate = (sum(cost[trace] for trace in traces) / len(cohort)
                    if cohort and traces_with_usage == len(traces) else None)
        times = []
        for key, first in first_pr.items():
            if key in submitted and in_window(first):
                delta = (self._utc(first.occurred_at)-self._utc(submitted[key].occurred_at)).total_seconds()
                if delta >= 0:
                    times.append(delta)
        return {"merged_prs": len(cohort), "classified_merged_prs": len(classified),
                "unchanged_share_of_classified": (
                    sum(e.expected_unchanged is True for e in classified)/len(classified) if classified else None),
                "cost_microusd_per_merged_pr_estimate": estimate,
                "merged_traces_with_usage": traces_with_usage,
                "tokens_per_user": users, "tokens_per_agent": agents,
                "submit_to_first_pr_seconds": sorted(times)}
