# cLockedIn

Windows desktop app to track working hours, extra hours and absences, and to generate the monthly
timesheet documents ("Fogli Ore": Pure, Real, Detail) and hours reports.

The full design is in [FogliOre_App_Plan.md](FogliOre_App_Plan.md). It covers the domain rules,
data model, documents, UI, importers and the milestones listed below.

## Status

| Stage | Content | Status |
|---|---|---|
| 0 | Minimal legacy `.docx` reader | Done |
| 1 | Core + migration: DB, rules, interval math, report | – |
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

It reports, without failing, rows whose times disagree with ORE, a TOT that differs from the sum of the
rows, malformed dates (e.g. `20/03/20263`), and gaps in the date sequence. An unknown column header
raises an error (mapping unknown layouts is stage 10).

Check files from the command line:

```
.venv\Scripts\python -m clockedin.importers.legacy_docx "path\to\ORARIO_X_Agosto_26_Reale.docx" ...
```

## Tests

- `examples/` holds the reference August 2026 Pure and Real documents; the tests always use them.
- Tests on the private 2026 history read files under `CLOCKEDIN_HISTORY_DIR`
  (no default) and are skipped when it is not there.
  This data is a test fixture only and is never bundled with the app.
