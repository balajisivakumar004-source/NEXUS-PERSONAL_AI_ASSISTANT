"""
NEXUS Authentication: Cryptographic Utilities.
Implements OWASP-compliant password hashing (PBKDF2-HMAC-SHA256, 600,000 iterations),
constant-time comparisons, and cryptographically secure token generation.
"""

import hashlib
import hmac
import os
import secrets
from typing import Dict, Any


PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16


def generate_secure_token(nbytes: int = 32) -> str:
    """Generate a cryptographically secure URL-safe token."""
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """Return SHA-256 hash of a token for secure storage (preventing plaintext token leakage)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_compare(val_a: str, val_b: str) -> bool:
    """Constant-time string comparison to prevent timing attacks."""
    if not isinstance(val_a, str) or not isinstance(val_b, str):
        return False
    return hmac.compare_digest(val_a.encode("utf-8"), val_b.encode("utf-8"))


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> Dict[str, Any]:
    """
    Hash a plaintext password using PBKDF2-HMAC-SHA256.
    Returns dictionary with algorithm, iterations, salt (hex), and hash (hex).
    """
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string")
    
    salt = secrets.token_bytes(SALT_BYTES)
    derived_key = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations
    )
    return {
        "algorithm": "pbkdf2_sha256",
        "iterations": iterations,
        "salt": salt.hex(),
        "hash": derived_key.hex(),
    }


def verify_password(password: str, record: Dict[str, Any]) -> bool:
    """
    Verify a plaintext password against a stored hash record.
    Uses constant-time comparison.
    """
    if not isinstance(password, str) or not password or not isinstance(record, dict):
        return False
    
    algo = record.get("algorithm")
    salt_hex = record.get("salt")
    hash_hex = record.get("hash")
    iterations = record.get("iterations", PBKDF2_ITERATIONS)
    
    if algo != "pbkdf2_sha256" or not salt_hex or not hash_hex:
        return False
    
    try:
        salt = bytes.fromhex(salt_hex)
        expected_hash = bytes.fromhex(hash_hex)
        actual_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations
        )
        return hmac.compare_digest(actual_hash, expected_hash)
    except Exception:
        return False
