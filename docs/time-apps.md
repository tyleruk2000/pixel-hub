# Word clock and Time progress

Both apps run offline. Select the display you want to change, open **Apps**
and choose **Word clock** or **Time progress**. Leave the time zone empty to
follow the system setting. Choose an IANA zone such as `Europe/London` to
keep a display on that city's time when the system zone changes.

## Word clock

The clock spells out the exact minute in English. At 09:37 it reads
“twenty-three minutes to ten”. At 11:45 it reads “quarter to noon”.
On colour displays and e-paper an analogue dial shows the same time.
The separate Word clock dashboard widget uses five-minute steps.

The `word_clock` app exposes `phrase`, `time` (24-hour HH:MM), `iso`
(local date and time with UTC offset) and `timezone` in its dashboard state.

## Time progress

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

Both apps use the start of the current minute and request their next frame
at the following minute boundary. On e-paper the device's refresh interval
can delay the visible change.
