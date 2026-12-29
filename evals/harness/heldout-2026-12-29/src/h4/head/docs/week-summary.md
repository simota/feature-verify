# Week summary, copying and submitting

The hours of a day are, as before, the time from start to end minus the break.
A day without a start or an end counts as 0:00.

## Requirements

1. The hours shown for a day are rounded to the nearest quarter hour: up to
   7 minutes over a quarter hour are dropped, 8 minutes or more are rounded up.
   8:07 of work is shown as 8:00, and 8:08 as 8:15.
2. "Week total" is the sum of the rounded daily hours shown in the table above
   it, so that anyone adding up the column gets the same figure.
3. A day whose rounded hours are more than 10:00 has the note "Long day". A day
   whose rounded hours are 10:00 or less does not.
4. "Copy last week" copies start, end and break from the week before into the
   same weekday of the week on screen, but only into days that have neither a
   start nor an end time. Days that have either are left as they are. Weekdays
   that have neither in the week before are not copied. Copied times are saved
   like typed ones.
5. "Submit week" makes the start, end and break fields of that week read-only.
   They stay read-only after reloading the page and after going to another week
   and back. Weeks that have not been submitted can still be edited.
