import base64
import hashlib
import hmac
import time
from cryptography.fernet import Fernet
from .config import settings

_KEY = base64.urlsafe_b64encode(hashlib.sha256(settings.bot_secret.encode()).digest())
_F = Fernet(_KEY)


def encrypt(value: str) -> str:
    return _F.encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _F.decrypt(value.encode()).decode()


def sign_state(payload: str, ttl: int = 600) -> str:
    exp = int(time.time()) + ttl
    raw = f"{payload}.{exp}"
    sig = hmac.new(settings.bot_secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{raw}.{sig}".encode()).decode()


def verify_state(token: str) -> str:
    raw = base64.urlsafe_b64decode(token.encode()).decode()
    payload, exp_s, sig = raw.rsplit(".", 2)
    exp = int(exp_s)
    if exp < int(time.time()):
        raise ValueError("state expired")
    expected = hmac.new(settings.bot_secret.encode(), f"{payload}.{exp}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("invalid state")
    return payload
