from datetime import datetime, timedelta
import sqlite3
import wave

from PySide6.QtCore import Qt
from mutagen import File

from src import mus_library
from src.ui.window import DateAddedItem, _format_relative_date


def _create_wav(path):
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 8)


def test_update_song_metadata_writes_file_tags_and_library(tmp_path, monkeypatch):
    audio_path = tmp_path / "sample.wav"
    database_path = tmp_path / "songs.db"
    _create_wav(audio_path)
    monkeypatch.setattr(mus_library, "DATABASE_PATH", database_path)

    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE songs (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                artist TEXT,
                album TEXT,
                duration TEXT,
                file_path TEXT UNIQUE,
                date_added TEXT
            )
            """
        )
        connection.execute(
            """
            INSERT INTO songs (title, artist, album, duration, file_path, date_added)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("Original Title", "Original Artist", "Original Album", "0:00",
             str(audio_path.resolve()), "2026-01-01T00:00:00+00:00"),
        )

    mus_library.update_song_metadata(str(audio_path), "title", "Updated Title")
    mus_library.update_song_metadata(str(audio_path), "artist", "Updated Artist")
    mus_library.update_song_metadata(str(audio_path), "album", "Updated Album")

    audio = File(audio_path, easy=False)
    assert audio.tags["TIT2"].text == ["Updated Title"]
    assert audio.tags["TPE2"].text == ["Updated Artist"]
    assert audio.tags["TALB"].text == ["Updated Album"]

    song = mus_library.load_songs()[0]
    assert (song.title, song.artist, song.album) == (
        "Updated Title",
        "Updated Artist",
        "Updated Album",
    )
    file_song = mus_library.read_song(audio_path)
    assert (file_song.title, file_song.artist, file_song.album) == (
        "Updated Title",
        "Updated Artist",
        "Updated Album",
    )


def test_relative_date_labels_and_sorting():
    now = datetime.now().astimezone()
    assert _format_relative_date(now.isoformat()) == "Today"
    assert _format_relative_date((now - timedelta(days=1)).isoformat()) == "Yesterday"
    assert _format_relative_date((now - timedelta(days=3)).isoformat()) == "3 days ago"
    assert _format_relative_date((now - timedelta(days=14)).isoformat()) == "2 weeks ago"
    assert _format_relative_date((now - timedelta(days=40)).isoformat()) == "1 month ago"
    assert _format_relative_date((now - timedelta(days=400)).isoformat()) == "1 year ago"

    older = DateAddedItem("1 week ago")
    older.setData(Qt.ItemDataRole.UserRole, "2026-05-01T00:00:00+00:00")
    newer = DateAddedItem("Today")
    newer.setData(Qt.ItemDataRole.UserRole, "2026-06-01T00:00:00+00:00")
    assert older < newer
