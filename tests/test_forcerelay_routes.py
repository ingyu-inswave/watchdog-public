"""새 세션으로 넘어가기(이슈 #20300) — 라우트 셋·미리 보기·인계문 받기·재기동 복구·5분 점검(작업 5)."""
import inspect
import json

import pytest

import console
import forcerelay
import sessionchat
import tick
import tracker
from helpers import LiveConsole
from test_sessionchat_routes import _get, _multipart, _post

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, "aaaaaaaa")
    return iid


def _reg(sid=SID_A, status="idle", sock="/s/a"):
    return {"sid": sid, "bg": sid[:8], "pid": 11, "proc_start": "1", "status": status, "sock": sock, "cwd": "/w",
            "status_at": 0, "started_at": 0, "waiting_for": "", "kind": "", "spare": False, "name": ""}


# ── 라우트 표 ─────────────────────────────────────────────────────────────

def test_route_is_field_auth_multipart():
    r = console.POST_ROUTES.resolve("POST", "/issues/7/relay-now")
    assert r is not None and (r.auth, r.body, r.resp, r.name) == ("field", "multipart", "json", "/issues/<id>/relay-now")
    assert r.handler == "_post_relay_now"
    assert console.POST_ROUTES.resolve("POST", "/issues/7/relay-nowx") is None
    assert not console.is_relay_now("/issues/７/relay-now") and not console.is_relay_now("/issues/7/relay-now/")
    assert console.post_max_bytes("/issues/7/relay-now") == console.SESSIONCHAT_MAX_POST_BYTES


def test_parse_issue_path_get_pieces():
    assert console.parse_issue_path("/issues/7/relay-now/preview") == (7, "relay-now/preview")
    assert console.parse_issue_path("/issues/7/relay-now/brief") == (7, "relay-now/brief")
    assert console.parse_issue_path("/issues/7/relay-now/other") == (None, "")
    assert console.parse_issue_path("/issues/7/relay-now") == (None, "")      # POST 는 술어 라우트 몫


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def test_post_without_token_is_403(live, conn, monkeypatch):
    iid = _issue(conn)
    monkeypatch.setattr(forcerelay, "handle_post", lambda *a, **kw: pytest.fail("토큰 없이 넘겼다"))
    body, ctype = _multipart({"text": "글"}, [])
    with LiveConsole() as c:
        code, headers, raw = _post(c.base, f"/issues/{iid}/relay-now", body, ctype)
    assert code == 403 and json.loads(raw) == {"error": "토큰 불일치"}
    assert headers["Content-Type"].startswith("application/json")


def test_post_not_multipart_is_400(live, conn):
    iid = _issue(conn)
    with LiveConsole() as c:
        code, _h, raw = _post(c.base, f"/issues/{iid}/relay-now", b"token=tok", "application/x-www-form-urlencoded")
    assert code == 400 and "multipart" in json.loads(raw)["error"]


def test_post_reaches_handle_post(live, conn, monkeypatch):
    iid = _issue(conn)
    got = []

    def fake(i, fields, files):
        got.append((i, fields["text"][0], fields["confirm_state"][0], [f["filename"] for f in files]))
        return 202, {"ok": 1, "id": 5, "n_new": 2}
    monkeypatch.setattr(forcerelay, "handle_post", fake)
    body, ctype = _multipart({"token": "tok", "text": "첫 글", "confirm_state": "idle"},
                             [("img", "a.png", b"x"), ("other", "b.png", b"y")])
    with LiveConsole() as c:
        code, headers, raw = _post(c.base, f"/issues/{iid}/relay-now", body, ctype, accept_json=False)
    assert (code, json.loads(raw)) == (202, {"ok": 1, "id": 5, "n_new": 2})
    assert got == [(iid, "첫 글", "idle", ["a.png"])]
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["Cache-Control"] == "no-store"


def test_get_routes_answer_json(live, conn, monkeypatch):
    iid = _issue(conn)
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([_reg()], ""))
    monkeypatch.setattr(forcerelay, "_git", lambda cwd, args: "")
    with LiveConsole() as c:
        code, headers, raw = _get(c.base, f"/issues/{iid}/relay-now/preview")
        code2, _h, raw2 = _get(c.base, f"/issues/{iid}/relay-now/brief?sid8=bbbbbbbb")
        code3, _h, _r = _post(c.base, f"/issues/{iid}/relay-now/preview", b"token=tok",
                              "application/x-www-form-urlencoded")
    obj = json.loads(raw)
    assert code == 200 and obj["ok"] == 1 and obj["n_old"] == 1 and obj["n_new"] == 2
    assert headers["Content-Type"].startswith("application/json") and headers["Cache-Control"] == "no-store"
    assert code2 == 404 and json.loads(raw2)["error"]
    assert code3 == 404


