# Daily newspaper and Morning briefing

## Build the front page

![Simulated e-paper edition of The Morning Post with headlines on the left and London weather, a reminder and three calendar entries on the right](../tests/golden/newspaper_792x272.png)

Open **Applications → Daily newspaper** and set a masthead and an optional reminder. Choose an RSS or Atom feed from your custom sources or leave the source empty for Hacker News. Weather uses Open-Meteo at your location in Settings and follows your temperature units. Turn it off to leave out the weather column.

**Calendar** defaults to **Off**. To include upcoming events, add a private iCalendar link in Settings as an Agenda credential. Enter its name in the newspaper settings. **Busy** shows occupied times and hides titles. **Titles** shares the event names on screens and dashboards. These options are independent of the [Agenda](agenda.md) app. Choose **Busy** on shared screens and keep sensitive material out of the reminder.

The issue number is the day of the local year. When midnight passes, the date and the day's agenda change. The page updates as its sources refresh throughout the day. The footer gives the oldest fetch time of the displayed sources. SIM marks simulated readings and STALE marks an overdue source. The app uses the existing [news, weather and calendar providers](data-sources.md).

E-paper and colour screens fit as many headlines and events as space permits. Strip displays prioritise the lead headline. LED panels show one item at a time, continuing long stories across pages every 12 seconds.

## Schedule a morning sequence

In **Automation** on the main display, open **Morning briefing → Build briefing**. Choose a front page, forecast, commute, calendar, news and reminders. Select **Skip** for any section. Suggestions use enabled apps that fit the display and check relevant settings, such as saved train stations and calendar credentials. Check your sources in Applications before saving.

Choose your hours and weekdays or every day, then **Add briefing to draft**. The draft adds a shared playlist with 30 seconds per app and a main display rule. Older rules keep priority. Review the timeline and adjust the order, durations and priority under Playlists and Main display schedule. Choose **Save and apply**, or **Revert** to discard the draft.

Screens following the main display use its schedule. You can assign the shared playlist to a separate screen using that screen's own [automation](automation.md). For an e-paper screen, consider a single Daily newspaper rule so it can hold the page between updates.
