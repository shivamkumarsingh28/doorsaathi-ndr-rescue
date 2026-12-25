"""Secrets at rest + STOP hashing. WHY: API keys are encrypted in the DB (Fernet);
STOP stores only a salted hash of the phone, so future NDRs for it stay silent."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.fernet import Fernet


def _fernet(secret: str) -> Fernet:
    # WHY: derive a stable 32-byte key from APP_SECRET_KEY without storing another secret.
    digest = hashlib.sha256(secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(secret: str, plaintext: str) -> str:
    return _fernet(secret).encrypt(plaintext.encode()).decode()


def decrypt(secret: str, token: str) -> str:
    return _fernet(secret).decrypt(token.encode()).decode()


def phone_hash(phone: str, salt: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    return hmac.new(salt.encode(), digits.encode(), hashlib.sha256).hexdigest()


def new_conversation_token() -> str:
    return base64.urlsafe_b64encode(os.urandom(18)).decode()
