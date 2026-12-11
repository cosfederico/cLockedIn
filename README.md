# cLockedIn

Windows desktop app to track working hours, extra hours and absences, and to generate the monthly
timesheet documents ("Fogli Ore": Contract, Real, Detail) and hours reports.

The app is general-purpose: names, schedules, office, holidays, file names and document formatting are
all settings. No personal data is shipped or stored in this repository.

## Status

| Stage | Content | Status |
|---|---|---|
| 0 | Minimal legacy `.docx` reader | Done |
| 1 | Core + migration: DB, rules, interval math, legacy import, report | Done |
| 2 | Document generation (Contract / Real / Detail, DOCX + PDF) | Done |
| 3 | Main UI | Done |
| 4 | Background: tray, autostart, prompts, autofill | Done |
| 5 | Importers: calls CSV, Google Timeline | Done |
| 6 | Agent: chat analysis | Done |
| 7 | Geolocation | Done |
| 8 | Calendar view | Done |
| 9 | Archive browser and search | Done |
| 10 | Generic `.docx`/`.xlsx` import with column mapping | Done |
| 11 | i18n | Done |
| 12 | Packaging, first-run wizard, schedule editor | Done |
| 13 | Redesign: ribbon, Home library, document previews, structured inputs | Done |

## Install

Download `cLockedIn-<version>-setup.exe` from the [latest release](https://github.com/cosfederico/cLockedIn/releases/latest)
and run it: it installs for the current user only (no administrator rights) in `%LOCALAPPDATA%\Programs\cLockedIn`,
with a Start-menu shortcut (and a desktop one if you tick it). The installer is not code-signed, so Windows
SmartScreen may warn: *More info → Run anyway*. On first start a short wizard asks for your name, languages, working
week, holidays, office and folders; everything can be changed later. Uninstalling keeps your data
(`%APPDATA%\cLockedIn`) and your archive folder.

**Updates.** *File → Check for updates* (or *Setup → Check for updates*) asks GitHub for the latest release; with
*Settings → Background → Check for new versions at start* it does so once a day by itself and shows a bar when a
newer version is out. *Download and install* fetches the installer and updates in place (your data stays). Only
GitHub's public releases API is contacted, with nothing but the app name and version. *File → About* shows the
version and links; when a newer version is found it also shows that version's release notes (*What's new* on the
bar opens them too). After an update the installer opens the new version by itself.

## Build the installer

```
.venv\Scripts\python -m pip install -e .[dev] pyinstaller
.venv\Scripts\python packaging\build.py
```

