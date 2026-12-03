from contextlib import closing
import os
import sqlite3
from pathlib import Path


LOCAL_DATA_DIRECTORY = (
    Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    / "MiniPlayer"
)
DATABASE_PATH = LOCAL_DATA_DIRECTORY / "songs.db"
LIBRARY_ROOT_PATH = LOCAL_DATA_DIRECTORY / "library_root.txt"
LEGACY_DATABASE_PATH = Path(__file__).resolve().parent / "songs.db"
LEGACY_LIBRARY_ROOT_PATH = Path(__file__).resolve().parent.parent / "library_root.txt"


def initialize_database() -> None:
    LOCAL_DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    if not LIBRARY_ROOT_PATH.exists() and LEGACY_LIBRARY_ROOT_PATH.exists():
        legacy_root = LEGACY_LIBRARY_ROOT_PATH.read_text(encoding="utf-8").strip()
        if legacy_root:
            LIBRARY_ROOT_PATH.write_text(legacy_root, encoding="utf-8")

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
                    file_path TEXT NOT NULL UNIQUE,
                    date_added TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(songs)")
            }
            if "file_path" not in columns:
                raise RuntimeError("The songs database has an unsupported schema.")
            if "date_added" not in columns:
                connection.execute("ALTER TABLE songs ADD COLUMN date_added TEXT")
            connection.execute(
                "UPDATE songs SET date_added = CURRENT_TIMESTAMP "
                "WHERE date_added IS NULL OR date_added = ''"
            )
            connection.execute(
                """
                UPDATE songs
                SET date_added = strftime('%Y-%m-%dT%H:%M:%S+00:00', date_added)
                WHERE date_added GLOB '????-??-?? ??:??:??'
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS playlists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS playlist_songs (
                    playlist_id INTEGER NOT NULL,
                    song_id INTEGER NOT NULL,
                    PRIMARY KEY (playlist_id, song_id),
                    FOREIGN KEY (playlist_id) REFERENCES playlists(id)
                        ON DELETE CASCADE,
                    FOREIGN KEY (song_id) REFERENCES songs(id)
                        ON DELETE CASCADE
                )
                """
            )


def get_library_root() -> Path | None:
    if not LIBRARY_ROOT_PATH.exists():
        return None
    root = LIBRARY_ROOT_PATH.read_text(encoding="utf-8").strip()
    return Path(root) if root else None


def set_library_root(root: Path) -> None:
    LOCAL_DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    LIBRARY_ROOT_PATH.write_text(
        str(root.resolve()),
        encoding="utf-8",
    )
