"""
NEXUS Shared TLS Configuration & Fail-Closed Startup Validation.
Used by both server/server.py (API) and server/pc_bridge.py (Companion Bridge).
"""

from __future__ import annotations

import ipaddress
import os
import ssl
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

from cryptography import x509


class TlsConfigurationError(RuntimeError):
    """Raised when TLS is required or enabled but configuration is missing or invalid."""


def is_loopback_host(host: Optional[str]) -> bool:
    """Return True if host is strictly a loopback address."""
    if not host:
        return True
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    if cleaned in ("127.0.0.1", "localhost", "::1"):
        return True
    if cleaned.startswith("127."):
        return True
    return False


def is_tls_enabled() -> bool:
    """Return True when NEXUS_TLS_ENABLED is explicitly enabled."""
    val = os.environ.get("NEXUS_TLS_ENABLED", "").strip().lower()
    return val in ("1", "true", "yes")


def _normalize_host_token(host: str) -> str:
    """Strip whitespace and optional IPv6 [...] brackets."""
    cleaned = (host or "").strip()
    if cleaned.startswith("[") and cleaned.endswith("]") and len(cleaned) > 2:
        cleaned = cleaned[1:-1].strip()
    return cleaned


def is_wildcard_host(host: Optional[str]) -> bool:
    """Return True if host is a wildcard bind address (0.0.0.0, ::, or *)."""
    cleaned = _normalize_host_token(host or "").lower()
    return cleaned in ("0.0.0.0", "::", "*")


def get_advertised_hosts(required: bool = False) -> list[str]:
    """
    Parse and validate NEXUS_TLS_ADVERTISED_HOST (comma-separated DNS names / IPs).

    Rejects wildcard entries, empty segments, and malformed host tokens.
    """
    raw = os.environ.get("NEXUS_TLS_ADVERTISED_HOST")
    if raw is None or not raw.strip():
        if required:
            raise TlsConfigurationError(
                "NEXUS_TLS_ADVERTISED_HOST must be configured for wildcard bind hosts."
            )
        return []

    tokens = raw.split(",")
    validated: list[str] = []
    seen: set[str] = set()
    for part in tokens:
        token = _normalize_host_token(part)
        if not token:
            raise TlsConfigurationError(
                f"Malformed NEXUS_TLS_ADVERTISED_HOST {raw!r}: empty entry."
            )
        if is_wildcard_host(token):
            raise TlsConfigurationError(
                f"Wildcard address {token!r} is forbidden in NEXUS_TLS_ADVERTISED_HOST."
            )
        try:
            ip_obj = ipaddress.ip_address(token)
            norm = str(ip_obj)
        except ValueError:
            # Must be a valid DNS hostname (no whitespace, scheme, port, slash, or brackets)
            if any(c in token for c in (" ", "\t", "/", "\\", ":", "@", "[", "]", "*")):
                raise TlsConfigurationError(
                    f"Malformed DNS entry {token!r} in NEXUS_TLS_ADVERTISED_HOST."
                )
            norm = token.lower()
        if norm not in seen:
            seen.add(norm)
            validated.append(norm)
    return validated


def _san_covers_identity(san: x509.SubjectAlternativeName, identity: str) -> bool:
    """Verify a single normalized IP or DNS identity is covered by certificate SANs."""
    cleaned = _normalize_host_token(identity)
    if not cleaned:
        return False
    try:
        ip_obj = ipaddress.ip_address(cleaned)
        return ip_obj in san.get_values_for_type(x509.IPAddress)
    except ValueError:
        dns_names = [d.lower() for d in san.get_values_for_type(x509.DNSName)]
        return cleaned.lower() in dns_names


def _check_san_matches_host(cert: x509.Certificate, bind_host: str) -> bool:
    """Verify bind_host (and NEXUS_TLS_ADVERTISED_HOST for wildcard binds) matches SANs."""
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return False

    if is_wildcard_host(bind_host):
        advertised = get_advertised_hosts(required=True)
        return all(_san_covers_identity(san, host) for host in advertised)

    if not _san_covers_identity(san, bind_host):
        return False

    advertised = get_advertised_hosts(required=False)
    if advertised and not all(_san_covers_identity(san, host) for host in advertised):
        return False
    return True


import urllib.error
import urllib.parse
import urllib.request


def get_deployment_mode() -> str:
    """Return normalized deployment mode ('development' or 'production')."""
    raw = (os.environ.get("NEXUS_DEPLOYMENT_MODE") or "development").strip().lower()
    if raw not in ("development", "production"):
        raise TlsConfigurationError(
            f"Invalid NEXUS_DEPLOYMENT_MODE '{raw}'; expected 'development' or 'production'."
        )
    return raw


def validate_deployment_bind(bind_host: str) -> str:
    """
    Validate bind_host against the active deployment mode.

    - development: loopback-only (Werkzeug dev server must never bind to LAN/all interfaces).
    - production: any valid bind_host allowed, but server must use a production WSGI server.
    """
    mode = get_deployment_mode()
    if mode == "development" and not is_loopback_host(bind_host):
        raise TlsConfigurationError(
            f"Refusing non-loopback bind '{bind_host}' in development mode "
            "(Werkzeug must remain loopback-only; set NEXUS_DEPLOYMENT_MODE=production)."
        )
    return mode


def validate_https_url(url: str) -> str:
    """Require an https:// URL with a non-empty host; fail closed on http:// or invalid URLs."""
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise TlsConfigurationError(
            f"Refusing non-HTTPS or invalid endpoint URL: {url!r}"
        )
    return url


