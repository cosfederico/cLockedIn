"""SQLite storage: schema migrations, settings, and the write helpers that enforce the data rules."""
import datetime as dt
import json
from pathlib import Path
import sqlite3
import uuid
from contextlib import contextmanager
from typing import NamedTuple
from zoneinfo import ZoneInfo

from clockedin.model import to_min

KINDS = ('workday', 'weekend', 'ferie', 'festivita', 'malattia', 'permesso_full', 'absence')
STATUSES = ('confirmed', 'autofill_pending', 'proposed', 'rejected')
SCOPES = ('contract', 'real')

# One entry per schema version; never edit a released entry, append a new one.
MIGRATIONS = [
    f"""
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE schedule_template (id INTEGER PRIMARY KEY, name TEXT NOT NULL, note TEXT);
    CREATE TABLE schedule_rule (
      id INTEGER PRIMARY KEY,
      template_id INTEGER NOT NULL REFERENCES schedule_template(id) ON DELETE CASCADE,
      name TEXT,
      is_base INTEGER NOT NULL DEFAULT 0,
      weekdays TEXT NOT NULL,
      valid_from TEXT, valid_to TEXT,
      intervals TEXT NOT NULL,
      scope TEXT NOT NULL DEFAULT 'contract' CHECK (scope IN {SCOPES}),
      show INTEGER NOT NULL DEFAULT 1,
      sort INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE day_schedule_override (
      date TEXT NOT NULL, scope TEXT NOT NULL CHECK (scope IN {SCOPES}),
      intervals TEXT NOT NULL, show INTEGER NOT NULL DEFAULT 1, note TEXT,
      PRIMARY KEY (date, scope));
    CREATE TABLE day (
      date TEXT PRIMARY KEY,
      kind TEXT NOT NULL CHECK (kind IN {KINDS}),
      luogo TEXT, luogo_source TEXT,
      permessi_min INTEGER NOT NULL DEFAULT 0,
      note TEXT,
      sick_but_worked INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE segment (
      id INTEGER PRIMARY KEY,
      date TEXT NOT NULL,
      start TEXT NOT NULL, "end" TEXT NOT NULL,
      activity TEXT NOT NULL,
      note TEXT,
      note_private INTEGER NOT NULL DEFAULT 0,
      source TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN {STATUSES}),
      evidence TEXT,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      updated_at TEXT);
    CREATE INDEX segment_date ON segment(date);
    """,
    """
    CREATE TABLE document (
      id INTEGER PRIMARY KEY,
      year INTEGER NOT NULL, month INTEGER,
      kind TEXT NOT NULL CHECK (kind IN ('puro', 'reale', 'dettaglio', 'report', 'esterno')),
      variant TEXT,
      format TEXT NOT NULL CHECK (format IN ('docx', 'pdf', 'md')),
      path TEXT NOT NULL, sha256 TEXT NOT NULL, version INTEGER NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('bozza', 'definitivo', 'inviato', 'superato')),
      sent_at TEXT, sent_to TEXT,
      generated_at TEXT NOT NULL DEFAULT (datetime('now')),
      data_snapshot TEXT, settings_snapshot TEXT, note TEXT);
    CREATE INDEX document_month ON document(year, month, kind);
    """,
    f"""
    CREATE TABLE segment_v3 (
      id INTEGER PRIMARY KEY,
      date TEXT NOT NULL,
      start TEXT NOT NULL,
      "end" TEXT,  -- NULL = still open: arrival recorded, departure not yet
      activity TEXT NOT NULL,
      note TEXT,
      note_private INTEGER NOT NULL DEFAULT 0,
      source TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN {STATUSES}),
      evidence TEXT,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      updated_at TEXT);
    INSERT INTO segment_v3 SELECT * FROM segment;
    DROP TABLE segment;
    ALTER TABLE segment_v3 RENAME TO segment;
    CREATE INDEX segment_date ON segment(date);
    """,
    """
    -- the 'Pure' sheet is now called 'Contract' (contratto): document kind and its setting key
    CREATE TABLE document_v4 (
      id INTEGER PRIMARY KEY,
      year INTEGER NOT NULL, month INTEGER,
      kind TEXT NOT NULL CHECK (kind IN ('contratto', 'reale', 'dettaglio', 'report', 'esterno')),
      variant TEXT,
      format TEXT NOT NULL CHECK (format IN ('docx', 'pdf', 'md')),
      path TEXT NOT NULL, sha256 TEXT NOT NULL, version INTEGER NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('bozza', 'definitivo', 'inviato', 'superato')),
      sent_at TEXT, sent_to TEXT,
      generated_at TEXT NOT NULL DEFAULT (datetime('now')),
      data_snapshot TEXT, settings_snapshot TEXT, note TEXT);
    INSERT INTO document_v4
      SELECT id, year, month, CASE kind WHEN 'puro' THEN 'contratto' ELSE kind END, variant, format, path, sha256,
             version, status, sent_at, sent_to, generated_at, data_snapshot, settings_snapshot, note FROM document;
    DROP TABLE document;
    ALTER TABLE document_v4 RENAME TO document;
    CREATE INDEX document_month ON document(year, month, kind);
    UPDATE settings SET key = 'doc.format.col_weights.contract' WHERE key = 'doc.format.col_weights.pure';
    """,
    """
    -- launches, shutdowns, notifications (no location history): plan §5
    CREATE TABLE event_log (ts TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT);
    CREATE INDEX event_log_ts ON event_log(ts);
    """,
    """
    -- imported raw files (copied into the archive, deduplicated by hash) and import runs: plan §9bis.2
    CREATE TABLE source_file (
      id INTEGER PRIMARY KEY, kind TEXT NOT NULL,  -- calls | timeline | whatsapp | teams | legacy_docx | other
      label TEXT, path TEXT NOT NULL, original_path TEXT, sha256 TEXT NOT NULL UNIQUE,
      date_from TEXT, date_to TEXT, imported_at TEXT NOT NULL DEFAULT (datetime('now')), note TEXT);
    CREATE TABLE import_run (
      id INTEGER PRIMARY KEY, source_file_id INTEGER REFERENCES source_file(id), kind TEXT NOT NULL,
      provider TEXT, started_at TEXT NOT NULL DEFAULT (datetime('now')), params TEXT,
      proposals INTEGER NOT NULL DEFAULT 0, accepted INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0);
    """,
    """
    -- imported chat messages, kept for search and re-analysis without re-parsing: plan §9bis.2
    CREATE TABLE message (
      id INTEGER PRIMARY KEY, source_file_id INTEGER NOT NULL REFERENCES source_file(id) ON DELETE CASCADE,
      ts TEXT NOT NULL, author TEXT, is_me INTEGER NOT NULL DEFAULT 0, text TEXT NOT NULL);
    CREATE INDEX message_source ON message(source_file_id, ts);
    """,
    """
    -- every change to day / segment / day_schedule_override rows (filled by triggers, see connect): plan §9bis.2
    CREATE TABLE audit (
      id INTEGER PRIMARY KEY, ts TEXT NOT NULL, table_name TEXT NOT NULL, row_key TEXT NOT NULL,
      action TEXT NOT NULL, before TEXT, after TEXT, origin TEXT, batch TEXT);
    CREATE INDEX audit_batch ON audit(batch);
    """,
    """
    -- one-time cleanup: Autofill only fills working days, so autofilled hours on a whole-day absence were left
    -- behind when the day became an absence later (by import or by hand), before that replaced them
    DELETE FROM segment WHERE source = 'autofill' AND date IN (
      SELECT date FROM day WHERE kind IN ('ferie', 'festivita', 'malattia', 'permesso_full', 'absence')
                             AND NOT sick_but_worked);
    """,
    """
    -- the place (office / remote / hybrid) comes from the hours: their activity is the only source of truth
    ALTER TABLE day DROP COLUMN luogo;
    ALTER TABLE day DROP COLUMN luogo_source;
    -- who chose office / remote for this interval: 'location' (a location check), 'user' (changed by hand: no
    -- check overrides it), NULL (the default: today's running or autofilled hours are still to check)
    ALTER TABLE segment ADD COLUMN place_source TEXT;
    -- location settings get their own page: one office becomes a list of offices
    INSERT OR IGNORE INTO settings (key, value)
      SELECT 'location.offices', json_array(json_object(
               'name', coalesce(nullif(json_extract(l.value, '$'), ''), 'Office'),
               'lat', json_extract(a.value, '$'), 'lon', json_extract(o.value, '$')))
      FROM settings a JOIN settings o ON o.key = 'office.lon' LEFT JOIN settings l ON l.key = 'office.label'
      WHERE a.key = 'office.lat' AND a.value != 'null' AND o.value != 'null';
    UPDATE settings SET key = 'location.enabled' WHERE key = 'geolocation.enabled';
    UPDATE settings SET key = 'location.radius_m' WHERE key = 'office.geo_radius_m';
    DELETE FROM settings WHERE key IN ('office.lat', 'office.lon', 'office.label', 'geolocation.interval_min');
    """,
    """
    -- the office a location check found you at (its name), for office hours: shown with the place if chosen
    ALTER TABLE segment ADD COLUMN site TEXT;
    """,
    """
    -- one home becomes a list of homes, like the offices
    INSERT OR IGNORE INTO settings (key, value)
      SELECT 'location.homes', json_array(json_object(
               'name', 'Home', 'lat', json_extract(value, '$.lat'), 'lon', json_extract(value, '$.lon')))
      FROM settings WHERE key = 'location.home' AND json_extract(value, '$.lat') IS NOT NULL;
    DELETE FROM settings WHERE key = 'location.home';
    """,
    """
    -- the text the documents show for this day off, instead of the one of its kind (doc.absence_labels)
    ALTER TABLE day ADD COLUMN label TEXT;
    """,
]

