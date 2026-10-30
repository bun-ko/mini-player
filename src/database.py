from contextlib import closing
import sqlite3
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().parent / "songs.db"


def initialize_database() -> None:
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