# Automation: playlists, schedules, events, night mode and brightness

Select a screen in the header before opening **Automation**. For the main
display, the server stores playlists, rules, events and brightness in
[`/api/automation`](api.md). Paired and virtual screens can follow main
or save their own weekly rules in their display assignment. Browser screens
use [dashboard page rotation](dashboards.md).

The scheduler (`pixelhub.scheduler`) decides what the main display shows,
why, and how bright it is. It sleeps until the next thing it knows will
change (a playlist step, a rule boundary, the end of an interruption, a
brightness step) or until something pokes it; time comes from the injected
clock, so every behaviour below is tested deterministically.

## What decides what is shown

Highest first; the first layer that has something to show wins.

| # | Layer | Shown | Ends |
|---|---|---|---|
| 1 | **Critical event** | An interruption with priority ≥ 90 | When its hold runs out, or *End interruption* |
| 2 | **Diagnostics** | The test pattern (Main display → Diagnostics) | Its duration, or *End now* |
| 3 | **Event interruption** | The app (or alert screen) a trigger chose | Its hold, a `clear` from its source, or *End interruption* |
| 4 | **Pin** | The app chosen under *Show now* | The next schedule boundary, or *Resume schedule* |
| 5 | **Night mode** | Its quiet app, if one is set | The end of the night window |
| 6 | **Schedule rule** | The first enabled rule whose period contains now | Its end (or a higher rule starting) |
| 7 | **Default** | The default playlist or app | — |
| 8 | **Idle** | The first enabled app, else the clock | — |

An event whose trigger *announces* first is not a layer yet: while it is
announced the base keeps showing with a countdown strip over it, and the
interruption starts when the countdown ends (or on *Go now*). Layers 4–8 are
the *base*. When an interruption or diagnostics end, the display
returns to whatever the base says **at that moment**: if the schedule moved on
underneath (the 08:30 boundary passed during an alert), the display shows the
new rule; if not, it goes back to exactly what was showing, and the playlist step
that was interrupted gets its full time again.

The status every API response carries (`status.reason.label`) says which layer
is in charge, e.g. `Schedule: Morning`, `Event: Aircraft overhead`,
`Night mode`, `Pinned`, `Default: Default`, `Diagnostics: test pattern`. The
Overview and Automation pages turn it into one line:
*Weather · Schedule: Before work — next: HF conditions in 14 s* or
*Alert screen · Event: NAS offline — returns to Weather in 43 s*.

### Why a manual choice lasts until the next schedule boundary

Choosing an app under *Show now* pins it. A household expects "show the
weather" to stick while they look at it, and expects the morning playlist to
be back tomorrow without anyone remembering to undo anything. So a pin lasts
until the next time the schedule would change by itself (a rule or night mode
starting or ending), or until *Resume schedule*. With no rules and night mode
off nothing ever changes by itself, so the pin lasts until resumed. A pin also
ends diagnostics and any non-critical interruption at once (someone just chose
what to look at); later events still interrupt it. Pins survive a restart.

## Playlists

Any number of named playlists (up to 20), each with up to 50 items, a default
time on screen and optional per-item times. Disabled apps, and apps that
cannot render at the display's size, are skipped. A playlist with nothing
available is treated as absent (a rule pointing at it is skipped).

Installs from before this release keep their single rotation playlist as the
playlist **Default** (database migration 2): if rotation was on, the default
is that playlist; if it was off, the default is the app that was selected.
Version 1 backups are converted the same way on restore.

## Time Machine

Open **Automation → Time Machine** to see tomorrow on every screen. Move the
slider, use the arrow keys for individual seconds, or step ten seconds at a
time. The day arrows move through dates. The date, time and UTC offset follow
the hub's time zone. A clock change can make the day shorter or longer.

The preview lists the app and winning rule for each saved schedule. Displays
that follow main appear with the same choice. Independent displays use their
own assignments and skip unavailable apps. A playlist shows the estimated
item, position among playable items and time left in the step. Browser
screens show their published dashboard and estimated page.

![Time Machine previews different content on five displays at 09:00](images/time-machine.png)

**EST** means a projection from saved settings. The preview assumes a fresh
rotation at local midnight or when a different playlist starts. Adjacent
rules using the same playlist keep its position. Browser rotation starts
from the configured page and respects per-page dwell times. Actual playback
can differ with restarts, manual skips, pins, takeovers, browser opening
times and changes made later. Time Machine does not start apps, simulate
future readings, advance playback or save a draft.

