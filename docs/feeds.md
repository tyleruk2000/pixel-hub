# Feed ticker

Choose a screen in the top bar, then open **Applications → Feed ticker**. Save
either a custom source ID or turn on **Hacker News**. Switching back restores
your previous source and expression. A label overrides the feed title.

## Import subscriptions

1. In **Settings → Custom sources**, choose **Import OPML**. Pick a UTF-8 OPML
   file up to 1 MB with at most 2,000 outlines.
2. Review the feed names and full addresses, including any query strings.
   Select only URLs you trust. Feed addresses are stored in plain text and can
   appear in backups. Never import links containing tokens or private data.
3. Choose **Import selected**. Review the new cards and use **Save sources**
   to keep them, or **Revert** to discard all unsaved source changes.
4. Copy the lowercase ID shown under a feed name into **Source** in Feed
   ticker. Leave **Expression** empty for RSS and Atom. Turn off **Hacker
   News**, then save.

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

**Max items** can shorten the list. **Page seconds** controls rotation on LED
matrices and colour displays. **Scroll** runs a ticker on matrices. E-paper
keeps the top headlines in place. Dashboard state includes the title,
headlines, mode, fetch time and simulation and stale flags.
