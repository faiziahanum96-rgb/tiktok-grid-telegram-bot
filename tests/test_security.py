import os
os.environ.setdefault("BOT_SECRET", "test-secret")
from app.security import sign_state, verify_state, encrypt, decrypt


def test_state_roundtrip():
    token = sign_state("123", ttl=60)
    assert verify_state(token) == "123"


def test_encryption_roundtrip():
    value = "secret-token"
    assert decrypt(encrypt(value)) == value
