"""In-memory stand-in for the parts of the Supabase client ReconLoop uses."""

from types import SimpleNamespace


def _sort_key(row, column):
    if "->" not in column:
        return str(row.get(column, ""))
    outer, inner = column.split("->")
    value = row.get(outer)
    return value.get(inner, -1) if isinstance(value, dict) else -1


class FakeQuery:
    def __init__(self, database, table):
        self._db, self._table = database, table
        self._rows = list(database.tables.get(table, []))
        self._insert = None
        self._count = None
        self._order = []
        self._window = None

    def select(self, *_columns, count=None):
        self._count = count
        return self

    def insert(self, rows):
        self._insert = rows if isinstance(rows, list) else [rows]
        return self

    def eq(self, column, value):
        self._rows = [r for r in self._rows if r.get(column) == value]
        return self

    def in_(self, column, values):
        self._rows = [r for r in self._rows if r.get(column) in values]
        return self

    def order(self, column, desc=False, nullsfirst=None):
        self._order.append((column, desc))  # as in PostgREST: first call is primary
        return self

    def limit(self, count):
        return self.range(0, count - 1)

    def range(self, first, last):
        self._window = slice(first, last + 1)
        return self

    def execute(self):
        self._db.calls.append((self._table, "insert" if self._insert else "select"))
        if self._table in self._db.broken:
            raise ConnectionError("getaddrinfo failed for secret-host.supabase.co")
        if self._insert is None:
            for column, desc in reversed(self._order):
                self._rows.sort(key=lambda r: _sort_key(r, column), reverse=desc)
            return SimpleNamespace(
                data=self._rows[self._window or slice(None)],
                count=len(self._rows) if self._count else None,
            )
        stored = [dict(row) for row in self._insert]
        for row in stored:
            if self._table == "recon_runs":
                index = len(self._db.tables.get("recon_runs", [])) + 1
                row.update(run_id=f"run-{index}", created_at=f"2026-01-{index:02d}")
        self._db.tables.setdefault(self._table, []).extend(stored)
        return SimpleNamespace(data=stored, count=None)


class FakeSupabase:
    def __init__(self, tables=None, broken=()):
        self.tables = tables or {}
        self.broken = set(broken)
        self.calls = []

    def table(self, name):
        return FakeQuery(self, name)
