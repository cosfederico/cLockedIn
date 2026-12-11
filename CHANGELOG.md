# Changelog

Notable changes to cLockedIn, newest first. Versions follow [semantic versioning](https://semver.org). Each release
is on [GitHub](https://github.com/cosfederico/cLockedIn/releases) with its Windows installer.

## Unreleased

- Arrival and departure are now *clock in* and *clock out* across the app.
- Clocking in follows the computer: the first sign-in, unlock or wake of the day is the suggested clock-in time
  (not only the first start of the app), and the reminder comes right then: "Good morning! Clock in at 08:57?".
- Using the computer again after clocking out (past the overtime threshold) asks whether you are working again
  and opens *Add extra hours* from that time.
- Lunch break from the tray: "Welcome back!" when you are back at the computer, and a reminder if it runs longer
  than the schedule's lunch plus the overtime threshold (10 minutes, in *Settings → Notifications*).
- The clock-in window has *Absent* (holiday, sick, leave): today becomes an absence and the reminders stop.
- Month end: on the last working day, after clocking out, a reminder to generate the timesheets; from the 1st,
  until a day you choose (the 5th), one a day while last month's timesheets are not marked as sent; and a notice
  when a sent timesheet no longer matches its month.
- Once a day: proposals waiting for review ("3 proposals to review", opens the review); a long day (10 hours
  worked, adjustable); too little rest between the last clock-out and today's clock-in (under 11 hours).
- Notifications have buttons: *Clock in at 08:57* / *Clock out at 18:05* record the time straight away,
  *Not today*, *Snooze 1 h*, and *Generate*, *Review*, *Add extra hours*, *Show the days* where they fit. Clicking
  the notification itself still opens its window. They are Windows notifications made by the app (nothing to
  install); where Windows can't show them, the tray balloons are used as before.
- Snooze notifications from the tray menu: for 1, 2 or 4 hours, for today or for this week. *Resume
  notifications* ends it early; the menu and the icon's tooltip say until when. What falls due meanwhile comes
  once the snooze is over.
- Long settings pages scroll.
- Settings use on/off switches and short labels; the details are in their tooltips.
- Record times from the tray icon (right click): *Clock in* and *Clock out* use the current time
  (one already set is replaced only if you confirm), *Start lunch break* / *Finish lunch break* close the morning
  and open the afternoon. Each one confirms with a notification, or tells you what went wrong. While you are at
  lunch the icon shows a cup.
- A departure set after a recorded break no longer adds the schedule's lunch break again.
- New *Settings → Notifications* page: every reminder, its interval, and every window the app opens on its own,
  each with its own switch.
- The arrival reminder repeats every 10 minutes until the arrival is set (it used to stop after an hour).
- The departure reminder comes even if the arrival was never set; its window then asks for both.
- *Not today* is on the arrival reminder too, and stops all reminders for the day.
- The reminder about past days with missing times comes every 30 minutes (was 10) and obeys the reminders switch.
- Days you chose to leave empty can be reported again (*Include days left empty*).
- When Windows shuts down with today still open, that time is recorded as the departure even with autofill off
  (marked to check at the next start; switch in *Settings → Background*).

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
