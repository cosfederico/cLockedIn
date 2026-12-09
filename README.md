# cLockedIn

Windows desktop app to track working hours, extra hours and absences, and to generate the monthly
timesheet documents ("Fogli Ore": Pure, Real, Detail) and hours reports.

The full design is in [FogliOre_App_Plan.md](FogliOre_App_Plan.md). It covers the domain rules,
data model, documents, UI, importers and the milestones listed below.

## Status

| Stage | Content | Status |
|---|---|---|
| 0 | Minimal legacy `.docx` reader | Done |
| 1 | Core + migration: DB, rules, interval math, legacy import, report | Done |
| 2 | Document generation (Pure / Real / Detail, DOCX + PDF) | – |
| 3 | Main UI | – |
| 4 | Background: tray, autostart, prompts, autofill | – |
| 5 | Importers: calls CSV, Google Timeline | – |
| 6 | Agent: chat analysis | – |
| 7 | Geolocation | – |
| 8 | Calendar view | – |
| 9 | Archive browser and search | – |
| 10 | Generic `.docx`/`.xlsx` import with column mapping | – |
| 11 | i18n | – |
| 12 | Packaging | – |

## Setup

Requires Python 3.12+ (developed on 3.14).

```
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
```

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
(e.g. `20/03/20263`), gaps in the date sequence and unreadable cells. An unknown column header raises an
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
| `clockedin/rules.py` | Schedule resolution: base → contract variations → real variations, per-day overrides, and the Pure-doc printed times (Show). Holiday calendar (`holidays` package + user days off). Per-day figures: worked, contract, Pure ORE, signed extra, out-of-schedule intervals and shortfall (`out − shortfall = extra`) |
| `clockedin/docs/report.py` | `Mese \| Contratto \| Lavorate \| Permessi \| Extra \| Netto` per month + total; the current month counts up to yesterday; Markdown output |
| `clockedin/importers/legacy_import.py` | Reader rows → `day`/`segment` rows in two steps (`prepare` for a preview, `save`). Generic rules, nothing about specific files |

Legacy import rules (plan §9.4bis). Doubtful rows are imported and **flagged**, never asked about up front:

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

## Tests

- `examples/` holds the reference August 2026 Pure and Real documents; the tests always use them.
- Tests on the private 2026 history read files under `CLOCKEDIN_HISTORY_DIR`
  (no default) and are skipped when it is not there.
  This data is a test fixture only and is never bundled with the app. The smoke test imports it and
  checks that every difference from the manual-analysis report is explained by a flagged day.
- `tests/test_no_personal_data.py` fails if a personal seed value appears in the app code.
