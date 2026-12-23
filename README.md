<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.png">
    <img src="docs/images/hero-light.png" alt="cLockedIn: track your hours, send your timesheets. Free and open source, for Windows, with local data." width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/cosfederico/cLockedIn/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/cosfederico/cLockedIn?style=flat-square&color=1a6fd1"></a>
  <a href="https://github.com/cosfederico/cLockedIn/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/cosfederico/cLockedIn/total?style=flat-square&color=1a6fd1"></a>
  <a href="https://github.com/cosfederico/cLockedIn/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/cosfederico/cLockedIn?style=flat-square"></a>
  <a href="LICENSE"><img alt="License: GPL-3.0" src="https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square"></a>
</p>

<p align="center">
  <img alt="Windows" src="https://img.shields.io/badge/-Windows-0078D4?style=flat-square&logo=windows&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/-Python%203.12%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="Qt for Python" src="https://img.shields.io/badge/-PySide6-41CD52?style=flat-square&logo=qt&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/-SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white">
  <img alt="LibreOffice for PDF" src="https://img.shields.io/badge/-LibreOffice%20(PDF)-18A303?style=flat-square&logo=libreoffice&logoColor=white">
</p>

<p align="center">
  <strong>Language:</strong>
  <a href="README.md">English</a> |
  <a href="README.it.md">Italiano</a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#get-started">Get started</a> ·
  <a href="#privacy">Privacy</a> ·
  <a href="#keyboard-shortcuts">Shortcuts</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="#build-from-source">Build from source</a>
</p>

<div align="center">

<table>
<tr>
<td width="25%" align="center">
  <a href="https://github.com/cosfederico/cLockedIn/releases/latest"><h3>⬇️</h3><strong>Download</strong></a><br>
  <sub>Windows installer, no admin rights</sub>
</td>
<td width="25%" align="center">
  <a href="CHANGELOG.md"><h3>📝</h3><strong>What's new</strong></a><br>
  <sub>Every release, newest first</sub>
</td>
<td width="25%" align="center">
  <a href="docs/ARCHITECTURE.md"><h3>🛠️</h3><strong>How it works</strong></a><br>
  <sub>A tour of the code</sub>
</td>
<td width="25%" align="center">
  <a href="https://github.com/cosfederico/cLockedIn/issues"><h3>🐞</h3><strong>Report a problem</strong></a><br>
  <sub>Bugs and ideas welcome</sub>
</td>
</tr>
</table>

</div>

---

cLockedIn records when you work and turns it into the monthly timesheets ("Fogli Ore") your employer asks for.
Names, schedules, holidays, file names and document formatting are all settings, so it works for any contract and
any office.

```text
record → review → generate → send → archive
```

| Document | What it shows | Who it is for |
| --- | --- | --- |
| **Contract sheet** | The hours of your contract, with leave and absences | Your employer |
| **Real sheet** | The hours you actually worked, day by day, evenings included | Your employer |
| **Extra-hours detail** | Every piece of extra time with its activity, adding up to each day's extra | Your employer |
| **Extra-hours detail (internal)** | The same, with sources, evidence and private notes | You only |
| **Hours report** | The year in figures and charts, as CSV or an A4 PDF | You |

Every document comes out as Word and PDF, and every version is kept.

## Why cLockedIn?

| Without it | With cLockedIn |
| --- | --- |
| Times typed by hand into a Word table every month | Times recorded once; the sheets are generated from them |
| A TOT row that doesn't add up | Totals computed from the intervals, always consistent |
| Extra hours remembered at the end of the month | Clock-in and clock-out reminders, a nudge when you work after clocking out, and proposals from calls, Google Timeline and chats |
| Contract and Real sheets kept in step by hand | Both made from the same data |
| "Which version did I send?" | Every version archived, marked final or sent, and restorable |
| A document that went stale without anyone noticing | Out-of-date documents flagged as soon as the data changes |

## Features

> [!TIP]
> The screenshots follow your GitHub theme. Switch GitHub to dark mode to see the app's dark theme.

