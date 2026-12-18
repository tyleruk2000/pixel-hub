"""Privilege handling with a fake identity: ordering, verification and the CLI start sequence."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from pixelhub import cli, privileges
from pixelhub.privileges import PrivilegeError, ServiceUser, acting_as, drop_to, lookup_user
from pixelhub.settings import PanelSettings

if TYPE_CHECKING:
    from pixelhub.core.hub import Hub

USER = ServiceUser("pixelhub", 990, 990, (990, 997))  # 997: e.g. gpio


class FakeIdentity:
    """A process identity that obeys the kernel's rules closely enough for these tests."""

    def __init__(self, *, regain_root: bool = False, keep_groups: bool = False) -> None:
        self.uid = (0, 0, 0)
        self.gid = (0, 0, 0)
        self.groups = [0]
        self.calls: list[str] = []
        self._regain_root = regain_root
        self._keep_groups = keep_groups

    def _need_root(self) -> None:
        if self.uid[1] != 0:
            raise PermissionError(1, "Operation not permitted")

    def geteuid(self) -> int:
        return self.uid[1]

    def getresuid(self) -> tuple[int, int, int]:
        return self.uid

    def getresgid(self) -> tuple[int, int, int]:
        return self.gid

    def getgroups(self) -> list[int]:
        return list(self.groups)

    def setgroups(self, groups: list[int], /) -> None:
        self.calls.append(f"setgroups{groups}")
        self._need_root()
        if not self._keep_groups:
            self.groups = list(groups)

    def setegid(self, gid: int, /) -> None:
        self.calls.append(f"setegid({gid})")
        self._need_root()
        self.gid = (self.gid[0], gid, self.gid[2])

    def seteuid(self, uid: int, /) -> None:
        self.calls.append(f"seteuid({uid})")
        if uid != 0 or 0 not in (self.uid[0], self.uid[2]):
            self._need_root()
        self.uid = (self.uid[0], uid, self.uid[2])

    def setresgid(self, rgid: int, egid: int, sgid: int, /) -> None:
        self.calls.append(f"setresgid({rgid})")
        self._need_root()
        self.gid = (rgid, egid, sgid)

    def setresuid(self, ruid: int, euid: int, suid: int, /) -> None:
        self.calls.append(f"setresuid({ruid})")
        if not self._regain_root:
            self._need_root()
        self.uid = (ruid, euid, suid)


def test_drop_sets_groups_then_gid_then_uid_and_verifies() -> None:
    ops = FakeIdentity()
    drop_to(USER, ops)
    assert ops.calls == [
        "setgroups[990, 997]",
        "setresgid(990)",
        "setresuid(990)",
        "setresuid(0)",  # the verification attempt, which must fail
    ]
    assert ops.uid == (990, 990, 990)
    assert ops.gid == (990, 990, 990)
    assert ops.groups == [990, 997]


def test_drop_refuses_if_root_could_be_regained() -> None:
    with pytest.raises(PrivilegeError, match="regained root"):
        drop_to(USER, FakeIdentity(regain_root=True))


def test_drop_refuses_if_root_group_remains() -> None:
    with pytest.raises(PrivilegeError, match="root group"):
        drop_to(USER, FakeIdentity(keep_groups=True))


def test_drop_needs_root() -> None:
    ops = FakeIdentity()
    ops.uid = (1000, 1000, 1000)
    with pytest.raises(PrivilegeError, match="needs root"):
        drop_to(USER, ops)


def test_failed_switch_is_an_error() -> None:
    class Failing(FakeIdentity):
        def setresgid(self, rgid: int, egid: int, sgid: int, /) -> None:
            raise OSError(22, "Invalid argument")

    with pytest.raises(PrivilegeError, match="could not switch"):
        drop_to(USER, Failing())


def test_acting_as_switches_effective_ids_only_and_restores() -> None:
    ops = FakeIdentity()
    with acting_as(USER, ops):
        assert ops.uid == (0, 990, 0)
        assert ops.gid == (0, 990, 0)
        assert ops.groups == [990, 997]
    assert ops.calls == [
        "setgroups[990, 997]",
        "setegid(990)",
        "seteuid(990)",
        "seteuid(0)",
        "setegid(0)",
        "setgroups[0]",
    ]
    assert (ops.uid, ops.gid, ops.groups) == ((0, 0, 0), (0, 0, 0), [0])


def test_acting_as_restores_after_an_error() -> None:
    ops = FakeIdentity()
    with pytest.raises(RuntimeError), acting_as(USER, ops):
        raise RuntimeError("store failed")
    assert ops.uid == (0, 0, 0)


