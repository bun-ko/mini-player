from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPushButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# added PlayerWindow
class PlayerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("My Music Player")
        self.resize(1000, 680)
        self.setMinimumSize(760, 500)
        self._build_ui()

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

        table = QTableWidget(3, 4)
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

        songs = [
            ("Welcome Track", "Your Artist", "My Music", "3:42"),
            ("A Quiet Afternoon", "Your Artist", "My Music", "4:18"),
            ("Untitled Demo", "Various Artists", "Unsorted", "2:56"),
        ]
        for row, song in enumerate(songs):
            for column, value in enumerate(song):
                table.setItem(row, column, QTableWidgetItem(value))
        layout.addWidget(table, 1)
        return panel

    def _build_playback_bar(self) -> QFrame:
        playback = QFrame()
        playback.setObjectName("playbackBar")
        layout = QHBoxLayout(playback)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(8)

        now_playing = QLabel("No song selected")
        now_playing.setObjectName("nowPlaying")
        layout.addWidget(now_playing, 1)

        previous = QToolButton()
        previous.setText("<<")
        previous.setToolTip("Previous")
        previous.setObjectName("transportButton")
        layout.addWidget(previous)

        play = QPushButton("PLAY")
        play.setObjectName("playButton")
        layout.addWidget(play)

        next_button = QToolButton()
        next_button.setText(">>")
        next_button.setToolTip("Next")
        next_button.setObjectName("transportButton")
        layout.addWidget(next_button)

        elapsed = QLabel("0:00")
        elapsed.setObjectName("timeLabel")
        layout.addWidget(elapsed)

        progress = QSlider(Qt.Orientation.Horizontal)
        progress.setObjectName("progressSlider")
        progress.setRange(0, 100)
        progress.setValue(0)
        layout.addWidget(progress, 2)

        duration = QLabel("0:00")
        duration.setObjectName("timeLabel")
        layout.addWidget(duration)
        return playback
