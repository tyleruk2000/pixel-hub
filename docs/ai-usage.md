# AI usage

Show a spending target, account credits or a reported quota on a display.
Each provider gets its own page. The ring shows the share used. **Reset**
counts down to the end of a reporting window. **Full in EST** estimates
when you will reach the limit at your recent pace. On the smallest panels
**RST** means reset and **EST** is the estimated time to the limit.

![SIM · API spending, budget forecast and reset countdown](images/apps/ai_usage.png)

## Put it on a display

1. Choose the display, open **Applications → AI usage** and turn on **Simulate**.
   Save and show the app. The two sample pages carry a **SIM** mark.
2. Under **Settings → Custom sources**, create a **Push key** for each
   report. For example, use `openai-cost` for spending and `claude-5h` for
   the five-hour window. Leave notification and display-control permissions
   off. Copy each secret token when it appears and keep it on the machine
   sending the data.
3. In **AI usage**, switch off **Simulate** and put the IDs in **Push key
   IDs**, for example `openai-cost, claude-5h`. The IDs determine page order.
   You can use up to four. A push replaces that key’s previous reading, so
   give distinct windows separate keys.
4. For monthly USD spending, enter an optional **Monthly budget (USD)**.
   PixelHub applies this target separately to each monthly USD report
   without an explicit limit. Zero disables it. This changes only the
   comparison on the display. It cannot enforce a spending cap.
5. Save and send a reading. Keep the app on a display or dashboard while
   collecting history. PixelHub samples the latest delivery every five
   seconds while the app runs. The push service keeps only the latest
   reading in memory.

## Send a report from your computer

Use Python 3.11 or later and the [standalone collector](../tools/ai-usage/collect.py).
It runs once per invocation, prompts for secrets without displaying them and
sends a one-hour reading. Use your hub’s HTTPS address or HTTP on the same
computer via loopback. The destination must be the exact push path with
no token in the URL. The examples assume the hub is on this computer.

```sh
python3 tools/ai-usage/collect.py openai http://127.0.0.1:8080/api/push/openai-cost
python3 tools/ai-usage/collect.py anthropic http://127.0.0.1:8080/api/push/anthropic-cost
python3 tools/ai-usage/collect.py openrouter http://127.0.0.1:8080/api/push/credits
```

Enter the matching PixelHub push token first, then a reporting key. OpenAI
and Anthropic report organization API costs in USD for the current UTC
month. Account reporting access is required. OpenRouter compares lifetime
usage with purchased credits. Expiring credits, grants or adjustments can
make the usable balance different. Only totals go to the hub.

For local tools, supply official output on standard input. The collector
reads no saved logins, session files or private endpoints.

| Mode | Input | Reading |
|---|---|---|
| `claude-5h` or `claude-7d` | One JSON document supplied to your Claude Code status line | The matching reported rate-limit percentage and reset time, when available |
| `codex` | The JSON Lines stream emitted by your own `codex exec --json` run | Completed-turn input plus output tokens and a count of distinct threads in the stream |

For example, pipe the output of an existing command to the collector.

```sh
codex exec --json 'Summarize the local working tree' | \
  python3 tools/ai-usage/collect.py codex http://127.0.0.1:8080/api/push/codex-run
```

Running Codex consumes your normal usage. The collector discards message
contents and identifiers. A run has no reported plan limit, so no quota
percentage or exhaustion prediction is shown. Cached and reasoning tokens
are already included in the totals.

For unattended runs, pass `--secrets-fd 3` and connect file descriptor 3
to a pipe from your secret manager. Supply one line containing the push
token followed, for remote reports only, by the provider key on a second
line. Keep credentials out of command arguments and shell history. Run
remote reports every 15–30 minutes or less often according to provider
limits. A failed report exits with status 1. Check the key, source and
reporting permissions. No partial cost total is sent on a failed page.

## Send your own aggregate

The [push API](custom-sources.md#push-keys-the-easiest-way-to-put-something-on-a-display)
accepts a JSON object with a `data` field. A minimal report is shown below.
Replace these illustrative values and dates with your own observations.

```json
{
  "ttl": 3600,
  "data": {
    "provider": "Lab",
    "window": {"start": "2026-12-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"},
    "used": 37.42,
    "limit": 100,
    "unit": "USD",
    "sessions": 12
  }
}
```

Use a short provider name, a non-negative numeric `used` and a short unit.
Omit `limit` when unknown. Omit `window` for lifetime totals, or give
both boundaries with time zones. `resets_at` is also accepted for `end`.
`sessions` is an optional count. Set `estimated` to true for inferred
readings so the display marks them **EST**. Set `cumulative` to false for
individual runs. Send only these fields. The push endpoint checks the
envelope and the app validates the contents.

## Forecasts and alerts

PixelHub stores up to 96 timestamped cumulative readings per slot in the
app’s local SQLite storage. A least-squares line through at least three
different delivery times spanning two minutes estimates the hourly rate.
The lookback defaults to 24 hours. A new window, changed source or unit,
or a lower counter starts a fresh series. Simulated readings never enter
the stored series or raise events.

A zero rate, unknown limit or reset before exhaustion leaves the forecast
at **--**. For a UTC calendar-month USD total, month-end **EST** adds the
estimated rate over the remaining hours to the last observed spend.
The sparkline shows the observed totals. Delayed provider reports and
bursty work can skew projections. Use the provider’s invoice for billing.

When a fresh reading reaches the warning threshold (default 80%), the app
raises `ai.quota_warning`. The first reading in a new non-overlapping window
raises `ai.quota_reset`. In **Automation**, select source `ai_usage` and the
event kind to decide what happens. Stale, expired and invalid readings
show **--**. See [source access and terms](data-sources.md#ai-usage).
