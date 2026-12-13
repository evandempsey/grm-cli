"""Screening Room commands and their HTTP contracts."""

import json
from pathlib import Path

import pytest

from grm_cli.main import parser
from tests.conftest import body
from tests.test_edit import ASSETS, CLIPS, V, world

C = CLIPS[0]["id"]
D = next(item["id"] for item in ASSETS if item["kind"] == "carousel")
BASE = f"/api/assets/{C}"
SOURCE = f"/api/videos/{V}"
LINES = [[0, 2], [3, 5], [6, 8], [9, 11]]


@pytest.mark.parametrize("name", ["approve", "reject", "reopen"])
def test_no_approval_commands(name):
    with pytest.raises(SystemExit) as error:
        parser().parse_args([name, C])
    assert error.value.code == 2


def test_list_every_format_and_filter_drafts(grm, run):
    world(grm)
    code, out, _ = run("assets", V, "--json")
    assert code == 0 and json.loads(out) == ASSETS
    code, out, _ = run("assets", V, "--status", "draft")
    assert code == 0 and "draft" in out and D[:8] in out and C[:8] in out
    assert "approved" not in out


def test_no_write_when_a_later_asset_is_unknown(grm, run):
    grm.on("GET", "/api/meta", "meta")
    world(grm)
    assert run("export", C[:8], "zzzzzz")[0] == 2
    assert not any(call.method == "POST" for call in grm.sent)


@pytest.mark.parametrize(
    "arguments",
    [[], [C, "--pack", V], [C, "--ready"], [C, "--editor"], [C, "--no-wait", "--out", "."], [C, "--timeout", "nan"]],
)
def test_incompatible_exports_are_rejected_before_writing(grm, run, arguments):
    assert run("export", *arguments)[0] == 2
    assert not grm.sent


def draft(grm):
    grm.on("GET", BASE, json_body=CLIPS[0])
    grm.on("POST", f"{BASE}/export-current", json_body={**CLIPS[0], "status": "approved"})


def test_export_nowait_uses_saved_revision_and_never_shares(grm, run):
    grm.on("GET", "/api/meta", "meta")
    draft(grm)
    grm.on("GET", f"{BASE}/export", "asset_export_started")
    code, out, _ = run("export", C, "--no-wait")
    assert code == 0 and out.strip() == body("asset_export_started")["export"]["job"]
    assert [s.path for s in grm.sent if s.method == "POST"] == [f"{BASE}/export-current"]
    assert grm.called("POST", f"{BASE}/export-current")[0].json == {
        key: CLIPS[0][key] for key in ("version", "updated_at")
    }


def test_export_rejects_stale_file_after_waiting(grm, run, tmp_path):
    grm.on("GET", "/api/meta", "meta")
    draft(grm)
    grm.on("GET", f"{BASE}/export", "asset_export_started")
    data = body("asset_export")
    ex = data["export"]
    ex["current"] = False
    grm.on("GET", f"/api/jobs/{ex['job']}", json_body={"id": ex["job"], "status": "done"})
    grm.on("GET", f"{BASE}/export", json_body=data)
    code, _, err = run("export", C, "--out", str(tmp_path))
    assert code == 5 and "changed" in err and not list(tmp_path.iterdir())


def test_changed_revision_stops_before_download(grm, run):
    grm.on("GET", "/api/meta", "meta")
    grm.on("GET", BASE, json_body=CLIPS[0])
    grm.on(
        "POST",
        f"{BASE}/export-current",
        status=409,
        json_body={"title": "This item has changed", "code": "busy", "version": 3},
    )
    assert run("export", C)[0] == 5
    assert not grm.called("GET", f"{BASE}/export")


def test_batch_resolves_duplicates_keeps_success_and_reports_refusal(grm, run, tmp_path):
    grm.on("GET", "/api/meta", "meta")
    world(grm)
    grm.on("GET", BASE, json_body=CLIPS[0])
    grm.on("POST", f"{BASE}/export-current", status=409, json_body={"code": "checks", "title": "A caption runs off"})
    grm.on("POST", f"/api/assets/{D}/export-current", "export_current")
    grm.on(
        "GET",
        f"/api/assets/{D}/export",
        json_body={
            "asset_id": D,
            "export": {
                "id": "e",
                "current": True,
                "ready": True,
                "status": "done",
                "renders": [{"filename": "deck.pdf", "url": "/deck", "status": "done"}],
            },
        },
    )
    grm.on("GET", "/deck", content=b"pdf")
    code, out, err = run("export", D[:8], C, C[:8], "--json", "--out", str(tmp_path))
    assert code == 1 and "caption" in err
    second, first = json.loads(out)
    assert first["error"]["code"] == "checks"
    assert Path(second["files"][0]) == tmp_path / D / "deck.pdf"
    assert Path(second["files"][0]).read_bytes() == b"pdf"
    assert len(grm.called("POST", f"{BASE}/export-current")) == 1


