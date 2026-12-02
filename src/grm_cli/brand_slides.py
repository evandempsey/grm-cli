"""A brand's things for carousels: its photos (the pictures in its b-roll, which carousels show before frames of the
speaker and before pictures made for them) and the slide styles it has on (carousels are only made in those)."""

from __future__ import annotations

import argparse
import mimetypes
from pathlib import Path
from typing import Any

from grm_cli import jobs, resolve
from grm_cli.client import Client
from grm_cli.commands import connect
from grm_cli.errors import GrmError, usage
from grm_cli.output import Out, short

PICTURES = (".jpg", ".jpeg", ".png", ".webp")


def _library(client: Client, brand_id: str) -> dict[str, Any]:
    return client.get(f"/api/brands/{brand_id}/broll")


def _photos(library: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in library.get("files") or [] if f.get("kind") == "image" and not f.get("removed")]


# ---------- Photos ----------


def photos(args: argparse.Namespace, out: Out) -> int:
    client = connect(args)
    b = resolve.brand(client, args.brand)
    lib = _library(client, b["id"])
    found = _photos(lib)
    rows = [
        {
            "id": short(f["id"]),
            "name": f.get("name"),
            "about": f.get("about") or "",
            "carousels": f.get("carousels", 0),
            "clips": f.get("used", 0),
        }
        for f in found
    ]
    most = lib.get("photos")
    if most and not out.as_json:
        out.say(f"{len(found)} of {most} photos.")
    out.table(
        rows,
        [("id", "Id"), ("name", "Name"), ("carousels", "Carousels"), ("clips", "Clips"), ("about", "What it shows")],
        data=found,
    )
    return 0


def photos_add(args: argparse.Namespace, out: Out) -> int:
    """Add pictures to the brand's photos: each is checked and looked at by GRM (what it shows), then kept."""
    client = connect(args)
    b = resolve.brand(client, args.brand)
    files = [Path(f).expanduser() for f in args.files]
    for f in files:
        if not f.is_file():
            raise usage(f"There's no file {f}", "Give the paths of pictures (JPG, PNG or WebP).")
        if f.suffix.lower() not in PICTURES:
            raise usage(f"{f.name} isn't a picture", "Photos are JPG, PNG or WebP.")
    added, failed = [], []
    for f in files:
        kind = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        try:
            answer = client.request(
                "POST",
                f"/api/brands/{b['id']}/broll",
                params={"scope": "brand"},
                files={"file": (f.name, f.read_bytes(), kind)},
            ).body
            job = (answer or {}).get("job") if isinstance(answer, dict) else None
            if job:
                jobs.follow(client, job["id"], out, jobs.parse_timeout(args.timeout))
            added.append(f.name)
            out.say(f"Added {f.name}")
        except GrmError as e:
            if e.code in ("scope_missing", "signed_out"):
                raise
            failed.append({"file": f.name, "error": e.title, "fix": e.fix})
            out.say(f"{f.name}: {e.title}. {e.fix or ''}".rstrip())
    out.result({"added": added, "failed": failed}, "\n".join(added))
    return 1 if failed else 0


def photos_remove(args: argparse.Namespace, out: Out) -> int:
    """Take photos out of the brand's library. Carousels and clips that show one keep it."""
    client = connect(args)
    b = resolve.brand(client, args.brand)
    found = _photos(_library(client, b["id"]))
    gone = []
    for ref in args.ids:
        key = ref.strip().lower()
        match = [f for f in found if f["id"].replace("-", "").startswith(key.replace("-", ""))]
        if len(match) != 1:
            raise usage(
                f"“{ref}” is {'no' if not match else 'more than one'} photo of {b['name']}",
                f"grm photos {args.brand} lists them.",
            )
        client.request("DELETE", f"/api/brands/{b['id']}/broll/{match[0]['id']}")
        gone.append(match[0].get("name"))
    out.result({"removed": gone}, "\n".join(f"Removed {n}" for n in gone))
    return 0


# ---------- Styles ----------


def styles(args: argparse.Namespace, out: Out) -> int:
    """Every slide style, and which the brand has on; --on, --off or --only switch them (at least one stays on)."""
    client = connect(args)
    b = resolve.brand(client, args.brand)
    every = client.get("/api/meta").get("styles") or []
    if not every:
        raise usage("This GRM doesn't list its slide styles", "It is older than api 3: grm whoami says its api.")
    brand = client.get(f"/api/brands/{b['id']}")
    ids = [s["id"] for s in every]
    # The kit as it takes effect: a brand that never chose has the styles GRM starts brands with.
    chosen = ((brand.get("kit") or brand.get("brand_kit") or {}).get("slides") or {}).get("styles")
    on = [i for i in ids if i in chosen] if chosen else [s["id"] for s in every if not s.get("needs")]

    def named(text: str | None) -> list[str]:
        wanted = [x.strip().lower() for x in (text or "").split(",") if x.strip()]
        out_: list[str] = []
        for w in wanted:
            hit = [s["id"] for s in every if w in (s["id"].lower(), s["name"].lower())]
            if not hit:
                raise usage(f"There's no style “{w}”", "They are: " + ", ".join(ids))
            out_ += hit
        return out_

    if args.only or args.on or args.off:
        now = named(args.only) if args.only else [i for i in ids if (i in on or i in named(args.on))]
        now = [i for i in now if i not in named(args.off)]
        if not now:
            raise usage("A brand needs one style on", "Leave one on, or use --only to choose them.")
        if now != on:
            client.request(
                "PATCH",
                f"/api/brands/{b['id']}/settings",
                json={"set": {"brand_kit.slides.styles": now}, "if_version": brand.get("version")},
            )
            on = now
    rows = [
        {
            "id": s["id"],
            "name": s["name"],
            "on": "on" if s["id"] in on else "",
            "suits": (s.get("suits") or "").split(".")[0]
            + (" (needs frames of the speaker)" if s.get("needs") else ""),
        }
        for s in every
    ]
    out.table(
        rows, [("id", "Id"), ("name", "Style"), ("on", "On"), ("suits", "Suits")], data={"on": on, "styles": every}
    )
    return 0
