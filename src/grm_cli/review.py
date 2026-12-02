"""Deciding on assets and sharing them: approve, reject or send back to review any clip, carousel or post (the token
needs `approve`), and a review link for one (it needs `export`)."""

from __future__ import annotations

import argparse
from typing import Any

from grm_cli import resolve
from grm_cli.commands import connect
from grm_cli.errors import GrmError
from grm_cli.output import Out, short


def _decide(args: argparse.Namespace, out: Out, status: str, said: str) -> int:
    """Each asset in turn: one that can't be (an approval its export's checks refuse, say) is said and the rest go
    on; the exit is 1 when any was refused."""
    client = connect(args)
    done: list[dict[str, Any]] = []
    refused = 0
    for ref in args.assets:
        a = resolve.asset(client, ref, video_ref=args.video)
        try:
            after = client.post(f"/api/assets/{a['id']}/status", {"status": status})
        except GrmError as e:
            if e.code in ("scope_missing", "signed_out"):
                raise
            refused += 1
            out.say(f"{short(a['id'])} {a.get('title') or ''}: {e.title}. {e.fix or ''}".rstrip())
            done.append({"id": a["id"], "kind": a.get("kind"), "title": a.get("title"), "error": e.as_json()})
            continue
        after = after.get("asset", after) if isinstance(after, dict) else after
        done.append({"id": a["id"], "kind": a.get("kind"), "title": a.get("title"), "status": after.get("status")})
    lines = [f"{said} {short(x['id'])} {x['kind']} {x['title'] or ''}".rstrip() for x in done if "error" not in x]
    out.result(done, "\n".join(lines))
    return 1 if refused else 0


def approve(args: argparse.Namespace, out: Out) -> int:
    """Approve assets: their files are made for export straight away."""
    return _decide(args, out, "approved", "Approved")


def reject(args: argparse.Namespace, out: Out) -> int:
    return _decide(args, out, "rejected", "Rejected")


def unreview(args: argparse.Namespace, out: Out) -> int:
    """Send assets back to review (from approved or rejected)."""
    return _decide(args, out, "review", "Back to review:")


def share(args: argparse.Namespace, out: Out) -> int:
    """An asset's review link: made if it has none, else the one it has, so a link someone was sent keeps working."""
    client = connect(args)
    a = resolve.asset(client, args.asset, video_ref=args.video)
    link = (client.post(f"/api/assets/{a['id']}/share") or {}).get("link") or {}
    if link.get("enabled") is False:
        out.say("The link is switched off: turn it on in the review screen's Share menu.")
    out.result({"asset": a["id"], **link}, link.get("url") or "")
    return 0
