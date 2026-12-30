"""Encryption for what FRIDAY stores: tasks, notes and the activity log.

One 256-bit key per install, kept in the operating system's own keychain
(Windows Credential Manager, macOS Keychain, Linux Secret Service). If there is
no keychain, it falls back to a file only your account can read.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SERVICE = "FRIDAY assistant"


class VaultError(RuntimeError):
    pass


def _from_keychain(account: str) -> tuple[bytes | None, bool]:
    try:
        import keyring

        if getattr(keyring.get_keyring(), "priority", 0) <= 0:
            return None, False
        value = keyring.get_password(SERVICE, account)
        return (base64.b64decode(value) if value else None), True
    except Exception:
        return None, False


def load_key(data_dir: Path, may_create: bool) -> tuple[bytes, str]:
    """Return (key, where it is kept). Never replaces a missing key when data already exists."""
    account = hashlib.sha256(str(data_dir).encode()).hexdigest()[:16]
    key, keychain_ok = _from_keychain(account)
    if key:
        return key, "system keychain"
    key_file = data_dir / "key"
    if key_file.exists():
        return base64.b64decode(key_file.read_text()), "key file"
    if not may_create:
        raise VaultError(
            "Your FRIDAY data is encrypted and its key is missing from the system keychain. "
            f"Restore the key, or move {data_dir / 'friday.db'} away to start fresh."
        )
    key = secrets.token_bytes(32)
    if keychain_ok:
        try:
            import keyring

            keyring.set_password(SERVICE, account, base64.b64encode(key).decode())
            if _from_keychain(account)[0] == key:
                return key, "system keychain"
        except Exception:
            pass
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(base64.b64encode(key).decode())
    return key, "key file"


class Vault:
    def __init__(self, key: bytes):
        self._aes = AESGCM(hmac.new(key, b"friday data v1", hashlib.sha256).digest())
        self._mac = hmac.new(key, b"friday log v1", hashlib.sha256).digest()

    def seal(self, text: str, purpose: str) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + self._aes.encrypt(nonce, text.encode("utf-8"), purpose.encode())

    def open(self, blob: bytes, purpose: str) -> str:
        try:
            return self._aes.decrypt(blob[:12], blob[12:], purpose.encode()).decode("utf-8")
        except InvalidTag as exc:
            raise VaultError("This data was changed outside FRIDAY, or the key does not match.") from exc

    def mac(self, data: bytes) -> str:
        return hmac.new(self._mac, data, hashlib.sha256).hexdigest()
