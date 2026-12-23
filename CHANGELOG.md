# Changelog

Notable changes to cLockedIn, newest first. Versions follow [semantic versioning](https://semver.org). Each release
is on [GitHub](https://github.com/cosfederico/cLockedIn/releases) with its Windows installer.

## 1.4.0 — 2026-12-23

### Fixed
- Today counts as soon as it is complete (clocked out, autofilled, or a day off): it was missing from the Real sheet
  and from the month's totals until the next day.

### Changed
- *Autofill day* and *Autofill month* also complete days with some times already: clocked in only, or up to lunch, the
  rest comes from the contract schedule. Times already recorded are never changed. Days with leave are left alone.
- The Contract and Real sheets have a *FERIE* column, in days: its total counts each holiday or full day of leave as 1.
  *PERMESSI* is now only for hours of leave on working days. Public holidays and sick days are in neither.
- A whole day of leave says *FERIE* across the line, like a holiday.
- *Holiday days* in the month's numbers, the hours report, the CSV and the archive overview. They include days off
  already booked until the month end, like the sheets.
- Ribbon tabs in a new order: *File*, *Home*, *Documents*, *Import*, *Setup*.
- Choose what the sheets say on days off: *Settings → Documents → Text for days off*, or for single days in *Mark
  absence*.

## 1.3.1 — 2026-12-17

### Fixed
- *Check autofilled times*: *Accept*, *Edit…* and *Delete* did nothing unless you selected a row first. With nothing
  selected they now act on every time: *Edit…* opens them one after the other (*Cancel* stops), *Delete* asks first.

### Changed
- Business trips: add several homes, like the offices. Far from every home and every office counts as a trip. Your
  saved home becomes the first one.
- *Settings → Location*: each office and home fits on one line (name, position, map, remove) when there is room, and
  Settings opens wide enough for it.
- *Check again* is now *Refresh periodically*, with its intervals set out underneath.
- *Location* comes before *Background* in Settings.

## 1.3.0 — 2026-12-12

### Location
- New *Settings → Location* page. Your position is never saved: the app only measures the distance from your
  offices and keeps the result. You can add several offices (near any of them counts as the office) and set the
  radius. A *Test location* button shows what the app sees, and a shortcut opens the Windows location settings.
- Set an office's position on a map: search the address, or click the place (OpenStreetMap, only while the map is
  open). *Use current position* still works when you are there.
- The first-run setup has its own *Location* step. Turning it on asks Windows for permission right away and shows
  whether it works.
- The position is checked when you clock in: at start with autofill, from the tray or a notification, when you type
  the clock-in time, back from lunch, and when you autofill today. Your hours become *Office* or *Remote* and show a
  pin. If you change one of them, the app asks first. If the check fails, a warning notification says why.
- While you are clocked in at the office it checks again, every 30 minutes (every 10 after the schedule end). If you
  have left, a notification asks *Did you clock out?*. Nothing changes until you answer. *Yes* clocks you out at
  the last time you were seen there. *No, still working* makes the time since then remote; if you left after the
  schedule end, the overtime is remote from the schedule end. As an option, it also checks on remote days:
  reaching the office makes your hours *Office* from then on.
- Only fresh, precise readings decide: a position known only from the internet connection (no Wi-Fi, or a VPN) is
  refused, and a reading too imprecise to tell is checked again a few minutes later. *Did you clock out?* comes only
  after two readings away in a row. In the half hour before the schedule end the check runs every 5 minutes.
- Lunch: leaving the office around the lunch break asks *Out for lunch? Start the break at 12:55*; coming back asks
  *Welcome back! End the lunch break at 13:52?*.
- Business trips: with your home position set, being far from home and every office on a working day asks
  *A business trip today?*. Yes turns the day into *Trasferta*, a new place and activity counted in the report.
- Optionally the place shows the office's name: *Office · HQ*.
- Readings are kept for their day only, then deleted.
- *Test location* and *Use current position* run in the background, with a busy bar and a *Cancel* that stops at
  once.

### Office and remote
- *Place* always comes from your hours and can no longer be set on its own, so the two can't disagree: *Office*,
  *Remote*, or *Hybrid* when a day has both. To change it, change the hours' activity. Archived documents show as
  out of date once: generate them again.
- The month pages, the status line and the hours report (on screen, PDF, CSV and in the archive) count your office,
  remote and hybrid days. The year adds the monthly averages and a chart.

### Meal vouchers
- *Settings → You → Meal vouchers* counts the days that earn one: only days at the office, and/or at least so many
  hours worked. The count is in the month pages, the status line and the hours report.

## 1.2.1 — 2026-12-11

- The app tidies up after itself in the Windows temporary folder: at each start it deletes what it left there more
  than a day ago (installers downloaded by updates, the document preview cache, the LibreOffice profiles of PDF
  conversions cut short).

## 1.2.0 — 2026-12-11

Arrival and departure are now *clock in* and *clock out* across the app.

### Notifications
- Notifications have buttons: *Clock in at 08:57* / *Clock out at 18:05* record the time straight away, plus
  *Not today*, *Snooze 1 h*, and *Generate*, *Review*, *Add extra hours*, *Show the days* where they fit. Clicking
  the notification itself still opens its window. They are Windows notifications made by the app (nothing to
  install); where Windows can't show them, the tray balloons are used as before.
- Clocking in follows the computer: the first sign-in, unlock or wake of the day is the suggested clock-in time,
  and the reminder comes right then: "Good morning! Clock in at 08:57?". Until you clock in it repeats every
  10 minutes, all day (it used to stop after an hour).
- The clock-out reminder comes even if you never clocked in; its window then asks for both.
- Using the computer again after clocking out asks whether you are working again and opens *Add extra hours*
  from that time.
- Lunch break: "Welcome back!" when you are back at the computer, and a reminder if the break runs longer than the
  schedule's lunch plus the overtime threshold (10 minutes, adjustable).
- The clock-in window has *Absent* (holiday, sick, leave): today becomes an absence and the reminders stop.
  *Not today* stops every reminder for the day.
- Month end: on the last working day, after clocking out, a reminder to generate the timesheets; from the 1st
  until a day you choose (the 5th), one a day while last month's timesheets are not marked as sent; and a notice
  when a sent timesheet no longer matches its month.
- Once a day: proposals waiting for review; a long day (10 hours worked); too little rest between the last
  clock-out and today's clock-in (under 11 hours).
- Past days with missing times: every 30 minutes (was 10), and off with the notifications switch. Days you chose
  to leave empty can be reported again.
- Snooze from the tray menu: for 1, 2 or 4 hours, for today or for this week; *Resume notifications* ends it
  early. What falls due meanwhile comes once the snooze is over.

### Tray
- Right click the tray icon to *Clock in*, *Clock out* and *Start* / *Finish lunch break* at the current time (a
  time already set is replaced only if you confirm). Each one confirms with a notification, or says what went
  wrong. While you are at lunch the icon shows a cup.
- When Windows shuts down before you clock out, that time becomes the clock-out even with autofill off (marked
  to check at the next start).

### Settings
- New *Notifications* page: every reminder with its switch and intervals, and the windows the app opens on its
  own (*Popups*).
- On/off switches and short labels; the details are in their tooltips. Long pages scroll.

### Fixes
- A clock-out after a recorded break no longer adds the schedule's lunch break a second time.

## 1.1.1 — 2026-12-11

- After an update from inside the app, the new version opens by itself when the installation ends.
- About shows the release notes of the new version when one is available (also from *What's new* on the update
  bar). Up to date, it shows only the version and links.

## 1.1.0 — 2026-12-11

### Timesheet
- Jump to any day: click the month or week title, or the new calendar button next to it (Ctrl+G).
- Autofill month fills every working day of the month that has no times, future days included, from your schedule
  and its variations. Days already filled, weekends and holidays stay as they are.
- Home and the timesheet show the same month. Pick a month in Home and the timesheet opens on it; move to another
  month in the timesheet and Home follows. Double-click a month in the library to open its timesheet.

### Documents
- Generate all on the year page makes the Contract, Real and Detail sheets of every month, in the background.
  Choose *Only new or changed* or *Regenerate all*.
- Hours report: Export PDF saves the figures, the charts and the month-by-month table as an A4 PDF, always in light
  colours.
- Charts: in Hours worked per month, the hours above the contract are red. In Balance per month, months above the
  contract are red and months below are blue.

### App
- Ctrl+Tab and Ctrl+Shift+Tab go through the tabs in the order shown, round and round. Drag a tab to move it.

## 1.0.0 — 2026-12-10

First public release. cLockedIn tracks your working hours, extra hours and absences, and writes the monthly
timesheets for you.

### Timesheet
- Month table that works like a spreadsheet: morning, afternoon and evening times, hours, leave, place and extra
  hours. Type a time and Tab to the next cell.
- Week view with zoom (Ctrl + wheel) and scrolling. Each block shows its activity, times and note.
- One time field everywhere: type `930` or `1830`, step with the arrow keys or pick from the list.
- Extra hours with activity and note, absences (holiday, sick leave, leave by the hour), lunch break and a special
  schedule for one day.
- Autofill fills one day or a whole period from your schedule. The Delete key clears the selected day.
- Future days can be filled in ahead. Documents and reports count a day only once it has passed.

### Schedule
- Your working week, variations (printed on the Contract sheet or on the Real sheet only), your own days off and
  public holidays by country.
- First-run wizard to set it all up.

### Documents
- Contract, Real and extra-hours Detail sheets, as Word and PDF. PDF uses LibreOffice, which is free.
- Generation runs in the background, so you can keep working.
- Home page with every generated file by year and month. Each file shows whether your data changed since it was
  made. Preview, save a copy, restore an older version or delete (to the Recycle Bin).
- Preview tabs for PDF and Word files, and a draft preview from the current data before you save.
- Year dashboard: usual arrival and departure, days worked, holidays and sick days, hours and balance per month,
  extra hours by activity, and a CSV export.

### Imports
- Old Word and Excel timesheets, with column mapping. Imported times and absences replace autofilled hours; your
  manual entries stay. Importing the same file again gives the same result.
- Phone call logs and Google Timeline, as proposals you review before they are saved.
- WhatsApp and Teams chats, analysed by an AI provider of your choice, and only after you confirm.

### App
- Tray icon, start with Windows, arrival and departure reminders, automatic arrival and departure for you to
  review.
- Optional location to tell office from remote work. Only the result is kept, never the position.
- Light and dark themes, English and Italian.
- Archive with full change history and undo, search, daily backups.
- About window with this changelog, and a check for new versions on GitHub.
- Windows installer, per user, no admin rights needed.
- Free software under the GNU GPL v3 or later.
