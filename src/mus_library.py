from dataclasses import dataclass
from contextlib import closing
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
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            connection.executemany(
                """
                INSERT INTO songs (title, artist, album, duration, file_path)
                VALUES (?, ?, ?, ?, ?)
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
                    )
                    for song in songs
                ],
            )


def load_songs() -> list[Song]:
    """Load songs from the library in title order."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        rows = connection.execute(
            """
            SELECT title, artist, album, duration, file_path
            FROM songs
            ORDER BY title COLLATE NOCASE, artist COLLATE NOCASE
            """
        ).fetchall()
    root = get_library_root()
    return [
        Song(*row[:4], str(root / row[4]) if root else row[4])
        for row in rows
    ]


def delete_song(file_path: str) -> None:
    """Remove a song from the library without deleting its audio file."""
    root = get_library_root()
    stored_path = (
        _relative_path(file_path)
        if root is not None
        else str(Path(file_path).resolve())
    )
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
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
