#!/usr/bin/env python3
# -*- coding: UTF-8 -*-
from dataclasses import dataclass

import jmespath
import xmltodict
from requests import Response

from .errors import BlueOSError


@dataclass
class PlaylistSong:
    """Represents a song in the playlist"""

    id: int
    artist: str
    album: str
    title: str
    album_id: int
    artist_id: int | None = None

    def __str__(self):
        return f"{self.id:>3}: {self.artist} - {self.album}: {self.title}"


@dataclass
class PlaylistInfo:
    """Container for playlist data"""

    songs: list[PlaylistSong]

    @property
    def artist_ids_by_name(self) -> dict[str, int]:
        """Map casefolded artist names to TIDAL artist IDs.

        The first ID for a name wins, matching the queue's display artist.
        Songs without an ``artistid`` are omitted.
        """
        artist_ids: dict[str, int] = {}
        for song in self.songs:
            if song.artist_id is not None:
                artist_ids.setdefault(song.artist.casefold(), song.artist_id)
        return artist_ids

    def get_songs_by_album_id(self, album_id: int) -> list[PlaylistSong]:
        """Get all songs from a specific album"""
        return [song for song in self.songs if song.album_id == album_id]

    @staticmethod
    def _get_dominant_artist(artists: list[str]) -> str:
        """Determine the display artist from a list of artists.

        Returns the most common artist if it represents >50% of tracks,
        otherwise returns 'Various Artists'.
        """
        if not artists:
            return ""

        from collections import Counter

        artist_counts = Counter(artists)
        most_common_artist, count = artist_counts.most_common(1)[0]

        if count > len(artists) / 2:
            return most_common_artist
        return "Various Artists"

    def get_unique_albums(self) -> list[tuple[str, str, int, int]]:
        """Get unique albums as (artist, album, song_count, album_id)"""
        album_dict = {}
        for song in self.songs:
            key = (song.album, song.album_id)
            if key not in album_dict:
                album_dict[key] = {"count": 0, "artists": []}
            album_dict[key]["count"] += 1
            album_dict[key]["artists"].append(song.artist)

        return [
            (self._get_dominant_artist(data["artists"]), album, data["count"], album_id)
            for (album, album_id), data in album_dict.items()
        ]

    def get_albums_with_last_song_id(self) -> list[tuple[str, str, int, int, int]]:
        """Get unique albums as (artist, album, song_count, album_id, last_song_id)"""
        album_dict = {}
        for song in self.songs:
            key = (song.album, song.album_id)
            if key not in album_dict:
                album_dict[key] = {"count": 0, "last_song_id": 0, "artists": []}
            album_dict[key]["count"] += 1
            album_dict[key]["last_song_id"] = max(album_dict[key]["last_song_id"], song.id)
            album_dict[key]["artists"].append(song.artist)

        return [
            (
                self._get_dominant_artist(data["artists"]),
                album,
                data["count"],
                album_id,
                data["last_song_id"],
            )
            for (album, album_id), data in album_dict.items()
        ]

    def get_contiguous_album_blocks(self) -> list[tuple[str, str, int, int, int]]:
        """Get contiguous album blocks as (artist, album, song_count, album_id, last_song_id)

        Unlike get_albums_with_last_song_id(), this treats each contiguous sequence
        of the same album as a separate entry, so duplicate albums in the queue
        are shown separately.
        """
        if not self.songs:
            return []

        blocks = []
        current_key = (self.songs[0].album, self.songs[0].album_id)
        block_count = 1
        block_last_id = self.songs[0].id
        block_artists = [self.songs[0].artist]

        for song in self.songs[1:]:
            song_key = (song.album, song.album_id)
            if song_key == current_key:
                block_count += 1
                block_last_id = song.id
                block_artists.append(song.artist)
            else:
                album, album_id = current_key
                artist = self._get_dominant_artist(block_artists)
                blocks.append((artist, album, block_count, album_id, block_last_id))
                current_key = song_key
                block_count = 1
                block_last_id = song.id
                block_artists = [song.artist]

        album, album_id = current_key
        artist = self._get_dominant_artist(block_artists)
        blocks.append((artist, album, block_count, album_id, block_last_id))
        return blocks

    def find_song_by_id(self, song_id: int) -> PlaylistSong | None:
        """Find a song by its ID"""
        return next((song for song in self.songs if song.id == song_id), None)

    def find_next_album_song(self, current_song_id: int) -> PlaylistSong | None:
        """Find the first song of the next album after the current song (by position)"""
        # Find current song by position/index, not just by ID
        current_index = None
        for i, song in enumerate(self.songs):
            if song.id == current_song_id:
                current_index = i
                break

        if current_index is None:
            return None

        current_album = self.songs[current_index].album

        # Look forward from current position to find next album
        for i in range(current_index + 1, len(self.songs)):
            if self.songs[i].album != current_album:
                return self.songs[i]

        # If we reached the end, return the first song
        return self.songs[0] if self.songs else None


