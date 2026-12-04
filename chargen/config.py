"""config.py — all environment variables in one place."""
import os

from dotenv import load_dotenv

load_dotenv()


def _ids(name: str) -> set[str]:
    return {x.strip() for x in os.getenv(name, "").split(",") if x.strip()}


class Settings:
    # Database — blank falls back to a local SQLite file.
    DATABASE_URL: str = os.getenv("DATABASE_URL") or "chargen.db"
    TURSO_AUTH_TOKEN: str | None = os.getenv("TURSO_AUTH_TOKEN")

    SESSION_SECRET: str = os.getenv("SESSION_SECRET", "dev-secret-change-in-production")
    # Public base URL of the web app — the Discord bot links players here.
    WEB_BASE_URL: str = (os.getenv("WEB_BASE_URL") or "http://localhost:8000").rstrip("/")

    # Discord OAuth
    DISCORD_CLIENT_ID: str | None = os.getenv("DISCORD_CLIENT_ID")
    DISCORD_CLIENT_SECRET: str | None = os.getenv("DISCORD_CLIENT_SECRET")
    DISCORD_REDIRECT_URI: str = os.getenv(
        "DISCORD_REDIRECT_URI", "http://localhost:8000/auth/callback")
    DISCORD_GUILD_ID: int | None = int(os.getenv("DISCORD_GUILD_ID") or 0) or None
    DISCORD_BOT_TOKEN: str | None = os.getenv("DISCORD_BOT_TOKEN")

    # Access tiers (comma-separated Discord IDs / role IDs)
    #   owner  — you. Can invite/remove dev-site members. Implies dev + staff.
    #   dev    — dev-site members (owner-invited via /dev, stored in dev_members).
    #   staff  — Discord roles in STAFF_ROLE_IDS, or IDs in STAFF_IDS.
    OWNER_IDS: set[str] = _ids("CHARGEN_OWNER_IDS")
    STAFF_IDS: set[str] = _ids("CHARGEN_STAFF_IDS")
    ADMIN_IDS: set[str] = _ids("CHARGEN_ADMIN_IDS")  # staff who start as Admin
    STAFF_ROLE_IDS: set[int] = {int(x) for x in _ids("STAFF_ROLE_IDS") if x.isdigit()}

    HTTPS_ONLY: bool = os.getenv("RAILWAY_ENVIRONMENT") is not None or \
        os.getenv("CHARGEN_HTTPS_ONLY") == "1"
    # Local-only login chooser (player / staff / dev). NEVER enable in production.
    # Dev-site "delete all characters" button. Off unless explicitly enabled so a
    # production deploy can never be wiped from the UI.
    ALLOW_RESET: bool = os.getenv("CHARGEN_ALLOW_RESET") == "1"
    DEV_LOGIN: bool = os.getenv("CHARGEN_DEV_LOGIN") == "1"


settings = Settings()
