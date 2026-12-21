# Security policy

## Supported versions

PixelHub has not made a release yet. Security fixes are made on the `main`
branch only.

| Version | Supported |
|---|---|
| `main` | Yes |
| Anything else | No |

## Reporting a vulnerability

Please report vulnerabilities privately using GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability):
open the repository's **Security** tab and choose **Report a vulnerability**.
Do not open a public issue, pull request or discussion.

Include what is affected (commit, platform, configuration), steps to
reproduce, and the impact you expect. We will acknowledge the report, keep
you informed while we investigate, and credit you in the advisory unless you
prefer otherwise. This is a volunteer project, so we cannot promise fixed
response times.

## Scope and design assumptions

Some behaviour is intentional and documented, and is not a vulnerability on
its own:

- **Plugins are trusted code and are not sandboxed.** A plugin in the
  data directory’s `plugins/` folder runs with the full privileges of the
  PixelHub process. Installing a plugin means trusting its author
  ([docs/plugins.md](docs/plugins.md)).
- **Anyone who can reach PixelHub can manage it.** There is no management
  password. Opening the UI creates or reuses a session. Anyone with network
  access can request one, change settings, approve device pairings and use
  configured integrations. Upgrading removes the old admin password hash.
- The server defaults to `127.0.0.1`. Docker and Raspberry Pi installs listen
  on the network by default. Keep both HTTP and HTTPS ports on a trusted
  network. For remote access use a private VPN or an authenticating reverse
  proxy and block direct access to the service. HTTPS encrypts traffic but
  does not restrict who can connect.
- Management writes require JSON and reject cross-origin browser requests.
  Public display pages do not automatically request management access.
  Device tokens, dashboard display links and integration credentials keep
  their own scopes. A watch-only link limits what that link can do. Anyone
  who can also reach management can still open the full UI.
- `fixed_time` / `PIXELHUB_FIXED_TIME` is a testing and demo setting.

Please report cross-origin changes to settings, leaks of stored credentials,
access beyond a device or display token's scope, reads outside the served
directories, or code execution without installing a plugin.
