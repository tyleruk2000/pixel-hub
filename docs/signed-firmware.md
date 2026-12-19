# Signed firmware releases

**Current scope** — The offline release tool signs and checks a set of ESP32-S3
firmware files before distribution. PixelHub devices and the browser flasher
do not yet enforce these signatures. No update server, automatic installation,
bootloader change or device provisioning is enabled.

## Release owner procedure

1. Use a trusted checkout of the release commit. Install the locked development
   dependencies with `uv sync --locked` before taking the signing workstation
   offline. Run `uv run --offline --locked pytest -q tests/test_firmware_manifest.py tests/test_partition_check.py`.
   Verify the source revision, firmware version in `firmware/platformio.ini`,
   exact board environment and hardware revision against the approved build.
2. Use a dedicated **Ed25519** release key under the owner's control. The CLI
   expects an encrypted PKCS#8 PEM and asks for its passphrase privately.
   Store it outside the checkout, staging directory, build service and web
   server. Keep a protected recovery copy. Distribute the corresponding public
   PEM independently through a trusted channel. Check its fingerprint against
   the owner's record before pinning it. No signing key is supplied.
3. Extract one board's CI artifact into a fresh private staging directory.
   Keep its licences and source references. For each binary compare the CI
   build identity with the approved commit. Run the [partition check](#check-the-built-partitions)
   on that directory before signing. The signer records the version
   and revision supplied by the operator and cannot independently establish
   build provenance or wiring compatibility.
4. Choose the next unused, increasing release sequence for that board from
   a trusted release log. The first sequence is 1. Sign the complete set,
   then verify with the separately pinned public key in a clean environment.

For example, if the previous approved sequence for `crowpanel-579-epaper` is
18 and the approved source at HEAD builds version 0.1.0, use the following
commands after replacing the example paths. The release directory and both
keys must already exist.

```sh
python3 firmware/scripts/partition_check.py /stage/crowpanel-579-epaper

uv run --offline --locked python scripts/firmware_manifest.py sign /stage/crowpanel-579-epaper \
  --board crowpanel-579-epaper --version 0.1.0 --revision "$(git rev-parse HEAD)" \
  --sequence 19 --private-key /offline/pixelhub-release.pem

uv run --offline --locked python scripts/firmware_manifest.py verify /stage/crowpanel-579-epaper \
  --board crowpanel-579-epaper --installed-sequence 18 --public-key /trusted/pixelhub-release.pub.pem
```

5. Check the printed board, revision, sequence and version against the log.
   Publish the binaries and both generated files together only after success.
   Include the required [licences and corresponding source](../firmware/LICENSING.md).
   Verify the downloaded set again. Keep the previous known-good recovery
   bundle offline. Never sign into a published directory. A failed or partial
   staging attempt should be discarded and rebuilt in a fresh directory.
6. For consumers, supply the board ID from the actual device and the highest
   accepted sequence from trusted storage. Use zero only for initial enrollment
   with a trusted release baseline. Reject equal or older sequences. Persist
   the accepted sequence separately after a successful installation and health
   check. The verifier does not persist state or prevent a caller from choosing
   a stale baseline. Reissue a corrective release with a higher sequence.
   If the signing key is lost or suspected compromised, stop distribution,
   revoke trust through the independent provisioning channel and provision a
   replacement key before accepting more artifacts.

## What the signature covers

`firmware-release.sig` is a detached binary Ed25519 signature over the exact
bytes of `firmware-release.json`. The v1 format uses ASCII JSON, recursively
sorted keys, compact separators and one trailing LF. The signed format marker
is `pixelhub.esp32s3.release.v1`. The manifest binds the release metadata to
a fixed role, filename, byte length and SHA-256 digest for each binary.

| Role | File | Use |
| --- | --- | --- |
| `application` | `firmware.bin` | Only possible future application OTA input |
| `partition_table` | `partitions.bin` | USB provisioning layout |
| `boot_helper` | `boot_app0.bin` | USB provisioning data |
| `bootloader` | `bootloader.bin` | Separate build output |
| `usb_image` | `<board>.merged.bin` | Full USB image for offset zero |

The verifier checks the signature before parsing, reconstructs the expected
manifest from local files and compares its bytes exactly. Untrusted filenames
from JSON never select paths. It rejects extra `.bin` files, missing or empty
inputs, symbolic links, files above 16 MiB and metadata above 16 KiB.
It checks ESP32-S3 image headers, the application descriptor and the current
merge layout at offsets 0x8000, 0xe000 and 0x10000. The bootloader is hashed
separately because esptool can patch its flash mode and digest when merging.
Other files, including debug symbols, checksums and licences, are outside
this signature. Use a private, immutable staging area until verification ends.

## Check the built partitions

The USB flasher site builder runs this check for each image it assembles,
including during `make release-flasher`. For a separate offline check, pass
one or more build or staging directories named after their PlatformIO
environments. For example, after building both CrowPanels, run

```sh
python3 firmware/scripts/partition_check.py \
  firmware/.pio/build/crowpanel-50-hmi firmware/.pio/build/crowpanel-579-epaper
```

The checker reads the compiled `partitions.bin` and `firmware.bin` and compares
them with the bytes at 0x8000 and 0x10000 in `<env>.merged.bin`. It requires
the current Arduino-ESP32 table format, including its MD5 corruption check
and erased padding. It rejects overlapping or misaligned partitions and
partitions outside the build's flash limit. All current layouts reserve
0x2000 bytes at 0xe000 for OTA data. App offsets must be 64 KiB aligned.
The actual application must fit every expected slot, including the smaller
one if they differ. A failure stops assembly. The standalone command exits
with an error and leaves the files untouched.

The **Secure Boot v2 estimate** rounds the current application up to the
default 64 KiB flash page and adds one 4 KiB signature sector. A shortfall
here is advisory for today's USB builds. Recheck the actual signed image and
bootloader layout before enabling Secure Boot. The checker neither signs
files nor inspects a device. The manifest commands do not run it implicitly.

## Conditions for a future OTA rollout

These are implementation and owner validation gates. All boards remain
**USB-only** today.

| PlatformIO environments | Current layout | Implication |
| --- | --- | --- |
| `crowpanel-50-hmi` | `huge_app.csv`, only `ota_0` (0x300000 bytes) | Requires a separately tested migration over USB before any OTA work |
| `crowpanel-579-epaper`, `matrixportal-s3-hub75` | `default_8MB.csv`, `ota_0` and `ota_1` (0x330000 bytes each) | Verify actual flash capacity, slot fit and recovery on each revision |
| `esp32s3-hub75`, `esp32s3-hub75-octal`, `t-display-s3-amoled`, `esp32s3-ssd1306` | `default_16MB.csv`, `ota_0` and `ota_1` (0x640000 bytes each) | Verify module size, flash mode and display wiring separately |

- Inspect the actual device partition table and bootloader. Require two
  appropriately sized application slots and a 0x2000-byte OTA data partition.
  Include image-signature padding in the slot budget. Never stream the
  merged USB image, bootloader, partition table or boot helper into an app slot.
- Establish authenticated HTTPS with certificate and host verification,
  time validation and an independently provisioned trust anchor. Verify the
  release, board, partition layout, newer sequence and application digest
  before switching boot targets. The desktop CLI checks the full bundle.
  A future device verifier needs its own authenticated app-only path.
- Use Espressif-supported image verification. ESP32-S3 Secure Boot v2
  uses RSA-PSS and requires separate signing and provisioning decisions.
  The Ed25519 release signature does not configure the chip's boot trust.
  Do not burn eFuses or change USB recovery settings during preparation.
  Obtain owner approval for any irreversible security state change.
- Enable and prove bootloader rollback. Test power loss during download
  and first boot, network failure, wrong board, bad signatures, altered
  payloads, duplicates and older releases on a recoverable test board.
  Check the panel, controls, memory, reconnect and first rendered frame.
  Only then confirm with `esp_ota_mark_app_valid_cancel_rollback()`.
  On failure use `esp_ota_mark_app_invalid_rollback_and_reboot()` and
  verify the previous slot works. The hardware security version has a
  finite eFuse budget and is independent of the release sequence. Ensure
  the fallback image remains eligible before advancing it.

## Verification boundary

On 19 December 2026 all seven local PlatformIO builds passed the partition
check. The smallest free space in any app slot was 1,945,664 bytes on
the single-slot HMI. The binary format was checked against the installed
Arduino-ESP32 `tools/gen_esp32part.py` and Espressif's
[partition tables](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/partition-tables.html).

Release references checked on 18 December 2026 include
the [esptool image format](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/advanced-topics/firmware-image-format.html),
[ESP-IDF app descriptors](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/app_image_format.html),
[OTA and rollback](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/ota.html),
[HTTPS OTA](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/esp_https_ota.html),
[Secure Boot v2](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/security/secure-boot-v2.html)
and the [cryptography Ed25519 API](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/).
The signing tool is offline and calls no external service. Automated tests use
disposable keys and synthetic binary layouts in temporary directories. No
production key, signed production build, device boot or OTA was tested.
