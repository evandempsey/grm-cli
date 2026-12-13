"""Direct exports, project packs, dismissal and explicit sharing."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

from grm_cli import jobs, resolve
from grm_cli.client import Client
from grm_cli.commands import studio_client
from grm_cli.errors import CHANGED, GrmError, usage
from grm_cli.output import Out, short, size


def status(args: argparse.Namespace, out: Out) -> int:
    client = studio_client(args)
    state, label = ("rejected", "Dismissed") if args.command == "dismiss" else ("review", "Restored")
    results = []
    lines = []
    for asset in resolve.selection(client, args.assets, args.video):
        ident = asset["id"]
        row = {"id": ident, "kind": asset["kind"], "title": asset.get("title")}
        try:
            after = client.post(f"/api/assets/{ident}/status", {"status": state})
            row["status"] = after["status"]
            lines.append(f"{label} {short(ident)} {asset['kind']} {asset.get('title') or ''}".rstrip())
        except GrmError as e:
            if e.code in ("scope_missing", "signed_out"):
                raise
            row.update(e.as_json())
            out.say(f"{short(ident)}: {e.title}. {e.fix}".rstrip())
        results.append(row)
    out.result(results, "\n".join(lines))
    return int(len(lines) != len(results))


def _start(client: Client, asset: dict[str, Any]) -> dict[str, Any]:
    ident = asset["id"]
    base = f"/api/assets/{ident}"
    if asset["status"] == "rejected":
        raise GrmError("This asset is dismissed", f"Run grm restore {short(ident)} first.")
    if asset["status"] == "approved":
        # Do not replace an active job, or render an identical set of files twice.
        previous = client.get(f"{base}/export")
        ex = previous.get("export") or {}
        if ex.get("current") and (ex.get("ready") or ex.get("status") in ("checking", "rendering")):
            return previous
    result = client.post(f"{base}/export-current", {"version": asset["version"], "updated_at": asset["updated_at"]})
    if result.get("video_status") == "processing":
        raise GrmError(
            "The recording is still processing", f"Run grm video wait {asset['video_id']} before downloading."
        )
    return client.get(f"{base}/export")


def _finish(client: Client, base: str, data: dict[str, Any], out: Out, timeout: float | None) -> dict[str, Any]:
    ex = data.get("export") or {}
    if ex.get("job") and ex["status"] not in ("done", "failed"):
        jobs.follow(client, ex["job"], out, timeout)
        data = client.get(base)
    latest = data.get("export") or {}
    if latest.get("id") != ex.get("id") or latest.get("current") is False:
        raise GrmError("The export changed while waiting", "Check the current edit and export again.", exit=CHANGED)
    if latest.get("status") == "failed":
        failures = [r.get("error") or r.get("filename") for r in latest.get("renders", []) if r["status"] == "failed"]
        raise GrmError(
            "Export failed",
            ", ".join(str(f) for f in failures) or "Check the export details in GRM.",
            extra={"export": latest.get("id"), "qa": latest.get("qa")},
        )
    if latest.get("status") != "done" or latest.get("ready") is False:
        raise GrmError("Export files are not ready", "Check the export in GRM and try again.")
    return data


def _save(client: Client, ex: dict[str, Any], root: Path) -> list[str]:
    paths = []
    for r in ex.get("renders") or []:
        if r["status"] != "done":
            continue
        files = list(r.get("files") or [])
        if r.get("url"):
            files.insert(0, {"name": r["filename"], "url": r["url"]})
        for f in files:
            if not f.get("url"):
                continue
            dest = root / (r.get("folder") or "") / f["name"]
            if not dest.resolve().is_relative_to(root.resolve()):
                raise GrmError("The export contains a path outside the download folder.")
            client.download(f["url"], dest)
            paths.append(str(dest))
    return paths


def export(args: argparse.Namespace, out: Out) -> int:
    if bool(args.assets) == bool(args.pack) or (args.pack and args.video):
        raise usage("Choose assets or a video pack", "grm export <asset> … or grm export --pack <video>")
    if args.editor and not args.ready:
        raise usage("--editor requires --ready.")
    if args.ready and not args.pack:
        raise usage("--ready requires --pack <video>.")
    if args.no_wait and args.out:
        raise usage("Remove --no-wait to download the files.")
    timeout = jobs.parse_timeout(args.timeout)
    if timeout is not None and (timeout <= 0 or not math.isfinite(timeout)):
        raise usage("Give a positive timeout.")
    client = studio_client(args, export=True)
    if args.pack:
        video = resolve.video(client, args.pack)
        base = f"/api/videos/{video['id']}/export"
        data = client.post(base, {"ready": args.ready, "editor": args.editor})
        selected = []
        pending = [(video["id"], base, data)]
    else:
        selected = resolve.selection(client, args.assets, args.video)
        pending = []
    batch = len(selected) > 1
    results: dict[str, dict[str, Any]] = {}

    def refused(ident: str, e: GrmError) -> None:
        if not batch or e.code in ("scope_missing", "signed_out"):
            raise e
        out.say(f"{short(ident)}: {e.title}. {e.fix}".rstrip())
        results[ident] = {"asset_id": ident, **e.as_json()}

    for asset in selected:
        ident = asset["id"]
        try:
            pending.append((ident, f"/api/assets/{ident}/export", _start(client, asset)))
        except GrmError as e:
            refused(ident, e)
    lines = []
    rows = []
    for ident, base, data in pending:
        try:
            ex = data.get("export") or {}
            if not ex.get("id"):
                raise GrmError("No export was created.", "Check the recording's processing status.")
            if args.no_wait and ex.get("status") != "failed":
                lines.append(ex.get("job") or ex["id"])
            else:
                data = _finish(client, base, data, out, timeout)
                ex = data["export"]
                if args.out:
                    root = Path(args.out).expanduser()
                    data["files"] = _save(client, ex, root / ident if batch else root)
                    lines.extend(data["files"])
                else:
                    rows.extend(
                        {
                            "id": short(ident),
                            "file": r["filename"],
                            "size": size(r.get("size_bytes")),
                            "status": r["status"],
                        }
                        for r in ex.get("renders") or []
                    )
            results[ident] = data
        except GrmError as e:
            refused(ident, e)
    if args.out or args.no_wait or out.as_json:
        ordered = [results[a["id"]] for a in selected] if batch else next(iter(results.values()))
        out.result(ordered, "\n".join(lines))
    else:
        out.table(rows, [("id", "Id"), ("file", "File"), ("size", "Size"), ("status", "Status")])
    return int(any("error" in result for result in results.values()))


def share(args: argparse.Namespace, out: Out) -> int:
    client = studio_client(args, export=True)
    asset = resolve.asset(client, args.asset, video_ref=args.video)
    ident = asset["id"]
    base = f"/api/assets/{ident}"
    path = f"{base}/share"
    if args.enabled is False:
        link = client.patch(path, {"enabled": False})["link"]
    else:
        if asset["status"] == "rejected":
            raise GrmError("This asset is dismissed", f"Run grm restore {short(ident)} first.")
        if args.enabled is True:
            link = client.patch(path, {"enabled": True})["link"]
        else:
            link = client.get(path)["link"]
            if not link:
                _finish(client, f"{base}/export", _start(client, asset), out, None)
                link = client.post(path)["link"]
            elif asset["status"] == "review":
                out.say("The link still shows the last export. Export the asset again to update it.")
    if not link["enabled"]:
        out.say(f"Link disabled. To restore access, run grm share {short(ident)} --enable.")
    out.result({"asset": ident, **link}, link["url"])
    return 0
