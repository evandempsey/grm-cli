"""A clip's music: what plays under it, what GRM suggests and has made for it, asking again or making new tracks (both
paid for: a model and a music service), putting one of them under the clip, or no music at all."""

from __future__ import annotations

import argparse
from typing import Any

from grm_cli import jobs, resolve
from grm_cli.client import Client
from grm_cli.commands import connect
from grm_cli.errors import usage
from grm_cli.output import Out, short


def _clip(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    return resolve.clip(client, args.clip, video_ref=args.video, match=args.match)


def _line(t: dict[str, Any]) -> str:
    about = ", ".join(str(x) for x in (t.get("genre"), t.get("source_name") or t.get("source")) if x)
    return f"{t.get('title') or t.get('id')}" + (f" ({about})" if about else "")


def _view(client: Client, c: dict[str, Any]) -> tuple[dict[str, Any], str]:
    m = client.get(f"/api/assets/{c['id']}/music")
    on = ((c.get("spec") or {}).get("music") or {}).get("on", True)
    track = m.get("track")
    lines = [f"{short(c['id'])} {c.get('title') or ''}".rstrip()]
    lines.append(f"Under it: {_line(track)}" if track and on else "Under it: no music")
    for name, rows in (("Suggested", m.get("suggestions") or []), ("Made for it", m.get("made") or [])):
        if rows:
            lines.append(f"{name}:")
            lines += [f"  {n}. {_line(t)}" for n, t in enumerate(rows, 1)]
    return m, "\n".join(lines)


def show(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    m, text = _view(client, _clip(client, args))
    out.result(m, text)
    return 0


def suggest(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    c = _clip(client, args)
    out.say("Asking a model for music that suits the clip (paid for).")
    answer = client.post(f"/api/assets/{c['id']}/music/suggest")
    if isinstance(answer, dict) and answer.get("job"):
        jobs.follow(client, answer["job"]["id"], out, jobs.parse_timeout(args.timeout))
    m, text = _view(client, client.get(f"/api/assets/{c['id']}"))
    out.result(m, text)
    return 0


def make(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    c = _clip(client, args)
    out.say("Making two tracks to the clip's length (paid for).")
    answer = client.post(f"/api/assets/{c['id']}/music/make", {"description": args.description})
    if isinstance(answer, dict) and answer.get("job"):
        jobs.follow(client, answer["job"]["id"], out, jobs.parse_timeout(args.timeout))
    m, text = _view(client, client.get(f"/api/assets/{c['id']}"))
    out.result(m, text)
    return 0


def use(args: argparse.Namespace, out: Out) -> int:
    """Put a suggested track (or, with --made, one made for it) under the clip."""
    client = connect(args)
    c = _clip(client, args)
    m = client.get(f"/api/assets/{c['id']}/music")
    rows = m.get("made" if args.made else "suggestions") or []
    if not 1 <= args.number <= len(rows):
        raise usage(
            f"There {'is no' if not rows else f'are {len(rows)}'} {'made track' if args.made else 'suggestion'}"
            f"{'s' if rows else ''} to choose from",
            "grm music show <clip> lists them, numbered.",
        )
    t = rows[args.number - 1]
    client.request(
        "PATCH",
        f"/api/assets/{c['id']}",
        json={
            "set": {"spec.music.on": True, "spec.music.track": {"source": t["source"], "id": t["id"]}},
            "if_version": c.get("version"),
        },
    )
    out.result({"clip": c["id"], "track": t}, f"{short(c['id'])}: {_line(t)} plays under it.")
    return 0


def off(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    c = _clip(client, args)
    client.request(
        "PATCH", f"/api/assets/{c['id']}", json={"set": {"spec.music.on": False}, "if_version": c.get("version")}
    )
    out.result({"clip": c["id"], "music": False}, f"{short(c['id'])}: no music.")
    return 0