def test_preview_registry_unreadable_is_503(live, conn, monkeypatch):
    iid = _issue(conn)
    monkeypatch.setattr(console, "_registry_or_none", lambda: (None, "깨졌다"))
    with LiveConsole() as c:
        code, _h, raw = _get(c.base, f"/issues/{iid}/relay-now/preview")
    assert code == 503 and "깨졌다" in json.loads(raw)["error"]


# ── 미리 보기·인계문 ─────────────────────────────────────────────────────

def test_preview_writes_nothing(conn):
    iid = _issue(conn)
    tracker.add_log(conn, iid, "기록 한 줄")
    before = conn.total_changes
    deps = forcerelay.Deps(registry=lambda: [_reg(status="busy")], git=lambda cwd, args: " M a.py\n" if "status" in args
                           else "main\n", tail=lambda path: [], path_for=lambda sid: "")
    code, obj = forcerelay.preview(conn, iid, deps=deps)
    assert code == 200 and len(obj["parts"]) == 8 and obj["len"] == len(obj["text"])
    assert (obj["n_old"], obj["n_new"], obj["busy"], obj["state"], obj["sec"]) == (1, 2, True, "busy", False)
    assert (obj["cwd"], obj["dirty"]) == ("/w", 1) and obj["model"]
    assert obj["text"].startswith(f"# #{iid} 강제 이어달리기")
    other = tracker.connect()
    try:
        assert other.total_changes == 0
    finally:
        other.close()
    assert conn.total_changes == before
    assert tracker.relay_row(conn, iid) is None


def test_preview_tells_an_api_session_apart(conn):
    iid = _issue(conn)
    deps = forcerelay.Deps(registry=lambda: [_reg()], git=lambda cwd, args: " M a.py\n" if "status" in args else "main\n", tail=lambda path: [],
                           path_for=lambda sid: "")
    got = forcerelay.preview(conn, iid, deps=deps)[1]
    assert (got["box"], got["dirty"]) == ("", 1)
    bg = _reg()["bg"]
    conn.execute("INSERT OR REPLACE INTO bg_launch(bg_id,at,via,driver) VALUES(?,?,'x','api')", (bg, tracker._now()))
    conn.commit()
    got = forcerelay.preview(conn, iid, deps=deps)[1]
    assert (got["box"], got["dirty"]) == (f"api/{bg}/", 0)


def test_preview_and_brief_fill_the_place_holders(conn):
    """보기 글(확인 칸 「전문 보기」·이음매 「인계문 보기」)은 위치 자리표시를 채워 낸다 — `{wd_bin}` 꼴이 보이지 않는다(최종 리뷰
    Minor C). 사람 글의 겹중괄호는 글자 그대로(홑중괄호) 보인다. 적어 둔 인계문(`brief`)은 채우지 않은 채 둔다."""
    import prompt_pieces
    iid = _issue(conn)
    deps = forcerelay.Deps(registry=lambda: [_reg()], git=lambda cwd, args: "", tail=lambda path: [],
                           path_for=lambda sid: f"/p/{sid}.jsonl")
    raw, _parts = forcerelay.build_brief(forcerelay.gather(conn, iid, {**_reg(), "busy": False}, tail=deps.tail,
                                                           path_for=deps.path_for, git=deps.git), first_msg=False)
    assert "{wd_bin}" in raw                                       # 재료에 자리표시가 있다(시험이 빈 것을 재지 않게)
    code, obj = forcerelay.preview(conn, iid, deps=deps)
    assert code == 200 and "{wd_" not in obj["text"] and obj["len"] == len(obj["text"])
    assert prompt_pieces.paths()["wd_bin"] in obj["text"]
    rid = tracker.relay_begin(conn, iid, {"old_bg": "aaaaaaaa"})
    body = "더 읽기: {wd_bin}/session-tail x · 사람 글 " + prompt_pieces.protect("{wd_dir}")
    tracker.relay_set(conn, rid, "done", new_bg="bbbbbbbb", brief=body, brief_len=len(body), sec=False)
    code, obj = forcerelay.brief_of(conn, iid, "bbbbbbbb")
    assert code == 200 and "{wd_bin}" not in obj["text"] and obj["text"].endswith("사람 글 {wd_dir}")
    assert tracker.relay_row(conn, iid)["d"]["brief"] == body


