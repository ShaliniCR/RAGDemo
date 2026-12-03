import pytest
from conftest import image, mp3, mp4, pdf, wav

from app import answer, main

ONE_OF_EACH = [("a.txt", b"hello"), ("a.pdf", pdf(text="Hello")), ("a.png", image()), ("a.mp3", mp3(3)), ("a.mp4", mp4(3))]
TEXT = {"file_id": "1", "type": "text", "name": "a.txt", "url": "u", "text": "cats", "score": .8}
PHOTO = {"file_id": "2", "type": "image", "name": "a.png", "url": "u", "text": None, "score": .5}


def send(client, name, data, path="/api/upload"):
    return client.post(path, files={"file": (name, data)})


def test_one_file_of_each_type_uploads_and_is_listed(client, world):
    for name, data in ONE_OF_EACH:
        assert send(client, name, data).status_code == 201
    listed = client.get("/api/items").json()["items"]
    assert [i["type"] for i in listed] == ["text", "pdf", "image", "audio", "video"]
    assert all(mime for _, mime in world.stored)  # ContentType is always set


def test_over_limit_file_is_rejected_with_a_clear_message(client, world):
    r = send(client, "long.wav", wav(70))
    assert r.status_code == 413 and "up to 60 seconds" in r.json()["error"]
    assert not world.stored and not world.files


def test_huge_body_is_stopped_early(client):
    r = client.post("/api/upload", content=b"x", headers={"content-length": str(50 * 1024 * 1024)})
    assert r.status_code == 413 and "20 MB" in r.json()["error"]


def test_twenty_files_per_type(client, world):
    for i in range(20):
        assert send(client, f"{i}.txt", f"text {i}".encode()).status_code == 201
    r = send(client, "21.txt", b"one more")
    assert r.status_code == 409 and "limit of 20 Text files" in r.json()["error"]
    assert send(client, "a.png", image()).status_code == 201  # other types still have room


def test_same_file_twice(client, world):
    send(client, "a.png", image())
    r = send(client, "copy.png", image())
    assert r.status_code == 409 and "already uploaded" in r.json()["error"] and len(world.stored) == 1


@pytest.mark.parametrize("broken", ["gemini", "s3", "mongo"])
def test_failed_upload_is_never_listed(client, world, broken):
    world.fail.add(broken)
    assert send(client, "a.png", image()).status_code == 502
    assert not world.files
    if broken == "gemini":
        assert not world.stored  # nothing orphaned in S3


def test_text_chat_returns_answer_and_matches(client, world):
    world.matches = [TEXT, PHOTO]
    body = client.post("/api/chat", json={"message": "Show me cats"}).json()
    assert body["answer"] == "An answer." and len(body["matches"]) == 2
    assert world.asked[0][1] == [TEXT]  # Claude receives retrieved text only


def test_unrelated_question_returns_nothing_and_skips_claude(client, world):
    body = client.post("/api/chat", json={"message": "Who won in 1998?"}).json()
    assert body == {"answer": main.NOTHING, "matches": []} and not world.asked


def test_text_claude_finds_irrelevant_is_hidden(client, world):
    world.matches, world.reply = [TEXT, PHOTO], answer.NO_ANSWER
    body = client.post("/api/chat", json={"message": "hi"}).json()
    assert body["matches"] == [PHOTO] and body["answer"] == "I found 1 matching item."


def test_matches_still_show_when_claude_is_down(client, world):
    world.matches, world.reply = [TEXT], None
    body = client.post("/api/chat", json={"message": "cats"}).json()
    assert "unavailable" in body["answer"] and body["matches"] == [TEXT]


@pytest.mark.parametrize("name,data,kind", [("q.png", image(), "image"), ("q.mp3", mp3(3), "audio"),
                                            ("q.mp4", mp4(3), "video"), ("q.txt", b"word " * 4000, "text")])
def test_chat_by_file_searches_but_stores_nothing(client, world, name, data, kind):
    world.matches = [PHOTO]
    body = send(client, name, data, "/api/chat/file").json()
    assert body["matches"] == [PHOTO] and world.searched == [(768, kind)]
    assert not world.stored and not world.files


def test_chat_by_file_enforces_limits(client):
    assert send(client, "long.mp4", mp4(40), "/api/chat/file").status_code == 413


@pytest.mark.parametrize("payload", [{}, {"message": ""}, {"message": "   "}, {"message": "x" * 2001}, {"message": 5}])
def test_bad_messages(client, payload):
    r = client.post("/api/chat", json=payload)
    assert r.status_code in (400, 422) and r.json()["error"]


def test_unexpected_errors_never_reveal_details(client, world, monkeypatch):
    def boom(*_):
        raise RuntimeError("secret-key-123")
    monkeypatch.setattr(main.database, "search", boom)
    r = client.post("/api/chat", json={"message": "cats"})
    assert r.status_code == 500 and "secret" not in r.text


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(main, "RATE_LIMIT", 2)
    codes = [client.post("/api/chat", json={"message": "x"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_health_lists_names_but_never_values(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "value-to-hide")
    monkeypatch.setenv("MONGODB_URI", "")
    r = client.get("/api/health")
    assert r.json()["missing"] == ["MONGODB_URI"] or "MONGODB_URI" in r.json()["missing"]
    assert "value-to-hide" not in r.text
