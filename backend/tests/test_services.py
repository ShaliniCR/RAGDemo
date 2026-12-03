from types import SimpleNamespace as NS

import pytest
from google.genai import errors
from pymongo.errors import AutoReconnect

from app import database, embeddings, storage
from app.errors import AppError


class Gemini:
    def __init__(self, *results):
        self.results, self.calls, self.models = list(results), [], self

    def embed_content(self, model, contents, config):
        self.calls.append((model, contents, config))
        if self.results and isinstance(self.results[0], Exception):
            raise self.results.pop(0)
        return NS(embeddings=[NS(values=[0.1] * 768) for _ in contents])


def api_error(code, message="bad key AQ.secret"):
    return errors.APIError(code, {"error": {"code": code, "message": message}})


@pytest.fixture
def gemini(monkeypatch):
    def install(*results):
        fake = Gemini(*results)
        monkeypatch.setattr(embeddings, "_client", lambda: fake)
        monkeypatch.setattr(embeddings.time, "sleep", lambda s: None)
        embeddings.embed_query.cache_clear()
        return fake
    return install


def test_gemini_model_size_and_separate_vectors(gemini):
    fake = gemini()
    assert len(embeddings.embed_documents(["c"] * 45, "a.txt")) == 45
    assert len(fake.calls) == 3  # batches of 20
    model, contents, config = fake.calls[0]
    assert model == "gemini-embedding-2" and config.output_dimensionality == 768
    assert contents[0].parts[0].text == "title: a.txt | text: c"


def test_repeated_question_uses_one_request(gemini):
    fake = gemini()
    embeddings.embed_query("cats"), embeddings.embed_query("cats")
    assert len(fake.calls) == 1 and fake.calls[0][1][0].parts[0].text.startswith("task: search result | query:")


def test_gemini_retries_then_succeeds(gemini):
    fake = gemini(api_error(503), api_error(429))
    assert len(embeddings.embed_media(b"x", "image/png")) == 768 and len(fake.calls) == 3


def test_daily_quota_is_not_retried(gemini):
    fake = gemini(api_error(429, "limit: RequestsPerDay"))
    with pytest.raises(AppError, match="try again tomorrow"):
        embeddings.embed_media(b"x", "image/png")
    assert len(fake.calls) == 1


def test_gemini_error_hides_the_key(gemini, capsys):
    gemini(api_error(403))
    with pytest.raises(AppError) as e:
        embeddings.embed_media(b"x", "image/png")
    assert "AQ." not in e.value.message + capsys.readouterr().out


def test_s3_key_content_type_and_no_acl(monkeypatch):
    sent = {}
    monkeypatch.setattr(storage, "_client", lambda: NS(put_object=lambda **kw: sent.update(kw)))
    for k, v in {"S3_BUCKET": "b", "S3_REGION": "r", "S3_OWNER": "My Name!"}.items():
        monkeypatch.setenv(k, v)
    url = storage.upload(b"x", "png", "image/png")
    assert sent["Key"].startswith("rag-demo/my-name/") and sent["Key"].endswith(".png")
    assert sent["ContentType"] == "image/png" and "ACL" not in sent
    assert url == f"https://b.s3.r.amazonaws.com/{sent['Key']}"


class Rows:
    def __init__(self, cosine):
        self.cosine, self.filters = cosine, []

    def aggregate(self, pipeline):
        stage = pipeline[0]["$vectorSearch"]
        self.filters.append(stage["filter"])
        kind = stage["filter"]["type"]["$in"][0]
        return [{"type": kind, "name": kind, "score": (1 + self.cosine[kind]) / 2}]


def test_cutoffs_are_applied_per_type(monkeypatch):
    col = Rows(dict(text=.60, image=.61, audio=.57, video=.50))
    monkeypatch.setattr(database, "collection", lambda: col)
    found = database.search([0.1] * 768, "question")
    assert [(m["type"], m["score"], m["strict"]) for m in found] == [
        ("text", .6, False), ("image", .61, True), ("audio", .57, True)]  # video is below both floors
    assert all("expires_at" in f for f in col.filters)  # expired files never match


def test_strict_needs_to_be_close_to_the_best_for_questions():
    rows = [{"score": s} for s in (.80, .70, .62)]
    marked = database.apply_cutoff(rows, "question", "image")
    assert [r["strict"] for r in marked] == [True, True, False]


def test_identical_copy_does_not_hide_similar_pictures():
    rows = [{"score": s} for s in (1.0, .82, .70)]
    assert [r["strict"] for r in database.apply_cutoff(rows, "image", "image")] == [True, True, False]


@pytest.mark.parametrize("row", ["question", "document", "visual", "audio"])
def test_candidate_floor_is_never_above_strict(row):
    for group in database.SEARCH_GROUPS:
        assert database.CUTOFFS["candidate"][row][group] <= database.CUTOFFS["strict"][row][group]


def test_audio_candidates_are_strict_only():
    """Claude cannot listen, so audio must not get the wider net."""
    for row in database.CUTOFFS["strict"]:
        assert database.CUTOFFS["candidate"][row]["audio"] == database.CUTOFFS["strict"][row]["audio"]
    assert database.CUTOFFS["candidate"]["audio"] == database.CUTOFFS["strict"]["audio"]


@pytest.mark.parametrize("kind", ["question", "text", "pdf", "image", "audio", "video"])
def test_every_query_type_has_cutoffs(kind):
    for level in ("strict", "candidate"):
        assert set(database.CUTOFFS[level][database.QUERY_ROW[kind]]) == set(database.SEARCH_GROUPS)


@pytest.mark.parametrize("raw,clean", [
    ("Show me cats", "cats"), ("please find me all the dogs", "dogs"), ("Can you show me a car", "car"), ("find an apple", "apple"),
    ("What is the refund policy?", "What is the refund policy?"), ("show me", "show me"), ("showers", "showers")])
def test_lead_in_is_removed(raw, clean):
    assert embeddings.clean_query(raw) == clean


def test_partial_save_is_cleaned_up(monkeypatch):
    deleted = []

    def broken(_):
        raise AutoReconnect("host.secret.mongodb.net")
    monkeypatch.setattr(database, "collection", lambda: NS(insert_many=broken, delete_many=deleted.append))
    with pytest.raises(AppError) as e:
        database.save("id1", "text", "a", "u", "s", [[.1]], ["t"])
    assert deleted == [{"file_id": "id1"}] and "secret" not in e.value.message


def test_files_expire_after_seven_days(monkeypatch):
    docs = []
    monkeypatch.setattr(database, "collection", lambda: NS(insert_many=docs.extend))
    database.save("id1", "image", "a", "u", "s", [[.1]], [])
    assert (docs[0]["expires_at"] - docs[0]["created_at"]).days == 7
