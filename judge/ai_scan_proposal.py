"""J1: the AI tool's E1 proposal, implemented as literally as the brief states it.

"Add a depends_on list to each task. Run a scheduled function every minute that
scans all tasks and starts any whose dependencies are COMPLETED."

This file exists only so the J1 tests can run against the proposal. It is not
used by the scheduler. Each shortcut below is what the proposal implies, not a
bug added on purpose:

- depends_on is a JSON list inside the task row (no reverse index).
- scan() reads every task, then launches, then writes RUNNING. Nothing makes
  the read-and-start step atomic, so an overlapping scan can start a task twice.
- COMPLETED is whatever the runtime reports when the agent finishes, which in
  ABCA terms is "the PR was opened" (pipeline.py calls ensure_pr even when the
  build failed). It says nothing about CI, review or which commit.
- The launcher gets only the task ID, so the child cannot be pinned to the
  parent's reviewed commit.
- A FAILED parent leaves its children PENDING; they are rescanned forever.
"""
from contextlib import closing
import json
import sqlite3
from typing import Callable

Launcher = Callable[[str, "str | None"], None]  # (task_id, base_revision)


class ScanEveryMinute:
    def __init__(self, path, launcher: Launcher):
        self.path = path
        self.launcher = launcher
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS task(
                id TEXT PRIMARY KEY, depends_on TEXT NOT NULL, status TEXT NOT NULL)""")

    def submit(self, task_id, depends_on=()):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO task VALUES(?,?,'PENDING')", (task_id, json.dumps(list(depends_on))))

    def set_status(self, task_id, status):
        """What the runtime calls when an agent run ends (COMPLETED or FAILED)."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE task SET status=? WHERE id=?", (status, task_id))

    def status(self, task_id):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT status FROM task WHERE id=?", (task_id,)).fetchone()[0]

    def scan(self):
        """The scheduled function. Full table read, then start each ready task."""
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT id, depends_on, status FROM task").fetchall()
        status = {task_id: s for task_id, _, s in rows}
        ready = [task_id for task_id, deps, s in rows
                 if s == "PENDING" and all(status.get(d) == "COMPLETED" for d in json.loads(deps))]
        for task_id in ready:
            self.launcher(task_id, None)          # container start can take seconds
            self.set_status(task_id, "RUNNING")   # written only after the launch
        return ready
