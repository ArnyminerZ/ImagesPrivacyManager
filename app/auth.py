import unicodedata
from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from .config import settings
from .database import get_db
from .models import Member

security = HTTPBearer(auto_error=False)


def normalize_text(text: str) -> str:
    """Remove accents and lowercase for locale-insensitive comparison."""
    nfkd = unicodedata.normalize("NFKD", text.lower().strip())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode["exp"] = expire
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def verify_admin_credentials(username: str, password: str) -> bool:
    return username == settings.admin_user and password == settings.admin_pass


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
):
    if not credentials:
        raise HTTPException(status_code=401, detail="No autenticado")
    try:
        payload = jwt.decode(
            credentials.credentials, settings.secret_key, algorithms=[settings.algorithm]
        )
        user_type = payload.get("type")

        if user_type == "admin":
            return {"type": "admin", "username": payload.get("sub")}

        if user_type == "member":
            member_id = int(payload.get("sub"))
            result = await db.execute(select(Member).where(Member.id == member_id))
            member = result.scalar_one_or_none()
            if not member:
                raise HTTPException(status_code=401, detail="Socio no encontrado")
            return {"type": "member", "member": member}

    except JWTError:
        raise HTTPException(status_code=401, detail="Token inválido")

    raise HTTPException(status_code=401, detail="Token inválido")


async def get_admin_user(user=Depends(get_current_user)):
    if user.get("type") != "admin":
        raise HTTPException(status_code=403, detail="Acceso de administrador requerido")
    return user
