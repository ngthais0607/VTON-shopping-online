"""Refuse oversized request bodies before they are parsed.

FastAPI reads the whole body, and writes uploads to temporary files, before it checks who
is calling. The per-image limits in the features come later still.
"""

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from starlette.types import Receive, Scope, Send

from app.core.errors import ErrorResponse

# The largest upload is one 5 MB image, plus its form fields.
MAX_REQUEST_MB = 6


def _too_large() -> JSONResponse:
    error = ErrorResponse(
        code="request_too_large",
        message=f"Request body must not exceed {MAX_REQUEST_MB} MB",
    )
    return JSONResponse(status_code=413, content=error.model_dump(mode="json"))


async def handle_request_too_large(_request: Request, _exc: Exception) -> JSONResponse:
    return _too_large()


class RequestSizeLimitMiddleware(RequestBodyLimitMiddleware):
    """Starlette's limit, answering in this API's error format.

    Starlette counts a body as it arrives, and its 413 goes to `handle_request_too_large`.
    When the length is declared it would answer in plain text, so that case ends here.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            declared = Headers(scope=scope).get("content-length", "")
            if declared.isdecimal() and int(declared) > self.max_body_size:
                await _too_large()(scope, receive, send)
                return
        await super().__call__(scope, receive, send)
