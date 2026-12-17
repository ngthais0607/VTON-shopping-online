"""Stand-in for the try-on engine: returns a picture without calling anything."""

from io import BytesIO

from PIL import Image


class FakeVtonEngine:
    name = "fake"

    async def run(
        self,
        person: bytes,
        garment: bytes,
        cloth_type: str,
        garment_photo_type: str = "flat-lay",
    ) -> bytes:
        out = BytesIO()
        Image.new("RGB", (768, 1024), (90, 100, 110)).save(out, format="PNG")
        return out.getvalue()
