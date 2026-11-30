"""Secure image storage and quality checks.

- File type is detected from the file's actual bytes (Pillow), never from the extension.
- Files are stored as <UPLOAD_DIR>/<analysis_id>/<uuid>.<ext>; the user's filename is never
  part of the path, which prevents path traversal.
- UPLOAD_DIR must live outside any public/static directory; files are only served through an
  authenticated endpoint.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image as PILImage
from PIL import UnidentifiedImageError

from app.core.config import settings
from app.core.errors import APIError

# Pillow format -> (mime type, extension)
ALLOWED_FORMATS = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "TIFF": ("image/tiff", "tif"),
}
MIN_SIDE_PX = 64  # single-cell crops (e.g. Herlev) can be ~100 px
MAX_PIXELS = 80_000_000  # guard against decompression bombs
BLUR_THRESHOLD = 60.0  # variance of Laplacian below this = likely blurry
DARK_THRESHOLD = 40.0
BRIGHT_THRESHOLD = 235.0


@dataclass
class StoredImage:
    stored_path: str
    mime_type: str
    size_bytes: int
    sha256: str
    width: int
    height: int
    quality: dict
    warnings: list[str]


def upload_root() -> Path:
    root = Path(settings.UPLOAD_DIR).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_stored(relative_path: str) -> Path:
    """Turn a stored relative path back into an absolute path, refusing anything outside UPLOAD_DIR."""
    root = upload_root()
    path = (root / relative_path).resolve()
    if root not in path.parents:
        raise APIError(400, "Invalid file path")
    return path


def assess_quality(rgb: np.ndarray) -> tuple[dict, list[str]]:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Measure on a bounded-size copy so huge images don't dominate the score.
    scale = 1024 / max(gray.shape)
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(gray.mean())
    contrast = float(gray.std())
    warnings = []
    if blur < BLUR_THRESHOLD:
        warnings.append("Image appears blurry or out of focus; results may be unreliable.")
    if brightness < DARK_THRESHOLD:
        warnings.append("Image is very dark; check illumination.")
    elif brightness > BRIGHT_THRESHOLD:
        warnings.append("Image is overexposed; check illumination.")
    if contrast < 15:
        warnings.append("Image has very low contrast.")
    # Simple 0-100 score: mostly sharpness, penalised for exposure problems.
    exposure_ok = DARK_THRESHOLD <= brightness <= BRIGHT_THRESHOLD
    score = min(blur / (BLUR_THRESHOLD * 3), 1.0) * 70 + (30 if exposure_ok else 10)
    quality = {
        "blur_variance": round(blur, 2),
        "brightness": round(brightness, 2),
        "contrast": round(contrast, 2),
        "score": round(score, 1),
        "acceptable": not warnings,
    }
    return quality, warnings


def _open_checked(data: bytes) -> tuple[str, np.ndarray]:
    """Size, content-type and pixel-limit checks shared by uploads and stateless prediction."""
    if not data:
        raise APIError(400, "Uploaded file is empty")
    if len(data) > settings.max_upload_bytes:
        raise APIError(413, f"File exceeds the {settings.MAX_UPLOAD_MB} MB limit")
    PILImage.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with PILImage.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()  # detects truncated/corrupt files
        with PILImage.open(io.BytesIO(data)) as img:
            img.load()
            rgb = np.array(img.convert("RGB"))
    except (UnidentifiedImageError, OSError, SyntaxError, PILImage.DecompressionBombError) as exc:
        raise APIError(415, "File is not a valid image. Allowed types: JPEG, PNG, TIFF.") from exc

    if fmt not in ALLOWED_FORMATS:
        raise APIError(415, f"Unsupported image format '{fmt}'. Allowed types: JPEG, PNG, TIFF.")
    height, width = rgb.shape[:2]
    if min(width, height) < MIN_SIDE_PX:
        raise APIError(422, f"Image is too small ({width}x{height}); minimum side is {MIN_SIDE_PX}px")
    return fmt, rgb


def validate_image_bytes(data: bytes) -> io.BytesIO:
    _open_checked(data)
    return io.BytesIO(data)


def save_upload(data: bytes, analysis_id: int) -> StoredImage:
    fmt, rgb = _open_checked(data)
    height, width = rgb.shape[:2]
    mime, ext = ALLOWED_FORMATS[fmt]
    relative = f"{analysis_id}/{uuid.uuid4().hex}.{ext}"
    target = upload_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)

    quality, warnings = assess_quality(rgb)
    return StoredImage(
        stored_path=relative,
        mime_type=mime,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        width=int(width),
        height=int(height),
        quality=quality,
        warnings=warnings,
    )
