import os
import shutil
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

import cv2
import mediapipe as mp

from .config import settings

logger = logging.getLogger(__name__)

mp_face_detection = mp.solutions.face_detection
_executor = ThreadPoolExecutor(max_workers=2)
_semaphore: asyncio.Semaphore | None = None


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(3)
    return _semaphore


# ── Synchronous helpers (run in thread pool) ─────────────────────────────────

def _detect_faces_sync(
    image_path: str,
    min_confidence: float = 0.5,
    model_selection: int = 1,
) -> tuple[list[dict], int, int]:
    """Detect faces and return (faces, width, height)."""
    image = cv2.imread(image_path)
    if image is None:
        return [], 0, 0

    ih, iw = image.shape[:2]

    # Downscale for detection to keep processing fast on large images
    max_dim = 1920
    scale = min(1.0, max_dim / max(ih, iw))
    if scale < 1.0:
        small = cv2.resize(image, (int(iw * scale), int(ih * scale)))
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    else:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    faces = []
    with mp_face_detection.FaceDetection(
        model_selection=model_selection,
        min_detection_confidence=min_confidence,
    ) as det:
        results = det.process(rgb)
        if results.detections:
            for detection in results.detections:
                bb = detection.location_data.relative_bounding_box
                # Relative coords map directly to original image size
                x = max(0, int(bb.xmin * iw))
                y = max(0, int(bb.ymin * ih))
                w = min(int(bb.width * iw), iw - x)
                h = min(int(bb.height * ih), ih - y)
                if w > 10 and h > 10:
                    faces.append({"x": x, "y": y, "w": w, "h": h})

    return faces, iw, ih


def _rebuild_public_sync(original_path: str, public_path: str, censored_faces: list) -> bool:
    """Rebuild the public image from the original, applying blur to all censored faces."""
    image = cv2.imread(original_path)
    if image is None:
        return False

    for face in censored_faces:
        x, y, w, h = face["x"], face["y"], face["w"], face["h"]
        y1, y2 = max(0, y), min(image.shape[0], y + h)
        x1, x2 = max(0, x), min(image.shape[1], x + w)
        region = image[y1:y2, x1:x2]
        if region.size == 0:
            continue

        # Strong Gaussian blur + pixelation for privacy
        k = max(51, (w // 5) | 1)  # odd kernel
        blurred = cv2.GaussianBlur(region, (k, k), 30)
        rh, rw = region.shape[:2]
        small = cv2.resize(blurred, (max(1, rw // 8), max(1, rh // 8)))
        pixelated = cv2.resize(small, (rw, rh), interpolation=cv2.INTER_NEAREST)
        image[y1:y2, x1:x2] = pixelated

    os.makedirs(os.path.dirname(public_path), exist_ok=True)
    return cv2.imwrite(public_path, image, [cv2.IMWRITE_JPEG_QUALITY, 92])


# ── Async wrappers ────────────────────────────────────────────────────────────

async def detect_and_store_faces(
    photo_id: int,
    session_factory,
    min_confidence: float = 0.5,
    model_selection: int = 1,
) -> None:
    """Background task: detect faces in a photo and persist to DB."""
    from sqlalchemy import select
    from .models import Photo, Face

    async with _get_semaphore():
        async with session_factory() as db:
            try:
                result = await db.execute(select(Photo).where(Photo.id == photo_id))
                photo = result.scalar_one_or_none()
                if not photo:
                    return

                photo.processing_status = "processing"
                await db.commit()

                original_path = os.path.join(
                    settings.storage_originals, str(photo.album_id), photo.filename
                )

                loop = asyncio.get_event_loop()
                faces, iw, ih = await loop.run_in_executor(
                    _executor, _detect_faces_sync, original_path, min_confidence, model_selection
                )

                for f in faces:
                    db.add(Face(
                        photo_id=photo_id,
                        x=f["x"], y=f["y"],
                        width=f["w"], height=f["h"],
                    ))

                photo.image_width = iw
                photo.image_height = ih
                photo.processing_status = "done"
                await db.commit()
                logger.info("Photo %d: %d face(s) detected", photo_id, len(faces))

            except Exception:
                logger.exception("Error processing photo %d", photo_id)
                try:
                    photo.processing_status = "error"
                    await db.commit()
                except Exception:
                    pass


async def rebuild_public_image(photo, faces) -> bool:
    """Rebuild the public copy of a photo with all censored faces blurred."""
    original_path = os.path.join(
        settings.storage_originals, str(photo.album_id), photo.filename
    )
    public_path = os.path.join(
        settings.storage_public, str(photo.album_id), photo.filename
    )

    censored = [
        {"x": f.x, "y": f.y, "w": f.width, "h": f.height}
        for f in faces
        if f.is_censored
    ]

    if not censored:
        try:
            shutil.copy2(original_path, public_path)
            return True
        except OSError:
            return False

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        _executor, _rebuild_public_sync, original_path, public_path, censored
    )
