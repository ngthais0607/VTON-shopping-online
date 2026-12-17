import logging
from io import BytesIO
from pathlib import PurePosixPath
from typing import BinaryIO
from uuid import uuid4

from PIL import Image, UnidentifiedImageError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, ResourceNotFoundError
from app.features.products import service
from app.features.products.model import Product, ProductImage
from app.features.products.schemas import ProductImageUpdate
from app.integrations.storage import ProductStorage

logger = logging.getLogger(__name__)

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_DIMENSION = 8192
MAX_IMAGE_PIXELS = 16_000_000
VTON_GARMENT_MIN_SIDE = 256
# 3D fitting-room camera slots, identified by (sort_order, kind). Keep in sync with ANGLE_SLOTS
# in frontend/lib/demo-upper/productFit.ts.
_ANGLE_SLOT_KINDS = {
    900: "vton_garment",
    901: "flat_lay",
    902: "catalog",
    903: "catalog",
}

SUPPORTED_IMAGE_FORMATS = {
    "jpeg": {
        "extensions": {".jpeg", ".jpg"},
        "content_types": {"image/jpeg"},
        "canonical_ext": ".jpg",
    },
    "png": {
        "extensions": {".png"},
        "content_types": {"image/png"},
        "canonical_ext": ".png",
    },
    "webp": {
        "extensions": {".webp"},
        "content_types": {"image/webp"},
        "canonical_ext": ".webp",
    },
}


VALID_IMAGE_KINDS = {
    "model_photo",
    "on_model",
    "flat_lay",
    "detail",
    "size_chart",
    "catalog",
    "vton_garment",
}


def sniff_image_type(data: bytes) -> str | None:
    """Detect image type from leading magic bytes.

    Returns 'jpeg', 'png', 'webp', or None.
    """
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def validate_image_content(
    payload: bytes, label: str = "Product image", min_side: int = 0
) -> None:
    """Verify file structure and decode a bounded, static image."""
    try:
        with Image.open(BytesIO(payload), formats=("PNG", "JPEG", "WEBP")) as image:
            width, height = image.size
            if (
                width > MAX_IMAGE_DIMENSION
                or height > MAX_IMAGE_DIMENSION
                or width * height > MAX_IMAGE_PIXELS
            ):
                raise BusinessRuleError(
                    f"{label} must be at most 8192 pixels per side and 16 megapixels",
                    code="image_dimensions_exceeded",
                )
            if min_side and min(width, height) < min_side:
                raise BusinessRuleError(
                    f"{label} must be at least {min_side} pixels on each side",
                    code="image_too_small",
                )
            if getattr(image, "n_frames", 1) != 1:
                raise BusinessRuleError(
                    f"{label} must be a static image",
                    code="invalid_product_image",
                )
            # libjpeg can decode a JPEG missing its mandatory end-of-image marker.
            if image.format == "JPEG" and not payload.endswith(b"\xff\xd9"):
                raise BusinessRuleError(
                    f"{label} JPEG is truncated",
                    code="invalid_product_image",
                )
            image.verify()
        # verify() checks structure; load() also detects corrupt/truncated pixel data.
        with Image.open(BytesIO(payload), formats=("PNG", "JPEG", "WEBP")) as image:
            image.load()
    except Image.DecompressionBombError as error:
        raise BusinessRuleError(
            f"{label} dimensions exceed the allowed limit",
            code="image_dimensions_exceeded",
        ) from error
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        raise BusinessRuleError(
            f"{label} is corrupt or cannot be decoded",
            code="invalid_product_image",
        ) from error


def store_product_image(
    db: Session,
    storage: ProductStorage,
    product_id: int,
    stream: BinaryIO,
    filename: str,
    content_type: str,
    size: int | None = None,
    color_name: str | None = None,
    kind: str = "model_photo",
    is_primary: bool = False,
    sort_order: int | None = None,
) -> ProductImage:
    if kind and kind not in VALID_IMAGE_KINDS:
        raise BusinessRuleError(
            f"Invalid image kind '{kind}'",
            code="invalid_image_kind",
        )

    product = service.get_product(db, product_id, is_admin=True)

    if size is not None and size > MAX_IMAGE_SIZE_BYTES:
        raise BusinessRuleError(
            "Product image must not exceed 5MB",
            code="image_too_large",
        )

    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()

    # Bounded read to prevent reading excessive data into RAM
    payload = stream.read(MAX_IMAGE_SIZE_BYTES + 1)

    if len(payload) == 0:
        raise BusinessRuleError(
            "Product image file cannot be empty",
            code="invalid_product_image",
        )

    if len(payload) > MAX_IMAGE_SIZE_BYTES:
        raise BusinessRuleError(
            "Product image must not exceed 5MB",
            code="image_too_large",
        )

    sniffed_type = sniff_image_type(payload[:16])
    if not sniffed_type or sniffed_type not in SUPPORTED_IMAGE_FORMATS:
        raise BusinessRuleError(
            "Product image must be a PNG, JPEG, or WebP file",
            code="invalid_product_image",
        )

    spec = SUPPORTED_IMAGE_FORMATS[sniffed_type]
    if (
        extension not in spec["extensions"]
        or content_type.lower() not in spec["content_types"]
    ):
        raise BusinessRuleError(
            "Product image must be a PNG, JPEG, or WebP file",
            code="invalid_product_image",
        )

    validate_image_content(
        payload,
        min_side=VTON_GARMENT_MIN_SIDE if kind == "vton_garment" else 0,
    )

    canonical_ext = spec["canonical_ext"]
    image_id = str(uuid4())
    object_name = f"products/{image_id}{canonical_ext}"
    public_url = storage.public_url(object_name)
    storage.put(object_name, BytesIO(payload), content_type)

    if is_primary:
        db.query(ProductImage).filter(ProductImage.product_id == product.id).update(
            {ProductImage.is_primary: False}
        )
    if sort_order is None:
        # Keep upload order: a new image goes after the existing ones.
        last = (
            db.query(func.max(ProductImage.sort_order))
            .filter(ProductImage.product_id == product.id)
            .scalar()
        )
        sort_order = 0 if last is None else last + 1

    image = ProductImage(
        id=image_id,
        product_id=product.id,
        object_name=object_name,
        color_name=color_name,
        kind=kind or "model_photo",
        is_primary=is_primary,
        sort_order=sort_order,
    )
    image.url = public_url
    try:
        db.add(image)
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception(
                "Failed to roll back product image metadata",
                extra={"object_name": object_name},
            )
        try:
            storage.delete(object_name)
        except Exception:
            logger.exception(
                "Failed to compensate product image upload",
                extra={"object_name": object_name},
            )
        raise

    return image


