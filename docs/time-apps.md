# Clocks, timers and everyday displays

Choose a display, open **Applications** and select one of these eight
offline apps. Where a time zone is optional, leave it empty to follow the
hub or choose a zone such as `Europe/London` to keep that city's time.

## Word clock

![Analogue dial and the time written as seventeen minutes past nine](images/apps/word_clock.png)

The clock spells out the exact minute in English. At 09:37 it reads
“twenty-three minutes to ten”. At 11:45 it reads “quarter to noon”.
On colour displays and e-paper an analogue dial shows the same time.
The separate Word clock dashboard widget uses five-minute steps.

The `word_clock` app exposes `phrase`, `time` (24-hour HH:MM), `iso`
(local date and time with UTC offset) and `timezone` in its dashboard state.

## Time progress

![Four progress bars for the day, week, month and year](images/apps/time_progress.png)

The four bars show how much of the local day, week, month and year has
elapsed. Weeks start on Monday by default. Choose Sunday in **Week start**
to change that boundary. Each bar resets at local midnight on the first day
of its next period.

The app measures actual elapsed time. In London a day can last 23 or 25
hours when clocks change. During a repeated hour the bars keep advancing.
Percentages are rounded down to whole numbers on LED matrices or tenths on
larger screens, so an unfinished period never reads 100%.

The `time_progress` app exposes `iso`, `timezone` and `week_start` plus
`day`, `week`, `month` and `year` objects. Each contains `start` and
`end` as UTC instants, `elapsed_seconds`, `total_seconds` and the unrounded
`percent`. A dashboard can use `day.percent` for a progress meter.

Word clock and Time progress use the start of the current minute and request their next frame
at the following minute boundary. On e-paper the device's refresh interval
can delay the visible change.

## Clock

Set a time zone and choose 12 or 24 hours. For a moving display, try the
seconds ticker. For paper, start with the hour, minute and date.

![Clock at 09:17 with the date and seconds ticker](images/apps/clock.png)

## World clocks

Set up to six zones and choose which one counts as home. Add city names
to replace the default labels. The date on each row helps when a call
crosses midnight in one of the cities.

![World clocks for London, New York, Tokyo and Sydney](images/apps/world_clocks.png)

## Countdown

Give each event a name and a date or time. Choose **Days** for a date or
**Full** for a more precise countdown. **After** controls whether past
events disappear or show elapsed time. A display can rotate up to four events.

![Holiday countdown broken down into days, hours, minutes and seconds](images/apps/countdown.png)

## Timers

Choose a kitchen timer or Pomodoro. For Pomodoro, set the work period,
short and long breaks, and the number of focus periods before a long break.
Use **Start** in the app controls. E-paper refreshes can lag behind a short
timer, so use a faster display when seconds matter.

![A ten-minute kitchen timer waiting to start](images/apps/timers.png)

## Message board

Write up to four pages and leave unused ones empty. Adjust the type size,
alignment and border to suit the screen. Check long messages at the target
size, especially on paper where the message stays still.

![A centred two-line welcome message in amber](images/apps/message.png)

## Sun & moon

Set a location and time zone in **Settings**. Choose the sun, the moon or
both. The colour layout draws a daylight curve and the lunar phase side by side.

![Sunrise, sunset and length of daylight beside a waning moon](images/apps/sun_moon.png)
