"""Carousels, sharing, the brand's photos and styles, a clip's music, and one asset's export."""

from __future__ import annotations

import pathlib

from tests.conftest import body
from tests.test_edit import OID, B, V, job, link, world

DECK = body("carousel")
D = DECK["id"]
SLIDES = DECK["spec"]["slides"]


def deck_world(grm):
    world(grm)
    grm.on("GET", f"/api/assets/{D}", "carousel")


# ---------- Reading ----------


def test_carousels_lists_a_videos_carousels_with_their_style_and_slides(grm, run):
    deck_world(grm)
    code, out, _ = run("carousels", V[:8])
    assert code == 0 and D[:8] in out and DECK["spec"]["style"] in out and str(len(SLIDES)) in out
    code, out, _ = run("--json", "carousels", V[:8])
    assert code == 0 and '"kind": "carousel"' in out


def test_carousel_show_gives_each_slides_words_by_what_they_do(grm, run):
    deck_world(grm)
    code, out, _ = run("carousel", "show", D[:8])
    assert code == 0 and f"Style: {DECK['spec']['style']}" in out
    assert f"1. main: {SLIDES[0]['main']}" in out
    assert out.count("\n  ") >= len(SLIDES)  # a line for each slide


def test_a_clip_id_isnt_a_carousel(grm, run):
    deck_world(grm)
    grm.on("GET", f"/api/assets/{OID}", "clip_other")
    code, _, err = run("carousel", "show", OID)
    assert code == 2 and "is a clip, not a carousel" in err


def test_carousel_look_draws_every_slide_as_its_export_does(grm, run, tmp_path):
    deck_world(grm)
    grm.on("POST", f"/api/assets/{D}/stills", "carousel_stills_started")
    job(grm, "carousel_stills_started", "carousel_stills_job")
    drawn = body("carousel_stills_job")["result"]["slides"]
    for s in drawn:
        grm.on("GET", link(s["url"]), content=b"png")
    code, out, err = run("carousel", "look", D[:8], "--width", "360", "--out", str(tmp_path))
    assert code == 0 and "pays no provider" in err
    assert grm.called("POST", f"/api/assets/{D}/stills")[0].json == {"aspect": "4:5", "width": 360, "sheet": False}
    files = out.split()
    assert len(files) == len(drawn) and files[0].endswith("_4x5_01.png")


def test_carousel_look_in_another_style_is_a_sheet_beside_the_one_it_has(grm, run, tmp_path):
    deck_world(grm)
    grm.on("POST", f"/api/assets/{D}/stills", "carousel_sheet_started")
    job(grm, "carousel_sheet_started", "carousel_sheet_job")
    grm.on("GET", link(body("carousel_sheet_job")["result"]["sheet_url"]), content=b"sheet")
    code, out, _ = run("carousel", "look", D[:8], "--style", "cinema", "--out", str(tmp_path))
    sent = grm.called("POST", f"/api/assets/{D}/stills")[0].json
    now = DECK["spec"]["style"]
    assert code == 0 and sent["sheet"] is True and sent["aspect"] == "4:5"
    assert sent["variants"] == [{"label": now, "set": {}}, {"label": "cinema", "set": {"spec.style": "cinema"}}]
    assert out.strip().endswith(f"_sheet_{now}_cinema.png")


# ---------- Changing ----------


def test_carousel_set_counts_slides_from_one_and_names_the_style(grm, run):
    deck_world(grm)
    grm.on("PATCH", f"/api/assets/{D}", "carousel_patched")
    code, _, _ = run("carousel", "set", D[:8], "style=archive", "slides.2.main=Shorter now")
    assert code == 0
    sent = grm.called("PATCH", f"/api/assets/{D}")[0].json
    assert sent["set"] == {"spec.style": "archive", "spec.slides.1.main": "Shorter now"}
    assert sent["if_version"] == DECK["version"]
    code, _, err = run("carousel", "set", D[:8], "slides.0.main=x")
    assert code == 2 and "counted from 1" in err


