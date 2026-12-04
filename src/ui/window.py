from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QSize, QUrl, Qt
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QFrame,
    QFileDialog,
    QGridLayout,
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
    Song,
    SUPPORTED_EXTENSIONS,
    add_songs_to_playlist,
    create_playlist,
    delete_song,
    delete_playlist,
    import_songs,
    list_playlists,
    load_songs,
    read_embedded_artwork,
    remove_song_from_playlist,
    update_song_metadata,
)

ALBUM_ART_PLACEHOLDER_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets"
    / "images"
    / "album-art-placeholder.png"
)
ALBUM_ART_SIZE = QSize(128, 128)


# show readable dates while leaving the stored timestamp unchanged
def _format_relative_date(date_added: str) -> str:
    if not date_added:
        return ""
    try:
        timestamp = datetime.fromisoformat(date_added)
    except ValueError:
        return date_added

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    added_date = timestamp.astimezone().date()
    today = datetime.now().astimezone().date()
    days_ago = (today - added_date).days

    if days_ago == 0:
        return "Today"
    if days_ago == 1:
        return "Yesterday"
    if days_ago < 0:
        days_ahead = -days_ago
        return "Tomorrow" if days_ahead == 1 else f"In {days_ahead} days"
    if days_ago < 7:
        return f"{days_ago} days ago"

    weeks_ago = days_ago // 7
    months_ago = (today.year - added_date.year) * 12 + today.month - added_date.month
    if today.day < added_date.day:
        months_ago -= 1
    if months_ago < 1:
        return f"{weeks_ago} weeks ago"
    if months_ago < 12:
        return f"{months_ago} month{'s' if months_ago != 1 else ''} ago"

    years_ago = months_ago // 12
    return f"{years_ago} year{'s' if years_ago != 1 else ''} ago"


# sort visible labels using their original timestamps
class DateAddedItem(QTableWidgetItem):
    def __lt__(self, other: QTableWidgetItem) -> bool:
        if not isinstance(other, DateAddedItem):
            return super().__lt__(other)
        added_date = str(self.data(Qt.ItemDataRole.UserRole) or "")
        other_added_date = str(other.data(Qt.ItemDataRole.UserRole) or "")
        return added_date < other_added_date


