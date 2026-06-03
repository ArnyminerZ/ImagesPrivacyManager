from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel

from ..database import get_db
from ..models import Member
from ..auth import normalize_text, create_access_token, verify_admin_credentials, get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])


class MemberLoginRequest(BaseModel):
    numero_socio: int
    nombre: str


class AdminLoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
async def member_login(request: MemberLoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Member).where(Member.numero_socio == request.numero_socio))
    member = result.scalar_one_or_none()

    if not member or normalize_text(request.nombre) != member.nombre_normalizado:
        raise HTTPException(status_code=401, detail="Número de socio o nombre incorrecto")

    token = create_access_token({"sub": str(member.id), "type": "member"})
    return {
        "access_token": token,
        "token_type": "bearer",
        "member": {
            "id": member.id,
            "nombre": member.nombre,
            "numero_socio": member.numero_socio,
        },
    }


@router.post("/admin/login")
async def admin_login(request: AdminLoginRequest):
    if not verify_admin_credentials(request.username, request.password):
        raise HTTPException(status_code=401, detail="Credenciales de administrador incorrectas")

    token = create_access_token({"sub": request.username, "type": "admin"})
    return {"access_token": token, "token_type": "bearer", "type": "admin"}


@router.get("/me")
async def get_me(user=Depends(get_current_user)):
    if user["type"] == "admin":
        return {"type": "admin", "username": user["username"]}
    m = user["member"]
    return {
        "type": "member",
        "id": m.id,
        "nombre": m.nombre,
        "numero_socio": m.numero_socio,
    }
