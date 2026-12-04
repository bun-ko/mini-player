from contextlib import closing
import os
import sqlite3
from pathlib import Path


# keep library data local to the current windows account
LOCAL_DATA_DIRECTORY = (
    Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    / "MiniPlayer"
)
DATABASE_PATH = LOCAL_DATA_DIRECTORY / "songs.db"
LIBRARY_ROOT_PATH = LOCAL_DATA_DIRECTORY / "library_root.txt"
# retain paths used by earlier versions so existing libraries can be migrated
LEGACY_DATABASE_PATH = Path(__file__).resolve().parent / "songs.db"
LEGACY_LIBRARY_ROOT_PATH = Path(__file__).resolve().parent.parent / "library_root.txt"


# prepare local storage and migrate the old schema before the app loads data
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
            # older records used paths relative to the saved music folder
            library_root = _saved_library_root()
            song_paths = connection.execute(
                "SELECT id, file_path FROM songs"
            ).fetchall()
            relative_paths = [
                (song_id, Path(file_path))
                for song_id, file_path in song_paths
                if not Path(file_path).is_absolute()
            ]
            if relative_paths and library_root is None:
                raise RuntimeError(
                    "The saved music folder is missing, so existing song paths "
                    "cannot be resolved. Restore its path or re-add those songs."
                )
            if library_root is not None:
                for song_id, relative_path in relative_paths:
                    connection.execute(
                        "UPDATE songs SET file_path = ? WHERE id = ?",
                        (
                            str((library_root / relative_path).resolve()),
                            song_id,
                        ),
                    )
            # keep playlist membership separate from song metadata
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS playlists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            # record playlist membership as links between songs and playlists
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


# return the old library location when a migration setting is available
def _saved_library_root() -> Path | None:
    if not LIBRARY_ROOT_PATH.exists():
        return None
    root = LIBRARY_ROOT_PATH.read_text(encoding="utf-8").strip()
    return Path(root) if root else None
