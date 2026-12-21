"""Certificates for the optional HTTPS listener: a local CA, server certificates, imports.

Uses the ``cryptography`` package (the optional ``tls`` extra, in the Docker image),
imported lazily so plain-HTTP installs need nothing. Keys are ECDSA P-256. The local
CA carries name constraints: it can only vouch for this host's names, ``.local``,
``localhost``, private and loopback addresses and the public address's host as they
were when it was made, so trusting it does not let it impersonate other sites.
"""

from __future__ import annotations

import hashlib
import importlib.util
import ipaddress
import itertools
import socket
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

INSTALL_HINT = "HTTPS needs the optional tls extra: pip install 'pixelhub[tls]'"
CA_DAYS = 3650
SERVER_DAYS = 397
"""Apple platforms reject server certificates valid for more than 398 days."""
RENEW_BEFORE = timedelta(days=30)
PRIVATE_NETWORKS = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "169.254.0.0/16",
    "127.0.0.0/8",
    "fc00::/7",
    "fe80::/10",
    "::1/128",
)
LOCAL_DOMAINS = ("local", "localhost", "home.arpa", "lan", "internal")
MAX_PEM = 64 * 1024


class TlsUnavailableError(RuntimeError):
    """``cryptography`` is not installed."""


class CertificateError(ValueError):
    """An uploaded certificate or key is unusable (message is shown to the owner)."""


def available() -> bool:
    return importlib.util.find_spec("cryptography") is not None


def _modules() -> Any:  # noqa: ANN401 - the lazily imported package
    if not available():
        raise TlsUnavailableError(INSTALL_HINT)
    from cryptography import x509  # noqa: PLC0415
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import ec  # noqa: PLC0415
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # noqa: PLC0415

    return x509, hashes, serialization, ec, ExtendedKeyUsageOID, NameOID


@dataclass(frozen=True, slots=True)
class CertInfo:
    subject: str
    issuer: str
    dns_names: tuple[str, ...]
    ip_addresses: tuple[str, ...]
    not_before: datetime
    not_after: datetime
    fingerprint_sha256: str
    """Colon-separated upper-case hex, as browsers and ``openssl x509 -fingerprint`` show it."""

    def covers(self, host: str) -> bool:
        """Whether the certificate names ``host`` (an IP literal or a DNS name)."""
        try:
            return str(ipaddress.ip_address(host.strip("[]"))) in self.ip_addresses
        except ValueError:
            pass
        host = host.lower().rstrip(".")
        for listed in self.dns_names:
            name = listed.lower()
            if name == host:
                return True
            if (
                name.startswith("*.")
                and host.count(".") == name.count(".")
                and host.endswith(name[1:])
            ):
                return True
        return False


def fingerprint(der: bytes) -> str:
    return ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest())


def _info(cert: Any) -> CertInfo:  # noqa: ANN401 - x509.Certificate
    x509, _, serialization, *_ = _modules()
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns = tuple(san.get_values_for_type(x509.DNSName))
        ips = tuple(str(ip) for ip in san.get_values_for_type(x509.IPAddress))
    except x509.ExtensionNotFound:
        dns, ips = (), ()
    return CertInfo(
        subject=cert.subject.rfc4514_string(),
        issuer=cert.issuer.rfc4514_string(),
        dns_names=dns,
        ip_addresses=ips,
        not_before=cert.not_valid_before_utc,
        not_after=cert.not_valid_after_utc,
        fingerprint_sha256=fingerprint(cert.public_bytes(serialization.Encoding.DER)),
    )


def _new_key() -> Any:  # noqa: ANN401
    _, _, _, ec, *_ = _modules()
    return ec.generate_private_key(ec.SECP256R1())


def _key_pem(key: Any) -> bytes:  # noqa: ANN401
    _, _, serialization, *_ = _modules()
    return bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )


def _cert_pem(cert: Any) -> bytes:  # noqa: ANN401
    _, _, serialization, *_ = _modules()
    return bytes(cert.public_bytes(serialization.Encoding.PEM))


def _dns_or_none(host: str) -> str | None:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return host.lower().rstrip(".") or None
    return None


def generate_ca(
    now: datetime, hostname: str, extra_hosts: Iterable[str] = ()
) -> tuple[bytes, bytes]:
    """A new local CA: ``(certificate PEM, private key PEM)``."""
    x509, hashes, _, _, _, oid = _modules()
    key = _new_key()
    name = x509.Name(
        [
            x509.NameAttribute(oid.COMMON_NAME, f"PixelHub local CA ({hostname})"[:64]),
            x509.NameAttribute(oid.ORGANIZATION_NAME, "PixelHub"),
        ]
    )
    domains = dict.fromkeys([*LOCAL_DOMAINS, hostname.lower()])
    domains.update(dict.fromkeys(d for h in extra_hosts if (d := _dns_or_none(h))))
    permitted = [x509.DNSName(d) for d in domains] + [
        x509.IPAddress(ipaddress.ip_network(n)) for n in PRIVATE_NETWORKS
    ]
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=CA_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.NameConstraints(permitted, None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    )
    cert = builder.sign(key, hashes.SHA256())
    return _cert_pem(cert), _key_pem(key)