The management endpoint `GET /api/automation/time-machine?day=1` returns one
day of playable steps and screen assignments. The day offset ranges from
−364 to 364. The browser uses elapsed seconds to scrub without making more
requests for each position.

## Ambient Intelligence

Open **Automation → Ambient Intelligence**. Choose a condition and the app
to show, then add it to the draft. Review the resulting rule or trigger,
its order and its duration before **Save and apply**. Earlier entries win.

- **Daylight** and **After sunset** create daily rules using the location in
  Settings. Set coordinates to activate them. These rules also work on
  independent weekly schedules.
- **Rain or storms** listens to the Weather app. Set a location and enable
  **Notify rain** there. A new live wet report following dry conditions
  starts the interruption. A dry report ends it early. Simulated and stale
  readings are ignored.
- **Room occupied** and **Household activity** accept signals from external
  sensors or automations. In **Settings → Custom sources**, create a webhook
  with **Raise an event** enabled. Select it in the controls or use the
  suggested ID `occupied` or `appliance`. Send a [webhook delivery](custom-sources.md)
  when the activity starts. Every delivery counts, so use separate webhooks
  for start and end signals. Keep the private URL with the sender.

These event triggers affect main and displays that follow main. With no end
signal, occupancy shows the chosen app for five minutes and household
activity for one minute. With an end webhook, or for wet weather, the
maximum hold is one hour. The trigger editor can change these defaults.
The hub does not infer occupancy from network activity.

## Weekly planner

Choose **Manage schedule** on Overview. The **EST** preview uses the server
clock and configured time zone. Use the arrows to inspect earlier or later
weeks and **Today** to return. Select a weekday for a list of start and end
times, apps or playlists, and the reason each one wins. Select a rule in
the list to edit it. Hatching marks the default content or, when that is
unavailable, the first playable app. On days the clocks change, bar widths
represent elapsed time and the agenda gives local wall times.

The preview includes unsaved changes and the main display’s night-mode app.
It projects the current settings onto the selected dates, so past weeks
are estimates too. Playlists appear as a single block. Live pins, diagnostic
screens and interruptions can change playback temporarily. The status strip
explains what is on screen now.

**Morning trains** starts a weekday draft for 09:00–10:00. **Weekend rule**
starts a Saturday/Sunday draft. **Evening clock** runs from 18:00 to 23:00,
limited to after dark when a location is set. Choose an app or a playlist
and **Save and apply**. Creating a draft leaves the displays unchanged.

### Reuse a rule

**Duplicate** copies an open rule into the current draft. To share it, open
a rule on the main display and choose **Save as preset**, then **Save and
apply**. Select it under **Shared presets** on any weekly schedule and choose
**Use preset**. This creates an independent copy at the bottom of the rule
list. Check the dates, selected days, content and priority before saving.
**Remove preset** on the main display removes only the template after you
save. Playlists referenced by a preset remain shared. Remove those presets
before deleting a playlist.

The management endpoint `POST /api/automation/preview` takes a draft
`settings` object, a `screen` ID (default `main`) and a `week` offset from
−52 to 52 (default 0). It returns seven dated rows in Monday-first order.
Each block has local `start` and `end` labels, elapsed `offset` and `duration`
in minutes, its target, source and zero-based winning and overridden rule
indices. The preview never writes settings or advances a playlist. Independent
displays use the saved shared playlists. Automation settings hold up to 50
`presets`, each with the same fields as a schedule rule. Omitting `presets`
on a settings update preserves the library. Send an empty list to clear it.

![Hallway schedule with weekday rail departures and weekend weather](images/weekly-schedule.png)

### Give a screen its own week

Select a paired or virtual screen in the header and open **Automation**. Add a
rule, choose an app or playlist under **When no rule applies**, then choose
**Save and apply**. A screen showing a fixed app or playlist starts with that
same content between rules. A screen following main starts with the main default
and a blank week. **Copy main schedule** copies the current rule list when one
exists. Later edits to the main timetable leave the copy alone.

An independent schedule uses the server time zone and skips unavailable content.
Main-display pins, interruptions and night-mode app changes stay on the main
display and its followers. Brightness can still follow main. **Follow main**
asks for confirmation before removing a screen’s independent timetable.
Per-screen app settings survive these changes.

