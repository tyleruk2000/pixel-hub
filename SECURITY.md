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

- **Plugins are trusted code and are not sandboxed.** A plugin in a
  configured `plugin_dirs` directory runs with the full privileges of the
  PixelHub process. Installing a plugin means trusting its author
  ([docs/plugins.md](docs/plugins.md)).
- **PixelHub is designed for a trusted local network.** It binds to
  `127.0.0.1` by default. The display pages, the WebSocket stream and the
  Phase 1 API are read-only and unauthenticated. The management interface
  (Phase 2) adds authentication, but it is **not** intended to be exposed
  directly to the internet; use a VPN or an authenticating reverse proxy for
  remote access.
- `fixed_time` / `PIXELHUB_FIXED_TIME` is a testing and demo setting.

Reports that show these boundaries can be bypassed (for example, changing
settings without authentication once it exists, reading files outside the
served directories, or code execution without installing a plugin) are in
scope and very welcome.
