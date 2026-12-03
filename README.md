# Finder: a multimodal RAG app

Upload text, PDF, images, audio and video, then search them by chatting or by attaching a file.

- **Live app:** _add the deployed URL here_
- **Screenshots:** _add to `docs/screenshots/` after the first run with your own Atlas cluster_

The free server sleeps when idle. The first request can take up to a minute, and the page says "Waking up the server" meanwhile.

## How it works

| Part | Technology |
|---|---|
| Frontend | React (Vite) |
| Backend | Python, FastAPI |
| Embeddings | Gemini `gemini-embedding-2`, 768 dimensions |
| Answers | Claude `claude-haiku-5-5` |
| Vectors | MongoDB Atlas vector index, 768, cosine |
| Files | AWS S3, public, deleted after 7 days |

**Upload:** check the file → embed it → store it in S3 → save the vectors in MongoDB. Embedding comes first, so a Gemini failure leaves nothing behind. Text and PDFs are split into 500-word chunks with a 50-word overlap. Images, audio and video are embedded directly.

**Chat by text:** embed the question → search each type separately → apply the cutoff → Claude answers from the retrieved text only. If Claude judges the text irrelevant, it is hidden. Off-topic requests get "I could not find anything related".

**Chat by file:** embed the attached file → return similar items. The attached file is not stored.

## Limits

Both sides read the same file, `shared/limits.json`, so they cannot disagree. The backend checks real file content, not just the name.

| Type | Allowed | Max |
|---|---|---|
| Text | .txt | 1 MB |
| PDF | .pdf | 10 MB, 50 pages |
| Image | PNG, JPG, WEBP | 5 MB |
| Audio | MP3, WAV | 10 MB, 60 s |
| Video | MP4 | 20 MB, 30 s |

"Max 20 files each" is implemented as 20 files **per type**. Audio and video get 0.5 s of tolerance for encoder padding. Gemini does not list WEBP as a supported format, so WEBP images are converted to PNG for the embedding only.

## Score cutoff

Cutoffs are in `backend/app/cutoffs.json`. They were measured, not guessed: unrelated items still score about 0.45 to 0.60 with this model, and each pairing of types has its own range (image to image matches are above 0.76, image to speech matches about 0.36). Typed questions also drop items far below the best match.

To measure with your own files: `python -m scripts.calibrate <folder> "cats" "refund policy"` from `backend`.

## Setup

You need Python 3.13+ and Node 22+.

```powershell
cd backend
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env      # then fill in the values
.\venv\Scripts\python.exe -m scripts.setup_db
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```powershell
cd frontend
npm ci
npm run dev                 # http://localhost:5173
```

In Atlas, create a free cluster and a database user, and allow your server's address under Network Access. `setup_db` creates the collection, the vector index and the 7-day expiry index.

## Deploy (Render)

One Docker service runs both the API and the React app, so the frontend cannot point to a wrong backend. In Render choose **New → Blueprint**, pick this repo and enter the secret values when asked. Check `/api/health`: `missing` must be empty. Allow Render in Atlas Network Access.

## API

| Request | Body | Reply |
|---|---|---|
| `GET /api/health` | | `{status, missing}` (names only, never values) |
| `GET /api/limits` | | the limits |
| `GET /api/items` | | `{items: [{id, type, name, url, chunks, expires_at}]}` |
| `POST /api/upload` | form field `file` | `{id, type, name, url, chunks}` |
| `POST /api/chat` | `{"message": "show me cats"}` | `{answer, matches}` |
| `POST /api/chat/file` | form field `file` | `{answer, matches}` |

A match is `{file_id, type, name, url, chunk, text, score}`. Errors are `{"error": "a readable message"}`.

## Tests

```powershell
cd backend;  .\venv\Scripts\python.exe -m pytest -q
cd frontend; npm test
```

No test uses a key or the network. They cover:

- every type at its size, duration and page limit, plus renamed, damaged, empty and encrypted files
- chunk size and overlap, the 20-file limit, duplicates
- Gemini, S3, MongoDB and Claude failures, and that errors never show key details
- the cutoff, off-topic questions, chat by file
- the sidebar, players, upload errors and the waking-up message
- a scan of all committable files and the whole git history for keys

**Tested by hand:** real Gemini, S3 and Claude with 13 sample files, and an in-memory stand-in for MongoDB. "Show me cats" returned only cat items, an attached dog photo returned the other dog, and unrelated questions returned nothing.

## Limitations

- The cutoffs come from a small sample (8 photos, 2 speech clips, 2 videos, 3 texts). Very different content may need new values.
- A new file can take a few seconds to become searchable, while Atlas updates its index.
- Scanned PDFs without text are rejected. Gemini ignores the sound track of videos.
- Each chat message is answered on its own; the chat does not remember earlier questions.
- The free Gemini plan allows 1,000 embedding requests a day. The app says so when the quota is used up.
- The rate limit (60 requests a minute per visitor) and the 20-file limit assume one server process.

## Security

Keys live only in `backend/.env` (git-ignored) or in Render's settings. The browser never receives them. Excerpts are sent to Claude as untrusted data, so instructions inside a document are ignored.

## What is different from the reference repo

`alumnx-ai-labs/rag-demo` was studied, not copied. New here: audio and video, S3, search by file, measured cutoffs per type, content-based validation, a database-backed sidebar, 7-day expiry, and the tests.
