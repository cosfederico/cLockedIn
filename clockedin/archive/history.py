"""Change history (audit) with undo, and restoring a month's data from a document snapshot (plan §9bis)."""
import datetime as dt
import json

from clockedin.db import AUDITED, origin, transaction

KEYS = {'day': ('date',), 'segment': ('id',), 'day_schedule_override': ('date', 'scope')}


def _cols(cols) -> str:
    """Quoted column list (names come from our own schema, e.g. "end")."""
    return ', '.join(f'"{c}"' for c in cols)


class UndoError(RuntimeError):
    pass


def history(conn, limit: int = 500, origin_name: str | None = None) -> list:
    sql = 'SELECT * FROM audit' + (' WHERE origin = ?' if origin_name else '') + ' ORDER BY id DESC LIMIT ?'
    return list(conn.execute(sql, ((origin_name,) if origin_name else ()) + (limit,)))


def _columns(conn, table: str) -> set[str]:
    """The table's columns now: older audit rows and snapshots may name columns since removed, or lack new ones."""
    return {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}


def _same(current: dict | None, logged: dict | None) -> bool:
    """The row is as the audit left it, on the columns both know."""
    if current is None or logged is None:
        return current is logged
    return all(current[k] == v for k, v in logged.items() if k in current)


def _current(conn, table: str, row: dict) -> dict | None:
    keys = KEYS[table]
    r = conn.execute(f'SELECT * FROM {table} WHERE ' + ' AND '.join(f'"{k}" = ?' for k in keys),
                     [row[k] for k in keys]).fetchone()
    return dict(r) if r else None


def undo(conn, audit_id: int) -> int:
    """Undo the operation the entry belongs to (its whole batch, or the single change). Refused if any row
    changed again afterwards: undo the later change first. Returns the number of changes reverted."""
    entry = conn.execute('SELECT * FROM audit WHERE id = ?', (audit_id,)).fetchone()
    if entry is None:
        raise UndoError('change not found')
    entries = (list(conn.execute('SELECT * FROM audit WHERE batch = ? ORDER BY id DESC', (entry['batch'],)))
               if entry['batch'] else [entry])
    with origin(conn, 'undo'), transaction(conn):
        for e in entries:
            table = e['table_name']
            if table not in AUDITED:
                continue
            before = json.loads(e['before']) if e['before'] else None
            after = json.loads(e['after']) if e['after'] else None
            key_row = after or before
            if not _same(_current(conn, table, key_row), after):
                raise UndoError(f'{table} {e["row_key"]} changed again later: undo that change first')
            keys = KEYS[table]
            where = ' AND '.join(f'"{k}" = ?' for k in keys)
            if after is not None:
                conn.execute(f'DELETE FROM {table} WHERE {where}', [after[k] for k in keys])
            if before is not None:
                cols = [c for c in before if c in _columns(conn, table)]
                conn.execute(f'INSERT INTO {table} ({_cols(cols)}) VALUES ({", ".join("?" * len(cols))})',
                             [before[c] for c in cols])
    return len(entries)


def restore_month(conn, snapshot: dict, year: int, month: int) -> None:
    """Put the month's days, intervals and schedule overrides back as they were in the snapshot (one undoable
    operation)."""
    first = dt.date(year, month, 1)
    rng = (first.isoformat(), (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1).isoformat())
    with origin(conn, 'restore'), transaction(conn):
        for table in ('segment', 'day', 'day_schedule_override'):
            conn.execute(f'DELETE FROM {table} WHERE date >= ? AND date < ?', rng)
        for table, rows in (('day', snapshot.get('days', [])), ('segment', snapshot.get('segments', [])),
                            ('day_schedule_override', snapshot.get('overrides', []))):
            known = _columns(conn, table)
            for r in rows:
                cols = [c for c in r if c != 'id' and c in known]
                conn.execute(f'INSERT INTO {table} ({_cols(cols)}) VALUES ({", ".join("?" * len(cols))})',
                             [r[c] for c in cols])
