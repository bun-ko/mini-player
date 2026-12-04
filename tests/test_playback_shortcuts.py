import os
import wave

from PySide6.QtCore import Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSlider, QTableWidget

from src import database, mus_library
from src.ui.window import PlayerWindow


class _FakeSource:
    def __init__(self, path=""):
        self._path = path

    def toLocalFile(self):
        return self._path


class _FakePlayer:
    def __init__(self):
        self.path = ""
        self.state = QMediaPlayer.PlaybackState.StoppedState
        self.play_calls = 0

    def source(self):
        return _FakeSource(self.path)

    def playbackState(self):
        return self.state

    def play(self):
        self.play_calls += 1
        self.state = QMediaPlayer.PlaybackState.PlayingState

    def pause(self):
        self.state = QMediaPlayer.PlaybackState.PausedState


def _create_wav(path):
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 8)


def test_enter_and_space_toggle_selected_song_without_restarting(
    tmp_path,
    monkeypatch,
):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    database_path = tmp_path / "songs.db"
    monkeypatch.setattr(database, "DATABASE_PATH", database_path)
    monkeypatch.setattr(mus_library, "DATABASE_PATH", database_path)
    database.initialize_database()

    song_path = tmp_path / "selected.wav"
    _create_wav(song_path)
    mus_library.import_songs([song_path])

    app = QApplication.instance() or QApplication([])
    window = PlayerWindow()
    window.show()
    app.processEvents()
    table = window.findChild(QTableWidget, "songTable")
    assert table is not None
    volume_slider = window.findChild(QSlider, "volumeSlider")
    assert volume_slider is not None
    volume_slider.setValue(35)
    assert round(window._audio_output.volume() * 100) == 35

    table.selectRow(0)
    table.setFocus()

    fake_player = _FakePlayer()
    play_starts = []
    window._player = fake_player
    window._play_song = play_starts.append

    QTest.keyClick(table, Qt.Key.Key_Return)
    app.processEvents()
    assert len(play_starts) == 1

    fake_player.path = str(song_path.resolve())
    fake_player.state = QMediaPlayer.PlaybackState.PlayingState
    QTest.keyClick(table, Qt.Key.Key_Space)
    app.processEvents()
    assert fake_player.state == QMediaPlayer.PlaybackState.PausedState
    QTest.keyClick(table, Qt.Key.Key_Enter)
    app.processEvents()
    assert len(play_starts) == 1
    assert fake_player.state == QMediaPlayer.PlaybackState.PlayingState
    assert fake_player.play_calls == 1

    QTest.keyClick(table, Qt.Key.Key_Return)
    app.processEvents()
    assert fake_player.state == QMediaPlayer.PlaybackState.PausedState
    assert len(play_starts) == 1

    window.close()
    app.processEvents()
