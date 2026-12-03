from dataclasses import dataclass
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from mutagen import File, MutagenError

from src.database import DATABASE_PATH, get_library_root


SUPPORTED_EXTENSIONS = {".mp3", ".wav"}


@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    album: str
    duration: str
    file_path: str
    date_added: str = ""


@dataclass(frozen=True)
class Playlist:
    id: int
    name: str


@dataclass(frozen=True)
class ImportResult:
    imported: list[Song]
    duplicates: list[Path]
    failures: list[tuple[Path, str]]


@dataclass(frozen=True)
class RelinkResult:
    relinked: int
    missing: list[str]
    ambiguous: list[str]


def _tag_value(tags: object, key: str, fallback: str) -> str:
    if tags is None:
        return fallback

    value = tags.get(key)
    if not value:
        return fallback

    if isinstance(value, list):
        return str(value[0])
    return str(value)


def _format_duration(seconds: float) -> str:
    total_seconds = max(0, round(seconds))
    minutes, remaining_seconds = divmod(total_seconds, 60)
    return f"{minutes}:{remaining_seconds:02d}"


def read_song(path: Path) -> Song:
    """Read the metadata needed by the songs table from one audio file."""
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported audio format: {path.suffix or 'no extension'}")

    audio = File(path, easy=True)
    if audio is None:
        raise ValueError(f"Unable to read audio metadata: {path}")

    title = path.stem
    artist = "Unknown Artist"
    album = "Unknown Album"
    duration = "0:00"

    if audio.tags:
        title = _tag_value(audio.tags, "title", title)
        artist = _tag_value(audio.tags, "artist", artist)
        album = _tag_value(audio.tags, "album", album)

    if audio.info:
        duration = _format_duration(audio.info.length)

    return Song(title, artist, album, duration, str(path.resolve()))


def scan_folder(folder: Path) -> list[Song]:
    """Read supported audio files directly inside a folder."""
    songs = []
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            songs.append(read_song(path))
    return songs


def save_songs(songs: list[Song]) -> None:
    """Insert songs into the library, updating existing file paths."""
    date_added = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            connection.executemany(
                """
                INSERT INTO songs (
                    title, artist, album, duration, file_path, date_added
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    title = excluded.title,
                    artist = excluded.artist,
                    album = excluded.album,
                    duration = excluded.duration
                """,
                [
                    (
                        song.title,
                        song.artist,
                        song.album,
                        song.duration,
                        _relative_path(song.file_path),
                        date_added,
                    )
                    for song in songs
                ],
            )


def load_songs(playlist_id: int | None = None) -> list[Song]:
    """Load songs from the library or a user playlist."""
    select = """
        SELECT songs.title, songs.artist, songs.album, songs.duration,
               songs.file_path, songs.date_added
        FROM songs
    """
    if playlist_id is not None:
        query = (
            select
            + """
            JOIN playlist_songs ON playlist_songs.song_id = songs.id
            WHERE playlist_songs.playlist_id = ?
            ORDER BY songs.title COLLATE NOCASE, songs.artist COLLATE NOCASE
            """
        )
        parameters = (playlist_id,)
    else:
        query = select + " ORDER BY songs.title COLLATE NOCASE, songs.artist COLLATE NOCASE"
        parameters = ()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        rows = connection.execute(query, parameters).fetchall()
    root = get_library_root()
    return [
        Song(
            *row[:4],
            str(root / row[4]) if root else row[4],
            row[5],
        )
        for row in rows
    ]


def list_playlists() -> list[Playlist]:
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        rows = connection.execute(
            "SELECT id, name FROM playlists ORDER BY name COLLATE NOCASE"
        ).fetchall()
    return [Playlist(*row) for row in rows]


def create_playlist(name: str) -> Playlist:
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("Playlist name cannot be empty.")

    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            cursor = connection.execute(
                "INSERT INTO playlists (name) VALUES (?)",
                (normalized_name,),
            )
            playlist_id = cursor.lastrowid
    if playlist_id is None:
        raise RuntimeError("The playlist was not created.")
    return Playlist(playlist_id, normalized_name)


def delete_playlist(playlist_id: int) -> None:
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            connection.execute(
                "DELETE FROM playlist_songs WHERE playlist_id = ?",
                (playlist_id,),
            )
            cursor = connection.execute(
                "DELETE FROM playlists WHERE id = ?",
                (playlist_id,),
            )
            if cursor.rowcount == 0:
                raise ValueError("The playlist no longer exists.")


