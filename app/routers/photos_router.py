from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_user
from ..database import get_db
from ..image_processor import rebuild_public_image
from ..models import Face, Member, Photo

router = APIRouter(prefix="/photos", tags=["photos"])


@router.get("/{photo_id}", response_model=None)
async def get_photo(
    photo_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Foto no encontrada")

    return {
        "id": photo.id,
        "album_id": photo.album_id,
        "url": f"/storage/public/{photo.album_id}/{photo.filename}",
        "original_filename": photo.original_filename,
        "image_width": photo.image_width,
        "image_height": photo.image_height,
        "processing_status": photo.processing_status,
        "social_media_posted": photo.social_media_posted,
        "created_at": photo.created_at.isoformat(),
    }


@router.get("/{photo_id}/faces")
async def get_photo_faces(
    photo_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Foto no encontrada")

    faces_result = await db.execute(select(Face).where(Face.photo_id == photo_id))
    faces = faces_result.scalars().all()

    return {
        "photo_id": photo_id,
        "image_width": photo.image_width,
        "image_height": photo.image_height,
        "processing_status": photo.processing_status,
        "faces": [
            {
                "id": f.id,
                "x": f.x,
                "y": f.y,
                "width": f.width,
                "height": f.height,
                "is_censored": f.is_censored,
            }
            for f in faces
        ],
    }


class CensorRequest(BaseModel):
    face_id: int


@router.post("/{photo_id}/censor")
async def censor_face(
    photo_id: int,
    request: CensorRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    if user.get("type") != "member":
        raise HTTPException(status_code=403, detail="Solo los socios pueden censurar caras")

    member: Member = user["member"]

    result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Foto no encontrada")

    face_result = await db.execute(
        select(Face).where(Face.id == request.face_id, Face.photo_id == photo_id)
    )
    face = face_result.scalar_one_or_none()
    if not face:
        raise HTTPException(status_code=404, detail="Cara no encontrada en esta foto")

    if face.is_censored:
        raise HTTPException(status_code=400, detail="Esta cara ya está censurada")

    face.is_censored = True
    face.censored_by_member_id = member.id
    face.censored_at = datetime.utcnow()
    await db.commit()

    all_faces_result = await db.execute(select(Face).where(Face.photo_id == photo_id))
    all_faces = all_faces_result.scalars().all()

    success = await rebuild_public_image(photo, all_faces)
    if not success:
        raise HTTPException(status_code=500, detail="Error al procesar la imagen")

    return {"face_id": face.id, "is_censored": True}


@router.delete("/{photo_id}/censor/{face_id}")
async def uncensor_face(
    photo_id: int,
    face_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    if user.get("type") != "member":
        raise HTTPException(status_code=403, detail="Solo los socios pueden gestionar sus caras")

    member: Member = user["member"]

    face_result = await db.execute(
        select(Face).where(Face.id == face_id, Face.photo_id == photo_id)
    )
    face = face_result.scalar_one_or_none()
    if not face:
        raise HTTPException(status_code=404, detail="Cara no encontrada")

    if face.censored_by_member_id != member.id:
        raise HTTPException(status_code=403, detail="Solo puedes revocar tu propia censura")

    face.is_censored = False
    face.censored_by_member_id = None
    face.censored_at = None
    await db.commit()

    photo_result = await db.execute(select(Photo).where(Photo.id == photo_id))
    photo = photo_result.scalar_one_or_none()

    all_faces_result = await db.execute(select(Face).where(Face.photo_id == photo_id))
    all_faces = all_faces_result.scalars().all()

    await rebuild_public_image(photo, all_faces)

    return {"face_id": face_id, "is_censored": False}
