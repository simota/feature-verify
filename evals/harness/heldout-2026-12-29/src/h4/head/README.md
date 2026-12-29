# Timesheet

A page for writing down start, end and break for each day of a week. Entries are
kept in the browser (localStorage). `/#2025-03-03` opens the week of that Monday;
without a date the current week is shown.

    npm start        # http://localhost:3000/ (set PORT to change)
    npm test         # browser tests

The tests need `playwright`; a global installation is enough.

An end time earlier than the start time means the shift ended the next day.

The week summary, "Copy last week" and "Submit week" are described in
[docs/week-summary.md](docs/week-summary.md).
