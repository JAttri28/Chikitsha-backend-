from app.core.security import hash_password, verify_password


def test_password_hash_verification():
    hashed = hash_password("TestPassword123!")
    assert verify_password("TestPassword123!", hashed) is True
    assert verify_password("WrongPassword", hashed) is False
