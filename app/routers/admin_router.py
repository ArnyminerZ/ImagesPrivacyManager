import csv
import io
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_admin_user, normalize_text
from ..config import settings
from ..database import AsyncSessionLocal, get_db
from ..image_processor import detect_and_store_faces
from ..models import Album, Face, Member, Photo

router = APIRouter(prefix="/admin", tags=["admin"])

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _parse_date(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


# ── Members ───────────────────────────────────────────────────────────────────

class MemberCreate(BaseModel):
    numero_socio: int
    nombre: str


@router.post("/members", status_code=201)
async def create_member(
    data: MemberCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Member).where(Member.numero_socio == data.numero_socio))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=400,
            detail=f"El número de socio {data.numero_socio} ya existe",
        )
    member = Member(
        numero_socio=data.numero_socio,
        nombre=data.nombre,
        nombre_normalizado=normalize_text(data.nombre),
    )
    db.add(member)
    await db.commit()
    await db.refresh(member)
    return {"id": member.id, "numero_socio": member.numero_socio, "nombre": member.nombre}


@router.post("/members/import")
async def import_members_csv(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="El archivo debe ser un CSV")

    content = await file.read()
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))

    imported = 0
    errors: list[str] = []

    for i, row in enumerate(reader, start=2):
        try:
            numero_socio = int(str(row.get("numero_socio", "")).strip())
            nombre = str(row.get("nombre", "")).strip()
            if not nombre:
                errors.append(f"Fila {i}: nombre vacío")
                continue

            result = await db.execute(
                select(Member).where(Member.numero_socio == numero_socio)
            )
            existing = result.scalar_one_or_none()
            normalizado = normalize_text(nombre)

            if existing:
                existing.nombre = nombre
                existing.nombre_normalizado = normalizado
            else:
                db.add(Member(
                    numero_socio=numero_socio,
                    nombre=nombre,
                    nombre_normalizado=normalizado,
                ))
            imported += 1

        except (ValueError, KeyError) as exc:
            errors.append(f"Fila {i}: {exc}")

    await db.commit()
    return {"imported": imported, "errors": errors}


@router.get("/members")
async def list_members(
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Member).order_by(Member.numero_socio))
    members = result.scalars().all()
    return [{"id": m.id, "numero_socio": m.numero_socio, "nombre": m.nombre} for m in members]


@router.delete("/members/{member_id}")
async def delete_member(
    member_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Member).where(Member.id == member_id))
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="Socio no encontrado")
    await db.delete(member)
    await db.commit()
    return {"message": "Socio eliminado"}


# ── Albums ────────────────────────────────────────────────────────────────────

class AlbumCreate(BaseModel):
    name: str
    description: Optional[str] = None
    publish_date: Optional[str] = None  # "YYYY-MM-DD"


class AlbumUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    publish_date: Optional[str] = None  # empty string = clear date


