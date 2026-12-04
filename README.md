# Mini-Player

For now, run the `.bat` for now: double-click [`run.bat`](./run.bat) to start the app.
It creates a local virtual environment and installs the required packages if needed.

## What this project is

Mini-Player is a Windows desktop music player built with Python and PySide6. It
imports audio files into a local library and plays them from their existing
locations. The library database is stored per computer in
`%LOCALAPPDATA%\MiniPlayer`. The audio files themselves are not copied there. The current supported audio formats are MP3 and WAV

## What this project isnt

a good project

## Current features

- Import MP3 and WAV files using the file picker or drag and drop
- Read title, album artist, album, and duration metadata; missing values use
  fallback labels
- Display embedded album artwork when available
- Edit title, album artist, and album by double clicking the table cell. Edits
  are saved to the audio file tags and the local library
- Create and delete playlists, and add or remove songs from playlists
- Sort the music table, delete songs from the library, and see relative
  “Date Added” labels
- Play, pause, skip tracks, seek, and adjust volume. Enter and Space toggle
  playback for the selected song

## Not implemented yet

- Dedicated album and artist browsing pages
- Library search and filtering
- Playlist renaming
- Player device management, USB serial communication, and music syncing or
  transfers
- M4A and WebM support
- A packaged `.exe` or installer. For now, use `run.bat`