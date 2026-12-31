"""FASHN VTON v1.5 engine: talks to the Gradio app over its HTTP API."""

import asyncio
import json
from io import BytesIO

import httpx
import pytest
from PIL import Image

from app.core.config import Settings
from app.features.vton.model import VtonTask
from app.integrations.vton_engine import (
    ENGINE_NAME,
    FashnVtonEngine,
    VtonEngineError,
    create_vton_engine,
)

BASE = "https://space.example.test"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def image_bytes(mode="RGB", size=(96, 128), color=(10, 120, 200), fmt="PNG") -> bytes:
    out = BytesIO()
    Image.new(mode, size, color).save(out, format=fmt)
    return out.getvalue()


class FakeSpace:
    """Answers the four requests of one Gradio call."""

    def __init__(self, *, events=None, upload_status=200, result_url=None):
        self.requests: list[httpx.Request] = []
        self.upload_status = upload_status
        result = {"path": "/tmp/out.webp", "url": result_url}
        self.events = events or (
            "event: heartbeat\ndata: null\n\n"
            f"event: complete\ndata: {json.dumps([result])}\n\n"
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/gradio_api/upload":
            return httpx.Response(self.upload_status, json=["/tmp/p.png", "/tmp/g.png"])
        if path == "/gradio_api/call/try_on":
            return httpx.Response(200, json={"event_id": "abc"})
        if path == "/gradio_api/call/try_on/abc":
            return httpx.Response(200, text=self.events)
        return httpx.Response(200, content=image_bytes(size=(576, 768), fmt="WEBP"))

    def sent_data(self) -> list:
        return json.loads(self.requests[1].content)["data"]


def run(space, cloth_type="upper", *, person=None, garment=None, token=""):
    engine = FashnVtonEngine(BASE, token=token, transport=httpx.MockTransport(space))
    return asyncio.run(
        engine.run(person or image_bytes(), garment or image_bytes(), cloth_type)
    )


def test_returns_the_generated_picture_as_png():
    space = FakeSpace()

    output = run(space)

    assert output.startswith(PNG_MAGIC)
    assert Image.open(BytesIO(output)).size == (576, 768)
    data = space.sent_data()
    assert data[0] == {"path": "/tmp/p.png", "meta": {"_type": "gradio.FileData"}}
    assert data[1]["path"] == "/tmp/g.png"
    assert data[2:] == ["tops", "flat-lay", 20, 1.5, 42, False]


@pytest.mark.parametrize(
    ("cloth_type", "category"),
    [("upper", "tops"), ("lower", "bottoms"), ("overall", "one-pieces")],
)
def test_cloth_type_becomes_the_fashn_category(cloth_type, category):
    space = FakeSpace()

    run(space, cloth_type)

    assert space.sent_data()[2] == category


def test_token_is_sent_only_when_configured():
    anonymous, signed = FakeSpace(), FakeSpace()

    run(anonymous)
    run(signed, token="hf_example")

    assert "x-hf-authorization" not in anonymous.requests[0].headers
    assert all(
        r.headers["x-hf-authorization"] == "Bearer hf_example" for r in signed.requests
    )


def test_transparent_garment_is_flattened_on_white():
    space = FakeSpace()

    run(space, garment=image_bytes("RGBA", color=(0, 0, 0, 0)))

    garment_part = space.requests[0].content.split(PNG_MAGIC)[2]
    sent = Image.open(BytesIO(PNG_MAGIC + garment_part))
    assert sent.mode == "RGB"
    assert sent.getpixel((5, 5)) == (255, 255, 255)


def test_unreadable_photo_is_a_permanent_error_and_nothing_is_sent():
    space = FakeSpace()

    with pytest.raises(VtonEngineError) as info:
        run(space, person=b"not an image")

    assert info.value.code == "invalid_input" and not info.value.retryable
    assert space.requests == []


@pytest.mark.parametrize(
    "space",
    [
        FakeSpace(events="event: error\ndata: null\n\n"),
        FakeSpace(events="event: heartbeat\ndata: null\n\n"),
        FakeSpace(upload_status=503),
    ],
    ids=["app-error", "stream-without-result", "http-503"],
)
def test_failed_generation_can_be_retried(space):
    with pytest.raises(VtonEngineError) as info:
        run(space)

    assert info.value.code == "engine_error" and info.value.retryable


def test_provider_timeout_is_distinct_from_a_generation_error():
    def slow_space(request):
        raise httpx.ReadTimeout("waiting for provider", request=request)

    with pytest.raises(VtonEngineError) as info:
        run(slow_space)
    assert info.value.code == "engine_timeout" and info.value.retryable


@pytest.mark.parametrize(
    "space",
    [
        FakeSpace(upload_status=429),
        FakeSpace(events='event: error\ndata: "ZeroGPU quota exceeded (test)"\n\n'),
    ],
    ids=["rate-limited", "gpu-quota"],
)
def test_explicit_provider_limit_does_not_resubmit_photos(space, caplog):
    with pytest.raises(VtonEngineError) as info:
        run(space)
    assert info.value.code == "engine_rate_limited"
    assert not info.value.retryable
    assert "ZeroGPU quota exceeded (test)" not in caplog.text


def test_unknown_provider_error_is_retryable_without_logging_provider_data(caplog):
    space = FakeSpace(events='event: error\ndata: "private sample metadata"\n\n')
    with pytest.raises(VtonEngineError) as info:
        run(space)
    assert info.value.code == "engine_error" and info.value.retryable
    assert "private sample metadata" not in caplog.text


def test_result_is_only_downloaded_from_the_configured_host():
    space = FakeSpace(result_url="http://169.254.169.254/latest/meta-data")

    run(space)

    assert {r.url.host for r in space.requests} == {"space.example.test"}


def test_settings_choose_the_space():
    engine = create_vton_engine(Settings(vton_fashn_url=BASE + "/"))

    assert isinstance(engine, FashnVtonEngine)
    assert engine.base_url == BASE


def test_default_space_is_fashn_v15_and_the_name_fits_the_column():
    assert "fashn-vton-1-5" in Settings.model_fields["vton_fashn_url"].default
    assert len(ENGINE_NAME) <= VtonTask.__table__.c.engine.type.length


@pytest.mark.parametrize(
    ("size", "sent_size"),
    [((1500, 2000), (648, 864)), ((96, 128), (96, 128))],
    ids=["large-is-shrunk", "small-is-kept"],
)
def test_images_are_sent_no_larger_than_the_model_reads(size, sent_size):
    space = FakeSpace()

    run(space, person=image_bytes(size=size, fmt="JPEG"))

    person_part = space.requests[0].content.split(PNG_MAGIC)[1]
    assert Image.open(BytesIO(PNG_MAGIC + person_part)).size == sent_size


def test_photo_of_someone_wearing_the_garment_is_declared_to_the_model():
    space = FakeSpace()
    engine = FashnVtonEngine(BASE, transport=httpx.MockTransport(space))

    asyncio.run(engine.run(image_bytes(), image_bytes(), "upper", "model"))

    assert space.sent_data()[3] == "model"
