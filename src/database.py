from contextlib import closing
import sqlite3
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().parent / "songs.db"
LIBRARY_ROOT_PATH = Path(__file__).resolve().parent / "library_root.txt"


def get_library_root() -> Path | None:
    if not LIBRARY_ROOT_PATH.is_file():
        return None
    value = LIBRARY_ROOT_PATH.read_text(encoding="utf-8").strip()
    return Path(value) if value else None


def set_library_root(path: Path) -> None:
    LIBRARY_ROOT_PATH.write_text(str(path.resolve()), encoding="utf-8")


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
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(songs)")
            }
            if "file_path" not in columns:
                raise RuntimeError("The songs database has an unsupported schema.")

            paths = [row[0] for row in connection.execute("SELECT file_path FROM songs")]
            if any(Path(path).is_absolute() for path in paths):
                connection.execute("DELETE FROM songs")