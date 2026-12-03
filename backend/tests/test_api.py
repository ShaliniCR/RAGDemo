import pytest
from conftest import image, mp3, mp4, pdf, wav

from app import main

ONE_OF_EACH = [("a.txt", b"hello"), ("a.pdf", pdf(text="Hello")), ("a.png", image()), ("a.mp3", mp3(3)), ("a.mp4", mp4(3))]
TEXT = {"file_id": "1", "type": "text", "name": "a.txt", "url": "u", "text": "cats", "score": .8, "strict": True}
PHOTO = {"file_id": "2", "type": "image", "name": "a.png", "url": "u", "text": None, "score": .6, "strict": True}
WEAK = {"file_id": "3", "type": "image", "name": "weak.png", "url": "u", "text": None, "score": .56, "strict": False}
SOUND = {"file_id": "4", "type": "audio", "name": "a.mp3", "url": "u", "text": None, "score": .6, "strict": True}
SOUND_WEAK = {"file_id": "5", "type": "audio", "name": "b.mp3", "url": "u", "text": None, "score": .4, "strict": False}
CLIP = {"file_id": "6", "type": "video", "name": "a.mp4", "url": "u", "preview_url": "p.jpg", "text": None, "score": .6, "strict": True}


def names(body):
    return [m["name"] for m in body["matches"]]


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
    world.matches = [TEXT, PHOTO, CLIP]
    body = client.post("/api/chat", json={"message": "Show me cats"}).json()
    assert body["answer"] == "An answer." and names(body) == ["a.txt", "a.png", "a.mp4"] and body["checked"]
    assert "strict" not in body["matches"][0]


def test_claude_checks_every_visible_candidate_and_drops_the_irrelevant(client, world):
    world.matches, world.relevant = [TEXT, PHOTO, WEAK, CLIP], {"a.png", "weak.png"}
    body = client.post("/api/chat", json={"message": "cats"}).json()
    assert world.asked == [({"question": "cats"}, ["a.txt", "a.png", "weak.png", "a.mp4"])]
    assert names(body) == ["a.png", "weak.png"]  # a weak match Claude approves is kept


def test_audio_is_never_sent_to_claude_and_uses_the_strict_cutoff(client, world):
    world.matches, world.relevant = [PHOTO, SOUND, SOUND_WEAK], set()
    body = client.post("/api/chat", json={"message": "cats"}).json()
    assert world.asked[0][1] == ["a.png"] and names(body) == ["a.mp3"]


def test_answer_comes_only_from_text(client, world):
    world.matches = [PHOTO]
    body = client.post("/api/chat", json={"message": "cats"}).json()
    assert body["answer"] == "I found 1 matching item."


def test_unrelated_question_returns_nothing(client, world):
    world.matches, world.relevant = [TEXT, WEAK], set()
    body = client.post("/api/chat", json={"message": "Who won in 1998?"}).json()
    assert body["answer"] == main.NOTHING and body["matches"] == []


def test_no_candidates_skips_claude(client, world):
    body = client.post("/api/chat", json={"message": "hello"}).json()
    assert body["matches"] == [] and not world.asked


def test_when_claude_is_down_only_strict_matches_show(client, world):
    world.matches = [TEXT, WEAK, SOUND_WEAK]
    world.fail.add("claude")
    body = client.post("/api/chat", json={"message": "cats"}).json()
    assert names(body) == ["a.txt"] and body["answer"] == main.CHECK_DOWN and not body["checked"]


@pytest.mark.parametrize("name,data,kind", [("q.png", image(), "image"), ("q.mp3", mp3(3), "audio"),
                                            ("q.mp4", mp4(3), "video"), ("q.txt", b"word " * 4000, "text")])
def test_chat_by_file_searches_but_stores_nothing(client, world, name, data, kind):
    world.matches = [PHOTO]
    body = send(client, name, data, "/api/chat/file").json()
    assert names(body) == ["a.png"] and world.searched == [(768, kind)]
    assert not world.stored and not world.files


def test_attached_picture_is_shown_to_claude(client, world):
    world.matches, world.relevant = [PHOTO, WEAK], {"weak.png"}
    body = send(client, "q.png", image(), "/api/chat/file").json()
    query = world.asked[0][0]
    assert query["image"][1] == "image/png" and query["image"][0].startswith(b"\x89PNG")
    assert names(body) == ["weak.png"]


def test_attached_audio_uses_the_strict_cutoff_only(client, world):
    world.matches = [PHOTO, WEAK]
    body = send(client, "q.mp3", mp3(3), "/api/chat/file").json()
    assert not world.asked and names(body) == ["a.png"]


def test_attached_text_is_checked_with_its_first_chunk(client, world):
    world.matches = [TEXT]
    send(client, "q.txt", b"cats purr", "/api/chat/file")
    assert world.asked[0][0] == {"text": "cats purr"}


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
