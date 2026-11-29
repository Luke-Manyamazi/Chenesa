"""
In-memory stand-in for the supabase-py client, covering the query builder
calls Chenesa uses. Lets the API be tested end-to-end without a database.
"""
from __future__ import annotations

import copy
import re
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

# embedded relation name → (foreign key column on this table)
RELATIONS = {"email_accounts": "account_id", "teams": "team_id"}


class Result(SimpleNamespace):
    pass


class Query:
    def __init__(self, db: "FakeSupabase", table: str):
        self.db, self.table = db, table
        self.filters: list = []
        self.op = "select"
        self.payload = None
        self.cols = "*"
        self.count = None
        self._single = False
        self._order = None
        self._limit = None

    # building
    def select(self, cols="*", count=None):
        self.cols, self.count = cols, count
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, c, v):  self.filters.append(lambda r: r.get(c) == v); return self
    def neq(self, c, v): self.filters.append(lambda r: r.get(c) != v); return self
    def gte(self, c, v): self.filters.append(lambda r: r.get(c) is not None and str(r.get(c)) >= str(v)); return self
    def lte(self, c, v): self.filters.append(lambda r: r.get(c) is not None and str(r.get(c)) <= str(v)); return self
    def lt(self, c, v):  self.filters.append(lambda r: r.get(c) is not None and str(r.get(c)) < str(v)); return self
    def ilike(self, c, v): self.filters.append(lambda r: str(r.get(c) or "").lower() == str(v).lower()); return self

    def is_(self, c, v):
        want_null = str(v).lower() == "null"
        self.filters.append(lambda r: (r.get(c) is None) == want_null)
        return self

    def order(self, col, desc=False):
        self._order = (col, desc)
        return self

    def limit(self, n):
        self._limit = n
        return self

    def single(self):
        self._single = True
        return self

    # executing
    def _match(self):
        return [r for r in self.db.tables.setdefault(self.table, []) if all(f(r) for f in self.filters)]

    def _embed(self, row):
        out = copy.deepcopy(row)
        for rel, cols in re.findall(r"(\w+)\(([^)]*)\)", self.cols or ""):
            fk = RELATIONS.get(rel)
            target = next((t for t in self.db.tables.get(rel, []) if t.get("id") == row.get(fk)), None)
            out[rel] = copy.deepcopy(target) if target else None
        return out

    def execute(self):
        rows = self.db.tables.setdefault(self.table, [])
        if self.op == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            inserted = []
            for item in items:
                row = {**self.db.defaults(self.table), **copy.deepcopy(item)}
                row.setdefault("id", str(uuid.uuid4()))
                self.db.check_unique(self.table, row)
                rows.append(row)
                inserted.append(copy.deepcopy(row))
            return Result(data=inserted, count=len(inserted))
        if self.op == "update":
            matched = self._match()
            for r in matched:
                r.update(copy.deepcopy(self.payload))
            return Result(data=copy.deepcopy(matched), count=len(matched))
        if self.op == "delete":
            matched = self._match()
            self.db.tables[self.table] = [r for r in rows if r not in matched]
            self.db.cascade(self.table, [m.get("id") for m in matched])
            return Result(data=copy.deepcopy(matched), count=len(matched))
        matched = [self._embed(r) for r in self._match()]
        if self._order:
            col, desc = self._order
            matched.sort(key=lambda r: str(r.get(col) or ""), reverse=desc)
        if self._limit:
            matched = matched[: self._limit]
        if self._single:
            return Result(data=matched[0] if matched else None, count=len(matched))
        return Result(data=matched, count=len(matched))


class FakeAuthAdmin:
    def __init__(self, db):
        self.db = db
        self.invited: list[str] = []
        self.deleted: list[str] = []

    def invite_user_by_email(self, email, options=None):
        self.invited.append(email)

    def delete_user(self, user_id):
        self.deleted.append(user_id)
        self.db.tables["profiles"] = [p for p in self.db.tables.get("profiles", []) if p["id"] != user_id]
        self.db.cascade("profiles", [user_id])


class FakeSupabase:
    def __init__(self):
        self.tables: dict[str, list[dict]] = {}
        self.auth = SimpleNamespace(admin=FakeAuthAdmin(self))

    def table(self, name):
        return Query(self, name)

    @staticmethod
    def defaults(table):
        now = datetime.now(timezone.utc).isoformat()
        return {
            "profiles": {"subscription_plan": "free", "old_read_days": 180, "is_admin": False,
                         "auto_clean_enabled": False, "auto_clean_mode": "safe", "created_at": now},
            "payments": {"status": "pending", "period": "monthly", "created_at": now},
            "email_accounts": {"enabled": True, "created_at": now, "imap_port": 993},
            "team_members": {"status": "invited", "invited_at": now, "user_id": None},
            "teams": {"name": "My team", "created_at": now},
            "deleted_emails": {"restored_at": None},
            "cleaning_runs": {"trigger": "manual"},
        }.get(table, {})

    def check_unique(self, table, row):
        if table == "team_members":
            for r in self.tables.get(table, []):
                if r is not row and r["team_id"] == row["team_id"] and r["email"] == row["email"]:
                    raise Exception("duplicate key")

    def cascade(self, table, ids):
        children = {
            "profiles": [("email_accounts", "user_id"), ("cleaning_runs", "user_id"), ("payments", "user_id"),
                         ("teams", "owner_id"), ("team_members", "user_id"), ("keep_rules", "user_id")],
            "teams": [("team_members", "team_id")],
            "email_accounts": [("cleaning_runs", "account_id")],
            "cleaning_runs": [("deleted_emails", "run_id")],
        }.get(table, [])
        for child, fk in children:
            gone = [r for r in self.tables.get(child, []) if r.get(fk) in ids]
            self.tables[child] = [r for r in self.tables.get(child, []) if r.get(fk) not in ids]
            self.cascade(child, [g.get("id") for g in gone])

    # helpers for tests
    def add(self, table, **row):
        return self.table(table).insert(row).execute().data[0]

    def rows(self, table):
        return self.tables.get(table, [])
