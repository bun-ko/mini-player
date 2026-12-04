from dataclasses import dataclass
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from mutagen import File, MutagenError
from mutagen.id3 import TALB, TIT2, TPE2

from src.database import DATABASE_PATH


# keep file selection and import validation on the same supported formats
SUPPORTED_EXTENSIONS = {".mp3", ".wav"}
# map common metadata names to raw id3 frame names
_ID3_FRAME_KEYS = {
    "title": "TIT2",
    "artist": "TPE1",
    "albumartist": "TPE2",
    "album": "TALB",
}
# limit file tag edits to fields shown as editable in the library
_EDITABLE_METADATA_FIELDS = {
    "title": ("title", "TIT2", TIT2),
    "artist": ("artist", "TPE2", TPE2),
    "album": ("album", "TALB", TALB),
}


# represent the data returned by library queries
@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    album: str
    duration: str
    file_path: str
    date_added: str = ""


# represent a saved playlist
@dataclass(frozen=True)
class Playlist:
    id: int
    name: str


# summarize imported files and any issues encountered
@dataclass(frozen=True)
class ImportResult:
    imported: list[Song]
    duplicates: list[Path]
    failures: list[tuple[Path, str]]
    metadata_refreshed: int = 0


# support easy tag names and raw id3 frames while keeping a fallback
def _tag_value(tags: object, key: str, fallback: str) -> str:
    if tags is None:
        return fallback

    value = tags.get(key)
    if not value:
        frame_key = _ID3_FRAME_KEYS.get(key)
        if frame_key is not None:
            value = tags.get(frame_key)
    if not value:
        return fallback

    value = getattr(value, "text", value)
    if isinstance(value, list):
        return str(value[0]) if value else fallback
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
        track_artist = _tag_value(audio.tags, "artist", artist)
        # prefer the album artist while retaining the track artist as a fallback
        artist = _tag_value(audio.tags, "albumartist", track_artist)
        album = _tag_value(audio.tags, "album", album)

    if audio.info:
        duration = _format_duration(audio.info.length)

    return Song(title, artist, album, duration, str(path.resolve()))


def update_song_metadata(file_path: str, field: str, value: str) -> None:
    """Update an editable ID3 field in the audio file and local library."""
    metadata_field = _EDITABLE_METADATA_FIELDS.get(field)
    if metadata_field is None:
        raise ValueError(f"Unsupported metadata field: {field}")

    column, frame_key, frame_type = metadata_field
    normalized_value = value.strip()
    if not normalized_value:
        raise ValueError(f"{field.title()} cannot be empty.")

    path = Path(_stored_path(file_path))
    if path.suffix.casefold() not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported audio format: {path.suffix or 'no extension'}")

    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            if connection.execute(
                "SELECT 1 FROM songs WHERE file_path = ?",
                (str(path),),
            ).fetchone() is None:
                raise ValueError("The song is no longer in the library.")

            try:
                audio = File(path, easy=False)
                if audio is None:
                    raise ValueError(f"Unable to read audio metadata: {path}")
                if audio.tags is None:
                    audio.add_tags()
                if audio.tags is None:
                    raise ValueError(f"Unable to create audio tags: {path}")
                audio.tags[frame_key] = frame_type(
                    encoding=3,
                    text=[normalized_value],
                )
                audio.save()
            except (OSError, MutagenError) as error:
                raise ValueError(
                    f"Unable to write metadata to {path.name}: {error}"
                ) from error

            # keep the database value in sync with the tag written to the file
            connection.execute(
                f"UPDATE songs SET {column} = ? WHERE file_path = ?",
                (normalized_value, str(path)),
            )


def read_embedded_artwork(path: Path) -> bytes | None:
    """Return a track's embedded front cover, if one is available."""
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return None

    try:
        audio = File(path, easy=False)
    except (OSError, MutagenError):
        return None
    if audio is None or audio.tags is None:
        return None

    pictures = audio.tags.getall("APIC")
    # prefer the picture marked as the front cover
    front_cover = next(
        (picture.data for picture in pictures if picture.type == 3 and picture.data),
        None,
    )
    if front_cover is not None:
        return front_cover
    return next((picture.data for picture in pictures if picture.data), None)


# scan only the files directly inside the selected folder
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
            # update metadata for duplicates without changing their original date added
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
                        str(Path(song.file_path).resolve()),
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
    return [
        Song(
            *row[:4],
            row[4],
            row[5],
        )
        for row in rows
    ]


# keep playlist membership in the database instead of copying song records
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


# import new files and refresh metadata for files already in the library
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
            row[0].casefold(): row[0]
            for row in connection.execute("SELECT file_path FROM songs")
        }

    imported: list[Song] = []
    metadata_updates: list[Song] = []
    failures: list[tuple[Path, str]] = []
    for path in unique_paths:
        stored_path = existing_paths.get(str(path).casefold())
        if stored_path is not None:
            duplicates.append(path)
            try:
                song = read_song(path)
                metadata_updates.append(
                    Song(
                        song.title,
                        song.artist,
                        song.album,
                        song.duration,
                        stored_path,
                    )
                )
            except (OSError, ValueError, MutagenError) as error:
                failures.append((path, str(error)))
            continue
        try:
            imported.append(read_song(path))
        except (OSError, ValueError, MutagenError) as error:
            failures.append((path, str(error)))

    save_songs(imported + metadata_updates)
    return ImportResult(imported, duplicates, failures, len(metadata_updates))


# normalize paths before looking up or changing library records
def _stored_path(file_path: str) -> str:
    return str(Path(file_path).resolve())
