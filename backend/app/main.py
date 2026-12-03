import hashlib
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import answer, database, embeddings, storage
from .config import LIMITS, MAX_FILES_PER_TYPE, MAX_UPLOAD_BYTES, ROOT, TYPES, missing_env
from .errors import AppError
from .validation import ValidFile, validate

NOTHING = "I could not find anything related to that in the uploaded files."
WRITE_LOCK = threading.Lock()  # keeps the 20-file limit exact when uploads arrive together
RATE_LIMIT, RATE_WINDOW = 60, 60
_hits: dict[str, deque] = defaultdict(deque)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if missing_env():
        print("missing settings:", ", ".join(missing_env()))
    threading.Thread(target=_prepare_database, daemon=True).start()
    yield


def _prepare_database():
    try:
        database.ensure_indexes()
    except AppError as exc:
        print("database not ready:", exc.message)


app = FastAPI(title="Multimodal RAG", lifespan=lifespan)


def fail(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status)


@app.exception_handler(AppError)
def on_app_error(_: Request, exc: AppError):
    return fail(exc.message, exc.status)


@app.exception_handler(RequestValidationError)
def on_bad_request(_: Request, exc: RequestValidationError):
    return fail("The request is not valid. Send a message of 1 to 2,000 characters, or one file.", 422)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method == "POST":
        # Stop oversized bodies before they are read (1 MB of slack for form headers).
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return fail("The request must state its size.", 411)
        if int(length) > MAX_UPLOAD_BYTES + 1024 * 1024:
            return fail(f"That file is too large. The biggest allowed file is {MAX_UPLOAD_BYTES // 1024**2} MB.", 413)
        ip = request.client.host if request.client else "?"
        hits, now = _hits[ip], time.monotonic()
        while hits and now - hits[0] > RATE_WINDOW:
            hits.popleft()
        if len(hits) >= RATE_LIMIT:
            return fail("Too many requests. Please wait a minute.", 429)
        hits.append(now)
    try:
        return await call_next(request)
    except Exception as exc:  # last resort: never show internals or keys
        print(f"unexpected error: {type(exc).__name__}")
        return fail("Something went wrong. Please try again.", 500)


def read_file(upload: UploadFile) -> ValidFile:
    return validate(upload.filename, upload.file.read(MAX_UPLOAD_BYTES + 1))


def embed_file(f: ValidFile) -> list[list[float]]:
    if f.chunks:
        return embeddings.embed_documents(f.chunks, f.name)
    return [embeddings.embed_media(f.embed_data, f.embed_mime)]


def check_room(kind: str) -> None:
    if database.count_files(kind) >= MAX_FILES_PER_TYPE:
        raise AppError(f"The limit of {MAX_FILES_PER_TYPE} {TYPES[kind]['label']} files is reached. "
                       "Files are removed after 7 days.", 409)


@app.get("/api/health")
def health():
    missing = missing_env()
    return {"status": "ok" if not missing else "missing settings", "missing": missing}


@app.get("/api/limits")
def limits():
    return LIMITS


@app.get("/api/items")
def items():
    return {"items": database.list_items()}


@app.post("/api/upload", status_code=201)
def upload(file: UploadFile = File(...)):
    f = read_file(file)
    digest = hashlib.sha256(f.data).hexdigest()
    if database.find_duplicate(digest):
        raise AppError(f'"{f.name}" is already uploaded.', 409)
    check_room(f.kind)
    vectors = embed_file(f)  # before S3: a failed embedding leaves nothing behind
    with WRITE_LOCK:
        if database.find_duplicate(digest):
            raise AppError(f'"{f.name}" is already uploaded.', 409)
        check_room(f.kind)
        url = storage.upload(f.data, f.ext, f.mime)
        file_id = uuid.uuid4().hex
        database.save(file_id, f.kind, f.name, url, digest, vectors, f.chunks)
    return {"id": file_id, "type": f.kind, "name": f.name, "url": url, "chunks": len(vectors)}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@app.post("/api/chat")
def chat(body: ChatRequest):
    question = body.message.strip()
    if not question:
        raise AppError("Please type a message.")
    matches = database.search(embeddings.embed_query(question), "question")
    texts = [m for m in matches if m["text"]]
    media = [m for m in matches if not m["text"]]
    if texts:
        reply = answer.write_answer(question, texts)
        if reply == answer.NO_ANSWER:
            texts, reply = [], None  # Claude judged the text irrelevant, so do not show it
        elif reply is None:
            reply = "The answer writer is unavailable right now, but these items match."
        if reply:
            return {"answer": reply, "matches": texts + media}
    return {"answer": found_message(media), "matches": media}


@app.post("/api/chat/file")
def chat_file(file: UploadFile = File(...)):
    """The attached file is only used for the search. It is not stored."""
    f = read_file(file)
    f.chunks = f.chunks[:5]
    vectors = embed_file(f)
    average = [sum(column) / len(vectors) for column in zip(*vectors)]
    matches = database.search(average, f.kind)
    return {"answer": found_message(matches), "matches": matches}


def found_message(matches: list[dict]) -> str:
    if not matches:
        return NOTHING
    count = len({m["file_id"] for m in matches})
    return f"I found {count} matching {'item' if count == 1 else 'items'}."


DIST = ROOT / "frontend" / "dist"
if DIST.is_dir():  # in production one service serves both the API and the React app
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
