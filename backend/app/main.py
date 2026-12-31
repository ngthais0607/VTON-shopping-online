import re
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import Settings, get_settings
from app.core.errors import COMMON_ERROR_RESPONSES, register_error_handlers
from app.core.log_config import configure_logging, request_id_var
from app.core.rate_limiter import limiter
from app.core.request_limits import (
    MAX_REQUEST_MB,
    RequestSizeLimitMiddleware,
    handle_request_too_large,
)
from app.features.categories.router import router as categories_router
from app.features.dashboard.router import router as dashboard_router
from app.features.health.router import router as health_router
from app.features.orders.router import router as order_router
from app.features.products.router import router as product_router
from app.features.products.variant_router import router as variant_router
from app.features.users.router import router as user_router
from app.features.vton.router import router as vton_router
from app.integrations.queue import ArqTaskQueue, create_task_queue
from app.integrations.storage import MinioProductStorage
from app.integrations.stripe_checkout import StripeGateway

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Echoed into logs and response headers, so accept only a short, plain token.
        incoming = request.headers.get("X-Request-ID", "")
        request_id = (
            incoming if _REQUEST_ID_RE.fullmatch(incoming) else str(uuid.uuid4())
        )
        request.state.request_id = request_id
        # Not reset: the handler for unexpected errors logs after this middleware ends.
        request_id_var.set(request_id)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    try:
        application.state.product_storage.ensure_bucket()
        yield
    finally:
        queue = application.state.task_queue
        if isinstance(queue, ArqTaskQueue):
            await queue.aclose()


def create_app(settings: Settings | None = None) -> FastAPI:
    configure_logging()
    application_settings = settings or get_settings()
    application = FastAPI(
        title="TrueLook E-Commerce Platform",
        lifespan=lifespan,
        responses=COMMON_ERROR_RESPONSES,
    )

    application.state.settings = application_settings
    application.state.product_storage = MinioProductStorage(application_settings)
    application.state.task_queue = create_task_queue(application_settings.redis_url)
    application.state.payment_gateway = StripeGateway(application_settings)
    application.state.limiter = limiter
    application.add_exception_handler(
        RateLimitExceeded,
        _rate_limit_exceeded_handler,
    )
    application.add_exception_handler(413, handle_request_too_large)
    register_error_handlers(application)

    # The last one added runs first: a refused body still gets its request id and CORS
    # headers, without which the browser could not read the error.
    application.add_middleware(
        RequestSizeLimitMiddleware, max_body_size=MAX_REQUEST_MB * 1024 * 1024
    )
    application.add_middleware(RequestIDMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=application_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Request-ID",
        ],
    )

    application.include_router(health_router)
    application.include_router(product_router)
    application.include_router(variant_router)
    application.include_router(user_router)
    application.include_router(categories_router)
    application.include_router(order_router)
    application.include_router(dashboard_router)
    application.include_router(vton_router)

    @application.get("/")
    def root() -> dict[str, str]:
        return {"message": "AI-VTON API is running"}

    return application


app = create_app()
