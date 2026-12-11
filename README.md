<p align="center">
  <img src="docs/images/icon.png" alt="cLockedIn app icon" width="112" height="112">
</p>

<h1 align="center">cLockedIn</h1>

<p align="center">
  <b>Track your working hours, extra hours and absences, and get your monthly timesheets ready to send.</b><br>
  <sub>A free, open-source Windows app. Your data stays on your computer.</sub>
</p>

<p align="center">
  <a href="https://github.com/cosfederico/cLockedIn/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/cosfederico/cLockedIn?style=flat-square&color=1a6fd1"></a>
  <a href="https://github.com/cosfederico/cLockedIn/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/cosfederico/cLockedIn/total?style=flat-square&color=1a6fd1"></a>
  <img alt="Windows" src="https://img.shields.io/badge/Windows-desktop-0078d4?style=flat-square&logo=windows&logoColor=white">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776ab?style=flat-square&logo=python&logoColor=white">
  <img alt="Qt for Python" src="https://img.shields.io/badge/Qt-PySide6-41cd52?style=flat-square&logo=qt&logoColor=white">
  <a href="LICENSE"><img alt="License: GPL-3.0" src="https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square"></a>
  <img alt="English and Italian" src="https://img.shields.io/badge/EN%20%C2%B7%20IT-bilingual-555?style=flat-square">
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#download">Download</a> ·
  <a href="#privacy">Privacy</a> ·
  <a href="#keyboard-shortcuts">Shortcuts</a> ·
  <a href="#build-from-source">Build from source</a> ·
  <a href="docs/ARCHITECTURE.md">How it works</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

<br>

<p align="center">
  <img src="docs/images/timesheet.png" alt="The month as a table with arrival and departure times, extra hours per day and the selected day's intervals on the right" width="100%">
</p>

<br>

cLockedIn records when you work and turns it into the monthly timesheets ("Fogli Ore") your employer asks for: a
**Contract** sheet with the hours of your contract, a **Real** sheet with the hours you actually worked, and a
**Detail** of every piece of extra time and why. Names, schedules, holidays, file names and document formatting are
all settings, so it works for any contract and any office.

<table>
  <tr>
    <td width="25%" valign="top">
      <h3>🕘 Record</h3>
      Type times like in a spreadsheet, or let the app fill the day from your schedule and remind you to clock in and out.
    </td>
    <td width="25%" valign="top">
      <h3>📄 Generate</h3>
      Contract, Real and Detail sheets as Word and PDF, archived with every version, ready to send.
    </td>
    <td width="25%" valign="top">
      <h3>📊 Review</h3>
      See the year at a glance: balance per month, extra hours by activity, your usual arrival and departure.
    </td>
    <td width="25%" valign="top">
      <h3>🔒 Stay private</h3>
      No account, no cloud. Everything lives in a local database; nothing is sent anywhere without asking.
    </td>
  </tr>
</table>

## Features

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/week.png" alt="Week calendar with office blocks, an early phone call and an evening online meeting" width="100%">
      <h3>Day by day, or week by week</h3>
      The month as a table you edit inline, or the week as a calendar with blocks coloured by activity. Add extra
      hours with a double-click, mark holidays, sick days and leave, and autofill a day or a whole month from your
      schedule.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/month.png" alt="November page with the month's figures and one card per document, three of them out of date" width="100%">
      <h3>Documents that know when they are stale</h3>
      Every month has its document cards: generate, preview, save a copy, mark as final or sent. When the data
      changes after an export, the card tells you, and one click makes the new version.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/report.png" alt="Hours report with hours per month against the contract, the balance per month and extra hours by activity" width="100%">
      <h3>Hours report</h3>
      Hours worked against the contract, the balance per month, extra hours by activity, holiday and sick days.
      Export it as CSV or as an A4 PDF.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/year.png" alt="The 2026 page with the year's figures and twelve month tiles showing balance and files" width="100%">
      <h3>The whole year in one page</h3>
      Twelve month tiles with their balance, files and anything out of date. <i>Generate all</i> makes every
      missing or changed document of the year in the background.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/preview.png" alt="Preview tab showing the Real timesheet of October as a PDF page" width="100%">
      <h3>Built-in preview</h3>
      Open any document in a tab, zoom, and see a draft of a month before you generate it.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/dark.png" alt="The timesheet in the dark theme" width="100%">
      <h3>Light and dark</h3>
      Switch theme from the moon button, or follow Windows.
    </td>
  </tr>
</table>

### And also

- **Reminders and autofill in the background.** Starts with Windows in the tray, reminds you to set your arrival and
  departure, and can fill the day from when the computer was on.