**Shared playlists** opens the playlist editor in another tab so the schedule
draft stays open. Playlist edits affect all screens using the playlist. Each
screen controls its own playback position. Reassign any screens listed as users
before deleting a playlist, including those with disabled rules. If another
session changes the same screen while you edit, the server rejects the stale
assignment. Revert your draft and review the latest schedule before saving.

## Schedule rules

A rule is *days*, *from*, *until* and *what to show* (a playlist, which
rotates, or one app), plus an on/off switch. Examples:

- weekdays 06:30–08:30 → playlist *Morning*
- weekdays 07:30–08:30 → playlist *Before work* (placed above *Morning*)
- Sunday 13:00–16:00 → *Formula 1*
- every day 23:00–06:30 → *Clock*

Semantics:

- **Order is priority.** The first enabled rule whose period contains now wins;
  the editor flags overlaps in the week being previewed and explains which
  rule or night-mode app takes priority.
- **First date and last date.** Optional local dates limit when a rule can
  start. Both endpoints are inclusive. Select the same date twice for a
  single day and include its weekday. An overnight rule on the last day
  can finish the next morning. The API fields `start_date` and `end_date`
  accept YYYY-MM-DD or null. Weekday, time and sun conditions still apply.
- **Overnight ranges.** An *until* at or before *from* ends the next day. The
  days are the days a period *starts* on: "Fri 23:00–06:30" covers Friday night
  into Saturday morning, not Saturday night. *From* equal to *until* means 24 hours.
