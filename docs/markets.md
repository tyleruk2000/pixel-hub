# Markets

Select a display, open **Applications**, choose **Markets** and pick a **View**.
Each display can use its own view and symbols. The default currency view
works without an account. For the others, save the key under the exact name
shown below in **Settings → API credentials**. Simulated sources work without
keys and carry a **SIM** badge.

![SIM · GBP reference rates in euros, US dollars and yen](images/apps/markets.png)

| View | What to enter | What you see |
|---|---|---|
| FX | A base currency such as `GBP` and up to four comma-separated quotes such as `EUR,USD,JPY` | The amount of each currency per one unit of the base. **REF** means a European Central Bank reference rate via [Frankfurter](https://frankfurter.dev/). |
| Crypto | A base currency and one or two CoinGecko IDs, for example `bitcoin,ethereum`. Use a Demo key named `coingecko_demo_key`. | Delayed prices in the selected currency. Larger screens include the 24-hour percentage change and local time of the quote. [Powered by CoinGecko](https://www.coingecko.com/en/api). |
| Stock | A ticker such as `IBM` and an `alpha_vantage_key` | **EOD** is the end-of-day price from Alpha Vantage, in the instrument's quoted units. The change compares it with the previous close. |
| Index | An index symbol such as `DJI` and an `alpha_vantage_key` with index access. Some symbols require a **paid plan**. | The latest weekly close in index points. The percentage compares the two latest weekly records. |
| Exchange | A four-character exchange code such as `XNYS` and a `twelve_data_key` | The estimated time until regular trading opens or closes. **EST** marks this as an estimate. The app counts down from Twelve Data's reported duration. It shows `--` once that duration expires or becomes stale, until the next report. |

## Timing and limits

The date beside a price is the source's date. **Updated** records when
PixelHub fetched it. Reference rates and closing prices can stay unchanged
over weekends and holidays. These are informational displays. Check the
original source before relying on a value.

The FX, stock and index views refresh every six hours. Crypto refreshes every
ten minutes, and the exchange view every five minutes. Screens requesting
the same data share one fetch. Different symbols, exchange codes or currency
lists can add requests to the same account. See [data sources](data-sources.md#markets)
for the endpoints, attribution, usage restrictions and quotas.

## Dashboard fields

The `markets` state includes `view`, `source`, `fetched_at`, `needs_key`,
`delayed`, `estimated`, `simulated` and `stale`. Each item in `quotes` has
`symbol`, `value`, `as_of` and `change_percent`. Unavailable values are
null. The exchange view supplies `exchange`, `is_open` and
`remaining_seconds` at the latest minute update.