def test_preview_model_line_drops_the_default_effort(conn, monkeypatch):
    """effort 의 `-` 는 「effort 기본」 자리 값이다(defaults.SESSION_EFFORT_OPTIONS) — 모델 줄에 `-` 를 붙이지 않는다(리뷰 1회차 Important 1)."""
    import issues
    iid = _issue(conn)
    deps = forcerelay.Deps(registry=lambda: [_reg()], git=lambda cwd, args: "", tail=lambda path: [], path_for=lambda sid: "")
    for eff, want in (("-", "Opus"), ("", "Opus"), ("high", "Opus high")):
        monkeypatch.setattr(issues, "manual_launch_opts", lambda c, i, row=None, eff=eff, **k: {"model": "opus", "effort": eff})
        code, obj = forcerelay.preview(conn, iid, deps=deps)
        assert code == 200 and obj["model"] == want


def test_preview_without_live_session_is_409_none(conn):
    iid = _issue(conn)
    code, obj = forcerelay.preview(conn, iid, deps=forcerelay.Deps(registry=lambda: []))
    assert code == 409 and obj["code"] == "none"
    assert forcerelay.preview(conn, 9999, deps=forcerelay.Deps(registry=lambda: []))[0] == 404


def test_brief_of_finds_done_row(conn):
    iid = _issue(conn)
    rid = tracker.relay_begin(conn, iid, {"old_bg": "aaaaaaaa"})
    tracker.relay_set(conn, rid, "done", new_bg="bbbbbbbb", brief="인계문 전문", brief_len=6, sec=False)
    code, obj = forcerelay.brief_of(conn, iid, "bbbbbbbb")
    assert (code, obj) == (200, {"ok": 1, "text": "인계문 전문", "len": 6, "sec": False})
    assert forcerelay.brief_of(conn, iid, "cccccccc")[0] == 404
    assert forcerelay.brief_of(conn, iid, "../x")[0] == 400
    assert forcerelay.brief_of(conn, iid, "")[0] == 400


# ── 재기동 복구·5분 점검 ─────────────────────────────────────────────────

def test_main_recovers_before_queue():
    src = inspect.getsource(console.main)
    assert src.index("_temp_recover()") < src.index("_relay_recover()") < src.index("_local_queue()")


def test_relay_recover_lowers_active_row(conn, monkeypatch):
    iid = _issue(conn)
    rid = tracker.relay_begin(conn, iid, {"old_bg": "aaaaaaaa", "old_sid": SID_A})
    tracker.relay_set(conn, rid, "launching")
    monkeypatch.setattr(forcerelay.sessguard, "registry_rows", lambda *a, **kw: [])
    assert console._relay_recover() == 1
    r = tracker.relay_by_id(conn, rid)
    assert (r["state"], r["d"]["fail"], r["d"]["why"]) == ("failed", "launch", forcerelay.RECOVER_WHY)


def test_console_registers_force_relay_handler():
    import work
    assert work._HANDLERS.get(forcerelay.KIND) is forcerelay.run_job
    assert "import forcerelay" in inspect.getsource(console)


def test_tick_delivers_orphans_only(conn, monkeypatch, tmp_path):
    """5분 점검은 받아 둔 글만 넘긴다 — 넘기는 중인 이슈의 행은 건너뛰고 relay 행은 건드리지 않는다."""
    busy = _issue(conn)
    tracker.add_session(conn, busy, "lbl", SID_B, "bbbbbbbb")
    rid = tracker.relay_begin(conn, busy, {"old_bg": "aaaaaaaa"})
    tracker.relay_set(conn, rid, "launching")
    held = tracker.park_chat(conn, busy, sessionchat.new_mid(), "넘기는 중 글", [], kind="gap")
    idle = tracker.create(conn, "다른 판", size="M")
    tracker.add_session(conn, idle, "lbl", SID_B, "bbbbbbbb")
    orphan = tracker.park_chat(conn, idle, sessionchat.new_mid(), "남은 글", [], kind="gap")
    posts, sock = [], tmp_path / "b.sock"
    sock.write_text("")
    monkeypatch.setattr(forcerelay.sessguard, "registry_rows", lambda *a, **kw: [_reg(SID_B, sock=str(sock))])
    monkeypatch.setattr(forcerelay.dispatch, "post_chat", lambda s, b: posts.append(s))
    assert tick.deliver_parked() == 1
    assert posts == [str(sock)]
    rows = {r["id"]: r["state"] for r in conn.execute("SELECT id, state FROM issue_session_chat")}
    assert (rows[held], rows[orphan]) == ("held", "sent")
    assert tracker.relay_by_id(conn, rid)["state"] == "launching"
    assert "deliver_parked()" in inspect.getsource(tick.main)
