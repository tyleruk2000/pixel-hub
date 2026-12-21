"""Offline manifest gates. Every key and all firmware-like inputs are generated here."""

from __future__ import annotations

import json
import runpy
import struct
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

tool = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "firmware_manifest.py"))
release = tool["Release"]
sign = tool["sign"]
verify = tool["verify"]
BOARD = "esp32s3-ssd1306"
VERSION = "1.2.3"
SHA = "b" * 40
AUTH = {"board": BOARD, "version": VERSION, "sequence": 19, "revision": SHA}


def artifacts(root: Path, board: str = BOARD) -> Path:
    folder = root / board
    folder.mkdir()
    boot = bytearray(512)
    boot[0] = 0xE9
    struct.pack_into("<H", boot, 12, 9)
    app = bytearray(boot)
    struct.pack_into("<I", app, 32, 0xABCD5432)
    table = b"synthetic partition table"
    helper = b"synthetic otadata"
    merged = bytearray([255]) * 0x10000
    merged[: len(boot)] = boot
    merged[0x8000 : 0x8000 + len(table)] = table
    merged[0xE000 : 0xE000 + len(helper)] = helper
    merged.extend(app)
    for name, data in {
        "firmware.bin": app,
        "bootloader.bin": boot,
        "partitions.bin": table,
        "boot_app0.bin": helper,
        f"{board}.merged.bin": merged,
    }.items():
        (folder / name).write_bytes(bytes(data))
    return folder


def test_verified_release_pins_board_and_advances_counter(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    folder = artifacts(tmp_path)
    sign(folder, release(**AUTH), key)
    checked = verify(folder, BOARD, 18, key.public_key())
    assert checked.model_dump() == AUTH
    with pytest.raises(ValueError, match="board"):
        verify(folder, "t-display-s3-amoled", 18, key.public_key())
    for sequence in (19, 20, -1):
        with pytest.raises(ValueError, match="sequence"):
            verify(folder, BOARD, sequence, key.public_key())
    with pytest.raises(ValueError, match="signature"):
        verify(folder, BOARD, 18, Ed25519PrivateKey.generate().public_key())
    with pytest.raises(FileExistsError):
        sign(folder, release(**AUTH), key)


@pytest.mark.parametrize(
    "name",
    [
        "firmware.bin",
        "bootloader.bin",
        "partitions.bin",
        "boot_app0.bin",
        f"{BOARD}.merged.bin",
        "firmware-release.json",
        "firmware-release.sig",
    ],
)
def test_substituted_bytes_cannot_pass(tmp_path: Path, name: str) -> None:
    key = Ed25519PrivateKey.generate()
    folder = artifacts(tmp_path)
    sign(folder, release(**AUTH), key)
    file = folder / name
    data = bytearray(file.read_bytes())
    data[len(data) // 2] ^= 1
    file.write_bytes(data)
    with pytest.raises(ValueError, match=r"signature|manifest|matching"):
        verify(folder, BOARD, 18, key.public_key())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("board", "../bad"),
        ("board", "a/b"),
        ("revision", "latest"),
        ("version", ""),
        ("version", "bad\nversion"),
        ("sequence", True),
        ("sequence", "19"),
        ("sequence", 0),
    ],
)
def test_metadata_validation(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        release(**{**AUTH, field: value})


def test_signed_metadata_cannot_change_roles_or_read_outside_release(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    folder = artifacts(tmp_path)
    sign(folder, release(**AUTH), key)
    file = folder / "firmware-release.json"
    data = json.loads(file.read_bytes())
    data["artifacts"]["application"]["name"] = "../another.bin"
    changed = json.dumps(data).encode()
    file.write_bytes(changed)
    (folder / "firmware-release.sig").write_bytes(key.sign(changed))
    with pytest.raises(ValueError, match="manifest"):
        verify(folder, BOARD, 18, key.public_key())


@pytest.mark.parametrize("problem", ["mixed", "extra", "wrong-chip", "wrong-role", "empty"])
def test_misassembled_artifacts_are_never_signed(tmp_path: Path, problem: str) -> None:
    folder = artifacts(tmp_path)
    app = folder / "firmware.bin"
    if problem == "mixed":
        app.write_bytes(app.read_bytes() + b"changed")
    elif problem == "extra":
        (folder / "other.bin").write_bytes(b"extra")
    elif problem == "wrong-chip":
        (folder / "bootloader.bin").write_bytes(b"bad header")
    elif problem == "wrong-role":
        app.write_bytes((folder / f"{BOARD}.merged.bin").read_bytes())
    else:
        (folder / "partitions.bin").write_bytes(b"")
    with pytest.raises(ValueError, match=r"expected|matching|invalid size"):
        sign(folder, release(**AUTH), Ed25519PrivateKey.generate())
    assert not (folder / "firmware-release.sig").exists()


def test_symlink_rejected_even_when_target_matches(tmp_path: Path) -> None:
    folder = artifacts(tmp_path)
    file = folder / "firmware.bin"
    other = tmp_path / "copy.bin"
    other.write_bytes(file.read_bytes())
    file.unlink()
    try:
        file.symlink_to(other)
    except OSError:
        pytest.skip("symlink creation permission unavailable")
    with pytest.raises(ValueError, match="regular"):
        sign(folder, release(**AUTH), Ed25519PrivateKey.generate())


def test_cli_accepts_only_external_keys_and_prompts_for_encrypted_pem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key = Ed25519PrivateKey.generate()
    private = tmp_path / "test.pem"
    public = tmp_path / "pinned.pem"
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"test-only"),
        )
    )
    public.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    folder = artifacts(tmp_path, "t-display-s3-amoled")
    main = tool["main"]
    args = [
        "sign",
        str(folder),
        "--board",
        folder.name,
        "--version",
        VERSION,
        "--sequence",
        "19",
        "--revision",
        SHA,
        "--private-key",
        str(private),
    ]
    monkeypatch.setattr("getpass.getpass", lambda _prompt: "wrong")
    assert main(args) == 1
    monkeypatch.setattr("getpass.getpass", lambda _prompt: "test-only")
    assert main(args) == 0
    verify_args = [
        "verify",
        str(folder),
        "--board",
        folder.name,
        "--installed-sequence",
        "18",
        "--public-key",
    ]
    assert main([*verify_args, str(public)]) == 0
    bundled = folder / "untrusted.pem"
    bundled.write_bytes(public.read_bytes())
    assert main([*verify_args, str(bundled)]) == 1
    out, err = capsys.readouterr()
    assert "test-only" not in out + err
    assert "t-display-s3-amoled" in out


def test_plaintext_private_key_is_refused_before_prompt() -> None:
    with pytest.raises(ValueError, match="encrypted"):
        tool["_private_key"](b"-----BEGIN PRIVATE KEY-----")


def test_manifest_and_signature_sizes_are_bounded(tmp_path: Path) -> None:
    folder = artifacts(tmp_path)
    key = Ed25519PrivateKey.generate()
    sign(folder, release(**AUTH), key)
    (folder / "firmware-release.json").write_bytes(b"x" * (16 * 1024 + 1))
    with pytest.raises(ValueError, match="invalid size"):
        verify(folder, BOARD, 18, key.public_key())