def upload_product_image(
    db: Session,
    storage: ProductStorage,
    product_id: int,
    stream: BinaryIO,
    filename: str,
    content_type: str,
    color_name: str | None = None,
    kind: str = "model_photo",
    is_primary: bool = False,
    sort_order: int | None = None,
) -> ProductImage:
    return store_product_image(
        db,
        storage,
        product_id,
        stream,
        filename,
        content_type,
        color_name=color_name,
        kind=kind,
        is_primary=is_primary,
        sort_order=sort_order,
    )


def update_product_image(
    db: Session,
    product_id: int,
    image_id: str,
    command: ProductImageUpdate,
) -> ProductImage:
    """Change an image's colour tag and/or make it the cover."""
    service.get_product(db, product_id, is_admin=True)
    # Serialise cover changes per product so two requests cannot leave two covers.
    db.query(Product.id).filter(Product.id == product_id).with_for_update().first()
    image = (
        db.query(ProductImage)
        .filter(ProductImage.id == image_id, ProductImage.product_id == product_id)
        .with_for_update()
        .first()
    )
    if image is None:
        raise ResourceNotFoundError(
            f"Image {image_id} was not found",
            code="image_not_found",
        )
    sent = command.model_fields_set
    if "color_name" in sent:
        image.color_name = command.color_name
    if "is_primary" in sent and command.is_primary is not None:
        if command.is_primary:
            db.query(ProductImage).filter(
                ProductImage.product_id == product_id, ProductImage.id != image_id
            ).update({ProductImage.is_primary: False})
            image.is_primary = True
        elif image.is_primary:
            raise BusinessRuleError(
                "Choose another image as the cover instead of unsetting this one",
                code="cover_required",
            )
    db.commit()
    db.refresh(image)
    return image


def reorder_product_images(
    db: Session, product_id: int, image_ids: list[str]
) -> list[ProductImage]:
    """Store the given order; the list must name every image of the product once."""
    service.get_product(db, product_id, is_admin=True)
    db.query(Product.id).filter(Product.id == product_id).with_for_update().first()
    existing = {
        image.id: image
        for image in db.query(ProductImage)
        .filter(ProductImage.product_id == product_id)
        .with_for_update()
        .all()
    }
    if len(image_ids) != len(set(image_ids)) or set(image_ids) != set(existing):
        raise BusinessRuleError(
            "The order must list every image of the product exactly once",
            code="invalid_image_order",
        )

    def in_slot(image: ProductImage) -> bool:
        return _ANGLE_SLOT_KINDS.get(image.sort_order) == image.kind

    # The cover is the first gallery photo; a garment-only fitting-room slot photo is cover only
    # when the product has nothing else.
    cover_id = next((i for i in image_ids if not in_slot(existing[i])), image_ids[0])
    for position, image_id in enumerate(image_ids):
        image = existing[image_id]
        image.is_primary = image_id == cover_id
        # Explicit fitting-room slots use these positions to identify their camera.
        if not in_slot(image):
            image.sort_order = position
    db.commit()
    return sorted(
        existing.values(),
        key=lambda image: (not image.is_primary, image.sort_order, image.id),
    )


def delete_product_image(
    db: Session,
    storage: ProductStorage,
    product_id: int,
    image_id: str,
) -> None:
    service.get_product(db, product_id, is_admin=True)
    image = (
        db.query(ProductImage)
        .filter(
            ProductImage.id == image_id,
            ProductImage.product_id == product_id,
        )
        .first()
    )
    if image is None:
        raise ResourceNotFoundError(
            f"Image {image_id} was not found",
            code="image_not_found",
        )
    object_name = image.object_name
    db.delete(image)
    db.commit()
    try:
        storage.delete(object_name)
    except Exception:
        logger.exception(
            "Image object cleanup failed after metadata deletion: %s", object_name
        )
