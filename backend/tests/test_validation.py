import io

import av
import pytest
from PIL import Image
from conftest import image, mp3, mp4, pdf, wav

from app.errors import AppError
from app.validation import safe_name, validate

MB = 1024 * 1024


@pytest.mark.parametrize("name,data,kind,mime", [
    ("a.txt", b"hello world", "text", "text/plain; charset=utf-8"),
    ("a.pdf", pdf(text="Hello"), "pdf", "application/pdf"),
    ("a.png", image(), "image", "image/png"),
    ("a.jpg", image("JPEG"), "image", "image/jpeg"),
    ("a.JPEG", image("JPEG"), "image", "image/jpeg"),
    ("a.webp", image("WEBP"), "image", "image/webp"),
    ("a.mp3", mp3(5), "audio", "audio/mpeg"),
    ("a.wav", wav(5), "audio", "audio/wav"),
    ("a.mp4", mp4(5), "video", "video/mp4"),
])
def test_every_allowed_type_is_accepted(name, data, kind, mime):
    f = validate(name, data)
    assert (f.kind, f.mime) == (kind, mime)


def test_webp_is_converted_for_gemini_but_stored_unchanged():
    data = image("WEBP")
    f = validate("a.webp", data)
    assert f.data == data and f.embed_mime == "image/png" and f.embed_data.startswith(b"\x89PNG")


@pytest.mark.parametrize("name,data,mb", [
    ("a.txt", b"a " * (MB // 2), 1), ("a.png", image() + b"\0" * (5 * MB - len(image())), 5),
    ("a.wav", None, 10), ("a.mp4", None, 20), ("a.pdf", None, 10),
])
def test_one_byte_over_the_size_limit_is_rejected(name, data, mb):
    if data:
        assert len(data) == mb * MB
        validate(name, data)  # exactly at the limit is fine
    with pytest.raises(AppError, match=f"up to {mb} MB") as e:
        validate(name, b"x" * (mb * MB + 1))
    assert e.value.status == 413


@pytest.mark.parametrize("name,make,limit", [("a.mp3", mp3, 60), ("a.wav", wav, 60), ("a.mp4", mp4, 30)])
def test_duration_limit(name, make, limit):
    validate(name, make(limit))
    with pytest.raises(AppError, match=f"up to {limit} seconds"):
        validate(name, make(limit + 2))


def test_video_cannot_hide_its_length_in_a_track():
    with pytest.raises(AppError, match="up to 30 seconds"):
        validate("a.mp4", mp4(5, track_seconds=90))


def test_mp4_without_video_or_length_is_rejected():
    with pytest.raises(AppError):
        validate("a.mp4", mp4(5, handler=b"soun"))
    with pytest.raises(AppError, match="length"):
        validate("a.mp4", mp4(0))


def test_pdf_page_limit():
    with pytest.raises(AppError, match="no readable text"):
        validate("a.pdf", pdf(50))  # 50 pages pass the page check; blank pages have no text
    with pytest.raises(AppError, match="has 51 pages"):
        validate("a.pdf", pdf(51))


def test_locked_and_damaged_pdfs():
    with pytest.raises(AppError, match="password"):
        validate("a.pdf", pdf(password="x"))
    with pytest.raises(AppError, match="damaged"):
        validate("a.pdf", b"%PDF-1.4 broken")


@pytest.mark.parametrize("name", ["a.exe", "a.gif", "a.mov", "noextension", "", None, "a.png.exe"])
def test_unsupported_types(name):
    with pytest.raises(AppError, match="not a supported type"):
        validate(name, b"data")


@pytest.mark.parametrize("name", ["a.png", "a.jpg", "a.webp", "a.mp3", "a.wav", "a.mp4", "a.pdf"])
def test_renamed_file_is_rejected(name):
    with pytest.raises(AppError, match="does not look like"):
        validate(name, b"MZ this is really a program")


@pytest.mark.parametrize("name,data", [
    ("a.png", image()[:40]), ("a.mp4", mp4(5)[:40]), ("a.wav", wav(1)[:20]), ("a.mp3", b"ID3 nothing here")])
def test_truncated_media_is_rejected(name, data):
    with pytest.raises(AppError):
        validate(name, data)


@pytest.mark.parametrize("name", ["a.txt", "a.png", "a.mp4"])
def test_empty_file(name):
    with pytest.raises(AppError, match="empty"):
        validate(name, b"")


def test_text_encodings():
    assert validate("a.txt", "\ufeffcafé".encode("utf-8")).chunks == ["café"]
    assert validate("a.txt", "café".encode("utf-16")).chunks == ["café"]
    assert validate("a.txt", "café".encode("cp1252")).chunks == ["café"]
    with pytest.raises(AppError, match="not a plain text"):
        validate("a.txt", b"a\0b")
    with pytest.raises(AppError, match="no text"):
        validate("a.txt", b"  \n ")


def test_unsafe_names_are_cleaned():
    assert safe_name("../../etc/pass\nwd.txt") == "passwd.txt"
    assert safe_name("C:\\x\\y.png") == "y.png"
    assert len(safe_name("a" * 500 + ".txt")) == 120


def real_mp4(seconds=2, color=(200, 30, 30)):
    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as c:
        stream = c.add_stream("libx264", rate=5)
        stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
        for _ in range(seconds * 5):
            for packet in stream.encode(av.VideoFrame.from_image(Image.new("RGB", (64, 48), color))):
                c.mux(packet)
        for packet in stream.encode():
            c.mux(packet)
    return out.getvalue()


def test_real_video_gets_a_preview_frame():
    f = validate("a.mp4", real_mp4())
    assert f.preview[:2] == bytes([0xFF, 0xD8])  # JPEG
    with Image.open(io.BytesIO(f.preview)) as frame:
        assert frame.size == (64, 48) and frame.getpixel((32, 24))[0] > 150


def test_video_without_a_readable_frame_is_still_accepted():
    assert validate("a.mp4", mp4(5)).preview is None
