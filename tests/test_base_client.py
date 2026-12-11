from unittest.mock import patch

import pytest

from blue_cli.base_client import BluesoundBaseClient, Song
from blue_cli.playlist_service import PlaylistInfo, PlaylistSong


@pytest.fixture
def client() -> BluesoundBaseClient:
    return BluesoundBaseClient("127.0.0.1", 11000)


def test_play_requests_playback_without_a_song_id(client: BluesoundBaseClient) -> None:
    with patch.object(BluesoundBaseClient, "_make_request") as request:
        client.play()

    request.assert_called_once_with("Play")


def test_stop_requests_stop(client: BluesoundBaseClient) -> None:
    with patch.object(BluesoundBaseClient, "_make_request") as request:
        client.stop()

    request.assert_called_once_with("Stop")


def test_pause_toggles_playback(client: BluesoundBaseClient) -> None:
    with patch.object(BluesoundBaseClient, "_make_request") as request:
        client.pause()

    request.assert_called_once_with("Pause", params={"toggle": 1})


def _queue() -> PlaylistInfo:
    return PlaylistInfo(
        songs=[
            PlaylistSong(id=1, artist="A", album="First", title="1", album_id=10),
            PlaylistSong(id=2, artist="A", album="First", title="2", album_id=10),
            PlaylistSong(id=3, artist="B", album="Second", title="3", album_id=20),
            PlaylistSong(id=4, artist="B", album="Second", title="4", album_id=20),
        ]
    )


def _cleanup(client: BluesoundBaseClient, current_id: int, album_id: int = 20, **kwargs) -> list:
    song = Song(artist="B", title="Second", album="Second", song_id=current_id, album_id=album_id)
    with (
        patch.object(BluesoundBaseClient, "current_song_id", return_value=song),
        patch.object(client.playlist_service, "get_playlist", return_value=_queue()),
        patch.object(BluesoundBaseClient, "_make_request") as request,
    ):
        client.cleanup(**kwargs)
    return request.call_args_list


def test_cleanup_stops_at_current_album(client: BluesoundBaseClient) -> None:
    calls = _cleanup(client, current_id=4)

    assert calls == [
        (("Delete",), {"params": {"id": 0}}),
        (("Delete",), {"params": {"id": 0}}),
    ]


def test_cleanup_until_song_uses_old_behaviour(client: BluesoundBaseClient) -> None:
    calls = _cleanup(client, current_id=4, until_song=True)

    assert len(calls) == 3


def test_cleanup_does_nothing_when_album_is_first(client: BluesoundBaseClient) -> None:
    calls = _cleanup(client, current_id=1, album_id=10)

    assert calls == []
