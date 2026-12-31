"""Log output shared by the API and both workers.

uvicorn and arq set up only their own loggers, so without this the `app` loggers print
nothing below a warning, and warnings come without time, level or module.
"""

import logging
from contextvars import ContextVar

# "-" outside a request, for example in a worker.
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def _add_request_id(record: logging.LogRecord) -> bool:
    record.request_id = request_id_var.get()
    return True


_handler = logging.StreamHandler()
_handler.addFilter(_add_request_id)
_handler.setFormatter(
    logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
)


def configure_logging() -> None:
    logger = logging.getLogger("app")
    logger.addHandler(_handler)  # always the same object, so a second call adds nothing
    logger.setLevel(logging.INFO)
