"""Builders for real small files, and fakes so that no test uses a key or the network."""
import io
import struct
import wave

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter

from app import database, embeddings, main, rerank, storage
from app.errors import AppError


def image(fmt="PNG", color=(200, 30, 30), size=(20, 20)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, fmt)
    return out.getvalue()


def wav(seconds, rate=8000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(1), w.setframerate(rate)
        w.writeframes(b"\x80" * int(seconds * rate))
    return out.getvalue()


def mp3(seconds):
    # MPEG1 layer III, 128 kbps, 44.1 kHz: 417-byte frames of 1152 samples
    return (b"\xff\xfb\x90\x00" + b"\0" * 413) * round(seconds * 44100 / 1152)


def box(kind, body):
    return struct.pack(">I4s", len(body) + 8, kind) + body


def mp4(seconds, handler=b"vide", track_seconds=None):
    def header(kind, secs):
        return box(kind, b"\0" * 12 + struct.pack(">II", 1000, int(secs * 1000)) + b"\0" * 8)
    hdlr = box(b"hdlr", b"\0" * 8 + handler + b"\0" * 12)
    mdia = box(b"mdia", header(b"mdhd", track_seconds or seconds) + hdlr)
    return box(b"ftyp", b"isom\0\0\0\0") + box(b"moov", header(b"mvhd", seconds) + box(b"trak", mdia))


def pdf(pages=1, text="", password=None):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    if not text:
        return out.getvalue()
    stream = f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode()
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    data, offsets = b"%PDF-1.4\n", []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (n, obj)
    xref = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return data + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref


class World:
    """In-memory stand-in for Gemini, S3, MongoDB and Claude."""
    def __init__(self):
        self.files, self.stored, self.matches, self.fail = [], [], [], set()
        self.answer, self.relevant, self.asked, self.searched = "An answer.", None, [], []

    def maybe_fail(self, name):
        if name in self.fail:
            raise AppError(f"{name} is down", 502)


@pytest.fixture
def world(monkeypatch):
    w = World()

    def store(data, ext, mime):
        w.maybe_fail("s3")
        w.stored.append((ext, mime))
        return f"https://bucket.example/{len(w.stored)}.{ext}"

    def save(file_id, kind, name, url, sha256, vectors, chunks, preview_url=None):
        w.maybe_fail("mongo")
        w.files.append(dict(id=file_id, type=kind, name=name, url=url, preview_url=preview_url,
                            sha256=sha256, chunks=len(vectors)))

    def embed(*_):
        w.maybe_fail("gemini")
        return [0.1] * 768

    def search(vector, kind):
        w.searched.append((len(vector), kind))
        return [dict(m) for m in w.matches]

    def check(query, matches):
        """Keeps the names in w.relevant (all when None); "claude" in w.fail means unavailable."""
        w.asked.append((query, [m["name"] for m in matches]))
        if "claude" in w.fail:
            return None
        keep = {i for i, m in enumerate(matches) if w.relevant is None or m["name"] in w.relevant}
        return keep, (w.answer if "question" in query else "")

    monkeypatch.setattr(storage, "upload", store)
    monkeypatch.setattr(embeddings, "embed_query", embed)
    monkeypatch.setattr(embeddings, "embed_media", embed)
    monkeypatch.setattr(embeddings, "embed_documents", lambda chunks, title: [embed() for _ in chunks])
    monkeypatch.setattr(database, "ensure_indexes", lambda *a, **k: None)
    monkeypatch.setattr(database, "save", save)
    monkeypatch.setattr(database, "search", search)
    monkeypatch.setattr(database, "list_items", lambda: w.files)
    monkeypatch.setattr(database, "count_files", lambda kind: sum(f["type"] == kind for f in w.files))
    monkeypatch.setattr(database, "find_duplicate", lambda sha: next((f for f in w.files if f["sha256"] == sha), None))
    monkeypatch.setattr(rerank, "rerank", check)
    main._hits.clear()
    return w


@pytest.fixture
def client(world):
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c
