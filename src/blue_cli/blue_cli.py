import functools
import shutil
from pathlib import Path

import click

from .ai_service import AIRecommendationService
from .config import get_host, get_port
from .console import console
from .errors import BlueOSError
from .tidal_service import TidalService
from .usb_service import UsbService as BlueSound

FZF_AVAILABLE = shutil.which("fzf") is not None
rprint = console.print

if not FZF_AVAILABLE:
    rprint("can't find [bold red]fzf[/] executable")
    rprint("install [bold red]fzf[/]")
    exit(1)


class AliasedGroup(click.Group):
    def get_command(self, ctx, cmd_name):
        rv = click.Group.get_command(self, ctx, cmd_name)
        if rv is not None:
            return rv
        matches = [x for x in self.list_commands(ctx) if x.startswith(cmd_name)]
        if not matches:
            return None
        elif len(matches) == 1:
            return click.Group.get_command(self, ctx, matches[0])
        ctx.fail(f"Too many matches: {', '.join(sorted(matches))}")

    def resolve_command(self, ctx, args):
        # always return the full command name
        _, cmd, args = super().resolve_command(ctx, args)
        if isinstance(cmd, None.__class__):
            return None, None, args
        return cmd.name, cmd, args


def with_blue_service(func):
    """Decorator to inject BlueSound service into command"""

    @click.option("--host", default=get_host(), help=f"BlueOS host (default: {get_host()})")
    @click.option(
        "--port", default=get_port(), type=int, help=f"BlueOS port (default: {get_port()})"
    )
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        host = kwargs.pop("host")
        port = kwargs.pop("port")
        blue = BlueSound(host, port)
        try:
            return func(blue, *args, **kwargs)
        except BlueOSError as err:
            raise click.ClickException(str(err)) from err

    return wrapper


def with_tidal_service(func):
    """Decorator to inject TidalService into command"""

    @click.option("--host", default=get_host(), help=f"BlueOS host (default: {get_host()})")
    @click.option(
        "--port", default=get_port(), type=int, help=f"BlueOS port (default: {get_port()})"
    )
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        host = kwargs.pop("host")
        port = kwargs.pop("port")
        tidal = TidalService(host=host, port=port)
        try:
            return func(tidal, *args, **kwargs)
        except BlueOSError as err:
            raise click.ClickException(str(err)) from err

    return wrapper


@click.command(cls=AliasedGroup)
def cli():
    """Control BlueOS with custom commands"""
    pass


@cli.command()
@click.argument("number", default=1, type=int)
@with_blue_service
def random_cmd(blue: BlueSound, number):
    """Enqueue random albums"""
    blue.enqueue_random_albums(number)


@cli.command()
@with_blue_service
def add_list(blue: BlueSound):
    """Add albums from list"""
    blue.add_list_to_queue()


@cli.command()
@click.option("--all", "-a", is_flag=True, help="Clean all queue")
@click.option("--pick", "-p", is_flag=True, help="Interactive album picker for removal")
@click.option("--song", "-s", is_flag=True, help="Clean until current song (old behaviour)")
@with_blue_service
def cleanup(blue: BlueSound, all, pick, song):
    """Delete songs from queue until current album"""
    if all:
        blue.cleanup_all()
    elif pick:
        blue.cleanup_pick()
    else:
        blue.cleanup(until_song=song)


@cli.command()
@click.option("--album", "-a", is_flag=True, help="Search albums only")
@with_blue_service
def search_albums(blue: BlueSound, album):
    """Search for music"""
    if album:
        blue.search_albums()
    else:
        blue.search()


@cli.group(cls=AliasedGroup)
def preview():
    """Helper for previewing while browsing"""
    pass


@preview.command()
@click.argument("album")
@with_tidal_service
def tracks(tidal: TidalService, album):
    """Show album tracks"""
    tracks = tidal.get_album_tracks(album)
    tidal.print_tracks(tracks)


@preview.command()
@click.argument("artist")
@with_tidal_service
def album(tidal: TidalService, artist):
    """Show artist albums"""
    artist_id = tidal.get_artistid(artist)
    albums = tidal.get_albums(artist_id)
    artist_info = tidal.get_artis_info(artist_id)
    rprint(artist_info)
    tidal.print_albums(albums)


@cli.group(cls=AliasedGroup)
def online():
    """Helpers for online subscription"""
    pass


@online.command()
@click.argument("keyword", required=False)
@click.option("--album", "-a", is_flag=True, help="Search albums only")
@click.option("--song", "-s", is_flag=True, help="Search songs only")
@click.option("--favorites", "-f", is_flag=True, help="Search favorite artists")
@with_tidal_service
def search(tidal: TidalService, keyword, album, song, favorites):
    """Search online"""
    if album:
        tidal.cli_search_albums(keyword)
    elif song:
        tidal.cli_search_songs(keyword)
    elif favorites:
        tidal.cli_search_artist(
            "",
            True,
        )
    else:
        tidal.cli_search_artist(keyword)


