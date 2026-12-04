"""팀 콘솔 P5 Task 15 — `/merge` 두 칸(기능 최소)과 상태 JSON(이슈 #1161, 하위 설계 4 의 8.3).

개인 모드 `/merge` 는 바이트가 같아야 한다. 사본 콘솔에서 뜬 Task 0 골든(`fixtures/merge_page_personal.html`)은
사이트·플러그인·DB 글자가 섞여 pytest 가 다시 못 만든다 — 이 파일은 빈 tracker·고정 시각으로 테스트 안에서 뜬
골든(`fixtures/merge_page_personal_unit.html`)과 대조한다(preflight F13). 다시 뜨는 것은 최후 수단이다:

    MERGE_PAGE_GOLDEN_WRITE=1 python3 -m pytest tests/test_merge_page_team.py -q -p no:cacheprovider \\
        -k test_personal_merge_page_matches_golden
"""
import datetime as _dt
import os
import pathlib
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import console
import merge_queue
import merge_worker
from helpers import LiveConsole
from merge_page_normalize import normalize

UNIT_GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "merge_page_personal_unit.html"
SHARED = "merge-page-team-shared-token"


class _Frozen(_dt.datetime):
    """고정 시각 — 토요일 10:00. 주말이라 근무 창 판정이 휴일 스크립트(subprocess)를 안 부른다."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 10, 17, 10, 0, 0)


def _freeze(monkeypatch):
    monkeypatch.setattr(merge_queue, "_dt", types.SimpleNamespace(
        datetime=_Frozen, date=_dt.date, timedelta=_dt.timedelta, time=_dt.time))


# 플러그인이 셸에 얹는 `ui` 의 표 — 메뉴·바로가기(`ui.add_menu_items`·`add_ext_links` 가 고치는 것 전부)와 전 화면
# 스크립트(`ui.add_page_script`).
_PLUGIN_SHELL_TABLES = ("SUBNAV", "GROUP", "HOTKEY_DEFAULTS", "EXT_LINKS", "EXT_HOTKEY_DEFAULTS", "_HK",
                        "PAGE_SCRIPT_URLS")


def _pin_plugin_free_shell(monkeypatch):
    """셸(내비·전 화면 스크립트)을 플러그인 없는 것으로 고정한다(룰링 T17a). 레인마다 켜는 플러그인이 달라(관제소
    레인은 프로젝트 플러그인을 끈다) 셸이 갈리면 골든이 레인을 따라 진다 — 「핵심 테스트는 플러그인을 켰든 껐든 같은
    결과」. 핵심 파일은 프로젝트 플러그인을 가리키지 못하므로(`test_layer_boundary`) 「모두 켠 셸」이 아니라 플러그인이
    하나도 안 얹힌 `ui.py` 를 새로 실행한 표로 고정한다. 페이지 본문은 그대로 잰다."""
    import copy
    import importlib.util
    import ui
    spec = importlib.util.spec_from_file_location("_ui_plugin_free", ui.__file__)
    pristine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pristine)
    for name in _PLUGIN_SHELL_TABLES:
        monkeypatch.setattr(ui, name, copy.deepcopy(getattr(pristine, name)))


def _personal_page(monkeypatch):
    _pin_plugin_free_shell(monkeypatch)
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)
    _freeze(monkeypatch)
    with LiveConsole() as lc:
        status, body = lc.get("/merge")
    assert status == 200
    return normalize(body)


def test_personal_merge_page_matches_golden(monkeypatch):
    """개인 모드 `/merge`(빈 tracker, 고정 시각)는 골든과 바이트가 같다 — 팀 모드 갈래가 개인 화면을 건드리지 않는다."""
    got = _personal_page(monkeypatch)
    if os.environ.get("MERGE_PAGE_GOLDEN_WRITE") == "1":
        UNIT_GOLDEN.write_text(got, encoding="utf-8")
        pytest.skip(f"골든을 새로 떴다: {UNIT_GOLDEN} ({len(got)}자)")
    assert got == UNIT_GOLDEN.read_text(encoding="utf-8")
    assert normalize(got) == got                         # 정규화는 고정점 — 두 번 걸어도 같다


def test_normalize_hides_site_values():
    """사이트마다 갈리는 바로가기 주소와 머지 띠의 서버 시각은 골든에 안 박힌다(#2110) — 이름·단축키는 남는다."""
    def page(url, now):
        return (f'<a class="ditem sub" href="{url}" target="_blank" rel="noopener" data-hk="j">빌드 실행 서비스</a>'
                f'<a class="ditem sub tfold" href="{url}/ledger" target="_blank" rel="noopener">사이트 대장</a>'
                f'<a class="ditem sub" href="/todos" data-hk="3">할 일</a>'
                f'<div class="mp-slot" data-mpnow="{now}" data-mpel="{now}.5"></div>')
    a = normalize(page("http://192.0.2.143:8095", 1792198800))
    b = normalize(page("https://esqdev.example.kr/team", 1795997119))
    assert a == b
    assert 'data-hk="j">빌드 실행 서비스' in a and 'href="/todos"' in a   # 콘솔 안 주소는 가리지 않는다
    assert normalize(a) == a


# ── 팀 모드 ─────────────────────────────────────────────────────────────────

import html as _html  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import urllib.parse  # noqa: E402

import auth  # noqa: E402
import people  # noqa: E402
import repos  # noqa: E402
import team_queue  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402

FORM_CT = "application/x-www-form-urlencoded"
MANIFEST = """\
schema = 1

[repo]
base = "develop"

[gate]
cmd = ["bin/t"]
marks = ["개인 게이트 : 초록"]

[submit]
gate = ["bin/submit-gate"]
marks = ["판정 : 초록"]
timeout = 4000
"""
# 하위 설계 4 의 8.3 의 여덟 단계(브리프 글자 그대로)
EIGHT = ("prepare_wait", "gating", "gate_wait_slot", "submitter_offline", "land_wait", "regate", "reserved", "held")


@pytest.fixture
def notes(monkeypatch):
    """팀 큐 알림(`team_queue._notify`)을 부른 기록 — 진짜 발송은 하지 않는다."""
    calls = []
    monkeypatch.setattr(team_queue, "_notify",
                        lambda conn, event, sub, **kw: calls.append({"event": event, "sub": sub, **kw}))
    return calls


@pytest.fixture
def tc(monkeypatch, notes):
    """팀 모드 실제 콘솔 + 세계: 관리자 ada(실행기 ada-pc), 멤버 mia(mia-pc)·bob(bob-pc), 공용 머지 실행기 hub,
    저장소 r1. 자식 프로세스·바깥 연결은 막는다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS))
    monkeypatch.setattr(work, "_HANDLERS", dict(work._HANDLERS))
    monkeypatch.setattr(work, "_UNCERTAIN", dict(work._UNCERTAIN))
    team_queue.register_records()
    _freeze(monkeypatch)

    def _no_proc(*a, **kw):
        raise OSError("merge page team: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"merge page team: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    c = tracker.connect()
    try:
        w = {}
        for login, role in (("ada", "admin"), ("mia", "member"), ("bob", "member")):
            uid = people.add(c, login, role=role)
            c.execute("UPDATE user SET github_login=? WHERE id=?", (f"{login}-gh", uid))
            eid = people.executor_new(c, uid, f"{login}-pc")[0]
            people.set_default_executor(c, uid, eid)
            cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
            w[login] = {"uid": uid, "ex": eid, "cookie": {"Cookie": f"{auth.COOKIE}={cookie}"}, "csrf": csrf}
        hub_uid = people.add(c, "hubby", role="admin")
        hub = people.executor_new(c, hub_uid, "hub")[0]
        c.execute("UPDATE executor SET unattended=1 WHERE id=?", (hub,))
        c.execute("UPDATE executor SET hello=? WHERE id=?", (json.dumps({"docker": True}), w["mia"]["ex"]))
        c.commit()
        repos.add(c, "r1", github="o/r1", base="develop")
        for eid in (w["ada"]["ex"], w["mia"]["ex"], w["bob"]["ex"], hub):
            repos.bind(c, "r1", eid, "/w/r1")
            repos.store_probe(c, eid, "r1", {"sha": "1" * 40, "text": MANIFEST})
        w["hub"] = hub
        w["iid"] = tracker.create(c, "요청 이슈", size="S")
    finally:
        c.close()
    with lc:
        w["lc"] = lc
        yield w


def _as(w, who, *, form=False):
    """`who` 로 로그인한 요청 머리 — 기본은 헤더 토큰(CSRF), `form=True` 면 쿠키만(토큰은 폼에 싣는다)."""
    h = dict(w[who]["cookie"])
    if not form:
        h["X-Watchdog-Token"] = w[who]["csrf"]
    return h


def _get(w, who, path):
    status, _h, body = w["lc"].request("GET", path, _as(w, who))
    return status, body


def _post(w, who, path, fields=None, *, form_token=True):
    data = dict(fields or {})
    if form_token:
        data["token"] = w[who]["csrf"]
    status, h, body = w["lc"].request("POST", path, {**_as(w, who, form=True), "Content-Type": FORM_CT},
                                      urllib.parse.urlencode(data).encode())
    return status, h.get("location", ""), body


def _db():
    return tracker.connect()


def _sub(c, w, who, *, state="approved", **cols):
    sid = tracker.sub_insert(c, repo="r1", base="develop", requested_by=w[who]["uid"], executor=w[who]["ex"],
                             trigger="manual", head_sha="a" * 40, src_origin_sha="b" * 40, commits=3,
                             requests=[], bundle="s.bundle", state=state)
    if cols:
        tracker.sub_set(c, sid, **cols)
    return sid


def _merged_request(c, w, who, branch, sha="abc1234"):
    rid = tracker.merge_req_create(c, w["iid"], branch, "초록", repo="r1", executor=w[who]["ex"],
                                   requested_by=w[who]["uid"])
    tracker.merge_req_mark(c, rid, "merged", f"{sha} — 머지")
    return rid


def _forms(body):
    """화면의 폼 — (action, {숨은 칸}) 목록."""
    out = []
    for m in re.finditer(r'<form action="([^"]+)"[^>]*>(.*?)</form>', body, re.S):
        fields = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', m.group(2)))
        out.append((_html.unescape(m.group(1)), {k: _html.unescape(v) for k, v in fields.items()}))
    return out


def test_stage_keys_cover_eight():
    """단계 키는 하위 설계 4 의 8.3 의 여덟이고, 단계 판정이 여덟을 모두 낸다(빠진 단계·남는 단계 없음)."""
    assert tuple(merge_queue.TEAM_STAGES) == EIGHT
    base = {"state": "running", "m_sha": "c" * 40, "gated_at": None, "held_by": None, "reserved": 0,
            "regate_count": 0}
    cases = {
        "prepare_wait": ({**base, "state": "approved", "m_sha": None}, None, True),
        "gating": (base, {"kind": "gate", "state": "started"}, True),
        "gate_wait_slot": (base, {"kind": "gate", "state": "queued"}, True),
        "submitter_offline": (base, {"kind": "gate", "state": "queued"}, False),
        "land_wait": ({**base, "gated_at": "2026-10-20T09:00:00"}, None, True),
        "regate": ({**base, "regate_count": 1}, {"kind": "gate", "state": "started"}, True),
        "reserved": ({**base, "regate_count": 2, "reserved": 1}, {"kind": "gate", "state": "started"}, True),
        "held": ({**base, "held_by": 1, "gated_at": "2026-10-20T09:00:00"}, None, True),
    }
    got = {key: merge_queue.submission_stage(sub, wrow, online) for key, (sub, wrow, online) in cases.items()}
    assert got == {k: k for k in cases}
    assert set(got.values()) == set(EIGHT)
    # 승인 대기(손 승인을 기다림)도 준비 전이다 — 여덟 밖의 키를 내지 않는다
    assert merge_queue.submission_stage({**base, "state": "waiting", "m_sha": None}, None, True) == "prepare_wait"


def test_team_state_json_shape(tc):
    w = tc
    c = _db()
    try:
        _merged_request(c, w, "mia", "feat/a")
        rid = tracker.merge_req_create(c, w["iid"], "feat/b", "초록", repo="r1", executor=w["mia"]["ex"],
                                       requested_by=w["mia"]["uid"])
        _merged_request(c, w, "bob", "feat/c")
        s1 = _sub(c, w, "bob", state="running", m_sha="c" * 40, gated_at="2026-10-20T09:00:00")
        s2 = _sub(c, w, "mia", state="waiting")
        c.execute("UPDATE merge_submission SET state='landed', updated=? WHERE id=?",   # 화면 시각(고정)의 오늘
                  ("2026-10-17T09:00:00", _sub(c, w, "ada")))
        c.commit()
    finally:
        c.close()
    status, body = _get(w, "mia", "/api/merge/state")
    assert status == 200, body[:300]
    doc = json.loads(body)
    assert set(doc) == {"mine", "team", "others"}
    mine = doc["mine"]
    assert [(m["executor"], m["repo"]) for m in mine] == [(w["mia"]["ex"], "r1")]
    m = mine[0]
    assert {"executor", "repo", "ahead", "requests", "next_submit", "halted", "docker_ok", "queue"} <= set(m)
    assert m["ahead"] == 1 and m["requests"] == [rid - 1] and m["halted"] is False and m["docker_ok"] is True
    assert [q["id"] for q in m["queue"]] == [rid, rid - 1]                 # 그 실행기·저장소 요청(번호 내림차순)
    assert m["next_submit"] == "2026-10-19T07:30:00"                       # 팀 기본 시각(토 10:00 → 월 07:30)
    (team,) = doc["team"]
    assert {"repo", "merge_executor", "landed_today", "submissions"} <= set(team)
    assert team["repo"] == "r1" and team["landed_today"] == 1
    assert {"name", "state", "last_beat", "uncertain"} <= set(team["merge_executor"])
    assert team["merge_executor"]["name"] == "hub" and team["merge_executor"]["uncertain"] is None
    subs = {s["id"]: s for s in team["submissions"]}
    assert set(subs) == {s1, s2}
    for s in subs.values():
        assert {"id", "by", "github", "commits", "stage", "regate_count", "reserved", "held"} <= set(s)
        assert s["stage"] in EIGHT
    assert subs[s1]["by"] == "bob" and subs[s1]["github"] == "bob-gh" and subs[s1]["stage"] == "land_wait"
    assert subs[s2]["stage"] == "prepare_wait" and subs[s2]["held"] is False
    others = {o["user"]: o for o in doc["others"]}
    assert {"ada", "bob"} <= set(others) and "mia" not in others
    for o in others.values():
        assert set(o) >= {"user", "ahead", "next_submit", "halted"}
    assert others["bob"]["ahead"] == 1 and others["bob"]["halted"] is False


def test_api_state_is_team_only(monkeypatch):
    """개인 모드는 새 끝점이 없다(옛 `/api/merge/<id>` 갈래의 404 그대로)."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)
    with LiveConsole() as lc:
        status, _h, _b = lc.request("GET", "/api/merge/state", {"X-Watchdog-Token": SHARED})
    assert status == 404


def test_team_page_two_sections(tc):
    w = tc
    c = _db()
    try:
        _merged_request(c, w, "mia", "feat/a")
        s1 = _sub(c, w, "bob", state="running", m_sha="c" * 40, gated_at="2026-10-20T09:00:00")
    finally:
        c.close()
    status, body = _get(w, "mia", "/merge")
    assert status == 200
    mine_at, team_at = body.find('card-title">내 개인 큐<'), body.find('card-title">팀 큐<')
    assert 0 < mine_at < team_at, (mine_at, team_at)
    assert "mia-pc" in body and f"제출 #{s1}" in body and "착지 대기" in body and "bob-gh" in body
    assert "머지 실행기 hub" in body and "오늘 착지 0회" in body
    actions = [a for a, _f in _forms(body)]
    assert any(a.startswith("/merge/submit") for a in actions), actions        # 「지금 제출」
    # 남의 개인 큐는 사람마다 한 줄 요약 — 그 칸이 있고 bob 의 줄이 그 칸 안에 있다
    others_at = body.find('card-title">남의 개인 큐<')
    assert others_at > team_at, others_at
    assert re.search(r'<span class="mq-sl">bob · 안 올린 머지 \d+개', body[others_at:]), body[others_at:others_at + 600]


def test_member_sees_no_team_halt_button(tc):
    w = tc
    c = _db()
    try:
        _sub(c, w, "bob", state="running", m_sha="c" * 40, gated_at="2026-10-20T09:00:00")
    finally:
        c.close()
    _s, mia_page = _get(w, "mia", "/merge")
    _s, ada_page = _get(w, "ada", "/merge")
    mia_actions = [a for a, _f in _forms(mia_page)]
    ada_actions = [a for a, _f in _forms(ada_page)]
    team_ops = ("/merge/team/", "/hold", "/unhold")
    assert not [a for a in mia_actions if a.startswith("/merge/team/") or a.endswith(team_ops[1:])], mia_actions
    assert "/merge/team/r1/halt" in ada_actions
    assert any(a.endswith("/hold") for a in ada_actions)
    # 남의 제출 취소 — 멤버에겐 없고 관리자에겐 있다
    assert not [a for a in mia_actions if a.startswith("/merge/submissions/")]
    assert any(a.endswith("/cancel") and a.startswith("/merge/submissions/") for a in ada_actions)


def test_post_hold_by_member_403(tc):
    w = tc
    c = _db()
    try:
        sid = _sub(c, w, "bob", state="running", m_sha="c" * 40)
    finally:
        c.close()
    status, _loc, _b = _post(w, "mia", f"/merge/submissions/{sid}/hold")
    assert status == 403
    c = _db()
    try:
        assert tracker.sub_get(c, sid)["held_by"] is None
    finally:
        c.close()
    status, loc, _b = _post(w, "ada", f"/merge/submissions/{sid}/hold")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert tracker.sub_get(c, sid)["held_by"] == w["ada"]["uid"]
    finally:
        c.close()
    status, loc, _b = _post(w, "ada", f"/merge/submissions/{sid}/unhold")
    assert (status, loc) == (302, "/merge")


def test_team_admin_routes_reach_team_queue(tc):
    """손 승인·팀 큐 정지·해제는 관리자 몫이고 `team_queue` 의 같은 함수로 간다. 멤버는 403."""
    w = tc
    c = _db()
    try:
        sid = _sub(c, w, "bob", state="waiting")
    finally:
        c.close()
    for path in (f"/merge/team/approve/{sid}", "/merge/team/r1/halt", "/merge/team/r1/unhalt"):
        status, _loc, _b = _post(w, "mia", path)
        assert status == 403, path
    status, loc, _b = _post(w, "ada", f"/merge/team/approve/{sid}")
    assert (status, loc) == (302, "/merge")
    status, loc, _b = _post(w, "ada", "/merge/team/r1/halt")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert tracker.sub_get(c, sid)["state"] == "approved"
        assert team_queue._halted(c, "r1")
    finally:
        c.close()
    _s, page = _get(w, "ada", "/merge")
    assert "/merge/team/r1/unhalt" in [a for a, _f in _forms(page)]
    status, loc, _b = _post(w, "ada", "/merge/team/r1/unhalt")
    assert (status, loc) == (302, "/merge")
    status, _loc, _b = _post(w, "ada", "/merge/team/nope/halt")
    assert status == 404
    # 토큰이 없으면(쿠키만) 403
    status, _loc, _b = _post(w, "ada", "/merge/team/r1/halt", form_token=False)
    assert status == 403


def test_member_cancels_own_submission_only(tc):
    w = tc
    c = _db()
    try:
        mine = _sub(c, w, "mia", state="approved")
        theirs = _sub(c, w, "bob", state="approved")
    finally:
        c.close()
    status, _loc, _b = _post(w, "mia", f"/merge/submissions/{theirs}/cancel")
    assert status == 403
    status, loc, _b = _post(w, "mia", f"/merge/submissions/{mine}/cancel")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert tracker.sub_get(c, mine)["state"] == "canceled"
        assert tracker.sub_get(c, theirs)["state"] == "approved"
    finally:
        c.close()


def test_member_submits_through_merge_control(tc):
    """쿠키 세션 멤버가 화면의 「지금 제출」 폼(폼 토큰)으로 제출 일을 넣는다(룰링 T13d) — 폼이면 302."""
    w = tc
    _s, page = _get(w, "mia", "/merge")
    (action, fields), = [(a, f) for a, f in _forms(page) if a.startswith("/merge/submit")]
    status, h, _b = w["lc"].request("POST", action, {**_as(w, "mia", form=True), "Content-Type": FORM_CT},
                                    urllib.parse.urlencode(fields).encode())
    assert (status, h.get("location")) == (302, "/merge"), _b[:300]
    c = _db()
    try:
        rows = c.execute("SELECT executor_id, payload FROM work WHERE kind='submit'").fetchall()
    finally:
        c.close()
    assert [(r[0], json.loads(r[1])["repo"]) for r in rows] == [(w["mia"]["ex"], "r1")]
    # 같은 폼을 다시 — 이미 들어간 제출 일(409)은 화면 글로 답한다
    status, _h, body = w["lc"].request("POST", action, {**_as(w, "mia", form=True), "Content-Type": FORM_CT},
                                       urllib.parse.urlencode(fields).encode())
    assert status == 409 and "text/html" in _h.get("content-type", "") and "이미 들어간 제출 일" in body


def _uncertain_local(c, w, who):
    """그 사람 실행기의 `merge_local` 이 결과 없이 `uncertain` 이 된 요청 → (요청 번호, 일 번호)."""
    rid = tracker.merge_req_create(c, w["iid"], f"feat/u-{who}", "초록", repo="r1", executor=w[who]["ex"],
                                   requested_by=w[who]["uid"])
    payload = {"request": rid, "repo": "r1", "base": "develop", "branch": f"feat/u-{who}", "issue": w["iid"],
               "green": "초록", "prev_detail": ""}
    wid = work.enqueue(c, "merge_local", payload, executor_id=w[who]["ex"], issue_id=w["iid"],
                       requested_by=str(w[who]["uid"]))
    c.execute("UPDATE merge_request SET state='running', work_id=? WHERE id=?", (wid, rid))
    c.execute("UPDATE work SET state='uncertain' WHERE id=?", (wid,))
    c.commit()
    return rid, wid


def test_uncertain_merge_local_cleared_by_owner(tc, notes):
    """팀 모드 개인 큐의 확인 불가 `merge_local` 풀기(룰링 T11a) — 일은 cancelled, 요청은 다시 돌릴 수 있는 failed,
    주인에게 알림. 남은 403, 관리자도 남의 개인 큐는 못 푼다(8.1)."""
    w = tc
    c = _db()
    try:
        rid, wid = _uncertain_local(c, w, "mia")
    finally:
        c.close()
    _s, page = _get(w, "mia", "/merge")
    assert f"/merge/work/{wid}/uncertain-clear" in [a for a, _f in _forms(page)]
    for who in ("bob", "ada"):
        status, _loc, _b = _post(w, who, f"/merge/work/{wid}/uncertain-clear")
        assert status == 403, who
    status, loc, _b = _post(w, "mia", f"/merge/work/{wid}/uncertain-clear")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert work._get(c, wid)["state"] == "cancelled"
        assert tracker.merge_req(c, rid)["state"] == "failed"
    finally:
        c.close()
    assert [(n["event"], n["executor"]) for n in notes] == [("uncertain_cleared", w["mia"]["ex"])]
    # 다시 돌릴 수 있다 — 재시도가 approved 로 올리고 그 실행기에 새 merge_local 을 넣는다
    status, loc, _b = _post(w, "mia", f"/merge/{rid}/retry")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        row = tracker.merge_req(c, rid)
        assert row["state"] == "approved" and row["work_id"] != wid
    finally:
        c.close()


def test_uncertain_merge_local_old_request_path(tc, notes):
    """`bin/console post /merge/<id>/uncertain-clear`(`merge_worker.uncertain_release_hint`)도 팀 모드에서 같은 풀기로
    간다 — 콘솔 머신 체크아웃을 재지 않는다."""
    w = tc
    c = _db()
    try:
        rid, wid = _uncertain_local(c, w, "mia")
    finally:
        c.close()
    status, _loc, _b = _post(w, "bob", f"/merge/{rid}/uncertain-clear")
    assert status == 403
    status, loc, _b = _post(w, "mia", f"/merge/{rid}/uncertain-clear")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert work._get(c, wid)["state"] == "cancelled"
        assert tracker.merge_req(c, rid)["state"] == "failed"
    finally:
        c.close()


def test_uncertain_submit_cleared_unblocks_next_submit(tc, notes):
    """확인 불가 `submit` 은 그 실행기·저장소의 다음 제출을 막는다 — 풀면 「지금 제출」이 다시 넣는다(룰링 T13b)."""
    w = tc
    c = _db()
    try:
        wid = work.enqueue(c, "submit", {"repo": "r1", "base": "develop", "trigger": "manual"},
                           executor_id=w["mia"]["ex"], requested_by=str(w["mia"]["uid"]))
        c.execute("UPDATE work SET state='uncertain' WHERE id=?", (wid,))
        c.commit()
        assert team_queue.trigger_submit(c, w["mia"]["ex"], "r1", "manual") is None
    finally:
        c.close()
    _s, page = _get(w, "mia", "/merge")
    assert f"/merge/work/{wid}/uncertain-clear" in [a for a, _f in _forms(page)]
    status, loc, _b = _post(w, "mia", f"/merge/work/{wid}/uncertain-clear")
    assert (status, loc) == (302, "/merge")
    assert [n["event"] for n in notes] == ["uncertain_cleared"]
    c = _db()
    try:
        assert work._get(c, wid)["state"] == "cancelled"
        assert team_queue.trigger_submit(c, w["mia"]["ex"], "r1", "manual") is not None
    finally:
        c.close()


def test_stuck_uncertain_submit_after_shown_and_cleared_by_owner(tc, notes):
    """확인 불가 `submit_after` 는 보통 저절로 풀린다(최종 리뷰 I-1). 그 몫이 실패해 남았으면 개인 락이 그것까지 세어
    그 실행기의 개인 큐가 서므로 — `/merge` 「내 개인 큐」에 보이고 주인이 푼다. 남은 403."""
    w = tc
    c = _db()
    try:
        wid = work.enqueue(c, "submit_after", {"submission": 1, "repo": "r1", "base": "develop"},
                           executor_id=w["mia"]["ex"], requested_by=str(w["mia"]["uid"]))
        c.execute("UPDATE work SET state='uncertain' WHERE id=?", (wid,))
        c.commit()
    finally:
        c.close()
    _s, page = _get(w, "mia", "/merge")
    assert f"/merge/work/{wid}/uncertain-clear" in [a for a, _f in _forms(page)]
    assert f"확인 불가 — 따라잡기(일 #{wid})" in page
    assert _post(w, "bob", f"/merge/work/{wid}/uncertain-clear")[0] == 403
    status, loc, _b = _post(w, "mia", f"/merge/work/{wid}/uncertain-clear")
    assert (status, loc) == (302, "/merge")
    assert [n["event"] for n in notes] == ["uncertain_cleared"]
    c = _db()
    try:
        assert work._get(c, wid)["state"] == "cancelled"
    finally:
        c.close()


def test_team_uncertain_clear_is_admin_and_team_kinds_only(tc):
    """`/merge/team/uncertain-clear/<일>` 은 관리자의 팀 큐 몫 — 개인 큐 일은 거기서 풀지 않는다(주인 몫, 8.1)."""
    w = tc
    c = _db()
    try:
        sid = _sub(c, w, "bob", state="running", m_sha="c" * 40, gated_at="2026-10-20T09:00:00")
        land = work.enqueue(c, "merge_land", {"submission": sid, "repo": "r1"}, executor_id=w["hub"])
        c.execute("UPDATE work SET state='uncertain' WHERE id=?", (land,))
        tracker.sub_set(c, sid, work_id=land, uncertain=tracker._now())
        _rid, local = _uncertain_local(c, w, "mia")
    finally:
        c.close()
    _s, body = _get(w, "ada", "/api/merge/state")
    assert json.loads(body)["team"][0]["merge_executor"]["uncertain"]["work"] == land
    status, _loc, _b = _post(w, "mia", f"/merge/team/uncertain-clear/{land}")
    assert status == 403
    status, _loc, _b = _post(w, "ada", f"/merge/team/uncertain-clear/{local}")
    assert status == 409
    status, loc, _b = _post(w, "ada", f"/merge/team/uncertain-clear/{land}")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert tracker.sub_get(c, sid)["state"] == "failed"
        assert work._get(c, local)["state"] == "uncertain"
    finally:
        c.close()


def test_member_cannot_act_on_others_personal_requests(tc):
    """팀 모드의 요청 단추(`/merge/<id>/<동작>`)는 그 요청 실행기의 주인 몫이다 — 남은 403(8.1 첫 줄)."""
    w = tc
    c = _db()
    try:
        rid = tracker.merge_req_create(c, w["iid"], "feat/m", "초록", repo="r1", executor=w["mia"]["ex"],
                                       requested_by=w["mia"]["uid"])
    finally:
        c.close()
    for who in ("bob", "ada"):
        status, _loc, _b = _post(w, who, f"/merge/{rid}/cancel")
        assert status == 403, who
    status, loc, _b = _post(w, "mia", f"/merge/{rid}/cancel")
    assert (status, loc) == (302, "/merge")


def test_team_post_perms_are_known_actions():
    """팀 큐 단추의 진입 권한은 `people.PERMS` 의 동작이다(`test_perms_cover_admin_routes` 가 이 표를 못 본다) — 관리자
    몫과 주인 몫이 8.1 대로 갈린다."""
    assert set(merge_queue.TEAM_POST_PERMS.values()) <= set(people.PERMS)
    admin = {op for op, need in merge_queue.TEAM_POST_PERMS.items() if need == "team_merge.admin"}
    assert admin == {"hold", "unhold", "halt", "unhalt", "approve", "team_uncertain_clear"}
    assert merge_queue.team_post_route("/merge/team/r1/halt") == ("halt", "r1")
    assert merge_queue.team_post_route("/merge/team/approve/3") == ("approve", 3)
    assert merge_queue.team_post_route("/merge/submissions/3/cancel") == ("sub_cancel", 3)
    assert merge_queue.team_post_route("/merge/work/9/uncertain-clear") == ("work_uncertain_clear", 9)
    for bad in ("/merge/3/cancel", "/merge/submit", "/merge/submissions/x/hold", "/merge/team/r1/drop",
                "/merge/team/approve/x", "/merge/work/9/cancel", "/mergex/team/r1/halt"):
        assert merge_queue.team_post_route(bad) is None, bad


def test_personal_mode_has_no_team_routes(monkeypatch):
    """개인 모드는 팀 큐 단추의 진입 권한도 대상 검사도 없다 — 옛 `/merge/` 갈래 그대로(`route_golden.json` 불변)."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert console.post_perm("/merge/team/r1/halt") == ""
    assert console.post_perm("/merge/submissions/1/hold") == ""


def test_next_submit_at_follows_mode_and_schedule(tc):
    """다음 제출 시각 — 주기면 지금 뒤 가장 이른 시각(요일을 넘는다), 즉시·손이면 없다."""
    w = tc
    c = _db()
    try:
        eid = w["mia"]["ex"]
        assert team_queue.next_submit_at(c, eid, "r1", "2026-10-17T10:00:00") == "2026-10-19T07:30:00"   # 토 → 월
        assert team_queue.next_submit_at(c, eid, "r1", "2026-10-19T07:30:00") == "2026-10-19T12:00:00"   # 같은 시각은 지남
        people.pref_set(c, "merge.submit_schedule", w["mia"]["uid"], json.dumps({"r1": "sat 09:00"}))
        assert team_queue.next_submit_at(c, eid, "r1", "2026-10-17T10:00:00") == "2026-10-24T09:00:00"   # 다음 주 토
        people.pref_set(c, "merge.submit_mode", w["mia"]["uid"], json.dumps({"r1": "immediate"}))
        assert team_queue.next_submit_at(c, eid, "r1", "2026-10-17T10:00:00") is None
    finally:
        c.close()


# ── 고침 1(룰링 T15a·T15b·T15c) ─────────────────────────────────────────────

def test_strip_and_api_read_the_viewers_executor_keys(tc):
    """팀 모드 작업 흐름 띠·`/api/merge` 는 보는 사람 기본 실행기의 키를 읽는다(룰링 T15a) — 띠의 토글(쿼리 없는
    `/merge/auto`)이 바꾼 값이 곧 보인다. 콘솔 전체 키(`merge.auto`)는 읽지 않는다."""
    w = tc
    _s, strip = _get(w, "mia", "/merge/strip")
    assert "자동 처리 켜짐" in strip
    status, loc, _b = _post(w, "mia", "/merge/auto", {"to": "0", "back": "flow"})
    assert status == 302, _b[:200]
    _s, strip = _get(w, "mia", "/merge/strip")
    assert "자동 처리 켜짐" not in strip and "승인 대기" in strip
    _s, body = _get(w, "mia", "/api/merge")
    assert json.loads(body)["auto"] is False
    _s, body = _get(w, "bob", "/api/merge")                     # 남의 실행기 키는 bob 에게 안 번진다
    assert json.loads(body)["auto"] is True
    c = _db()
    try:
        assert tracker.setting_get(c, "merge.auto", "1") == "1"  # 콘솔 전체 키는 그대로
        tracker.setting_set(c, merge_worker.halt_key("r1", w["mia"]["ex"]), "빨강")
        tracker.setting_set(c, "merge.halted", "콘솔 전체 — 팀 모드 띠는 안 읽는다")
    finally:
        c.close()
    _s, body = _get(w, "mia", "/api/merge")
    assert json.loads(body)["halts"] == {"r1": "빨강"}
    _s, strip = _get(w, "mia", "/merge/strip")
    assert "큐 정지" in strip and "콘솔 전체" not in strip
    _s, body = _get(w, "bob", "/api/merge")
    assert json.loads(body)["halts"] == {}


def _uncertain_gate(c, w, who):
    """그 사람 제출의 게이트가 두 번째도 확인 불가 — (제출 번호, 게이트 일 번호)."""
    sid = _sub(c, w, who, state="running", m_sha="c" * 40)
    gid = work.enqueue(c, "gate", {"submission": sid, "repo": "r1", "m_sha": "c" * 40, "deadline": 4000},
                       executor_id=w[who]["ex"])
    c.execute("UPDATE work SET state='uncertain' WHERE id=?", (gid,))
    c.commit()
    tracker.sub_set(c, sid, work_id=gid)
    return sid, gid


def test_submitter_represses_own_uncertain_gate(tc):
    """확인 불가 게이트는 제출자도 다시 누른다(7.3, 룰링 T15b) — 제 제출만. 남의 제출은 403, 단추도 안 보인다."""
    w = tc
    c = _db()
    try:
        sid, gid = _uncertain_gate(c, w, "bob")
        other, _g = _uncertain_gate(c, w, "mia")
        plain = _sub(c, w, "ada", state="running", m_sha="c" * 40)
    finally:
        c.close()
    _s, bob_page = _get(w, "bob", "/merge")
    _s, mia_page = _get(w, "mia", "/merge")
    bob_actions = [a for a, _f in _forms(bob_page)]
    assert f"/merge/submissions/{sid}/uncertain-clear" in bob_actions
    assert f"/merge/submissions/{other}/uncertain-clear" not in bob_actions
    assert f"/merge/submissions/{sid}/uncertain-clear" not in [a for a, _f in _forms(mia_page)]
    status, _loc, _b = _post(w, "mia", f"/merge/submissions/{sid}/uncertain-clear")
    assert status == 403
    status, loc, _b = _post(w, "bob", f"/merge/submissions/{sid}/uncertain-clear")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert work._get(c, gid)["state"] == "cancelled"
        new = tracker.sub_get(c, sid)["work_id"]
        assert new != gid and work._get(c, new)["kind"] == "gate" and work._get(c, new)["state"] == "queued"
    finally:
        c.close()
    # 확인 불가 게이트가 없는 제출은 다시 누를 것이 없다(409) — 관리자도 같은 길
    status, _loc, _b = _post(w, "ada", f"/merge/submissions/{plain}/uncertain-clear")
    assert status == 409
    # 팀 큐 경로(`/merge/team/uncertain-clear`)는 제 게이트라도 여전히 관리자 몫이다
    status, _loc, _b = _post(w, "mia", f"/merge/team/uncertain-clear/{_g}")
    assert status == 403


def test_admin_halts_others_personal_queue_owner_unhalts(tc):
    """관리자는 남의 개인 큐를 세운다 — 멤버는 못 하고, 관리자도 남의 큐는 못 푼다. 푸는 것은 주인이다(8.1, 룰링 T15c)."""
    w = tc
    mia_ex = w["mia"]["ex"]
    _s, ada_page = _get(w, "ada", "/merge")
    halt = f"/merge/halt?repo=r1&executor={mia_ex}"
    assert halt in [a for a, _f in _forms(ada_page)]
    _s, bob_page = _get(w, "bob", "/merge")
    assert not [a for a, _f in _forms(bob_page) if a.startswith("/merge/halt")]
    status, _loc, _b = _post(w, "bob", halt)
    assert status == 403
    status, loc, _b = _post(w, "ada", halt)
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert "ada" in tracker.setting_get(c, merge_worker.halt_key("r1", mia_ex), "")
        assert tracker.setting_get(c, merge_worker.halt_key("r1"), "") == ""          # 콘솔 전체 키는 안 건드린다
    finally:
        c.close()
    _s, ada_page = _get(w, "ada", "/merge")
    assert halt not in [a for a, _f in _forms(ada_page)]                              # 선 큐엔 다시 안 낸다
    status, _loc, _b = _post(w, "ada", f"/merge/resume?repo=r1&executor={mia_ex}")
    assert status == 403
    status, loc, _b = _post(w, "mia", f"/merge/resume?repo=r1&executor={mia_ex}")
    assert (status, loc) == (302, "/merge")
    c = _db()
    try:
        assert tracker.setting_get(c, merge_worker.halt_key("r1", mia_ex), "") == ""
    finally:
        c.close()
    status, _loc, _b = _post(w, "ada", "/merge/halt?repo=nope&executor=" + mia_ex)
    assert status == 400
