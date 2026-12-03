import pytest

from app.chunking import MAX_CHUNK_CHARS, chunk_text


@pytest.mark.parametrize("words,chunks", [(0, 0), (1, 1), (500, 1), (501, 2), (950, 2), (951, 3)])
def test_number_of_chunks(words, chunks):
    assert len(chunk_text(" ".join(f"w{i}" for i in range(words)))) == chunks


def test_500_words_with_50_overlap_and_nothing_lost():
    words = [f"w{i}" for i in range(1200)]
    chunks = [c.split() for c in chunk_text(" ".join(words))]
    assert len(chunks[0]) == 500
    assert chunks[0][-50:] == chunks[1][:50]
    assert set(words) == {w for c in chunks for w in c}


def test_text_without_spaces_stays_under_the_gemini_limit():
    chunks = chunk_text("字" * 20000)
    assert all(len(c) <= MAX_CHUNK_CHARS for c in chunks) and "".join(chunks) == "字" * 20000