def test_carousel_rewrite_sends_the_slides_id_and_shows_its_new_words(grm, run):
    deck_world(grm)
    sid = SLIDES[1]["id"]
    grm.routes.pop(("GET", f"/api/assets/{D}"))
    grm.on("GET", f"/api/assets/{D}", "carousel").on("GET", f"/api/assets/{D}", "carousel_changed")
    grm.on("POST", f"/api/assets/{D}/slides/{sid}/rewrite", "slide_rewrite_started")
    job(grm, "slide_rewrite_started", "slide_rewrite_job")
    code, out, err = run("carousel", "rewrite", D[:8], "--slide", "2", "shorter")
    assert code == 0 and "paid for" in err and out.startswith("2. ")
    assert grm.called("POST", f"/api/assets/{D}/slides/{sid}/rewrite")[0].json == {"instruction": "shorter"}
    code, _, err = run("carousel", "rewrite", D[:8], "--slide", "99", "shorter")
    assert code == 2 and f"has {len(SLIDES)} slides" in err
    code, out, _ = run("carousel", "rewrite", D[:8], "--slide", "2", "shorter", "--dry-run")
    assert code == 0 and "Nothing was sent" in out


def test_carousel_picture_frame_and_covers_ask_for_one_slide_or_the_cover(grm, run):
    deck_world(grm)
    sid = SLIDES[1]["id"]
    grm.on("POST", f"/api/assets/{D}/slides/{sid}/pictures", "slide_pictures_started")
    job(grm, "slide_pictures_started", "slide_pictures_job")
    code, _, _ = run("carousel", "picture", D[:8], "--slide", "2", "--describe", "a bakery oven", "--count", "1")
    assert code == 0
    assert grm.called("POST", f"/api/assets/{D}/slides/{sid}/pictures")[0].json == {
        "count": 1,
        "describe": "a bakery oven",
    }
    grm.on("POST", f"/api/assets/{D}/covers", "covers_started")
    job(grm, "covers_started", "covers_job")
    code, out, _ = run("carousel", "covers", D[:8])
    assert code == 0 and out.startswith("1. ")


def test_another_idea_lists_the_videos_ideas_until_one_is_named(grm, run):
    deck_world(grm)
    ideas = body("video_with_ideas")["ideas"]
    grm.routes.pop(("GET", f"/api/videos/{V}"))
    grm.on("GET", f"/api/videos/{V}", "video_with_ideas")
    code, _, err = run("carousel", "another", D[:8])
    assert code == 2 and ideas[0]["title"] in err
    grm.on("POST", f"/api/assets/{D}/idea", "idea_started")
    job(grm, "idea_started", "idea_job")
    code, _, err = run("carousel", "another", D[:8], "--idea", ideas[0]["title"].lower()[:12])
    assert code == 0 and "paid for" in err
    assert grm.called("POST", f"/api/assets/{D}/idea")[0].json == {"title": ideas[0]["title"]}


# ---------- Deciding and sharing ----------


def test_dismiss_reports_a_refusal_and_continues(grm, run):
    grm.on("GET", "/api/meta", "meta")
    deck_world(grm)
    grm.on("GET", f"/api/assets/{OID}", "clip_other")
    grm.on("POST", f"/api/assets/{D}/status", json_body={"status": "rejected"})
    grm.on("POST", f"/api/assets/{OID}/status", status=409, json_body={"title": "This clip has changed"})
    code, out, err = run("dismiss", OID, D[:8])
    assert code == 1 and "has changed" in err and f"Dismissed {D[:8]}" in out
    assert grm.called("POST", f"/api/assets/{D}/status")[0].json == {"status": "rejected"}


def test_share_returns_the_existing_link_without_rendering(grm, run):
    grm.on("GET", "/api/meta", "meta")
    deck_world(grm)
    grm.on("GET", f"/api/assets/{D}/share", "share")
    code, out, _ = run("share", D[:8])
    assert code == 0 and out.strip() == body("share")["link"]["url"]
    assert not grm.called("POST", f"/api/assets/{D}/export-current")


