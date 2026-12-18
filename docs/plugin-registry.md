# ADR-20 · Community plugin registry

**Status** · Design accepted for future implementation, 18 December 2026.
PixelHub currently loads [trusted local Python plugins](plugins.md). There is
no public index, download service or installer yet.

## Decision

Keep discovery separate from installation. The community can publish a
reviewed, signed, static catalogue. The owner chooses a specific release,
reviews its source and installs it locally on the server. This extends ADR-5.

A plugin runs in the same process as PixelHub. It can read credentials and
private dashboard data, access the network and change files. A signature
identifies who published the bytes. It cannot guarantee safe behaviour.
The password-free management site must never expose an upload, remote install
or shell command endpoint. A dashboard link grants no installation rights.

## Publisher and review process

1. Submit a catalogue entry with a stable app ID, source repository, immutable
   source revision, license, maintainer contact and publisher verification key.
   The first reviewer checks control of the repository and key. Reserve
   built-in IDs, system apps and existing publisher IDs. Reject names that
   collide after the loader converts punctuation to underscores.
2. Publish a source archive with its detached signature and deterministic
   build instructions. A release has one immutable identity, the app ID and
   semantic version. Any byte change requires a new version. The archive
   contains one plugin package with `__init__.py`, sources, original or
   appropriately licensed assets and notices. Exclude executables, bundled
   interpreters, dependency installation scripts and generated caches.
3. Review source changes, dependencies, credentials, declared data use,
   and terms. Check both LED sizes, e-paper and colour images, simulated data,
   public state redaction, configuration upgrades and behaviour without a
   network. Run contributor code in an isolated disposable runner without
   secrets, publishing permissions or access to a home network.
4. A separate maintainer approves publication. A release job signs catalogue
   metadata without importing contributor code. Record ownership changes
   explicitly. A repository rename alone cannot transfer the app ID.

## Catalogue contract

The proposed first release is a single signed JSON snapshot. Sign the exact
UTF-8 bytes, verify them before parsing, and reject duplicate keys. Use a
maintained signature library with Ed25519. Ship catalogue trust roots with
PixelHub, separate from the publisher keys in authenticated entries. Keep
private signing material outside PixelHub and the repository.

| Scope | Required fields |
|---|---|
| Snapshot | Schema version, monotonically increasing sequence, UTC issue and expiry times, publisher keys, releases, revocations |
| Identity | App ID, name, version, publisher ID and key ID, license identifier, repository URL and full revision |
| Compatibility | Supported PixelHub and Python version ranges, display profiles, minimum matrix size and declared optional dependencies |
| Data use | External hosts and purpose, credential names, local storage and hardware needs, public state fields and attribution |
| Artifact | HTTPS archive and signature URLs, exact compressed byte count, SHA-256 digest, review reference and release notes |
| Withdrawal | App ID and version or publisher key ID, UTC date, reason and remediation |

Treat all display text as plain text. Reject unknown schema versions and
incompatible versions. Never send the installed app list, display names,
location, settings or API keys to a catalogue server. Fetch a snapshot only
on request. Cache the last verified sequence and bytes in SQLite. Offline
browsing shows the last check time. Expired or rolled-back metadata cannot
authorise an installation. Normal startup and installed plugins work offline.

## Installation, upgrades and recovery

An eventual local installer must show a source link, any newly requested
access, dependency changes and the exact version before confirmation.
Verify the snapshot, release status, publisher signature, size and digest.
Reject unexpected redirects, links, device files, absolute paths, parent
traversal, duplicate paths and case collisions. Bound the download, extracted
size and file count. Stage outside the discovery directory on the same
filesystem. Never import a plugin just to read its catalogue metadata.

Stop the service, take a private backup of data and installed code, then
rename the reviewed package into `<data_dir>/plugins/`. Keep the previous
version outside discovery. Start the service and check the app ID, version,
health and saved settings. On failure, stop it, restore the previous code
and any changed data, and restart. PixelHub's settings export alone excludes
plugin code, credentials and app storage. Upgrades and removals always
require local action. Never automatically purge user data on removal.

A revoked release or publisher key blocks further installations and produces
a warning with recovery instructions. For suspected compromise, disconnect
the host, remove the package with the service stopped, restore trusted data
and rotate exposed credentials. Replace a compromised catalogue root through
a trusted PixelHub release. An offline client cannot know about later
revocations, which is why fresh metadata is required before installing.

## Consequences

Static hosting keeps runtime and moderation infrastructure small. Manual
review limits publication speed and owners still need host access. Automatic
package downloads at startup would add an availability dependency and run
third-party code without a local decision. A web marketplace would turn
access to a trusted LAN into permission to install server code. Both options
are excluded. Revisit web installation only if a future execution model
isolates plugins and enforces permissions independently of the plugin.
