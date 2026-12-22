import re
from base64 import b64decode
from binascii import Error as Base64Error
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid5

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.orm import Session

from .document_storage import document_storage_enabled, open_document, store_document
from .feed_models import FeedImage
from .guardrails import require_blob_capacity

MAX_IMAGE_UPLOAD = 4 * 1024**2
MAX_IMAGE_BASE64 = 4 * ((MAX_IMAGE_UPLOAD + 2) // 3)
MAX_STORED_IMAGE = 8 * 1024**2
MAX_IMAGE_SIDE = 4096
IMAGE_PATH = re.compile(r"/api/feed-items/([0-9a-f-]{36})/images/([0-9a-f-]{36})")


def article_image_path(item_id: UUID, image_id: UUID) -> str:
    return f"/api/feed-items/{item_id}/images/{image_id}"


def attached_image_id(url: str, item_id: UUID) -> UUID | None:
    match = IMAGE_PATH.fullmatch(url)
    if match and match[1] == str(item_id):
        image_id = UUID(match[2])
        if str(image_id) == match[2]:
            return image_id
    return None


def decode_image(data_base64: str) -> bytes:
    if len(data_base64) > MAX_IMAGE_BASE64:
        raise ValueError("Image uploads can be up to 4 MiB.")
    try:
        data = b64decode(data_base64, validate=True)
    except (ValueError, Base64Error):
        raise ValueError("Send standard base64 image data without a data URL prefix.") from None
    if len(data) > MAX_IMAGE_UPLOAD:
        raise ValueError("Image uploads can be up to 4 MiB.")
    return data


def normalize_image(data: bytes) -> BytesIO:
    output = BytesIO()
    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as original:
            if max(original.size) > MAX_IMAGE_SIDE or getattr(original, "is_animated", False):
                raise ValueError("Choose a still image up to 4096 pixels on each side.")
            # Decode pixels and discard source metadata and any appended file data.
            with ImageOps.exif_transpose(original) as upright:
                mode = "RGBA" if "A" in upright.getbands() or "transparency" in upright.info else "RGB"
                with upright.convert(mode) as clean:
                    clean.info.clear()
                    clean.save(output, format="PNG")
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("Choose a valid PNG, JPEG, or WebP image.") from None
    if output.tell() > MAX_STORED_IMAGE:
        raise ValueError("The processed image exceeds 8 MiB. Reduce its dimensions and try again.")
    output.seek(0)
    return output


def save_feed_image(db: Session, account: str, source_id: UUID, data: bytes, *, stored: list[UUID] | None = None) -> tuple[FeedImage, bool]:
    # Callers serialize writes for a source. A retry of the same upload also reuses its object key.
    image_id = uuid5(source_id, sha256(data).hexdigest())
    existing = db.get(FeedImage, image_id)
    if existing is not None:
        return existing, False
    if not document_storage_enabled():
        raise HTTPException(503, "Private storage is unavailable on this server.")
    with normalize_image(data) as stream:
        image = FeedImage(id=image_id, source_id=source_id, size=stream.getbuffer().nbytes)
        require_blob_capacity(db, account, image.size)
        if stored is not None:
            stored.append(image_id)
        store_document(image_id, stream, image.size)
    db.add(image)
    db.flush()
    return image, True


def feed_image_ids(db: Session, source_ids):
    return db.scalars(select(FeedImage.id).where(FeedImage.source_id.in_(source_ids)))


def open_feed_image(image: FeedImage) -> StreamingResponse:
    try:
        stream = open_document(image.id)
    except FileNotFoundError:
        raise HTTPException(404, "Image not found.") from None
    except ClientError as error:
        if error.response["Error"]["Code"] in {"NoSuchKey", "NotFound", "404"}:
            raise HTTPException(404, "Image not found.") from None
        raise HTTPException(503, "Could not read the image from private storage.") from None
    except (BotoCoreError, OSError):
        raise HTTPException(503, "Could not read the image from private storage.") from None

    def chunks():
        with stream:
            while chunk := stream.read(1024 * 1024):
                yield chunk

    return StreamingResponse(chunks(), media_type="image/png", headers={
        "Cache-Control": "private, no-store", "Content-Length": str(image.size),
        "Content-Security-Policy": "sandbox; default-src 'none'", "Cross-Origin-Resource-Policy": "same-origin",
        "X-Content-Type-Options": "nosniff",
    })
