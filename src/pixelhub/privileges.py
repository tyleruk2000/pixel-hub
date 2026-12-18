"""Starting as root for the LED panel driver, then running as an unprivileged user.

Why PixelHub drops privileges itself instead of letting rpi-rgb-led-matrix do
it: the driver's own drop (``drop_privileges``) defaults to user ``daemon``,
calls ``setresgid``/``setresuid`` without clearing root's supplementary groups,
and only prints a message if either call fails, carrying on as root. Here the
target is the configured service user (``--user``, normally ``pixelhub``),
supplementary groups are replaced by that user's, failures stop the start-up,
and the result is verified by trying (and failing) to become root again.

Order of a privileged start (see ``pixelhub.cli``):

1. bind the listening socket (as root, so any port works);
2. open the data directory and database *acting as* the service user
   (effective ids only), so every file it creates belongs to that user;
3. start the LED panel driver as root;
4. drop to the service user permanently: groups, then gid, then uid.

Linux applies these calls to every thread of the process (glibc broadcasts
them), including the driver's refresh thread started in step 3.
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Never, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = 0


class PrivilegeError(RuntimeError):
    """Privileges could not be changed as required; the service must not start."""


@dataclass(frozen=True, slots=True)
class ServiceUser:
    name: str
    uid: int
    gid: int
    groups: tuple[int, ...]
    """Supplementary groups (e.g. ``gpio``), from the group database."""


class IdentityOps(Protocol):
    """The ``os`` calls used here; injectable so the ordering can be tested."""

    def geteuid(self) -> int: ...
    def getresuid(self) -> tuple[int, int, int]: ...
    def getresgid(self) -> tuple[int, int, int]: ...
    def getgroups(self) -> list[int]: ...
    def setgroups(self, groups: list[int], /) -> None: ...
    def setegid(self, gid: int, /) -> None: ...
    def seteuid(self, uid: int, /) -> None: ...
    def setresgid(self, rgid: int, egid: int, sgid: int, /) -> None: ...
    def setresuid(self, ruid: int, euid: int, suid: int, /) -> None: ...


def _unsupported_identity(*_ids: object) -> Never:
    raise PrivilegeError("changing the service identity is supported only on Linux")


class _OsOps:
    # Only the verified Linux drop can call these operations. Windows has no pwd
    # or POSIX identities, and macOS lacks saved-ID operations.
    if sys.platform == "linux":
        geteuid = staticmethod(os.geteuid)
        getgroups = staticmethod(os.getgroups)
        setgroups = staticmethod(os.setgroups)
        setegid = staticmethod(os.setegid)
        seteuid = staticmethod(os.seteuid)
        getresuid = staticmethod(os.getresuid)
        getresgid = staticmethod(os.getresgid)
        setresgid = staticmethod(os.setresgid)
        setresuid = staticmethod(os.setresuid)
    else:
        geteuid = staticmethod(_unsupported_identity)
        getgroups = staticmethod(_unsupported_identity)
        setgroups = staticmethod(_unsupported_identity)
        setegid = staticmethod(_unsupported_identity)
        seteuid = staticmethod(_unsupported_identity)
        getresuid = staticmethod(_unsupported_identity)
        getresgid = staticmethod(_unsupported_identity)
        setresgid = staticmethod(_unsupported_identity)
        setresuid = staticmethod(_unsupported_identity)


SYSTEM: IdentityOps = _OsOps()


def effective_uid() -> int | None:
    """A POSIX effective user ID where supported. None grants no privileges."""
    return os.geteuid() if hasattr(os, "geteuid") else None


def lookup_user(name: str) -> ServiceUser:
    if effective_uid() is None:
        _unsupported_identity()
    import pwd  # noqa: PLC0415 - absent on Windows

    try:
        entry = pwd.getpwnam(name)
    except KeyError:
        raise PrivilegeError(
            f"no such user {name!r}; create it (scripts/install.sh does) or pass another --user"
        ) from None
    if entry.pw_uid == ROOT:
        raise PrivilegeError("--user must name an unprivileged user, not root")
    groups = tuple(sorted(set(os.getgrouplist(name, entry.pw_gid))))
    return ServiceUser(name, entry.pw_uid, entry.pw_gid, groups)


def running_as() -> str:
    """The effective user's name (or uid if it has no name)."""
    uid = effective_uid()
    if uid is None:
        import psutil  # noqa: PLC0415 - keep the ordinary CLI lightweight

        try:
            return psutil.Process().username()
        except (psutil.Error, OSError):
            return "--"
    import pwd  # noqa: PLC0415 - absent on Windows

    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


@contextmanager
def acting_as(user: ServiceUser, ops: IdentityOps = SYSTEM) -> Iterator[None]:
    """Temporarily take ``user``'s effective ids (root keeps its real and saved ids).

    Files created inside belong to ``user``, and access checks are ``user``'s.
    """
    if ops is SYSTEM and sys.platform != "linux":
        _unsupported_identity()
    saved_groups = ops.getgroups()
    ops.setgroups(list(user.groups))
    ops.setegid(user.gid)
    ops.seteuid(user.uid)
    try:
        yield
    finally:
        ops.seteuid(ROOT)
        ops.setegid(ROOT)
        ops.setgroups(saved_groups)


def drop_to(user: ServiceUser, ops: IdentityOps = SYSTEM) -> None:
    """Become ``user`` for good. Groups first, then gid, then uid (after which none can change)."""
    if ops is SYSTEM and sys.platform != "linux":
        _unsupported_identity()
    if ops.geteuid() != ROOT:
        raise PrivilegeError("dropping privileges needs root")
    try:
        ops.setgroups(list(user.groups))
        ops.setresgid(user.gid, user.gid, user.gid)
        ops.setresuid(user.uid, user.uid, user.uid)
    except OSError as exc:
        raise PrivilegeError(f"could not switch to user {user.name!r}: {exc}") from exc
    _verify(user, ops)


def _verify(user: ServiceUser, ops: IdentityOps) -> None:
    if ops.getresuid() != (user.uid,) * 3 or ops.getresgid() != (user.gid,) * 3:
        raise PrivilegeError(f"still not fully {user.name!r} after dropping privileges")
    if ROOT in ops.getgroups() and ROOT not in user.groups:
        raise PrivilegeError("the root group is still a supplementary group")
    try:
        ops.setresuid(ROOT, ROOT, ROOT)
    except PermissionError:
        return
    raise PrivilegeError("regained root after dropping privileges; refusing to continue")
