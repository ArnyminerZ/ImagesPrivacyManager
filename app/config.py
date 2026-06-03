import os


class Settings:
    admin_user: str = os.getenv("ADMIN_USER", "admin")
    admin_pass: str = os.getenv("ADMIN_PASS", "changeme")
    secret_key: str = os.getenv("SECRET_KEY", "supersecretkey-change-in-production-please")
    database_url: str = os.getenv("DATABASE_URL", "sqlite+aiosqlite:////data/db.sqlite3")
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24  # 24 hours
    storage_originals: str = "/storage/originals"
    storage_public: str = "/storage/public"


settings = Settings()
