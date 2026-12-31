"""Virtual try-on with FASHN VTON v1.5 (Apache-2.0).

The model runs in a Gradio app: by default the public Hugging Face Space, or any
machine serving the same app (``VTON_FASHN_URL``). Photos leave this server.
"""

import asyncio
import hashlib
import json
import logging
from io import BytesIO
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps

from app.core.config import Settings
from app.integrations.storage import ProductStorage

logger = logging.getLogger(__name__)

ENGINE_NAME = "fashn-v1.5"
_CATEGORIES = {"upper": "tops", "lower": "bottoms", "overall": "one-pieces"}
# Arguments of the app's /try_on endpoint after the two images and the category.
_TIMESTEPS = 20  # FASHN's "fast" setting
# The model shrinks its inputs to fit this square, so sending more is wasted upload.
_MAX_SIDE = 864
_GUIDANCE = 1.5
_SEED = 42
# Mask the old clothing first: unmasked, shirt hems merged into the jeans.
_SEGMENTATION_FREE = False


class VtonEngineError(Exception):
    def __init__(self, message: str, *, code: str, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class VtonEngine(Protocol):
    name: str

    async def run(
        self,
        person: bytes,
        garment: bytes,
        cloth_type: str,
        garment_photo_type: str = "flat-lay",
    ) -> bytes:
        """``garment_photo_type`` is "model" when someone is wearing the garment."""
        ...


class FashnVtonEngine:
    name = ENGINE_NAME

    def __init__(
        self,
        base_url: str,
        *,
        token: str = "",
        timeout: float = 3600.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = {"x-hf-authorization": f"Bearer {token}"} if token else {}
        self._timeout = timeout
        self._transport = transport

    async def run(
        self,
        person: bytes,
        garment: bytes,
        cloth_type: str,
        garment_photo_type: str = "flat-lay",
    ) -> bytes:
        category = _CATEGORIES.get(cloth_type)
        if category is None:
            raise _invalid(f"Unsupported cloth type '{cloth_type}'")
        images = [
            await asyncio.to_thread(_as_png, person),
            await asyncio.to_thread(_as_png, garment),
        ]
        try:
            async with asyncio.timeout(self._timeout):
                output = await self._generate(images, category, garment_photo_type)
            return await asyncio.to_thread(_as_png, output)
        except (TimeoutError, httpx.TimeoutException) as error:
            raise VtonEngineError(
                "FASHN did not answer in time", code="engine_timeout", retryable=True
            ) from error
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 429:
                raise _rate_limited() from error
            raise _failed(
                f"FASHN returned HTTP {error.response.status_code}"
            ) from error
        except (httpx.HTTPError, ValueError, LookupError, TypeError) as error:
            raise _failed(f"FASHN call failed: {error.__class__.__name__}") from error
        except VtonEngineError as error:
            if error.code == "invalid_input":  # the app returned a broken image
                raise _failed("FASHN returned an unreadable image") from error
            raise

    async def _generate(
        self, images: list[bytes], category: str, garment_photo_type: str
    ) -> bytes:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            headers=self._headers,
            timeout=httpx.Timeout(30.0, read=120.0, write=120.0),
            transport=self._transport,
        ) as client:
            upload = await client.post(
                "/gradio_api/upload",
                files=[
                    ("files", ("person.png", images[0], "image/png")),
                    ("files", ("garment.png", images[1], "image/png")),
                ],
            )
            upload.raise_for_status()
            person_path, garment_path = upload.json()
            call = await client.post(
                "/gradio_api/call/try_on",
                json={
                    "data": [
                        _file_data(person_path),
                        _file_data(garment_path),
                        category,
                        garment_photo_type,
                        _TIMESTEPS,
                        _GUIDANCE,
                        _SEED,
                        _SEGMENTATION_FREE,
                    ]
                },
            )
            call.raise_for_status()
            result = await self._wait(client, call.json()["event_id"])
            download = await client.get(self._result_url(result))
            download.raise_for_status()
            return download.content

    async def _wait(self, client: httpx.AsyncClient, event_id: str) -> dict:
        """Read the event stream until the app reports success or failure."""
        event = ""
        async with client.stream(
            "GET", f"/gradio_api/call/try_on/{event_id}"
        ) as stream:
            stream.raise_for_status()
            async for line in stream.aiter_lines():
                if line.startswith("event:"):
                    event = line[len("event:") :].strip()
                elif line.startswith("data:"):
                    if event == "complete":
                        return json.loads(line[len("data:") :])[0]
                    if event == "error":
                        # Gradio also emits "data: null" without a cause.
                        # Never log raw provider content or infer quota from null.
                        detail = line[len("data:") :].casefold()
                        if "zerogpu" in detail and any(
                            message in detail
                            for message in ("quota exceeded", "exceeded your gpu quota")
                        ):
                            raise _rate_limited()
                        logger.warning("FASHN reported a generation error")
                        raise _failed("FASHN could not generate the picture")
        raise _failed("FASHN closed the stream without a result")

    def _result_url(self, result: dict) -> str:
        """Never follow a result link to another host (SSRF)."""
        url = result.get("url")
        if url and urlsplit(url).netloc == urlsplit(self.base_url).netloc:
            return url
        return f"/gradio_api/file={result['path']}"


def _file_data(path: str) -> dict:
    return {"path": path, "meta": {"_type": "gradio.FileData"}}


def _invalid(message: str) -> VtonEngineError:
    return VtonEngineError(message, code="invalid_input", retryable=False)


def _failed(message: str) -> VtonEngineError:
    return VtonEngineError(message, code="engine_error", retryable=True)


def _rate_limited() -> VtonEngineError:
    # A queue retry would upload both photos again during the provider's limit.
    return VtonEngineError(
        "FASHN request limit reached", code="engine_rate_limited", retryable=False
    )


def _as_png(data: bytes) -> bytes:
    """Upright RGB PNG; transparent pixels become white, not black."""
    try:
        image = ImageOps.exif_transpose(Image.open(BytesIO(data)))
        rgba = image.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        canvas.thumbnail((_MAX_SIDE, _MAX_SIDE), Image.Resampling.LANCZOS)
    except Exception as error:  # any decode failure is permanent
        raise _invalid("Input image could not be decoded") from error
    out = BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def cache_key(
    person: bytes,
    garment: bytes,
    cloth_type: str,
    engine: str,
    garment_photo_type: str = "flat-lay",
) -> str:
    """Engine is part of the key: a mock result must never pass as a real one."""
    digest = hashlib.sha256()
    parts = [person, garment, cloth_type.encode(), engine.encode()]
    if garment_photo_type != "flat-lay":  # keeps already generated keys valid
        parts.append(garment_photo_type.encode())
    for part in parts:
        digest.update(hashlib.sha256(part).digest())
    return f"vton/cache/{digest.hexdigest()}.png"


class CachedVtonEngine:
    """Serves pre-generated results (demo pairs) so they work offline and instantly.

    Lookup is by content hash of (person, garment, cloth_type, engine). Only ``write=True``
    (the prewarm script) stores results: shoppers' photos are never cached.
    """

    def __init__(self, inner: VtonEngine, storage: ProductStorage, *, write=False):
        self._inner = inner
        self._storage = storage
        self._write = write
        self.name = inner.name

    async def run(
        self,
        person: bytes,
        garment: bytes,
        cloth_type: str,
        garment_photo_type: str = "flat-lay",
    ) -> bytes:
        key = cache_key(person, garment, cloth_type, self.name, garment_photo_type)
        try:
            hit = await asyncio.to_thread(self._storage.get, key)
        except Exception:  # missing object or storage hiccup: just compute
            hit = None
        if hit:
            logger.info("VTON cache hit key=%s", key)
            return hit
        output = await self._inner.run(person, garment, cloth_type, garment_photo_type)
        if self._write:
            await asyncio.to_thread(
                self._storage.put, key, BytesIO(output), "image/png"
            )
        return output


def create_vton_engine(settings: Settings) -> VtonEngine:
    return FashnVtonEngine(
        settings.vton_fashn_url,
        token=settings.vton_hf_token,
        timeout=settings.vton_service_timeout_seconds,
    )
