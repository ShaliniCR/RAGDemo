"""Adds a preview frame to videos uploaded before previews existed:  python -m scripts.add_previews"""
import urllib.request

from app import database, storage
from app.validation import video_frame

if __name__ == "__main__":
    col = database.collection()
    for url in col.distinct("url", {"type": "video", "preview_url": None}):
        with urllib.request.urlopen(url, timeout=60) as response:
            frame = video_frame(response.read())
        if frame:
            preview = storage.upload(frame, "jpg", "image/jpeg")
            col.update_many({"url": url}, {"$set": {"preview_url": preview}})
        print(("added " if frame else "no frame for ") + url.rsplit("/", 1)[-1])
