# Finder: a multimodal RAG app

Upload text, PDF, images, audio and video, then search them by chatting or by attaching a file.

- **Live app:** https://multimodal-rag-1syt.onrender.com
- **Repo:** https://github.com/ShaliniCR/RAGDemo

The free server sleeps when idle. The first request can take up to a minute, and the page says "Waking up the server" meanwhile.

## Screenshots

"Show me cats": Claude's answer, thumbnails, audio and video players.

![Show me cats](docs/screenshots/show-me-cats.jpg)

An attached dog photo finds similar pictures, a 6 MB image is rejected (left), and an unrelated question returns nothing.

![Similar pictures, limit message, unrelated question](docs/screenshots/similar-limit-unrelated.jpg)

The sidebar is still there after a page refresh, because it is loaded from MongoDB.

![Sidebar after refresh](docs/screenshots/sidebar-after-refresh.jpg)

The sample photos come from Wikimedia Commons: Cat03, Cat November 2010-1a, YellowLabradorLooking new, Golde33443, 2015 Mazda MX-5 ND, Tour Eiffel Wikimedia Commons. See each file's page there for its author and licence. The video is made from "Felis catus-cat on snow".

## How it works

| Part | Technology |
|---|---|
| Frontend | React (Vite) |
| Backend | Python, FastAPI |
| Embeddings | Gemini `gemini-embedding-2`, 768 dimensions |
| Reranking and answers | Claude `claude-haiku-5-5` |
| Vectors | MongoDB Atlas vector index, 768, cosine |
| Files | AWS S3, public, deleted after 7 days |

**Upload:** check the file → embed it → store it in S3 → save the vectors in MongoDB. Embedding comes first, so a Gemini failure leaves nothing behind. Text and PDFs are split into 500-word chunks with a 50-word overlap. Images, audio and video are embedded directly. For videos, one middle frame is also saved, so Claude can check them and the player has a poster.

**Chat by text:** embed the question → search each type separately with a wide score cutoff → **Claude reranks**: it reads each text excerpt and looks at each picture and video frame, and keeps only the relevant ones → in the same call it writes the answer from the relevant text only. When only pictures or media match, the reply just counts them. Off-topic requests get "I could not find anything related".

**Chat by file:** embed the attached file → search → Claude compares the attached picture, video frame or text with each candidate. The attached file is not stored.

**Where Claude cannot judge:** Claude cannot listen to audio, so audio results, and searches with an attached audio file, use the stricter measured cutoff. If Claude is unavailable, everything falls back to the strict cutoff and the reply says so (`"checked": false`).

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

There are two levels. `candidate` is a wider net, because Claude checks those items. `strict` is used for audio and when Claude is unavailable. With the reranker, "kittens" now also finds a cat photo scoring 0.58, and "puppy" finds a dog scoring 0.60, while "hello" (12 candidates) and "show me elephants" still return nothing.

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
| `POST /api/chat` | `{"message": "show me cats"}` | `{answer, matches, checked}` |
| `POST /api/chat/file` | form field `file` | `{answer, matches, checked}` |

A match is `{file_id, type, name, url, preview_url, chunk, text, score}`. `checked` says whether Claude reranked the results. Errors are `{"error": "a readable message"}`.

## Tests

```powershell
cd backend;  .\venv\Scripts\python.exe -m pytest -q
cd frontend; npm test
```

No test uses a key or the network. They cover:

- every type at its size, duration and page limit, plus renamed, damaged, empty and encrypted files
- chunk size and overlap, the 20-file limit, duplicates
- the reranker: what Claude is shown, made-up ids, refusals and API errors, audio never sent to it, and the fallback
- Gemini, S3, MongoDB and Claude failures, and that errors never show key details
- the cutoff, off-topic questions, chat by file
- the sidebar, players, upload errors and the waking-up message
- a scan of all committable files and the whole git history for keys

**Tested live** with real Gemini, S3, Claude and MongoDB Atlas, using 14 sample files (6 images, 2 audio, 2 video, 3 text, 1 PDF):

| Check | Result |
|---|---|
| One file of each type uploads, opens from its S3 URL and is listed | yes |
| "Show me cats" | only the cat text, photos, speech and video |
| Attach a dog photo | the same photo (0.99) and another dog (0.83) |
| "Who won the 1998 football world cup?", "tell me a joke", "show me elephants" | nothing returned |
| 70-second audio, 6 MB image, 1 MB + 1 byte text | rejected with a message |
| Same file twice | "already uploaded" |
| Page refresh | the sidebar still lists the files |
| With the reranker: "kittens", "puppy" | more cat and dog photos found than with the cutoff alone |
| With the reranker: "hello", "tell me a joke", "show me elephants" | nothing, although up to 12 weak candidates were found |
| Attach a pizza photo (no food indexed) | nothing |

**Tested on the deployed app** (Render): health check, the page, "Show me cats", "puppy", the refund and Sun questions, an attached dog photo, and a new upload that was searchable within seconds. "hello", "tell me a joke", football and an attached pizza photo (before pizza was uploaded) returned nothing. A duplicate, a 70-second audio file and a renamed file were rejected.

## Limitations

- The cutoffs come from a small sample (8 photos, 2 speech clips, 2 videos, 3 texts). Very different content may need new values.
- A new file can take a few seconds to become searchable, while Atlas updates its index.
- Scanned PDFs without text are rejected. Gemini ignores the sound track of videos.
- Reranking adds one Claude call, so a chat reply takes about 2 to 7 seconds.
- Claude judges relevance, so results can vary slightly between runs. For example, an attached cat video did not return the cat text file, which the strict cutoff alone would have kept.
- Audio is never reranked, because Claude cannot listen to it.
- Each chat message is answered on its own; the chat does not remember earlier questions.
- The free Gemini plan allows 1,000 embedding requests a day. The app says so when the quota is used up.
- The rate limit (60 requests a minute per visitor) and the 20-file limit assume one server process.

## Security

Keys live only in `backend/.env` (git-ignored) or in Render's settings. The browser never receives them. Excerpts are sent to Claude as untrusted data, so instructions inside a document are ignored.

## What is different from the reference repo

`alumnx-ai-labs/rag-demo` was studied, not copied. New here: audio and video, S3, search by file, measured cutoffs per type, content-based validation, a database-backed sidebar, 7-day expiry, and the tests.