def add_songs_to_playlist(playlist_id: int, file_paths: list[str]) -> int:
    added = 0
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            if connection.execute(
                "SELECT 1 FROM playlists WHERE id = ?",
                (playlist_id,),
            ).fetchone() is None:
                raise ValueError("The playlist no longer exists.")

            for file_path in file_paths:
                stored_path = _stored_path(file_path)
                song = connection.execute(
                    "SELECT id FROM songs WHERE file_path = ?",
                    (stored_path,),
                ).fetchone()
                if song is None:
                    raise ValueError(f"Song is not in the library: {file_path}")
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO playlist_songs (playlist_id, song_id)
                    VALUES (?, ?)
                    """,
                    (playlist_id, song[0]),
                )
                added += cursor.rowcount
    return added


def remove_song_from_playlist(playlist_id: int, file_path: str) -> None:
    stored_path = _stored_path(file_path)
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            connection.execute(
                """
                DELETE FROM playlist_songs
                WHERE playlist_id = ?
                  AND song_id = (SELECT id FROM songs WHERE file_path = ?)
                """,
                (playlist_id, stored_path),
            )


def delete_song(file_path: str) -> None:
    """Remove a song from the library without deleting its audio file."""
    stored_path = _stored_path(file_path)
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            connection.execute(
                "DELETE FROM playlist_songs WHERE song_id = "
                "(SELECT id FROM songs WHERE file_path = ?)",
                (stored_path,),
            )
            connection.execute(
                "DELETE FROM songs WHERE file_path = ?",
                (stored_path,),
            )


def import_songs(paths: list[Path]) -> ImportResult:
    """Read and insert new supported files, skipping existing paths."""
    unique_paths: list[Path] = []
    seen_paths: set[str] = set()
    duplicates: list[Path] = []

    for path in paths:
        resolved_path = path.resolve()
        path_key = str(resolved_path).casefold()
        if path_key in seen_paths:
            duplicates.append(resolved_path)
        else:
            seen_paths.add(path_key)
            unique_paths.append(resolved_path)

    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        existing_paths = {
            row[0].casefold()
            for row in connection.execute("SELECT file_path FROM songs")
        }

    imported: list[Song] = []
    failures: list[tuple[Path, str]] = []
    for path in unique_paths:
        try:
            relative_path = _relative_path(str(path))
        except (RuntimeError, ValueError) as error:
            failures.append((path, str(error)))
            continue

        if relative_path.casefold() in existing_paths:
            duplicates.append(path)
            continue
        try:
            imported.append(read_song(path))
        except (OSError, ValueError, MutagenError) as error:
            failures.append((path, str(error)))

    save_songs(imported)
    return ImportResult(imported, duplicates, failures)


def _relative_path(file_path: str) -> str:
    root = get_library_root()
    if root is None:
        raise RuntimeError("Choose a music folder before importing songs.")
    try:
        return str(Path(file_path).resolve().relative_to(root.resolve()))
    except ValueError as error:
        raise ValueError(f"Song is outside the selected music folder: {file_path}") from error


def _stored_path(file_path: str) -> str:
    if get_library_root() is None:
        return str(Path(file_path).resolve())
    return _relative_path(file_path)


def relink_missing_songs(folder: Path) -> RelinkResult:
    """Update missing library paths by matching their filenames in a folder."""
    local_files: dict[str, list[Path]] = {}
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            local_files.setdefault(path.name.casefold(), []).append(path.resolve())

    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        rows = connection.execute(
            "SELECT file_path FROM songs"
        ).fetchall()
        root = get_library_root()
        if root is None:
            return RelinkResult(0, [Path(row[0]).name for row in rows], [])
        root = root.resolve()
        existing_paths = {str(Path(row[0])).casefold() for row in rows}
        missing_paths = [
            Path(row[0])
            for row in rows
            if Path(row[0]).is_absolute() or not (root / row[0]).is_file()
        ]

        relinked = 0
        missing: list[str] = []
        ambiguous: list[str] = []
        for old_path in missing_paths:
            matches = local_files.get(old_path.name.casefold(), [])
            if len(matches) == 1:
                relative_match = str(matches[0].relative_to(root))
                relative_key = relative_match.casefold()
                old_key = str(old_path).casefold()
                if relative_key in existing_paths and relative_key != old_key:
                    ambiguous.append(old_path.name)
                    continue
                connection.execute(
                    "UPDATE songs SET file_path = ? WHERE file_path = ?",
                    (relative_match, str(old_path)),
                )
                existing_paths.discard(old_key)
                existing_paths.add(relative_key)
                relinked += 1
            elif not matches:
                missing.append(old_path.name)
            else:
                ambiguous.append(old_path.name)
        connection.commit()

    return RelinkResult(relinked, missing, ambiguous)
