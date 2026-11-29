"""Shared FastAPI dependencies: current user, role checks, audit logging."""


from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core import security
from app.core.errors import APIError
from app.database import get_db
from app.models import AuditEvent, Role, User

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise APIError(401, "Not authenticated")
    payload = security.decode_token(creds.credentials, security.ACCESS)
    if not payload:
        raise APIError(401, "Invalid or expired token")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise APIError(401, "User not found or inactive")
    return user


def require_roles(*roles: Role | str):
    allowed = {Role(r) for r in roles}

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise APIError(403, "You do not have permission to perform this action")
        return user

    return checker


# Convenience groups
can_write_patients = require_roles(Role.ADMIN, Role.CLINICIAN, Role.TECHNICIAN)
can_review = require_roles(Role.ADMIN, Role.CLINICIAN)
admin_only = require_roles(Role.ADMIN)


def client_ip(request: Request | None) -> str | None:
    if request is None or request.client is None:
        return None
    return request.client.host


def audit(
    db: Session,
    action: str,
    user: User | None = None,
    entity_type: str | None = None,
    entity_id: object | None = None,
    request: Request | None = None,
    details: dict | None = None,
    user_id: int | None = None,
) -> None:
    """Record an audit event. Caller is responsible for commit."""
    db.add(
        AuditEvent(
            user_id=user.id if user else user_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            ip_address=client_ip(request),
            details=details,
        )
    )
