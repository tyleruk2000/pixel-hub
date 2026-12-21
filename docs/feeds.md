# News & feed ticker

Choose a screen in the top bar, then open **Applications → News & feed ticker**.
For a quick start, enable **Hacker News** and save. For a different publication,
choose a **Saved RSS or Atom feed**. Picking a feed turns off Hacker News.
If a previous source used an expression, choose **Use headlines** to clear it.
Leave **Label** empty to keep the publication's name.

Use **Save for this display** for a screen with its own feed. The main
display's **Save** changes the shared default. Other screens with their own
settings keep them. Include the app in the selected display's rotation to
show it alongside other apps.

## Add one publication

1. Follow **Manage feeds** to **Settings → Custom sources**.
2. Under **New source**, choose **RSS or Atom feed**, give it a name and
   choose **Add**. Paste the public feed URL into the new entry. Use a feed
   address rather than the publication's home page. Avoid URLs with secrets.
3. Choose **Save sources**, return to the app and pick the feed by name.

## Import subscriptions

1. In **Settings → Custom sources**, choose **Import OPML**. Pick a UTF-8 OPML
   file up to 1 MB with at most 2,000 outlines.
2. Review the feed names and full addresses, including any query strings.
   Select only URLs you trust. Feed addresses are stored in plain text and can
   appear in backups. Never import links containing tokens or private data.
3. Choose **Import selected**. Review the new cards and use **Save sources**
   to keep them, or **Revert** to discard all unsaved source changes.
4. Return to **News & feed ticker**, choose the saved feed and save.

The browser reads the file locally. It ignores folders, references to other
subscription lists and non-feed links, flattens nested feeds, and skips
duplicates, non-HTTP(S) addresses, embedded credentials and obvious local
addresses. DTDs, custom entities and XML stylesheets are refused. The importer
does no network lookups. PixelHub checks resolved addresses when fetching and
leaves private network access off for every imported feed. There are 32 source
slots across all types. Each imported feed starts with a 15-minute refresh
and ten entries. See [custom sources](custom-sources.md) for manual setup,
network controls and expressions for other sources.

## Hacker News

Enable **Hacker News** for a shared list of top stories. No account or custom
source is needed. PixelHub checks the first ten ranked items every ten minutes
while in use. Jobs, deleted items and unavailable stories may shorten the list.
A failed refresh retains the last good snapshot. The stale marker appears
after 30 minutes. Simulation uses local sample headlines and a **SIM** badge.

![Simulated Hacker News page on a colour display with the second of three headlines in large type and the next story below](../tests/golden/feed_hn_800x480_colour.png)

**Max items** can shorten the list. **Page seconds** controls rotation on LED
matrices and colour displays. In **Paged** mode, a long headline continues
on the next LED page. The counter shows pages, including continuations.
**Scroll** runs a continuous ticker on matrices. E-paper
keeps the top headlines in place. Dashboard state includes the title,
headlines, mode, fetch time and simulation and stale flags.