AUDITED = {'day': '{r}.date', 'segment': '{r}.id', 'day_schedule_override': "{r}.date || '|' || {r}.scope"}

DEFAULT_SETTINGS = {
    'timezone': None,  # None = system timezone
    'holidays.country': 'IT',
    'holidays.custom': [],  # [{"date": "YYYY-MM-DD" or "MM-DD" (yearly), "label": "..."}]
    'schedule.active_template_id': None,
    'app.language': 'en',  # user interface: 'en' or 'it' (applies at the next start)
    'doc.language': 'it',  # generated documents and reports: 'it' or 'en'
    'display.date_format': 'dd/MM/yyyy',  # app and documents; see clockedin.fmt.DATE_FORMATS
    'display.time_format': '24h',  # '24h' or '12h' (AM/PM)
    'display.theme': 'system',  # 'system', 'light' or 'dark'
    'updates.check': True,  # ask GitHub for a newer release, at most once a day
    'updates.last_check': None,
    'user.first_name': '',
    'user.surname': '',
    # placeholders: {SURNAME} {NAME} {Month} {Mmm} {yy} {yyyy} {suffix}
    'doc.title_pattern': 'ORARIO {SURNAME} {Month}-{yy}',
    'doc.filename_pattern': 'ORARIO_{SURNAME}_{Month}_{yy}{suffix}',
    'doc.detail_title_pattern': 'DETTAGLIO ORE EXTRA {SURNAME} {Month}-{yy}',
    'doc.detail.all_days': False,
    'doc.absence_labels': {},  # day kind -> text for days off in the sheets; missing: the document language's
    # document formatting (plan §6.0); column widths are relative weights scaled to the page text width
    'doc.format.page_size': 'A4',
    'doc.format.orientation': 'portrait',
    'doc.format.margins_cm': [1.0, 1.0, 2.54, 2.54],  # left, right, top, bottom
    'doc.format.title_style': 'Title',
    'doc.format.title_size_pt': 26,
    'doc.format.title_color': '#5B9BD5',
    'doc.format.font_family': '',  # '' = theme font
    'doc.format.header_size_pt': 12,
    'doc.format.header_bold': True,
    'doc.format.cell_size_pt': 10,
    'doc.format.cell_bold': False,
    'doc.format.align': ['center', 'center'],  # horizontal, vertical
    'doc.format.row_height_cm': 0.8,
    'doc.format.table_style': 'Table Grid',
    'doc.format.col_weights.contract': [1580] + [1560] * 4 + [850, 1560, 1100, 1400],  # dates and headers on one line
    'doc.format.col_weights.real': [1540] + [1084] * 9 + [1234],
    'doc.format.fixed_layout': True,
    # background behaviour (plan §8)
    'app.first_run': None,  # date of the first launch: the missing-entry check never looks before it
    'autostart': True,  # start at Windows logon
    # notifications: tray reminders (all under reminders.enabled) and the windows at start and exit
    'reminders.enabled': True,
    'reminders.arrival': True,  # from the schedule start until set, every ...
    'reminders.arrival_every_min': 10,
    'reminders.departure': True,  # even without an arrival: first before the schedule end (17:50) ...
    'reminders.evening_lead_min': 10,
    'reminders.evening_repeat_min': 15,  # ... then at the end and every 15 min until set
    'reminders.missing': True,  # past days with missing times, every ...
    'reminders.missing_every_min': 30,
    'reminders.lunch': True,  # lunch break from the tray: still at lunch / welcome back
    'reminders.extra': True,  # computer in use again after clocking out: add extra hours
    'reminders.overtime_min': 10,  # threshold for both: past the lunch length / since clocking out
    'reminders.month_end': True,  # last working day of the month, after clocking out: generate the timesheets
    'reminders.unsent': True,  # last month's timesheets not marked as sent, until day ...
    'reminders.unsent_until_day': 5,
    'reminders.changed_sent': True,  # a sent timesheet no longer matches its month
    'reminders.changed_sent_seen': [],  # documents already reported
    'reminders.proposals': True,  # proposals from imports or chats waiting for review, once a day
    'reminders.long_day': True,  # worked at least ... hours today
    'reminders.long_day_hours': 10,
    'reminders.short_rest': True,  # fewer than ... hours between the last clock-out and the clock-in
    'reminders.rest_hours': 11,
    'reminders.snoozed_until': None,  # 'YYYY-MM-DDTHH:MM' chosen from the tray menu
    'reminders.missing_at_start': True,  # list them in a window at start
    'reminders.missing_include_empty': False,  # also the days the user chose to leave empty
    'reminders.departure_on_quit': True,  # ask for today's departure on Quit if it is missing
    'autofill.enabled': False,  # arrival = first launch, departure = exit, marked to review
    'autofill.review': True,  # review autofilled entries at the next launch
    'autofill.departure_on_shutdown': True,  # Windows shuts down with today open: that time is the departure
    'background.ignored_missing': [],  # days the user chose to leave empty
    'tray.lunch_date': None,  # day of a lunch break started from the tray (see background.at_lunch)
    # location (plan §8.8): Office or Remote for today's hours from the position; only the distance is measured
    'location.enabled': False,  # needs Windows location permission
    'location.offices': [],  # [{"name", "lat", "lon"}]: near any of them = Office
    'location.radius_m': 500,  # this close to an office counts as being there
    'location.periodic': True,  # check again while clocked in: left the office without clocking out?
    'location.every_min': 30,
    'location.overtime_every_min': 10,  # after the schedule end
    'location.remote_days': False,  # periodic checks on remote days too: reaching the office makes it Office
    'location.show_site': False,  # the place shows the office's name: "In sede · HQ"
    'location.homes': [],  # [{"name", "lat", "lon"}]: far from all of them and every office = business trip (asked)
    'location.trip_km': 50,
    # meal vouchers (buoni pasto): counted per month when on
    'vouchers.enabled': False,
    'vouchers.office_only': True,  # only days with office hours (office or hybrid days)
    'vouchers.min_hours': 6,  # and at least this many hours worked (0: any)
    'autofill.departure_from_location': False,  # autofilled departure = last time seen near the office
    # importers (plan §2.3)
    'office.timeline_radius_m': 200,  # a Timeline visit this close to an office counts as the office
    'import.calls.merge_gap_s': 60,  # calls closer than this are one block
    'import.calls.min_piece_s': 60,  # a piece cut at a schedule boundary must last this long (18:00:50 -> nothing)
    'import.timeline.min_after_end_min': 10,  # office departure counts only from this long after the schedule end
    'import.last_dir': None,
    'import.profiles': [],  # saved column mappings for timesheet tables: {name, signature, mapping}
    # chat analysis (plan §9.3)
    'user.chat_aliases': [],  # names that mean "me" in chat exports
    'agent.provider': '',  # '' = first detected: claude, codex, gemini, then the HTTP endpoint
    'agent.base_url': 'http://localhost:11434/v1',  # OpenAI-compatible endpoint (default: local Ollama)
    'agent.model': '',
    'agent.parallel': 2,
    'agent.timeout_s': 900,
    'agent.chunk_kb': 60,
    'agent.context_min': 30,  # messages kept around each out-of-hours session
    'agent.session_gap_min': 30,
    'agent.keywords': ['pranzo', 'pranzato', 'ancora in ufficio', 'sto lavorando', 'lavoro ancora', 'treno',
                       'deploy', 'consegna', 'scadenza', 'riunione', 'call', 'lunch', 'still working',
                       'working late', 'deadline', 'meeting'],
    'agent.approved': [],  # "<source sha256>:<provider>" the user agreed to send
    'export.last_dir': None,  # folder chosen in the last export save dialog
    'archive.root': None,  # None = Documents\cLockedIn\Archivio
    'pdf.soffice_path': None,  # None = auto-detect LibreOffice
}