def build_client_ssl_context(
    ca_cert_path: Optional[object] = None,
) -> ssl.SSLContext:
    """
    Build a strict client SSLContext trusting only the designated NEXUS CA certificate.

    Enforces CA BasicConstraints(ca=True), KeyUsage(key_cert_sign=True), validity
    window, TLS >= 1.2, CERT_REQUIRED, and hostname/SAN verification.
    """
    raw_ca = ca_cert_path
    if raw_ca is None:
        raw_ca = (os.environ.get("NEXUS_TLS_CA_CERT") or "").strip()
    if not raw_ca:
        raise TlsConfigurationError(
            "NEXUS_TLS_CA_CERT must be set for HTTPS client verification."
        )
    ca_path = Path(str(raw_ca))
    if not ca_path.is_file():
        raise TlsConfigurationError(
            f"TLS CA certificate file not found: {ca_path}"
        )

    try:
        ca_cert = x509.load_pem_x509_certificate(ca_path.read_bytes())
    except Exception as exc:
        raise TlsConfigurationError(
            f"Failed to parse TLS CA certificate '{ca_path}': {exc}"
        ) from exc

    try:
        bc = ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    except x509.ExtensionNotFound as exc:
        raise TlsConfigurationError(
            f"TLS CA certificate '{ca_path}' is missing BasicConstraints extension."
        ) from exc
    if not bc.ca:
        raise TlsConfigurationError(
            f"TLS CA certificate '{ca_path}' is not a CA (BasicConstraints.ca=False)."
        )

    try:
        ku = ca_cert.extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound as exc:
        raise TlsConfigurationError(
            f"TLS CA certificate '{ca_path}' is missing KeyUsage extension."
        ) from exc
    if not ku.key_cert_sign:
        raise TlsConfigurationError(
            f"TLS CA certificate '{ca_path}' lacks KeyUsage.key_cert_sign=True."
        )

    now = datetime.now(timezone.utc)
    if now < ca_cert.not_valid_before_utc or now >= ca_cert.not_valid_after_utc:
        raise TlsConfigurationError(
            f"TLS CA certificate '{ca_path}' is expired or not yet valid "
            f"({ca_cert.not_valid_before_utc.isoformat()} .. {ca_cert.not_valid_after_utc.isoformat()})."
        )

    ctx = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH, cafile=str(ca_path))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = True
    return ctx


class NoRedirectHTTPRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject all HTTP redirects to prevent HTTPS-to-HTTP downgrade or SSRF."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            f"HTTP redirects are disabled for HTTPS-only security (redirect to {newurl!r} blocked)",
            headers,
            fp,
        )


def build_https_opener(
    ca_cert_path: Optional[object] = None,
) -> urllib.request.OpenerDirector:
    """Build a urllib opener with strict CA verification and redirect rejection."""
    ssl_ctx = build_client_ssl_context(ca_cert_path=ca_cert_path)
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl_ctx),
        NoRedirectHTTPRedirectHandler(),
    )


def validate_server_tls_config(
    bind_host: str,
    require_tls: Optional[bool] = None,
) -> Tuple[Path, Path]:
    """
    Validates mandatory TLS certificate and key configuration for a server listener.

    HTTPS-only policy: TLS is mandatory on both loopback and non-loopback interfaces.
    Fails closed (raises TlsConfigurationError) if TLS is disabled or if valid,
    unexpired, SAN-matching cert/key files are unavailable.
    """
    tls_env = (os.environ.get("NEXUS_TLS_ENABLED") or "").strip().lower()
    if require_tls is False or tls_env in ("0", "false", "no", "off"):
        raise TlsConfigurationError(
            "HTTPS-only policy forbids disabling TLS (even on loopback interfaces)."
        )

    cert_raw = (os.environ.get("NEXUS_TLS_CERT") or "").strip()
    key_raw = (os.environ.get("NEXUS_TLS_KEY") or "").strip()
    if not cert_raw or not key_raw:
        raise TlsConfigurationError(
            f"TLS is required for bind host '{bind_host}' (or NEXUS_TLS_ENABLED=1), "
            "but NEXUS_TLS_CERT and NEXUS_TLS_KEY are not both configured. Refusing HTTP fallback."
        )

    cert_path = Path(cert_raw)
    key_path = Path(key_raw)
    if not cert_path.is_file() or not key_path.is_file():
        raise TlsConfigurationError(
            f"Configured TLS cert/key file does not exist: cert='{cert_path}', key='{key_path}'."
        )

    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    except Exception as exc:
        raise TlsConfigurationError(f"Failed to parse TLS certificate '{cert_path}': {exc}") from exc

    now = datetime.now(timezone.utc)
    if now < cert.not_valid_before_utc or now >= cert.not_valid_after_utc:
        raise TlsConfigurationError(
            f"TLS certificate '{cert_path}' is expired or not yet valid "
            f"({cert.not_valid_before_utc.isoformat()} .. {cert.not_valid_after_utc.isoformat()})."
        )

    if not _check_san_matches_host(cert, bind_host):
        raise TlsConfigurationError(
            f"TLS certificate '{cert_path}' SubjectAlternativeName does not cover bind host '{bind_host}'."
        )

    # Validate key/cert pair actually loads into a TLS server context
    build_server_ssl_context(cert_path, key_path)
    return cert_path, key_path


def build_server_ssl_context(cert_path: Path, key_path: Path) -> ssl.SSLContext:
    """Create a hardened TLS >= 1.2 server SSLContext."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    except Exception as exc:
        raise TlsConfigurationError(f"Failed to load TLS certificate chain: {exc}") from exc
    return ctx
