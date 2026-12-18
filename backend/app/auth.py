"""Password and bearer-token authentication. Demo accounts cannot password-login."""
import base64
import hashlib
import os
import secrets
import tempfile
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import DATA_DIR, get_db
from .models import User


def demo_enabled() -> bool:
    return os.getenv("DEMO_MODE", "").lower() in {"true", "1", "yes"}


@lru_cache(maxsize=1)
def signing_key() -> str:
    value = os.getenv("JWT_SECRET")
    if value:
        if len(value.encode()) < 32:
            raise RuntimeError("JWT_SECRET must contain at least 32 bytes")
        return value
    target = DATA_DIR / ".jwt-secret"
    if not target.exists():
        with tempfile.NamedTemporaryFile(mode="w", dir=DATA_DIR, delete=False) as tmp:
            tmp.write(secrets.token_hex(48))
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            pass
        finally:
            Path(tmp.name).unlink()
    return target.read_text().strip()


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 << 20)
    return "scrypt:" + base64.b64encode(salt + digest).decode()


def verify_password(password: str, stored: str) -> bool:
    if not stored.startswith("scrypt:"):
        return False
    try:
        raw = base64.b64decode(stored[7:], validate=True)
        digest = hashlib.scrypt(password.encode(), salt=raw[:16], n=2**15, r=8, p=1, maxmem=64 << 20)
        return secrets.compare_digest(digest, raw[16:])
    except ValueError:
        return False


def user_info(user: User) -> dict:
    return {key: getattr(user, key) for key in ("id", "name", "email", "role", "demo")}


def session_info(user: User) -> dict:
    issued = datetime.now(UTC)
    token = jwt.encode({"sub": user.id, "iat": issued, "exp": issued + timedelta(hours=8),
                        "iss": "claimshield", "aud": "claimshield-web"}, signing_key(), algorithm="HS256")
    return {"access_token": token, "token_type": "bearer", "user": user_info(user)}


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
                 db: Session = Depends(get_db)) -> User:
    error = HTTPException(401, "A valid session is required", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise error
    try:
        claims = jwt.decode(credentials.credentials, signing_key(), algorithms=["HS256"], audience="claimshield-web",
                            issuer="claimshield", options={"require": ["exp", "sub", "iat"]})
    except jwt.PyJWTError:
        raise error from None
    user = db.get(User, claims["sub"])
    if not user or (user.demo and not demo_enabled()):
        raise error
    return user


def require_staff(user: User = Depends(current_user)) -> User:
    if user.role not in {"adjuster", "investigator", "manager"}:
        raise HTTPException(403, "Staff access required")
    return user


def create_staff():
    import argparse
    import getpass

    from sqlalchemy.exc import IntegrityError

    from .db import Base, SessionLocal, engine
    from .schemas import Register

    parser = argparse.ArgumentParser(description="Provision a staff account on this installation")
    parser.add_argument("email")
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", choices=["adjuster", "manager", "investigator"], required=True)
    args = parser.parse_args()
    account = Register(email=args.email, name=args.name, password=getpass.getpass("Password (12+ characters): "))
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        db.add(User(name=account.name, email=account.email, role=args.role,
                    password_hash=password_hash(account.password), demo=False))
        try:
            db.commit()
        except IntegrityError:
            parser.exit(1, "An account already uses this email.\n")


if __name__ == "__main__":
    create_staff()
