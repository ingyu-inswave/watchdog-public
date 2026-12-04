"""팀 콘솔 P5 Task 7 — 팀 머지 큐 bundle 끝점과 자리(이슈 #1161, 하위 설계 4 의 4.2~4.4).

실제 콘솔(`LiveConsole`)에 실행기 토큰으로 올리고 받는다. 잰다:
- 올리기(`POST /api/merge/submissions?…`)가 제출 줄을 만들고 bundle 을 `s<번호>.bundle` 에 둔다.
- 50MB 를 넘는 올리기는 처리기에 닿기 전에 맨 413(뒷그물).
- 제출 bundle 받기는 그 저장소의 머지 실행기만, M bundle 올리기도 머지 실행기만, M bundle 받기는 제출자 실행기만.
- 개인 모드는 새 끝점이 모두 404(옛 사슬 그대로)이고, 지금 있는 `/api/merge`·`/api/merge/<id>` 는 그대로다.
- 끝난 지 7일 지난 제출의 bundle 을 지운다(1분 검사).
- 세션 토큰·쿠키는 실행기 권한이 없다.
"""
import io
import json
import os
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import executor_api
import merge_bundles
import people
import repos
import sesstoken
import team_queue
import tracker
from helpers import LiveConsole

TOKEN = "merge-bundles-shared-token"
HEAD, SRC = "a" * 40, "b" * 40
API = "/api/merge/submissions"
QUERY = f"?repo=r1&base=develop&head={HEAD}&src={SRC}&commits=3&requests=3,5&trigger=schedule"
BUNDLE = b"# v2 git bundle\n" + b"x" * 3000 + b"\n"


@pytest.fixture(autouse=True)
def _bundle_dir(tmp_path, monkeypatch):
    """conftest 의 격리와 겹치게 이 파일도 자리를 임시로 돌린다 — 라이브 `~/.watchdog/merge-bundles` 에 쓰지 않게."""
    monkeypatch.setattr(merge_bundles, "BUNDLE_DIR", str(tmp_path / "bundles"))


