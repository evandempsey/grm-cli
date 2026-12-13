"""grm: Generational Run Machine from a terminal or a script.

Results go to stdout and progress to stderr; --json makes stdout one JSON document. Exit codes: 0 done, 1 failed,
2 wrong use, 3 gave up waiting, 4 the token lacks the scope, 5 changed since you read it.
"""

from __future__ import annotations

import argparse
import json
import sys

from grm_cli import (
    __version__,
    brand_slides,
    carousels,
    commands,
    cuts,
    delivery,
    edit,
    kit,
    looks,
    music,
    plans,
    resolve,
    snapshots,
)
from grm_cli.errors import USAGE, GrmError, usage
from grm_cli.output import Out

WAIT_FOR = ["uploaded", "processing", "review", "in-exports", "exported"]


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="grm",
        description="Generational Run Machine from a terminal or a script.",
        epilog="Exit codes: 0 done, 1 failed, 2 wrong use, 3 gave up waiting, 4 token lacks the scope, "
        "5 changed since you read it.",
    )
    p.add_argument("--version", action="version", version=f"grm {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--profile", help="which sign-in to use (default: the first you made, or GRM_PROFILE)")
    common.add_argument("--json", action="store_true", help="stdout is one JSON document")
    common.add_argument("-q", "--quiet", action="store_true", help="no progress on stderr")
    sub = p.add_subparsers(dest="command", metavar="<command>")

    def cmd(parent, name: str, fn, help: str) -> argparse.ArgumentParser:
        c = parent.add_parser(name, parents=[common], help=help, description=help)
        c.set_defaults(fn=fn)
        return c

    c = cmd(sub, "login", commands.login, "sign in with a token made on Settings, API tokens")
    c.add_argument("--url", help="the GRM server (default: GRM's own, or GRM_URL)")
    cmd(sub, "logout", commands.logout, "forget the token kept for this profile")
    cmd(sub, "whoami", commands.whoami, "who you are signed in as, where, and what the token may do")

    cmd(sub, "brands", commands.brands, "the brands in your workspace")

    c = cmd(sub, "videos", commands.videos, "a brand's videos, newest first")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("--status", help="only these: uploaded, processing, review, in-exports, exported, failed")
    c.add_argument("--ref", help="only the one added with this --ref")

    video = sub.add_parser("video", help="add, show or wait for a video")
    video = video.add_subparsers(dest="action", metavar="<action>")
    c = cmd(video, "add", commands.video_add, "upload a file (or have GRM fetch a link) and process it")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("source", help="a video or audio file, or a link to one")
    c.add_argument("--title", help="what it is called (default: the file's name)")
    c.add_argument("--ref", help="where it came from, in your words (drive:1AbC…): adding it again is refused")
    c.add_argument("--again", action="store_true", help="add it even if a video with this --ref is there")
    one = c.add_mutually_exclusive_group()
    one.add_argument("--clips", action="store_true", help="cut it into clips (the default for anything long)")
    one.add_argument("--one", action="store_true", help="make the whole video one clip")
    c.add_argument("--wait", choices=WAIT_FOR, metavar="STATUS", help="wait until it gets there (e.g. review)")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c.add_argument("--dry-run", action="store_true", help="say what it would do, and do nothing")
    c = cmd(video, "show", commands.video_show, "a video's details and status")
    c.add_argument("video", help="its id, or its first 8 characters")
    c = cmd(video, "wait", commands.video_wait, "wait until a video gets to a status")
    c.add_argument("video", help="its id, or its first 8 characters")
    c.add_argument("--until", choices=WAIT_FOR, metavar="STATUS", default="review", help="default: review")
    c.add_argument("--timeout", help="give up after this long (90s, 30m, 2h)")

    c = cmd(sub, "transcript", commands.transcript, "a video's transcript")
    c.add_argument("video", help="its id, or its first 8 characters")
    how = c.add_mutually_exclusive_group()
    how.add_argument("--words", action="store_true", help="every word with its start, end and speaker")
    how.add_argument("--srt", action="store_true", help="as subtitles")

    how.add_argument("--lines", action="store_true", help="number each passage for grm assemble")

    c = cmd(sub, "assemble", cuts.assemble, "make a separate cut from transcript lines, in recording order")
    c.add_argument("video", help="source video id or prefix")
    c.add_argument("--lines", help="lines from grm transcript --lines, e.g. 1,3-5,8 (default: all)")
    c.add_argument("--protect", help="always keep these lines, e.g. 1,5")
    c.add_argument("--target", help="aim for this duration, e.g. 60s or 2m")
    c.add_argument("--allow-pace", action="store_true", help="allow up to 5%% slower or faster to fit the target")
    c.add_argument("--title", default="", help="title for the new cut")
    c.add_argument("--dry-run", action="store_true", help="show the chosen lines and duration without creating a clip")

    job = sub.add_parser("job", help="a job, or wait for one").add_subparsers(dest="action", metavar="<action|id>")
    c = cmd(job, "show", commands.job_show, "a job's status, progress and children")
    c.add_argument("job")
    c = cmd(job, "wait", commands.job_wait, "wait for a job to end")
    c.add_argument("job")
    c.add_argument("--timeout", help="give up after this long (90s, 30m, 2h)")
    c = cmd(sub, "jobs", commands.jobs_of, "every job for a video and its clips, newest first")
    c.add_argument("video", help="its id, or its first 8 characters")
    c.add_argument("--limit", type=int, default=50)

    c = cmd(sub, "assets", commands.assets, "list every clip, carousel and written asset in a video")
    c.add_argument("video", help="its id or prefix")
    c.add_argument("--status", choices=resolve.ASSET_STATES, help="filter by status")

    c = cmd(sub, "clips", commands.clips, "a video's clips: id, status, length, title, hook")
    c.add_argument("video", help="its id, or its first 8 characters")
    c.add_argument("--status", choices=resolve.ASSET_STATES, help="filter by status")

    def which_clip(c: argparse.ArgumentParser, then: tuple[str, str, str] | None = None) -> None:
        """The clip by its id (first word), or by --match. With `then` (dest, metavar, kind), more words follow it:
        argparse can't split an optional word from those that follow once an option comes between them, so grm
        does (see _split_clip)."""
        c.add_argument("--match", help="or words of its title (then no id comes first)")
        c.add_argument("--video", help="look in this video only")
        if then is None:
            c.add_argument("clip", nargs="?", help="its id, or its first 8 characters")
            return
        dest, metavar, _ = then
        c.add_argument(
            "words",
            nargs="+",
            metavar=f"clip {metavar}",
            help=f"the clip's id (or its first 8 characters), then {metavar}; with --match, only {metavar}",
        )
        c.set_defaults(then=then)

    clip = sub.add_parser("clip", help="one clip: show, change, rewrite, history").add_subparsers(
        dest="action", metavar="<action>"
    )
    c = cmd(clip, "show", commands.clip_show, "a clip's details and its own settings")
    which_clip(c)
    c = cmd(clip, "trim", cuts.trim, "move In or Out by signed frames, or list the cuts and their times")
    which_clip(c)
    c.add_argument("--piece", type=int, help="cut number, starting at 1 (default: outer edges of the clip)")
    c.add_argument("--in", dest="start", type=int, metavar="FRAMES", help="move start later (+) or earlier (-)")
    c.add_argument("--out", dest="end", type=int, metavar="FRAMES", help="move end later (+) or earlier (-)")
    c.add_argument("--dry-run", action="store_true", help="show the proposed source times without saving")
    c = cmd(clip, "set", edit.set_, 'change a clip\'s settings: hook="…" thumb.t=12.4 captions.preset=bold')
    which_clip(c, ("settings", "path=value…", "list"))
    c = cmd(clip, "unset", edit.unset, "put a clip's settings back to its kit's: filter captions.style")
    which_clip(c, ("paths", "path…", "list"))
    c = cmd(
        clip, "rewrite", edit.rewrite, "rewrite one of a clip's texts with an instruction (a model writes it: paid)"
    )
    which_clip(c, ("instruction", "instruction", "text"))
    c.add_argument("--field", choices=edit.FIELDS, default="tiktok", help="which text (default: tiktok)")
    c.add_argument("--variant", type=int, default=0, help="which of its variants to start from (default: the first)")
    c.add_argument("--dry-run", action="store_true", help="say what it would do, and do nothing")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(clip, "history", edit.history, "every version of a clip")
    which_clip(c)
    c = cmd(clip, "restore", edit.restore, "put a clip back to one of its versions (itself a version: undoable)")
    which_clip(c, ("version", "version", "int"))

    # ---------- Carousels (0.3) ----------
    c = cmd(sub, "carousels", carousels.list_, "a video's carousels: id, status, style, slides, title")
    c.add_argument("video", help="its id, or its first 8 characters")
    c.add_argument("--status", help="only these: draft, in-exports, dismissed")

    deck = sub.add_parser(
        "carousel", help="one carousel: show, look, change, rewrite a slide, pictures, covers, history"
    )
    deck = deck.add_subparsers(dest="action", metavar="<action>")

    def which_deck(c: argparse.ArgumentParser, then: tuple[str, str, str] | None = None) -> None:
        which_clip(c, then)
        c.set_defaults(kind="carousel", path_of=carousels.path_of)

    c = cmd(deck, "show", carousels.show, "its style and each slide's words, picture, and any that don't fit")
    which_deck(c)
    c = cmd(deck, "look", carousels.look, "its slides drawn as its export draws them, or in another style (not saved)")
    which_deck(c)
    c.add_argument("--shape", default="4:5", choices=list(carousels.SHAPES), help="4:5 (Instagram) or 9:16 (TikTok)")
    c.add_argument("--sheet", action="store_true", help="every slide on one picture, numbered")
    c.add_argument("--style", help="beside the same carousel in this style (or styles: cinema,feature), not saved")
    c.add_argument("--try", dest="try_", metavar="PATH=A,B", help="variants side by side: style=cinema,archive")
    c.add_argument("--width", type=int, help="pixels across each slide (default 1080)")
    c.add_argument("--out", help=f"the folder for the files (default ./{looks.OUT})")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(deck, "set", edit.set_, 'change it: style=cinema "slides.2.main=…" (slides counted from 1)')
    which_deck(c, ("settings", "path=value…", "list"))
    c = cmd(deck, "unset", edit.unset, "put settings back to the brand's: style type_rule")
    which_deck(c, ("paths", "path…", "list"))
    c = cmd(deck, "rewrite", carousels.rewrite, "new words for one slide from an instruction (a model writes it: paid)")
    which_deck(c, ("instruction", "instruction", "text"))
    c.add_argument("--slide", type=int, required=True, help="which slide, counted from 1")
    c.add_argument("--dry-run", action="store_true", help="say what it would do, and do nothing")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(deck, "picture", carousels.picture_, "pictures made for one slide, the first shown (paid)")
    which_deck(c)
    c.add_argument("--slide", type=int, required=True, help="which slide, counted from 1")
    c.add_argument("--describe", help="what the picture shows (default: what the slide's picture shows now)")
    c.add_argument("--count", type=int, default=3, help="how many to make, 1 to 4 (default 3)")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(deck, "frame", carousels.frame, "a frame of the speaker on one slide")
    which_deck(c)
    c.add_argument("--slide", type=int, required=True, help="which slide, counted from 1")
    c.add_argument("--at", type=float, help="seconds into the video (default: when the slide's words are said)")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(deck, "covers", carousels.covers, "other covers to choose from (a model writes them: paid)")
    which_deck(c)
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(deck, "another", carousels.another, "write it again on another of the video's ideas (paid)")
    which_deck(c)
    c.add_argument("--idea", help="the idea, or words of it (without it, the video's spare ideas are listed)")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(deck, "history", edit.history, "every version of a carousel")
    which_deck(c)
    c = cmd(deck, "restore", edit.restore, "put a carousel back to one of its versions (itself a version: undoable)")
    which_deck(c, ("version", "version", "int"))

    for name, said in (
        ("dismiss", "set aside clips, carousels or posts without deleting them"),
        ("restore", "return dismissed items or exports to Studio"),
    ):
        c = cmd(sub, name, delivery.status, said)
        c.add_argument("assets", nargs="+", metavar="asset", help="ids or prefixes")
        c.add_argument("--video", help="look in this video only")
    c = cmd(sub, "share", delivery.share, "get a share link, exporting the asset first if needed")
    c.add_argument("asset", help="asset id or prefix")
    c.add_argument("--video", help="look in this video only")
    toggle = c.add_mutually_exclusive_group()
    toggle.add_argument(
        "--disable", dest="enabled", action="store_false", default=None, help="disable an existing link"
    )
    toggle.add_argument("--enable", dest="enabled", action="store_true", default=None, help="enable an existing link")

    # ---------- The brand's photos and styles (0.3) ----------
    pics = sub.add_parser("photos", help="a brand's photos, which carousels show first: list, add, remove")
    pics = pics.add_subparsers(dest="action", metavar="<action>")
    c = cmd(pics, "list", brand_slides.photos, "the brand's photos, and how many carousels and clips show each")
    c.add_argument("brand", help="name, handle or code")
    c = cmd(pics, "add", brand_slides.photos_add, "add pictures (JPG, PNG or WebP) to the brand's photos")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("files", nargs="+", metavar="file")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(pics, "remove", brand_slides.photos_remove, "take photos out (what already shows one keeps it)")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("ids", nargs="+", metavar="id", help="as grm photos lists them")
    c = cmd(sub, "styles", brand_slides.styles, "every slide style and which the brand has on; switch them")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("--on", help="switch these on: cinema,feature")
    c.add_argument("--off", help="switch these off: campaign")
    c.add_argument("--only", help="these and no others: cinema,archive")

    # ---------- Music (0.3) ----------
    tunes = sub.add_parser("music", help="a clip's music: show, suggest, make, use, off")
    tunes = tunes.add_subparsers(dest="action", metavar="<action>")
    c = cmd(tunes, "show", music.show, "what plays under the clip, and what is suggested and made for it")
    which_clip(c)
    c = cmd(tunes, "suggest", music.suggest, "ask a model again for music that suits the clip (paid)")
    which_clip(c)
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(tunes, "make", music.make, "make two tracks to the clip's length from a description (paid)")
    which_clip(c, ("description", "description", "text"))
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(tunes, "use", music.use, "put a suggested track (or, with --made, a made one) under the clip")
    which_clip(c, ("number", "number", "int"))
    c.add_argument("--made", action="store_true", help="from the tracks made for it")
    c = cmd(tunes, "off", music.off, "no music under the clip")
    which_clip(c)

    c = cmd(sub, "bulk", edit.bulk, "the same change on every clip of a video, saved together or not at all")
    c.add_argument("video", help="its id, or its first 8 characters")
    c.add_argument("how", choices=["set", "unset"])
    c.add_argument("settings", nargs="+", metavar="path=value|path")

    kits = sub.add_parser("kit", help="a brand's kit: get, set, unset, diff, apply, history, restore")
    kits = kits.add_subparsers(dest="action", metavar="<action>")
    c = cmd(kits, "get", kit.get, "the brand's settings as they take effect, as YAML (what kit apply reads)")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("--path", help="only this setting, or set of settings (captions, writing.cta)")
    c = cmd(kits, "set", kit.set_, 'change kit settings: filter.id=instant voice.room=small writing.cta="…"')
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("settings", nargs="+", metavar="path=value")
    c = cmd(kits, "unset", kit.unset, "put kit settings back to the defaults")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("paths", nargs="+", metavar="path")
    c = cmd(kits, "diff", kit.diff, "the live kit against a kit file")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("file", help="a kit file: kit:, writing:, pack:, unset:")
    c = cmd(kits, "apply", kit.apply, "make the live kit match a kit file")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("file", help="a kit file: kit:, writing:, pack:, unset:")
    c.add_argument("--dry-run", action="store_true", help="say what it would change, and change nothing")
    c = cmd(kits, "history", kit.history, "every version of the brand's settings")
    c.add_argument("brand", help="name, handle or code")
    c = cmd(kits, "restore", kit.restore, "put the brand's settings back to a version (itself a version: undoable)")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("version", type=int)

    c = cmd(sub, "apply", plans.apply, "a plan file: the kit and many clips changed in one go")
    c.add_argument("plan", help="a plan file (see grm-cli's README)")
    c.add_argument("--dry-run", action="store_true", help="print every change and paid call, and do nothing")
    c.add_argument("--wait", action="store_true", help="wait for music being made, and put it on its clip")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")

    snap = sub.add_parser("snapshot", help="take, diff, restore or delete a snapshot")
    snap = snap.add_subparsers(dest="action", metavar="<brand|action>")
    c = cmd(snap, "take", snapshots.take, "keep a brand's kit and its clips' settings under a name")
    c.add_argument("brand", help="name, handle or code")
    c.add_argument("name", help='what it is before, e.g. "before kyree look"')
    c.add_argument("--video", help="only this video's clips (default: every video's)")
    c = cmd(snap, "diff", snapshots.diff, "what is different now from a snapshot")
    c.add_argument("snapshot", help="its id, or its first 8 characters")
    c = cmd(snap, "restore", snapshots.restore, "put a snapshot back (undoable: each change is a version)")
    c.add_argument("snapshot", help="its id, or its first 8 characters")
    c.add_argument("--only", choices=["brand", "clips"], help="only the kit, or only the clips")
    c = cmd(snap, "delete", snapshots.delete, "delete a snapshot (needs --yes: it can't be undone)")
    c.add_argument("snapshot", help="its id, or its first 8 characters")
    c.add_argument("--yes", action="store_true")
    c = cmd(sub, "snapshots", snapshots.list_, "a brand's snapshots")
    c.add_argument("brand", help="name, handle or code")

    c = cmd(sub, "look", looks.look, "see a clip: stills, an overview sheet, or variants side by side (not saved)")
    which_clip(c)
    c.add_argument("--at", nargs="+", type=float, metavar="SECONDS", help="moments, in seconds into the clip")
    c.add_argument(
        "--sheet",
        nargs="?",
        type=int,
        const=6,
        metavar="N",
        help="one picture: N moments picked for an overview (default 6), or the --at moments",
    )
    c.add_argument(
        "--try", dest="try_", metavar="PATH=A,B", help="variants side by side: captions.preset=bold,subtitle"
    )
    c.add_argument("--aspect", default="9:16", choices=["9:16", "1:1", "4:5", "16:9"])
    c.add_argument("--width", type=int, help="pixels across each picture (default 1080)")
    c.add_argument("--out", help=f"the folder for the files (default ./{looks.OUT})")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(sub, "thumbs", looks.thumbs, "every clip's thumbnail of a video in one picture")
    c.add_argument("video", help="its id, or its first 8 characters")
    c.add_argument("--width", type=int, help="pixels across the picture (default 1600)")
    c.add_argument("--columns", type=int, help="thumbnails across (default 3)")
    c.add_argument("--out", help=f"the folder for the file (default ./{looks.OUT})")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(sub, "listen", looks.listen, "a clip's sound as the export mixes it (MP3), and its levels")
    which_clip(c)
    c.add_argument("--no-music", action="store_true", help="the voices alone")
    c.add_argument("--out", help=f"the folder for the file (default ./{looks.OUT})")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")

    c = cmd(sub, "export", delivery.export, "export selected assets, or bundle a project's exports with --pack")
    c.add_argument("assets", nargs="*", metavar="asset", help="one or more asset ids or prefixes")
    c.add_argument("--video", help="look for the selected assets in this video only")
    c.add_argument("--pack", metavar="VIDEO", help="bundle this video's existing export set instead")
    c.add_argument("--out", help="download every file into this folder and print their paths")
    c.add_argument("--ready", action="store_true", help="with --pack: use only ready files")
    c.add_argument("--editor", action="store_true", help="with --ready: each clip's files for an editor too")
    c.add_argument("--no-wait", action="store_true", help="start work and print the job ids")
    c.add_argument("--timeout", help="give up waiting after this long (90s, 30m, 2h)")
    c = cmd(sub, "exports", commands.exports, "each asset of a video and whether its files are ready")
    c.add_argument("video", help="its id, or its first 8 characters")

    c = cmd(sub, "api", commands.api, "any route, with the token filled in (like gh api)")
    c.add_argument("method", help="GET, POST, PATCH, PUT or DELETE")
    c.add_argument("path", help="/api/…")
    c.add_argument("--json-body", help="the request's body, as JSON")
    c.add_argument("-f", "--field", action="append", help="key=value in the body (value as JSON where it is)")
    return p


