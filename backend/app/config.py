"""Limits (shared with the frontend) and settings read from the environment."""
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend" / ".env")

# One file drives both sides, so frontend and backend limits cannot drift apart.
LIMITS = json.loads((ROOT / "shared" / "limits.json").read_text(encoding="utf-8"))
TYPES = LIMITS["types"]
MAX_FILES_PER_TYPE = LIMITS["maxFilesPerType"]
RETENTION_DAYS = LIMITS["retentionDays"]
MAX_UPLOAD_BYTES = max(t["maxMB"] for t in TYPES.values()) * 1024 * 1024

EMBEDDING_MODEL = "gemini-embedding-2"
EMBEDDING_DIM = 768
CHAT_MODEL = "claude-haiku-5-5"
VECTOR_INDEX = "vector_index"

REQUIRED_ENV = (
    "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "MONGODB_URI",
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "S3_BUCKET", "S3_REGION",
)


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def missing_env() -> list[str]:
    return [name for name in REQUIRED_ENV if not env(name)]


def s3_owner() -> str:
    return re.sub(r"[^a-z0-9-]+", "-", env("S3_OWNER").lower()).strip("-") or "student"
