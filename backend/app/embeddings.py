"""Gemini embeddings: text, images, audio and video share one 768-number space."""
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from google import genai
from google.genai import errors, types

from .config import EMBEDDING_DIM, EMBEDDING_MODEL, env
from .errors import AppError

BATCH = 20
RETRYABLE = {429, 500, 502, 503, 504}


def _daily_quota(exc: errors.APIError) -> bool:
    return exc.code == 429 and "PerDay" in str(exc.details)


@lru_cache
def _client() -> genai.Client:
    return genai.Client(api_key=env("GEMINI_API_KEY"))


def _embed(contents: list[types.Content]) -> list[list[float]]:
    for attempt in range(5):
        try:
            result = _client().models.embed_content(
                model=EMBEDDING_MODEL,
                contents=contents,
                config=types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIM),
            )
            vectors = [e.values for e in result.embeddings]
            if len(vectors) != len(contents) or any(len(v) != EMBEDDING_DIM for v in vectors):
                raise AppError("The embedding service returned an unexpected result. Please try again.", 502)
            return vectors
        except errors.APIError as exc:
            if _daily_quota(exc):
                print("gemini error: daily quota used up")
                raise AppError("Today's free Gemini embedding quota is used up. Please try again tomorrow.", 503) from None
            if exc.code not in RETRYABLE or attempt == 4:
                print(f"gemini error: HTTP {exc.code}")  # never log the message: it may echo the key
                if exc.code == 429:
                    raise AppError("The embedding service is busy. Please try again in a minute.", 503) from None
                if exc.code == 400:
                    raise AppError("The embedding service could not process this content.", 422) from None
                raise AppError("The embedding service is unavailable right now.", 502) from None
            time.sleep(2**attempt + random.random())
    raise AssertionError("unreachable")


def _text(text: str) -> types.Content:
    # A separate Content per input: a plain list would be merged into ONE vector.
    return types.Content(parts=[types.Part.from_text(text=text)])


LEAD_IN = re.compile(
    r"^(please\s+)?((can|could) you\s+)?(show|find|get|give|display|search)(\s+me|\s+for)?(\s+(all|any|some|the|my|an?))*\s+(?!(me|for)$)", re.I)


def clean_query(question: str) -> str:
    """"Show me cats" -> "cats": the lead-in only blurs the similarity scores."""
    question = question.strip()
    return LEAD_IN.sub("", question).strip() or question


@lru_cache(maxsize=256)  # repeated questions do not spend quota
def embed_query(question: str) -> list[float]:
    return _embed([_text(f"task: search result | query: {clean_query(question)}")])[0]


def embed_documents(chunks: list[str], title: str) -> list[list[float]]:
    contents = [_text(f"title: {title} | text: {chunk}") for chunk in chunks]
    batches = [contents[i : i + BATCH] for i in range(0, len(contents), BATCH)]
    with ThreadPoolExecutor(4) as pool:
        return [vector for batch in pool.map(_embed, batches) for vector in batch]


def embed_media(data: bytes, mime: str) -> list[float]:
    return _embed([types.Content(parts=[types.Part.from_bytes(data=data, mime_type=mime)])])[0]