def main(argv: list[str] | None = None) -> int:
    p = parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    # The options every command takes may come before the command too: grm --profile dev videos kyree.
    first: list[str] = []
    while argv and argv[0] in ("--profile", "--json", "-q", "--quiet"):
        option = argv.pop(0)
        first.append(option)
        if option == "--profile" and argv:
            first.append(argv.pop(0))
    argv += first
    # `grm job <id>` is `grm job show <id>`; `grm snapshot <brand> <name>` is `grm snapshot take …`.
    if len(argv) >= 2 and argv[0] == "job" and argv[1] not in ("show", "wait", "-h", "--help"):
        argv = ["job", "show", *argv[1:]]
    if (
        len(argv) >= 2
        and argv[0] == "snapshot"
        and argv[1] not in ("take", "diff", "restore", "delete", "-h", "--help")
    ):
        argv = ["snapshot", "take", *argv[1:]]
    # `grm photos <brand>` is `grm photos list <brand>`.
    if len(argv) >= 2 and argv[0] == "photos" and argv[1] not in ("list", "add", "remove", "-h", "--help"):
        argv = ["photos", "list", *argv[1:]]
    # A clip command's words may come either side of its options (`clip set 3ef2 --video bf4a hook=…`); argparse
    # takes the first run of them only, and leaves the rest over.
    args, rest = p.parse_known_args(argv)
    if rest:
        if getattr(args, "then", None) and not any(r.startswith("-") for r in rest):
            args.words += rest
        else:
            p.error(f"unrecognized arguments: {' '.join(rest)}")
    if not getattr(args, "fn", None):
        p.print_help(sys.stderr)
        return USAGE
    out = Out(as_json=args.json, quiet=args.quiet)
    try:
        _split_clip(args)
        return args.fn(args, out)
    except GrmError as e:
        if args.json:
            print(json.dumps(e.as_json(), indent=2, ensure_ascii=False))
        print(f"grm: {e.title}", file=sys.stderr)
        if e.fix:
            print(f"     {e.fix}", file=sys.stderr)
        return e.exit
    except KeyboardInterrupt:
        print("grm: stopped", file=sys.stderr)
        return 130


def _split_clip(args: argparse.Namespace) -> None:
    """The words after a clip command: the clip's id first, unless --match names it; then what the command takes."""
    then = getattr(args, "then", None)
    if not then:
        return
    dest, metavar, kind = then
    words = list(args.words)
    args.clip = None if args.match else words.pop(0)
    if not words:
        what = getattr(args, "kind", "clip")
        raise usage(f"Say the {metavar.rstrip('…')} after the {what}", f"grm {args.command} {args.action} --help")
    if kind == "text":
        setattr(args, dest, " ".join(words))
    elif kind == "int":
        if len(words) != 1 or not words[0].isdigit():
            words_said = " ".join(words)
            if metavar == "version":
                raise usage(f"“{words_said}” isn't a version number", f"grm {args.command} history <id> lists them.")
            raise usage(f"“{words_said}” isn't a number", f"grm {args.command} --help says what to give.")
        setattr(args, dest, int(words[0]))
    else:
        setattr(args, dest, words)


if __name__ == "__main__":
    raise SystemExit(main())
