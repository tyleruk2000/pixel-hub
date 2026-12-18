# HTTPS (optional)

PixelHub serves plain HTTP on its port (8080 by default) at all times. HTTPS is
**optional**: you rarely need it on a home network, but some browser features
only work on `https://` pages (or `localhost`), for example installing a web
app or flashing firmware over USB from the browser, and you may simply prefer
encryption. Everything is set up in the web UI under **Settings → Security ·
HTTPS**; there are no environment variables or files to edit.

When HTTPS is on, PixelHub serves the same web UI and API on a second port
(8443 by default) from the same process. Network displays (ESP32 and the
Python virtual device) keep using HTTP: their firmware does not check
certificates, so HTTPS would add nothing for them.

**Limit access to trusted clients on both ports.** HTTPS encrypts the
connection. Anyone who can reach the UI can manage PixelHub without a
password, including over HTTPS.

## Two ways to get a certificate

### Generate one here (the default)

PixelHub creates a small **local certificate authority** (CA) and uses it to
sign a certificate for this machine. The certificate names:

- the host name, `<host name>.local` and `localhost`;
- every current LAN address (and `127.0.0.1`, `::1`);
- the host of the public address set under Settings → Network.

It is valid for 397 days (Apple's limit) and is issued again automatically 30
days before it expires and whenever the host name or LAN addresses change
(checked at start-up and every 12 hours). Renewed certificates are picked up
without a restart. The CA stays the same, so you trust it **once per device**.

The CA can only vouch for local names: name constraints limit it to this host
name, `.local`, `localhost`, `home.arpa`, `.lan`, `.internal`, private and
loopback addresses, and the public address's host at the time it was made.
Even if someone copied its key, devices that trust it would not accept a
certificate it signed for, say, your bank. If you later give PixelHub a public
address outside those names, the UI says so; **New CA…** makes a fresh CA that
includes it (every device then needs to trust the new one).

Files live in `<data dir>/tls/` (directory `0700`, every file `0600`):
`ca.crt`, `ca.key`, `server.crt`, `server.key`. They are never in backups.

### Use your own certificate

Choose **Use my own certificate** and paste (or load from files) the PEM
certificate chain, server certificate first, and its unencrypted private key.
PixelHub checks that both parse, that the key belongs to the certificate, that
the certificate is within its validity dates, and warns if it does not name
this host or the public address. The key is stored owner-only and is never
shown, returned by the API or exported. Imported certificates are not renewed
for you: upload the renewed one before it expires.

## Trusting the local CA

1. Under Settings → Security, **Download CA certificate**
   (`pixelhub-local-ca.crt`) from the management UI.
2. Compare its **SHA-256 fingerprint** with the one shown in the UI, which
   your system shows in the certificate's details. Matching fingerprints prove
   the file was not swapped on the way.
3. Install it as a trusted root on each device, as below. The UI shows the same
   steps for the platform you are using.

**macOS.** Double-click the file: Keychain Access adds it to the login
keychain. Open it under Certificates, expand **Trust**, set *When using this
certificate* to **Always Trust**, close and enter your password. Or:
`sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain pixelhub-local-ca.crt`.
Safari, Chrome and Edge use the keychain.

**Windows.** Run `certmgr.msc`, right-click **Trusted Root Certification
Authorities → Certificates → All Tasks → Import…**, pick the file and keep
that store. Windows warns that it cannot validate the certificate; check the
fingerprint, then choose Yes. Or: `certutil -user -addstore Root pixelhub-local-ca.crt`.
Windows shows a SHA-1 thumbprint; the SHA-256 one is on the Details tab.
Chrome and Edge use this store.

**Linux.** Debian, Ubuntu and Raspberry Pi OS:
`sudo cp pixelhub-local-ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates`.
Fedora and RHEL: copy it to `/etc/pki/ca-trust/source/anchors/` and run
`sudo update-ca-trust`. Arch (p11-kit): `sudo trust anchor --store pixelhub-local-ca.crt`.
Chrome and Chromium on Linux also read their own NSS database:
`certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n "PixelHub local CA" -i pixelhub-local-ca.crt`
(package `libnss3-tools`).

**Firefox** (every desktop platform) keeps its own store: Settings → Privacy &
Security → Certificates → **View Certificates… → Authorities → Import…**, pick
the file and tick *Trust this CA to identify websites*. On Windows and macOS
you can instead set `security.enterprise_roots.enabled` to `true` in
`about:config` so Firefox uses the system store.

**iPhone and iPad.** Open PixelHub in **Safari** (other browsers cannot install
profiles) and tap **Download CA certificate**, then Allow. In Settings
tap **Profile Downloaded** (or General → VPN & Device Management) → Install.
Then switch on full trust: Settings → General → About → **Certificate Trust
Settings** → *PixelHub local CA*. Without this last step Safari does not trust
it.

**Android.** Download the file, then in Settings search for "CA certificate"
(usually Security & privacy → More security settings → Encryption &
credentials → Install a certificate → **CA certificate**) and choose *Install
anyway*. Chrome trusts user-installed CAs; since Android 7 most other apps do
not, and Firefox for Android needs *Use third party CA certificates* in its
secret settings (tap the Firefox logo in About Firefox five times). Menu names
vary by maker.

**ChromeOS.** Open `chrome://certificate-manager` (older versions: Settings →
Privacy and security → Security → Manage certificates), import the file under
Authorities (or Local certificates → Custom) and tick *Trust this certificate
for identifying websites*.

## Port, restarts and Docker

Turning HTTPS on, changing its port or switching certificates applies at once:
the HTTPS listener restarts in place, HTTP is untouched. A port below 1024
(such as 443) can only be opened while PixelHub starts as root (the Raspberry
Pi service does, then drops privileges): change such a port and the UI shows
*Restart required*. In Docker, publish the port too; `compose.yaml` already
maps `8443:8443`.

Logging in over HTTPS gives a session cookie marked `Secure`, separate from an
HTTP session. PixelHub sends **no HSTS header**: HTTP stays available by design,
for displays and for devices that do not trust the certificate, and HSTS would
make browsers refuse it.

## Installing

HTTPS uses the [`cryptography`](https://cryptography.io) package, which has
wheels for x86-64, arm64 and 32-bit ARM (armv7) Linux, macOS and Windows
(about 4 MB installed). It is the optional `tls` extra
(`pip install 'pixelhub[tls]'`) and is included in the Docker image. On a
Raspberry Pi installed with `scripts/install.sh`, add it with
`sudo /opt/pixelhub/venv/bin/pip install 'cryptography>=44'` and restart the
service. Without it the Security panel says how to install it and HTTP works
as always; it is imported only when HTTPS is used. (Shelling out to `openssl` was
considered and rejected: its command-line options differ between versions and
platforms, Windows lacks it, and validating uploaded keys needs a library
anyway.)
