# Uptime and Infrastructure

Select a display and open **Applications**. Choose **Uptime** to check a service or
show a workflow outcome. Choose **Infrastructure** for system resources or
summaries from your existing monitoring tools. The settings can differ by
display. Each view also has an offline **SIM** example.

## Uptime

![SIM · HTTP service check with status and response time](images/apps/uptime.png)

For an HTTP, TCP or Kuma monitor, save the exact target under **Settings →
API credentials** as `uptime_endpoint`. For a second service, create another
credential such as `uptime_studio` and choose that name in **Credential**.
Set a short public display name. The address stays off the screen and out of
the app's dashboard state.

| View | Target credential value | Meaning |
|---|---|---|
| HTTP | Your service's direct health URL, for example `https://service.example.org/health` | A 2xx response is up. Other responses, including redirects, are down. The reading includes the status code and time to receive the headers. Use an endpoint that is safe to GET. |
| TCP | One listener, for example `tcp://service.example.org:8123` | A successful connection is up. PixelHub sends no application data and closes the connection. This checks reachability only. |
| Kuma | The direct metrics URL, for example `https://kuma.example.org/metrics` | Enter the exact **Monitor** friendly name. Missing or duplicate monitors show `--`. Pending or maintenance states appear separately. |

For a protected Kuma endpoint, use a metrics API key with an empty username.
The stored credential takes the form `https://:API_KEY@kuma.example.org/metrics`.
Use HTTPS, encode special URL characters in the key and never use an account
password. PixelHub strips the user information from the URL and sends the
key only to that fixed host in an Authorization header.

Checks run once a minute with a six-second timeout. Use services you own
or have permission to check. **Allow private** enables a chosen service on
a trusted LAN. Public addresses are required by default. PixelHub validates
the DNS result, connects to a checked address and never follows redirects.
A blocked or unresolvable target reports a check error. A timeout or refused
connection on an HTTP or TCP check reports down. A failed Kuma fetch gives
no new evidence about the monitored service.

Enable **Notify** and create Automation triggers for `uptime.down` and
`uptime.up`. A change between two fresh confirmed states emits one event.
The initial reading, stale readings, failed fetches, simulated sources and
workflow runs do not trigger these service notifications.

### GitHub Actions

Choose **Actions** and set **Repository** to `owner/repository`. An optional
**Branch** limits the results. Public projects need no credential. For a
private project, store a fine-grained GitHub token as `github_actions_token`
with read-only Actions access to the selected repository. The first returned
workflow run supplies the outcome, run number and update time. No commit
messages, logs or repository contents are displayed. Refreshes normally
occur every five minutes. Multiple repositories share the rate limit.

## Infrastructure

![SIM · CPU, memory, disk and uptime on the local host](images/apps/infrastructure.png)

**System** works without any setup. It shows CPU use, memory use, space used
on the root drive and host uptime. A host that restricts a counter shows
`--` for it. In a container the figures reflect what the runtime exposes.

For the other views, add a [custom source](custom-sources.md) under
**Settings**. Use a direct HTTP JSON endpoint, webhook or local JSON export.
Enter the custom source ID in **Source**. Add a short **Label** to identify
the service. Store authorization header values as credentials. Use scoped
read-only access, verify the destination and enable LAN access only for
trusted sources. Use an export if the service requires a client certificate
or a private CA that the hub does not trust.

| View | Input and displayed fields |
|---|---|
| Prometheus | An instant query returning a scalar or one numeric vector sample. Set **Unit** if needed. Ambiguous results and non-finite values show `--`. |
| Grafana | The health endpoint's database status and version. |
| Kubernetes | One Deployment status. The rows show desired, ready, available and updated replicas. Missing fields stay unknown. |
| Proxmox | A node's CPU usage, memory and root volume use and uptime. |
| Docker | Up to 24 container names and states. The display shows four per page. Colour and LED displays rotate every ten seconds and support next/previous. E-paper keeps the first page. |

For a single Prometheus trend, configure a Dashboard tiles sparkline using
the same custom source and `data.result[0].value[1] | number` for a one-item
vector, or `data.result[1] | number` for a scalar. A Kubernetes tile can read
`status.readyReplicas`. See [source details](data-sources.md#uptime-and-infrastructure)
for the endpoints and permissions.

### Docker safety

Do not mount the Docker socket, even read-only. Access to the socket can
allow control of the host. Use a filtered, authorized JSON export or a
proxy that exposes only the list response and omits sensitive fields.
A minimal example for a test webhook is shown below.

```json
[{"Names":["/example-service"],"State":"running"}]
```

The app reads only the first name and the state for each entry. It has
no container commands. Check that the names are appropriate for everyone
who can view this display.

## Verification on your installation

Compare the host counters with your system monitor. Check a known service
while it is healthy and compare the result with its own health page. For
Actions, compare the run number and result with the repository. For a
custom source, compare one reading with the source's own UI. Use the **SIM**
mode to preview the layouts without exposing service data. The automated
tests exercise fixtures and mock transports. They do not test your private
services or tokens.
