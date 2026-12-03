"""Creates the MongoDB collection and indexes, and waits until search is ready:  python -m scripts.setup_db"""
from app.database import ensure_indexes

if __name__ == "__main__":
    print("Preparing the database (the vector index takes about a minute)...")
    ensure_indexes(wait=True)
    print("Ready.")
