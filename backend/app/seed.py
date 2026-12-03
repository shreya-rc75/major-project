"""Create the first administrator account.

Usage (from backend/):  python -m app.seed
Reads ADMIN_EMAIL and ADMIN_PASSWORD from the environment / .env.
"""

import sys

from app.core.config import settings
from app.core.security import hash_password
from app.database import SessionLocal
from app.models import Role, User
from app.schemas import _check_password


def main() -> int:
    if not settings.ADMIN_EMAIL or not settings.ADMIN_PASSWORD:
        print("Set ADMIN_EMAIL and ADMIN_PASSWORD in backend/.env first.")
        return 1
    try:
        _check_password(settings.ADMIN_PASSWORD)
    except ValueError as exc:
        print(f"ADMIN_PASSWORD rejected: {exc}")
        return 1
    email = settings.ADMIN_EMAIL.lower()
    with SessionLocal() as db:
        if db.query(User).filter(User.email == email).first():
            print(f"Admin {email} already exists; nothing to do.")
            return 0
        db.add(User(email=email, full_name="Administrator", role=Role.ADMIN,
                    hashed_password=hash_password(settings.ADMIN_PASSWORD)))
        db.commit()
    print(f"Created admin user {email}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
