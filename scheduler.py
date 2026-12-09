"""E1: standalone, local dependency coordinator; no worker or cloud credentials."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS task (
 id TEXT PRIMARY KEY, repository TEXT NOT NULL, code_parent TEXT REFERENCES task(id),
 state TEXT NOT NULL, branch TEXT, revision TEXT, outcome_event TEXT UNIQUE,
 claim_token TEXT, lease_until REAL, reason TEXT
);
CREATE TABLE IF NOT EXISTS dependency (
 child TEXT NOT NULL REFERENCES task(id), parent TEXT NOT NULL REFERENCES task(id),
 PRIMARY KEY (child, parent)
);
CREATE INDEX IF NOT EXISTS dependency_parent ON dependency(parent, child);
CREATE INDEX IF NOT EXISTS ready_task ON task(state, lease_until, id);
"""

def handoff_is_eligible(*, task_completed: bool, build_passed: bool | None,
                        build_revision: str | None, reviewed_revision: str | None, published_revision: str) -> bool:
    """A missing build verdict or approval for a different revision is not acceptance."""
    return (task_completed is True and build_passed is True
            and bool(published_revision)
            and build_revision == reviewed_revision == published_revision)


@dataclass(frozen=True)
class Claim:
    task_id: str
    repository: str
    token: str
    lease_until: float
    base_branch: str | None
    base_revision: str | None

class Scheduler:
    def __init__(self, path: str | Path):
        self.path = path
        with self._tx() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _tx(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def submit(self, task_id: str, repository: str, *, depends_on=(), code_parent=None):
        parents = tuple(dict.fromkeys(depends_on))
        if task_id in parents or not task_id or not repository:
            raise ValueError("invalid task or self-dependency")
        if code_parent is not None and code_parent not in parents:
            raise ValueError("code parent must also be a dependency")
        with self._tx() as db:
            if db.execute("SELECT 1 FROM task WHERE id=?", (task_id,)).fetchone():
                raise ValueError("task ID already exists")
            rows = []
            for parent in parents:
                row = db.execute("SELECT * FROM task WHERE id=?", (parent,)).fetchone()
                if not row:
                    raise ValueError(f"unknown prerequisite: {parent}")
                if parent == code_parent and row["repository"] != repository:
                    raise ValueError("code parent must use the same repository")
                rows.append(row)
            failed = next((r["id"] for r in rows if r["state"] in {"FAILED", "BLOCKED"}), None)
            state = ("BLOCKED" if failed else "READY" if
                     all(r["state"] == "ACCEPTED" for r in rows) else "WAITING")
            db.execute("INSERT INTO task(id,repository,code_parent,state,reason) VALUES(?,?,?,?,?)",
                       (task_id, repository, code_parent, state, f"upstream: {failed}" if failed else None))
            db.executemany("INSERT INTO dependency VALUES(?,?)", ((task_id,p) for p in parents))

    def claim(self, *, now=None, ttl=60.0) -> Claim | None:
        if ttl <= 0:
            raise ValueError("lease duration must be positive")
        with self._tx() as db:
            now = time.time() if now is None else now
            row = db.execute("""SELECT t.id, t.repository, p.branch, p.revision
                FROM task t LEFT JOIN task p ON t.code_parent=p.id
                WHERE t.state='READY' OR (t.state='RUNNING' AND t.lease_until<=?)
                ORDER BY CASE t.state WHEN 'RUNNING' THEN 0 ELSE 1 END,t.id LIMIT 1""", (now,)).fetchone()
            if row is None:
                return None
            token, expiry = uuid4().hex, now + ttl
            db.execute("UPDATE task SET state='RUNNING',claim_token=?,lease_until=? WHERE id=?",
                       (token, expiry, row["id"]))
            return Claim(row["id"], row["repository"], token, expiry, row["branch"], row["revision"])

    def renew(self, claim: Claim, *, now=None, ttl=60.0) -> bool:
        if ttl <= 0:
            raise ValueError("lease duration must be positive")
        with self._tx() as db:
            now = time.time() if now is None else now
            return db.execute("""UPDATE task SET lease_until=?
                WHERE id=? AND state='RUNNING' AND claim_token=? AND lease_until>?""",
                (now+ttl, claim.task_id, claim.token, now)).rowcount == 1

    def accept_reviewed_handoff(self, claim: Claim, event_id: str, *, task_completed: bool,
                                build_passed: bool | None, branch: str, published_revision: str,
                                build_revision: str | None, reviewed_revision: str | None, now=None) -> bool:
        """Adapter seam: only eligible evidence reaches the terminal transition."""
        if not handoff_is_eligible(task_completed=task_completed, build_passed=build_passed,
                                   build_revision=build_revision, reviewed_revision=reviewed_revision,
                                   published_revision=published_revision):
            return False
        return self.finish(claim, event_id, accepted=True, branch=branch,
                           revision=published_revision, now=now)

    def finish(self, claim: Claim, event_id: str, *, accepted: bool, branch=None, revision=None, now=None) -> bool:
        """Accept an immutable, approved handoff or terminally fail the task."""
        if type(accepted) is not bool:
            raise ValueError("accepted must be a boolean")
        if not event_id:
            raise ValueError("event ID is required")
        if accepted and (not branch or not isinstance(revision, str) or
                         not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision)):
            raise ValueError("acceptance requires source branch and full commit ID")
        if not accepted and (branch is not None or revision is not None):
            raise ValueError("a failed task cannot publish a handoff")
        with self._tx() as db:
            now = time.time() if now is None else now
            event = db.execute("SELECT * FROM task WHERE outcome_event=?", (event_id,)).fetchone()
            state = "ACCEPTED" if accepted else "FAILED"
            if event:
                if (event["id"], event["state"], event["branch"], event["revision"]) != (
                        claim.task_id,state,branch,revision):
                    raise ValueError("event ID reused with a different payload")
                return False
            changed = db.execute("""UPDATE task SET state=?,branch=?,revision=?,outcome_event=?,
                  claim_token=NULL,lease_until=NULL WHERE id=? AND state='RUNNING'
                  AND claim_token=? AND lease_until>?""",
                  (state,branch,revision,event_id,claim.task_id,claim.token,now)).rowcount
            if not changed:
                return False
            if accepted:
                db.execute("""UPDATE task AS t SET state='READY' WHERE t.state='WAITING'
                  AND t.id IN (SELECT child FROM dependency WHERE parent=?)
                  AND NOT EXISTS (SELECT 1 FROM dependency d JOIN task p ON p.id=d.parent
                                  WHERE d.child=t.id AND p.state<>'ACCEPTED')""", (claim.task_id,))
            else:
                db.execute("""WITH RECURSIVE downstream(id) AS (
                    SELECT child FROM dependency WHERE parent=?
                    UNION SELECT d.child FROM dependency d JOIN downstream x ON d.parent=x.id
                  ) UPDATE task SET state='BLOCKED',reason=?
                    WHERE state='WAITING' AND id IN (SELECT id FROM downstream)""",
                    (claim.task_id,f"upstream: {claim.task_id}"))
            return True

    def status(self, task_id):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT state FROM task WHERE id=?", (task_id,)).fetchone()
            if not row:
                raise KeyError(task_id)
            return row[0]
