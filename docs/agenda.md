# Agenda

Agenda shows events in progress and upcoming events over the next seven days.
It is a read-only view. No calendar account or login session is needed.

![SIM · Private calendar with five appointments marked Busy](images/apps/agenda.png)

1. In your calendar service, find its private iCalendar subscription link.
   Use the direct HTTPS link to the ICS feed. Treat it like a password.
2. In PixelHub, open **Settings** and save it under **API credentials**
   with the name `agenda_url`.
3. Select a display, open **Applications** and choose **Agenda**. The app uses
   `agenda_url` by default. For another calendar, save an additional
   credential such as `agenda_home` and enter just its name in that
   display's **Credential** field.

**Privacy** is on by default. Screens, dashboard state and reminders show
**Busy** in place of every title. Dates and times remain visible. Turn
privacy off only if the people who can view that display, dashboard or
reminder may see your event titles. Entries explicitly marked private or
confidential still read **Busy**. The app does not display attendees, notes,
locations, identifiers or the subscription URL.

For reminders, set **Notify minutes** from 1 to 120 and choose
`agenda.starting_soon` in Automation. The default of zero disables them.
Only upcoming timed events from a fresh, live feed can trigger a reminder.
Agenda checks once a minute while running. Adding a display or dashboard
widget keeps it active. Simulated calendars show **SIM** and work without
a saved link.

## What the app reads

- Agenda requests the feed every ten minutes. After 30 minutes without
  a successful update, the display marks previously loaded events as stale.
  The app rejects redirects, private network addresses, account logins and
  responses over 1 MiB. Use the direct feed URL.
- It reads up to 2,048 events, including all-day dates, UTC times, IANA time
  zones and local times. Times without a zone follow PixelHub's system
  setting. All-day end dates are exclusive.
- The [iCalendar](https://www.rfc-editor.org/rfc/rfc5545.html) subset covers
  daily or weekly recurrence, intervals, a count or end date, weekly
  weekday lists, exclusions and moved or cancelled occurrences. Use
  `DTEND` for the end time. Custom time zones, `DURATION`, `RDATE`,
  monthly or yearly rules and complex recurrence patterns are unsupported.
  **Partial** means events were skipped. Check the original calendar for
  the complete schedule.
- Dashboard state contains up to 24 `events` with `title`, UTC `start` and
  `end`, and `all_day`. It also reports `privacy`, `configured`, `simulated`,
  `stale`, `skipped` and `fetched_at`.
