"""Measures real Gemini scores, to set app/cutoffs.json. Needs GEMINI_API_KEY only.

    python -m scripts.calibrate <folder of sample files> "cats" "refund policy" "quantum physics"

Prints every score per question: '*' passes the strict cutoff, '+' only the candidate one
(Claude then checks it).
"""
import sys
from pathlib import Path

from app import database, embeddings
from app.validation import validate


def group(kind):
    return "text" if kind == "pdf" else kind


def report(label, vector, query_kind, items):
    print(f"\n[{label}]")
    for g in database.SEARCH_GROUPS:
        rows = sorted(({"name": n, "score": sum(a * b for a, b in zip(vector, v))}
                       for n, (k, v) in items.items() if group(k) == g and n != label),
                      key=lambda r: -r["score"])[: database.PER_GROUP]
        marks = {r["name"]: "*" if r["strict"] else "+" for r in database.apply_cutoff(rows, query_kind, g)}
        print(f"  {g:6}", ", ".join(f"{marks.get(r['name'], '')}{r['name']}={r['score']:.3f}" for r in rows))


def main(folder, questions):
    items = {}
    for path in sorted(Path(folder).iterdir()):
        f = validate(path.name, path.read_bytes())
        items[f.name] = (f.kind, embeddings.embed_documents(f.chunks[:1], f.name)[0] if f.chunks
                         else embeddings.embed_media(f.embed_data, f.embed_mime))
    for q in questions:
        report(q, embeddings.embed_query(q), "question", items)
    for name, (kind, vector) in items.items():
        report(name, vector, kind, items)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1], sys.argv[2:])
