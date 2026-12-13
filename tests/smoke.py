"""The smoke test: grm's whole loop against a local GRM running with its stand-in services (nothing paid for).

    uv run python tests/smoke.py --url http://localhost:8010 --file path/to/video.mp4

It makes an account of its own on that GRM (sign-up must be open, as it is on a test stack), a workspace, a brand and
a token, then runs grm as a person would: sign in by token, add the video and wait for review, list and show its clips,
export a selection, download its files, and read its jobs and transcript; then change the kit and clips by
path, take and put back a snapshot, rewrite a text, draw stills, thumbnails and a mix, and apply a plan. Every step
checks what grm printed and the exit code it ended with. GRM's own CI runs it against GRM's test stack, so a change
there can't break grm quietly.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=os.environ.get("GRM_URL", "http://localhost:8010"))
    p.add_argument("--file", required=True, help="a short video with speech, or the test stack's own")
    p.add_argument("--timeout", default="15m")
    a = p.parse_args()
    url = a.url.rstrip("/")

    # An account, a workspace, a brand and a token of its own, through GRM's own sign-up.
    tag = uuid.uuid4().hex[:8]
    web = httpx.Client(base_url=url, timeout=60)
    ok(
        web.post(
            "/api/auth/register",
            json={"email": f"grm-smoke-{tag}@example.com", "password": f"smoke-{tag}-pw-long", "name": "Smoke Test"},
        )
    )
    ws = ok(web.post("/api/workspaces", json={"name": f"Smoke {tag}"}))
    web.headers["X-Workspace"] = ws["id"]
    brand = ok(web.post("/api/brands", json={"name": f"Smoke Brand {tag}"}))
    token = ok(
        web.post(
            "/api/tokens",
            json={"name": "grm smoke test", "scopes": ["read", "edit", "generate", "approve", "export"], "days": 1},
        )
    )["secret"]
    env = {**os.environ, "GRM_URL": url, "GRM_TOKEN": token}

    def grm(*args: str, code: int = 0) -> str:
        r = subprocess.run([sys.executable, "-m", "grm_cli", *args], env=env, capture_output=True, text=True)
        step = " ".join(args)
        if r.returncode != code:
            sys.exit(f"FAILED: grm {step} ended {r.returncode}, not {code}\n{r.stdout}\n{r.stderr}")
        print(f"ok  grm {step}  (exit {r.returncode})")
        return r.stdout

    me = json.loads(grm("whoami", "--json"))
    assert me["user"]["email"].startswith("grm-smoke-") and "generate" in me["scopes"], me
    assert any(b["id"] == brand["id"] for b in json.loads(grm("brands", "--json")))

    ref = f"smoke:{tag}"
    started = time.time()
    video = json.loads(
        grm(
            "video",
            "add",
            brand["name"],
            a.file,
            "--title",
            "Smoke test",
            "--ref",
            ref,
            "--wait",
            "review",
            "--timeout",
            a.timeout,
            "--json",
        )
    )
    assert video["status"] == "review" and video["external_ref"] == ref, video
    print(f"    processed in {time.time() - started:.0f} s")
    # The same --ref again is the same video: nothing is uploaded twice.
    again = json.loads(grm("video", "add", brand["name"], a.file, "--ref", ref, "--json"))
    assert again["id"] == video["id"], again
    vid = video["id"][:8]
    assert json.loads(grm("videos", brand["code"], "--ref", ref, "--json"))[0]["id"] == video["id"]

    clips = json.loads(grm("clips", vid, "--json"))
    assert clips and all(isinstance(c["seconds"], float) for c in clips), clips
    clip = json.loads(grm("clip", "show", clips[0]["id"][:8], "--json"))
    assert clip["id"] == clips[0]["id"]
    assert clip["id"] in {a["id"] for a in json.loads(grm("assets", vid, "--json"))}
    # Exporting a draft works with just read and export permissions. It never creates a public link.
    exporter = ok(web.post("/api/tokens", json={"name": "smoke export", "scopes": ["read", "export"], "days": 1}))
    env["GRM_TOKEN"] = exporter["secret"]
    own = json.loads(grm("export", clip["id"], "--timeout", a.timeout, "--json"))
    assert own["export"]["ready"] and own["export"]["current"]
    assert ok(web.get(f"/api/assets/{clip['id']}/share"))["link"] is None
    env["GRM_TOKEN"] = token

    with tempfile.TemporaryDirectory() as tmp:
        files = json.loads(grm("export", "--pack", vid, "--out", tmp, "--timeout", a.timeout, "--json"))["files"]
        assert files and all(Path(f).is_file() and Path(f).stat().st_size > 0 for f in files), files
        assert any(f.endswith(".srt") for f in files) and any(f.endswith(".vtt") for f in files), files
        print(f"    {len(files)} files downloaded")

    jobs = json.loads(grm("jobs", vid, "--json"))
    assert {"process", "export"} <= {j["kind"] for j in jobs}, {j["kind"] for j in jobs}
    grm("job", jobs[0]["id"])
    assert "-->" in grm("transcript", vid, "--srt")
    assert json.loads(grm("api", "GET", "/api/meta"))["api"] >= 4

    # 0.2: the kit, a clip's settings, every clip at once, snapshots, a rewrite, looks and a plan.
    code = brand["code"]
    snap = json.loads(grm("snapshot", code, "before the smoke", "--video", vid, "--json"))
    grm("kit", "set", code, "filter.id=instant", "writing.cta=Follow")
    assert json.loads(grm("kit", "get", code, "--path", "filter.id", "--json")) == "instant"
    assert "filter.id" in grm("kit", "history", code)
    other = clips[-1]["id"][:8]
    grm("clip", "set", other, "--video", vid, "hook=Smoke hook", "thumb.t=1.5")
    assert json.loads(grm("clip", "show", other, "--json"))["spec"]["hook"] == "Smoke hook"
    grm("clip", "unset", other, "thumb")
    assert "hook" in grm("clip", "history", other)
    assert "clips changed" in grm("bulk", vid, "set", "captions.preset=bold")
    assert "Smoke hook" in grm("snapshot", "diff", snap["id"][:8])
    grm("snapshot", "restore", snap["id"][:8])
    shown = json.loads(grm("clip", "show", other, "--json"))
    assert shown["spec"]["hook"] != "Smoke hook", shown["spec"]
    assert (shown["spec"].get("captions") or {}).get("preset") != "bold", shown["spec"]
    assert json.loads(grm("kit", "get", code, "--path", "filter.id", "--json")) != "instant"
    assert grm("clip", "rewrite", other, "--field", "tiktok", "shorter").strip()
    with tempfile.TemporaryDirectory() as tmp:
        kit_file = Path(tmp) / "kit.yaml"
        kit_file.write_text(grm("kit", "get", code))
        assert "matches" in grm("kit", "diff", code, str(kit_file))  # its own settings, read back
        looks = json.loads(grm("look", other, "--at", "1", "--width", "360", "--out", tmp, "--json"))["files"]
        looks.append(
            json.loads(grm("look", other, "--try", "captions.preset=bold,subtitle", "--out", tmp, "--json"))["files"][0]
        )
        looks.append(json.loads(grm("thumbs", vid, "--width", "600", "--out", tmp, "--json"))["file"])
        for f in looks:
            assert Path(f).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f
        sound = json.loads(grm("listen", other, "--out", tmp, "--json"))
        assert Path(sound["file"]).stat().st_size > 0 and isinstance(sound["lufs"], float), sound
        print(f"    {len(looks)} pictures and a mix of {sound['seconds']} s")
        plan = Path(tmp) / "plan.yaml"
        plan.write_text(
            f"brand: {code}\nvideo: {vid}\nsnapshot: before the plan\nkit:\n  set:\n    voice.room: small\n"
            f"clips:\n  {other}:\n    hook: Plan hook\n    music: off\n"
        )
        assert "Nothing was saved" in grm("apply", str(plan), "--dry-run")
        grm("apply", str(plan))
        shown = json.loads(grm("clip", "show", other, "--json"))
        assert shown["spec"]["hook"] == "Plan hook" and shown["spec"]["music"]["on"] is False, shown["spec"]
        assert "nothing to change" in grm("apply", str(plan))
        # 0.3: carousels, the brand's styles and photos, sharing, one asset's files.
        decks = json.loads(grm("carousels", vid, "--json"))
        assert decks, "the video has no carousels"
        d = decks[0]["id"][:8]
        assert "Slides:" in grm("carousel", "show", d)
        drawn = json.loads(grm("carousel", "look", d, "--width", "300", "--out", tmp, "--json"))["files"]
        drawn += json.loads(grm("carousel", "look", d, "--style", "cinema", "--out", tmp, "--json"))["files"]
        for f in drawn:
            assert Path(f).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f
        grm("carousel", "set", d, "style=archive", "slides.1.main=Smoke cover")
        shown = json.loads(grm("carousel", "show", d, "--json"))
        assert shown["spec"]["style"] == "archive" and shown["spec"]["slides"][0]["main"] == "Smoke cover"
        history = grm("carousel", "history", d)
        assert len(history.strip().splitlines()) >= 3, history  # the heading, then a version for each change
        assert grm("carousel", "rewrite", d, "--slide", "2", "shorter").startswith("2. ")
        assert "archive" in grm("styles", code, "--only", "archive,cinema")
        picture = Path(tmp) / "smoke-photo.png"
        picture.write_bytes(png(900, 600, (90, 120, 160)))
        assert grm("photos", "add", code, str(picture)).strip() == "smoke-photo.png"
        photos = json.loads(grm("photos", code, "--json"))
        assert [x["name"] for x in photos] == ["smoke-photo.png"], photos
        grm("photos", "remove", code, photos[0]["id"][:8])
        assert "Dismissed" in grm("dismiss", d)
        assert "Restored" in grm("restore", d)
        assert grm("share", d).strip().startswith("http")
        assert not json.loads(grm("share", d, "--disable", "--json"))["enabled"]
        assert not json.loads(grm("share", d, "--json"))["enabled"]
        assert json.loads(grm("share", d, "--enable", "--json"))["enabled"]
        files = grm("export", d, "--out", str(Path(tmp) / "asset")).splitlines()
        assert files and all(Path(f).stat().st_size > 0 for f in files), files
        print(f"    a carousel: {len(drawn)} pictures and {len(files)} files")
    grm("snapshot", "delete", snap["id"][:8], code=2)
    grm("snapshot", "delete", snap["id"][:8], "--yes")

    # Build a multi-piece cut without altering the originals. Trim just the middle start by one source frame.
    passages = json.loads(grm("transcript", vid, "--lines", "--json"))
    assert len(passages) >= 5
    selected = ("assemble", vid, "--lines", "1,3,5", "--protect", "1,3,5", "--target", "60s", "--json")
    before = json.loads(grm("clips", vid, "--json"))
    plan = json.loads(grm(*selected, "--dry-run"))
    assert plan["lines"] == [1, 3, 5] and len(plan["pieces"]) == 3
    assert len(json.loads(grm("clips", vid, "--json"))) == len(before)
    cut = json.loads(grm(*selected, "--title", "Three pieces"))["asset"]
    assert len(json.loads(grm("clips", vid, "--json"))) == len(before) + 1
    trim = ("clip", "trim", cut["id"], "--json")
    original = json.loads(grm(*trim))["pieces"]
    grm(*trim, "--piece", "2", "--in", "1")
    after = json.loads(grm(*trim))["pieces"]
    assert original[0] == after[0] and original[-1] == after[-1]
    assert round(after[1]["in"] * 30) == round(original[1]["in"] * 30) + 1
    with tempfile.TemporaryDirectory() as tmp:
        batch = json.loads(grm("export", cut["id"], d, "--out", tmp, "--timeout", a.timeout, "--json"))
        assert {x["asset_id"] for x in batch} == {cut["id"], decks[0]["id"]}
        assert all(x["files"] and all(Path(f).is_file() for f in x["files"]) for x in batch)

    # Wrong use, and a name that matches nothing, end with 2; a token without the scope with 4.
    grm("clips", "zzzzzzzz", code=2)
    reader = ok(web.post("/api/tokens", json={"name": "grm smoke reader", "scopes": ["read"], "days": 1}))["secret"]
    env["GRM_TOKEN"] = reader
    grm("dismiss", clip["id"], code=4)
    grm("export", cut["id"], code=4)
    grm("share", d, code=4)
    print("smoke test passed")
    return 0


def png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A plain picture of one colour, made with the standard library: something to add as a photo."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgb) * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


def ok(r: httpx.Response) -> dict:
    if r.status_code >= 400:
        sys.exit(f"FAILED: {r.request.method} {r.request.url.path} answered {r.status_code}: {r.text[:300]}")
    return r.json()


if __name__ == "__main__":
    raise SystemExit(main())
