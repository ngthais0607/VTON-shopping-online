import os
import subprocess
import sys

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


def test_settings_rejects_short_or_missing_secret_key():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, secret_key="")

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            secret_key="short-secret-under-32-chars",
        )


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
        minio_endpoint="storage.internal:9000",
    )

    assert settings.minio_external_url == "http://storage.internal:9000"


def _settings(**overrides):
    return Settings(
        _env_file=None,
        secret_key="a" * 32,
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


def test_pasted_stripe_keys_are_trimmed():
    settings = _settings(
        stripe_secret_key="  sk_test_a \n", stripe_webhook_secret=" whsec_a "
    )

    assert settings.stripe_secret_key == "sk_test_a"
    assert settings.stripe_webhook_secret == "whsec_a"


@pytest.mark.parametrize("pasted", ["pk_test_a", "whsec_a", "my key"])
def test_wrong_kind_of_stripe_key_stops_startup(pasted):
    with pytest.raises(ValidationError, match="STRIPE_SECRET_KEY"):
        _settings(stripe_secret_key=pasted)


def test_wrong_kind_of_webhook_secret_stops_startup():
    with pytest.raises(ValidationError, match="STRIPE_WEBHOOK_SECRET"):
        _settings(stripe_webhook_secret="sk_test_a")


@pytest.mark.parametrize("live", ["sk_live_a", "rk_live_a"])
def test_live_key_is_refused_outside_production(live):
    # A demo must never charge a real card.
    with pytest.raises(ValidationError, match="APP_ENV=production"):
        _settings(stripe_secret_key=live)

    settings = _settings(app_env="production", stripe_secret_key=live)
    assert settings.stripe_secret_key == live


def test_startup_error_does_not_print_the_refused_key():
    with pytest.raises(ValidationError) as error:
        _settings(stripe_secret_key="sk_live_do_not_print")

    assert "do_not_print" not in str(error.value)


@pytest.mark.parametrize(
    "typed", ["https://shop.example.test/", " https://shop.example.test "]
)
def test_storefront_url_can_be_joined_with_a_path(typed):
    settings = _settings(storefront_url=typed)

    assert settings.storefront_url == "https://shop.example.test"


@pytest.mark.parametrize("typed", ["", "shop.example.test"])
def test_storefront_url_needs_a_scheme(typed):
    with pytest.raises(ValidationError, match="STOREFRONT_URL"):
        _settings(storefront_url=typed)


def test_payment_window_fits_in_a_stripe_session():
    # Stripe keeps a payment page open for 24 hours at most.
    assert _settings(order_expire_minutes=1380).order_expire_minutes == 1380
    with pytest.raises(ValidationError, match="order_expire_minutes"):
        _settings(order_expire_minutes=1381)
