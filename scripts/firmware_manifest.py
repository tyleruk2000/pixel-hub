"""Authenticate a staged PixelHub ESP32-S3 release offline. Never contact or flash a device."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import sys
import warnings
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field

MANIFEST = "firmware-release.json"
SIGNATURE = "firmware-release.sig"
MAX_METADATA = 16 * 1024
MAX_IMAGE = 16 * 1024 * 1024
MAX_SEQUENCE = 2**31 - 1
APP_OFFSET = 0x10000


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    board: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+-]+)?$", max_length=64)
    revision: str = Field(pattern=r"^[a-f0-9]{40}$")
    sequence: int = Field(ge=1, le=MAX_SEQUENCE)


def _read(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} must be a regular file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError(f"invalid size for {path.name}")
    return data


def _check_header(data: bytes) -> None:
    # esptool image magic and little-endian Chip ID in the extended header.
    if data[:1] != b"\xe9" or data[12:14] != b"\x09\x00":
        raise ValueError("expected an ESP32-S3 image header")


def _document(directory: Path, release: Release) -> bytes:
    """Reconstruct trusted roles from the board, never a filename supplied in a manifest."""
    names = {
        "application": "firmware.bin",
        "partition_table": "partitions.bin",
        "boot_helper": "boot_app0.bin",
        "bootloader": "bootloader.bin",
        "usb_image": f"{release.board}.merged.bin",
    }
    if {path.name for path in directory.glob("*.bin")} != set(names.values()):
        raise ValueError("expected one matching board release with no extra binaries")
    files = {role: _read(directory / name, MAX_IMAGE) for role, name in names.items()}
    app, usb = files["application"], files["usb_image"]
    for data in (app, usb, files["bootloader"]):
        _check_header(data)
    # ESP-IDF application descriptor magic at the start of the first segment.
    if app[32:36] != b"\x32\x54\xcd\xab":
        raise ValueError("expected an application image for firmware.bin")
    # Current PlatformIO layout. esptool may patch the bootloader's flash mode and digest.
    for role, offset, end in (
        ("partition_table", 0x8000, 0xE000),
        ("boot_helper", 0xE000, APP_OFFSET),
        ("application", APP_OFFSET, len(usb)),
    ):
        data = files[role]
        if offset + len(data) > end or not usb.startswith(data, offset):
            raise ValueError(f"USB image does not contain the matching {role}")
    document = {
        "format": "pixelhub.esp32s3.release.v1",
        "release": release.model_dump(),
        "artifacts": {
            role: {
                "name": names[role],
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            for role, data in files.items()
        },
    }
    return (json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def sign(directory: Path, release: Release, key: Ed25519PrivateKey) -> None:
    """Write once to a private staging directory. Verify before publishing either file."""
    document = _document(directory, release)
    signature = key.sign(document)
    if (directory / SIGNATURE).exists():
        raise FileExistsError("release is already signed")
    with (directory / MANIFEST).open("xb") as stream:
        stream.write(document)
    with (directory / SIGNATURE).open("xb") as stream:
        stream.write(signature)


def verify(directory: Path, board: str, installed: int, key: Ed25519PublicKey) -> Release:
    document = _read(directory / MANIFEST, MAX_METADATA)
    signature = _read(directory / SIGNATURE, MAX_METADATA)
    try:
        key.verify(signature, document)
    except InvalidSignature as exc:
        raise ValueError("invalid firmware release signature") from exc
    parsed = json.loads(document)
    if not isinstance(parsed, dict):
        raise TypeError("invalid release manifest")
    release = Release.model_validate(parsed.get("release"))
    if board != release.board:
        raise ValueError("wrong board")
    if not 0 <= installed < release.sequence:
        raise ValueError("expected a newer sequence than the trusted installed release")
    if _document(directory, release) != document:
        raise ValueError("release manifest does not match the expected files and metadata")
    return release


def _external_key(directory: Path, path: Path) -> bytes:
    if path.resolve().is_relative_to(directory.resolve()):
        raise ValueError("use an independently provisioned key outside the release directory")
    return _read(path, MAX_METADATA)


def _private_key(data: bytes) -> Ed25519PrivateKey:
    if not data.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"):
        raise ValueError("expected an encrypted PKCS#8 PEM signing key")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            password = getpass.getpass("Offline signing key password: ").encode()
        except getpass.GetPassWarning:
            raise ValueError("a private password prompt requires a terminal") from None
    try:
        key = serialization.load_pem_private_key(data, password=password)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError("could not unlock the signing key") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError("expected an Ed25519 private key")
    return key


def _public_key(data: bytes) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(data)
    if not isinstance(key, Ed25519PublicKey):
        raise TypeError("expected an Ed25519 public key")
    return key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    signing = sub.add_parser("sign")
    checking = sub.add_parser("verify")
    for command in (signing, checking):
        command.add_argument("directory", type=Path)
        command.add_argument("--board", required=True, help="trusted PlatformIO environment name")
    signing.add_argument("--private-key", required=True, type=Path)
    signing.add_argument("--version", required=True)
    signing.add_argument("--revision", required=True, help="full committed source SHA")
    signing.add_argument("--sequence", type=int, required=True)
    checking.add_argument("--public-key", required=True, type=Path)
    checking.add_argument("--installed-sequence", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "sign":
            release = Release(
                board=args.board,
                version=args.version,
                revision=args.revision,
                sequence=args.sequence,
            )
            private = _private_key(_external_key(args.directory, args.private_key))
            sign(args.directory, release, private)
            verb = "Signed"
        else:
            public = _public_key(_external_key(args.directory, args.public_key))
            release = verify(args.directory, args.board, args.installed_sequence, public)
            verb = "Verified"
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm, EOFError) as exc:
        sys.stderr.write(f"Firmware release rejected: {exc}\n")
        return 1
    sys.stdout.write(
        f"{verb} {release.board} {release.version} sequence {release.sequence} "
        f"revision {release.revision}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