def test_pack_passes_ready_and_editor_options(grm, run):
    grm.on("GET", "/api/meta", "meta")
    world(grm)
    grm.on("POST", f"{SOURCE}/export", "export_started")
    assert run("export", "--pack", V, "--ready", "--editor", "--no-wait")[0] == 0
    assert grm.sent[-1].json == {"ready": True, "editor": True}


def test_share_new_link_only_after_successful_export(grm, run):
    grm.on("GET", "/api/meta", "meta")
    draft(grm)
    grm.on("GET", f"{BASE}/share", json_body={"link": None})
    grm.on("GET", f"{BASE}/export", "asset_export")
    grm.on("POST", f"{BASE}/share", "share")
    assert run("share", C)[0] == 0
    assert [s.path for s in grm.sent if s.method == "POST"] == [f"{BASE}/export-current", f"{BASE}/share"]


def test_share_does_not_publish_failed_render(grm, run):
    grm.on("GET", "/api/meta", "meta")
    draft(grm)
    grm.on("GET", f"{BASE}/share", json_body={"link": None})
    grm.on("GET", f"{BASE}/export", json_body={"export": {"id": "failed", "status": "failed"}})
    assert run("share", C)[0] == 1
    assert not grm.called("POST", f"{BASE}/share")


def test_disabled_link_stays_disabled_until_enabled(grm, run):
    grm.on("GET", "/api/meta", "meta")
    grm.on("GET", BASE, json_body=CLIPS[0])
    grm.on("GET", f"{BASE}/share", json_body={"link": {"url": "https://example.org/s/1", "enabled": False}})
    assert "disabled" in run("share", C)[2]
    assert not any(call.method != "GET" for call in grm.sent)
    grm.on("PATCH", f"{BASE}/share", "share")
    assert run("share", C, "--enable")[0] == 0
    assert grm.sent[-1].json == {"enabled": True}


def test_restore_and_full_id_project_scope(grm, run):
    grm.on("GET", "/api/meta", "meta")
    grm.on("GET", BASE, json_body=CLIPS[0])
    grm.on("POST", f"{BASE}/status", json_body={"status": "review"})
    assert run("restore", C)[0] == 0
    assert grm.sent[-1].json == {"status": "review"}
    grm.on("GET", SOURCE, "video")
    grm.on("GET", f"{SOURCE}/assets", json_body=[])
    assert run("dismiss", C, "--video", V)[0] == 2
    assert len(grm.called("POST", f"{BASE}/status")) == 1


def transcript(grm):
    grm.on("GET", "/api/meta", "meta")
    world(grm)
    words = [{"w": str(n), "t0": n, "t1": n + 0.4} for n in range(12)]
    grm.on("GET", f"{SOURCE}/transcript", json_body={"sentences": LINES, "words": words})


def test_numbered_lines_and_non_destructive_assembly(grm, run):
    transcript(grm)
    code, out, _ = run("transcript", V, "--lines", "--json")
    assert code == 0 and json.loads(out)[2] == {"line": 3, "start": 6, "end": 8.4, "text": "6 7 8"}
    path = f"{SOURCE}/assembly"
    plan = {"pieces": [[0, 2], [9, 11]], "pace": 104, "seconds": 5.2}
    args = ("assemble", V, "--lines", "1,3-4", "--target", "5s", "--allow-pace", "--protect", "4", "--json")
    grm.on("POST", path, json_body=plan)
    grm.on("POST", path, json_body=plan)
    grm.on("POST", path, json_body=CLIPS[0])
    code, out, _ = run(*args, "--dry-run")
    result = json.loads(out)
    assert code == 0 and result["lines"] == [1, 4] and result["difference"] == 0.2 and "asset" not in result
    request = grm.called("POST", path)[0].json
    assert request == {
        "lines": [LINES[0], LINES[2], LINES[3]],
        "title": "",
        "protected": [9],
        "allow_pace": True,
        "target": 5,
        "create": False,
    }
    code, out, _ = run(*args)
    assert code == 0 and json.loads(out)["asset"]["id"] == C
    assert [r.json for r in grm.called("POST", path)] == [request, request, {**request, "create": True}]