def issue_server(
    ca_pem: bytes,
    ca_key_pem: bytes,
    dns_names: Sequence[str],
    ip_addresses: Sequence[str],
    now: datetime,
) -> tuple[bytes, bytes]:
    """A server certificate signed by the local CA: ``(certificate PEM, key PEM)``."""
    x509, hashes, serialization, _, eku, oid = _modules()
    ca = x509.load_pem_x509_certificate(ca_pem)
    ca_key = serialization.load_pem_private_key(ca_key_pem, password=None)
    key = _new_key()
    names: list[Any] = [x509.DNSName(d) for d in dict.fromkeys(dns_names)]
    names += [x509.IPAddress(ipaddress.ip_address(i)) for i in dict.fromkeys(ip_addresses)]
    common = dns_names[0] if dns_names else "pixelhub"
    builder = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(oid.COMMON_NAME, common[:64])]))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=SERVER_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([eku.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), critical=False
        )
    )
    cert = builder.sign(ca_key, hashes.SHA256())
    return _cert_pem(cert), _key_pem(key)


def inspect(pem: bytes) -> CertInfo:
    """The first certificate in ``pem``."""
    x509, *_ = _modules()
    return _info(x509.load_pem_x509_certificate(pem))


def ca_permits(ca_pem: bytes, hosts: Iterable[str]) -> list[str]:
    """Hosts the CA's name constraints do not cover (a new CA is needed for them)."""
    x509, *_ = _modules()
    ca = x509.load_pem_x509_certificate(ca_pem)
    try:
        constraints = ca.extensions.get_extension_for_class(x509.NameConstraints).value
    except x509.ExtensionNotFound:
        return []
    permitted = constraints.permitted_subtrees or []
    domains = [p.value.lower() for p in permitted if isinstance(p, x509.DNSName)]
    networks = [p.value for p in permitted if isinstance(p, x509.IPAddress)]
    missing = []
    for host in hosts:
        try:
            ip = ipaddress.ip_address(host.strip("[]"))
        except ValueError:
            name = host.lower().rstrip(".")
            if not any(name == d or name.endswith(f".{d}") for d in domains):
                missing.append(host)
            continue
        if not any(ip.version == n.version and ip in n for n in networks):
            missing.append(host)
    return missing


def validate_import(
    chain_pem: bytes, key_pem: bytes, now: datetime, hosts: Sequence[str]
) -> tuple[CertInfo, list[str]]:
    """Check an uploaded chain and key; returns the leaf's info and warnings.

    Errors (raised as ``CertificateError``): unparsable PEM, an encrypted or
    mismatched key, a certificate that is expired or not yet valid. Warnings: the
    certificate does not name one of ``hosts``; the chain is out of order.
    """
    x509, _, serialization, *_ = _modules()
    if len(chain_pem) > MAX_PEM or len(key_pem) > MAX_PEM:
        raise CertificateError("certificate or key is larger than 64 KiB")
    try:
        chain = x509.load_pem_x509_certificates(chain_pem)
    except ValueError as exc:
        raise CertificateError("the certificate is not PEM (-----BEGIN CERTIFICATE-----)") from exc
    try:
        key = serialization.load_pem_private_key(key_pem, password=None)
    except TypeError as exc:
        raise CertificateError(
            "the private key is encrypted; upload it without a passphrase"
        ) from exc
    except ValueError as exc:
        raise CertificateError("the private key is not PEM (-----BEGIN PRIVATE KEY-----)") from exc
    leaf = chain[0]
    public = serialization.PublicFormat.SubjectPublicKeyInfo
    encoding = serialization.Encoding.DER
    if key.public_key().public_bytes(encoding, public) != leaf.public_key().public_bytes(
        encoding, public
    ):
        raise CertificateError("the private key does not belong to the (first) certificate")
    info = _info(leaf)
    if info.not_after <= now:
        raise CertificateError(f"the certificate expired on {info.not_after:%Y-%m-%d}")
    if info.not_before > now:
        raise CertificateError(f"the certificate is not valid before {info.not_before:%Y-%m-%d}")
    warnings = [
        f"The certificate does not name {host}; browsers will warn there"
        for host in hosts
        if not info.covers(host)
    ]
    for child, parent in itertools.pairwise(chain):
        if child.issuer != parent.subject:
            warnings.append("The chain is not in order (server certificate first, then its CA)")
            break
    if len(chain) == 1 and leaf.issuer != leaf.subject:
        warnings.append("Only the server certificate was given; add the intermediate certificates")
    return info, warnings


def local_names(hostname: str | None = None) -> list[str]:
    """DNS names for a generated certificate: the host name, ``<host>.local``, localhost."""
    host = (hostname or socket.gethostname()).split(".")[0].lower() or "pixelhub"
    return list(dict.fromkeys([host, f"{host}.local", "localhost"]))