class Connection(sqlite3.Connection):
    """sqlite3 connection that remembers the current audit origin and batch (read by the audit triggers)."""
    audit_origin = 'user'
    audit_batch: str | None = None


def connect(path: str = ':memory:') -> Connection:
    conn = sqlite3.connect(path, factory=Connection)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    for v, ddl in enumerate(MIGRATIONS[version:], version + 1):
        try:  # each migration and its version bump commit together, or not at all
            conn.executescript(f'BEGIN; {ddl}; PRAGMA user_version = {v}; COMMIT;')
        except sqlite3.Error:
            conn.rollback()
            conn.close()
            raise
    _audit_triggers(conn)
    return conn


def _audit_triggers(conn: Connection) -> None:
    """Temporary (per-connection) triggers record every write path, without each caller remembering to.
    The origin and batch come from Python through SQL functions: no extra writes, no hidden transaction."""
    conn.create_function('audit_origin', 0, lambda: conn.audit_origin)
    conn.create_function('audit_batch', 0, lambda: conn.audit_batch)
    for table, key in AUDITED.items():
        cols = [r[1] for r in conn.execute(f'PRAGMA main.table_info({table})')]
        for action, when in (('insert', 'INSERT'), ('update', 'UPDATE'), ('delete', 'DELETE')):
            row = lambda alias: 'json_object(' + ', '.join(f"'{c}', {alias}.\"{c}\"" for c in cols) + ')'  # noqa: E731
            before = row('OLD') if action != 'insert' else 'NULL'
            after = row('NEW') if action != 'delete' else 'NULL'
            ref = 'NEW' if action != 'delete' else 'OLD'
            conn.execute(f"""CREATE TEMP TRIGGER IF NOT EXISTS audit_{table}_{action} AFTER {when} ON main.{table}
                BEGIN INSERT INTO audit (ts, table_name, row_key, action, before, after, origin, batch)
                VALUES (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime'), '{table}', {key.format(r=ref)},
                        '{action}', {before}, {after}, audit_origin(), audit_batch()); END""")