<table>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/home-dark.png">
        <img src="docs/images/home.png" alt="Start page greeting the user with this month's figures and the month's four document cards" width="100%">
      </picture>
      <h3>🏠 A start page for your month</h3>
      This month's worked hours, contract, leave and balance, anything to check before sending, the month's
      documents and your recent files.
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/week-dark.png">
        <img src="docs/images/week.png" alt="Week calendar with office blocks, an early phone call and an evening online meeting" width="100%">
      </picture>
      <h3>🗓️ Day by day, or week by week</h3>
      The month as a table you edit like a spreadsheet, or the week as a calendar with blocks coloured by activity.
      Double-click to add extra hours; autofill a day or a whole month from your schedule.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/month-dark.png">
        <img src="docs/images/month.png" alt="November page with one card per document, three of them flagged as data changed since" width="100%">
      </picture>
      <h3>📄 Documents that know when they are stale</h3>
      Generate, preview, save a copy, mark as final or sent. When the data changes after an export, the card says
      so, and one click makes the new version.
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/year-dark.png">
        <img src="docs/images/year.png" alt="The 2026 page with the year's figures and twelve month tiles showing balance and files" width="100%">
      </picture>
      <h3>📅 The whole year in one page</h3>
      Twelve month tiles with their balance, files and anything out of date. <i>Generate all</i> makes every
      missing or changed document of the year in the background.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/report-dark.png">
        <img src="docs/images/report.png" alt="Hours report with hours per month against the contract, the balance per month and extra hours by activity" width="100%">
      </picture>
      <h3>📊 Hours report</h3>
      Hours worked against the contract, the balance per month, extra hours by activity, holiday and sick days.
      Export it as CSV or as an A4 PDF.
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/preview-dark.png">
        <img src="docs/images/preview.png" alt="Preview tab showing the Real timesheet of October as a PDF page" width="100%">
      </picture>
      <h3>🔍 Built-in preview</h3>
      Open any document in a tab and zoom in, or see a draft of a month before you generate it.
    </td>
  </tr>
</table>

### And also

- **Reminders and autofill in the background.** Starts with Windows in the tray, reminds you to clock in
  and out, and can fill the day from when the computer was on. Right-click the tray icon to clock in, out
  and to lunch at the current time.
- **Office or remote from your location (optional).** When you clock in, the app checks where you are and marks your
  hours *Office* or *Remote*. While you are clocked in at the office it checks again, and asks if you leave without
  clocking out, or out for lunch. A day with both is *Hybrid*; far from home and every office, a business trip.
  Set your offices on a map. The hours report counts each kind of day, and your meal vouchers if you want.
- **Import what you already have.** Old timesheets from Word or Excel (any layout, with a column mapping you
  confirm), Android call logs and Google Timeline exports. Imported time is a **proposal** until you accept it.
- **Chat analysis (optional).** Finds work done outside office hours in a WhatsApp or Teams export, with a provider
  you choose: Claude, Codex or Gemini CLI, or any OpenAI-compatible endpoint (Ollama and LM Studio run locally).
- **Archive and history.** Restore an older file or the month data it was made from, undo a whole import, and
  search notes, chats and documents.
- **Schedules that match your contract.** Different hours per weekday, variations over a period, your own days off,
  and public holidays for your country.
- **Two languages, two themes.** The app and the documents are in English or Italian, chosen separately; light or
  dark, or the same as Windows.

## Get started

