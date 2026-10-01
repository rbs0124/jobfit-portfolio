import pytest


def test_get_secret_requires_key_in_production(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("JOBFIT_ENV", "production")
    from src.api import auth

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        auth.get_secret()
