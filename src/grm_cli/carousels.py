"""Carousels: a video's, one shown slide by slide, one drawn (or drawn in another style without saving it), changed by
path, a slide rewritten, pictured or given a frame of the speaker, other covers asked for, or the whole carousel
written again on another of the video's ideas.

Slides are counted from 1, as the review screen shows them: `slides.2.main` is the second slide's line, and
`--slide 2` the second slide. Rewriting, pictures, covers and another idea are paid for (a model or a picture
service does them); looking is not.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from grm_cli import edit, jobs, looks, resolve
from grm_cli.client import Client
from grm_cli.commands import connect
from grm_cli.errors import usage
from grm_cli.output import Out, short

# A slide's words by what they do, in the order they are read.
PARTS = ("lead", "said", "main", "answer", "support", "items", "figure", "unit", "ask")
SLIDE_PATH = re.compile(r"^(?:spec\.)?slides\.(\d+)(\..+)?$")
SHAPES = ("4:5", "9:16")


def path_of(path: str) -> str:
    """A carousel's path as GRM names it: `slides.2.main` (the second slide, counted as people count) is
    `spec.slides.1.main`; `style` is `spec.style`; `title` is its title."""
    m = SLIDE_PATH.match(path)
    if not m:
        return edit.api_path(path)
    n = int(m[1])
    if n < 1:
        raise usage("Slides are counted from 1", "slides.1.main is the first slide's line.")
    return f"spec.slides.{n - 1}{m[2] or ''}"


def _deck(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    return resolve.carousel(
        client, args.clip, video_ref=getattr(args, "video", None), match=getattr(args, "match", None)
    )


def slides_of(d: dict[str, Any]) -> list[dict[str, Any]]:
    return (d.get("spec") or {}).get("slides") or []


def words(s: dict[str, Any]) -> str:
    """A slide's words in a line, part by part."""
    shown = []
    for p in PARTS:
        v = s.get(p)
        if isinstance(v, list):
            v = " / ".join(str(x) for x in v if x)
        if v:
            shown.append(f"{p}: {v}")
    return " | ".join(shown) or "(no words)"


def picture(s: dict[str, Any]) -> str | None:
    """What a slide shows besides its words, if anything."""
    kind = s.get("photo")
    if not kind:
        return None
    what = {"image": "a picture", "frame": "a frame of the speaker", "scene": "a picture made for it"}.get(kind, kind)
    about = (s.get("picture") or "").strip()
    return f"{what}: {about}" if about else what


def _slide(d: dict[str, Any], n: int) -> dict[str, Any]:
    slides = slides_of(d)
    if not 1 <= n <= len(slides):
        raise usage(f"The carousel has {len(slides)} slides", "Count from 1: grm carousel show <carousel> lists them.")
    return slides[n - 1]


def _job(client: Client, answer: Any, out: Out, timeout: str | None) -> dict[str, Any]:
    job = answer.get("job") if isinstance(answer, dict) else None
    if not job:
        raise usage("GRM didn't answer with a job", "Is this GRM older than grm? grm whoami says its api.")
    return jobs.follow(client, job["id"], out, jobs.parse_timeout(timeout))


# ---------- Reading ----------