It builds `dist\cLockedIn\` (PyInstaller, one folder), runs the built app's self-test (`--check`: every module,
holiday data, translations, PDF rendering, the changelog entry for this version, a document), and, if
[Inno Setup](https://jrsoftware.org/isinfo.php) is installed, `dist\cLockedIn-<version>-setup.exe`
(`packaging\clockedin.iss`). The app icon is drawn in code (`clockedin/ui/tray.py`) and saved as a multi-size `.ico`.

## Release

1. Set the version in `clockedin/__init__.py` and add its section to `CHANGELOG.md` (the build refuses otherwise).
2. Build the installer (above) and commit.
3. Tag and publish, attaching the installer (its name must end in `-setup.exe` for the in-app updater). The app
   finds only a published release (not a draft or pre-release) of a public repository:
   ```
   git tag v1.1.1 && git push origin main v1.1.1
   gh release create v1.1.1 dist\cLockedIn-1.1.1-setup.exe --title "cLockedIn 1.1.1" --notes-file CHANGELOG.md
   ```

## Setup

Requires Python 3.12+ (developed on 3.14). PDF export needs [LibreOffice](https://www.libreoffice.org)
(free, open source); everything else, DOCX export included, works without it. No paid software is used.

```
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
```

## Run

```
.venv\Scripts\python -m clockedin            # or `clockedin` once installed with pip
.venv\Scripts\python -m clockedin --db x.db  # use another database file
```

Data lives in `%APPDATA%\cLockedIn\clockedin.db`, with a daily backup in `%APPDATA%\cLockedIn\backup\`
(last 30 kept). On first run a Mon–Fri 09:00–13:00 / 14:00–18:00 schedule is created; set your name and
surname in *File → Settings* (or *Setup → Settings*) before exporting documents.

## Stage 0: legacy `.docx` reader

`clockedin/importers/legacy_docx.py` reads existing monthly timesheet tables into plain per-day rows
(date, work intervals, ORE, PERMESSI, absence label, LUOGO, plus the TOT row). It handles:

- the old layout (`MATTINA` + `FERIE` column), the current layout and the Real layout (+ `SERA`), with
  columns located from the header text;
- horizontal merges (`gridSpan`) and vertical merges (`vMerge`), ignoring stale hidden text in
  merged continuation cells;
- interval-list cells (`09:00-10:00`, `18:35-18:42`, `s2-e2, s3-e3`) and intervals crossing midnight;
- absence labels written in merged cells or directly in a time cell (`Malattia`).

It reports, without failing, a TOT that differs from the sum of the rows, malformed dates
(e.g. an extra digit in the year), gaps in the date sequence and unreadable cells. An unknown column header raises an
error (mapping unknown layouts is stage 10).

Check files from the command line:

```
.venv\Scripts\python -m clockedin.importers.legacy_docx "path\to\ORARIO_X_Agosto_26_Reale.docx" ...
```

## Stage 1: core

| Module | What |
|---|---|
| `clockedin/model.py` | `HH:MM` and hours parsing/formatting; interval union/subtract/total, midnight crossing |
| `clockedin/db.py` | SQLite schema with versioned migrations (`PRAGMA user_version`), settings (JSON values with defaults), schedule templates, day/segment writes with validation (no work recorded after today) |
| `clockedin/rules.py` | Schedule resolution: base → contract variations → real variations, per-day overrides, and the Contract-doc printed times (Show). Holiday calendar (`holidays` package + user days off). Per-day figures: worked, contract, Contract-sheet ORE, signed extra, out-of-schedule intervals and shortfall (`out − shortfall = extra`) |
| `clockedin/docs/report.py` | `Mese \| Contratto \| Lavorate \| Permessi \| Extra \| Netto` per month + total; the current month counts up to yesterday; Markdown output |
| `clockedin/importers/legacy_import.py` | Reader rows → `day`/`segment` rows in two steps (`prepare` for a preview, `save`). Generic rules, nothing about specific files |

Legacy import rules. Doubtful rows are imported and **flagged**, never asked about up front:

| Case | Result | Flag |
|---|---|---|
| times and ORE disagree | times kept (segments are the source of truth) | `times_vs_hours` (with the difference) |
| merged weekday cell without text | non-working `absence` | `unlabelled_absence` |
| unknown label text | non-working `absence` | `unknown_label` |
| times shown, ORE 0, PERMESSI ≥ contract | full-day permesso, times ignored | `permesso_with_times` |
| weekday with no label and no times | holiday from the calendar, else workday | `empty_workday` |
| two files for the same month | the more complete one is used | `duplicate_month` |
| malformed / out-of-sequence date, TOT ≠ rows | imported as read | `date_typo`, `date_gap`, `tot_mismatch` |
| days from today on | segments skipped, absences kept | – |
| invalid time in a cell (e.g. `25:00`) | that interval skipped, rest of the day imported | `invalid_time` |

Saving is a single transaction (`db.transaction`): if anything fails, nothing is written and the DB is
unchanged. Bad data in a row is flagged and skipped instead of stopping the import. Re-importing replaces
previously imported segments of those days; manual entries stay. Schema migrations are atomic too.

## Stage 2: documents

| Module | What |
|---|---|
| `clockedin/docs/build_docx.py` | Contract, Real and Detail documents built from the DB only. Work is placed in MATTINO / POMERIGGIO / SERA from the day's schedule (no lunch → `13:00 \| 13:00`, extra right after the afternoon extends POMERIGGIO, 1/2/3+ interval encoding in SERA). Absences span the row and consecutive weekdays merge vertically; future days stay empty in the Real doc. All formatting comes from `doc.format.*` settings (A4 by default; column widths are proportions scaled to the page) |
| `clockedin/docs/pdf.py` | DOCX → PDF with LibreOffice (`soffice --headless`, private profile). Clear error and nothing written when LibreOffice is missing |
| `clockedin/archive/store.py` | Export into `Archivio/<year>/Documenti/<Contratto\|Reale\|Dettaglio>/`, named from `doc.filename_pattern`. A new export never overwrites: the previous file moves to `Storico/` (`_vN`, status `superato`). Each file is registered in `document` with its SHA-256, version, the month's data snapshot and the settings used. File moves and DB registration succeed together or not at all. `export_issues()` lists what to warn about before exporting |

Detail document: one section per day with out-of-schedule work or non-zero extra. Rows are the out-of-schedule
pieces (+), schedule gaps such as a late arrival (−) and permessi (+), so they always add up to the day's extra.
The default **employer** variant has no source/evidence columns and hides private notes; the **internal**
variant (`_Dettaglio_interno`, "uso interno") shows everything.

Given a reference Contract/Real pair of an existing month, the regenerated documents match it cell by cell
(text, merges, TOT), including fonts, title, margins and column proportions (see Tests).

## Stage 3: main window

| Module | What |
|---|---|
| `clockedin/day_edit.py` | Editing operations, independent of the UI and validated, each in one transaction: arrival (an open interval until the departure), departure (closing a live arrival assumes the schedule's lunch break), inline morning/afternoon cell edits, lunch helper (start + duration, or skipped), absences over a date range (weekends skipped, public holidays kept, partial permesso in hours, sick-but-worked), place, extra hours, clear day |
| `clockedin/ui/main_window.py` | Month navigation with *Import timesheets* (preview of flagged rows) and *Autofill* buttons, the day table with the Real-document columns and spreadsheet-like inline editing (times, place), context menu and *Day* menu (absence, lunch, extra hours, clear), totals line (contract, worked, leave, extra, net to date), *File* menu (export month with the export gate, hours report, backup, settings) |
| `clockedin/ui/widgets.py` | Time field `__:__` (digits only: `1830` → 18:30, `18` → 18:00; AM/PM when chosen) and date field with the separators already in place (`16122026` fills day, month, year; Tab walks the parts, then the next field) plus a calendar button. The table cells use the same time field |
| `clockedin/ui/month_model.py` | Table model. Absences without work fill the whole row. Row tints: missing times (red), absence (blue), non-working day (grey), proposed (blue), autofilled (yellow); future days greyed but editable (plans, known shifts); today bold |
| `clockedin/ui/day_panel.py` | Selected day: its intervals with activity, source, status and note; add / edit / delete / confirm; a 24 h timeline with the expected schedule outlined |
| `clockedin/ui/dialogs.py` | Extra hours / interval (live *day extra before → after*), absence (partial leave as a from–to time range; only the part inside the working hours counts), lunch, autofill (past working days without times or leave get the contract schedule, marked as autofill), export (DOCX, or PDF when LibreOffice is available; a save dialog asks where to save, starting from the last folder used, and a versioned copy is kept in the archive history), import preview, settings (incl. date format and 24 h / AM-PM time format, used in the app and in exported documents), hours report |
| `clockedin/fmt.py` | Display formats for dates and times; storage stays ISO dates and 24 h times |

Intervals with no departure yet ("open") are kept but never counted until closed. Edits that make no sense
(e.g. a departure before the arrival) are refused with a message and change nothing.


## Stage 4: background

| Module | What |
|---|---|
| `clockedin/background.py` | Logic without Qt, driven by a clock argument: arrival reminders from the schedule start (every 15 min, 5 times), departure reminders from 10 min before the schedule end then every 15 min until set or "not today"; missing-entry check (past working days since the first launch with no times or no departure, except days left empty); live autofill (arrival = first launch, departure = exit / shutdown, marked for review); event log (launch, exit, shutdown, notifications) |
| `clockedin/ui/tray.py` | Tray icon (Open, Add extra hours, Quit), closing the window keeps the app in the tray, 30 s reminder timer with notifications that open a quick-entry dialog, exit prompt for the departure, shutdown handling (no dialog: autofill or a logged time), missing-days dialog re-notified every 10 min, autofill review at launch (accept / edit / delete / accept all) |
| `clockedin/autostart.py` | Start with Windows: per-user `Run` registry value with `--autostart` (opens in the tray). No admin rights |
| `clockedin/app.py` | One running app per database: a second launch brings the first to the front |

All of it is controlled from *File → Settings* (start with Windows, reminders, autofill, review).

## Stage 5: evidence importers

*Import → Phone calls (CSV)* and *Import → Google Timeline (JSON)* read the file, let you choose the period
(default: this year), and save what they find as **proposals**. *Review proposals (n)* next to the month lists them:
nothing counts until accepted; rejected ones are kept so a re-import never proposes them again. Time already
recorded that day is never proposed twice. Imported notes are private by default (left out of the employer
document).

| Module | What |
|---|---|
| `clockedin/importers/calls.py` | Android call log: answered calls only; calls less than 60 s apart are one block; on working days only the time outside the expected schedule counts (lunch included), and a piece cut at a schedule boundary must last 60 s (a call ending at 18:00:50 adds nothing; one starting in the 18:00 minute extends the afternoon); on non-working days the whole call counts; minutes truncated |
| `clockedin/importers/timeline.py` | Google Timeline (on-device export): visits within 200 m of the office (*Settings → Office position*). Working day: the last office departure counts from the schedule end if at least 10 min after it. Non-working day: office visits count entirely. Optionally fills Place (office / remote) where empty |
| `clockedin/importers/common.py` | Source files copied into `Archivio/Fonti/<kind>/` once (SHA-256), import runs with proposal / accepted / rejected counts, proposals minus recorded time, review actions |
| `clockedin/ui/review.py` | Import dialog (period, place option) and the review screen (check, accept, reject, edit) |

All thresholds are settings (`import.calls.*`, `import.timeline.*`, `office.*`).

## Stage 6: chat analysis

*Import → Chat to analyse* reads a WhatsApp export (iOS or Android, any date order, 12/24 h, voice-note
transcripts) or a Teams JSON export, asks which author is you (remembered), the period and the provider, and shows
how much would be sent. A pre-filter keeps only your messages outside the expected schedule (sessions of 2+
messages, or 1 with a work keyword) with 30 min of context, plus work-keyword messages inside the schedule (e.g. a
skipped lunch); **everything else never leaves the computer**. Before the first send of a file to a provider the
app asks for confirmation, naming the provider and the size. Findings come back as proposals in the review screen.

| Module | What |
|---|---|
| `clockedin/agent/chats.py` | Chat parsers and "me" detection (Teams `mine`, configured names, `Tu`/`You`) |
| `clockedin/agent/prefilter.py` | Out-of-hours sessions, context, keywords; chunks split between days with each day's schedule in a header |
| `clockedin/agent/prompt.txt` | The prompt (editable), filled from the settings: name, schedule, variations. No personal data in it |
| `clockedin/agent/providers.py` | Claude Code CLI (no tools, no MCP, no saved session), Codex CLI (read-only), Gemini CLI, any OpenAI-compatible endpoint (OpenAI, Azure, Ollama, LM Studio…). CLIs run in an empty temporary folder. The API key is stored in Windows Credential Manager (`keyring`), never in the database |
| `clockedin/agent/run.py` | Pipeline: parallel parts (default 2), cancellable, one failed part doesn't lose the others; answers are checked (period, real times, known activity) before becoming proposals; messages are kept in the database for search |
| `clockedin/ui/agent_dialog.py` | The dialog with live size estimate, privacy confirmation and progress |

Settings → *Chat analysis*: provider, endpoint, model, API key, your names in chats, parallel parts.

## Stage 7: geolocation

Optional and off by default (*Settings → Background*). With Windows location permission the app samples the position
at launch and every 60 min: if any sample today is within 1 km of the office, the day's Place is *office*, otherwise
*remote*. A Place set by hand always wins. Only the decision and the distance are logged, never coordinates.
*Settings → General → Use current position* saves the office position. With autofill on, the departure can be the
last time you were seen near the office instead of the exit time.

| Module | What |
|---|---|
| `clockedin/location.py` | Windows Location (WinRT `Geolocator`) in a worker thread; denied / unavailable become a clear message |
| `clockedin/background.py` | `record_position`, `last_near_time`, `departure_time` |

## Stage 8: week calendar

*Home → View → Week* (Ctrl+2; *Table* is Ctrl+1): Monday to Sunday from 00 to 24 h, the expected schedule outlined, time
blocks coloured by activity (proposed and autofilled ones dotted), absences named in the day header, non-working
days shaded. Click a block to edit it, double-click an empty spot to add extra hours there (rounded to 15 min),
click a day to show it in the day panel. ◀ ▶ move by a week. (`clockedin/ui/calendar_view.py`)

## Stage 9: archive, history, search

*Documents → Archive* (or Ctrl+Shift+A) opens a tab per year:

| Tab | What |
|---|---|
| Overview | Each month: contract, worked, leave, extra, net, documents, sent, out of date, incomplete days, pending proposals. Double-click opens the month |
| Documents | Every exported document and version. Open, open folder, mark final / sent (recipient), regenerate, **restore as current** (the old file, byte for byte, as a new version), **restore month data** (the data the document was made from; undoable), add existing documents (copied into `Esterni/`), check the archive (missing, changed and unregistered files). "Up to date" turns *no* when the month changed after the export |
| Extra hours | Every out-of-schedule piece over any period, filtered by activity, text and minimum length, with totals and CSV export |
| Days | Any period; incomplete days, shortfall without leave, days with notes |
| Sources | Imported files with their period, runs, proposals accepted / rejected |
| History | Every change to days and times with its origin (you, import, autofill, review, geolocation, restore, undo). **Undo** reverts the whole operation (e.g. an import) and refuses if a row changed again later |

*Search* (the box at the top right, Ctrl+K): notes, evidence quotes, chat messages and document names; double-click jumps to the day or
opens the file.

| Module | What |
|---|---|
| `clockedin/db.py` | Audit table (schema v8) filled by per-connection triggers; `origin()` groups the writes of one operation |
| `clockedin/archive/history.py` | Undo by operation, restore a month from a document snapshot |
| `clockedin/archive/index.py` | Overview, stale documents, extra pieces and days over a period, search, integrity check |
| `clockedin/archive/store.py` | Status, restore file, add existing documents |
| `clockedin/ui/archive_view.py` | Archive window and search dialog |

## Stage 10: any timesheet table

*Import → Timesheets (Word, Excel)* accepts any table. Known Word layouts are read directly; for anything else the
app guesses which column is what from the header (date, in/out pairs, hours, leave, place, note, absence) and shows
a preview where you confirm or change it, with the date order. The mapping can be remembered as a profile and is
then applied automatically to files with the same header. Excel dates, times, durations and numbers are read as
such; time cells may also hold an absence ("Holiday", "Sick", "Ferie"…). The mapped rows go through the same rules,
flags and preview as the known layouts. (`clockedin/importers/table_import.py`, `clockedin/ui/mapping_dialog.py`)

## Stage 11: languages

Two independent settings (*Settings → General*):

- **App language**: English (default) or Italiano, after a restart. UI strings go through `tr()` and are translated
  from `clockedin/translations/<lang>.json`; Qt's own dialogs and buttons use Qt's translations. Strings kept in
  lists are marked with `N_()`. `clockedin/i18n.py` extracts every translatable string, and a test fails if one
  has no translation (or a translation is unused, or its `{placeholders}` differ). To add a language, add
  `translations/<code>.json` and the code to `APP_LANGUAGES`.
- **Document language**: Italiano (default) or English, for the Contract / Real / Detail documents and the report:
  headers, absence labels, activities, place, weekdays, month names (also in titles and file names) —
  `clockedin/docs/labels.py`. Documents exported in English import back like the Italian ones.

Error messages from the core are shown translated when they are fixed text; messages that include values
(dates, file names) stay in English.

## Stage 12: schedule editor, first-run wizard, packaging

- *File → Work schedule*: schedules (one in use, several possible, e.g. for another job), the week (time ranges
  per weekday), **variations** (days, optional period, hours, *Contract* or
  *Real only*; contract variations are printed on the Contract sheet, real-only ones are not), **days off** of your own (once or every year), and a live preview of any date.
  *Home → Record → Special schedule* sets a one-day schedule. (`clockedin/ui/schedule_dialog.py`)
- A new, empty database opens the **first-run wizard** (`clockedin/ui/wizard.py`): languages, name, week,
  public-holiday country (from the Windows region), office position and location option, archive folder,
  start with Windows / reminders / autofill, and importing existing timesheets right away.
- Packaging: `packaging/build.py`, `packaging/clockedin.iss` (see *Build the installer*).

## Stage 13: redesign

The look and the organisation follow familiar Office and Acrobat patterns (`clockedin/ui/theme.py`):

- **Ribbon** (`ribbon.py`): a *File* menu and the tabs *Home* (go to, record, fill in, view), *Import*,
  *Documents* (preview, generate, export, library, archive, report, look back) and *Setup*. Every button is an action with a
  tooltip and, where it makes sense, a shortcut; double-click a ribbon tab to fold the ribbon. Search box at the top
  right (Ctrl+K).
- **Document tabs** below the ribbon: *Home*, *Timesheet* (the month table or week, with the day panel and a message
  bar when imports left something to review) and closable tabs for previews and the archive (Ctrl+W). Ctrl+Tab and
  Ctrl+Shift+Tab go through the tabs in the order shown; drag a tab to move it.
- **Home** (`home.py`), the start page: a library tree (Home, Recent files, years, months with their file count).
  *Home* greets you with this month's figures, anything to check before sending, the month's four document cards
  and the recent files. A *year* shows twelve month tiles (balance, files, out-of-date files, missing days,
  proposals; months before you started tracking are *Not tracked*) and *Generate all* for the whole year (*Only new
  or changed*, or *Regenerate all*), in the background. Home and the timesheet show the same month: choosing a month
  here opens it in the timesheet, moving in the timesheet moves Home, and a double-click on a month in the tree
  opens its timesheet. A *month* shows its figures, one card per
  document (up to date / data changed since / not generated yet; preview, generate or regenerate — one click makes
  the Word file and the PDF in the background while the button turns, the app stays usable —, save a copy, open, show in folder, mark final or sent, delete, edit the data) and every file with all its versions
  (right-click: restore an older version, restore the month data a file was made from, or delete; Delete removes
  the selected files — they go to the Recycle Bin).
- **Preview tabs** (`preview.py`): pages drawn with PDFium (`pypdfium2`, free), zoom (Ctrl+wheel), fit to width,
  page count; *Save a copy* (download again anywhere), *Open* with the default program, *Edit data* (opens the
  month in the timesheet). Word files are converted once with LibreOffice and cached; without LibreOffice a
  simplified reading of the text and tables is shown. *Preview* on a card that has no file yet shows a **draft**
  built from the current data, which can be saved to the archive from its tab.
- **One time field everywhere** (`widgets.TimeEdit`: dialogs, table cells, quick entry): a compact box showing
  `18:30` (or `6:30 PM`); typing digits fills it in and the colon appears by itself (`1830`, `930`, `9`), Up/Down or
  the wheel move it by 15 minutes (Shift: 1 minute), the clock button lists the day's times every half hour.
- **Extra hours / interval dialog**: date and activity on top, *from → to* on one line with the duration, a roomy
  note.
- **Week view** (`calendar_view.py`): Ctrl+wheel zooms around the pointer, the wheel scrolls through the day, the grid
  gets finer as you zoom (2 h, 1 h, 30 min, 15 min); each block shows its activity with an icon, the time, and as
  much of the note as fits (cut with …); a line marks the current time.
- **Hours report on the year page** (`home.py`, `charts.py`): below the month tiles, your usual arrival and
  departure, days worked, longest day, holiday and sick days, leave hours; hours worked per month against the
  contract (the hours above it in red), balance per month (red above the contract, blue below), extra hours by
  activity (a ring chart in hours or %), the month-by-month table; *Export CSV*, *Export PDF* (all of it on A4, in
  light colours) and *Save to archive*. *Documents → Hours report* opens it.
- **Structured inputs** (`widgets.py`): hours are time ranges of two time fields with add/remove buttons (week,
  variations, special schedule; *Copy Monday to Tuesday–Friday*), the holiday country is a list of countries by
  name, the office position is two coordinate fields with *Use current position*. No free text is parsed.
- **Settings** as a category list (You, Documents, Appearance, Background, Chat analysis).
- **Go to a date**: click the month or week title, or the calendar button next to it (Ctrl+G), and pick a day.
- **Autofill one day**: the *Autofill day* button next to *Today*, or right-click a day in the table or the week view
  (past, today or future days: a day you know goes by the schedule). **Autofill month** fills every working day of
  the month without times, future ones too, from the schedule and its variations. Future days can be filled in ahead like
  any other; documents and reports count a day once it has passed. In the day panel the Delete key removes the selected
  intervals.
- **Light and dark themes** (a blue accent on neutral, soft greys), switched at once
  with the sun/moon button next to the search box, *Setup → Theme* or *Settings → Appearance* (also: same as
  Windows). Icons are drawn on demand in the current colours.

## Tests

The committed tests use synthetic data only and run anywhere. Optional private fixtures add checks on real
documents; they are never committed:

- `tests/local_fixtures.json` (git-ignored):
  `{"examples_dir": "...", "history_dir": "...", "personal_values": ["..."]}`, or the environment variables
  `CLOCKEDIN_EXAMPLES_DIR` / `CLOCKEDIN_HISTORY_DIR`.
  - `examples_dir` (default `examples/`): a reference pair `<name>.docx` + `<name>_Reale.docx` of one month;
    the generated documents must match it.
  - `history_dir`: existing monthly timesheets; each must parse and match its TOT row.
  - `personal_values`: strings that must never appear in the code, tests or README.
- `tests/local/` (git-ignored): private tests on your own documents.

Tests that need a missing fixture are skipped.

## License

cLockedIn is free software: you can redistribute it and/or modify it under the terms of the
[GNU General Public License](LICENSE) as published by the Free Software Foundation, version 3 or (at your option)
any later version. It comes without any warranty.
