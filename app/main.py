import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .database import init_db
from .routers import admin_router, albums_router, auth_router, photos_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    os.makedirs(settings.storage_originals, exist_ok=True)
    os.makedirs(settings.storage_public, exist_ok=True)
    yield


app = FastAPI(
    title="ImagesManager",
    description="Plataforma de gestión de privacidad y derechos de imagen",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routers first so they take priority over static catch-all
app.include_router(auth_router.router)
app.include_router(admin_router.router)
app.include_router(albums_router.router)
app.include_router(photos_router.router)


@app.get("/health")
async def health():
    return {"status": "ok"}


# Serve processed (public) images — originals are NEVER exposed
app.mount("/storage/public", StaticFiles(directory=settings.storage_public), name="public_storage")

# Frontend static assets
app.mount("/assets", StaticFiles(directory="frontend/assets"), name="assets")


@app.get("/", include_in_schema=False)
async def root():
    return FileResponse("frontend/index.html")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str):
    # API routes are already registered above; this only fires for unmatched paths
    api_prefixes = ("auth/", "admin/", "albums/", "photos/", "health", "storage/", "assets/")
    if any(full_path.startswith(p) for p in api_prefixes):
        from fastapi import HTTPException
        raise HTTPException(status_code=404)
    return FileResponse("frontend/index.html")