def test_lookup_user(monkeypatch: pytest.MonkeyPatch) -> None:
    pwd = pytest.importorskip("pwd")
    entries = {
        "root": pwd.struct_passwd(("root", "x", 0, 0, "", "/root", "/bin/sh")),
        "pixelhub": pwd.struct_passwd(("pixelhub", "x", 990, 990, "", "/srv", "/bin/sh")),
    }
    monkeypatch.setattr(pwd, "getpwnam", entries.__getitem__)
    monkeypatch.setattr(os, "getgrouplist", lambda _name, gid: [997, gid, 997])
    with pytest.raises(PrivilegeError, match="no such user"):
        lookup_user("no-such-user-pixelhub")
    with pytest.raises(PrivilegeError, match="not root"):
        lookup_user("root")
    assert lookup_user("pixelhub") == USER


# -- the CLI start sequence --------------------------------------------------------------


class Recorder:
    def __init__(self, *, enabled: bool = True) -> None:
        self.steps: list[str] = []
        self.panel = self
        self.settings = PanelSettings(enabled=enabled)

    def initialise(self) -> None:
        self.steps.append("initialise")

    def refuse(self, message: str) -> None:
        self.steps.append(f"refuse: {message[:30]}")


def test_panel_starts_before_the_drop(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = Recorder()
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(cli, "drop_to", lambda user: hub.steps.append(f"drop_to {user.name}"))
    cli._start_panel(hub, USER, allow_root=False)  # type: ignore[arg-type]
    assert hub.steps == ["initialise", "drop_to pixelhub"]


def test_root_without_user_does_not_start_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = Recorder()
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    cli._start_panel(hub, None, allow_root=False)  # type: ignore[arg-type]
    assert hub.steps == ["refuse: PixelHub was started as root w"]
    hub.steps.clear()
    cli._start_panel(hub, None, allow_root=True)  # type: ignore[arg-type]
    assert hub.steps == ["initialise"]
    quiet = Recorder(enabled=False)  # nothing to refuse when the output is off
    cli._start_panel(quiet, None, allow_root=False)  # type: ignore[arg-type]
    assert quiet.steps == ["initialise"]


def test_unprivileged_start_needs_no_drop(monkeypatch: pytest.MonkeyPatch) -> None:
    hub: Hub = Recorder()  # type: ignore[assignment]
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    cli._start_panel(hub, None, allow_root=False)
    assert hub.steps == ["initialise"]  # type: ignore[attr-defined]


def test_user_flag_needs_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "lookup_user", lambda _name: USER)
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    with pytest.raises(PrivilegeError, match="started as root"):
        cli._service_user(argparse.Namespace(user="nobody"))
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    assert cli._service_user(argparse.Namespace(user="pixelhub")) == USER
    assert cli._service_user(argparse.Namespace(user=None)) is None


def test_system_ops_are_the_os_functions() -> None:
    if sys.platform == "linux":
        assert privileges.SYSTEM.getresuid() == os.getresuid()
    else:
        with pytest.raises(PrivilegeError, match="only on Linux"):
            privileges.SYSTEM.getresuid()


def test_unsupported_platform_refuses_before_changing_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    ops = FakeIdentity()
    monkeypatch.setattr(privileges, "SYSTEM", ops)
    with pytest.raises(PrivilegeError, match="only on Linux"):
        drop_to(USER, ops)
    with pytest.raises(PrivilegeError, match="only on Linux"), acting_as(USER, ops):
        pytest.fail("must not enter the temporary identity context")
    assert ops.calls == []


@pytest.mark.skipif(
    sys.platform != "linux" or os.geteuid() != 0,
    reason="needs Linux and root to change identity for real",
)
def test_real_drop_in_a_child_process() -> None:
    """Not a fake: as root (e.g. in a container), really drop to ``nobody`` in a subprocess."""
    with tempfile.TemporaryDirectory(dir="/tmp") as name:
        _drop_in_child(Path(name))


def _drop_in_child(tmp_path: Path) -> None:
    script = (
        "import os, sys, pathlib\n"
        "from pixelhub.privileges import acting_as, drop_to, lookup_user\n"
        "user = lookup_user('nobody')\n"
        "target = pathlib.Path(sys.argv[1])\n"
        "with acting_as(user):\n"
        "    (target / 'made-while-acting').write_text('x')\n"
        "drop_to(user)\n"
        "print(os.getresuid(), os.getresgid(), sorted(os.getgroups()))\n"
        "try:\n"
        "    os.setuid(0)\n"
        "except PermissionError:\n"
        "    print('cannot regain root')\n"
    )
    tmp_path.chmod(0o777)
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, check=True
    )
    nobody = lookup_user("nobody")
    ids = result.stdout.splitlines()[0]
    assert ids.startswith(f"({nobody.uid}, {nobody.uid}, {nobody.uid}) ({nobody.gid},")
    assert "cannot regain root" in result.stdout
    assert (tmp_path / "made-while-acting").stat().st_uid == nobody.uid
