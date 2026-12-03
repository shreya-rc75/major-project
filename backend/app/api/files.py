"""Authenticated access to stored images (never served as public static files)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.errors import APIError
from app.database import get_db
from app.deps import audit, get_current_user
from app.models import Analysis, Image, User
from app.services.storage import resolve_stored

router = APIRouter(prefix="/files", tags=["files"])


@router.get("/images/{image_id}")
def get_image(image_id: int, request: Request, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    image = db.get(Image, image_id)
    analysis = db.get(Analysis, image.analysis_id) if image else None
    if not image or not analysis or analysis.is_deleted:
        raise APIError(404, "Image not found")
    path = resolve_stored(image.stored_path)
    if not path.is_file():
        raise APIError(404, "Image file missing on server")
    audit(db, "image_viewed", user=user, entity_type="analysis", entity_id=analysis.id, request=request,
          details={"image_id": image.id})
    db.commit()
    return FileResponse(path, media_type=image.mime_type, headers={"Cache-Control": "private, no-store"})


DERIVED = {"overlay": "overlay_path", "heatmap": "heatmap_path", "preview": "overlay_path"}


@router.get("/analyses/{analysis_id}/{kind}")
def get_derived(analysis_id: int, kind: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if kind not in DERIVED:
        raise APIError(404, "Unknown file type")
    analysis = db.get(Analysis, analysis_id)
    if not analysis or analysis.is_deleted or not analysis.result:
        raise APIError(404, "File not found")
    rel = getattr(analysis.result, DERIVED[kind])
    if kind == "preview" and rel:  # stored next to the overlay
        rel = rel.rsplit("/", 1)[0] + "/preview.png"
    path = resolve_stored(rel) if rel else None
    if not path or not path.is_file():
        raise APIError(404, "File not found")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})


FIELD_FILES = {"overlay": "overlay_path", "heatmap": "heatmap_path", "preview": "overlay_path"}


@router.get("/analyses/{analysis_id}/fields/{image_id}/{kind}")
def get_field_file(analysis_id: int, image_id: int, kind: str, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Overlay, heatmap or preview of one image in a multi-image analysis."""
    if kind not in FIELD_FILES:
        raise APIError(404, "Unknown file type")
    analysis = db.get(Analysis, analysis_id)
    if not analysis or analysis.is_deleted or not analysis.result:
        raise APIError(404, "File not found")
    field = next((f for f in analysis.result.fields or [] if f.get("image_id") == image_id), None)
    rel = field.get(FIELD_FILES[kind]) if field else None
    if kind == "preview" and rel:
        rel = rel.rsplit("/", 1)[0] + "/preview.png"
    path = resolve_stored(rel) if rel else None
    if not path or not path.is_file():
        raise APIError(404, "File not found")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})