def test_export_one_asset_downloads_its_own_files(grm, run, tmp_path):
    grm.on("GET", "/api/meta", "meta")
    deck_world(grm)
    grm.on("POST", f"/api/assets/{D}/export-current", "export_current")
    grm.on("GET", f"/api/assets/{D}/export", "asset_export_started")
    grm.on("GET", f"/api/assets/{D}/export", "asset_export")
    renders = body("asset_export")["export"]["renders"]
    for r in renders:
        for f in [r, *(r.get("files") or [])]:
            if f.get("url"):
                grm.on("GET", link(f["url"]), content=b"file")
    started = body("asset_export_started")["export"]
    if started.get("job"):
        done = {"id": started["job"], "kind": "export", "status": "done"}
        grm.on("GET", f"/api/jobs/{started['job']}", json_body=done)
    code, out, err = run("export", D[:8], "--out", str(tmp_path))
    files = out.splitlines()  # a folder may have a space in its name (YouTube Shorts)
    assert code == 0, err
    assert files and all(f.startswith(str(tmp_path)) and pathlib.Path(f).read_bytes() == b"file" for f in files)
    chosen = next(a for a in body("assets") if a["id"] == D)
    assert grm.called("POST", f"/api/assets/{D}/export-current")[0].json == {
        "version": chosen["version"],
        "updated_at": chosen["updated_at"],
    }
    assert not grm.called("POST", f"/api/videos/{V}/export")  # the asset's own, not the video's


# ---------- The brand's photos and styles ----------


def test_photos_lists_adds_and_removes_the_brands_pictures(grm, run, tmp_path):
    deck_world(grm)
    lib = body("broll")
    photo = next(f for f in lib["files"] if f["kind"] == "image")
    grm.on("GET", f"/api/brands/{B}/broll", "broll")
    code, out, _ = run("photos", "shopfloor")
    assert code == 0 and photo["id"][:8] in out
    pic = tmp_path / "oven.png"
    pic.write_bytes(b"\x89PNG not really")
    grm.on("POST", f"/api/brands/{B}/broll", "photo_add_started")
    job(grm, "photo_add_started", "photo_add_job")
    code, out, _ = run("photos", "add", "shopfloor", str(pic))
    sent = grm.called("POST", f"/api/brands/{B}/broll")[0]
    assert code == 0 and out.strip() == "oven.png"
    assert sent.params == {"scope": "brand"} and b'filename="oven.png"' in sent.content
    code, _, err = run("photos", "add", "shopfloor", str(tmp_path / "notes.txt"))
    assert code == 2
    grm.on("DELETE", f"/api/brands/{B}/broll/{photo['id']}", "photo_removed")
    code, out, _ = run("photos", "remove", "shopfloor", photo["id"][:8])
    assert code == 0 and out.strip() == f"Removed {photo['name']}"


def test_styles_lists_every_style_and_switches_the_brands(grm, run):
    deck_world(grm)
    grm.on("GET", "/api/meta", "meta")
    grm.on("PATCH", f"/api/brands/{B}/settings", "brand_styles_patched")
    code, out, _ = run("styles", "shopfloor")
    assert code == 0 and "cinema" in out and "Film Stills" in out
    code, _, _ = run("styles", "shopfloor", "--only", "cinema,archive")
    sent = grm.called("PATCH", f"/api/brands/{B}/settings")[0].json
    assert code == 0 and sent["set"] == {"brand_kit.slides.styles": ["cinema", "archive"]}
    code, _, err = run("styles", "shopfloor", "--only", "nothing")
    assert code == 2 and "no style" in err
    code, _, err = run("styles", "shopfloor", "--only", "cinema", "--off", "cinema")
    assert code == 2 and "needs one style on" in err


# ---------- Music ----------


def test_music_shows_what_plays_and_puts_a_suggestion_under_the_clip(grm, run):
    deck_world(grm)
    grm.on("GET", f"/api/assets/{OID}", "clip_other")
    grm.on("GET", f"/api/assets/{OID}/music", "music_suggested")
    code, out, _ = run("music", "show", OID)
    assert code == 0 and "Under it:" in out
    rows = body("music_suggested")["suggestions"]
    grm.on("PATCH", f"/api/assets/{OID}", "clip_patched")
    if rows:
        code, _, _ = run("music", "use", OID, "1")
        sent = grm.called("PATCH", f"/api/assets/{OID}")[0].json["set"]
        assert code == 0 and sent["spec.music.on"] is True
        assert sent["spec.music.track"] == {"source": rows[0]["source"], "id": rows[0]["id"]}
    code, _, err = run("music", "use", OID, "99")
    assert code == 2 and "grm music show" in err
    code, out, _ = run("music", "off", OID)
    assert code == 0 and grm.called("PATCH", f"/api/assets/{OID}")[-1].json["set"] == {"spec.music.on": False}
