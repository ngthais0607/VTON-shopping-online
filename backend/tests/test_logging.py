"""What an operator reads in the logs of the API and of the two workers.

Each check runs a separate process, set up the way uvicorn or arq sets it up: pytest
installs log handlers of its own, which would hide a missing one here.
"""

import re
import subprocess
import sys

import pytest

TIME = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}"

API_PROCESS = """
import logging
import logging.config

from uvicorn.config import LOGGING_CONFIG

logging.config.dictConfig(LOGGING_CONFIG)  # uvicorn does this before it imports the app

from fastapi.testclient import TestClient

from app.main import create_app

application = create_app()


@application.get("/boom")
def boom():
    logging.getLogger("app.features.orders.service").info("order placed id=%s", 7)
    raise RuntimeError("database went away")


client = TestClient(application, raise_server_exceptions=False)
response = client.get("/boom", headers={"X-Request-ID": "trace-boom-1"})
print(response.status_code, response.headers.get("X-Request-ID"))
"""

WORKER_PROCESS = """
import importlib
import logging
import logging.config

from arq.logs import default_log_config

importlib.import_module("{module}")
logging.config.dictConfig(default_log_config(verbose=False))  # arq does this afterwards
logging.getLogger("app.jobs.emails").info("job finished count=%s", 3)
"""


def _run(code: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    return result


@pytest.fixture(scope="module")
def failed_request():
    return _run(API_PROCESS)


def _lines(output: str, pattern: str) -> list[str]:
    return re.findall(rf"^{TIME} {pattern}$", output, flags=re.MULTILINE)


def test_api_info_line_has_time_level_module_and_request_id(failed_request):
    pattern = r"INFO app\.features\.orders\.service \[trace-boom-1\] order placed id=7"
    assert len(_lines(failed_request.stderr, pattern)) == 1, failed_request.stderr


def test_unexpected_error_is_logged_once_with_its_request_id(failed_request):
    pattern = r"ERROR app\.core\.errors \[trace-boom-1\] Unhandled application error"
    assert len(_lines(failed_request.stderr, pattern)) == 1, failed_request.stderr
    assert "RuntimeError: database went away" in failed_request.stderr


def test_500_response_carries_the_id_to_look_up_in_the_logs(failed_request):
    assert failed_request.stdout.strip() == "500 trace-boom-1"


@pytest.mark.parametrize("module", ["app.worker", "app.vton_worker"])
def test_worker_info_line_has_time_level_and_module(module):
    output = _run(WORKER_PROCESS.format(module=module)).stderr
    pattern = r"INFO app\.jobs\.emails \[-\] job finished count=3"
    assert len(_lines(output, pattern)) == 1, output