1. **Download** `cLockedIn-<version>-setup.exe` from the [latest release](https://github.com/cosfederico/cLockedIn/releases/latest).
2. **Install.** It installs for your user only, without administrator rights, in
   `%LOCALAPPDATA%\Programs\cLockedIn`.
3. **Set up.** On first start a short wizard asks for your name, languages, working week, holidays, office and
   folders, and can import the timesheets you already have. Everything can be changed later in *File → Settings*.

> [!NOTE]
> The installer is not code-signed, so Windows SmartScreen may warn about it: choose *More info → Run anyway*.

> [!IMPORTANT]
> PDF export uses [LibreOffice](https://www.libreoffice.org), which is free. Without it everything else works,
> Word export included.

### A month with cLockedIn

1. **Record.** Type your times in the table (`0900` becomes 09:00), or let the reminders and autofill do it. Add
   extra hours with <kbd>Ctrl</kbd>+<kbd>N</kbd> and absences from the ribbon. Days with missing times turn red.
2. **Review.** Imported calls, Timeline visits and chat findings wait in *Review* until you accept or reject them.
3. **Generate.** On the month's page in Home, choose *Generate all*. The Word files and PDFs are made in the
   background, and the app stays usable.
4. **Send.** *Save a copy* wherever you need it, then mark the documents as sent.
5. **Look back.** If the month changes later, its documents show *Data changed since*; regenerate them and the
   old versions stay in the archive.

### Updates

The app checks GitHub for a new release at most once a day (you can turn this off in *Settings → Notifications*), or
when you choose *File → Check for updates*. *Download and install* updates in place and reopens the app; your data
stays. *File → About* shows what is new in the version on offer. Uninstalling keeps your data and your archive.

## What's new

Current release: **1.4.0**. Highlights:

- **Days off, counted**: the sheets total your holidays in days, and you choose what they say on each kind of day off,
  or on a single day.
- **Autofill finishes the day**: clocked in only, or up to lunch, the rest comes from your schedule. Your times stay.
- **Office or remote from your location** (optional): checked when you clock in; your position is never saved.
  Set your offices on a map, test it in *Settings → Location*.
- **Did you clock out?** Leaving the office while clocked in asks, and so does going out for lunch.
- **Place follows your hours**: *Office*, *Remote*, *Hybrid* with both, *Business trip* far from home.
- **Meal vouchers**: counted per month, with your contract's rules.
- **Hours report** with your office, remote and hybrid days, monthly averages and a chart.

The 1.2 line added clock in and out from the tray, notifications with buttons and month-end reminders. The 1.1 line
added *Go to any day* (<kbd>Ctrl</kbd>+<kbd>G</kbd>), *Autofill month*, *Generate all* for a year, the
hours report as PDF and updates that reopen the app.

Full history: [CHANGELOG.md](CHANGELOG.md).

## Privacy

- Your hours, documents and settings stay on your computer: a SQLite database in `%APPDATA%\cLockedIn`, with a daily
  backup (the last 30 are kept).
- The update check sends GitHub nothing but the app name and version. You can turn it off.
- Chat analysis runs only when you start it. Only the messages that matter (yours, outside office hours, or about
  work) are sent, and the app asks before the first send of a file to a provider. API keys are kept in Windows
  Credential Manager, never in the database.
- Location is off by default. When on, your position is never saved: the app only measures the distance from your
  offices and keeps the result (office or remote) on your hours. The office map and address search use
  OpenStreetMap, only while that window is open.

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| <kbd>Ctrl</kbd>+<kbd>T</kbd> | Go to today |
| <kbd>Alt</kbd>+<kbd>←</kbd> / <kbd>Alt</kbd>+<kbd>→</kbd> | Previous / next month or week |
| <kbd>Ctrl</kbd>+<kbd>G</kbd> | Go to a date |
| <kbd>Ctrl</kbd>+<kbd>1</kbd> / <kbd>Ctrl</kbd>+<kbd>2</kbd> | Table / week view |
| <kbd>Ctrl</kbd>+<kbd>N</kbd> | Add extra hours |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>F</kbd> | Autofill the selected day |
| <kbd>Delete</kbd> | Clear the selected days (in the day panel: the selected intervals) |
| <kbd>Ctrl</kbd>+<kbd>P</kbd> | Preview the month's documents |
| <kbd>Ctrl</kbd>+<kbd>E</kbd> | Export a month document |
| <kbd>Ctrl</kbd>+<kbd>H</kbd> | Home |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>A</kbd> | Archive |
| <kbd>Ctrl</kbd>+<kbd>K</kbd> | Search |
| <kbd>Ctrl</kbd>+<kbd>Tab</kbd> / <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Tab</kbd> | Next / previous tab |
| <kbd>Ctrl</kbd>+<kbd>W</kbd> | Close the tab |
| <kbd>Ctrl</kbd>+<kbd>,</kbd> | Settings |
| <kbd>Ctrl</kbd>+<kbd>Q</kbd> | Quit |

In time fields the colon appears by itself (`1830` → 18:30, `9` → 09:00). <kbd>↑</kbd> / <kbd>↓</kbd> or the wheel
move by 15 minutes, with <kbd>Shift</kbd> by 1 minute. In the week view, <kbd>Ctrl</kbd>+wheel zooms.

## Troubleshooting

<details>
<summary><strong>Windows says "Windows protected your PC"</strong></summary>

The installer is not code-signed. Choose *More info → Run anyway*.
</details>

<details>
<summary><strong>PDF export doesn't work</strong></summary>

PDF needs LibreOffice. Install it from [libreoffice.org](https://www.libreoffice.org) and try again. Word export
works without it, and previews of Word files fall back to a simplified view of their text and tables.
</details>

<details>
<summary><strong>I closed the window but the app is still running</strong></summary>

That is on purpose: cLockedIn stays in the tray to remind you to clock in and out. Use *Quit* from the tray
icon or <kbd>Ctrl</kbd>+<kbd>Q</kbd> to exit. *Settings → Background* controls start with Windows; *Settings → Notifications* the reminders.
</details>

<details>
<summary><strong>Check for updates finds nothing new</strong></summary>

The app looks only at published GitHub releases (not drafts or pre-releases) and needs an internet connection. You
can always download the latest installer by hand and run it over your installation.
</details>

<details>
<summary><strong>Where is my data?</strong></summary>

The database is `%APPDATA%\cLockedIn\clockedin.db`, with daily backups in `%APPDATA%\cLockedIn\backup\`. Generated
documents go to the archive folder you chose in the wizard (*Settings → Documents*).
</details>

## Build from source

Requires Python 3.12 or later (developed on 3.14). No paid software is used.

```
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\python -m clockedin            # run the app
.venv\Scripts\python -m clockedin --db x.db  # with another database file
```

The tests use synthetic data only.

### What's inside

```text
cLockedIn/
|-- clockedin/
|   |-- ui/            # Qt windows: ribbon, Home, timesheet, week view, previews, dialogs
|   |-- docs/          # Contract, Real and Detail sheets, PDF conversion, reports
|   |-- archive/       # versioned document archive, history and undo, search
|   |-- importers/     # old timesheets (Word, Excel), call logs, Google Timeline
|   |-- agent/         # chat analysis: parsers, pre-filter, providers
|   |-- translations/  # app strings per language
|   |-- db.py, rules.py, day_edit.py ...  # data, schedule rules, editing
|-- packaging/         # PyInstaller build and Inno Setup installer
|-- tests/             # pytest, synthetic data only
|-- docs/              # how it works, README images
```

[How it works](docs/ARCHITECTURE.md) walks through every part, and the optional private test fixtures.

<details>
<summary><strong>Build the installer</strong></summary>

```
.venv\Scripts\python -m pip install -e .[dev] pyinstaller
.venv\Scripts\python packaging\build.py
```

It builds `dist\cLockedIn\` (PyInstaller, one folder) and runs the built app's self-test (`--check`: every module,
holiday data, translations, PDF rendering, the changelog entry for this version, a document). If
[Inno Setup](https://jrsoftware.org/isinfo.php) is installed, it also makes `dist\cLockedIn-<version>-setup.exe`
(`packaging\clockedin.iss`). The app icon is drawn in code (`clockedin/ui/tray.py`) and saved as a multi-size `.ico`.
</details>

<details>
<summary><strong>Make a release</strong></summary>

Work goes on `develop` (features on branches from it, merged with `--no-ff`); `main` holds only releases.

1. On `develop`: set the version in `clockedin/__init__.py`, turn *Unreleased* in `CHANGELOG.md` into the version and
   date (the build refuses otherwise), update *What's new*, and commit as `cLockedIn 1.3.0`.
2. Merge into `main` and tag the merge:
   ```
   git checkout main && git merge --no-ff develop -m "Release 1.3.0" && git tag v1.3.0
   git checkout develop && git push origin develop main v1.3.0
   ```
3. Build the installer (`python packaging\build.py`) and try it.
4. Publish, attaching the installer. Its name must end in `-setup.exe` for the in-app updater, and the app finds only
   a published release (not a draft or pre-release) of a public repository:
   ```
   gh release create v1.3.0 dist\cLockedIn-1.3.0-setup.exe --title "v1.3.0" --notes-file notes.md --verify-tag
   ```
   (`notes.md`: the version's section of `CHANGELOG.md`.)
</details>

<details>
<summary><strong>Contributing and translations</strong></summary>

Bug reports, ideas and pull requests are welcome in [Issues](https://github.com/cosfederico/cLockedIn/issues).

- Run the tests before sending a change, and keep test data synthetic: no real names, documents or hours.
- UI strings go through `tr()`. Add each new string to `clockedin/translations/it.json`; a test fails if one is
  missing.
- To add a language, add `clockedin/translations/<code>.json` and the code to `APP_LANGUAGES` in
  `clockedin/i18n.py`. Document labels are in `clockedin/docs/labels.py`.
</details>

## License

cLockedIn is free software: you can redistribute it and/or modify it under the terms of the
[GNU General Public License](LICENSE) as published by the Free Software Foundation, version 3 or (at your option)
any later version. It comes without any warranty.

<sub>The screenshots show made-up data for a fictional user.</sub>

<p align="center"><b>If cLockedIn saves you time, give it a ⭐ so others can find it.</b></p>
