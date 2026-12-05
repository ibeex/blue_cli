"""Tests for playlist parsing and artist ID lookup."""

from types import SimpleNamespace
from typing import cast

from requests import Response

from blue_cli.playlist_service import PlaylistInfo, PlaylistService, PlaylistSong


def _parse(xml: str) -> PlaylistInfo:
    service = PlaylistService(SimpleNamespace())
    response = cast(Response, SimpleNamespace(text=xml))
    return service._parse_playlist_response(response)  # noqa: SLF001


def test_playlist_song_parses_artist_id() -> None:
    playlist = _parse(
        """
        <playlist>
          <song>
            <id>7</id><art>One</art><alb>First</alb><title>A</title>
            <albumid>10</albumid><artistid>11</artistid>
          </song>
          <song>
            <id>8</id><art>Other</art><alb>Second</alb><title>B</title>
            <albumid>20</albumid><artistid>22</artistid>
          </song>
        </playlist>
        """
    )

    assert [(song.id, song.artist_id) for song in playlist.songs] == [(7, 11), (8, 22)]
    assert playlist.artist_ids_by_name == {"one": 11, "other": 22}


def test_playlist_song_without_artist_id() -> None:
    playlist = _parse(
        """
        <playlist>
          <song>
            <id>7</id><art>One</art><alb>First</alb><title>A</title>
            <albumid>10</albumid>
          </song>
        </playlist>
        """
    )

    assert playlist.songs[0].artist_id is None
    assert playlist.artist_ids_by_name == {}


def test_artist_ids_by_name_is_casefolded_and_first_wins() -> None:
    playlist = PlaylistInfo(
        songs=[
            PlaylistSong(1, "Artist", "First", "A", 1, artist_id=11),
            PlaylistSong(2, "artist", "First", "B", 1, artist_id=99),
            PlaylistSong(3, "Other", "Second", "C", 2, artist_id=None),
        ]
    )

    assert playlist.artist_ids_by_name == {"artist": 11}
