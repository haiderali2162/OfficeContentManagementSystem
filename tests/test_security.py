"""Password generator guarantees (v0.2.57)."""

import string

import pytest

from core.security import generate_secure_password


def test_generated_password_always_has_a_capital_and_at_symbol():
    """Requirement v0.2.57: capital letter and @ are guaranteed every call."""
    for _ in range(200):
        password = generate_secure_password()
        assert 12 <= len(password) <= 64
        assert any(char in string.ascii_uppercase for char in password)
        assert "@" in password
        assert any(char in string.ascii_lowercase for char in password)
        assert any(char in string.digits for char in password)


def test_generated_password_respects_a_custom_length_and_bounds():
    password = generate_secure_password(12)
    assert len(password) == 12
    assert "@" in password
    assert any(char in string.ascii_uppercase for char in password)

    with pytest.raises(ValueError):
        generate_secure_password(11)
    with pytest.raises(ValueError):
        generate_secure_password(65)
