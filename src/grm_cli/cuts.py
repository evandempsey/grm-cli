"""Assemble from one-based transcript lines. Trim in source frames using the player's actual runs."""

from __future__ import annotations

import argparse
import math
import re

from grm_cli import jobs, resolve
from grm_cli.commands import studio_client
from grm_cli.errors import usage
from grm_cli.output import Out, short

# The timeline in repurposer.pipeline.edit and the Studio player share these units.
FPS = 30
MIN_RUN = 0.4


def line_numbers(text: str, count: int) -> list[int]:
    """Keep source order, reject duplicates and bound the range before expanding it."""
    numbers: list[int] = []
    for item in text.split(","):
        match = re.fullmatch(r"([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?", item.strip())
        if not match:
            raise usage(f"Invalid line selection “{item}”", "Use line numbers or ranges, e.g. 1,3-6.")
        a, b = int(match[1]), int(match[2] or match[1])
        if not 1 <= a <= b <= count or (numbers and a <= numbers[-1]):
            raise usage(f"Choose lines 1 to {count} once each, in recording order.", "See grm transcript --lines.")
        numbers.extend(range(a, b + 1))
    return numbers


def assemble(args: argparse.Namespace, out: Out) -> int:
    target = jobs.parse_timeout(args.target)
    if args.target is not None and (target is None or not 1 <= target <= 7200):
        raise usage("Choose a target between 1 second and 2 hours", "For example, --target 60s.")
    if target is None and (args.protect is not None or args.allow_pace):
        raise usage("--protect and --allow-pace need a target", "Without a target every selected line is kept.")
    if len(args.title) > 120:
        raise usage("Give the cut a title of at most 120 characters.")
    client = studio_client(args)
    video = resolve.video(client, args.video)
    base = f"/api/videos/{video['id']}"
    lines = client.get(f"{base}/transcript").get("sentences") or []
    if not lines:
        raise usage("This recording has no transcript lines to assemble.")
    selected = line_numbers(args.lines, len(lines)) if args.lines is not None else list(range(1, len(lines) + 1))
    if len(selected) > 20_000:
        raise usage("Choose at most 20,000 transcript lines per cut.")
    protected = line_numbers(args.protect, len(lines)) if args.protect is not None else []
    if not set(protected).issubset(selected):
        raise usage("Include protected lines in --lines.")
    body = {
        "lines": [lines[n - 1] for n in selected],
        "protected": [lines[n - 1][0] for n in protected],
        "allow_pace": args.allow_pace,
        "target": target,
        "title": args.title,
        "create": False,
    }
    plan = client.post(f"{base}/assembly", body)
    # Adjacent lines may have been joined into one piece. Report the original transcript numbers.
    kept = []
    pieces = iter(plan["pieces"])
    piece = next(pieces, None)
    for n in selected:
        a, b = lines[n - 1]
        while piece and piece[1] < a:
            piece = next(pieces, None)
        if piece and piece[0] <= a and b <= piece[1]:
            kept.append(n)
    data = {"lines": kept, "seconds": plan["seconds"], "pace": plan["pace"], "pieces": plan["pieces"]}
    detail = f"{plan['seconds']:.3f}s at {plan['pace']}% pace"
    if target is not None:
        diff = round(plan["seconds"] - target, 3)
        data.update(target=target, difference=diff)
        detail += f" ({diff:+.3f}s from target)"
    if args.dry_run:
        detail += "\nLines: " + ", ".join(map(str, kept))
    else:
        asset = client.post(f"{base}/assembly", {**body, "create": True})
        data["asset"] = asset
        detail = f"{short(asset['id'])}  {asset['title']}  {detail}"
    out.result(data, detail)
    return 0


def _shift(source: float, frames: int) -> float:
    # Match Studio's Math.round at half frames, including for a negative nudge.
    return math.floor((math.floor(source * FPS + 0.5) + frames) * 1000 / FPS + 0.5) / 1000


def trim(args: argparse.Namespace, out: Out) -> int:
    client = studio_client(args)
    asset = resolve.clip(client, args.clip, video_ref=args.video, match=args.match)
    base = f"/api/assets/{asset['id']}"
    video = client.get(f"/api/videos/{asset['video_id']}")
    media = video.get("media") or {}
    fmt = "video" if media.get("has_video", True) else "audiogram"
    runs = client.get(f"{base}/preview", format=fmt)["edit"]["runs"]
    if not runs:
        raise usage("This clip has no playable pieces.")
    if args.piece is not None and not 1 <= args.piece <= len(runs):
        raise usage(f"Choose a piece from 1 to {len(runs)}.")
    # Keep the other manual edges, including those on temporarily hidden cuts.
    edges = {side: dict(points) for side, points in ((asset.get("spec") or {}).get("edges") or {}).items()}
    first, last = (0, len(runs) - 1) if args.piece is None else (args.piece - 1, args.piece - 1)
    edits = []
    for side, k, field, word, frames in (
        ("in", first, "t0", "start", args.start),
        ("out", last, "t1", "end", args.end),
    ):
        if not frames:
            continue
        if abs(frames) > 10_000_000:
            raise usage("That adjustment exceeds the recording.")
        run = runs[k]
        t = _shift(run[field], frames)
        edges.setdefault(side, {})[str(run[word])] = t
        run[field] = t
        edits.append(k)
    for k in set(edits):
        r = runs[k]
        lo = runs[k - 1]["t1"] if k else 0
        hi = runs[k + 1]["t0"] if k + 1 < len(runs) else media.get("duration")
        if hi is None or r["t0"] < lo or r["t1"] > hi or round(r["t1"] - r["t0"], 3) < MIN_RUN:
            raise usage(
                f"That trim exceeds the limits for piece {k + 1}.",
                "Stay inside the recording, avoid neighbouring cuts and keep at least 0.4s.",
            )
    saved = bool(edits) and not args.dry_run
    if saved:
        asset = client.patch(
            base,
            {
                "if_version": asset["version"],
                "spec": {"edges": edges},
                "replace": ["edges"],
                "summary": "Trimmed clip by frame",
            },
        )
    rows = [{"piece": k + 1, "in": runs[k]["t0"], "out": runs[k]["t1"]} for k in range(first, last + 1)]
    out.table(
        rows,
        [("piece", "Piece"), ("in", "In (s)"), ("out", "Out (s)")],
        data={"id": asset["id"], "version": asset["version"], "saved": saved, "pieces": rows},
    )
    return 0
