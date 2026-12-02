from contextlib import closing
import os
import sqlite3
from pathlib import Path


LOCAL_DATA_DIRECTORY = (
    Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    / "MiniPlayer"
)
DATABASE_PATH = LOCAL_DATA_DIRECTORY / "songs.db"
LEGACY_DATABASE_PATH = Path(__file__).resolve().parent / "songs.db"


def initialize_database() -> None:
    LOCAL_DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    if not DATABASE_PATH.exists() and LEGACY_DATABASE_PATH.exists():
        with closing(sqlite3.connect(LEGACY_DATABASE_PATH)) as source:
            with closing(sqlite3.connect(DATABASE_PATH)) as destination:
                source.backup(destination)

    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS songs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    artist TEXT,
                    album TEXT,
                    duration TEXT,
                    file_path TEXT NOT NULL UNIQUE
                )
                """
            )