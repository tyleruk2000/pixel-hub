# Building a PixelHub release

The release is a Python wheel containing the compiled web UI, bundled fonts,
maps, app data and command-line entry point. A hub installed from this wheel
needs Python and the runtime dependencies. Serving the UI needs no Node.js
installation or external web server.

## Build and verify

Use a Git checkout with the [development prerequisites](development.md#requirements).
Commit the intended source first. The packaging script reads **the current
Git commit** using `git archive HEAD`. Uncommitted edits and previous builds
in the checkout stay out of the wheel. Verify the release version agrees in
`pyproject.toml` and `src/pixelhub/__init__.py`, then run the normal test
gates and the following commands.

```sh
git rev-parse HEAD
make plugin-check
make release
```

The first build requires registry access unless the dependencies are cached.
It runs the locked npm install, frontend type check and Vite build in a
temporary directory. It uses [uv’s isolated wheel builder](https://docs.astral.sh/uv/guides/package/)
with Hatchling, checks every packaged input and the production asset links,
then tests the wheel in a fresh virtual environment outside the source tree.
The check installs the default runtime dependencies from `uv.lock` with
hashes, verifies dependency compatibility, imports the installed package in
isolated mode, loads a font and exercises the API, web assets, application
routing and a matrix PNG. It also runs the installed `pixelhub render`
command. No public server is started.

Only a successful check writes a wheel and its SHA-256 file under the ignored
`dist/` directory. Record the source commit alongside the checksum. A digest
can detect corruption when received through a trusted channel. The build
does not sign, tag, upload or publish anything.

## Repeat without downloads

Use the same commit, machine, Python, Node, npm and uv versions as the first
build. The second build uses the local npm and uv caches, including cached
build tools and runtime dependencies. Preserve the original digest before
running it again.

```sh
first=$(mktemp)
cp -f dist/pixelhub-0.1.0-py3-none-any.whl.sha256 "$first"
make release-offline
(cd dist && shasum -a 256 -c "$first")
```

Substitute the actual version. On Linux, `sha256sum --check "$first"` works
inside `dist/`. The [release check workflow](../.github/workflows/release-check.yml)
performs both builds and compares their bytes by digest. It has read-only
repository access. A cold cache can fail the offline build. Prime it with
`make release` on the same platform. Reproducibility here is checked within
one toolchain. Different operating systems, compilers or tool releases can
produce different bundles.

## Install the wheel

On Debian or Ubuntu, install `libfribidi0` for high-resolution text.
To try the wheel without touching an existing installation, use a fresh
directory and verify the checksum from the trusted build first.

```sh
(cd dist && sha256sum --check pixelhub-0.1.0-py3-none-any.whl.sha256)
uv venv --python 3.13 .release-venv
uv pip install --python .release-venv/bin/python dist/pixelhub-0.1.0-py3-none-any.whl
.release-venv/bin/pixelhub --data-dir .dev-data/release run --host 127.0.0.1
```

Visit [the local hub](http://127.0.0.1:8080/) and check the device list and
preview. Anyone who can reach the hub can manage it. Keep the loopback bind
for a local trial. Use a trusted network with restricted access for remote
devices.

The wheel does not embed third-party Python distributions. On an air-gapped
target, also transfer a wheelhouse for that CPU, OS and Python version.
For the base installation, prepare it on a machine matching the target with
pip and uv installed, using the same release checkout.

```sh
uv export --locked --no-dev --no-emit-project -o dist/requirements.txt
python3 -m pip download --only-binary=:all: --require-hashes -r dist/requirements.txt -d dist/wheelhouse
```

On the target, in a fresh virtual environment with pip, install the verified
dependencies and the application from the copied directory. Include optional
extras and system libraries separately if needed.

```sh
python -m pip install --no-index --find-links dist/wheelhouse --require-hashes -r dist/requirements.txt
python -m pip install --no-index --no-deps dist/pixelhub-0.1.0-py3-none-any.whl
python -m pip check
```

## Raspberry Pi image notes

Use a clean Raspberry Pi OS Lite card and the
[Raspberry Pi install guide](raspberry-pi.md) for the selected board.
Copy the checked wheel, its checksum and the matching release’s
`scripts/install.sh` and `deploy/` directory to the Pi, preserving their
relative paths. Verify the checksum there. For a browser-only kiosk, start
with a loopback-only service.

```sh
sudo scripts/install.sh --browser-only --host 127.0.0.1 --source "$PWD/dist/pixelhub-0.1.0-py3-none-any.whl"
systemctl is-active pixelhub.service
curl -fsS http://127.0.0.1:8080/api/health
```

The installer normally downloads system and Python dependencies. For a
HUB75 panel follow the wiring and power checks in the Pi guide, then use
`--with-matrix`. The optional GPL panel driver is built separately. Review
driver redistribution obligations before distributing an image containing
it. A device image must provision unique host and SSH identities on first
boot. Keep owner data, Wi-Fi and SSH credentials, private keys, certificates,
push tokens, backups and the populated `/var/lib/pixelhub` out of any
redistributable image. Start from a clean base for every image build.

Before describing an image as hardware tested, record the exact board, OS,
architecture, wheel digest and panel or screen. Check first boot, a restart,
time synchronization, a native page, network loss and recovery, then an
upgrade with settings preserved. Retain the previous wheel and a private
backup before upgrading. The packaging checks above produce no SD-card image
and exercise no physical display.

## Local USB installer

Run `make release-flasher` to build an alternative server wheel under
`dist/installer/`. This connected build downloads PlatformIO, board libraries
and checksum-verified ESP Web Tools. It compiles the firmware from the same
commit as the server, checks the catalogue, manifests and image checksums,
and includes licences and a link to the corresponding source. Use a published
source commit before redistributing images and follow
[firmware licensing](../firmware/LICENSING.md). Keep this variant separate
from the standard wheel since both have the same project name and version.
The reproducibility check applies to the standard wheel.

Install this wheel in place of the standard wheel. With no external installer
set, open **Devices → Flash a display** over HTTPS or localhost. The browser
can fetch everything locally under `/flasher/` without contacting a CDN.
A successful build does not verify USB, provisioning or panel operation.
