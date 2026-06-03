from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_user
from ..database import get_db
from ..models import Album, Photo

router = APIRouter(prefix="/albums", tags=["albums"])


@router.get("")
async def list_albums(
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    now = datetime.utcnow()
    if user["type"] == "admin":
        query = select(Album).order_by(Album.created_at.desc())
    else:
        # Members only see albums whose publish_date is in the past (or unset)
        query = select(Album).where(
            or_(Album.publish_date.is_(None), Album.publish_date <= now)
        ).order_by(Album.created_at.desc())

    result = await db.execute(query)
    albums = result.scalars().all()

    output = []
    for album in albums:
        count = (
            await db.execute(select(func.count(Photo.id)).where(Photo.album_id == album.id))
        ).scalar()

        cover = None
        first = (
            await db.execute(
                select(Photo)
                .where(Photo.album_id == album.id)
                .order_by(Photo.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if first:
            cover = f"/storage/public/{album.id}/{first.filename}"

        output.append({
            "id": album.id,
            "name": album.name,
            "description": album.description,
            "publish_date": album.publish_date.isoformat() if album.publish_date else None,
            "is_scheduled": album.publish_date is not None and album.publish_date > now,
            "photo_count": count,
            "cover": cover,
            "created_at": album.created_at.isoformat(),
        })

    return output


@router.get("/{album_id}")
async def get_album(
    album_id: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Álbum no encontrado")

    now = datetime.utcnow()
    if user["type"] != "admin" and album.publish_date and album.publish_date > now:
        raise HTTPException(status_code=403, detail="Este álbum aún no está publicado")

    return {
        "id": album.id,
        "name": album.name,
        "description": album.description,
        "publish_date": album.publish_date.isoformat() if album.publish_date else None,
        "is_scheduled": album.publish_date is not None and album.publish_date > now,
        "created_at": album.created_at.isoformat(),
    }


@router.get("/{album_id}/photos")
async def get_album_photos(
    album_id: int,
    page: int = 1,
    per_page: int = 50,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Álbum no encontrado")

    now = datetime.utcnow()
    if user["type"] != "admin" and album.publish_date and album.publish_date > now:
        raise HTTPException(status_code=403, detail="Este álbum aún no está publicado")

    offset = (page - 1) * per_page
    photos_result = await db.execute(
        select(Photo)
        .where(Photo.album_id == album_id)
        .order_by(Photo.created_at.asc())
        .offset(offset)
        .limit(per_page)
    )
    photos = photos_result.scalars().all()

    total = (
        await db.execute(select(func.count(Photo.id)).where(Photo.album_id == album_id))
    ).scalar()

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "photos": [
            {
                "id": p.id,
                "album_id": p.album_id,
                "url": f"/storage/public/{album_id}/{p.filename}",
                "original_filename": p.original_filename,
                "image_width": p.image_width,
                "image_height": p.image_height,
                "processing_status": p.processing_status,
                "social_media_posted": p.social_media_posted,
                "created_at": p.created_at.isoformat(),
            }
            for p in photos
        ],
    }
