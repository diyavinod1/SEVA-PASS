import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import List, Tuple
from urllib.parse import quote

from cryptography.fernet import Fernet
from app.config import settings


def _get_fernet() -> Fernet:
    """Derive a 32-byte Fernet key from JWT_SECRET for encrypting TOTP secrets at rest."""
    digest = hashlib.sha256(settings.JWT_SECRET.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def generate_totp_secret() -> str:
    """Generate a 160-bit Base32-encoded TOTP secret."""
    raw = secrets.token_bytes(20)
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def encrypt_mfa_secret(secret: str) -> str:
    """Encrypt a plaintext Base32 TOTP secret for database storage."""
    return _get_fernet().encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_mfa_secret(encrypted: str) -> str:
    """Decrypt a stored TOTP secret."""
    return _get_fernet().decrypt(encrypted.encode("ascii")).decode("utf-8")


def get_provisioning_uri(secret: str, account_name: str, issuer: str = "SEVA PASS") -> str:
    """Build an otpauth:// URI compatible with Google Authenticator, Authy, 1Password, etc."""
    label = f"{quote(issuer)}:{quote(account_name)}"
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


def _totp_at(secret: str, counter: int) -> str:
    # Pad base32 secret to multiple of 8
    padded = secret.strip().upper().replace(" ", "")
    missing = len(padded) % 8
    if missing:
        padded += "=" * (8 - missing)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code_int:06d}"


def verify_totp_code(secret: str, code: str, valid_window: int = 1) -> bool:
    """Verify a 6-digit RFC 6238 TOTP code with +/- valid_window 30-second steps."""
    cleaned = (code or "").strip().replace(" ", "")
    if len(cleaned) != 6 or not cleaned.isdigit():
        return False

    current_counter = int(time.time() // 30)
    for offset in range(-valid_window, valid_window + 1):
        expected = _totp_at(secret, current_counter + offset)
        if hmac.compare_digest(expected, cleaned):
            return True
    return False


def _hash_recovery_code(code: str) -> str:
    normalized = code.strip().upper().replace("-", "").replace(" ", "")
    return hmac.new(
        settings.JWT_SECRET.encode("utf-8"),
        f"mfa-recovery:{normalized}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def generate_recovery_codes(count: int = 8) -> Tuple[List[str], List[str]]:
    """Generate human-readable one-time recovery codes and their HMAC-SHA256 hashes."""
    plaintext_codes: List[str] = []
    hashed_codes: List[str] = []
    for _ in range(count):
        part1 = secrets.token_hex(2).upper()
        part2 = secrets.token_hex(2).upper()
        code = f"{part1}-{part2}"
        plaintext_codes.append(code)
        hashed_codes.append(_hash_recovery_code(code))
    return plaintext_codes, hashed_codes


def verify_and_consume_recovery_code(code: str, stored_hashes: List[str]) -> Tuple[bool, List[str]]:
    """Verify a recovery code against stored hashes and remove it if matched."""
    candidate_hash = _hash_recovery_code(code or "")
    for idx, stored in enumerate(stored_hashes):
        if hmac.compare_digest(stored, candidate_hash):
            remaining = stored_hashes[:idx] + stored_hashes[idx + 1:]
            return True, remaining
    return False, stored_hashes