# main window and interactions for the music player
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
        self._play_button: QPushButton | None = None
        self._elapsed_label: QLabel | None = None
        self._duration_label: QLabel | None = None
        self._progress_slider: QSlider | None = None
        self._volume_slider: QSlider | None = None
        self._file_drop_targets: set[QWidget] = set()
        self._artwork_pixmaps: dict[str, QPixmap] = {}
        self._previewed_song_path: str | None = None
        self._track_preview_art: QLabel | None = None
        self._track_preview_title: QLabel | None = None
        self._build_ui()
        self._connect_player_signals()
        # use the visible table order as the initial playback sequence
        if self._view_tabs is not None:
            table = self._view_tabs.currentWidget().findChild(QTableWidget)
            if table is not None:
                self._songs = self._songs_in_table_order(table)

    def _build_ui(self) -> None:
        # keep the library area resizable above the fixed playback controls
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

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # send supported local file drops through the normal import flow
        if watched not in self._file_drop_targets:
            return super().eventFilter(watched, event)

        if isinstance(event, (QDragEnterEvent, QDragMoveEvent)):
            if self._dropped_audio_files(event.mimeData()):
                event.acceptProposedAction()
            else:
                event.ignore()
            return True

        if isinstance(event, QDropEvent):
            paths = self._dropped_audio_files(event.mimeData())
            if paths:
                event.acceptProposedAction()
                self._import_music_files(paths)
            else:
                event.ignore()
            return True

        return super().eventFilter(watched, event)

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

        delete_music = QPushButton("Delete Song")
        delete_music.setObjectName("toolbarButton")
        delete_music.setToolTip("Remove the selected song from the library")
        delete_music.clicked.connect(self._delete_selected_song)
        layout.addWidget(delete_music)

        return toolbar

    def _build_sidebar(self) -> QFrame:
        # let the playlist card and artwork card resize independently
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setObjectName("sidebarSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(5)

        playlist_card = QFrame()
        playlist_card.setObjectName("playlistCard")
        playlist_layout = QVBoxLayout(playlist_card)
        playlist_layout.setContentsMargins(8, 10, 8, 8)
        playlist_layout.setSpacing(6)

        heading = QLabel("PLAYLISTS")
        heading.setObjectName("sectionHeading")
        playlist_layout.addWidget(heading)

        playlists = QListWidget()
        playlists.setObjectName("playlistList")
        playlists.itemClicked.connect(self._open_playlist)
        playlists.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        playlists.customContextMenuRequested.connect(
            self._show_playlist_context_menu
        )
        self._playlist_list = playlists
        self._refresh_playlist_list()
        playlist_layout.addWidget(playlists, 1)

        add_button = QPushButton("+ New Playlist")
        add_button.setObjectName("secondaryButton")
        add_button.clicked.connect(self._create_new_playlist)
        playlist_layout.addWidget(add_button)
        delete_button = QPushButton("Delete Playlist")
        delete_button.setObjectName("secondaryButton")
        delete_button.clicked.connect(self._delete_selected_playlist)
        playlist_layout.addWidget(delete_button)
        splitter.addWidget(playlist_card)

        preview_card = QFrame()
        preview_card.setObjectName("trackPreviewCard")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(8, 7, 8, 8)
        preview_layout.setSpacing(5)

        self._track_preview_art = QLabel("No artwork")
        self._track_preview_art.setObjectName("trackPreviewArtwork")
        self._track_preview_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._track_preview_art.setFixedSize(ALBUM_ART_SIZE)
        preview_layout.addWidget(
            self._track_preview_art,
            0,
            Qt.AlignmentFlag.AlignHCenter,
        )

        self._track_preview_title = QLabel()
        self._track_preview_title.setObjectName("trackPreviewTitle")
        self._track_preview_title.setWordWrap(True)
        self._track_preview_title.setAlignment(
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
        )
        preview_layout.addWidget(self._track_preview_title)

        splitter.addWidget(preview_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([280, 170])
        layout.addWidget(splitter)
        self._update_track_preview(None)
        return sidebar

    def _build_song_table(self) -> QTabWidget:
        # keep the main library and user playlists in the same tab system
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
            ["Title", "Album Artist", "Album", "Length", "Date Added"]
        )
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked)
        table.setSortingEnabled(False)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.horizontalHeader().setStretchLastSection(True)
        table.setColumnWidth(0, 220)
        table.setColumnWidth(1, 150)
        table.setColumnWidth(2, 170)
        table.setColumnWidth(3, 80)
        table.setColumnWidth(4, 170)

        delete_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), table)
        delete_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        delete_shortcut.activated.connect(
            lambda song_table=table: self._delete_song_from_table(song_table)
        )

        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            play_shortcut = QShortcut(QKeySequence(key), table)
            play_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            play_shortcut.activated.connect(
                lambda song_table=table: self._play_selected_song(song_table)
            )

        if view == "library":
            for target in (panel, heading, table.viewport()):
                target.setAcceptDrops(True)
                target.installEventFilter(self)
                self._file_drop_targets.add(target)

        self._table_views[table] = (view, playlist_id)
        self._table_songs[table] = {}
        table.cellDoubleClicked.connect(
            lambda row, column, song_table=table: self._handle_song_cell_double_click(
                song_table, row, column
            )
        )
        table.itemChanged.connect(
            lambda item, song_table=table: self._song_metadata_changed(
                song_table,
                item,
            )
        )
        table.cellClicked.connect(
            lambda row, _column, song_table=table: self._preview_table_row(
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
        # avoid treating table refreshes as user metadata edits
        previous_blocked = table.blockSignals(True)
        try:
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
                    item = (
                        DateAddedItem(_format_relative_date(value))
                        if column == 4
                        else QTableWidgetItem(value)
                    )
                    if column < 3:
                        # store the path on every editable cell for reliable updates
                        item.setData(Qt.ItemDataRole.UserRole, song.file_path)
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                    else:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if column == 0:
                        item.setToolTip(song.file_path)
                    elif column == 4:
                        item.setToolTip(song.date_added)
                        item.setData(Qt.ItemDataRole.UserRole, song.date_added)
                    table.setItem(row, column, item)
            self._table_songs[table] = song_by_path
            table.setSortingEnabled(True)
            table.sortItems(0, Qt.SortOrder.AscendingOrder)
        finally:
            table.blockSignals(previous_blocked)

    def _handle_song_cell_double_click(
        self,
        table: QTableWidget,
        row: int,
        column: int,
    ) -> None:
        if column >= 3:
            self._play_table_row(table, row)

    def _song_metadata_changed(
        self,
        table: QTableWidget,
        item: QTableWidgetItem,
    ) -> None:
        # save the edited tag and refresh matching rows in every open view
        field_by_column = {0: "title", 1: "artist", 2: "album"}
        field = field_by_column.get(item.column())
        if field is None:
            return

        file_path = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(file_path, str):
            return

        try:
            update_song_metadata(file_path, field, item.text())
            updated_song = next(
                song for song in load_songs() if song.file_path == file_path
            )
        except (OSError, ValueError, sqlite3.Error, StopIteration) as error:
            previous_song = self._table_songs.get(table, {}).get(file_path)
            previous_value = (
                getattr(previous_song, field)
                if previous_song is not None
                else ""
            )
            previous_blocked = table.blockSignals(True)
            item.setText(previous_value)
            table.blockSignals(previous_blocked)
            self._show_message(
                QMessageBox.Icon.Warning,
                self,
                "Could Not Save Metadata",
                str(error),
            )
            return

        for song_table, songs_by_path in self._table_songs.items():
            if file_path not in songs_by_path:
                continue
            songs_by_path[file_path] = updated_song
            previous_blocked = song_table.blockSignals(True)
            try:
                was_sorting = song_table.isSortingEnabled()
                sort_column = song_table.horizontalHeader().sortIndicatorSection()
                sort_order = song_table.horizontalHeader().sortIndicatorOrder()
                song_table.setSortingEnabled(False)
                for row in range(song_table.rowCount()):
                    path_item = song_table.item(row, 0)
                    if (
                        path_item is None
                        or path_item.data(Qt.ItemDataRole.UserRole) != file_path
                    ):
                        continue
                    song_table.item(row, 0).setText(updated_song.title)
                    song_table.item(row, 1).setText(updated_song.artist)
                    song_table.item(row, 2).setText(updated_song.album)
                song_table.setSortingEnabled(was_sorting)
                if was_sorting:
                    song_table.sortItems(sort_column, sort_order)
            finally:
                song_table.blockSignals(previous_blocked)

        if self._previewed_song_path == file_path:
            self._update_track_preview(updated_song)

    def _preview_table_row(self, table: QTableWidget, row: int) -> None:
        title_item = table.item(row, 0)
        if title_item is None:
            return
        file_path = title_item.data(Qt.ItemDataRole.UserRole)
        song = self._table_songs.get(table, {}).get(file_path)
        if song is not None:
            self._update_track_preview(song)

    def _update_track_preview(self, song: Song | None) -> None:
        if self._track_preview_title is None or self._track_preview_art is None:
            return

        self._previewed_song_path = song.file_path if song is not None else None
        self._track_preview_title.setText(
            song.title if song is not None else ""
        )
        pixmap = self._track_artwork_pixmap(song)
        if pixmap.isNull():
            self._track_preview_art.clear()
            self._track_preview_art.setText("No artwork")
        else:
            self._track_preview_art.setText("")
            self._track_preview_art.setPixmap(pixmap)

    def _track_artwork_pixmap(self, song: Song | None) -> QPixmap:
        # cache decoded covers to keep track selection responsive
        if song is not None:
            cached_pixmap = self._artwork_pixmaps.get(song.file_path)
            if cached_pixmap is not None:
                return cached_pixmap

            image_data = read_embedded_artwork(Path(song.file_path))
            pixmap = QPixmap()
            if image_data is not None:
                pixmap.loadFromData(image_data)
        else:
            pixmap = QPixmap()

        if pixmap.isNull():
            pixmap.load(str(ALBUM_ART_PLACEHOLDER_PATH))
        if not pixmap.isNull():
            pixmap = pixmap.scaled(
                ALBUM_ART_SIZE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        if song is not None:
            self._artwork_pixmaps[song.file_path] = pixmap
        return pixmap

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
        # reuse an existing tab when the playlist has already been opened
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
        self._preview_table_row(table, item.row())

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
        menu.addSeparator()
        delete_action = menu.addAction("Delete Song")
        delete_action.triggered.connect(
            lambda _checked=False: self._delete_song_from_table(table)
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
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Music",
            "",
            "Audio Files (*.mp3 *.wav);;MP3 Files (*.mp3);;WAV Files (*.wav)",
        )
        if not file_paths:
            return

        self._import_music_files([Path(file_path) for file_path in file_paths])

    @staticmethod
    def _dropped_audio_files(mime_data: QMimeData) -> list[Path]:
        if not mime_data.hasUrls():
            return []

        paths = []
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.suffix.casefold() in SUPPORTED_EXTENSIONS and path.is_file():
                paths.append(path)
        return paths

    def _import_music_files(self, paths: list[Path]) -> None:
        result = import_songs(paths)
        self._artwork_pixmaps.clear()
        self._refresh_all_tables()
        if self._previewed_song_path is not None:
            previewed_song = next(
                (
                    song
                    for song in load_songs()
                    if song.file_path == self._previewed_song_path
                ),
                None,
            )
            self._update_track_preview(previewed_song)
        self._show_import_result(result)

    def _delete_selected_song(self) -> None:
        table = self._current_song_table()
        if table is None:
            return

        self._delete_song_from_table(table, notify_if_empty=True)

    def _delete_song_from_table(
        self,
        table: QTableWidget,
        *,
        notify_if_empty: bool = False,
    ) -> None:
        # remove library records without deleting the audio file
        songs = self._selected_songs(table)
        if not songs:
            if notify_if_empty:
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

        if song.file_path == self._previewed_song_path:
            self._update_track_preview(None)
            self._artwork_pixmaps.pop(song.file_path, None)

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

    def _show_import_result(self, result: ImportResult) -> None:
        details: list[str] = []
        if result.imported:
            details.append(f"Imported: {len(result.imported)}")
        if result.duplicates:
            details.append(f"Duplicate files: {len(result.duplicates)}")
        if result.metadata_refreshed:
            details.append(f"Metadata refreshed: {result.metadata_refreshed}")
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
        self._player.mediaStatusChanged.connect(self._handle_media_status)
        self._player.playbackStateChanged.connect(self._update_play_button)
        self._player.errorOccurred.connect(self._show_playback_error)

    def _songs_in_table_order(self, table: QTableWidget) -> list[Song]:
        # follow the current sorted table order when advancing playback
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

    def _play_selected_song(self, table: QTableWidget) -> None:
        # play a new selection or toggle the current selection without restarting it
        selected_rows = table.selectionModel().selectedRows()
        row = selected_rows[0].row() if selected_rows else table.currentRow()
        title_item = table.item(row, 0) if row >= 0 else None
        if title_item is None:
            return

        file_path = title_item.data(Qt.ItemDataRole.UserRole)
        song = self._table_songs.get(table, {}).get(file_path)
        if song is None:
            return

        current_source = self._player.source().toLocalFile()
        if current_source and Path(current_source).resolve() == Path(song.file_path).resolve():
            if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self._player.pause()
            else:
                self._player.play()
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
        self._update_track_preview(song)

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
            index = (self._current_song_index + 1) % len(self._songs)
            self._play_song(index)

    def _handle_media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        # wrap playback when the current track reaches the end
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._play_next()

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
        # center transport controls and keep volume available at the right
        playback = QFrame()
        playback.setObjectName("playbackBar")
        layout = QVBoxLayout(playback)
        layout.setContentsMargins(10, 4, 10, 5)
        layout.setSpacing(3)

        controls_layout = QGridLayout()
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setHorizontalSpacing(8)
        for column in range(3):
            controls_layout.setColumnStretch(column, 1)

        controls = QWidget()
        transport_layout = QHBoxLayout(controls)
        transport_layout.setContentsMargins(0, 0, 0, 0)
        transport_layout.setSpacing(8)
        previous = QToolButton()
        previous.setText("<<")
        previous.setToolTip("Previous")
        previous.setObjectName("transportButton")
        previous.clicked.connect(self._play_previous)
        transport_layout.addWidget(previous)

        self._play_button = QPushButton("PLAY")
        self._play_button.setObjectName("playButton")
        self._play_button.clicked.connect(self._toggle_playback)
        transport_layout.addWidget(self._play_button)

        next_button = QToolButton()
        next_button.setText(">>")
        next_button.setToolTip("Next")
        next_button.setObjectName("transportButton")
        next_button.clicked.connect(self._play_next)
        transport_layout.addWidget(next_button)
        controls_layout.addWidget(
            controls,
            0,
            1,
            Qt.AlignmentFlag.AlignCenter,
        )

        volume_control = QWidget()
        volume_control.setFixedWidth(160)
        volume_layout = QHBoxLayout(volume_control)
        volume_layout.setContentsMargins(0, 0, 0, 0)
        volume_layout.setSpacing(6)
        volume_label = QLabel("VOL")
        volume_label.setObjectName("timeLabel")
        volume_label.setToolTip("Volume")
        volume_layout.addWidget(volume_label)

        self._volume_slider = QSlider(Qt.Orientation.Horizontal)
        self._volume_slider.setObjectName("volumeSlider")
        self._volume_slider.setRange(0, 100)
        self._volume_slider.setValue(round(self._audio_output.volume() * 100))
        self._volume_slider.setToolTip("Volume")
        self._volume_slider.valueChanged.connect(
            lambda value: self._audio_output.setVolume(value / 100)
        )
        volume_layout.addWidget(self._volume_slider)
        controls_layout.setColumnMinimumWidth(0, volume_control.width())
        controls_layout.addWidget(
            volume_control,
            0,
            2,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        layout.addLayout(controls_layout)

        progress_layout = QHBoxLayout()
        progress_layout.setContentsMargins(0, 0, 0, 0)
        progress_layout.setSpacing(8)
        self._elapsed_label = QLabel("0:00")
        self._elapsed_label.setObjectName("timeLabel")
        progress_layout.addWidget(self._elapsed_label)

        self._progress_slider = QSlider(Qt.Orientation.Horizontal)
        self._progress_slider.setObjectName("progressSlider")
        self._progress_slider.setRange(0, 0)
        self._progress_slider.sliderMoved.connect(self._seek)
        progress_layout.addWidget(self._progress_slider, 1)

        self._duration_label = QLabel("0:00")
        self._duration_label.setObjectName("timeLabel")
        progress_layout.addWidget(self._duration_label)
        layout.addLayout(progress_layout)
        return playback
