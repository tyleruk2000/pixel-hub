"""Optional HTTPS next to HTTP (Settings -> Security): certificates and the listener.

Generated mode keeps a local CA and a server certificate under ``<data_dir>/tls``
(keys 0600). The server certificate names this host, ``<host>.local``, localhost,
the current LAN addresses and the public address's host; it is issued again when
those change or 30 days before it expires, checked at start and every 12 hours.
Imported mode serves the owner's chain and key (validated; the key is write-only).

The listener itself belongs to the process that serves HTTP (``pixelhub run``): it
registers a ``Listener`` here. Without one (tests, embedded use) settings are kept
and the status says the listener is not running.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal, Protocol

from pydantic import BaseModel

from pixelhub.core.system import network_interfaces
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.net import tls
from pixelhub.net.settings import TlsSettings

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.store import Store

log = logging.getLogger(__name__)

TLS_DIR = "tls"
CHECK_INTERVAL = timedelta(hours=12)
CA_CERT, CA_KEY = "ca.crt", "ca.key"
SERVER_CERT, SERVER_KEY = "server.crt", "server.key"
IMPORTED_CERT, IMPORTED_KEY = "imported.crt", "imported.key"
HttpsState = Literal["off", "not_installed", "no_certificate", "serving", "not_running", "error"]


class Listener(Protocol):
    """The HTTPS server of the running process."""

    async def serve(self, port: int, certfile: Path, keyfile: Path) -> None:
        """Serve on ``port`` with these files, replacing a running listener."""

    async def reload(self, certfile: Path, keyfile: Path) -> None:
        """New certificate, same port: new connections get it."""

    async def close(self) -> None: ...

    @property
    def port(self) -> int | None: ...


class CertOut(BaseModel):
    subject: str
    issuer: str
    dns_names: list[str]
    ip_addresses: list[str]
    not_before: datetime
    not_after: datetime
    fingerprint_sha256: str

    @classmethod
    def of(cls, info: tls.CertInfo) -> CertOut:
        return cls(
            subject=info.subject,
            issuer=info.issuer,
            dns_names=list(info.dns_names),
            ip_addresses=list(info.ip_addresses),
            not_before=info.not_before,
            not_after=info.not_after,
            fingerprint_sha256=info.fingerprint_sha256,
        )


class HttpsStatus(BaseModel):
    settings: TlsSettings
    installed: bool
    """``cryptography`` is available."""
    state: HttpsState
    message: str | None = None
    certificate: CertOut | None = None
    """What is served (or would be): the generated server certificate or the import."""
    ca: CertOut | None = None
    """Generated mode: the local CA to trust."""
    imported: CertOut | None = None
    warnings: list[str] = []


def _write_private(path: Path, data: bytes) -> None:
    """Atomically, owner read/write only."""
    temporary = path.with_name(f".{path.name}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    temporary.replace(path)


class HttpsService:
    def __init__(
        self,
        store: Store,
        data_dir: Path,
        now: Callable[[], datetime],
        settings: TlsSettings,
        public_host: Callable[[], str | None],
    ) -> None:
        self._store = store
        self.dir = data_dir / TLS_DIR
        self._now = now
        self.settings = settings
        self._public_host = public_host
        self.listener: Listener | None = None
        self._task: asyncio.Task[None] | None = None
        self._error: str | None = None
        self._warnings: list[str] = []
        self._lock = asyncio.Lock()

    # -- certificate material -------------------------------------------------------------

    def _path(self, name: str) -> Path:
        return self.dir / name

    def _read(self, name: str) -> bytes | None:
        try:
            return self._path(name).read_bytes()
        except FileNotFoundError:
            return None

    def _write(self, name: str, data: bytes) -> None:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_private(self._path(name), data)

    def wanted_names(self) -> tuple[list[str], list[str]]:
        """DNS names and IP addresses a generated certificate should carry now."""
        dns = tls.local_names()
        ips = ["127.0.0.1", "::1"]
        for interface in network_interfaces():
            for address in interface.addresses:
                ip = ipaddress.ip_address(address)
                if not ip.is_link_local:
                    ips.append(str(ip))
        host = self._public_host()
        if host:
            try:
                ips.append(str(ipaddress.ip_address(host.strip("[]"))))
            except ValueError:
                dns.append(host.lower())
        return list(dict.fromkeys(dns)), list(dict.fromkeys(ips))

    def material(self) -> tuple[Path, Path] | None:
        """The certificate and key files to serve in the current mode, if present."""
        if self.settings.mode == "imported":
            names = (IMPORTED_CERT, IMPORTED_KEY)
        else:
            names = (SERVER_CERT, SERVER_KEY)
        cert, key = (self._path(n) for n in names)
        return (cert, key) if cert.is_file() and key.is_file() else None

    def ensure_generated(self, *, new_ca: bool = False) -> bool:
        """Create the CA if needed and (re)issue the server certificate when it is
        missing, expiring within 30 days or its names changed. True if it changed."""
        now = self._now()
        dns, ips = self.wanted_names()
        ca, ca_key = self._read(CA_CERT), self._read(CA_KEY)
        if new_ca or ca is None or ca_key is None:
            ca, ca_key = tls.generate_ca(now, dns[0], [self._public_host() or ""])
            self._write(CA_KEY, ca_key)
            self._write(CA_CERT, ca)
            log.info("generated a new local certificate authority")
            self._path(SERVER_CERT).unlink(missing_ok=True)
        uncovered = tls.ca_permits(ca, [*dns, *ips])
        # Global addresses on an interface (IPv6 especially) are simply left out; only
        # the owner's public address deserves a warning.
        public = (self._public_host() or "").strip("[]")
        self._warnings = [
            f"{host} is outside what the local CA may vouch for; make a new CA to add it"
            for host in uncovered
            if host == public
        ]
        dns = [d for d in dns if d not in uncovered]
        ips = [i for i in ips if i not in uncovered]
        current = self._read(SERVER_CERT)
        if current is not None:
            info = tls.inspect(current)
            same = set(info.dns_names) == set(dns) and set(info.ip_addresses) == set(ips)
            fresh = info.not_after - now > tls.RENEW_BEFORE
            if same and fresh and tls.inspect(ca).subject == info.issuer:
                return False
        cert, key = tls.issue_server(ca, ca_key, dns, ips, now)
        self._write(SERVER_KEY, key)
        self._write(SERVER_CERT, cert)
        log.info("issued an HTTPS certificate for %s", ", ".join([*dns, *ips]))
        return True

    def ca_pem(self) -> bytes | None:
        return self._read(CA_CERT)

    # -- lifecycle ------------------------------------------------------------------------

    async def start(self) -> None:
        await self.apply()
        self._task = spawn(self._checks(), name="pixelhub-https-renewal")

    async def stop(self) -> None:
        if self._task is not None:
            await cancel_and_wait(self._task)
            self._task = None
        if self.listener is not None:
            await self.listener.close()

    async def _checks(self) -> None:
        while True:
            await asyncio.sleep(CHECK_INTERVAL.total_seconds())
            await self.renew()

    async def renew(self) -> bool:
        """The periodic check: re-issue if due and hand the new certificate over."""
        async with self._lock:
            if (
                not self.settings.enabled
                or self.settings.mode != "generated"
                or not tls.available()
            ):
                return False
            changed = await asyncio.to_thread(self.ensure_generated)
            material = self.material()
            if changed and material is not None and self.listener is not None:
                await self.listener.reload(*material)
            return changed

    async def apply(self, *, new_ca: bool = False) -> None:
        """Bring the listener in line with the settings (start, move, stop)."""
        async with self._lock:
            self._error = None
            settings = self.settings
            if not settings.enabled or not tls.available():
                if self.listener is not None:
                    await self.listener.close()
                return
            try:
                if settings.mode == "generated":
                    await asyncio.to_thread(self.ensure_generated, new_ca=new_ca)
            except (OSError, ValueError) as exc:
                self._error = f"certificate generation failed: {exc}"
                log.exception("HTTPS certificate generation failed")
                return
            material = self.material()
            if self.listener is None:
                return
            if material is None:
                await self.listener.close()
                return
            try:
                await self.listener.serve(settings.port, *material)
            except (OSError, ValueError) as exc:
                self._error = f"cannot serve HTTPS on port {settings.port}: {exc}"
                log.warning("%s", self._error)

    async def set(self, settings: TlsSettings) -> None:
        await asyncio.to_thread(self._store.put_setting, "tls", settings.model_dump(mode="json"))
        self.settings = settings
        await self.apply()

    async def regenerate(self, *, new_ca: bool) -> None:
        """A new server certificate now; with ``new_ca`` a new CA too (trust it again)."""
        if new_ca:
            async with self._lock:
                self._path(CA_CERT).unlink(missing_ok=True)
        else:
            self._path(SERVER_CERT).unlink(missing_ok=True)
        if self.settings.enabled and self.settings.mode == "generated":
            await self.apply(new_ca=new_ca)
        else:
            await asyncio.to_thread(self.ensure_generated, new_ca=new_ca)

    async def import_certificate(self, chain: str, key: str) -> list[str]:
        """Validate and store an uploaded chain and key; returns warnings."""
        hosts = [*tls.local_names(), *([h] if (h := self._public_host()) else [])]
        _, warnings = tls.validate_import(chain.encode(), key.encode(), self._now(), hosts)
        self._write(IMPORTED_KEY, key.encode())
        self._write(IMPORTED_CERT, chain.encode())
        if self.settings.enabled and self.settings.mode == "imported":
            await self.apply()
        return warnings

    async def delete_import(self) -> bool:
        existed = self._path(IMPORTED_CERT).exists()
        for name in (IMPORTED_CERT, IMPORTED_KEY):
            self._path(name).unlink(missing_ok=True)
        if existed and self.settings.mode == "imported":
            await self.apply()
        return existed

    # -- status ---------------------------------------------------------------------------

    def _cert(self, name: str) -> CertOut | None:
        pem = self._read(name)
        if pem is None or not tls.available():
            return None
        try:
            return CertOut.of(tls.inspect(pem))
        except ValueError:
            return None

    def status(self) -> HttpsStatus:
        settings = self.settings
        installed = tls.available()
        generated = settings.mode == "generated"
        certificate = self._cert(SERVER_CERT if generated else IMPORTED_CERT)
        state: HttpsState
        message = self._error
        if not settings.enabled:
            state = "off"
        elif not installed:
            state, message = "not_installed", tls.INSTALL_HINT
        elif self._error is not None:
            state = "error"
        elif self.material() is None:
            state = "no_certificate"
            message = "Upload a certificate and key" if not generated else message
        elif self.listener is None or self.listener.port != settings.port:
            state = "not_running"
            message = "Restart PixelHub to start the HTTPS listener"
        else:
            state = "serving"
        return HttpsStatus(
            settings=settings,
            installed=installed,
            state=state,
            message=message,
            certificate=certificate,
            ca=self._cert(CA_CERT) if generated else None,
            imported=self._cert(IMPORTED_CERT),
            warnings=list(self._warnings) if generated else [],
        )
