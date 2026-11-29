"""User administration (admin only). New accounts are created by an administrator."""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core import security
from app.core.errors import APIError
from app.database import get_db
from app.deps import admin_only, audit
from app.models import RefreshSession, User
from app.schemas import Page, UserCreate, UserOut, UserUpdate

router = APIRouter(tags=["users"])


@router.post("/auth/register", response_model=UserOut, status_code=201)
@router.post("/users", response_model=UserOut, status_code=201, include_in_schema=False)
def register_user(payload: UserCreate, request: Request, admin: User = Depends(admin_only),
                  db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.query(User).filter(User.email == email).first():
        raise APIError(409, "A user with this email already exists")
    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        hashed_password=security.hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.flush()
    audit(db, "user_created", user=admin, entity_type="user", entity_id=user.id, request=request,
          details={"email": email, "role": payload.role.value})
    db.commit()
    db.refresh(user)
    return user


@router.get("/users", response_model=Page[UserOut])
def list_users(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
               _: User = Depends(admin_only), db: Session = Depends(get_db)):
    q = db.query(User).order_by(User.id)
    return Page(items=q.offset((page - 1) * size).limit(size).all(), total=q.count(), page=page, size=size)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, payload: UserUpdate, request: Request, admin: User = Depends(admin_only),
                db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise APIError(404, "User not found")
    changes = payload.model_dump(exclude_unset=True)
    if user.id == admin.id and (changes.get("is_active") is False or changes.get("role", admin.role) != admin.role):
        raise APIError(400, "You cannot deactivate or demote your own account")
    for key, value in changes.items():
        setattr(user, key, value)
    if changes.get("is_active") is False:
        db.query(RefreshSession).filter(RefreshSession.user_id == user.id).update({"revoked": True})
    audit(db, "user_updated", user=admin, entity_type="user", entity_id=user.id, request=request,
          details={k: (v.value if hasattr(v, "value") else v) for k, v in changes.items()})
    db.commit()
    db.refresh(user)
    return user