- **Time zone and DST.** Times are wall-clock times in the configured zone
  (Settings → time zone; else the host's zone from `/etc/localtime`). On the day
  clocks go forward, a time inside the skipped hour happens that many minutes
  after the change (cron's rule): with a 02:00→03:00 jump, 02:30 is 03:30. On
  the day clocks go back, a time that happens twice means the first one. A
  23:00–06:30 night is 7.5 hours on a normal night, 6.5 h and 8.5 h on the
  change nights.
- **Default.** When no rule applies, the default playlist or app is shown.

### Daylight and darkness

Choose **Sun condition** on a weekly rule or event trigger. **Daylight only**
runs from sunrise up to sunset. **After dark only** covers the remaining
hours. **Any light** keeps the full time window. For example, choose 00:00
to 00:00 and **After dark only** for a quiet clock from sunset to sunrise.
Put a second rule below it for daytime, or let the default fill the gap.
The same choices work on independent weekly schedules.

The server uses the same local sun calculation as brightness. It intersects
each day’s actual solar times with the weekly hours, including overnight
windows. The planner also uses each date’s own solar times, including
polar day and night. A rule with a sun condition pauses without
coordinates in Settings → Location. The API field `sun` accepts `"day"`,
`"night"` or `null` (default). For triggers this condition is checked on
arrival. An active takeover still ends on its own timer or clear event.

## Events and triggers

Apps raise events with `ctx.emit_event(...)` (see [plugins.md](plugins.md));
integrations and tests use `POST /api/events`. An event has a source (app or
integration id), a kind (`overhead`, `race-start`, `service-down`), a priority
(`low` 10, `normal` 50, `high` 75, `critical` 100, or any 0–100; critical is
≥ 90), a title, an optional detail line, an optional hold time and an optional
dedupe key.

A **trigger** says which events interrupt the display and how:

| Field | Meaning (default) |
|---|---|
| source, kind | Match only this source and/or kind (any) |
| at least | Minimum priority (normal) |
| then show | The app that sent it, a specific app, or the **alert screen** (the app that sent it) |
| show for | Hold per event, 5–3600 s (30); an event's own `hold_s` replaces it, capped at *at most* |
| at most | Cap while repeats keep extending it (300 s) |
| cooldown | After the trigger fires, new events for it are ignored (60 s) |
| debounce | Repeats of the same event within this window after it ended are dropped (30 s) |
| quiet in night mode | Ignore during night mode (on) |
| days, from–until | Only on these days and between these local times (every day, all day); overnight allowed, like rules |
| announce | Seconds to announce it on the current screen before switching (0: switch at once) |
| only while it lasts | Stay until the source says it is over (`clear`, or an event of kind *ends with*), at most *at most* |
| ends with | An event of this kind from the same source ends what this trigger shows (e.g. `left` for `overhead`) |

The first enabled trigger that matches handles an event; no match means the
event is only logged. If the app a trigger names cannot be shown (not
installed, disabled, too large), the alert screen is used instead. Apps that
an enabled trigger names as its source keep running in the background, so an
aircraft app can notice an aircraft while the clock is on screen.

### Trigger starters

**Rain starts**, **Upcoming meeting** and **Tile threshold** open editable
drafts with a five-second countdown. Save and apply when ready. The trigger
keeps its enabled source running and honours the usual quiet hours. A broader
trigger higher in the list can win first.

- Enable **Notify rain** in Weather and configure a location. Weather checks
  the existing Open-Meteo snapshot once a minute. The provider refreshes
  every 15 minutes. The first valid reading sets a baseline. A change into
  rain, drizzle or a thunderstorm raises `weather.rain`. A change out of
  that group raises `weather.dry` and ends a matching takeover early.
  Stale, failed, simulated and unknown readings cannot start or end an alert.
- In Agenda, connect a calendar and set **Notify minutes** above zero.
  The trigger listens for `agenda.starting_soon` on timed events.
- In Tiles, enable **Raise an event** on the chosen threshold. The starter
  shows the tile’s alert on the alert screen.

### Calm takeovers

Three settings make interruptions polite (the idea comes from PhoneBox's page
countdown; see [credits.md](credits.md)):

- **Announce.** With *announce* set, a takeover from the normal display first
  shows a strip over the current screen for that many seconds: `AIRCRAFT IN 3`
  across the bottom of the LED matrix (over the footer), a corner chip on
  colour screens. E-paper shows no countdown (each refresh would flash) and
  switches when it ends. While announced you can **Stay** (cancel it; its
  repeats are ignored until it would have ended) or **Go now**: on the
  Overview's "what's showing and why" strip, with
  `POST /api/events/pending/stay` or `/go`, or on a touch display that follows
  the main display (a tap stays, a swipe goes). Critical events never wait, and
  an event that preempts another interruption switches at once.
- **Minimum gap** (Automation → Calm takeovers, global): after a takeover
  ends, the next one waits in the queue until this much time has passed; it is
  dropped if it stops being relevant meanwhile. Critical events do not wait.
- **Only while it lasts.** A trigger marked so holds for its *at most* time
  instead of *show for*, and ends as soon as its source says the condition is
  over: an event with `clear: true` and the same dedupe key (title, by
  default), or an event of the trigger's *ends with* kind from the same source
  (and the same dedupe key, if it sends one). Clears work without the flag too,
  ending any interruption early, and also remove one that is announced or
  queued; a clear never starts anything.

**Precedence, in one line:** match (source, kind, priority, days and hours) →
repeats extend → *stay* window → quiet / debounce / cooldown → preempt a lower
priority interruption at once, or announce (non-critical, from the base) or
wait in the queue (equal or lower priority, diagnostics, minimum gap).

**Design note (ADR, 2026-11-29).** Announce, the minimum gap and clears are
part of the existing trigger model and interruption queue
(`scheduler/interruptions.py`), not a second rules engine: an announced
takeover is the queue's head with a start time, so priority, repeats, caps,
the queue limit and diagnostics behave exactly as before, and every behaviour
is tested under the fake clock. The countdown is drawn by an overlay hook
the engine applies after an app renders (`RenderEnvironment.overlay`), only
on the app the main display shows; a second display showing the same app at
the same size shares that frame and shows the strip too.

### Events from integrations

Besides apps, these raise events that triggers can match (by source and kind):

| Source | Kind | Raised when | Details |
|---|---|---|---|
| `tiles` | `threshold` | A tile's reading enters its alert band, with *raise an event* on in that tile's thresholds | Title: the tile label and value; detail: the page title; priority high; one interruption per tile (`dedupe_key` `tiles:<page>:<tile>`) |
| `webhook` | `hook.<source id>` | Each delivery to a webhook custom source with *raise event* on | Title: the source's *event title* expression applied to the payload, else its name; repeats extend one interruption |
| `mqtt` | `notify` | A message on `<base>/<instance>/notify` (commands on) | Title: the payload text (48 characters) |
| `mqtt` | as sent | A JSON message on `<base>/<instance>/set/event` (commands on) | Validated like `POST /api/events`; the source is always `mqtt` |
| `api` (or as sent) | as sent | `POST /api/events` | See [api.md](api.md#events-integrations-and-webhooks) |
| `push` | `notify` (or as sent) | `POST /api/notify` with a push key allowed to notify | Validated like `POST /api/events`; dedupe key `push:<key>:<title or dedupe_key>`; see [custom-sources.md](custom-sources.md#push-keys-the-easiest-way-to-put-something-on-a-display) |
| `timers` | `timer.finished`, `pomodoro.phase` | The kitchen timer reaches zero; a Pomodoro phase ends | Raised only while the app runs: a trigger with `timers` as its source keeps it running |

Each event received also appears in the event log as `automation` with its
outcome; app actions run (Start, Pause…) are logged as `app.action`.

### The interruption policy

- **Relevance.** An event is relevant for its hold time from when it arrives.
- **Repeats** (same source and dedupe key, by default source, kind and title) while it is
  showing or waiting extend it to now + hold, never beyond *at most* after it
  first arrived, and update its title and detail (an aircraft's altitude).
  A repeat that becomes critical skips its countdown or queue wait unless
  an equal or higher priority alert is showing.
- **Debounce, cooldown, night.** A new event is dropped if a repeat of it
  ended within the debounce window, if its trigger fired within the cooldown,
  or if night mode is on and the trigger stays quiet at night. Critical events
  skip all three.
- **Preemption.** A higher priority interrupts the current interruption, which
  goes back to the queue with whatever relevance it has left.
- **Equal or lower priority waits** in a queue ordered by priority, then age.
  The queue holds 8; beyond that the lowest-priority, newest entry is dropped.
  Entries with under 3 s of relevance left are dropped rather than flashed up.
- **Diagnostics** hold back non-critical events (they wait in the queue);
  critical events show even over the test pattern, which resumes afterwards.

`POST /api/events` answers with the outcome: `shown`, `announced`, `queued`,
`extended`, `cleared`, `stayed` (a person chose to stay on this one),
`debounced`, `cooldown`, `quiet`, `unmatched` or `dropped`. The Automation
page's *Send a test event* tool shows the same, and every event is written to
the event log (kind `automation`).

### The alert screen

A built-in takeover screen (`alert`, never listed in the catalogue) following
[design-language.md](design-language.md): the header names the source (its app
name, or the trigger's name for integrations) and the priority; the status
rule is grey for low, blue for normal, amber for high and red for critical; the
title is set as large as two lines allow; the detail is the footer, scrolling
if long.

## Night mode

Every day from *from* to *until* (overnight allowed): optionally dim to a
brightness, optionally show only a quiet app (e.g. the clock), and hold back
triggers marked *quiet in night mode* unless the event is critical. A pin still
wins over night mode's quiet app.

## Brightness schedule

A list of steps, "from this moment, run at N %". A moment is a time of day or
sunrise/sunset plus an offset (±180 min). Each step holds until the next; the
last step of the day carries over midnight. Night mode's brightness, when
set, overrides it during the night window; without a schedule the display's
own brightness setting applies. The level is applied to the LED panel and the
emulators; the stored display brightness is left unchanged.

Sunrise and sunset are computed locally from the configured location with the
NOAA solar calculator equations (no network). They agree with published
tables to about a minute between the polar circles. During polar day a
sunrise step applies from midnight and sunset steps are skipped; during polar
night the reverse. Without a location, sun steps are skipped (the page asks
for a location).

## Putting it together

The household example, entirely in the UI:

| Want | Set up |
|---|---|
| Clock in the morning | Rule: every day 06:00–07:30 → Clock |
| Weather and transport before work | Playlist *Before work* (Weather, Departures); rule weekdays 07:30–08:30 → it, above the clock rule |
| Show nearby aircraft when detected | Trigger: source = the aircraft app, kind `overhead`, show the app that sent it, 30 s, cooldown 2 min |
| F1 during a race | Trigger: source F1, kind `session-start`, show F1, hold 3600 s; or a Sunday rule |
| Infrastructure alerts | Trigger: source `homelab` (an integration posting to `/api/events`), alert screen, at least high, not quiet at night |
| Quiet clock overnight | Night mode 23:00–06:30, brightness 15 %, show only Clock |