@contextmanager
def origin(conn: Connection, name: str):
    """Mark the writes inside as one operation (an import, a restore...): one batch, undone together."""
    if conn.audit_batch:  # nested: join the outer operation
        yield
        return
    conn.audit_origin, conn.audit_batch = name, uuid.uuid4().hex
    try:
        yield
    finally:
        conn.audit_origin, conn.audit_batch = 'user', None


@contextmanager
def transaction(conn):
    """All writes inside commit together or are rolled back on any error. Nested blocks join the outer one."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute('BEGIN')
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def get_setting(conn, key: str):
    row = conn.execute('SELECT value FROM settings WHERE key = ?', (key,)).fetchone()
    return json.loads(row[0]) if row else DEFAULT_SETTINGS.get(key)


def set_setting(conn, key: str, value) -> None:
    with transaction(conn):
        conn.execute('INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value',
                     (key, json.dumps(value)))


def today(conn) -> dt.date:
    tz = get_setting(conn, 'timezone')
    return dt.datetime.now(ZoneInfo(tz)).date() if tz else dt.date.today()


def _check_intervals(intervals) -> str:
    for s, e in intervals:
        to_min(s), to_min(e)
    return json.dumps([list(i) for i in intervals])


def add_template(conn, name: str, note: str | None = None) -> int:
    with transaction(conn):
        return conn.execute('INSERT INTO schedule_template (name, note) VALUES (?, ?)', (name, note)).lastrowid


def add_rule(conn, template_id: int, weekdays, intervals, *, name=None, is_base=False, scope='contract',
             show=True, valid_from: dt.date | None = None, valid_to: dt.date | None = None, sort=0) -> int:
    if not all(0 <= w <= 6 for w in weekdays):
        raise ValueError(f'weekdays must be 0..6: {weekdays}')
    if is_base and scope != 'contract':
        raise ValueError('the base schedule is contract scope')
    with transaction(conn):
        return conn.execute(
            'INSERT INTO schedule_rule (template_id, name, is_base, weekdays, valid_from, valid_to, intervals,'
            ' scope, show, sort) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (template_id, name, int(is_base), json.dumps(sorted(weekdays)),
             valid_from and valid_from.isoformat(), valid_to and valid_to.isoformat(),
             _check_intervals(intervals), scope, int(show), sort)).lastrowid


def set_override(conn, date: dt.date, scope: str, intervals, show=True, note=None) -> None:
    with transaction(conn):
        conn.execute('INSERT INTO day_schedule_override VALUES (?, ?, ?, ?, ?) ON CONFLICT (date, scope) DO UPDATE '
                     'SET intervals = excluded.intervals, show = excluded.show, note = excluded.note',
                     (date.isoformat(), scope, _check_intervals(intervals), int(show), note))


def set_day(conn, date: dt.date, kind: str, *, permessi_min=0, note=None, sick_but_worked=False,
            label: str | None = None) -> None:
    if kind not in KINDS:
        raise ValueError(f'unknown day kind {kind!r}')
    if permessi_min < 0:
        raise ValueError('permessi_min < 0')
    with transaction(conn):
        # an upsert, not INSERT OR REPLACE: the audit then sees an update with the previous values
        conn.execute('INSERT INTO day (date, kind, permessi_min, note, sick_but_worked, label) '
                     'VALUES (?, ?, ?, ?, ?, ?) '
                     'ON CONFLICT (date) DO UPDATE SET kind = excluded.kind, permessi_min = excluded.permessi_min, '
                     'note = excluded.note, sick_but_worked = excluded.sick_but_worked, label = excluded.label',
                     (date.isoformat(), kind, permessi_min, note, int(sick_but_worked), label))


OFFICE, REMOTE, HYBRID, TRIP = 'In sede', 'Remoto', 'Ibrido', 'Trasferta'  # the day's place (document values)
PLACE_ACTIVITIES = ('office', 'remote', 'trip')  # the activities that say where you worked


class DayPlace(NamedTuple):
    place: str
    located: bool  # confirmed by location
    site: str | None  # the offices' names, when known


def day_places(conn, first: dt.date, last: dt.date) -> dict[str, DayPlace]:
    """date -> DayPlace for days with office, remote or trip hours. The place is never stored: it is what the hours
    say. Any business-trip hours: trip; else office only: office; remote only: remote; both: hybrid."""
    out = {}
    for r in conn.execute("SELECT date, max(activity = 'office') office, max(activity = 'remote') remote, "
                          "max(activity = 'trip') trip, max(place_source = 'location') located, "
                          "group_concat(DISTINCT CASE WHEN activity = 'office' THEN site END) sites "
                          "FROM segment WHERE date BETWEEN ? AND ? AND activity IN ('office', 'remote', 'trip') "
                          "AND status IN ('confirmed', 'autofill_pending') GROUP BY date",
                          (first.isoformat(), last.isoformat())):
        place = (TRIP if r['trip'] else HYBRID if r['office'] and r['remote'] else OFFICE if r['office'] else REMOTE)
        out[r['date']] = DayPlace(place, bool(r['located']), r['sites'] and r['sites'].replace(',', ', '))
    return out


def add_segment(conn, date: dt.date, start: str, end: str | None, activity: str, source: str, *,
                status='confirmed', note=None, note_private=False, evidence=None, now: dt.date | None = None,
                place_source: str | None = None, site: str | None = None) -> int:
    """end=None records an open segment (arrival known, departure not yet). place_source: who chose office or
    remote ('location', 'user', None)."""
    to_min(start)
    if end is not None and to_min(end) == to_min(start):
        raise ValueError('a segment needs different start and end times')
    if not activity:
        raise ValueError('activity required')
    if status not in STATUSES:
        raise ValueError(f'unknown status {status!r}')
    with transaction(conn):
        return conn.execute(
            'INSERT INTO segment (date, start, "end", activity, note, note_private, source, status, evidence, place_source, site)'
            ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (date.isoformat(), start, end, activity, note, int(note_private), source, status,
             evidence and json.dumps(evidence), place_source, site)).lastrowid


SEGMENT_FIELDS = ('start', 'end', 'activity', 'note', 'note_private', 'status', 'place_source', 'site')


def update_segment(conn, segment_id: int, **fields) -> None:
    """Change some fields of a segment; same validation as add_segment."""
    if unknown := set(fields) - set(SEGMENT_FIELDS):
        raise ValueError(f'cannot update {sorted(unknown)}')
    row = conn.execute('SELECT * FROM segment WHERE id = ?', (segment_id,)).fetchone()
    if row is None:
        raise LookupError(f'segment {segment_id} not found')
    merged = {**dict(row), **fields}
    to_min(merged['start'])
    if merged['end'] is not None and to_min(merged['end']) == to_min(merged['start']):
        raise ValueError('a segment needs different start and end times')
    if merged['status'] not in STATUSES:
        raise ValueError(f'unknown status {merged["status"]!r}')
    if not merged['activity']:
        raise ValueError('activity required')
    sets = ', '.join(f'"{k}" = ?' for k in fields)
    with transaction(conn):
        conn.execute(f"UPDATE segment SET {sets}, updated_at = datetime('now') WHERE id = ?",
                     (*fields.values(), segment_id))


def delete_segment(conn, segment_id: int) -> None:
    with transaction(conn):
        conn.execute('DELETE FROM segment WHERE id = ?', (segment_id,))


def backup(conn, folder: Path, keep: int = 30, day: dt.date | None = None) -> Path:
    """Daily copy of the DB (one per day, the newest `keep` are kept). Uses SQLite's online backup."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f'clockedin-{(day or dt.date.today()).isoformat()}.db'
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    for old in sorted(folder.glob('clockedin-*.db'))[:-keep]:
        old.unlink()
    return target


def templates(conn) -> list:
    return list(conn.execute('SELECT * FROM schedule_template ORDER BY id'))


def replace_rules(conn, template_id: int, rules: list[dict]) -> None:
    """Save a template's base schedule and variations as a whole (the schedule editor's Save)."""
    with transaction(conn):
        conn.execute('DELETE FROM schedule_rule WHERE template_id = ?', (template_id,))
        for i, r in enumerate(rules):
            add_rule(conn, template_id, r['weekdays'], r['intervals'], name=r.get('name'), is_base=r.get('is_base', False),
                     scope=r.get('scope', 'contract'), show=r.get('show', True), valid_from=r.get('valid_from'),
                     valid_to=r.get('valid_to'), sort=r.get('sort', i))


def rename_template(conn, template_id: int, name: str) -> None:
    with transaction(conn):
        conn.execute('UPDATE schedule_template SET name = ? WHERE id = ?', (name, template_id))


def delete_override(conn, date: dt.date, scope: str) -> None:
    with transaction(conn):
        conn.execute('DELETE FROM day_schedule_override WHERE date = ? AND scope = ?', (date.isoformat(), scope))