def _guard(monkeypatch, lc):
    def _no_proc(*a, **kw):
        raise OSError("merge bundles: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"merge bundles: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()
    lc = LiveConsole()
    _guard(monkeypatch, lc)
    with lc:
        yield lc


@pytest.fixture
def cast(team):
    """제출자 mia, 다른 멤버 bob, 공용(머지) 실행기 hub. 저장소 r1(base develop)."""
    c = tracker.connect()
    try:
        out = {}
        for name, role in (("mia", "member"), ("bob", "member"), ("hub", "admin")):
            uid = people.add(c, name, role=role)
            eid, tok = people.executor_new(c, uid, f"{name}-pc")
            out[name] = {"uid": uid, "eid": eid, "tok": tok}
        c.execute("UPDATE executor SET unattended=1 WHERE id=?", (out["hub"]["eid"],))
        c.commit()
        repos.add(c, "r1", github="o/r1", base="develop")
    finally:
        c.close()
    return out


def _req(lc, method, path, tok=None, body=b"", headers=None):
    h = dict(headers or {})
    if tok:
        h["X-Watchdog-Token"] = tok
    if method == "POST":
        h.setdefault("Content-Type", "application/octet-stream")
    return lc.request(method, path, h, body)


def _json(text):
    return json.loads(text)


def _upload(lc, tok, body=BUNDLE, query=QUERY):
    status, _h, text = _req(lc, "POST", API + query, tok, body)
    return status, _json(text)


def _sub(sid):
    c = tracker.connect()
    try:
        return dict(tracker.sub_get(c, sid))
    finally:
        c.close()


def _files():
    d = merge_bundles.BUNDLE_DIR
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


# ── 올리기 ───────────────────────────────────────────────────────────────────

def test_constants():
    assert merge_bundles.BUNDLE_MAX == 52428800
    assert merge_bundles.KEEP_DAYS == 7
    assert merge_bundles.path_for(4).name == "s4.bundle"
    assert merge_bundles.path_for(4, 2).name == "s4-m2.bundle"
    assert str(merge_bundles.path_for(4).parent) == merge_bundles.BUNDLE_DIR


def test_upload_creates_submission(team, cast):
    mia = cast["mia"]
    status, obj = _upload(team, mia["tok"])
    assert status == 200, obj
    sid = obj["submission"]
    assert obj == {"submission": sid}
    s = _sub(sid)
    assert (s["repo"], s["base"], s["executor"], s["requested_by"], s["trigger"]) == (
        "r1", "develop", mia["eid"], mia["uid"], "schedule")
    assert (s["head_sha"], s["src_origin_sha"], s["commits"], json.loads(s["requests"])) == (HEAD, SRC, 3, [3, 5])
    assert s["state"] == "approved" and s["bundle"] == f"s{sid}.bundle"
    assert merge_bundles.path_for(sid).read_bytes() == BUNDLE
    assert _files() == [f"s{sid}.bundle"]                       # 임시 파일이 남지 않는다

    # 열린 제출이 있으면 409 — 그 번호를 함께 준다. 파일도 줄도 늘지 않는다
    status, obj = _upload(team, mia["tok"], body=b"other")
    assert status == 409 and obj["submission"] == sid
    assert _files() == [f"s{sid}.bundle"]
    assert merge_bundles.path_for(sid).read_bytes() == BUNDLE


def test_upload_without_requests_and_manual(team, cast):
    q = f"?repo=r1&base=develop&head={HEAD}&src={SRC}&commits=0&requests=&trigger=manual"
    status, obj = _upload(team, cast["mia"]["tok"], query=q)
    assert status == 200, obj
    s = _sub(obj["submission"])
    assert json.loads(s["requests"]) == [] and s["trigger"] == "manual" and s["commits"] == 0


@pytest.mark.parametrize("query, code", [
    (QUERY.replace("repo=r1", "repo=nope"), 404),
    (QUERY.replace("base=develop", "base=main"), 400),            # 착지 push 자리를 바꾸지 못한다
    (QUERY.replace(f"head={HEAD}", "head=xyz"), 400),
    (QUERY.replace(f"src={SRC}", "src="), 400),
    (QUERY.replace("commits=3", "commits=-1"), 400),
    (QUERY.replace("requests=3,5", "requests=3;5"), 400),
    (QUERY.replace("trigger=schedule", "trigger=push"), 400),
    (QUERY.replace("&trigger=schedule", ""), 400),
])
def test_upload_rejects_bad_query(team, cast, query, code):
    status, obj = _upload(team, cast["mia"]["tok"], query=query)
    assert status == code and "error" in obj, (status, obj)
    assert _files() == []
    c = tracker.connect()
    try:
        assert tracker.sub_list(c) == []
    finally:
        c.close()


def test_upload_empty_body_400(team, cast):
    status, obj = _upload(team, cast["mia"]["tok"], body=b"")
    assert status == 400 and _files() == []


def test_upload_over_cap_413(team, cast, monkeypatch):
    """본문을 읽지 않고 맨 413 — 처리기(`merge_bundles.handle`)에 닿지 않는다."""
    ran = []
    monkeypatch.setattr(merge_bundles, "handle", lambda *a, **kw: ran.append(1) or (200, {}))
    status, _h, text = _req(team, "POST", API + QUERY, cast["mia"]["tok"],
                            headers={"Content-Length": str(merge_bundles.BUNDLE_MAX + 1)})
    assert status == 413 and "error" in _json(text)
    assert ran == []
    for path in (API + "/1/m?regate=0",):
        status, _h, _t = _req(team, "POST", path, cast["hub"]["tok"],
                              headers={"Content-Length": str(merge_bundles.BUNDLE_MAX + 1)})
        assert status == 413
    assert ran == []


# ── 받기·M ───────────────────────────────────────────────────────────────────

def test_download_only_merge_executor(team, cast):
    sid = _upload(team, cast["mia"]["tok"])[1]["submission"]
    path = f"{API}/{sid}/bundle"
    status, h, text = _req(team, "GET", path, cast["hub"]["tok"])
    assert status == 200 and text.encode() == BUNDLE
    assert h["content-type"] == "application/octet-stream" and h["content-length"] == str(len(BUNDLE))
    for who in ("mia", "bob"):                                     # 제출자도, 남도 아니다
        status, _h, text = _req(team, "GET", path, cast[who]["tok"])
        assert status == 403 and "error" in _json(text), who
    # 저장소에 머지 실행기를 따로 두면 그쪽만
    c = tracker.connect()
    try:
        c.execute("UPDATE repo SET merge_executor=? WHERE key='r1'", (cast["bob"]["eid"],))
        c.commit()
    finally:
        c.close()
    assert _req(team, "GET", path, cast["bob"]["tok"])[0] == 200
    assert _req(team, "GET", path, cast["hub"]["tok"])[0] == 403
    assert _req(team, "GET", f"{API}/{sid + 99}/bundle", cast["bob"]["tok"])[0] == 404
    assert _req(team, "POST", path, cast["bob"]["tok"], b"x")[0] == 405


def test_m_bundle_only_submitter_downloads(team, cast):
    mia, bob, hub = cast["mia"], cast["bob"], cast["hub"]
    sid = _upload(team, mia["tok"])[1]["submission"]
    m = f"{API}/{sid}/m"
    assert _req(team, "POST", m + "?regate=0", mia["tok"], b"M0")[0] == 403     # 올리기는 머지 실행기만
    status, _h, text = _req(team, "POST", m + "?regate=0", hub["tok"], b"M0")
    assert status == 200 and _json(text) == {"submission": sid, "regate": 0}
    assert merge_bundles.path_for(sid, 0).read_bytes() == b"M0"
    assert _req(team, "POST", m, hub["tok"], b"M0")[0] == 400                    # 올리기는 regate 가 있어야
    assert _req(team, "POST", m + "?regate=3", hub["tok"], b"M0")[0] == 400

    status, _h, text = _req(team, "GET", m, mia["tok"])                          # regate 없으면 지금 횟수(F8)
    assert status == 200 and text == "M0"
    assert _req(team, "GET", m + "?regate=0", mia["tok"])[2] == "M0"
    assert _req(team, "GET", m + "?regate=1", mia["tok"])[0] == 404              # 아직 없다
    for who in (bob, hub):
        status, _h, text = _req(team, "GET", m, who["tok"])
        assert status == 403 and "error" in _json(text)


def test_m_bundle_overwritten_while_reserved(team, cast):
    """착지 예약 중엔 재게이트 횟수가 2 에 머문다 — 나중 M 이 `s<n>-m2.bundle` 을 덮고 받기는 지금 것을 낸다(T5a)."""
    mia, hub = cast["mia"], cast["hub"]
    sid = _upload(team, mia["tok"])[1]["submission"]
    c = tracker.connect()
    try:
        tracker.sub_set(c, sid, state="running", m_sha="c" * 40, regate_count=2, reserved=team_queue.RESERVED)
    finally:
        c.close()
    m = f"{API}/{sid}/m"
    assert _req(team, "POST", m + "?regate=2", hub["tok"], b"M-first")[0] == 200
    assert _req(team, "POST", m + "?regate=2", hub["tok"], b"M-second")[0] == 200
    assert _req(team, "GET", m, mia["tok"])[2] == "M-second"
    assert [f for f in _files() if "-m" in f] == [f"s{sid}-m2.bundle"]


def test_m_upload_refused_for_ended_submission(team, cast):
    sid = _upload(team, cast["mia"]["tok"])[1]["submission"]
    c = tracker.connect()
    try:
        tracker.sub_set(c, sid, state="canceled")
    finally:
        c.close()
    assert _req(team, "POST", f"{API}/{sid}/m?regate=0", cast["hub"]["tok"], b"M")[0] == 409
    assert not merge_bundles.path_for(sid, 0).exists()


def test_unknown_subpaths_404(team, cast):
    tok = cast["hub"]["tok"]
    for path in (f"{API}/", f"{API}/1", f"{API}/1/x", f"{API}/abc/bundle", f"{API}/1/bundle/x"):
        status, _h, text = _req(team, "GET", path, tok)
        assert status == 404 and "error" in _json(text), path
    assert _req(team, "GET", API, tok)[0] == 405


# ── 누가 닿나 ─────────────────────────────────────────────────────────────

def test_session_token_cannot_reach_bundle_api(team, cast):
    """세션 토큰은 자기 실행기의 「지금 제출」 요청까지다 — bundle 끝점은 실행기 토큰만. 쿠키도 같다."""
    mia = cast["mia"]
    sid = _upload(team, mia["tok"])[1]["submission"]
    c = tracker.connect()
    try:
        stok = sesstoken.issue(c, work_id=1, issue_id=1, user_id=mia["uid"], executor_id=mia["eid"])
        cookie, csrf = auth.login_start(c, cast["hub"]["uid"], ip="127.0.0.1", ua="t")
    finally:
        c.close()
    cookie_h = {"Cookie": f"{auth.COOKIE}={cookie}", "X-Watchdog-Token": csrf}
    calls = [("POST", API + QUERY.replace("trigger=schedule", "trigger=manual"), b"B"),
             ("GET", f"{API}/{sid}/bundle", b""), ("GET", f"{API}/{sid}/m", b""),
             ("POST", f"{API}/{sid}/m?regate=0", b"M")]
    for method, path, body in calls:
        status, _h, text = _req(team, method, path, stok, body)
        assert status == 401 and "error" in _json(text), (method, path, status)
        status, _h, text = _req(team, method, path, None, body, cookie_h)
        assert status == 401, (method, path, status)
        status, _h, _t = _req(team, method, path, None, body)                   # 아무도 아님
        assert status == 401, (method, path, status)
    assert _files() == [f"s{sid}.bundle"]


def test_handle_requires_executor_principal():
    for p in (auth.ANON, auth.Principal(1, "admin", "cookie"), auth.Principal(1, "member", "session",
                                                                                 executor_id="e1"),
              auth.Principal(1, "member", "executor")):
        assert merge_bundles.handle("GET", API + "/1/bundle", {}, p)[0] == 401


def test_truncated_body_leaves_no_file(team, cast):
    p = auth.Principal(cast["mia"]["uid"], "member", "executor", executor_id=cast["mia"]["eid"])
    q = {k: [v] for k, v in (kv.split("=", 1) for kv in QUERY[1:].split("&"))}
    status, obj = merge_bundles.handle("POST", API, q, p, body=io.BytesIO(b"short"), length=100)
    assert status == 400 and _files() == []
    c = tracker.connect()
    try:
        assert tracker.sub_list(c) == []
    finally:
        c.close()


# ── 개인 모드 ────────────────────────────────────────────────────────────────

def test_personal_mode_404(monkeypatch):
    """개인 모드는 새 끝점을 이 모듈로 보내지 않는다 — 옛 사슬의 404. 지금 있는 `/api/merge`·`/api/merge/<id>` 는
    그대로다(`bin/merge-status`)."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    ran = []
    monkeypatch.setattr(merge_bundles, "handle", lambda *a, **kw: ran.append(1) or (200, {}))
    tracker.connect().close()
    lc = LiveConsole()
    _guard(monkeypatch, lc)
    with lc:
        for method, path in (("POST", API + QUERY), ("GET", f"{API}/1/bundle"), ("GET", f"{API}/1/m"),
                             ("POST", f"{API}/1/m?regate=0"), ("GET", API)):
            status, _h, _t = _req(lc, method, path, TOKEN, b"B" if method == "POST" else b"")
            assert status == 404, (method, path, status)
        status, _h, text = _req(lc, "GET", "/api/merge", TOKEN)
        assert status == 200 and isinstance(_json(text), (dict, list))
        assert _req(lc, "GET", "/api/merge/1", TOKEN)[0] == 404             # 없는 요청 — 지금 그대로
    assert ran == [] and _files() == []


# ── 정리 ─────────────────────────────────────────────────────────────────────

def _put(name, data=b"B"):
    os.makedirs(merge_bundles.BUNDLE_DIR, exist_ok=True)
    with open(os.path.join(merge_bundles.BUNDLE_DIR, name), "wb") as f:
        f.write(data)


def _row(c, state, updated):
    sid = tracker.sub_insert(c, repo="r1", base="develop", requested_by=1, executor="e", trigger="manual",
                             head_sha=HEAD, src_origin_sha=SRC, commits=1, requests=[], bundle="", state=state)
    c.execute("UPDATE merge_submission SET updated=? WHERE id=?", (updated, sid))
    c.commit()
    return sid


def test_prune_after_7_days_of_end_state(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    now = "2026-10-20T12:00:00"
    old, fresh = "2026-10-13T11:59:59", "2026-10-13T12:00:01"      # 7일 넘음 / 7일 안
    c = tracker.connect()
    try:
        gone = [_row(c, st, old) for st in ("landed", "failed", "canceled")]
        kept = [_row(c, "landed", fresh), _row(c, "running", old), _row(c, "approved", old), _row(c, "waiting", old)]
        for sid in gone + kept:
            _put(f"s{sid}.bundle")
            _put(f"s{sid}-m0.bundle")
            _put(f"s{sid}-m2.bundle")
        _put("s999.bundle")                                         # 줄이 없는 파일은 건드리지 않는다
        _put("notes.txt")
        _put(".upload-stale.tmp")
        _put(".upload-live.tmp")
        stale = time.mktime(time.strptime(old, "%Y-%m-%dT%H:%M:%S"))
        os.utime(os.path.join(merge_bundles.BUNDLE_DIR, ".upload-stale.tmp"), (stale, stale))
        live = time.mktime(time.strptime(fresh, "%Y-%m-%dT%H:%M:%S"))
        os.utime(os.path.join(merge_bundles.BUNDLE_DIR, ".upload-live.tmp"), (live, live))

        assert merge_bundles.prune(c, now=now) == 3 * 3 + 1
        left = set(_files())
        for sid in gone:
            assert not any(f.startswith(f"s{sid}.") or f.startswith(f"s{sid}-") for f in left), sid
        for sid in kept:
            assert {f"s{sid}.bundle", f"s{sid}-m0.bundle", f"s{sid}-m2.bundle"} <= left, sid
        assert {"s999.bundle", "notes.txt", ".upload-live.tmp"} <= left and ".upload-stale.tmp" not in left
        assert merge_bundles.prune(c, now=now) == 0                  # 두 번째는 지울 것이 없다
    finally:
        c.close()


def test_prune_without_dir_is_zero():
    c = tracker.connect()
    try:
        assert not os.path.exists(merge_bundles.BUNDLE_DIR)
        assert merge_bundles.prune(c) == 0
    finally:
        c.close()


def test_sweep_prunes_bundles(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    seen = []
    monkeypatch.setattr(merge_bundles, "prune", lambda conn, now=None: seen.append(now) or 0)
    c = tracker.connect()
    try:
        executor_api.sweep(c, now="2026-10-20T12:00:00")
    finally:
        c.close()
    assert seen == ["2026-10-20T12:00:00"]


def test_open_submissions_endpoint_is_merge_executor_only(cast, team):
    """`GET /api/merge/submissions/open?repo=` — 그 저장소의 머지 실행기에게 열린 제출 번호만(4.3 팀 ref 정리의 재료).
    남의 실행기는 403, POST 는 405."""
    c = tracker.connect()
    try:
        args = dict(executor_id=cast["mia"]["eid"], user_id=cast["mia"]["uid"], repo="r1", base="develop",
                    head_sha="a" * 40, src_origin_sha="b" * 40, commits=1, requests=[], trigger="manual",
                    bundle_name="")
        done = team_queue.receive(c, **args)
        tracker.sub_set(c, done, state="failed")
        live = team_queue.receive(c, **args)
    finally:
        c.close()
    path = f"{merge_bundles.OPEN_API}?repo=r1"
    status, _h, body = _req(team, "GET", path, cast["hub"]["tok"])
    assert status == 200 and json.loads(body) == {"open": [live]}
    assert _req(team, "GET", path, cast["mia"]["tok"])[0] == 403
    assert _req(team, "POST", path, cast["hub"]["tok"])[0] == 405