@pytest.mark.parametrize(
    "args",
    [
        ["--target", "nan"],
        ["--target", "3h"],
        ["--allow-pace"],
        ["--lines", "2,1"],
        ["--lines", "1-2,2"],
        ["--lines", "1-999999999"],
        ["--lines", "1,4", "--protect", "3", "--target", "20s"],
    ],
)
def test_bad_plan_does_not_write(grm, run, args):
    transcript(grm)
    assert run("assemble", V, *args)[0] == 2
    assert not grm.called("POST", f"{SOURCE}/assembly")


def timeline(grm):
    grm.on("GET", "/api/meta", "meta")
    world(grm)
    clip = {**CLIPS[0], "spec": {"edges": {"out": {"10": 4.1}, "in": {"0": 1.0}}}}
    grm.on("GET", BASE, json_body=clip)
    runs = [
        {"start": 0, "end": 10, "t0": 1, "t1": 4.1},
        {"start": 15, "end": 20, "t0": 15, "t1": 18},
        {"start": 25, "end": 35, "t0": 22, "t1": 24},
    ]
    grm.on("GET", f"{BASE}/preview", json_body={"edit": {"runs": runs}})
    grm.on("PATCH", BASE, json_body={**clip, "version": clip["version"] + 1})


def test_trim_middle_preserves_other_edges(grm, run):
    timeline(grm)
    code, out, _ = run("clip", "trim", C, "--piece", "2", "--in", "1", "--out", "-1", "--json")
    assert code == 0 and json.loads(out)["saved"]
    patch = grm.sent[-1].json
    assert patch["if_version"] == CLIPS[0]["version"]
    assert patch["spec"]["edges"] == {"in": {"0": 1, "15": 15.033}, "out": {"10": 4.1, "20": 17.967}}


def test_outer_edges_and_preview_do_not_write(grm, run):
    timeline(grm)
    code, out, _ = run("clip", "trim", C, "--in", "-1", "--out", "1", "--dry-run", "--json")
    pieces = json.loads(out)["pieces"]
    assert code == 0 and pieces[0]["in"] == 0.967 and pieces[-1]["out"] == 24.033
    assert pieces[1] == {"piece": 2, "in": 15, "out": 18}
    assert not grm.called("PATCH", BASE)


@pytest.mark.parametrize("piece,frames", [(0, 1), (4, 1), (2, -400), (2, 81)])
def test_bad_trim_stops_before_save(grm, run, piece, frames):
    timeline(grm)
    assert run("clip", "trim", C, "--piece", str(piece), "--in", str(frames))[0] == 2
    assert not grm.called("PATCH", BASE)


@pytest.mark.parametrize("command", ["share", "export"])
def test_read_only_token_cannot_reuse_exports(grm, run, command):
    grm.on("GET", "/api/meta", json_body={"api": 4, "scopes": ["read"]})
    code, _, err = run(command, C)
    assert code == 4 and "Export" in err
    assert [r.path for r in grm.sent] == ["/api/meta"]


@pytest.mark.parametrize(
    "command", [["export", C], ["assemble", V], ["clip", "trim", C, "--in", "1"], ["share", C], ["restore", C]]
)
def test_older_server_gets_clear_message_before_writes(grm, run, command):
    grm.on("GET", "/api/meta", json_body={"api": 3, "scopes": ["read", "export"]})
    code, _, err = run(*command)
    assert code == 1 and "API 4" in err and [r.path for r in grm.sent] == ["/api/meta"]


def test_a_batch_scans_the_requested_video_once_before_writing(grm, run):
    grm.on("GET", "/api/meta", "meta")
    world(grm)
    for ident in [C, D]:
        grm.on("POST", f"/api/assets/{ident}/status", json_body={"status": "rejected"})
    code, out, _ = run("dismiss", D[:8], C[:8], C, "--video", V, "--json")
    assert code == 0 and [a["id"] for a in json.loads(out)] == [D, C]
    assert len(grm.called("GET", f"{SOURCE}/assets")) == 1
    assert len(grm.called("POST", f"{BASE}/status")) == 1


def test_nowait_reports_an_immediate_failure(grm, run):
    grm.on("GET", "/api/meta", "meta")
    draft(grm)
    grm.on("GET", f"{BASE}/export", json_body={"export": {"id": "blocked", "status": "failed"}})
    assert run("export", C, "--no-wait")[0] == 1
