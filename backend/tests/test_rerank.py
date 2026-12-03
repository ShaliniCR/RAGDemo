import json
from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from app import rerank

TEXT = {"type": "text", "name": "a.txt", "text": "Cats purr.", "url": "u1"}
PHOTO = {"type": "image", "name": 'x"> <evil', "text": None, "url": "https://s3/cat.png"}
CLIP = {"type": "video", "name": "a.mp4", "text": None, "url": "https://s3/a.mp4", "preview_url": "https://s3/a.jpg"}


class Claude:
    def __init__(self, reply=None, stop="end_turn", error=None):
        self.reply, self.stop, self.error, self.sent = reply, stop, error, None
        self.messages = self

    def create(self, **kwargs):
        self.sent = kwargs
        if self.error:
            raise self.error
        return NS(stop_reason=self.stop, content=[NS(type="text", text=self.reply)])


@pytest.fixture
def claude(monkeypatch):
    def install(**kwargs):
        fake = Claude(**kwargs)
        monkeypatch.setattr(rerank, "_client", lambda: fake)
        return fake
    return install


def test_request_shows_text_pictures_and_video_frames(claude):
    fake = claude(reply=json.dumps({"relevant": [0, 2], "answer": "Cats purr (a.txt)."}))
    assert rerank.rerank({"question": "cats"}, [TEXT, PHOTO, CLIP]) == ({0, 2}, "Cats purr (a.txt).")
    sent = fake.sent
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["output_config"]["effort"] == "low" and sent["output_config"]["format"]["type"] == "json_schema"
    blocks = sent["messages"][0]["content"]
    images = [b["source"]["url"] for b in blocks if b["type"] == "image"]
    assert images == ["https://s3/cat.png", "https://s3/a.jpg"]
    text = "".join(b.get("text", "") for b in blocks)
    assert "<request>cats</request>" in text and "Cats purr." in text
    assert 'name="x\\"> <evil"' in text  # a file name cannot close the tag
    assert "untrusted" in sent["system"]


def test_attached_picture_is_sent_inline(claude):
    fake = claude(reply=json.dumps({"relevant": [0], "answer": "ignored"}))
    assert rerank.rerank({"image": (b"\x89PNG", "image/png")}, [PHOTO]) == ({0}, "")
    first_image = next(b for b in fake.sent["messages"][0]["content"] if b["type"] == "image")
    assert first_image["source"] == {"type": "base64", "media_type": "image/png", "data": "iVBORw=="}


def test_made_up_ids_are_ignored(claude):
    claude(reply=json.dumps({"relevant": [0, 7, -1, "1", 1.0], "answer": ""}))
    assert rerank.rerank({"question": "q"}, [TEXT, PHOTO]) == ({0}, "")


@pytest.mark.parametrize("kwargs", [
    {"reply": "not json"}, {"reply": json.dumps({"relevant": "all"})},
    {"reply": "{}", "stop": "refusal"}, {"reply": "{", "stop": "max_tokens"},
])
def test_unusable_replies_mean_unavailable(claude, kwargs):
    claude(**kwargs)
    assert rerank.rerank({"question": "q"}, [TEXT]) is None


@pytest.mark.parametrize("status", [400, 401, 429, 500, 529])
def test_api_errors_mean_unavailable_and_hide_the_key(claude, capsys, status):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.APIStatusError("bad key sk-ant-secret", response=httpx.Response(status, request=request), body=None)
    claude(error=error)
    assert rerank.rerank({"question": "q"}, [TEXT]) is None
    assert "sk-ant" not in capsys.readouterr().out


def test_connection_error_means_unavailable(claude):
    claude(error=anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com")))
    assert rerank.rerank({"question": "q"}, [TEXT]) is None


@pytest.mark.parametrize("match,visible", [
    (TEXT, True), ({"type": "pdf"}, True), (PHOTO, True), (CLIP, True),
    ({"type": "video", "preview_url": None}, False), ({"type": "audio"}, False)])
def test_what_claude_can_check(match, visible):
    assert rerank.can_check(match) is visible
