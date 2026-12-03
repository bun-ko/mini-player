from pathlib import Path
import sqlite3

from PySide6.QtCore import QPoint, QUrl, Qt
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QFrame,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.mus_library import (
    ImportResult,
    Playlist,
    RelinkResult,
    Song,
    add_songs_to_playlist,
    create_playlist,
    delete_song,
    delete_playlist,
    import_songs,
    list_playlists,
    load_songs,
    relink_missing_songs,
    remove_song_from_playlist,
)
from src.database import get_library_root, set_library_root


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
        self._view_tabs: QTabWidget | None = None
        self._playlist_list: QListWidget | None = None
        self._table_views: dict[QTableWidget, tuple[str, int | None]] = {}
        self._table_songs: dict[QTableWidget, dict[str, Song]] = {}
        self._playlist_pages: dict[int, QWidget] = {}
        self._playlists: dict[int, Playlist] = {}
        self._now_playing: QLabel | None = None
        self._play_button: QPushButton | None = None
        self._elapsed_label: QLabel | None = None
        self._duration_label: QLabel | None = None
        self._progress_slider: QSlider | None = None
        self._build_ui()
        self._connect_player_signals()
        if self._view_tabs is not None:
            table = self._view_tabs.currentWidget().findChild(QTableWidget)
            if table is not None:
                self._songs = self._songs_in_table_order(table)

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

        relink_music = QPushButton("Set Music Folder")
        relink_music.setObjectName("toolbarButton")
        relink_music.setToolTip("Choose the local folder containing your music")
        relink_music.clicked.connect(self._relink_missing)
        layout.addWidget(relink_music)

        delete_music = QPushButton("Delete Song")
        delete_music.setObjectName("toolbarButton")
        delete_music.setToolTip("Remove the selected song from the library")
        delete_music.clicked.connect(self._delete_selected_song)
        layout.addWidget(delete_music)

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
        playlists.itemClicked.connect(self._open_playlist)
        playlists.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        playlists.customContextMenuRequested.connect(
            self._show_playlist_context_menu
        )
        self._playlist_list = playlists
        self._refresh_playlist_list()
        layout.addWidget(playlists, 1)

        add_button = QPushButton("+ New Playlist")
        add_button.setObjectName("secondaryButton")
        add_button.clicked.connect(self._create_new_playlist)
        layout.addWidget(add_button)
        delete_button = QPushButton("Delete Playlist")
        delete_button.setObjectName("secondaryButton")
        delete_button.clicked.connect(self._delete_selected_playlist)
        layout.addWidget(delete_button)
        return sidebar

    def _build_song_table(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.setObjectName("libraryTabs")
        self._view_tabs = tabs
        tabs.addTab(self._build_table_page("Music Library", "library"), "Music Library")
        return tabs

    def _build_table_page(
        self,
        title: str,
        view: str,
        playlist_id: int | None = None,
    ) -> QFrame:
        panel = QFrame()
        panel.setObjectName("songPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(6)

        heading = QLabel(title.upper())
        heading.setObjectName("sectionHeading")
        layout.addWidget(heading)

        table = QTableWidget(0, 5)
        table.setObjectName("songTable")
        table.setHorizontalHeaderLabels(
            ["Title", "Artist", "Album", "Length", "Date Added (UTC)"]
        )
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSortingEnabled(False)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.horizontalHeader().setStretchLastSection(True)
        table.setColumnWidth(0, 220)
        table.setColumnWidth(1, 150)
        table.setColumnWidth(2, 170)
        table.setColumnWidth(3, 80)
        table.setColumnWidth(4, 170)

        self._table_views[table] = (view, playlist_id)
        self._table_songs[table] = {}
        table.cellDoubleClicked.connect(
            lambda row, _column, song_table=table: self._play_table_row(
                song_table, row
            )
        )
        table.customContextMenuRequested.connect(
            lambda position, song_table=table: self._show_song_context_menu(
                song_table, position
            )
        )
        self._populate_song_table(table, load_songs(playlist_id))
        layout.addWidget(table, 1)
        return panel

    def _populate_song_table(
        self,
        table: QTableWidget,
        songs: list[Song],
    ) -> None:
        table.setSortingEnabled(False)
        table.setRowCount(len(songs))
        song_by_path: dict[str, Song] = {}
        for row, song in enumerate(songs):
            song_by_path[song.file_path] = song
            for column, value in enumerate(
                (
                    song.title,
                    song.artist,
                    song.album,
                    song.duration,
                    song.date_added,
                )
            ):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setToolTip(song.file_path)
                    item.setData(Qt.ItemDataRole.UserRole, song.file_path)
                table.setItem(row, column, item)
        self._table_songs[table] = song_by_path
        table.setSortingEnabled(True)
        table.sortItems(0, Qt.SortOrder.AscendingOrder)

    def _refresh_playlist_list(self) -> None:
        self._playlists = {playlist.id: playlist for playlist in list_playlists()}
        if self._playlist_list is None:
            return

        self._playlist_list.clear()
        for playlist in self._playlists.values():
            item = QListWidgetItem(playlist.name)
            item.setData(Qt.ItemDataRole.UserRole, playlist.id)
            self._playlist_list.addItem(item)

    def _refresh_all_tables(self) -> None:
        for table, (_view, playlist_id) in list(self._table_views.items()):
            self._populate_song_table(table, load_songs(playlist_id))
        self._refresh_playlist_list()

    def _refresh_playlist_tab(self, playlist_id: int) -> None:
        page = self._playlist_pages.get(playlist_id)
        if page is None:
            return
        table = page.findChild(QTableWidget)
        if table is not None:
            self._populate_song_table(
                table,
                load_songs(playlist_id),
            )

    def _open_playlist(self, item: QListWidgetItem) -> None:
        playlist_id = item.data(Qt.ItemDataRole.UserRole)
        playlist = self._playlists.get(playlist_id)
        if playlist is None or self._view_tabs is None:
            return

        page = self._playlist_pages.get(playlist_id)
        if page is None:
            page = self._build_table_page(
                playlist.name,
                "playlist",
                playlist_id,
            )
            self._playlist_pages[playlist_id] = page
            self._view_tabs.addTab(page, playlist.name)
        self._view_tabs.setCurrentWidget(page)

    def _create_new_playlist(self) -> None:
        name, accepted = QInputDialog.getText(
            self,
            "New Playlist",
            "Playlist name:",
        )
        if not accepted:
            return
        if not name.strip():
            self._show_message(
                QMessageBox.Icon.Warning,
                self,
                "New Playlist",
                "Enter a playlist name.",
            )
            return

        try:
            playlist = create_playlist(name)
        except sqlite3.IntegrityError:
            self._show_message(
                QMessageBox.Icon.Warning,
                self,
                "New Playlist",
                "A playlist with that name already exists.",
            )
            return

        self._refresh_playlist_list()
        if self._playlist_list is None:
            return
        item = next(
            (
                self._playlist_list.item(index)
                for index in range(self._playlist_list.count())
                if self._playlist_list.item(index).data(Qt.ItemDataRole.UserRole)
                == playlist.id
            ),
            None,
        )
        if item is not None:
            self._open_playlist(item)

    def _delete_selected_playlist(self) -> None:
        if self._playlist_list is None:
            return
        item = self._playlist_list.currentItem()
        if item is not None:
            self._delete_playlist_by_id(item.data(Qt.ItemDataRole.UserRole))

    def _show_playlist_context_menu(self, position: QPoint) -> None:
        if self._playlist_list is None:
            return
        item = self._playlist_list.itemAt(position)
        if item is None:
            return
        self._playlist_list.setCurrentItem(item)
        menu = QMenu(self._playlist_list)
        delete_action = menu.addAction("Delete Playlist")
        delete_action.triggered.connect(
            lambda _checked=False: self._delete_playlist_by_id(
                item.data(Qt.ItemDataRole.UserRole)
            )
        )
        menu.exec(self._playlist_list.mapToGlobal(position))

    def _delete_playlist_by_id(self, playlist_id: int) -> None:
        playlist = self._playlists.get(playlist_id)
        if playlist is None:
            return
        answer = self._show_message(
            QMessageBox.Icon.Question,
            self,
            "Delete Playlist",
            f'Delete the playlist "{playlist.name}"? Songs will remain in your library.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        delete_playlist(playlist_id)
        page = self._playlist_pages.pop(playlist_id, None)
        if page is not None and self._view_tabs is not None:
            tab_index = self._view_tabs.indexOf(page)
            if tab_index >= 0:
                self._view_tabs.removeTab(tab_index)
            for table, table_view in list(self._table_views.items()):
                if table_view == ("playlist", playlist_id):
                    self._table_views.pop(table, None)
                    self._table_songs.pop(table, None)
            page.deleteLater()
        self._refresh_playlist_list()

    def _show_song_context_menu(
        self,
        table: QTableWidget,
        position: QPoint,
    ) -> None:
        item = table.itemAt(position)
        if item is None:
            return
        if not item.isSelected():
            table.clearSelection()
            table.selectRow(item.row())

        view, playlist_id = self._table_views[table]
        menu = QMenu(table)
        if view == "playlist" and playlist_id is not None:
            action = menu.addAction("Remove from Playlist")
            action.triggered.connect(
                lambda _checked=False: self._remove_selected_from_playlist(
                    table,
                    playlist_id,
                )
            )
        else:
            playlist_menu = menu.addMenu("Add to Playlist")
            if not self._playlists:
                action = playlist_menu.addAction("Create a playlist first")
                action.setEnabled(False)
            for playlist in self._playlists.values():
                action = playlist_menu.addAction(playlist.name)
                action.triggered.connect(
                    lambda _checked=False, playlist_id=playlist.id: (
                        self._add_selected_to_playlist(table, playlist_id)
                    )
                )
        menu.exec(table.viewport().mapToGlobal(position))

    def _selected_songs(self, table: QTableWidget) -> list[Song]:
        rows = sorted({item.row() for item in table.selectedItems()})
        songs = self._table_songs.get(table, {})
        selected: list[Song] = []
        for row in rows:
            title_item = table.item(row, 0)
            if title_item is None:
                continue
            file_path = title_item.data(Qt.ItemDataRole.UserRole)
            song = songs.get(file_path)
            if song is not None:
                selected.append(song)
        return selected

    def _add_selected_to_playlist(
        self,
        table: QTableWidget,
        playlist_id: int,
    ) -> None:
        songs = self._selected_songs(table)
        try:
            added = add_songs_to_playlist(
                playlist_id,
                [song.file_path for song in songs],
            )
        except ValueError as error:
            self._show_message(
                QMessageBox.Icon.Warning,
                self,
                "Add to Playlist",
                str(error),
            )
            return
        self._refresh_playlist_tab(playlist_id)
        self._show_message(
            QMessageBox.Icon.Information,
            self,
            "Add to Playlist",
            f"Added {added} song(s) to the playlist.",
        )

    def _remove_selected_from_playlist(
        self,
        table: QTableWidget,
        playlist_id: int,
    ) -> None:
        for song in self._selected_songs(table):
            remove_song_from_playlist(playlist_id, song.file_path)
        self._refresh_playlist_tab(playlist_id)

    def _add_music(self) -> None:
        if get_library_root() is None:
            self._show_message(
                QMessageBox.Icon.Information,
                self,
                "Set Music Folder",
                "Choose your music folder before adding songs.",
            )
            return

        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Music",
            "",
            "Audio Files (*.mp3 *.wav);;MP3 Files (*.mp3);;WAV Files (*.wav)",
        )
        if not file_paths:
            return

        result = import_songs([Path(file_path) for file_path in file_paths])
        self._refresh_all_tables()
        self._show_import_result(result)

    def _relink_missing(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Choose Your Local Music Folder",
        )
        if not folder:
            return

        set_library_root(Path(folder))
        result = relink_missing_songs(Path(folder))
        self._refresh_all_tables()
        self._show_relink_result(result)

    def _delete_selected_song(self) -> None:
        table = self._current_song_table()
        if table is None:
            return

        songs = self._selected_songs(table)
        if not songs:
            self._show_message(
                QMessageBox.Icon.Information,
                self,
                "Delete Song",
                "Select a song first.",
            )
            return

        song = songs[0]
        answer = self._show_message(
            QMessageBox.Icon.Question,
            self,
            "Delete Song",
            f'Remove "{song.title}" from your library?\n\n'
            "The audio file will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        playing_song = (
            self._songs[self._current_song_index]
            if 0 <= self._current_song_index < len(self._songs)
            else None
        )
        if playing_song is not None and playing_song.file_path == song.file_path:
            self._player.stop()
            self._player.setSource(QUrl())
            self._current_song_index = -1
            self._songs = []
            if self._now_playing is not None:
                self._now_playing.setText("No song selected")
        elif any(item.file_path == song.file_path for item in self._songs):
            self._songs = [
                item for item in self._songs if item.file_path != song.file_path
            ]
            if playing_song is not None:
                self._current_song_index = next(
                    (
                        index
                        for index, item in enumerate(self._songs)
                        if item.file_path == playing_song.file_path
                    ),
                    -1,
                )

        delete_song(song.file_path)
        self._refresh_all_tables()

    def _current_song_table(self) -> QTableWidget | None:
        if self._view_tabs is None:
            return None
        page = self._view_tabs.currentWidget()
        return page.findChild(QTableWidget) if page is not None else None

    @staticmethod
    def _show_message(
        icon: QMessageBox.Icon,
        parent: QWidget,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
        default_button: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    ) -> QMessageBox.StandardButton:
        message = QMessageBox(icon, title, text, buttons, parent)
        message.setDefaultButton(default_button)
        message.exec()
        return message.standardButton(message.clickedButton())

    def _show_relink_result(self, result: RelinkResult) -> None:
        details = [f"Relinked: {result.relinked}"]
        if result.missing:
            details.append(f"Not found: {len(result.missing)}")
            details.extend(f"- {name}" for name in result.missing)
        if result.ambiguous:
            details.append(f"Multiple matches: {len(result.ambiguous)}")
            details.extend(f"- {name}" for name in result.ambiguous)

        if result.missing or result.ambiguous:
            self._show_message(
                QMessageBox.Icon.Warning,
                self,
                "Relink Results",
                "\n".join(details),
            )
        else:
            self._show_message(
                QMessageBox.Icon.Information,
                self,
                "Relink Results",
                "\n".join(details),
            )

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
            self._show_message(
                QMessageBox.Icon.Warning,
                self,
                "Music Import Warning",
                "\n".join(details),
            )
        elif result.duplicates:
            self._show_message(
                QMessageBox.Icon.Information,
                self,
                "Music Import",
                "\n".join(details),
            )
        else:
            self._show_message(
                QMessageBox.Icon.Information,
                self,
                "Music Import",
                "\n".join(details),
            )

    def _connect_player_signals(self) -> None:
        self._player.positionChanged.connect(self._update_position)
        self._player.durationChanged.connect(self._update_duration)
        self._player.playbackStateChanged.connect(self._update_play_button)
        self._player.errorOccurred.connect(self._show_playback_error)

    def _songs_in_table_order(self, table: QTableWidget) -> list[Song]:
        songs = self._table_songs.get(table, {})
        ordered: list[Song] = []
        for row in range(table.rowCount()):
            title_item = table.item(row, 0)
            if title_item is None:
                continue
            file_path = title_item.data(Qt.ItemDataRole.UserRole)
            song = songs.get(file_path)
            if song is not None:
                ordered.append(song)
        return ordered

    def _play_table_row(self, table: QTableWidget, row: int) -> None:
        title_item = table.item(row, 0)
        if title_item is None:
            return
        file_path = title_item.data(Qt.ItemDataRole.UserRole)
        song = self._table_songs.get(table, {}).get(file_path)
        if song is None:
            return

        self._songs = self._songs_in_table_order(table)
        self._current_song_index = next(
            (
                index
                for index, queued_song in enumerate(self._songs)
                if queued_song.file_path == song.file_path
            ),
            -1,
        )
        if self._current_song_index >= 0:
            self._play_song(self._current_song_index)

    def _play_song(self, index: int) -> None:
        if not 0 <= index < len(self._songs):
            return

        song = self._songs[index]
        self._current_song_index = index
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
            self._show_message(
                QMessageBox.Icon.Warning,
                self,
                "Playback Error",
                error_string,
            )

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
