"""MongoDB Atlas: one document per text chunk or media file, plus a vector index."""
import json
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from pymongo import MongoClient
from pymongo.errors import PyMongoError
from pymongo.operations import SearchIndexModel

from .config import EMBEDDING_DIM, RETENTION_DAYS, VECTOR_INDEX, env
from .errors import AppError

CUTOFFS = json.loads((Path(__file__).parent / "cutoffs.json").read_text(encoding="utf-8"))
# PDFs are stored as text chunks, so both are searched together as "text".
SEARCH_GROUPS = {"text": ["text", "pdf"], "image": ["image"], "audio": ["audio"], "video": ["video"]}
PER_GROUP = 6


@lru_cache
def _client() -> MongoClient:
    return MongoClient(env("MONGODB_URI"), serverSelectionTimeoutMS=8000, tz_aware=True)


def collection():
    if not env("MONGODB_URI"):
        raise AppError("The database is not configured yet.", 503)
    try:
        return _client()[env("MONGODB_DB", "rag_assignment")][env("MONGODB_COLLECTION", "items")]
    except (PyMongoError, ValueError):
        raise AppError("The database settings are not valid.", 503) from None


def guard(fn):
    """Turns driver errors into a safe message (driver errors can include host names)."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except PyMongoError as exc:
            print(f"mongodb error: {type(exc).__name__} code={getattr(exc, 'code', None)}")
            raise AppError("The database is unavailable right now. Please try again.", 503) from None
    wrapper.__name__ = fn.__name__
    return wrapper


def _now() -> datetime:
    return datetime.now(timezone.utc)


@guard
def ensure_indexes(wait: bool = False) -> None:
    col = collection()
    if col.name not in col.database.list_collection_names():
        col.database.create_collection(col.name)
    # S3 deletes files after 7 days; the TTL index removes their records at the same time.
    col.create_index("expires_at", expireAfterSeconds=0)
    col.create_index("file_id")
    if not any(i["name"] == VECTOR_INDEX for i in col.list_search_indexes()):
        col.create_search_index(SearchIndexModel(
            name=VECTOR_INDEX, type="vectorSearch",
            definition={"fields": [
                {"type": "vector", "path": "embedding", "numDimensions": EMBEDDING_DIM, "similarity": "cosine"},
                {"type": "filter", "path": "type"},
                {"type": "filter", "path": "expires_at"},
            ]},
        ))
    while wait and not any(i["name"] == VECTOR_INDEX and i.get("queryable") for i in col.list_search_indexes()):
        time.sleep(3)


@guard
def count_files(kind: str) -> int:
    return len(collection().distinct("file_id", {"type": kind, "expires_at": {"$gt": _now()}}))


@guard
def find_duplicate(sha256: str) -> dict | None:
    return collection().find_one({"sha256": sha256, "expires_at": {"$gt": _now()}}, {"name": 1})


@guard
def save(file_id: str, kind: str, name: str, url: str, sha256: str,
         vectors: list[list[float]], chunks: list[str], preview_url: str | None = None) -> None:
    created = _now()
    docs = [{
        "file_id": file_id, "type": kind, "name": name, "url": url, "preview_url": preview_url, "sha256": sha256,
        "chunk": i, "text": chunks[i] if chunks else None, "embedding": vector,
        "created_at": created, "expires_at": created + timedelta(days=RETENTION_DAYS),
    } for i, vector in enumerate(vectors)]
    try:
        collection().insert_many(docs)
    except PyMongoError:
        collection().delete_many({"file_id": file_id})  # never leave half a file behind
        raise


@guard
def list_items() -> list[dict]:
    return list(collection().aggregate([
        {"$match": {"expires_at": {"$gt": _now()}}},
        {"$group": {"_id": "$file_id", "type": {"$first": "$type"}, "name": {"$first": "$name"},
                    "url": {"$first": "$url"}, "preview_url": {"$first": "$preview_url"}, "chunks": {"$sum": 1},
                    "created_at": {"$first": "$created_at"}, "expires_at": {"$first": "$expires_at"}}},
        {"$sort": {"created_at": -1}},
        {"$project": {"_id": 0, "id": "$_id", "type": 1, "name": 1, "url": 1, "preview_url": 1, "chunks": 1, "expires_at": 1}},
    ]))


QUERY_ROW = {"question": "question", "text": "document", "pdf": "document",
             "image": "visual", "video": "visual", "audio": "audio"}


def apply_cutoff(rows: list[dict], query_kind: str, group: str) -> list[dict]:
    """Keeps rows above the candidate floor, and marks those that also pass the strict one.
    For typed questions, strict also means close to the best match. Not for files: an
    identical copy (score 1.0) would hide similar items."""
    row = QUERY_ROW[query_kind]
    strict = CUTOFFS["strict"][row][group]
    if query_kind == "question":
        best = max((r["score"] for r in rows), default=0)
        strict = max(strict, best - CUTOFFS["maxGapToBest"][group])
    kept = [r for r in rows if r["score"] >= CUTOFFS["candidate"][row][group]]
    for r in kept:
        r["strict"] = r["score"] >= strict
    return kept


@guard
def search(vector: list[float], query_kind: str) -> list[dict]:
    """query_kind is "question" or the type of the attached file. Each group is searched
    separately, because every pairing of types has its own typical score range."""
    found = []
    for group, kinds in SEARCH_GROUPS.items():
        rows = list(collection().aggregate([
            {"$vectorSearch": {
                "index": VECTOR_INDEX, "path": "embedding", "queryVector": vector,
                "exact": True, "limit": PER_GROUP,
                "filter": {"type": {"$in": kinds}, "expires_at": {"$gt": _now()}},
            }},
            {"$project": {"_id": 0, "file_id": 1, "type": 1, "name": 1, "url": 1, "preview_url": 1, "chunk": 1,
                          "text": 1, "score": {"$meta": "vectorSearchScore"}}},
        ]))
        for row in rows:
            row["score"] = round(2 * row["score"] - 1, 4)  # Atlas returns (1 + cosine) / 2
        found += apply_cutoff(rows, query_kind, group)
    return found
