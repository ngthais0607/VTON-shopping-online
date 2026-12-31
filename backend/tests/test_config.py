import os
import subprocess
import sys

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


def test_settings_rejects_short_or_missing_secret_key():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None, secret_key="", vietqr_bank_id="MB", vietqr_account_no="123"
        )

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            secret_key="short-secret-under-32-chars",
            vietqr_bank_id="MB",
            vietqr_account_no="123",
        )


def test_settings_rejects_missing_vietqr_credentials(monkeypatch):
    monkeypatch.delenv("VIETQR_BANK_ID", raising=False)
    monkeypatch.delenv("VIETQR_ACCOUNT_NO", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, secret_key="a" * 32, vietqr_bank_id="")


def test_settings_are_cached_and_immutable():
    settings = get_settings()

    assert get_settings() is settings
    with pytest.raises(ValidationError):
        settings.secret_key = "replacement-secret-replacement-32"


def test_cached_cors_origins_rejects_in_place_mutation():
    settings = get_settings()

    with pytest.raises(AttributeError):
        settings.cors_origins.append("https://mutated.example.com")


def test_settings_derives_minio_external_url_from_endpoint():
    settings = Settings(
        _env_file=None,
        secret_key="a" * 32,
        vietqr_bank_id="MB",
        vietqr_account_no="0000000000",
        minio_endpoint="storage.internal:9000",
    )

    assert settings.minio_external_url == "http://storage.internal:9000"


def _settings(**overrides):
    return Settings(
        _env_file=None,
        secret_key="a" * 32,
        vietqr_bank_id="MB",
        vietqr_account_no="0000000000",
        **overrides,
    )


@pytest.mark.parametrize("typed", ["production", "Production", " PRODUCTION "])
def test_production_is_recognised_however_it_is_typed(typed):
    assert _settings(app_env=typed).app_env == "production"


@pytest.mark.parametrize("typed", ["prod", "live", ""])
def test_unknown_environment_name_stops_startup(typed):
    # Falling back to development would switch the demo payment shortcuts on.
    with pytest.raises(ValidationError, match="app_env"):
        _settings(app_env=typed)


@pytest.mark.parametrize(
    ("on_ci", "used"),
    [("false", "memory:// False"), ("true", "redis://shop.invalid:6379/0 True")],
)
def test_only_ci_brings_its_own_redis_to_the_tests(on_ci, used):
    # Anywhere else the address is a developer's running shop, whose worker runs what tests queue.
    code = (
        "import tests.conftest\n"
        "from app.core.config import get_settings\n"
        "print(get_settings().redis_url, get_settings().emails_enabled)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GITHUB_ACTIONS": on_ci,
            "REDIS_URL": "redis://shop.invalid:6379/0",
            "EMAILS_ENABLED": "true",
        },
    )
    assert result.stdout.strip() == used, result.stderr[-800:]
