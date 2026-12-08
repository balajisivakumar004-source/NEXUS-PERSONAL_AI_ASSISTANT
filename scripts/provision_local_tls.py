"""
NEXUS Local TLS Provisioning & Leaf Renewal Utility.
Generates a local NEXUS Root CA and a SAN-scoped server leaf certificate for
HTTPS-only local/LAN communication, protecting private keys with restrictive ACLs.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import ipaddress
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def restrict_private_key_permissions(key_path: Path) -> None:
    """
    Enforce owner-only permissions on a private key file.
    Fails closed (deletes key_path and raises RuntimeError) if ACL restriction fails.
    """
    try:
        if os.name == "nt":
            username = os.environ.get("USERNAME") or getpass.getuser()
            userdomain = os.environ.get("USERDOMAIN")
            principal = f"{userdomain}\\{username}" if userdomain else username
            res = subprocess.run(
                ["icacls", str(key_path), "/inheritance:r", "/grant:r", f"{principal}:(R,W)"],
                capture_output=True,
                text=True,
                shell=False,
                check=False,
            )
            if res.returncode != 0:
                raise RuntimeError(
                    f"icacls failed (code {res.returncode}): {res.stderr.strip() or res.stdout.strip()}"
                )
        else:
            os.chmod(key_path, 0o600)
    except Exception as exc:
        try:
            if key_path.exists():
                key_path.unlink()
        except OSError:
            pass
        raise RuntimeError(f"Failed to protect private key permissions for '{key_path}': {exc}") from exc


def _write_private_key(key: rsa.RSAPrivateKey, key_path: Path) -> None:
    key_path.parent.mkdir(parents=True, exist_ok=True)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    key_path.write_bytes(pem)
    restrict_private_key_permissions(key_path)


def compute_cert_sha256(cert: x509.Certificate) -> str:
    """Return lowercase hex SHA-256 fingerprint of the DER-encoded public certificate."""
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def _build_san_extension(
    san_ips: Iterable[str],
    san_dns: Iterable[str],
) -> x509.SubjectAlternativeName:
    entries: List[x509.GeneralName] = []
    seen_ips = set()
    for raw_ip in san_ips:
        ip_obj = ipaddress.ip_address(raw_ip.strip())
        if ip_obj not in seen_ips:
            seen_ips.add(ip_obj)
            entries.append(x509.IPAddress(ip_obj))
    seen_dns = set()
    for raw_dns in san_dns:
        d = raw_dns.strip().lower()
        if d and d not in seen_dns:
            seen_dns.add(d)
            entries.append(x509.DNSName(d))
    return x509.SubjectAlternativeName(entries)


def provision_local_tls(
    out_dir: Path,
    san_ips: Optional[List[str]] = None,
    san_dns: Optional[List[str]] = None,
    renew_leaf_only: bool = False,
    ca_days: int = 1825,
    leaf_days: int = 365,
) -> dict:
    """
    Create or renew local NEXUS Root CA and SAN leaf server certificate.
    Returns public metadata only (paths and CA SHA-256 fingerprint).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ca_cert_path = out_dir / "nexus-ca.crt"
    ca_key_path = out_dir / "nexus-ca.key"
    leaf_cert_path = out_dir / "nexus-server.crt"
    leaf_key_path = out_dir / "nexus-server.key"

    now = datetime.now(timezone.utc)

    if renew_leaf_only and ca_cert_path.is_file() and ca_key_path.is_file():
        ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())
        ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
    else:
        ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        ca_subject = x509.Name([
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "NEXUS Local Personal AI"),
            x509.NameAttribute(NameOID.COMMON_NAME, "NEXUS Local Root CA"),
        ])
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(ca_subject)
            .issuer_name(ca_subject)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=ca_days))
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
                critical=False,
            )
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
            .sign(private_key=ca_key, algorithm=hashes.SHA256())
        )
        _write_private_key(ca_key, ca_key_path)
        ca_cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))

    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ips = ["127.0.0.1"] + list(san_ips or [])
    dns = ["localhost"] + list(san_dns or [])
    leaf_subject = x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "NEXUS Local Personal AI"),
        x509.NameAttribute(NameOID.COMMON_NAME, "NEXUS Local Server"),
    ])
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(leaf_subject)
        .issuer_name(ca_cert.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=leaf_days))
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(_build_san_extension(ips, dns), critical=False)
        .sign(private_key=ca_key, algorithm=hashes.SHA256())
    )
    _write_private_key(leaf_key, leaf_key_path)
    leaf_cert_path.write_bytes(leaf_cert.public_bytes(serialization.Encoding.PEM))

    return {
        "ca_cert_path": str(ca_cert_path),
        "ca_sha256_fingerprint": compute_cert_sha256(ca_cert),
        "leaf_cert_path": str(leaf_cert_path),
        "leaf_key_path": str(leaf_key_path),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Provision local NEXUS CA and TLS server certificates.")
    parser.add_argument("--out-dir", default="data/tls", help="Directory for CA and server certificates.")
    parser.add_argument("--san-ip", action="append", default=[], help="Additional SAN IP address.")
    parser.add_argument("--san-dns", action="append", default=[], help="Additional SAN DNS hostname.")
    parser.add_argument("--renew-leaf", action="store_true", help="Renew leaf cert under existing CA.")
    args = parser.parse_args(argv)

    info = provision_local_tls(
        out_dir=Path(args.out_dir),
        san_ips=args.san_ip,
        san_dns=args.san_dns,
        renew_leaf_only=args.renew_leaf,
    )
    print(f"Public CA Certificate : {info['ca_cert_path']}")
    print(f"CA SHA-256 Fingerprint: {info['ca_sha256_fingerprint']}")
    print(f"Server Leaf Cert      : {info['leaf_cert_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
