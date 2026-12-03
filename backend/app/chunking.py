CHUNK_WORDS = 500
OVERLAP_WORDS = 50
# 500 English words are about 3,000 characters. This cap only matters for text without
# spaces (Chinese, base64...), where one "word" could exceed Gemini's 8,192-token limit.
MAX_CHUNK_CHARS = 6000


def chunk_text(text: str) -> list[str]:
    words = text.split()
    chunks = []
    start = 0
    while start < len(words):
        piece = " ".join(words[start : start + CHUNK_WORDS])
        chunks += [piece[i : i + MAX_CHUNK_CHARS] for i in range(0, len(piece), MAX_CHUNK_CHARS)]
        if start + CHUNK_WORDS >= len(words):
            break  # the tail is already covered; avoid an overlap-only chunk
        start += CHUNK_WORDS - OVERLAP_WORDS
    return chunks
