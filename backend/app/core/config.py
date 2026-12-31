from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import (
    BeforeValidator,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _parse_cors_origins(value: Any) -> Any:
    if isinstance(value, str):
        return tuple(origin.strip() for origin in value.split(",") if origin.strip())
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        frozen=True,
        validate_default=True,
        # A startup error must not print the key or password it refuses.
        hide_input_in_errors=True,
    )

    database_url: str = "sqlite:///./app.db"
    # Only these names: a value such as `prod` must stop startup, not pass for development.
    app_env: Literal["development", "test", "staging", "production"] = "development"

    secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, gt=0)
    refresh_token_expire_days: int = Field(default=7, gt=0)
    refresh_cookie_secure: bool = True
    refresh_cookie_samesite: str = "lax"

    # A Stripe payment page lives 24 hours at most, and stays open a little longer than this.
    order_expire_minutes: int = Field(default=30, gt=0, le=1380)
    low_stock_threshold: int = Field(default=20, ge=1)

    redis_url: str = "memory://"
    cors_origins: Annotated[
        tuple[str, ...],
        NoDecode,
        BeforeValidator(_parse_cors_origins),
    ] = ("http://localhost:3000",)
    forwarded_allow_ips: str = ""

    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = Field(min_length=1)
    minio_secret_key: str = Field(min_length=1)
    minio_bucket: str = "product-images"
    minio_secure: bool = False
    minio_external_url: str = ""

    # Stripe sandbox key (sk_test_...). Empty turns card payment off; COD still works.
    stripe_secret_key: str = ""
    # Signs Stripe's calls to /orders/stripe-webhook. Empty refuses every call.
    stripe_webhook_secret: str = ""
    # Where shoppers open the storefront: Stripe sends them back here after paying.
    storefront_url: str = "http://localhost:3000"

    vton_enabled: bool = True
    # FASHN VTON v1.5 Gradio app: the public Space or your own server running it.
    vton_fashn_url: str = "https://fashn-ai-fashn-vton-1-5.hf.space"
    # Optional Hugging Face token: raises the daily ZeroGPU quota of the public Space.
    vton_hf_token: str = ""
    # Generation time is not capped tightly: first runs download model weights and
    # CPU/low-end GPUs can take many minutes. The stale threshold below must stay
    # above this timeout so the recovery cron never fails a task still running.
    vton_service_timeout_seconds: int = Field(default=3600, gt=0)
    vton_daily_quota: int = Field(default=10, ge=1)
    vton_retention_hours: int = Field(default=24, ge=1)
    vton_queue_name: str = "vton"
    vton_max_attempts: int = Field(default=2, ge=1, le=5)
    vton_stale_processing_minutes: int = Field(default=75, ge=1)
    # Comma-separated cloth types offered to shoppers (upper, lower, overall).
    vton_cloth_types: str = "upper,lower,overall"
    # Serve pre-generated (prewarmed) results by content hash; read-only at runtime.
    vton_result_cache: bool = True

    emails_enabled: bool = True
    emails_console_log: bool = True
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: str = ""
    emails_from_email: str = "noreply@truelook.com"
    emails_from_name: str = "TrueLook E-Commerce"

    @field_validator("app_env", mode="before")
    @classmethod
    def normalize_app_env(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("stripe_secret_key")
    @classmethod
    def validate_stripe_secret_key(cls, value: str, info: ValidationInfo) -> str:
        key = value.strip()
        if key and not key.startswith(("sk_", "rk_")):
            raise ValueError(
                "STRIPE_SECRET_KEY must be the secret key, which starts with sk_test_"
            )
        if "_live_" in key and info.data.get("app_env") != "production":
            raise ValueError(
                "STRIPE_SECRET_KEY is a live key, which charges real cards. "
                "Use a sk_test_ key, or set APP_ENV=production"
            )
        return key

    @field_validator("stripe_webhook_secret")
    @classmethod
    def validate_stripe_webhook_secret(cls, value: str) -> str:
        secret = value.strip()
        if secret and not secret.startswith("whsec_"):
            raise ValueError("STRIPE_WEBHOOK_SECRET must start with whsec_")
        return secret

    @field_validator("storefront_url")
    @classmethod
    def validate_storefront_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise ValueError("STOREFRONT_URL must start with http:// or https://")
        return url

    @field_validator("minio_external_url", mode="before")
    @classmethod
    def derive_minio_external_url(cls, value: Any, info: ValidationInfo) -> str:
        if isinstance(value, str) and value.strip():
            return value
        endpoint = info.data.get("minio_endpoint", "localhost:9000")
        scheme = "https" if info.data.get("minio_secure", False) else "http"
        return f"{scheme}://{endpoint}"

    @field_validator("refresh_cookie_samesite")
    @classmethod
    def validate_refresh_cookie_samesite(cls, value: str) -> str:
        val = value.lower()
        if val not in {"lax", "strict", "none"}:
            raise ValueError(
                "refresh_cookie_samesite must be one of 'lax', 'strict', or 'none'"
            )
        return val

    @model_validator(mode="after")
    def validate_cookie_security(self) -> "Settings":
        if self.refresh_cookie_samesite == "none" and not self.refresh_cookie_secure:
            raise ValueError(
                "refresh_cookie_secure must be True when refresh_cookie_samesite is 'none'"
            )
        return self

    @model_validator(mode="after")
    def validate_vton_timeouts(self) -> "Settings":
        # job_timeout is service timeout + 60s; recovery must not fire before it.
        stale_seconds = self.vton_stale_processing_minutes * 60
        if stale_seconds < self.vton_service_timeout_seconds + 120:
            raise ValueError(
                "vton_stale_processing_minutes must exceed vton_service_timeout_seconds "
                "by at least 2 minutes"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