- **Import what you already have.** Old timesheets from Word or Excel (any layout, with a column mapping you confirm),
  Android call logs and Google Timeline exports. Imported time is a **proposal** until you accept it.
- **Chat analysis (optional).** Finds work done outside office hours in a WhatsApp or Teams export, with a provider
  you choose: Claude, Codex or Gemini CLI, or any OpenAI-compatible endpoint (Ollama and LM Studio work locally).
- **Archive and history.** Every document version is kept. Restore an older file or the month data it was made
  from, undo a whole import, and search notes, chats and documents (Ctrl+K).
- **Schedules that match your contract.** Different hours per weekday, variations over a period, your own days off,
  and public holidays for your country.
- **Two languages.** The app and the documents are in English or Italian, chosen separately.

## Download

1. Download `cLockedIn-<version>-setup.exe` from the [latest release](https://github.com/cosfederico/cLockedIn/releases/latest).
2. Run it. It installs for your user only, without administrator rights, in `%LOCALAPPDATA%\Programs\cLockedIn`.
3. On first start, a short wizard asks for your name, languages, working week, holidays, office and folders. You can
   change all of it later in *File → Settings*.

> [!NOTE]
> The installer is not code-signed, so Windows SmartScreen may warn about it: choose *More info → Run anyway*.

PDF export uses [LibreOffice](https://www.libreoffice.org) (free) when it is installed. Without it, everything else
works, Word export included.

**Updates.** The app checks GitHub for a new release at most once a day (*Settings → Background*), or when you choose
*File → Check for updates*. *Download and install* updates in place and reopens the app; your data stays. *File →
About* shows what is new in the version on offer.

**Uninstalling** keeps your data (`%APPDATA%\cLockedIn`) and your archive folder.

## Privacy

- Your hours, documents and settings stay on your computer: a SQLite database in `%APPDATA%\cLockedIn`, with a daily
  backup (the last 30 are kept).
- The update check sends GitHub nothing but the app name and version. You can turn it off.
- Chat analysis runs only when you start it. Only the messages that matter (yours, outside office hours, or about
  work) are sent, and the app asks before the first send of a file to a provider. API keys are kept in Windows
  Credential Manager, never in the database.
- Geolocation is off by default. When on, only the decision (office or remote) and the distance are saved, never
  coordinates.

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

In time fields, type digits and the colon appears by itself (`1830` → 18:30, `9` → 09:00). <kbd>↑</kbd>/<kbd>↓</kbd>
or the wheel move by 15 minutes, with <kbd>Shift</kbd> by 1 minute. In the week view, <kbd>Ctrl</kbd>+wheel zooms.

## Build from source

Requires Python 3.12 or later (developed on 3.14). No paid software is used.

```
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\python -m clockedin            # run the app
.venv\Scripts\python -m clockedin --db x.db  # with another database file
```

The tests use synthetic data only. See [How it works](docs/ARCHITECTURE.md) for a tour of the code and the
optional private test fixtures.

### Build the installer

```
.venv\Scripts\python -m pip install -e .[dev] pyinstaller
.venv\Scripts\python packaging\build.py
```

It builds `dist\cLockedIn\` (PyInstaller, one folder) and runs the built app's self-test (`--check`: every module,
holiday data, translations, PDF rendering, the changelog entry for this version, a document). If
[Inno Setup](https://jrsoftware.org/isinfo.php) is installed, it also makes `dist\cLockedIn-<version>-setup.exe`
(`packaging\clockedin.iss`). The app icon is drawn in code (`clockedin/ui/tray.py`) and saved as a multi-size `.ico`.

### Release

1. Set the version in `clockedin/__init__.py` and add its section to `CHANGELOG.md` (the build refuses otherwise).
2. Build the installer and commit.
3. Tag and publish, attaching the installer. Its name must end in `-setup.exe` for the in-app updater, and the
   app finds only a published release (not a draft or pre-release) of a public repository:
   ```
   git tag v1.1.1 && git push origin main v1.1.1
   gh release create v1.1.1 dist\cLockedIn-1.1.1-setup.exe --title "cLockedIn 1.1.1" --notes-file CHANGELOG.md
   ```

### Translations

App strings live in `clockedin/translations/<lang>.json`. To add a language, add that file and its code to
`APP_LANGUAGES`; a test fails if a string has no translation. Document labels are in `clockedin/docs/labels.py`.

## License

cLockedIn is free software: you can redistribute it and/or modify it under the terms of the
[GNU General Public License](LICENSE) as published by the Free Software Foundation, version 3 or (at your option)
any later version. It comes without any warranty.

<sub>The screenshots show made-up data for a fictional user.</sub>