def list_(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    v = resolve.video(client, args.video)
    found = resolve.assets_of(client, v["id"], "carousel")
    if args.status:
        wanted = {x.strip() for x in args.status.split(",")}
        found = [a for a in found if resolve.asset_state(a["status"]) in wanted]
    rows = [
        {
            "id": short(a["id"]),
            "status": resolve.asset_state(a["status"]),
            "style": (a.get("spec") or {}).get("style"),
            "slides": len(slides_of(a)),
            "title": a.get("title"),
        }
        for a in found
    ]
    out.table(
        rows,
        [("id", "Id"), ("status", "Status"), ("style", "Style"), ("slides", "Slides"), ("title", "Title")],
        data=found,
    )
    return 0


def show(args: argparse.Namespace, out: Out) -> int:
    d = _deck(connect(args), args)
    spec = d.get("spec") or {}
    lines = [
        f"Carousel: {d['id']}",
        f"Title: {d.get('title')}",
        f"Status: {resolve.asset_state(d['status'])} (version {d.get('version')})",
        f"Style: {spec.get('style')}",
        "Slides:",
    ]
    for n, s in enumerate(slides_of(d), 1):
        lines.append(f"  {n}. {words(s)}")
        if picture(s):
            lines.append(f"     shows {picture(s)}")
        if s.get("over"):
            lines.append(f"     its words don't fit in {' and '.join(s['over'])}")
    covers = spec.get("covers") or []
    if len(covers) > 1:
        lines.append(f"Covers to choose from: {len(covers)} (grm carousel look shows the one in use)")
    out.result(d, "\n".join(lines))
    return 0


def look(args: argparse.Namespace, out: Out) -> int:
    """Draw its slides, as its export draws them: each a PNG, or all on one --sheet; with --style, beside the same
    carousel in another style (not saved)."""
    client = connect(args)
    d = _deck(client, args)
    body: dict[str, Any] = {"aspect": args.shape}
    if args.width:
        body["width"] = args.width
    variants = None
    if args.style:
        now = (d.get("spec") or {}).get("style") or "now"
        variants = [{"label": now, "set": {}}] + [
            {"label": s, "set": {"spec.style": s}} for s in args.style.split(",") if s.strip() and s.strip() != now
        ]
    elif args.try_:
        variants = looks._variants(args.try_)
    if variants:
        body["variants"] = variants
    body["sheet"] = bool(args.sheet or variants)
    out.say("GRM is drawing it (it pays no provider).")
    result = looks._follow(client, client.post(f"/api/assets/{d['id']}/stills", body), out, args.timeout)
    folder = Path(args.out or looks.OUT).expanduser()
    name = f"{looks.slug(d.get('title'))}_{args.shape.replace(':', 'x')}"
    slides = result.get("slides") or []
    paths = []
    if result.get("sheet_url") or result.get("sheet_key"):
        what = "_" + "_".join(looks.slug(v["label"], 20) for v in variants) if variants else ""
        paths.append(looks._fetch(client, result.get("sheet_url"), folder / f"{name}_sheet{what}.png"))
    else:
        for s in slides:
            label = f"_{looks.slug(s['label'], 20)}" if s.get("label") else ""
            paths.append(looks._fetch(client, s.get("url"), folder / f"{name}{label}_{s['n']:02d}.png"))
    over = sorted({s["n"] for s in slides if s.get("over")})
    if over:
        out.say(f"The words don't fit on slide{'s' if len(over) > 1 else ''} {', '.join(map(str, over))}.")
    out.result({"carousel": d["id"], "files": paths, "slides": slides}, "\n".join(paths))
    return 0


# ---------- Writing and pictures ----------


def rewrite(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    d = _deck(client, args)
    s = _slide(d, args.slide)
    if args.dry_run:
        out.result(
            {"dry_run": True, "carousel": d["id"], "slide": args.slide, "instruction": args.instruction},
            f"Would rewrite slide {args.slide} of {short(d['id'])}: “{args.instruction}”. A language model writes it "
            "(paid for). Nothing was sent.",
        )
        return 0
    out.say("Rewriting with a language model (paid for).")
    answer = client.post(f"/api/assets/{d['id']}/slides/{s['id']}/rewrite", {"instruction": args.instruction})
    _job(client, answer, out, args.timeout)
    after = client.get(f"/api/assets/{d['id']}")
    now = _slide(after, args.slide)
    out.result({"carousel": after, "slide": now}, f"{args.slide}. {words(now)}")
    return 0


def picture_(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    d = _deck(client, args)
    s = _slide(d, args.slide)
    body: dict[str, Any] = {"count": args.count}
    if args.describe:
        body["describe"] = args.describe
    out.say("Making pictures (paid for).")
    _job(client, client.post(f"/api/assets/{d['id']}/slides/{s['id']}/pictures", body), out, args.timeout)
    now = _slide(client.get(f"/api/assets/{d['id']}"), args.slide)
    out.result(now, f"Slide {args.slide} shows {picture(now) or 'no picture'}.")
    return 0


def frame(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    d = _deck(client, args)
    s = _slide(d, args.slide)
    body = {"t": args.at} if args.at is not None else {}
    out.say("Taking a frame from the video (it pays no provider).")
    _job(client, client.post(f"/api/assets/{d['id']}/slides/{s['id']}/frame", body), out, args.timeout)
    now = _slide(client.get(f"/api/assets/{d['id']}"), args.slide)
    t = (now.get("frame") or {}).get("t")
    out.result(now, f"Slide {args.slide} shows a frame of the speaker" + (f" at {t:g} s." if t is not None else "."))
    return 0


def covers(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    d = _deck(client, args)
    out.say("Writing other covers with a language model (paid for).")
    _job(client, client.post(f"/api/assets/{d['id']}/covers"), out, args.timeout)
    after = client.get(f"/api/assets/{d['id']}")
    found = (after.get("spec") or {}).get("covers") or []
    lines = [f"{n}. {words(c)}" for n, c in enumerate(found, 1)]
    out.result({"carousel": after["id"], "covers": found}, "\n".join(lines))
    return 0


def another(args: argparse.Namespace, out: Out) -> int:
    """Write the carousel again on another of its video's ideas (the one it was on goes back on the list)."""
    client = connect(args)
    d = _deck(client, args)
    video_id = d.get("video_id") or (resolve.video(client, args.video)["id"] if args.video else _video_of(client, d))
    ideas = [i for i in (client.get(f"/api/videos/{video_id}").get("ideas") or []) if i.get("title")]
    if not ideas:
        raise usage("The video has no spare ideas", "Its carousels were written on all it had.")
    titles = [i["title"] for i in ideas]
    if not args.idea:
        raise usage("Say which idea: --idea “…”", "The video's spare ideas: " + "; ".join(titles))
    key = args.idea.strip().lower()
    found = [t for t in titles if t.lower() == key] or [t for t in titles if key in t.lower()]
    if len(found) != 1:
        raise usage(
            f"“{args.idea}” is {'none' if not found else 'more than one'} of the video's ideas",
            "They are: " + "; ".join(titles),
        )
    out.say(f"Writing it again on “{found[0]}” (paid for).")
    _job(client, client.post(f"/api/assets/{d['id']}/idea", {"title": found[0]}), out, args.timeout)
    after = client.get(f"/api/assets/{d['id']}")
    out.result(
        after,
        f"{short(after['id'])} {after.get('title')} ({(after.get('spec') or {}).get('style')}, "
        f"{len(slides_of(after))} slides)",
    )
    return 0


def _video_of(client: Client, d: dict[str, Any]) -> str:
    """The video a carousel belongs to, from a GRM whose assets don't say."""
    for b in client.get("/api/brands"):
        for v in resolve.videos_of(client, b["id"]):
            if any(a["id"] == d["id"] for a in resolve.assets_of(client, v["id"], "carousel")):
                return v["id"]
    raise usage("Couldn't find the carousel's video", "Give its id with --video.")
