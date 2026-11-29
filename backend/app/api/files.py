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