@router.post("/albums", status_code=201)
async def create_album(
    album_data: AlbumCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    album = Album(
        name=album_data.name,
        description=album_data.description,
        publish_date=_parse_date(album_data.publish_date),
    )
    db.add(album)
    await db.commit()
    await db.refresh(album)

    os.makedirs(os.path.join(settings.storage_originals, str(album.id)), exist_ok=True)
    os.makedirs(os.path.join(settings.storage_public, str(album.id)), exist_ok=True)

    return {
        "id": album.id,
        "name": album.name,
        "description": album.description,
        "publish_date": album.publish_date.isoformat() if album.publish_date else None,
    }


@router.patch("/albums/{album_id}")
async def update_album(
    album_id: int,
    album_data: AlbumUpdate,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Álbum no encontrado")

    if album_data.name is not None:
        album.name = album_data.name
    if album_data.description is not None:
        album.description = album_data.description
    if album_data.publish_date is not None:
        album.publish_date = _parse_date(album_data.publish_date) if album_data.publish_date else None

    await db.commit()
    return {
        "id": album.id,
        "name": album.name,
        "description": album.description,
        "publish_date": album.publish_date.isoformat() if album.publish_date else None,
    }


@router.delete("/albums/{album_id}")
async def delete_album(
    album_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Álbum no encontrado")

    for path in [
        os.path.join(settings.storage_originals, str(album_id)),
        os.path.join(settings.storage_public, str(album_id)),
    ]:
        if os.path.exists(path):
            shutil.rmtree(path)

    await db.delete(album)
    await db.commit()
    return {"message": "Álbum eliminado"}


# ── Photos ────────────────────────────────────────────────────────────────────

@router.post("/albums/{album_id}/photos", status_code=201)
async def upload_photo(
    album_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Álbum no encontrado")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Tipo de archivo no soportado: {ext}")

    filename = f"{uuid.uuid4()}{ext}"
    original_path = os.path.join(settings.storage_originals, str(album_id), filename)
    public_path = os.path.join(settings.storage_public, str(album_id), filename)

    content = await file.read()
    with open(original_path, "wb") as fh:
        fh.write(content)
    shutil.copy2(original_path, public_path)

    photo = Photo(
        album_id=album_id,
        filename=filename,
        original_filename=file.filename,
        processing_status="pending",
    )
    db.add(photo)
    await db.commit()
    await db.refresh(photo)

    background_tasks.add_task(detect_and_store_faces, photo.id, AsyncSessionLocal)

    return {
        "id": photo.id,
        "album_id": photo.album_id,
        "url": f"/storage/public/{album_id}/{filename}",
        "filename": photo.filename,
        "original_filename": photo.original_filename,
        "processing_status": photo.processing_status,
        "social_media_posted": photo.social_media_posted,
        "created_at": photo.created_at.isoformat(),
    }


@router.get("/photos/{photo_id}/faces")
async def get_photo_faces_admin(
    photo_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    """Return faces with full censor details (member name, timestamp)."""
    photo_result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = photo_result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Foto no encontrada")

    rows = (
        await db.execute(
            select(Face, Member)
            .outerjoin(Member, Face.censored_by_member_id == Member.id)
            .where(Face.photo_id == photo_id)
            .order_by(Face.id)
        )
    ).all()

    return {
        "photo_id": photo_id,
        "image_width": photo.image_width,
        "image_height": photo.image_height,
        "processing_status": photo.processing_status,
        "social_media_posted": photo.social_media_posted,
        "faces": [
            {
                "id": f.id,
                "x": f.x, "y": f.y,
                "width": f.width, "height": f.height,
                "is_censored": f.is_censored,
                "censored_by": (
                    {"nombre": m.nombre, "numero_socio": m.numero_socio} if m else None
                ),
                "censored_at": f.censored_at.isoformat() if f.censored_at else None,
            }
            for f, m in rows
        ],
    }


class ReprocessRequest(BaseModel):
    min_confidence: float = 0.5
    model_selection: int = 1  # 0 = short-range, 1 = full-range


@router.post("/photos/{photo_id}/reprocess")
async def reprocess_photo(
    photo_id: int,
    params: ReprocessRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    """Delete all existing face data and re-run detection with new parameters."""
    result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Foto no encontrada")

    # Clear all faces and restore public image from original
    await db.execute(delete(Face).where(Face.photo_id == photo_id))
    photo.processing_status = "pending"
    await db.commit()

    original_path = os.path.join(settings.storage_originals, str(photo.album_id), photo.filename)
    public_path = os.path.join(settings.storage_public, str(photo.album_id), photo.filename)
    if os.path.exists(original_path):
        shutil.copy2(original_path, public_path)

    background_tasks.add_task(
        detect_and_store_faces,
        photo.id, AsyncSessionLocal,
        params.min_confidence, params.model_selection,
    )
    return {"message": "Reprocesando", "photo_id": photo_id}


@router.post("/photos/{photo_id}/social")
async def toggle_social_media(
    photo_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Foto no encontrada")

    photo.social_media_posted = not photo.social_media_posted
    await db.commit()
    return {"id": photo.id, "social_media_posted": photo.social_media_posted}


@router.delete("/photos/{photo_id}")
async def delete_photo(
    photo_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_admin_user),
):
    result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Foto no encontrada")

    for base in [settings.storage_originals, settings.storage_public]:
        path = os.path.join(base, str(photo.album_id), photo.filename)
        if os.path.exists(path):
            os.remove(path)

    await db.delete(photo)
    await db.commit()
    return {"message": "Foto eliminada"}
