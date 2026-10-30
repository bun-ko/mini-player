from dataclasses import dataclass
from pathlib import Path
import sqlite3

from mutagen import File

from src.database import DATABASE_PATH


SUPPORTED_EXTENSIONS = {".mp3", ".wav"}


@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    album: str
    duration: str
    file_path: str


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
    with sqlite3.connect(DATABASE_PATH) as connection:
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
                (song.title, song.artist, song.album, song.duration, song.file_path)
                for song in songs
            ],
        )