class PlaylistService:
    """Centralized service for playlist operations"""

    def __init__(self, base_client):
        self.base_client = base_client

    def _make_playlist_request(self) -> Response:
        """Make the Playlist API request"""
        return self.base_client._make_request("Playlist")

    def _parse_playlist_response(self, response: Response) -> PlaylistInfo:
        """Parse playlist XML response into PlaylistInfo"""
        obj = xmltodict.parse(response.text, attr_prefix="", dict_constructor=dict)
        if obj is None:
            raise BlueOSError("Could not parse BlueOS playlist response")

        songs_node = jmespath.search("playlist.song", obj)
        if isinstance(songs_node, dict):
            # xmltodict collapses a single <song> into a mapping.
            songs_node = [songs_node]
        if not isinstance(songs_node, list):
            return PlaylistInfo(songs=[])

        songs_data = [
            [
                song.get("id"),
                song.get("art"),
                song.get("alb"),
                song.get("title"),
                song.get("albumid"),
                song.get("artistid"),
            ]
            for song in songs_node
            if isinstance(song, dict)
        ]
        if not songs_data:
            return PlaylistInfo(songs=[])

        songs = []
        for song_data in songs_data:
            if len(song_data) < 5 or song_data[0] is None:
                continue
            try:
                song_id = int(song_data[0])
            except (TypeError, ValueError):
                continue

            album_id_value = song_data[4]
            try:
                album_db_id = int(album_id_value) if album_id_value else 0
            except (TypeError, ValueError):
                album_db_id = 0

            artist_id: int | None = None
            artist_id_value = song_data[5] if len(song_data) >= 6 else None
            if artist_id_value:
                try:
                    artist_id = int(artist_id_value)
                except (TypeError, ValueError):
                    artist_id = None

            songs.append(
                PlaylistSong(
                    id=song_id,
                    artist=song_data[1] or "",
                    album=song_data[2] or "",
                    title=song_data[3] or "",
                    album_id=album_db_id,
                    artist_id=artist_id,
                )
            )

        return PlaylistInfo(songs=songs)

    def get_playlist(self) -> PlaylistInfo:
        """Get the current playlist"""
        response = self._make_playlist_request()
        return self._parse_playlist_response(response)

    def get_formatted_queue_list(self) -> list[str]:
        """Get playlist formatted for FZF display"""
        playlist = self.get_playlist()
        return [str(song) for song in playlist.songs]

    def get_albums_summary(self) -> list[tuple[str, str, int, int]]:
        """Get unique albums summary"""
        playlist = self.get_playlist()
        return playlist.get_unique_albums()

    def get_albums_with_positions(self) -> list[tuple[str, str, int, int, int]]:
        """Get albums with last song positions"""
        playlist = self.get_playlist()
        return playlist.get_albums_with_last_song_id()

    def get_album_blocks(self) -> list[tuple[str, str, int, int, int]]:
        """Get contiguous album blocks (treats duplicate albums as separate entries)"""
        playlist = self.get_playlist()
        return playlist.get_contiguous_album_blocks()

    def get_albums_up_to_current(
        self, current_song_id: int, current_artist: str, current_album: str
    ) -> list[tuple[str, str, int, int, int]]:
        """Get albums following original show_queue filtering logic"""
        playlist = self.get_playlist()

        # Replicate original logic: iterate through all songs, track first occurrence of each album
        seen_album_ids = set()
        filtered_albums = []

        for song in playlist.songs:
            if song.album_id not in seen_album_ids:
                seen_album_ids.add(song.album_id)

                # For current album, skip if this first song's ID > current song ID
                if song.artist == current_artist and song.album == current_album:
                    if song.id > current_song_id:
                        continue  # Skip this album

                # Use the song ID of the FIRST occurrence (this song), not the max
                first_song_id = song.id
                count = sum(1 for s in playlist.songs if s.album_id == song.album_id)

                filtered_albums.append(
                    (song.artist, song.album, count, song.album_id, first_song_id)
                )

        return filtered_albums

    def find_next_album_song_id(self, current_song_id: int) -> int | None:
        """Find the ID of the first song in the next album"""
        playlist = self.get_playlist()
        next_song = playlist.find_next_album_song(current_song_id)
        return next_song.id if next_song else None
