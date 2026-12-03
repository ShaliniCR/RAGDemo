"""Checks a file by its real content, not by the name or type the browser claims."""
import io
import struct
from dataclasses import dataclass

import av
from mutagen.mp3 import MP3
from mutagen.wave import WAVE
from PIL import Image
from pypdf import PdfReader

from .chunking import chunk_text
from .config import TYPES
from .errors import AppError

MIME = {
    "txt": "text/plain; charset=utf-8", "pdf": "application/pdf",
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
    "mp3": "audio/mpeg", "wav": "audio/wav", "mp4": "video/mp4",
}
ALLOWED = ", ".join(e.upper() for t in TYPES.values() for e in t["extensions"])
MAX_PIXELS = 50_000_000


@dataclass
class ValidFile:
    name: str
    kind: str            # text | pdf | image | audio | video
    ext: str
    mime: str
    data: bytes          # original bytes, stored in S3
    chunks: list[str]    # text and PDF only
    embed_data: bytes    # what is sent to Gemini (WEBP becomes PNG)
    embed_mime: str
    preview: bytes | None = None  # one JPEG frame of a video, so Claude can check it


def safe_name(filename: str | None) -> str:
    name = (filename or "").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    return name[-120:] or "file"


def validate(filename: str | None, data: bytes) -> ValidFile:
    name = safe_name(filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    kind = next((k for k, t in TYPES.items() if ext in t["extensions"]), None)
    if kind is None:
        raise AppError(f'"{name}" is not a supported type. Allowed: {ALLOWED}.', 415)
    limit = TYPES[kind]
    if not data:
        raise AppError(f'"{name}" is empty.')
    if len(data) > limit["maxMB"] * 1024 * 1024:
        raise AppError(f'"{name}" is too large. {limit["label"]} files can be up to {limit["maxMB"]} MB.', 413)
    if not _signature_ok(ext, data):
        raise AppError(f'"{name}" does not look like a real {ext.upper()} file.', 415)

    chunks, embed_data, embed_mime = [], data, MIME[ext]
    if kind == "text":
        chunks = chunk_text(_decode(name, data))
        if not chunks:
            raise AppError(f'"{name}" contains no text.')
    elif kind == "pdf":
        chunks = chunk_text(_pdf_text(name, data, limit["maxPages"]))
        if not chunks:
            raise AppError(f'"{name}" has no readable text. Scanned PDFs are not supported.')
    elif kind == "image":
        embed_data, embed_mime = _check_image(name, ext, data)
    else:
        seconds = _duration(name, ext, data)
        # Small tolerance: encoders pad a "60 second" clip by a few milliseconds.
        if seconds > limit["maxSeconds"] + 0.5:
            raise AppError(
                f'"{name}" is {seconds:.0f} seconds long. {limit["label"]} can be up to {limit["maxSeconds"]} seconds.', 413)
    preview = video_frame(data) if kind == "video" else None
    return ValidFile(name, kind, ext, MIME[ext], data, chunks, embed_data, embed_mime, preview)


def video_frame(data: bytes) -> bytes | None:
    """A JPEG of the middle frame. Optional: without it the video is still indexed."""
    try:
        with av.open(io.BytesIO(data)) as container:
            stream = container.streams.video[0]
            if container.duration:
                container.seek(container.duration // 2)
            frame = next(container.decode(stream))
            img = frame.to_image()
        img.thumbnail((768, 768))
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=80)
        return out.getvalue()
    except Exception:
        return None


def _signature_ok(ext: str, d: bytes) -> bool:
    if ext == "pdf":
        return b"%PDF-" in d[:1024]
    if ext == "png":
        return d.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return d.startswith(b"\xff\xd8\xff")
    if ext == "webp":
        return d[:4] == b"RIFF" and d[8:12] == b"WEBP"
    if ext == "wav":
        return d[:4] == b"RIFF" and d[8:12] == b"WAVE"
    if ext == "mp3":
        return d.startswith(b"ID3") or (len(d) > 1 and d[0] == 0xFF and d[1] & 0xE0 == 0xE0)
    if ext == "mp4":
        return d[4:8] == b"ftyp"
    return True  # txt is checked while decoding


def _decode(name: str, data: bytes) -> str:
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("cp1252")  # older Windows Notepad files
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise AppError(f'"{name}" is not a plain text file.', 415)
    return text


def _pdf_text(name: str, data: bytes, max_pages: int) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise AppError(f'"{name}" is password protected.')
        pages = len(reader.pages)
        if pages > max_pages:
            raise AppError(f'"{name}" has {pages} pages. PDFs can have up to {max_pages} pages.', 413)
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(f'"{name}" could not be read. The PDF may be damaged.') from exc


def _check_image(name: str, ext: str, data: bytes) -> tuple[bytes, str]:
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > MAX_PIXELS:
                raise AppError(f'"{name}" has too many pixels.', 413)
            img.load()
            if ext != "webp":
                return data, MIME[ext]
            # Gemini accepts only PNG and JPEG, so WEBP is converted for the embedding.
            img.thumbnail((1536, 1536))
            out = io.BytesIO()
            img.convert("RGB").save(out, "PNG")
            return out.getvalue(), "image/png"
    except AppError:
        raise
    except Exception as exc:
        raise AppError(f'"{name}" could not be read. The image may be damaged.') from exc


def _duration(name: str, ext: str, data: bytes) -> float:
    try:
        if ext == "mp4":
            seconds = mp4_seconds(data)
        else:
            seconds = (MP3 if ext == "mp3" else WAVE)(io.BytesIO(data)).info.length
    except Exception as exc:
        raise AppError(f'"{name}" could not be read. The file may be damaged.') from exc
    if not seconds or seconds <= 0:
        raise AppError(f'"{name}": could not read its length, so it was not accepted.')
    return seconds


def _boxes(data: bytes, start: int, end: int):
    while start + 8 <= end:
        size, kind = struct.unpack(">I4s", data[start : start + 8])
        header = 8
        if size == 1:
            size, header = struct.unpack(">Q", data[start + 8 : start + 16])[0], 16
        elif size == 0:
            size = end - start
        if size < header or start + size > end:
            raise ValueError("truncated MP4")
        yield kind, start + header, start + size
        start += size


def _header_seconds(data: bytes, pos: int, skip_v0: int, skip_v1: int) -> float:
    """mvhd and mdhd share a layout: version, dates, timescale, duration."""
    if data[pos] == 1:
        scale, length = struct.unpack(">IQ", data[pos + skip_v1 : pos + skip_v1 + 12])
    else:
        scale, length = struct.unpack(">II", data[pos + skip_v0 : pos + skip_v0 + 8])
    return length / scale


def mp4_seconds(data: bytes) -> float:
    """Longest duration declared by the movie header or any track. Needs a video track."""
    longest, has_video = 0.0, False
    for kind, start, end in _boxes(data, 0, len(data)):
        if kind != b"moov":
            continue
        for k, s, e in _boxes(data, start, end):
            if k == b"mvhd":
                longest = max(longest, _header_seconds(data, s, 12, 20))
            elif k == b"trak":
                for k2, s2, e2 in _boxes(data, s, e):
                    if k2 != b"mdia":
                        continue
                    for k3, s3, _ in _boxes(data, s2, e2):
                        if k3 == b"mdhd":
                            longest = max(longest, _header_seconds(data, s3, 12, 20))
                        elif k3 == b"hdlr":
                            has_video |= data[s3 + 8 : s3 + 12] == b"vide"
    if not has_video:
        raise ValueError("no video track")
    return longest