@online.command()
@click.argument("artist", required=False)
@click.option("--queue", "queue_", "-q", is_flag=True, help="Pick similar artists to queue")
@click.option("--latest", "-l", is_flag=True, help="With --queue: latest album instead of random")
@click.option("--tracks", "-t", is_flag=True, help="With --queue: top tracks instead of albums")
@click.option("--include-variants", "-V", is_flag=True, help="Include deluxe/remix versions")
@click.option("--radio", "-r", is_flag=True, help="Play the picked artist's related radio")
@with_tidal_service
def related(tidal: TidalService, artist, queue_, latest, tracks, include_variants, radio):
    """List Tidal artists similar to ARTIST (default: currently playing)"""
    if queue_ and radio:
        raise click.UsageError("--queue and --radio are mutually exclusive")
    if (latest or tracks or include_variants) and not queue_:
        raise click.UsageError("--latest, --tracks and --include-variants require --queue")
    tidal.cli_related_artists(
        artist,
        queue=queue_,
        latest=latest,
        tracks=tracks,
        radio=radio,
        include_variants=include_variants,
    )


@online.command()
@click.argument("days", default=30, type=click.IntRange(min=1))
@click.option("--classical", "classical_only", is_flag=True, help="Search only classical favorites")
@with_tidal_service
def releases(tidal: TidalService, days, classical_only):
    """Search recent albums from favorite artists, excluding classical artists by default."""
    tidal.cli_search_recent_favorite_albums(days, classical_only)


@online.command("add-release-album", hidden=True)
@click.argument("album_id")
@click.argument("added_album_log", type=click.Path(path_type=Path))
@with_tidal_service
def add_release_album(tidal: TidalService, album_id, added_album_log):
    """Add an album selected by the recent-release picker."""
    tidal.add_album_to_queue(album_id)
    with added_album_log.open("a") as album_log:
        album_log.write(f"{album_id}\n")


@online.command()
@click.argument("artist", required=False)
@with_tidal_service
def favorite(tidal: TidalService, artist):
    """Search for artists and add selected one to favorites"""
    tidal.cli_favorite_artist(artist)


@online.command()
@click.argument("number", default=5, type=int)
@click.option("--latest", "-l", "-L", is_flag=True, help="Use latest album instead of random")
@click.option("--include-variants", "-V", is_flag=True, help="Include deluxe/remix versions")
@click.option("--verbose", "-v", is_flag=True, help="Show skipped albums")
@with_tidal_service
def random(tidal: TidalService, number, latest, include_variants, verbose):
    """Add albums from random favorite artists (random album by default)"""
    random_album = not latest
    tidal.add_latest_albums_from_favorites(number, True, random_album, include_variants, verbose)


@online.command()
@click.argument("number", default=5, type=int)
@click.option("--random", "-R", is_flag=True, help="Randomize album selection")
@click.option("--include-variants", "-V", is_flag=True, help="Include deluxe/remix versions")
@click.option("--verbose", "-v", is_flag=True, help="Show skipped albums")
@with_tidal_service
def latest(tidal: TidalService, number, random, include_variants, verbose):
    """Add latest albums from last favorite artists"""
    tidal.add_latest_albums_from_favorites(number, False, random, include_variants, verbose)


@online.group(cls=AliasedGroup)
def export():
    """Export data"""
    pass


@export.command()
@with_tidal_service
def favorites(tidal: TidalService):
    """Export favorite artists"""
    tidal.export_favorite_artists()


@cli.command()
@click.argument("value", type=int, required=False)
@with_blue_service
def volume(blue: BlueSound, value):
    """Show/Set volume"""
    blue.volume(value)


@cli.command()
@click.argument("prompt", required=False)
@click.option("--test", "-t", is_flag=True, help="Test mode: show results without adding to queue")
@click.option("--model", "-m", help="Override AI model from config")
@click.option("--verbose", "-v", is_flag=True, help="Show prompts sent to the AI model")
@with_blue_service
def ai(blue: BlueSound, prompt, test, model, verbose):
    """Get AI recommendations based on current song or custom prompt and add to queue"""
    ai_service = AIRecommendationService(
        host=blue.host, port=blue.port, model=model, verbose=verbose
    )

    if prompt:
        # Use custom prompt for recommendations
        if test:
            ai_service.get_prompt_recommendations_test_mode(prompt)
        else:
            ai_service.get_prompt_recommendations_and_enqueue(prompt)
    else:
        # Use current playing song for recommendations
        current_song = blue.current_song_id()
        artist = current_song.artist
        album = current_song.album

        if test:
            ai_service.get_recommendations_test_mode(artist, album)
        else:
            ai_service.get_recommendations_and_enqueue(artist, album)


@cli.command()
@click.option("--album", "-a", is_flag=True, help="Skip to next album")
@with_blue_service
def next(blue: BlueSound, album):
    """Skip to next track or next album"""
    if album:
        blue.next_album()
    else:
        blue.next_song()


@cli.command(name="list")
@click.option("--albums", "-a", is_flag=True, help="Show albums only")
@with_blue_service
def list_cmd(blue: BlueSound, albums):
    """Show playlist"""
    blue.list(albums_only=albums)


SIMPLE_COMMANDS = {
    "queue": {
        "func_name": "show_queue",
        "help": "Show the current queue",
    },
    "pause": {
        "func_name": "pause",
        "help": "Pause/Resume playback",
    },
    "back": {
        "func_name": "back",
        "help": "Go to previous track",
    },
}


def register_simple_commands(cli: click.Group) -> None:
    """Register all simple commands to the CLI group."""

    def create_command(func_name):
        @with_blue_service
        def command(blue: BlueSound):
            getattr(blue, func_name)()

        return command

    for cmd_name, cmd_info in SIMPLE_COMMANDS.items():
        # Create command with its help text
        cli.command(name=cmd_name, help=cmd_info["help"])(create_command(cmd_info["func_name"]))


# Register commands
register_simple_commands(cli)
