from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QFrame,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.mus_library import ImportResult, Song, import_songs, load_songs


# added PlayerWindow
class PlayerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("My Music Player")
        self.resize(1000, 680)
        self.setMinimumSize(760, 500)
        self._audio_output = QAudioOutput(self)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio_output)
        self._songs: list[Song] = []
        self._current_song_index = -1
        self._song_table: QTableWidget | None = None
        self._now_playing: QLabel | None = None
        self._play_button: QPushButton | None = None
        self._elapsed_label: QLabel | None = None
        self._duration_label: QLabel | None = None
        self._progress_slider: QSlider | None = None
        self._build_ui()
        self._connect_player_signals()

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        root_layout.addWidget(self._build_toolbar())

        content = QSplitter(Qt.Orientation.Horizontal)
        content.setObjectName("contentSplitter")
        content.addWidget(self._build_sidebar())
        content.addWidget(self._build_song_table())
        content.setStretchFactor(0, 0)
        content.setStretchFactor(1, 1)
        content.setSizes([220, 780])
        root_layout.addWidget(content, 1)
        root_layout.addWidget(self._build_playback_bar())

        self.setCentralWidget(root)

    def _build_toolbar(self) -> QFrame:
        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        layout = QHBoxLayout(toolbar)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(6)

        title = QLabel("MY MUSIC PLAYER")
        title.setObjectName("appTitle")
        layout.addWidget(title)
        layout.addStretch()

        add_music = QPushButton("Add Music")
        add_music.setObjectName("toolbarButton")
        add_music.setToolTip("Import MP3 or WAV files")
        add_music.clicked.connect(self._add_music)
        layout.addWidget(add_music)

        for label in ("Library", "View", "Options"):
            button = QPushButton(label)
            button.setObjectName("toolbarButton")
            layout.addWidget(button)

        return toolbar

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(6)

        heading = QLabel("PLAYLISTS")
        heading.setObjectName("sectionHeading")
        layout.addWidget(heading)

        playlists = QListWidget()
        playlists.setObjectName("playlistList")
        playlists.addItems(["Music Library", "Recently Added", "Recently Played", "Favorites"])
        playlists.setCurrentRow(0)
        layout.addWidget(playlists, 1)

        add_button = QPushButton("+ New Playlist")
        add_button.setObjectName("secondaryButton")
        layout.addWidget(add_button)
        return sidebar

    def _build_song_table(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("songPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(6)

        heading = QLabel("MUSIC LIBRARY")
        heading.setObjectName("sectionHeading")
        layout.addWidget(heading)

        table = QTableWidget(0, 4)
        table.setObjectName("songTable")
        table.setHorizontalHeaderLabels(["Title", "Artist", "Album", "Length"])
        table.setVerticalHeaderLabels(["1", "2", "3"])
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setStretchLastSection(True)
        table.setColumnWidth(0, 270)
        table.setColumnWidth(1, 180)
        table.setColumnWidth(2, 220)

        self._song_table = table
        self._songs = load_songs()
        self._populate_song_table(self._songs)
        table.cellDoubleClicked.connect(self._play_table_row)
        layout.addWidget(table, 1)
        return panel

    def _populate_song_table(self, songs: list[Song]) -> None:
        if self._song_table is None:
            return

        self._songs = songs
        self._song_table.setRowCount(len(songs))
        for row, song in enumerate(songs):
            for column, value in enumerate(
                (song.title, song.artist, song.album, song.duration)
            ):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setToolTip(song.file_path)
                self._song_table.setItem(row, column, item)

    def _add_music(self) -> None:
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Music",
            "",
            "Audio Files (*.mp3 *.wav);;MP3 Files (*.mp3);;WAV Files (*.wav)",
        )
        if not file_paths:
            return

        result = import_songs([Path(file_path) for file_path in file_paths])
        self._populate_song_table(load_songs())
        self._show_import_result(result)

    def _show_import_result(self, result: ImportResult) -> None:
        details: list[str] = []
        if result.imported:
            details.append(f"Imported: {len(result.imported)}")
        if result.duplicates:
            details.append(f"Skipped duplicates: {len(result.duplicates)}")
        if result.failures:
            details.append(f"Could not read: {len(result.failures)}")
            details.extend(
                f"- {path.name}: {reason}" for path, reason in result.failures
            )

        if result.failures:
            QMessageBox.warning(self, "Music Import Warning", "\n".join(details))
        elif result.duplicates:
            QMessageBox.information(self, "Music Import", "\n".join(details))
        else:
            QMessageBox.information(self, "Music Import", "\n".join(details))

    def _connect_player_signals(self) -> None:
        self._player.positionChanged.connect(self._update_position)
        self._player.durationChanged.connect(self._update_duration)
        self._player.playbackStateChanged.connect(self._update_play_button)
        self._player.errorOccurred.connect(self._show_playback_error)

    def _play_table_row(self, row: int, _column: int) -> None:
        self._play_song(row)

    def _play_song(self, index: int) -> None:
        if not 0 <= index < len(self._songs):
            return

        song = self._songs[index]
        self._current_song_index = index
        self._song_table.selectRow(index)
        self._player.setSource(QUrl.fromLocalFile(song.file_path))
        self._player.play()
        if self._now_playing is not None:
            self._now_playing.setText(f"{song.title} - {song.artist}")

    def _toggle_playback(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        elif self._player.source().isValid():
            self._player.play()
        elif self._songs:
            index = self._current_song_index if self._current_song_index >= 0 else 0
            self._play_song(index)

    def _play_previous(self) -> None:
        if self._songs:
            index = max(0, self._current_song_index - 1)
            self._play_song(index)

    def _play_next(self) -> None:
        if self._songs:
            index = min(len(self._songs) - 1, self._current_song_index + 1)
            self._play_song(index)

    def _seek(self, position: int) -> None:
        if self._player.duration() > 0:
            self._player.setPosition(position)

    def _update_position(self, position: int) -> None:
        if self._progress_slider is not None:
            self._progress_slider.blockSignals(True)
            self._progress_slider.setValue(position)
            self._progress_slider.blockSignals(False)
        if self._elapsed_label is not None:
            self._elapsed_label.setText(self._format_time(position))

    def _update_duration(self, duration: int) -> None:
        if self._progress_slider is not None:
            self._progress_slider.setRange(0, max(0, duration))
        if self._duration_label is not None:
            self._duration_label.setText(self._format_time(duration))

    def _update_play_button(self, state: QMediaPlayer.PlaybackState) -> None:
        if self._play_button is not None:
            self._play_button.setText(
                "PAUSE"
                if state == QMediaPlayer.PlaybackState.PlayingState
                else "PLAY"
            )

    def _show_playback_error(
        self, _error: QMediaPlayer.Error, error_string: str
    ) -> None:
        if error_string:
            QMessageBox.warning(self, "Playback Error", error_string)

    @staticmethod
    def _format_time(milliseconds: int) -> str:
        total_seconds = max(0, milliseconds // 1000)
        minutes, seconds = divmod(total_seconds, 60)
        return f"{minutes}:{seconds:02d}"

    def _build_playback_bar(self) -> QFrame:
        playback = QFrame()
        playback.setObjectName("playbackBar")
        layout = QHBoxLayout(playback)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(8)

        self._now_playing = QLabel("No song selected")
        self._now_playing.setObjectName("nowPlaying")
        layout.addWidget(self._now_playing, 1)

        previous = QToolButton()
        previous.setText("<<")
        previous.setToolTip("Previous")
        previous.setObjectName("transportButton")
        previous.clicked.connect(self._play_previous)
        layout.addWidget(previous)

        self._play_button = QPushButton("PLAY")
        self._play_button.setObjectName("playButton")
        self._play_button.clicked.connect(self._toggle_playback)
        layout.addWidget(self._play_button)

        next_button = QToolButton()
        next_button.setText(">>")
        next_button.setToolTip("Next")
        next_button.setObjectName("transportButton")
        next_button.clicked.connect(self._play_next)
        layout.addWidget(next_button)

        self._elapsed_label = QLabel("0:00")
        self._elapsed_label.setObjectName("timeLabel")
        layout.addWidget(self._elapsed_label)

        self._progress_slider = QSlider(Qt.Orientation.Horizontal)
        self._progress_slider.setObjectName("progressSlider")
        self._progress_slider.setRange(0, 0)
        self._progress_slider.sliderMoved.connect(self._seek)
        layout.addWidget(self._progress_slider, 2)

        self._duration_label = QLabel("0:00")
        self._duration_label.setObjectName("timeLabel")
        layout.addWidget(self._duration_label)
        return playback
